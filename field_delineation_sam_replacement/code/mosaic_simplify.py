"""
Join the finished blocks' conversion-only field vectors (deliver/vector_conversion) into ONE GeoPackage with fewer
vertices (2026-12-03). Vertex reduction = shapely.coverage_simplify per block: shared edges between touching fields are
simplified once, so no overlaps or gaps are created inside a block (per-polygon simplify made 2,000 overlaps per block).
Streams block by block, so memory stays low while a run is going.
Usage: mosaic_simplify.py <work_dir> <out.gpkg> [--tol 2.5] [--crs 4326]   (simplify in EPSG:3857 metres, then reproject)
Measured on Mirpurkhas r05_c05: tol 2.5 keeps 21% of vertices, area +0.03%, 0 overlaps, no visible change on the image.
"""
import argparse, time
from pathlib import Path
import geopandas as gpd, shapely
ap = argparse.ArgumentParser(); ap.add_argument("work"); ap.add_argument("out"); ap.add_argument("--tol", type=float, default=2.5); ap.add_argument("--crs", type=int, default=4326, help="output CRS (the person wants EPSG:4326, 2026-12-03)"); a = ap.parse_args()
fs = sorted(f for f in (Path(a.work) / "deliver/vector_conversion").glob("*.gpkg") if ".part" not in f.name)
out = Path(a.out); out.unlink(missing_ok=True); n = v0 = v1 = 0; ac = 0.0; t0 = time.time()
for i, f in enumerate(fs):
    g = gpd.read_file(f, engine="pyogrio")
    if len(g) == 0: continue
    v0 += int(shapely.get_num_coordinates(g.geometry.values).sum())
    g["geometry"] = shapely.make_valid(shapely.coverage_simplify(g.geometry.values, a.tol))
    g = g[~g.geometry.is_empty].to_crs(a.crs); v1 += int(shapely.get_num_coordinates(g.geometry.values).sum())
    g.to_file(out, driver="GPKG", layer=out.stem, engine="pyogrio", append=out.exists()); n += len(g); ac += float(g.acres.sum())
    if i % 100 == 0: print(f"{i}/{len(fs)} blocks", flush=True)
print(f"blocks {len(fs)} | fields {n} | acres {ac:.1f} | vertices {v0} -> {v1} ({v1 / max(v0, 1):.0%}) | {time.time() - t0:.0f} s")
