"""
Sarrai test (2026-11-20): the model leaves areas empty and the fields are small. Variants of the model settings on one
block (zoom-19-shrunk image), compared on the model's own raster: how much ground becomes field, how many fields, sizes.
Plus a 'gap fill': the low-confidence run's fields are added only where the base run has nothing (raster operation).
Usage: eval_sarrai_missing.py <image.tif> <work_dir>
"""
import glob, json, os, subprocess, sys, time
from pathlib import Path
import numpy as np, rasterio
ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT / "local_run")); PY = str(ROOT / ".venv/bin/python")
from raster_sieve import pixel_acres
img, work = Path(sys.argv[1]), Path(sys.argv[2])
V = {"base_c012_i416": ["--conf", "0.12", "--pred", "imgsz=416"], "c005_i416": ["--conf", "0.05", "--pred", "imgsz=416"], "c003_i416": ["--conf", "0.03", "--pred", "imgsz=416"],
     "c012_i512": ["--conf", "0.12", "--pred", "imgsz=512"], "c012_i640": ["--conf", "0.12", "--pred", "imgsz=640"], "c005_i512": ["--conf", "0.05", "--pred", "imgsz=512"]}
with rasterio.open(img) as d: prof = dict(driver="GTiff", width=d.width, height=d.height, count=1, dtype="int32", crs=d.crs, transform=d.transform, compress="deflate"); pxac = pixel_acres(d); inv = ~d.transform; H, W = d.height, d.width
def run(name, args):
    out = work / f"{name}.tif"
    if out.exists(): return rasterio.open(out).read(1)
    pieces = work / f"_p_{name}"; pieces.mkdir(exist_ok=True); [os.remove(f) for f in glob.glob(str(pieces / "*.tif"))]; t0 = time.perf_counter()
    r = subprocess.run([PY, str(ROOT / "local_run/da_run_site.py"), f"t_{name}", str(img), "--sites-dir", "da_blocks/sarrai/_tests", "--viz-dir", "candidates/da_blocks/sarrai/_tests/_viz", "--mask-only", *args], capture_output=True, text=True, env={**os.environ, "DA_DUMP_DIR": str(pieces)})
    if r.returncode != 0: print(name, "FAILED", (r.stdout + r.stderr)[-300:], flush=True); return None
    big = np.zeros((H + 1024, W + 1024), np.int32)
    for f in sorted(glob.glob(str(pieces / "*.tif"))):
        with rasterio.open(f) as d: x = d.read(1); c, rr = inv * (d.transform.c, d.transform.f); c, rr = int(round(c)), int(round(rr)); big[rr:rr + x.shape[0], c:c + x.shape[1]] = x
    a = np.where(big[:H, :W] >= 2, big[:H, :W], 0)
    with rasterio.open(out, "w", **prof) as o: o.write(a, 1)
    print(name, "model", round(time.perf_counter() - t0), "s", flush=True); return a
def stats(a):
    c = np.bincount(a.ravel())[2:] if a.max() > 1 else np.array([0]); c = c[c > 0] * pxac
    return {"fields": int(len(c)), "field_share": round(float((a > 0).mean()), 4), "field_acres": round(float(c.sum()), 1), "median_ac": round(float(np.median(c)), 3) if len(c) else 0, "under_0.1ac": int((c < 0.1).sum()), "under_0.05ac": int((c < 0.05).sum())}
R = {}
for n, args in V.items():
    a = run(n, args)
    if a is not None: R[n] = a; print(n, json.dumps(stats(a)), flush=True)
base = R["base_c012_i416"]
for low in ("c003_i416", "c005_i416", "c005_i512"):
    if low not in R: continue
    lo = R[low]; out = base.copy(); n = int(lo.max()) + 1; tot = np.bincount(lo.ravel(), minlength=n); free = np.bincount(lo[base == 0].ravel(), minlength=n)
    take = (tot > 0) & (free >= 0.8 * tot); take[0] = False; add = take[lo] & (base == 0); out[add] = lo[add] + int(base.max()) + 1
    with rasterio.open(work / f"gapfill_base+{low}.tif", "w", **prof) as o: o.write(out, 1)
    print(f"gapfill_base+{low}", json.dumps({**stats(out), "fields_added": int(take.sum()), "acres_added": round(float(add.sum() * pxac), 1)}), flush=True)
