"""
The model's OWN raster mask for a whole area (not rebuilt from polygons).

The repo keeps its instance raster only in memory; with the environment variable DA_DUMP_DIR set, our local
change in candidates/Delineate-Anything/methods/main/PolygonizationWorker.py writes it out piece by piece.
This script, for an area already run with run_aoi_blocks.py (images in <src_out>/blocks_images):
  phase 1  runs the model again on every block with DA_DUMP_DIR set and joins the pieces into
           <out>/blocks_model_masks/instances_<block>.tif (the model's own numbers; 0 = no field). Resumable.
  phase 2  joins the blocks: a field is taken from the block whose core holds its centre of mass (and whose
           centre lies inside the area), the same ownership rule as mosaic_aoi_blocks.py; where two blocks
           claim a pixel, the block whose core it is wins. Number = block position * 100000 + the model's number.
           Written window by window at full resolution, with overviews.
Usage: aoi_model_own_mask.py <area.shp> <name> <src_out> <out> <final_prefix> [--halo 2] [--zoom 18] [--phase 1|2|both]
"""
import argparse, glob, json, math, os, shutil, subprocess, sys, time, warnings
from pathlib import Path
import geopandas as gpd, numpy as np, rasterio, shapely
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.windows import Window
warnings.filterwarnings("ignore")
ap = argparse.ArgumentParser(); ap.add_argument("area"); ap.add_argument("name"); ap.add_argument("src_out"); ap.add_argument("out"); ap.add_argument("final")
ap.add_argument("--halo", type=int, default=2); ap.add_argument("--zoom", type=int, default=18); ap.add_argument("--phase", default="both"); a = ap.parse_args()
ROOT = Path(__file__).resolve().parent.parent; SRC = ROOT / a.src_out; OUT = ROOT / a.out; BM = OUT / "blocks_model_masks"; BM.mkdir(parents=True, exist_ok=True)
PY = str(ROOT / ".venv" / "bin" / "python"); plan = gpd.read_file(SRC / "blocks_plan.gpkg"); res = 2 * math.pi * 6378137.0 / (2 ** a.zoom * 256); H = a.halo * 256
if a.phase in ("1", "both"):
    for bl in plan.itertuples():
        dst = BM / f"instances_{bl.block}.tif"
        if dst.exists(): continue
        t0 = time.perf_counter(); img = next((SRC / "blocks_images").glob(f"block_{bl.block}_google_z*.tif")); site = f"{a.name}_{bl.block}"; sd = ROOT / "candidates" / "da_blocks" / a.name / site
        shutil.rmtree(sd, ignore_errors=True); pieces = sd / "pieces"; pieces.mkdir(parents=True)
        r = subprocess.run(["timeout", "900", PY, str(ROOT / "local_run" / "da_run_site.py"), site, str(img), "--sites-dir", f"da_blocks/{a.name}", "--viz-dir", f"candidates/da_blocks/{a.name}/_viz", "--no-post"],
                           capture_output=True, text=True, env={**os.environ, "DA_DUMP_DIR": str(pieces)})
        fs = sorted(glob.glob(str(pieces / "*.tif")))
        if r.returncode != 0 or not fs: print(bl.block, "FAILED", (r.stdout + r.stderr)[-200:], flush=True); continue
        with rasterio.open(img) as ref: h, w, tr, crs = ref.height, ref.width, ref.transform, ref.crs
        big = np.zeros((h + 1024, w + 1024), np.int32); inv = ~tr
        for f in fs:
            with rasterio.open(f) as d: x = d.read(1); c, rr = inv * (d.transform.c, d.transform.f); c, rr = int(round(c)), int(round(rr)); big[rr:rr + x.shape[0], c:c + x.shape[1]] = x
        with rasterio.open(dst, "w", driver="GTiff", width=w, height=h, count=1, dtype="int32", crs=crs, transform=tr, compress="deflate", tiled=True) as o: o.write(big[:h, :w], 1)
        n = len(np.unique(big[:h, :w])) - 1; shutil.rmtree(sd, ignore_errors=True); shutil.rmtree(ROOT / "candidates" / "da_blocks" / a.name / "_viz", ignore_errors=True)
        print(bl.block, "ok", n, "instances", round(time.perf_counter() - t0), "s", flush=True)
if a.phase in ("2", "both"):
    t0 = time.perf_counter(); au = gpd.read_file(a.area).to_crs(3857).geometry.union_all(); shapely.prepare(au); b = plan.total_bounds
    W, Hh = int(round((b[2] - b[0]) / res)), int(round((b[3] - b[1]) / res)); gtr = from_origin(b[0], b[3], res, res); OW = BM / "_owned"; OW.mkdir(exist_ok=True); info = []; rep = {"blocks": 0, "instances_owned": 0}
    for bl in plan.itertuples():                                   # 2a: per block, keep only the instances this block owns, with area-wide numbers
        f = BM / f"instances_{bl.block}.tif"
        if not f.exists(): continue
        with rasterio.open(f) as d: x = d.read(1); tr = d.transform; prof = d.profile
        x0, y0, x1, y1 = bl.geometry.bounds; c0, r0 = round((x0 - tr.c) / res), round((tr.f - y1) / res); cw, ch = round((x1 - x0) / res), round((y1 - y0) / res)
        m = x > 1; lab = x[m]; rr, cc = np.nonzero(m); n = int(x.max()) + 1; cnt = np.bincount(lab, minlength=n).astype(float); cnt[cnt == 0] = 1
        mr = np.bincount(lab, weights=rr, minlength=n) / cnt; mc = np.bincount(lab, weights=cc, minlength=n) / cnt
        own = (mr >= r0) & (mr < r0 + ch) & (mc >= c0) & (mc < c0 + cw) & shapely.contains_xy(au, tr.c + (mc + 0.5) * res, tr.f - (mr + 0.5) * res); own[:2] = False
        gid = np.where(own, (bl.Index + 1) * 100000 + np.arange(n), 0).astype(np.int32); y = gid[np.clip(x, 0, None)]; y[x < 0] = 0
        with rasterio.open(OW / f"{bl.block}.tif", "w", **prof) as o: o.write(y, 1)
        info.append((bl.block, round((tr.c - b[0]) / res), round((b[3] - tr.f) / res), x.shape[1], x.shape[0], round((x0 - b[0]) / res), round((b[3] - y1) / res), cw, ch)); rep["blocks"] += 1; rep["instances_owned"] += int(own.sum())
    names = {"ids": a.final + "_instance-ids.tif", "bin": a.final + "_binary.tif"}
    prof = dict(driver="GTiff", width=W, height=Hh, count=1, crs="EPSG:3857", transform=gtr, tiled=True, blockxsize=512, blockysize=512, compress="deflate", predictor=2, BIGTIFF="IF_SAFER")
    ds = {k: rasterio.open(p, "w", **{**prof, "dtype": "int32" if k == "ids" else "uint8"}) for k, p in names.items()}; fp = 0; step = 4096
    for R0 in range(0, Hh, step):                                  # 2b: output windows; the block whose core this is goes first
        for C0 in range(0, W, step):
            h, w = min(step, Hh - R0), min(step, W - C0); out = np.zeros((h, w), np.int32)
            cand = [i for i in info if i[1] < C0 + w and i[1] + i[3] > C0 and i[2] < R0 + h and i[2] + i[4] > R0]
            cand.sort(key=lambda i: not (i[5] < C0 + w and i[5] + i[7] > C0 and i[6] < R0 + h and i[6] + i[8] > R0))
            for blk, ic, ir, iw, ih, *_ in cand:
                a0, a1, b0_, b1 = max(R0, ir), min(R0 + h, ir + ih), max(C0, ic), min(C0 + w, ic + iw)
                with rasterio.open(OW / f"{blk}.tif") as d: y = d.read(1, window=Window(b0_ - ic, a0 - ir, b1 - b0_, a1 - a0))
                v = out[a0 - R0:a1 - R0, b0_ - C0:b1 - C0]; e = (v == 0) & (y > 0); v[e] = y[e]
            ds["ids"].write(out, 1, window=Window(C0, R0, w, h)); ds["bin"].write(((out > 0) * 255).astype(np.uint8), 1, window=Window(C0, R0, w, h)); fp += int((out > 0).sum())
        print("rows", R0, round(time.perf_counter() - t0), "s", flush=True)
    for d in ds.values(): d.close()
    for p in names.values():
        with rasterio.open(p, "r+") as d: d.build_overviews([2, 4, 8, 16, 32, 64], Resampling.nearest)
    shutil.rmtree(OW, ignore_errors=True); rep.update(width_px=W, height_px=Hh, field_pixels=fp, share_field=round(fp / (W * Hh), 4), seconds=round(time.perf_counter() - t0, 1))
    Path(a.final + "_report.json").write_text(json.dumps(rep, indent=2)); print(json.dumps(rep))
