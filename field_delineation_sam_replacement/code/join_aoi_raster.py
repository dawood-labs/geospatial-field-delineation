"""
Join the per-block instance rasters of run_aoi_raster.py into ONE raster for the whole area, on the raster (no vector).

Blocks overlap by their margins, so a field near a block edge exists in two or more blocks. Rule (the same idea as
mosaic_aoi_blocks.py, done with pixels): a field is taken from the block whose core holds its centre of mass, and
only if that centre lies inside the area; where two blocks still claim a pixel, the block whose core it is wins.
Field number = block position (from 1) * 1000000 (100000 before 2026-11-20) + the field's number inside its block; 0 = no field.
Written window by window at full resolution (sparse where there is no block), with overviews. Pixel counts per
field are saved (<out_prefix>_pixels.npy: column 0 = number, column 1 = pixels) so areas need no vector work.

Usage: join_aoi_raster.py <area.shp|gpkg> <work_dir> <stage> <out_prefix> [--zoom 18] [--halo 2] [--only-finished]
  <stage> = model (the raw model raster in <work>/raw) or filter | strips | sieve | nooks | final (<work>/stages/<stage>)
"""
import argparse, json, math, shutil, sys, time, warnings
from pathlib import Path
import geopandas as gpd, numpy as np, rasterio, shapely
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.windows import Window
warnings.filterwarnings("ignore")
ap = argparse.ArgumentParser(); ap.add_argument("area"); ap.add_argument("work"); ap.add_argument("stage"); ap.add_argument("out")
ap.add_argument("--zoom", type=int, default=18); ap.add_argument("--halo", type=int, default=2); ap.add_argument("--no-overviews", action="store_true"); ap.add_argument("--crop", action="store_true"); ap.add_argument("--blocks", help="comma-separated block names to use (default: every block that has a file)"); a = ap.parse_args()
WORK = Path(a.work); t0 = time.perf_counter(); res = 2 * math.pi * 6378137.0 / (2 ** a.zoom * 256); plan = gpd.read_file(WORK / "blocks_plan.gpkg")
au = gpd.read_file(a.area).to_crs(3857).geometry.union_all(); shapely.prepare(au); b = plan.total_bounds
src = (lambda blk: WORK / "raw" / f"instances_{blk}.tif") if a.stage == "model" else (lambda blk: WORK / "stages" / a.stage / f"{blk}.tif")
if a.blocks: plan = plan[plan.block.isin(a.blocks.split(","))]
if a.crop:                                                     # only the part of the area that is finished: grid cut to those blocks (+ margin)
    fb = plan[[src(x).exists() for x in plan.block]].total_bounds; m_ = a.halo * 256 * res; b = [fb[0] - m_, fb[1] - m_, fb[2] + m_, fb[3] + m_]
W, H = int(round((b[2] - b[0]) / res)), int(round((b[3] - b[1]) / res)); gtr = from_origin(b[0], b[3], res, res)
OW = WORK / f"_owned_{a.stage}"; shutil.rmtree(OW, ignore_errors=True); OW.mkdir(); info = []; rep = {"stage": a.stage, "blocks_in_plan": len(plan), "blocks_found": 0, "fields_owned": 0}
for bl in plan.itertuples():                                   # pass 1: per block keep only the fields this block owns, with area-wide numbers
    f = src(bl.block)
    if not f.exists(): continue
    with rasterio.open(f) as d: x = d.read(1); tr = d.transform; prof = d.profile
    x = np.where(x >= 2, x, 0); n = int(x.max()) + 1; assert n < 1000000, f"{bl.block}: field numbers reach {n}"
    x0, y0, x1, y1 = bl.geometry.bounds; c0, r0 = round((x0 - tr.c) / res), round((tr.f - y1) / res); cw, ch = round((x1 - x0) / res), round((y1 - y0) / res)
    m = x > 0; lab = x[m]; rr, cc = np.nonzero(m); cnt = np.bincount(lab, minlength=n).astype(float); has = cnt > 0; cnt[~has] = 1
    mr = np.bincount(lab, weights=rr, minlength=n) / cnt; mc = np.bincount(lab, weights=cc, minlength=n) / cnt
    own = has & (mr >= r0) & (mr < r0 + ch) & (mc >= c0) & (mc < c0 + cw) & shapely.contains_xy(au, tr.c + (mc + 0.5) * res, tr.f - (mr + 0.5) * res)
    gid = np.where(own, (bl.Index + 1) * 1000000 + np.arange(n), 0).astype(np.int32); y = gid[x]
    with rasterio.open(OW / f"{bl.block}.tif", "w", **{**prof, "dtype": "int32"}) as o: o.write(y, 1)
    info.append((bl.block, round((tr.c - b[0]) / res), round((b[3] - tr.f) / res), x.shape[1], x.shape[0], round((x0 - b[0]) / res), round((b[3] - y1) / res), cw, ch)); rep["blocks_found"] += 1; rep["fields_owned"] += int(own.sum())
print(f"pass 1 done: {rep['blocks_found']} blocks, {rep['fields_owned']} fields owned, {time.perf_counter() - t0:.0f} s", flush=True)
names = {"ids": a.out + "_instance-ids.tif", "bin": a.out + "_binary.tif"}
prof = dict(driver="GTiff", width=W, height=H, count=1, crs="EPSG:3857", transform=gtr, tiled=True, blockxsize=512, blockysize=512, compress="deflate", predictor=2, BIGTIFF="YES", SPARSE_OK="TRUE")
ds = {k: rasterio.open(p, "w", **{**prof, "dtype": "int32" if k == "ids" else "uint8"}) for k, p in names.items()}; step = 4096; counts = {}; fp = 0
for R0 in range(0, H, step):                                    # pass 2: output windows; the block whose core this is goes first
    for C0 in range(0, W, step):
        h, w = min(step, H - R0), min(step, W - C0)
        cand = [i for i in info if i[1] < C0 + w and i[1] + i[3] > C0 and i[2] < R0 + h and i[2] + i[4] > R0]
        if not cand: continue
        cand.sort(key=lambda i: not (i[5] < C0 + w and i[5] + i[7] > C0 and i[6] < R0 + h and i[6] + i[8] > R0)); out = np.zeros((h, w), np.int32)
        for blk, ic, ir, iw, ih, *_ in cand:
            a0, a1, b0_, b1 = max(R0, ir), min(R0 + h, ir + ih), max(C0, ic), min(C0 + w, ic + iw)
            with rasterio.open(OW / f"{blk}.tif") as d: y = d.read(1, window=Window(b0_ - ic, a0 - ir, b1 - b0_, a1 - a0))
            v = out[a0 - R0:a1 - R0, b0_ - C0:b1 - C0]; e = (v == 0) & (y > 0); v[e] = y[e]
        if not out.any(): continue
        ds["ids"].write(out, 1, window=Window(C0, R0, w, h)); ds["bin"].write(((out > 0) * 255).astype(np.uint8), 1, window=Window(C0, R0, w, h))
        u, c = np.unique(out[out > 0], return_counts=True); fp += int(c.sum())
        for k, v in zip(u.tolist(), c.tolist()): counts[k] = counts.get(k, 0) + v
    print("rows", R0, "of", H, round(time.perf_counter() - t0), "s", flush=True)
for d in ds.values(): d.close()
if not a.no_overviews:
    for p in names.values():
        with rasterio.open(p, "r+") as d: d.build_overviews([f for f in (2, 4, 8, 16, 32, 64, 128) if min(W, H) // f >= 256], Resampling.nearest)
shutil.rmtree(OW, ignore_errors=True)
tab = np.array(sorted(counts.items()), dtype=np.int64).reshape(-1, 2); np.save(a.out + "_pixels.npy", tab)
lat = math.degrees(2 * math.atan(math.exp(((b[1] + b[3]) / 2) / 6378137.0)) - math.pi / 2); pxac = (res * math.cos(math.radians(lat))) ** 2 / 4046.8564
rep.update(width_px=W, height_px=H, fields=int(len(tab)), field_pixels=fp, pixel_acres=pxac, field_acres=round(fp * pxac, 1), median_field_acres=round(float(np.median(tab[:, 1]) * pxac), 3) if len(tab) else 0,
           largest_field_acres=round(float(tab[:, 1].max() * pxac), 1) if len(tab) else 0, seconds=round(time.perf_counter() - t0, 1))
Path(a.out + "_report.json").write_text(json.dumps(rep, indent=2)); print(json.dumps(rep))
