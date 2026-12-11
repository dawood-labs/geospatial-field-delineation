"""
Techniques tried on ONE block (2026-11-20, Sarrai r00_c15, where the person sees the problems: areas left empty,
small fields, one big polygon over mixed ground). Everything on the raster; each result is vectorized once.
  A  zoom 18 image, current settings (from the main Sarrai run)
  B  zoom 19 shrunk, current settings (conf 0.12) + confidence map
  C  conf 0.05         D  conf 0.03
  E  gap fill: B + the conf 0.05 fields that lie on ground empty in B      F  the same with conf 0.03
  G  big-blob rule on B: a field over 20 x the block's median field AND (busy ground OR tile-like rectangle) is removed
  H  G, then gap fill with conf 0.05 (the removed blob's ground can take the real small fields found at low confidence)
  I  H + all raster cleaning stages (sieve 0.1 acre)        J  H + all raster cleaning stages (sieve 0.05 acre)
Usage: eval_block_techniques.py <z19down_image.tif> <z18_raw_instances.tif> <out_dir>
"""
import glob, json, os, subprocess, sys, time
from pathlib import Path
import cv2, numpy as np, rasterio
from scipy.ndimage import find_objects
ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT / "local_run")); PY = str(ROOT / ".venv/bin/python")
from raster_sieve import pixel_acres
from raster_ops import clean_block
img_p, z18_p, O = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]); O.mkdir(parents=True, exist_ok=True); W_ = O / "_work"; W_.mkdir(exist_ok=True)
with rasterio.open(img_p) as d: rgb = np.ascontiguousarray(d.read([1, 2, 3]).transpose(1, 2, 0)); prof = dict(driver="GTiff", width=d.width, height=d.height, count=1, crs=d.crs, transform=d.transform, compress="deflate"); pxac = pixel_acres(d); inv = ~d.transform; H, W = d.height, d.width
px_m = (pxac * 4046.86) ** 0.5; R = {}; log = open(O / "results.txt", "w")
def say(*a):
    s = " ".join(str(x) for x in a); print(s, flush=True); log.write(s + "\n"); log.flush()
def model(name, conf, confmap=False):
    out = W_ / f"{name}.tif"
    if out.exists(): return rasterio.open(out).read(1)
    pieces = W_ / f"p_{name}"; pieces.mkdir(exist_ok=True); [os.remove(f) for f in glob.glob(str(pieces / "*.tif"))]; env = {**os.environ, "DA_DUMP_DIR": str(pieces)}; extra = []
    if confmap: env["DA_CONF_DIR"] = str(W_); extra = ["--set", "passes.0.batch_size=2"]
    t0 = time.perf_counter(); r = subprocess.run([PY, str(ROOT / "local_run/da_run_site.py"), f"bt_{name}", str(img_p), "--sites-dir", "da_blocks/sarrai/_tests", "--viz-dir", "candidates/da_blocks/sarrai/_tests/_viz", "--mask-only", "--conf", str(conf), *extra], capture_output=True, text=True, env=env)
    if r.returncode != 0: say(name, "MODEL FAILED", (r.stdout + r.stderr)[-200:]); return None
    big = np.zeros((H + 1024, W + 1024), np.int32)
    for f in sorted(glob.glob(str(pieces / "*.tif"))):
        with rasterio.open(f) as d: x = d.read(1); c, rr = inv * (d.transform.c, d.transform.f); c, rr = int(round(c)), int(round(rr)); big[rr:rr + x.shape[0], c:c + x.shape[1]] = x
    a = np.where(big[:H, :W] >= 2, big[:H, :W], 0)
    with rasterio.open(out, "w", dtype="int32", **prof) as o: o.write(a, 1)
    say(f"   model run {name}: {time.perf_counter() - t0:.0f} s"); return a
def stats(a):
    c = np.bincount(a.ravel()); c = c[2:] if len(c) > 2 else np.array([0]); c = c[c > 0] * pxac
    return f"fields {len(c):6d} | field ground {(a > 0).mean() * 100:5.1f} % of block | field acres {c.sum():7.1f} | median {np.median(c):.3f} ac | largest {c.max():6.1f} ac | under 0.1 ac {int((c < 0.1).sum())}"
def gapfill(base, lo):
    out = base.copy(); n = int(lo.max()) + 1; tot = np.bincount(lo.ravel(), minlength=n); free = np.bincount(lo[base == 0].ravel(), minlength=n)
    take = (tot > 0) & (free >= 0.8 * tot); take[0] = False; add = take[lo] & (base == 0); out[add] = lo[add] + int(base.max()) + 1; return out
def blob_rule(lab):
    n = int(lab.max()) + 1; area = np.bincount(lab.ravel(), minlength=n).astype(float); a = area[2:]; med = np.median(a[a * pxac >= 0.02]) if (a * pxac >= 0.02).any() else 1
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY); edges = (cv2.Canny(gray, 60, 150) > 0).ravel(); ed = np.bincount(lab.ravel(), weights=edges, minlength=n) / np.maximum(area, 1)
    out = lab.copy(); gone = []
    for i, sl in enumerate(find_objects(lab), start=1):
        if sl is None or area[i] < 20 * med: continue
        m = (lab[sl] == i).astype(np.uint8); cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE); (_, (rw, rh), _) = cv2.minAreaRect(max(cs, key=len)); rect = area[i] / max((rw + 1) * (rh + 1), 1)
        if ed[i] > 0.15 or rect > 0.85:
            out[sl][lab[sl] == i] = 0; gone.append((round(area[i] * pxac, 1), round(float(ed[i]), 2), round(rect, 2)))
    return out, med * pxac, gone
def save(code, name, a):
    p = O / f"{code}_{name}_instance-ids.tif"
    with rasterio.open(p, "w", dtype="int32", **prof) as o: o.write(a.astype(np.int32), 1)
    r = subprocess.run([PY, "-W", "ignore", str(ROOT / "local_run/raster_to_vector.py"), str(p), str(O / f"{code}_{name}_fields.gpkg")], capture_output=True, text=True)
    R[code] = (name, a); say(f"{code} {name:52s} {stats(a)}")
t0 = time.perf_counter()
with rasterio.open(img_p) as d, rasterio.open(O / "00_IMAGE_zoom19-shrunk-to-zoom18.tif", "w", **{**prof, "count": 3, "dtype": "uint8"}) as o: o.write(d.read([1, 2, 3]))
z18 = rasterio.open(z18_p).read(1); z18 = np.where(z18 >= 2, z18, 0)
if z18.shape == (H, W): save("A", "zoom18_conf0.12_CURRENT-MAIN-RUN", z18)
B = model("c012", 0.12, confmap=True); save("B", "zoom19shrunk_conf0.12", B)
cf = glob.glob(str(W_ / "confidence_*.tif"))
if cf:
    cm = rasterio.open(cf[0]).read(1)
    with rasterio.open(O / "01_CONFIDENCE_0-100.tif", "w", dtype="uint8", **prof) as o: o.write(cm, 1)
    e = B == 0; say("   confidence on ground that B leaves empty: " + " | ".join(f"{lo}-{hi - 1}: {((cm >= lo) & (cm < hi) & e).sum() / e.sum() * 100:.0f} %" for lo, hi in ((0, 1), (1, 5), (5, 12), (12, 101))))
C = model("c005", 0.05); save("C", "zoom19shrunk_conf0.05", C)
save("E", "GAPFILL_B+conf0.05-only-on-empty-ground", gapfill(B, C))
G, med, gone = blob_rule(B); say(f"   big-blob rule: block median field {med:.3f} ac, limit {20 * med:.2f} ac; removed {len(gone)}: {gone[:10]}"); save("G", "BIGBLOB-RULE_on_B", G)
Hh, _, gone2 = blob_rule(gapfill(G, C)); say(f"   big-blob rule again after the gap fill: removed {len(gone2)}: {[g[0] for g in gone2]} ac"); save("H", "BIGBLOB-RULE+GAPFILL-conf0.05+BIGBLOB-RULE", Hh)
for code, ac in (("I", 0.1), ("J", 0.05)):
    out, st = clean_block(Hh, rgb, px_m, pxac, acres=ac); save(code, f"H+ALL-RASTER-CLEANING_sieve{ac}ac_FINAL", out["final"]); say(f"   cleaning: merged {st['sieve']['merged']}, stand-alone dropped {st['sieve']['dropped_standalone']}, holes {st['sieve']['holes_filled']}, strips cut from {st['strips']['fields_cut']} fields")
from PIL import Image, ImageDraw
order = [k for k in "ABCDEFGHIJ" if k in R]; tiles = []
for k in ["img"] + order:
    w = rgb.astype(float).copy()
    if k != "img":
        m = R[k][1]; f = m > 0; w[f] = w[f] * 0.55 + np.array([255, 60, 60]) * 0.45; e = ((m != np.roll(m, 1, 0)) | (m != np.roll(m, 1, 1))) & f; w[cv2.dilate(e.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool) & f] = (255, 255, 0)
    t = Image.fromarray(w.astype(np.uint8)).resize((640, 640), Image.LANCZOS); d = ImageDraw.Draw(t); d.rectangle([0, 0, 640, 18], fill=(0, 0, 0)); d.text((4, 3), "image" if k == "img" else f"{k} {R[k][0]}", fill=(255, 255, 0)); tiles.append(t)
cols = 4; sh = Image.new("RGB", (cols * 650, ((len(tiles) + cols - 1) // cols) * 650), (255, 255, 255))
for i, t in enumerate(tiles): sh.paste(t, ((i % cols) * 650, (i // cols) * 650))
sh.save(O / "99_COMPARE_whole-block_all-techniques.jpg", quality=88); say(f"done in {time.perf_counter() - t0:.0f} s")
