"""FTW Tier 0 library. Straight export of notebook cells 2-8; run_pipeline(cfg) is the entry point."""


# ==============================================================================
# CELL 2: ENVIRONMENT
# ==============================================================================
# !pip install -q "duckdb>=1.0" "geopandas>=1.0" "pyogrio>=0.7" "shapely>=2.0" "pyarrow>=14" "rasterio>=1.3"

import difflib
import gc
import hashlib
import json
import math
import os
import platform
import re
import time
import warnings
from itertools import repeat
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import duckdb
import geopandas as gpd
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import rasterio
import shapely
from rasterio.features import rasterize
from rasterio.transform import from_origin

PIPELINE_VERSION = "1.0.0"      # bump when the fetch SELECT or cache layout changes
ACRE_TO_SQM = 4046.8564224
FTW_BASE = "s3://ftw/global-data/predictions/vectors/alpha"
FTW_ADMIN_BASE = f"{FTW_BASE}/results-by-admin-conf"

_MIN_VERSIONS = {"duckdb": "1.0.0", "geopandas": "1.0.0", "shapely": "2.0.0",
                 "pyarrow": "14.0.0", "rasterio": "1.3.0"}


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _vt(v: str) -> Tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def check_environment() -> None:
    """Fail early, with one copy-pasteable install line, instead of deep in a run."""
    mods = {"duckdb": duckdb, "geopandas": gpd, "shapely": shapely, "pyarrow": pa,
            "rasterio": rasterio}
    stale = [f'"{m}>={v}"' for m, v in _MIN_VERSIONS.items()
             if _vt(mods[m].__version__) < _vt(v)]
    if stale:
        raise RuntimeError("Outdated packages. Run:\n  pip install -U " + " ".join(stale))
    print(" | ".join(f"{m} {mod.__version__}" for m, mod in mods.items()),
          f"| python {platform.python_version()} | cpus {os.cpu_count()}")


# Source Cooperative is anonymous-read. DuckDB is pointed at it as an S3-compatible
# endpoint with empty credentials; no AWS account or key is involved at any point.
# Path-style URLs are mandatory here; virtual-host style will 404.
_S3_SETUP = """
INSTALL httpfs; LOAD httpfs;
SET s3_endpoint='data.source.coop';
SET s3_url_style='path';
SET s3_region='us-east-1';
SET s3_access_key_id='';
SET s3_secret_access_key='';
SET s3_use_ssl=true;
"""

# Applied best-effort: names vary across DuckDB versions and none is load-bearing.
_OPTIONAL_SETTINGS = {"preserve_insertion_order": "false"}   # stream big scans with less RAM
_HTTP_SETTINGS = {"http_retries": "5",                       # ride out transient S3 hiccups
                  "http_retry_wait_ms": "1000", "http_retry_backoff": "2"}


def _try_set(con: duckdb.DuckDBPyConnection, name: str, value: str) -> None:
    try:
        con.execute(f"SET {name}={value};")
    except duckdb.Error:
        log(f"  optional DuckDB setting '{name}' not supported by this version, skipped")


def connect(memory_limit: str = "8GB", threads: Optional[int] = None,
            remote: bool = True, **kwargs) -> duckdb.DuckDBPyConnection:
    """In-memory DuckDB, optionally wired to Source Cooperative. One per process."""
    con = duckdb.connect()
    if remote:
        try:
            con.execute(_S3_SETUP)
        except duckdb.Error as e:
            raise RuntimeError(
                "Could not install/load the DuckDB httpfs extension. This machine needs "
                "outbound HTTPS to extensions.duckdb.org (once) and data.source.coop. "
                f"Original error: {str(e).splitlines()[0]}") from e
    con.execute(f"SET memory_limit='{memory_limit}';")
    con.execute(f"SET threads={threads or (os.cpu_count() or 4)};")
    for k, v in {**_OPTIONAL_SETTINGS, **(_HTTP_SETTINGS if remote else {})}.items():
        _try_set(con, k, v)
    return con


check_environment()


# ==============================================================================
# CELL 3: AOI INGEST
# ==============================================================================

def utm_epsg(lon: float, lat: float) -> int:
    """Native UTM zone for a point. All area math happens there, never in 4326."""
    return (32600 if lat >= 0 else 32700) + int((lon + 180) / 6) + 1


def _slug(s: Any) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", str(s)).strip("_")
    return s or "aoi"


def _aoi_record(name: str, geom: shapely.Geometry, buffer_deg: float) -> Dict[str, Any]:
    cx, cy = geom.centroid.x, geom.centroid.y
    epsg = utm_epsg(cx, cy)
    minx, miny, maxx, maxy = geom.bounds
    area_acres = float(gpd.GeoSeries([geom], crs=4326).to_crs(epsg).area.iloc[0] / ACRE_TO_SQM)
    return {
        "name": _slug(name),
        "union": geom,
        "bbox": tuple(round(v, 6) for v in (minx - buffer_deg, miny - buffer_deg,
                                             maxx + buffer_deg, maxy + buffer_deg)),
        "epsg": epsg,
        "area_acres": round(area_acres, 2),
        "centroid": (round(cx, 5), round(cy, 5)),
    }


def load_aois(aoi_path: str, aoi_layer: Optional[str] = None,
              aoi_name_field: Optional[str] = None, bbox_buffer_deg: float = 0.01,
              **kwargs) -> List[Dict[str, Any]]:
    """Read, repair, dissolve and describe one or many AOIs in EPSG:4326."""
    p = Path(aoi_path).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"AOI not found: {p}")

    gdf = gpd.read_file(p, engine="pyogrio", layer=aoi_layer)
    if gdf.empty:
        raise ValueError(f"AOI is empty: {p}")
    if gdf.crs is None:
        raise ValueError(f"AOI has no CRS: {p}. Assign one (e.g. EPSG:4326) before proceeding.")
    if not gdf.geom_type.isin(["Polygon", "MultiPolygon"]).all():
        raise ValueError(f"AOI must be polygonal, got {sorted(gdf.geom_type.unique())}")

    # Repair before dissolving: a single invalid ring silently voids the union.
    invalid = ~gdf.geometry.is_valid
    if invalid.any():
        log(f"Repairing {int(invalid.sum())} invalid AOI geometries")
        gdf.loc[invalid, "geometry"] = gdf.loc[invalid, "geometry"].make_valid()
    gdf = gdf.to_crs(4326)

    if aoi_name_field is None:
        groups = [(p.stem, shapely.union_all(gdf.geometry.values))]
    else:
        if aoi_name_field not in gdf.columns:
            raise KeyError(f"aoi_name_field '{aoi_name_field}' not in AOI columns "
                           f"{list(gdf.columns)}")
        dissolved = gdf[[aoi_name_field, "geometry"]].dissolve(by=aoi_name_field)
        groups = list(zip(dissolved.index, dissolved.geometry.values))

    aois = [_aoi_record(n, g, bbox_buffer_deg) for n, g in groups]
    names = [a["name"] for a in aois]
    if len(set(names)) != len(names):
        raise ValueError(f"AOI names collide after sanitising: {names}")

    for a in aois:
        log(f"AOI '{a['name']}': {a['area_acres']:,.0f} acres | centroid "
            f"{a['centroid'][1]:.4f}N {a['centroid'][0]:.4f}E | EPSG:{a['epsg']}")
        if a["area_acres"] > 5_000_000:
            log("  WARNING: AOI > 5M acres. Expect a long fetch and >4 GB RAM. "
                "Prefer aoi_name_field to process it as separate districts.")
    return aois


# ==============================================================================
# CELL 4: REMOTE PARTITION RESOLUTION, FETCH AND CANDIDATE CACHE
# ==============================================================================

_FETCH_ATTEMPTS = 2       # whole-query retries on top of DuckDB's per-request http_retries
_FETCH_BACKOFF_S = 15


def _is_remote(uri: str) -> bool:
    return uri.startswith(("s3://", "http://", "https://", "gs://"))


def list_partitions(con: duckdb.DuckDBPyConnection,
                    base: str = FTW_ADMIN_BASE) -> Optional[Dict[str, int]]:
    """{country_code: n_files} from the hive layout, or None if listing fails."""
    try:
        rows = con.execute(f"SELECT file FROM glob('{base}/*/*.parquet')").fetchall()
    except duckdb.Error as e:
        log(f"  partition listing unavailable ({str(e).splitlines()[0][:100]}); "
            "falling back to a direct probe")
        return None
    out: Dict[str, int] = {}
    for (f,) in rows:
        m = re.search(r"country_code=([A-Za-z]{2})/", f)
        if m:
            out[m.group(1).upper()] = out.get(m.group(1).upper(), 0) + 1
    if not out:
        log("  partition listing returned no country folders; falling back to a direct probe")
        return None
    return out


def describe_schema(con: duckdb.DuckDBPyConnection, uri: str) -> Dict[str, str]:
    """{column: duckdb_type}. Reads parquet footers only; no data is transferred."""
    try:
        rows = con.execute(f"DESCRIBE SELECT * FROM read_parquet('{uri}')").fetchall()
    except duckdb.Error as e:
        raise RuntimeError(f"Cannot read schema at {uri}\n  {str(e).splitlines()[0]}") from e
    schema = {r[0]: r[1] for r in rows}
    missing = [c for c in ("geometry", "bbox") if c not in schema]
    if missing:
        raise RuntimeError(f"Partition lacks required column(s) {missing}: {uri}. "
                           "Only GeoParquet with a covering 'bbox' column supports "
                           "byte-minimal spatial pulls.")
    return schema


def resolve_partition(con: duckdb.DuckDBPyConnection, country_code: str,
                      partition_uri: Optional[str] = None,
                      **kwargs) -> Tuple[str, Dict[str, str]]:
    """Return (parquet_glob, schema). Fails fast with the valid codes on a bad code."""
    if partition_uri:
        uri = partition_uri
    else:
        cc = country_code.upper()
        parts = list_partitions(con)
        if parts is not None and cc not in parts:
            raise RuntimeError(
                f"No FTW partition for country_code='{cc}'. Available: "
                f"{', '.join(sorted(parts))}")
        uri = f"{FTW_ADMIN_BASE}/admin:country_code={cc}/*.parquet"
        if parts:
            log(f"Partition {cc}: {parts[cc]} file(s)")
    schema = describe_schema(con, uri)
    log(f"Partition resolved: {uri}")
    return uri, schema


def _fetch_arrow(con: duckdb.DuckDBPyConnection, sql: str) -> pa.Table:
    """Version-proof Arrow fetch. DuckDB renamed this twice:
       <=0.10  .arrow() -> Table
       ~1.x    .fetch_arrow_table() -> Table  (deprecated)
       >=1.5   .to_arrow_table() -> Table; .arrow() -> RecordBatchReader
    """
    res = con.execute(sql)
    for name in ("to_arrow_table", "fetch_arrow_table"):
        fn = getattr(res, name, None)
        if fn is None:
            continue
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            return fn()
    obj = res.arrow()
    return obj.read_all() if isinstance(obj, pa.RecordBatchReader) else obj


def _is_temporal(schema: Dict[str, str]) -> bool:
    t = schema.get("determination:datetime", "").upper()
    return t.startswith("TIMESTAMP") or t == "DATE"


def _year_expr(schema: Dict[str, str]) -> Optional[str]:
    if "determination:datetime" not in schema:
        return None
    col = '"determination:datetime"'
    if not _is_temporal(schema):
        col = f"CAST({col} AS TIMESTAMP)"
    return f"EXTRACT(year FROM {col})::INTEGER"


def _year_where(schema: Dict[str, str], year: int) -> str:
    """Range predicate on the raw column so Parquet row-group min/max statistics can
    prune; EXTRACT(year ...) = N is opaque to the statistics and scans everything."""
    if not _is_temporal(schema):
        return f"{_year_expr(schema)} = {int(year)}"
    col, y = '"determination:datetime"', int(year)
    return f"{col} >= TIMESTAMP '{y}-01-01' AND {col} < TIMESTAMP '{y + 1}-01-01'"


def _bbox_where(bbox: Sequence[float]) -> str:
    # float() first: numpy scalars (e.g. from GeoDataFrame.total_bounds) repr as
    # "np.float64(1.0)" on numpy >= 2, which DuckDB cannot parse.
    minx, miny, maxx, maxy = (float(v) for v in bbox)
    return " AND ".join([
        f"struct_extract(bbox, 'xmax') >= {minx!r}",
        f"struct_extract(bbox, 'xmin') <= {maxx!r}",
        f"struct_extract(bbox, 'ymax') >= {miny!r}",
        f"struct_extract(bbox, 'ymin') <= {maxy!r}",
    ])


def build_query(uri: str, schema: Dict[str, str], bbox: Sequence[float],
                year: int, limit: Optional[int] = None) -> str:
    """Byte-minimal pull: bbox predicate is pushed into Parquet row-group stats,
    only the needed columns are read, and the row-group scan is parallel."""
    yx = _year_expr(schema)
    if yx is None:
        raise RuntimeError("Partition has no 'determination:datetime' column; cannot "
                           "select a year. Set query.partition_uri to a partition that has it.")
    select = ["geometry", f"{yx} AS ftw_year"]
    if "id" in schema:
        select.insert(0, "id AS ftw_id")
    if "metrics:area" in schema:
        select.append('"metrics:area" AS ftw_area_m2')
    if "confidence" in schema:
        select.append("confidence")
    if "admin:subdivision_code" in schema:
        select.append('"admin:subdivision_code" AS admin1')

    where = [_bbox_where(bbox), _year_where(schema, year)]
    if "label" in schema:
        where.append("label = 'field'")
    sql = f"SELECT {', '.join(select)} FROM read_parquet('{uri}') WHERE {' AND '.join(where)}"
    return sql + (f" LIMIT {int(limit)}" if limit else "")


def inventory_years(con: duckdb.DuckDBPyConnection, uri: str, schema: Dict[str, str],
                    bbox: Sequence[float]) -> Dict[int, int]:
    """{year: n_rows} inside the bbox. Reads bbox+datetime columns only (no geometry)."""
    yx = _year_expr(schema)
    sql = (f"SELECT {yx} AS y, count(*) AS n FROM read_parquet('{uri}') "
           f"WHERE {_bbox_where(bbox)} GROUP BY 1 ORDER BY 1")
    return {int(y): int(n) for y, n in con.execute(sql).fetchall() if y is not None}


def fetch_candidates(con: duckdb.DuckDBPyConnection, uri: str, schema: Dict[str, str],
                     bbox: Sequence[float], year: int,
                     limit: Optional[int] = None) -> pa.Table:
    sql = build_query(uri, schema, bbox, year, limit)
    log(f"Fetching year={year} bbox={tuple(round(b, 4) for b in bbox)}"
        + (f" LIMIT {limit}" if limit else ""))
    t0 = time.perf_counter()
    for attempt in range(1, _FETCH_ATTEMPTS + 1):
        try:
            table = _fetch_arrow(con, sql)
            break
        except duckdb.Error as e:
            if attempt == _FETCH_ATTEMPTS:
                raise RuntimeError(f"Fetch failed after {attempt} attempts: "
                                   f"{str(e).splitlines()[0][:200]}") from e
            log(f"  fetch attempt {attempt} failed ({str(e).splitlines()[0][:100]}); "
                f"retrying in {_FETCH_BACKOFF_S}s")
            time.sleep(_FETCH_BACKOFF_S)
    log(f"Fetched {table.num_rows:,} candidates ({table.nbytes / 1e6:,.0f} MB) "
        f"in {time.perf_counter() - t0:.1f}s")
    if table.num_rows == 0:
        avail = inventory_years(con, uri, schema, bbox)
        raise RuntimeError(
            f"Zero rows for year={year} in this AOI. Years available in the AOI bbox: "
            f"{avail or 'none - check country_code and AOI location'}")
    return table


def cache_key(country_code: str, year: int, bbox: Sequence[float],
              partition_uri: Optional[str]) -> str:
    payload = {"v": PIPELINE_VERSION, "cc": country_code.upper(), "year": int(year),
               "bbox": [round(float(b), 6) for b in bbox], "uri": partition_uri or "auto"}
    return hashlib.sha1(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:12]


def ensure_candidates(ctx: Dict[str, Any], aoi: Dict[str, Any], country_code: str,
                      year: int, cache_dir: Path, force_refetch: bool = False,
                      dry_run: bool = False, dry_run_rows: int = 5000,
                      partition_uri: Optional[str] = None, **kwargs) -> pa.Table:
    """Idempotent candidate pull. Cache hit = zero network, zero DuckDB.
    `ctx` lazily holds the shared connection and resolved partition."""
    key = cache_key(country_code, year, aoi["bbox"], partition_uri)
    path = cache_dir / f"raw_{country_code.upper()}_{year}_{key}.parquet"
    if not dry_run and not force_refetch and path.exists():
        table = pq.read_table(path)
        meta = path.with_suffix(".json")
        if meta.exists():
            ctx.setdefault("uri", json.loads(meta.read_text()).get("partition"))
        log(f"Cache hit: {path.name} ({table.num_rows:,} candidates)")
        return table

    if ctx.get("con") is None:
        ctx["con"] = connect(remote=not (partition_uri and not _is_remote(partition_uri)),
                             **ctx["runtime"])
        ctx["uri"], ctx["schema"] = resolve_partition(ctx["con"], country_code, partition_uri)

    table = fetch_candidates(ctx["con"], ctx["uri"], ctx["schema"], aoi["bbox"], year,
                             limit=dry_run_rows if dry_run else None)
    if not dry_run:
        cache_dir.mkdir(parents=True, exist_ok=True)
        pq.write_table(table, path, compression="zstd")
        path.with_suffix(".json").write_text(json.dumps(
            {"country_code": country_code, "year": year, "bbox": list(aoi["bbox"]),
             "partition": ctx["uri"], "rows": table.num_rows,
             "pipeline_version": PIPELINE_VERSION, "aoi": aoi["name"]}, indent=2))
        log(f"Cached -> {path}")
    return table


def _as_wkb(vals: np.ndarray) -> np.ndarray:
    """shapely.from_wkb accepts bytes/str only; some DuckDB paths yield bytearray."""
    if len(vals) == 0 or isinstance(vals[0], (bytes, str)):
        return vals
    return np.array([None if v is None else bytes(v) for v in vals], dtype=object)


def to_gdf(table: pa.Table) -> gpd.GeoDataFrame:
    """Arrow -> GeoDataFrame in EPSG:4326. WKB decode is vectorised in C."""
    df = table.to_pandas()
    geom = shapely.from_wkb(_as_wkb(df["geometry"].values))
    gdf = gpd.GeoDataFrame(df.drop(columns=["geometry"]), geometry=geom, crs=4326)
    del df
    gc.collect()
    return gdf


# ==============================================================================
# CELL 5: REFINE (SELECT, CLIP, MEASURE)
# ==============================================================================

_POLYGONAL = ("Polygon", "MultiPolygon")


def _select_by_aoi(gdf: gpd.GeoDataFrame, union: shapely.Geometry, clip_mode: str,
                   explode_multipart: bool) -> gpd.GeoDataFrame:
    """Prepared-geometry predicates via the spatial index, then geometric
    intersection ONLY for the fields that actually cross the AOI edge. This is
    what gpd.clip does not do: it intersects every candidate against the AOI."""
    tree = gdf.sindex
    # 'touches' removes fields that only share a boundary from outside; they have
    # zero area inside the AOI and would inflate 'intersects' counts.
    idx_int = np.setdiff1d(tree.query(union, predicate="intersects"),
                           tree.query(union, predicate="touches"))
    if clip_mode == "intersects":
        return gdf.iloc[idx_int]

    idx_in = tree.query(union, predicate="contains")
    if clip_mode == "within":
        return gdf.iloc[idx_in]
    if clip_mode != "clip":
        raise ValueError(f"clip_mode must be clip|within|intersects, got '{clip_mode}'")

    inside = gdf.iloc[idx_in]
    edge = gdf.iloc[np.setdiff1d(idx_int, idx_in)]
    log(f"  {len(inside):,} fields fully inside, {len(edge):,} cut at the AOI edge")
    if edge.empty:
        return inside

    cut = edge.set_geometry(edge.geometry.intersection(union))
    # Intersection can yield MultiPolygon or GeometryCollection (polygon + shared
    # edge). Explode, keep polygonal parts, optionally regroup by source field.
    cut = cut.explode(index_parts=False)
    cut = cut[cut.geom_type == "Polygon"]
    if not explode_multipart:
        cut = cut.dissolve(level=0)
    return pd.concat([inside, cut])


def refine(gdf: gpd.GeoDataFrame, aoi: Dict[str, Any], clip_mode: str = "clip",
           min_acres: float = 0.25, max_acres: Optional[float] = None,
           confidence_min: Optional[float] = None, keep_null_confidence: bool = True,
           explode_multipart: bool = True, **kwargs) -> gpd.GeoDataFrame:
    assert gdf.crs is not None and gdf.crs.to_epsg() == 4326, "candidates must be EPSG:4326"
    if gdf.empty:
        return gdf

    if confidence_min is not None and "confidence" in gdf.columns:
        is_null = gdf["confidence"].isna()
        keep = (gdf["confidence"] >= confidence_min) | (is_null & keep_null_confidence)
        log(f"  confidence >= {confidence_min}: {int(keep.sum()):,}/{len(gdf):,} kept "
            f"({int(is_null.sum()):,} null, keep_null={keep_null_confidence})")
        gdf = gdf[keep]

    invalid = ~gdf.geometry.is_valid
    if invalid.any():
        log(f"  repairing {int(invalid.sum()):,} invalid source geometries")
        gdf = gdf.copy()
        gdf.loc[invalid, "geometry"] = gdf.loc[invalid, "geometry"].make_valid()

    gdf = _select_by_aoi(gdf, aoi["union"], clip_mode, explode_multipart)
    if explode_multipart:
        gdf = gdf.explode(index_parts=False)
    gdf = gdf[gdf.geom_type.isin(_POLYGONAL) & ~gdf.geometry.is_empty].copy()
    if gdf.empty:
        return gdf

    # Area and perimeter in the AOI's UTM zone. Never trust an inherited area
    # column after a clip. Compactness = Polsby-Popper (1 = circle, ->0 = sliver).
    g_utm = gdf.geometry.to_crs(aoi["epsg"])
    gdf["area_acres"] = (g_utm.area / ACRE_TO_SQM).values
    gdf["compactness"] = (4 * math.pi * g_utm.area / g_utm.length.pow(2)).round(3).values
    del g_utm

    keep = gdf["area_acres"] >= min_acres
    if max_acres is not None:
        keep &= gdf["area_acres"] <= max_acres
    log(f"  area filter [{min_acres}, {max_acres or 'inf'}] acres: "
        f"{int(keep.sum()):,}/{len(gdf):,} kept")
    gdf = gdf[keep].reset_index(drop=True)
    gdf.insert(0, "field_id", np.arange(1, len(gdf) + 1, dtype=np.int64))
    gdf["aoi_name"] = aoi["name"]
    gdf["area_acres"] = gdf["area_acres"].round(4)
    gdf = gdf[[c for c in gdf.columns if c != "geometry"] + ["geometry"]]
    gc.collect()
    return gdf


# ==============================================================================
# CELL 6: DIAGNOSE (RASTERISED COVERAGE, GO/NO-GO NUMBERS)
# ==============================================================================

def coverage_raster(gdf: gpd.GeoDataFrame, aoi: Dict[str, Any], mask_res_m: float = 10,
                    max_mask_pixels: int = 150_000_000, **kwargs) -> Dict[str, Any]:
    """Burn fields and AOI onto a UTM grid. Overlap-free coverage in seconds; a
    GEOS union of 400k polygons for the same number takes minutes and can hang."""
    epsg = aoi["epsg"]
    aoi_utm = gpd.GeoSeries([aoi["union"]], crs=4326).to_crs(epsg).iloc[0]
    minx, miny, maxx, maxy = aoi_utm.bounds
    res = max(float(mask_res_m), math.sqrt((maxx - minx) * (maxy - miny) / max_mask_pixels))
    if res > mask_res_m:
        log(f"  mask resolution coarsened {mask_res_m} -> {res:.1f} m to respect "
            f"max_mask_pixels={max_mask_pixels:,}")
    shape = (math.ceil((maxy - miny) / res), math.ceil((maxx - minx) / res))
    transform = from_origin(minx, maxy, res, res)

    aoi_mask = rasterize([(aoi_utm, 1)], out_shape=shape, transform=transform,
                         fill=0, dtype="uint8")
    field = np.zeros(shape, dtype="uint8")
    if not gdf.empty:
        field = rasterize(zip(gdf.geometry.to_crs(epsg).values, repeat(1)),
                          out_shape=shape, transform=transform, fill=0, dtype="uint8")
    field &= aoi_mask
    px_acres = res * res / ACRE_TO_SQM
    return {"field": field, "aoi": aoi_mask, "transform": transform, "epsg": epsg,
            "res": res, "covered_acres": float(field.sum()) * px_acres,
            "aoi_acres": float(aoi_mask.sum()) * px_acres}


def diagnose(gdf: gpd.GeoDataFrame, aoi: Dict[str, Any], cov: Dict[str, Any],
             n_candidates: int) -> Dict[str, Any]:
    """coverage_pct decides Tier 0 vs Tier 1. redundant_area_pct is the share of
    summed polygon acres not backed by unique covered ground: overlapping
    predictions in 'clip' mode, plus area beyond the AOI edge in 'intersects'."""
    stats: Dict[str, Any] = {
        "aoi_name": aoi["name"], "aoi_acres": round(aoi["area_acres"], 1),
        "n_candidates": int(n_candidates), "n_fields": int(len(gdf)),
    }
    if gdf.empty:
        log("EMPTY RESULT - check country_code, year, confidence_min and min_acres")
        stats.update({"total_acres": 0.0, "coverage_pct": 0.0})
        return stats

    a = gdf["area_acres"]
    total = float(a.sum())
    stats.update({
        "total_acres": round(total, 1),
        "covered_acres": round(cov["covered_acres"], 1),
        "coverage_pct": round(100 * cov["covered_acres"] / cov["aoi_acres"], 1),
        "redundant_area_pct": round(100 * max(0.0, total - cov["covered_acres"]) / total, 2),
        "acres_p10": round(float(a.quantile(0.10)), 3),
        "acres_median": round(float(a.median()), 3),
        "acres_p90": round(float(a.quantile(0.90)), 3),
        "pct_under_1_acre": round(100 * float((a < 1).mean()), 1),
        "compactness_median": round(float(gdf["compactness"].median()), 3),
        "mask_res_m": round(cov["res"], 2),
    })
    if "confidence" in gdf.columns:
        null = gdf["confidence"].isna()
        stats["confidence_null_pct"] = round(100 * float(null.mean()), 1)
        stats["confidence_median"] = (None if null.all()
                                      else round(float(gdf["confidence"].median()), 1))
    if "ftw_year" in gdf.columns:
        stats["years"] = {int(k): int(v) for k, v in gdf["ftw_year"].value_counts().items()}
    if "admin1" in gdf.columns:
        stats["admin1"] = {str(k): int(v) for k, v in gdf["admin1"].value_counts().items()}

    for k, v in stats.items():
        print(f"  {k:<22} {v}")
    return stats


# ==============================================================================
# CELL 7: WRITE OUTPUTS
# ==============================================================================

def output_paths(out_dir: Path, country_code: str, year: int, aoi_name: str,
                 dry_run: bool = False) -> Dict[str, Path]:
    base = out_dir / "_dryrun" if dry_run else out_dir
    stem = f"ftw_{country_code.upper()}_{year}_{aoi_name}"
    return {
        "gpkg": base / f"{stem}.gpkg",
        "parquet": base / f"{stem}.parquet",
        "mask": base / f"{stem}_fieldmask.tif",
        "stats": base / f"{stem}_stats.json",
        "manifest": base / f"{stem}_manifest.json",
    }


def write_mask(cov: Dict[str, Any], path: Path) -> None:
    arr = np.where(cov["aoi"] == 1, cov["field"], 255).astype("uint8")
    profile = dict(driver="GTiff", height=arr.shape[0], width=arr.shape[1], count=1,
                   dtype="uint8", nodata=255, crs=f"EPSG:{cov['epsg']}",
                   transform=cov["transform"], compress="lzw", BIGTIFF="YES",
                   tiled=True, blockxsize=512, blockysize=512)
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(arr, 1)
        dst.set_band_description(1, "ftw_field_mask (1=field, 0=no field, 255=outside AOI)")


def write_outputs(gdf: gpd.GeoDataFrame, cov: Dict[str, Any], stats: Dict[str, Any],
                  paths: Dict[str, Path], formats: Sequence[str] = ("gpkg", "parquet"),
                  write_mask_flag: bool = True, explode_multipart: bool = True,
                  **kwargs) -> List[str]:
    paths["gpkg"].parent.mkdir(parents=True, exist_ok=True)
    written: List[str] = []
    if not gdf.empty:
        if "gpkg" in formats:
            gdf.to_file(paths["gpkg"], driver="GPKG", layer="ftw_fields", engine="pyogrio",
                        promote_to_multi=not explode_multipart)
            written.append(str(paths["gpkg"]))
        if "parquet" in formats:
            try:
                gdf.to_parquet(paths["parquet"], compression="zstd", write_covering_bbox=True)
            except TypeError:                       # geopandas < 1.0 has no covering bbox
                gdf.to_parquet(paths["parquet"], compression="zstd")
            written.append(str(paths["parquet"]))
    if write_mask_flag:
        write_mask(cov, paths["mask"])
        written.append(str(paths["mask"]))
    paths["stats"].write_text(json.dumps(stats, indent=2))
    written.append(str(paths["stats"]))
    for w in written:
        log(f"Written -> {w}")
    return written


# ==============================================================================
# CELL 8: CONFIG VALIDATION AND ORCHESTRATION
# ==============================================================================

DEFAULT_CFG: Dict[str, Dict[str, Any]] = {
    "input": {"aoi_path": None, "aoi_layer": None, "aoi_name_field": None,
              "country_code": None, "year": None},
    "query": {"bbox_buffer_deg": 0.01, "partition_uri": None, "dry_run": False,
              "dry_run_rows": 5000},
    "refine": {"clip_mode": "clip", "min_acres": 0.25, "max_acres": None,
               "confidence_min": None, "keep_null_confidence": True,
               "explode_multipart": True},
    "output": {"out_dir": None, "formats": ["gpkg", "parquet"], "write_mask": True,
               "mask_res_m": 10, "max_mask_pixels": 150_000_000, "overwrite": False},
    "runtime": {"memory_limit": "8GB", "threads": None, "cache_dir": None,
                "force_refetch": False},
}
_MEM_RE = re.compile(r"^\d+(\.\d+)?\s*(KB|MB|GB|TB|KiB|MiB|GiB|TiB)$", re.I)


def _fail(msg: str) -> None:
    raise ValueError(f"CONFIG ERROR: {msg}")


def validate_config(cfg: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Deep-merge with defaults, reject unknown keys (with a 'did you mean'),
    type-check everything. Runs before any network or disk activity."""
    out: Dict[str, Dict[str, Any]] = {}
    for section, defaults in DEFAULT_CFG.items():
        user = cfg.get(section, {})
        if not isinstance(user, dict):
            _fail(f"section '{section}' must be a dict")
        for k in user:
            if k not in defaults:
                hint = difflib.get_close_matches(k, defaults, n=1)
                _fail(f"unknown key '{k}' in section '{section}'"
                      + (f"; did you mean '{hint[0]}'?" if hint else ""))
        out[section] = {**defaults, **user}
    for k in cfg:
        if k not in DEFAULT_CFG:
            _fail(f"unknown section '{k}'. Valid: {list(DEFAULT_CFG)}")

    i, q, r, o, rt = (out[s] for s in ("input", "query", "refine", "output", "runtime"))
    if not i["aoi_path"]:
        _fail("input.aoi_path is required")
    if not Path(i["aoi_path"]).expanduser().exists():
        _fail(f"input.aoi_path does not exist: {i['aoi_path']}")
    if not (isinstance(i["country_code"], str) and re.fullmatch(r"[A-Za-z]{2}", i["country_code"])):
        _fail("input.country_code must be a 2-letter ISO code, e.g. 'PK'")
    if not isinstance(i["year"], int) or not 2000 <= i["year"] <= 2100:
        _fail("input.year must be a single integer year, e.g. 2025 (never None)")
    if not 0 <= float(q["bbox_buffer_deg"]) <= 1:
        _fail("query.bbox_buffer_deg must be in [0, 1] degrees")
    if not (isinstance(q["dry_run_rows"], int) and q["dry_run_rows"] > 0):
        _fail("query.dry_run_rows must be a positive integer")
    if r["clip_mode"] not in ("clip", "within", "intersects"):
        _fail("refine.clip_mode must be 'clip', 'within' or 'intersects'")
    if float(r["min_acres"]) < 0:
        _fail("refine.min_acres must be >= 0")
    if r["max_acres"] is not None and float(r["max_acres"]) <= float(r["min_acres"]):
        _fail("refine.max_acres must be > min_acres (or None)")
    if r["confidence_min"] is not None and not 0 <= float(r["confidence_min"]) <= 100:
        _fail("refine.confidence_min must be in [0, 100] or None")
    if not o["out_dir"]:
        _fail("output.out_dir is required")
    bad = set(o["formats"]) - {"gpkg", "parquet"}
    if bad or (not o["formats"] and not o["write_mask"]):
        _fail(f"output.formats must be a subset of ['gpkg', 'parquet'], got {o['formats']}")
    if float(o["mask_res_m"]) <= 0:
        _fail("output.mask_res_m must be > 0")
    if not _MEM_RE.match(str(rt["memory_limit"])):
        _fail("runtime.memory_limit must look like '8GB' or '2048MB'")
    if rt["threads"] is not None and (not isinstance(rt["threads"], int) or rt["threads"] < 1):
        _fail("runtime.threads must be a positive integer or None")
    _warn_memory(rt["memory_limit"])
    return out


def _warn_memory(memory_limit: str) -> None:
    try:
        import psutil
    except ImportError:
        return
    n, unit = float(re.match(r"[\d.]+", memory_limit).group()), memory_limit[-2:].upper()
    req = n * {"KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}.get(unit, 2**30)
    total = psutil.virtual_memory().total
    if req > 0.8 * total:
        log(f"WARNING: runtime.memory_limit={memory_limit} exceeds 80% of this machine's "
            f"{total / 1e9:.0f} GB RAM; lower it or the kernel may be killed")


def run_aoi(ctx: Dict[str, Any], aoi: Dict[str, Any], cfg: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    i, q, r, o, rt = (cfg[s] for s in ("input", "query", "refine", "output", "runtime"))
    paths = output_paths(Path(o["out_dir"]), i["country_code"], i["year"], aoi["name"], q["dry_run"])
    primary = paths[o["formats"][0]] if o["formats"] else paths["mask"]
    if primary.exists() and not o["overwrite"] and not q["dry_run"]:
        log(f"SKIP '{aoi['name']}': {primary.name} exists (set output.overwrite=True to redo)")
        return {"aoi_name": aoi["name"], "skipped": True}

    t: Dict[str, float] = {}
    t0 = time.perf_counter()
    table = ensure_candidates(ctx, aoi, i["country_code"], i["year"],
                              cache_dir=Path(rt["cache_dir"] or Path(o["out_dir"]) / "_cache"),
                              force_refetch=rt["force_refetch"], **q)
    n_cand = table.num_rows
    t["fetch_s"] = round(time.perf_counter() - t0, 1)

    t1 = time.perf_counter()
    gdf = refine(to_gdf(table), aoi, **r)
    del table
    gc.collect()
    t["refine_s"] = round(time.perf_counter() - t1, 1)

    t2 = time.perf_counter()
    cov = coverage_raster(gdf, aoi, **o)
    log(f"Diagnostics '{aoi['name']}':")
    stats = diagnose(gdf, aoi, cov, n_cand)
    t["diagnose_s"] = round(time.perf_counter() - t2, 1)

    t3 = time.perf_counter()
    written = write_outputs(gdf, cov, stats, paths, formats=o["formats"],
                            write_mask_flag=o["write_mask"],
                            explode_multipart=r["explode_multipart"])
    t["write_s"] = round(time.perf_counter() - t3, 1)
    t["total_s"] = round(time.perf_counter() - t0, 1)

    manifest = {
        "pipeline_version": PIPELINE_VERSION, "run_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "config": cfg, "aoi": {k: v for k, v in aoi.items() if k != "union"},
        "partition": ctx.get("uri"), "columns": list(gdf.columns), "stats": stats,
        "timings": t, "outputs": written,
        "versions": {"duckdb": duckdb.__version__, "geopandas": gpd.__version__,
                     "shapely": shapely.__version__, "rasterio": rasterio.__version__},
    }
    paths["manifest"].write_text(json.dumps(manifest, indent=2, default=str))
    log(f"Done '{aoi['name']}' in {t['total_s']}s "
        f"(fetch {t['fetch_s']}s, refine {t['refine_s']}s, diagnose {t['diagnose_s']}s, "
        f"write {t['write_s']}s)")
    del gdf, cov
    gc.collect()
    return {"aoi_name": aoi["name"], "skipped": False, "stats": stats, "outputs": written,
            "manifest": str(paths["manifest"])}


def run_pipeline(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Entry point. One config in, one result dict per AOI out. Safe to re-run:
    finished AOIs are skipped, fetched candidates are cached."""
    cfg = validate_config(cfg)
    aois = load_aois(**cfg["input"], bbox_buffer_deg=cfg["query"]["bbox_buffer_deg"])
    if cfg["query"]["dry_run"]:
        log(f"DRY RUN: at most {cfg['query']['dry_run_rows']} candidates per AOI, "
            "outputs go to _dryrun/, nothing is cached")
    ctx: Dict[str, Any] = {"con": None, "runtime": {k: cfg["runtime"][k]
                                                    for k in ("memory_limit", "threads")}}
    results: List[Dict[str, Any]] = []
    try:
        for aoi in aois:
            log(f"===== AOI {len(results) + 1}/{len(aois)}: {aoi['name']} =====")
            results.append(run_aoi(ctx, aoi, cfg))
    finally:
        if ctx.get("con") is not None:
            ctx["con"].close()
    done = [x for x in results if not x["skipped"]]
    log(f"Pipeline finished: {len(done)} processed, {len(results) - len(done)} skipped")
    return results


def summarize(results: List[Dict[str, Any]]) -> pd.DataFrame:
    """One row per processed AOI with the numbers that matter."""
    cols = ["aoi_name", "n_fields", "coverage_pct", "total_acres", "aoi_acres",
            "acres_median", "pct_under_1_acre", "redundant_area_pct", "confidence_null_pct"]
    rows = [r["stats"] for r in results if not r.get("skipped")]
    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows)
    return df[[c for c in cols if c in df.columns]]
