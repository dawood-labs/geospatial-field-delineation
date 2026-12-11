"""
K1 on chosen Sarrai blocks (2026-11-20): zoom 19 image averaged to the zoom 18 grid, model at confidence 0.05 (its own
raster), then the big-blob rule (raster_ops.big_blob_rule) and every separate piece of a field number made its own field
(raster_ops.split_pieces, added 2026-11-20 at the person's request). Blocks joined on the raster, vectorized once.
Usage: k1_blocks.py <area.shp> <work_dir> <out_dir> <block,block,...>
"""
import json, shutil, subprocess, sys, time
from pathlib import Path
import numpy as np, rasterio
ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT / "local_run")); PY = str(ROOT / ".venv/bin/python")
from raster_ops import big_blob_rule, split_pieces
from raster_sieve import pixel_acres
area, W, O, blocks = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]; O.mkdir(parents=True, exist_ok=True); t0 = time.perf_counter()
def run(*a): r = subprocess.run([PY, "-W", "ignore", *map(str, a)], capture_output=True, text=True); print(r.stdout.strip()[-600:], r.stderr.strip()[-300:] if r.returncode else "", flush=True); return r
run(ROOT / "local_run/run_aoi_raster.py", area, "sarrai_k1", W, "--role", "model", "--source", "z19down", "--conf", "0.05", "--only", blocks)
(W / "stages" / "k1").mkdir(parents=True, exist_ok=True); rep = {}
for b in blocks.split(","):
    with rasterio.open(W / "raw" / f"instances_{b}.tif") as d: x = d.read(1); prof = d.profile; pxac = pixel_acres(d)
    img = W / "img_tmp" / f"{b}.tif"
    with rasterio.open(img) as d: rgb = np.ascontiguousarray(d.read([1, 2, 3]).transpose(1, 2, 0)); ip = d.profile
    lab = np.where(x >= 2, x, 0).astype(np.int32); out, lim, gone = big_blob_rule(lab, rgb, pxac)
    out, n_split = split_pieces(out)                         # a field number covering separate pieces: every piece becomes its own field
    cnt = np.bincount(out.ravel()); tiny = cnt * pxac < 0.02; tiny[0] = False             # the repo's own minimum area (minimum_area_m2 = 81 = 0.02 acre),
    n_tiny = int((tiny & (cnt > 0)).sum()); out[tiny[out]] = 0                              # which it applies to its polygons; we skip its polygons, so apply it here
    with rasterio.open(W / "stages" / "k1" / f"{b}.tif", "w", **{**prof, "dtype": "int32"}) as o: o.write(out, 1)
    with rasterio.open(W / "images" / f"{b}.tif", "w", driver="GTiff", width=ip["width"], height=ip["height"], count=3, dtype="uint8", crs=ip["crs"], transform=ip["transform"], tiled=True, blockxsize=512, blockysize=512, compress="jpeg", photometric="ycbcr", jpeg_quality=90) as o: o.write(rgb.transpose(2, 0, 1))
    rep[b] = {"model_fields": int(len(np.unique(lab)) - 1), "blob_limit_acres": round(lim, 2), "blobs_removed": len(gone), "blob_acres": round(sum(g[0] for g in gone), 1), "pieces_split_off": n_split, "under_0.02ac_removed": n_tiny, "fields_after": int(len(np.unique(out)) - 1)}
    print(b, json.dumps(rep[b]), flush=True)
for st, nm in (("model", "2_MODEL-OWN-MASK_conf0.05"), ("k1", "3_K1_FINAL_after-big-blob-rule")):
    r = run(ROOT / "local_run/join_aoi_raster.py", area, W, st, O / nm, "--crop", "--blocks", blocks); rep[nm] = json.loads(r.stdout.strip().splitlines()[-1])
ref = rasterio.open(O / "2_MODEL-OWN-MASK_conf0.05_instance-ids.tif"); res = ref.transform.a
import geopandas as gpd
from rasterio.windows import Window
from rasterio.enums import Resampling
plan = gpd.read_file(W / "blocks_plan.gpkg"); prof = dict(driver="GTiff", width=ref.width, height=ref.height, count=3, dtype="uint8", crs=ref.crs, transform=ref.transform, tiled=True, blockxsize=512, blockysize=512, compress="jpeg", photometric="ycbcr", jpeg_quality=90, BIGTIFF="YES")
with rasterio.open(O / "1_IMAGE_zoom19-shrunk-to-zoom18.tif", "w", **prof) as o:
    for r in plan[plan.block.isin(blocks.split(","))].itertuples():
        with rasterio.open(W / "images" / f"{r.block}.tif") as d:
            x0, y0, x1, y1 = r.geometry.bounds; sc, sr = round((x0 - d.transform.c) / res), round((d.transform.f - y1) / res); cw, ch = round((x1 - x0) / res), round((y1 - y0) / res)
            o.write(d.read(window=Window(sc, sr, cw, ch)), window=Window(round((x0 - ref.transform.c) / res), round((ref.transform.f - y1) / res), cw, ch))
with rasterio.open(O / "1_IMAGE_zoom19-shrunk-to-zoom18.tif", "r+") as d: d.build_overviews([2, 4, 8, 16], Resampling.average)
r = run(ROOT / "local_run/raster_to_vector_big.py", O / "3_K1_FINAL_after-big-blob-rule_instance-ids.tif", O / "3_K1_FINAL_after-big-blob-rule_pixels.npy", O / "4_K1_FINAL-VECTOR_conversion-only.gpkg", "--corners", O / "5_K1_FINAL-VECTOR_with-corner-step.gpkg")
rep["vector"] = json.loads(r.stdout.strip().splitlines()[-1]); rep["seconds"] = round(time.perf_counter() - t0); (O / "_report.json").write_text(json.dumps(rep, indent=2)); print(json.dumps(rep), flush=True)
