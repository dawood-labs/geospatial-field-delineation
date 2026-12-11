"""
Undersegmentation test (2026-11-23, Pangasinan block r00_c01): which model-side change splits merged rice paddies?
  A  current: zoom 19 averaged to zoom 18 grid, imgsz 416, conf 0.05
  B  zoom 19 image as it is (fields twice as many pixels), imgsz 416
  C  zoom 19 averaged, imgsz 640 (the model sees the tile enlarged 1.5 x)
  D  as A, but the repo merges less: merge_iou 0.9, merge_edge_iou 0.8, compose_merge_iou 0.9, no tile-seam joining
  E  as A, tile_step 0.25 (each place seen by more overlapping tiles)
All compared on the model's own raster, on the same ground (block core), after the K1 big-blob rule (no box test).
Usage: eval_underseg.py <z19_image.tif> <z19down_image.tif> <out_dir>
"""
import glob, json, os, subprocess, sys, time
from pathlib import Path
import cv2, numpy as np, rasterio
from rasterio.warp import reproject, Resampling
ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT / "local_run")); PY = str(ROOT / ".venv/bin/python")
from raster_ops import big_blob_rule
from raster_sieve import pixel_acres
z19, z18, O = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]); O.mkdir(parents=True, exist_ok=True)
ref = rasterio.open(z18); H, W = ref.height, ref.width; pxac = pixel_acres(ref); rgb = np.ascontiguousarray(ref.read([1, 2, 3]).transpose(1, 2, 0))
V = {"A_current": (z18, ["--conf", "0.05"]), "B_zoom19-raw": (z19, ["--conf", "0.05", "--set", "passes.0.batch_size=1"]), "C_imgsz640": (z18, ["--conf", "0.05", "--pred", "imgsz=640", "--set", "passes.0.batch_size=2"]),
     "D_less-merging": (z18, ["--conf", "0.05", "--dc", "merge_iou=0.9", "merge_edge_iou=0.8", "compose_merge_iou=0.9", "merge_tile_seams=false"]),
     "E_tilestep0.25": (z18, ["--conf", "0.05", "--tile-step", "0.25"]),
     "F_unsharp": (O / "_img_F_unsharp.tif", ["--conf", "0.05"]), "G_bunds-darkened": (O / "_img_G_bunds-darkened.tif", ["--conf", "0.05"]),
     "H_bunds-darkened+clahe": (O / "_img_H_bunds-darkened+clahe.tif", ["--conf", "0.05"])}
V = {k: v for k, v in V.items() if Path(v[0]).exists()}
def run(name, img, args):
    out = O / f"{name}_model.tif"
    if out.exists(): return rasterio.open(out).read(1)
    pcs = O / f"_p_{name}"; pcs.mkdir(exist_ok=True); [os.remove(f) for f in glob.glob(str(pcs / "*.tif"))]; t0 = time.perf_counter()
    r = subprocess.run([PY, str(ROOT / "local_run/da_run_site.py"), f"us_{name}", str(img), "--sites-dir", "da_blocks/pangasinan/_tests", "--viz-dir", "candidates/da_blocks/pangasinan/_tests/_viz", "--mask-only", *args], capture_output=True, text=True, env={**os.environ, "DA_DUMP_DIR": str(pcs)})
    if r.returncode != 0: print(name, "FAILED", (r.stdout + r.stderr)[-300:], flush=True); return None
    with rasterio.open(img) as d: h, w, tr = d.height, d.width, d.transform
    big = np.zeros((h + 2048, w + 2048), np.int32); inv = ~tr
    for f in sorted(glob.glob(str(pcs / "*.tif"))):
        with rasterio.open(f) as d: x = d.read(1); c, rr = inv * (d.transform.c, d.transform.f); c, rr = int(round(c)), int(round(rr)); big[rr:rr + x.shape[0], c:c + x.shape[1]] = x
    a = np.where(big[:h, :w] >= 2, big[:h, :w], 0)
    if (h, w) != (H, W):                                       # zoom 19 result brought onto the zoom 18 grid (nearest)
        b = np.zeros((H, W), np.int32); reproject(a, b, src_transform=tr, src_crs=ref.crs, dst_transform=ref.transform, dst_crs=ref.crs, resampling=Resampling.nearest); a = b
    with rasterio.open(out, "w", driver="GTiff", width=W, height=H, count=1, dtype="int32", crs=ref.crs, transform=ref.transform, compress="deflate") as o: o.write(a, 1)
    print(f"{name}: model {time.perf_counter() - t0:.0f} s", flush=True); return a
core = (slice(256 * 2, H - 256 * 2), slice(256 * 2, W - 256 * 2)); R = {}
order = [k for k in V if not k.startswith("B_")] + [k for k in V if k.startswith("B_")]   # the heaviest one last
for name in order:
    img, args = V[name]
    a = run(name, img, args)
    if a is None: continue
    a, _, gone = big_blob_rule(a, rgb, pxac, rect_min=9.9); R[name] = a; c = a[core]; cnt = np.bincount(c.ravel())[1:]; cnt = cnt[cnt > 0] * pxac
    print(json.dumps({"variant": name, "fields": int(len(cnt)), "field_acres": round(float(cnt.sum()), 1), "median_ac": round(float(np.median(cnt)), 3), "over_1ac": int((cnt > 1).sum()), "over_1ac_acres": round(float(cnt[cnt > 1].sum()), 1), "over_2ac": int((cnt > 2).sum()), "largest": round(float(cnt.max()), 1)}), flush=True)
from PIL import Image, ImageDraw
pal = np.random.default_rng(3).integers(60, 255, (65536, 3))
for wi, (r0, c0, S) in enumerate(((1500, 1500, 1100), (3000, 2600, 1100))):
    tiles = []
    for k in ["image"] + list(R):
        w = rgb[r0:r0 + S, c0:c0 + S].astype(float)
        if k != "image":
            m = R[k][r0:r0 + S, c0:c0 + S]; f = m > 0; w[f] = w[f] * 0.55 + pal[m[f] % 65536] * 0.45; e = ((m != np.roll(m, 1, 0)) | (m != np.roll(m, 1, 1))) & f; w[cv2.dilate(e.astype(np.uint8), np.ones((2, 2), np.uint8)).astype(bool)] = (255, 255, 0)
        t = Image.fromarray(w.astype(np.uint8)).resize((600, 600), Image.LANCZOS); d = ImageDraw.Draw(t); d.rectangle([0, 0, 600, 16], fill=(0, 0, 0)); d.text((3, 2), k, fill=(255, 255, 0)); tiles.append(t)
    sh = Image.new("RGB", (610 * 3, 610 * ((len(tiles) + 2) // 3)), (255, 255, 255))
    for i, t in enumerate(tiles): sh.paste(t, ((i % 3) * 610, (i // 3) * 610))
    sh.save(O / f"COMPARE_window{wi + 1}.jpg", quality=88)
