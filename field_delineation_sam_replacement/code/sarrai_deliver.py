"""
Deliver the finished Sarrai K1 blocks as one area (2026-11-23): joined rasters, image mosaic and two vectors.
  1  join the model's own raster and the K1 final raster of every finished block (join_aoi_raster.py, raster only)
  2  image mosaic of the same blocks (block cores, JPEG GeoTIFF with overviews)
  3  vectors, block by block so memory stays small: the joined final raster is read for the block core + a margin,
     the fields owned by that block (number // 1,000,000 = block position) are taken from the window
       A  conversion only: the raster's pixels turned into polygons, nothing else
       B  the same with the corner step (straight sides, sharp corners), computed with the neighbours in the window
     both appended to one GeoPackage each. Fields cut by the window edge are flagged (column at_window_edge).
Usage: sarrai_deliver.py <area.shp> <work_dir> <out_dir> [--workers 3] [--margin 512]
"""
import argparse, json, math, subprocess, sys, time, warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np, rasterio, geopandas as gpd, shapely
from rasterio.windows import Window
from rasterio.enums import Resampling
warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT / "local_run")); PY = str(ROOT / ".venv/bin/python")
ap = argparse.ArgumentParser(); ap.add_argument("area"); ap.add_argument("work"); ap.add_argument("out"); ap.add_argument("--workers", type=int, default=3); ap.add_argument("--margin", type=int, default=512); ap.add_argument("--skip-join", action="store_true")
a = ap.parse_args(); W, O = Path(a.work), Path(a.out); O.mkdir(parents=True, exist_ok=True); t0 = time.perf_counter(); rep = {}
def say(*x): print(time.strftime("%H:%M:%S"), *x, flush=True)
plan = gpd.read_file(W / "blocks_plan.gpkg"); done = sorted(p.stem for p in (W / "stages" / "final").glob("*.tif") if ".part" not in p.name); blocks = ",".join(done)
(O / "_blocks_in_this_delivery.txt").write_text(blocks + "\n"); say(len(done), "finished blocks")
F = O / "2_K1_FINAL_instance-ids.tif"
if not a.skip_join:
    for st, nm in (("model", "1_MODEL-OWN-MASK_conf0.05"), ("final", "2_K1_FINAL")):
        r = subprocess.run([PY, "-W", "ignore", str(ROOT / "local_run/join_aoi_raster.py"), a.area, str(W), st, str(O / nm), "--crop", "--blocks", blocks], capture_output=True, text=True)
        if r.returncode != 0: raise SystemExit(r.stdout[-500:] + r.stderr[-800:])
        rep[nm] = json.loads(r.stdout.strip().splitlines()[-1]); say("joined", nm, {k: rep[nm][k] for k in ("fields", "field_acres", "seconds")})
    ref = rasterio.open(F); res = ref.transform.a
    prof = dict(driver="GTiff", width=ref.width, height=ref.height, count=3, dtype="uint8", crs=ref.crs, transform=ref.transform, tiled=True, blockxsize=512, blockysize=512, compress="jpeg", photometric="ycbcr", jpeg_quality=90, BIGTIFF="YES", SPARSE_OK="TRUE")
    with rasterio.open(O / "0_IMAGE_zoom19-shrunk-to-zoom18.tif", "w", **prof) as o:
        for r in plan[plan.block.isin(done)].itertuples():
            with rasterio.open(W / "images" / f"{r.block}.tif") as d:
                x0, y0, x1, y1 = r.geometry.bounds; sc, sr = round((x0 - d.transform.c) / res), round((d.transform.f - y1) / res); cw, ch = round((x1 - x0) / res), round((y1 - y0) / res)
                o.write(d.read(window=Window(sc, sr, cw, ch)), window=Window(round((x0 - ref.transform.c) / res), round((ref.transform.f - y1) / res), cw, ch))
    with rasterio.open(O / "0_IMAGE_zoom19-shrunk-to-zoom18.tif", "r+") as d: d.build_overviews([f for f in (2, 4, 8, 16, 32, 64, 128) if min(d.width, d.height) // f >= 256], Resampling.average)
    say("image mosaic done")

def one_block(args):
    pos, bounds, margin = args
    import numpy as np, rasterio, geopandas as gpd, shapely, math
    from rasterio.features import shapes
    from rasterio.windows import Window
    from da_regularize_a import regularize
    with rasterio.open(F) as d:
        tr = d.transform; res = tr.a; x0, y0, x1, y1 = bounds
        c0, r0 = round((x0 - tr.c) / res) - margin, round((tr.f - y1) / res) - margin; c1, r1 = round((x1 - tr.c) / res) + margin, round((tr.f - y0) / res) + margin
        c0, r0, c1, r1 = max(c0, 0), max(r0, 0), min(c1, d.width), min(r1, d.height); w = Window(c0, r0, c1 - c0, r1 - r0); x = d.read(1, window=w); wt = d.window_transform(w); crs = d.crs
    if not (x > 0).any(): return None
    lat = math.degrees(2 * math.atan(math.exp((wt.f - x.shape[0] / 2 * res) / 6378137.0)) - math.pi / 2); lat_k = math.cos(math.radians(lat)); k = 1 / lat_k
    parts = {}
    for g, v in shapes(x, mask=x > 0, transform=wt, connectivity=4): parts.setdefault(int(v), []).append(shapely.geometry.shape(g))
    ids = np.array(sorted(parts), dtype=np.int64); geoms = [parts[i][0] if len(parts[i]) == 1 else shapely.union_all(parts[i]) for i in ids]
    edge = set(np.unique(np.concatenate([x[0], x[-1], x[:, 0], x[:, -1]])).tolist())
    g = gpd.GeoDataFrame({"id": ids}, geometry=geoms, crs=crs); bad = ~g.is_valid
    if bad.any(): g.loc[bad, "geometry"] = shapely.make_valid(g.geometry[bad].values, method="structure")
    own = (g.id // 1000000) == pos
    A = g[own].copy(); A["acres"] = (A.area * lat_k ** 2 / 4046.8564).round(4); A["at_window_edge"] = A.id.isin(edge)
    P = {"tol": 1.5 * k, "lmin": 5.0 * k, "node_r": 2.5 * k, "dmax": 4.0 * k, "trim": 1.0 * k, "amin": 35.0, "chamfer_rel": 0.4, "chamfer_max": 15.0 * k}
    c, _ = regularize(g, P); B = c[c.id.isin(set(A.id))].copy(); B["acres"] = (B.area * lat_k ** 2 / 4046.8564).round(4); B["at_window_edge"] = B.id.isin(edge)
    return A[["id", "acres", "at_window_edge", "geometry"]], B[["id", "acres", "at_window_edge", "geometry"]]

VA, VB = O / "3_K1_FINAL-VECTOR_conversion-only.gpkg", O / "4_K1_FINAL-VECTOR_with-corner-step.gpkg"
for p in (VA, VB): p.unlink(missing_ok=True)
jobs = [(int(r.Index) + 1, r.geometry.bounds, a.margin) for r in plan.itertuples() if r.block in set(done)]
nA = nB = 0; acA = acB = 0.0; edge_n = 0; t1 = time.perf_counter()
with ProcessPoolExecutor(a.workers) as ex:
    for k_, res_ in enumerate(ex.map(one_block, jobs), 1):
        if res_ is None: continue
        A, B = res_
        A.to_file(VA, driver="GPKG", layer=VA.stem, engine="pyogrio", append=VA.exists()); B.to_file(VB, driver="GPKG", layer=VB.stem, engine="pyogrio", append=VB.exists())
        nA += len(A); nB += len(B); acA += A.acres.sum(); acB += B.acres.sum(); edge_n += int(A.at_window_edge.sum())
        if k_ % 20 == 0: say(f"vectors: {k_}/{len(jobs)} blocks, {nA} fields, {time.perf_counter() - t1:.0f} s")
rep["vector_conversion"] = {"fields": nA, "acres": round(acA, 1)}; rep["vector_corner_step"] = {"fields": nB, "acres": round(acB, 1)}; rep["fields_cut_by_window_edge"] = edge_n
rep["seconds"] = round(time.perf_counter() - t0); (O / "_report.json").write_text(json.dumps(rep, indent=2, default=str)); say(json.dumps(rep, default=str))
