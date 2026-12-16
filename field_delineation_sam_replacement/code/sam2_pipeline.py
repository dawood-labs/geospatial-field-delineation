#!/usr/bin/env python
"""
SAM 2.1 tiny, the best setting per area as ONE pipeline (2026-12-10, the person's rules): nothing done twice, every
step that can work on the raster works on the raster, the vector is made once, every step's output is kept and every
step is timed (compute time; the time to save the step's output is measured apart).
Replaces sam2_run_site.py + sam2_post.py for the final runs; those did raster -> vector -> raster -> vector (grow),
the 81 m2 filter twice, the EPSG:4326 write twice and hole filling twice (completion and clean).
Steps
  00 load model      SAM 2.1 tiny checkpoint to the GPU (or MobileSAM with --model mobilesam, added 2026-12-14;
                     MobileSAM runs in fp16 because its mask generator cannot take bf16)
  01 read image      zoom-19 basemap (RGB, EPSG:3857)
  02 SAM masks       automatic mask generator per tile (tile/overlap per area)   -> 02_sam_masks/tile_<y>_<x>.npz (every
                     mask SAM returned: its bbox crop, bit-packed, with area, predicted_iou, stability_score, point)
  03 select masks    drop masks > max_frac of the tile; keep a mask only in the tile whose core holds its centre
                                                                                  -> 03_selected_masks.json
  04 paint           selected masks into one instance raster, largest first, smaller on top (no overlaps)
                                                                                  -> 04_instance_paint.tif
  05 min area        RASTER: fields under min_m2 ground m2 removed                -> 05_instance_minarea.tif
  06 holes           RASTER: an empty patch enclosed by one field only (not touching the image edge) is given to it
                     (the completion step's rule 1, moved to the raster)          -> 06_instance_holes.tif
  07 grow            RASTER: every field grows into empty pixels up to grow_m, nearest field wins, so neighbours meet
                     on one line in the bund (skimage expand_labels)              -> 07_instance_grow.tif
  08 polygons        RASTER -> VECTOR, the only time: rasterio shapes, one polygon per field
                     -> <site>_SAM2.1-tiny_z18_STEP08_RAW_direct-from-raster_EPSG4326.gpkg (no vector processing)
  09 corners         DA v2 corner step (da_regularize_a.regularize, same parameters as da_run_site.py)
  10 completion      DA v2 completion (da_complete.complete); its hole rule only finds holes the corner step made
  11 clean           DA v2 clean_polygons.py with --no-holes (holes done in 06): strips < 8 m, spikes, nooks
  (2026-12-11, the person: one raster per step and only ONE vector file, the final; steps 08-11 write no file.
   Steps 03/04 read only each mask's box, not the whole tile: 03+04 took 61 s on Okara z19 before.)
   2026-12-11 evening, the person asked for the direct-from-raster vector too: step 08 writes it (names say which is which).)
  12 final           EPSG:4326 + acres, written once -> <site>_SAM2.1-tiny_z18_STEP12_FINAL_after-corners-completion-clean_EPSG4326.gpkg
Rasters are EPSG:3857 (the image's CRS); the one vector file is EPSG:4326 (delivery CRS).
Usage: sam2_pipeline.py <site> <basemap_z19.tif> <out_dir> [--points 24] [--tile 1536] [--overlap 256]
                        [--points-batch 32] [--grow-m 1.5] [--min-m2 81]
"""
import argparse, json, math, sys, time, warnings, runpy
from pathlib import Path
import numpy as np
warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent; ROOT = HERE.parent; sys.path.insert(0, str(HERE))
CKPT = ROOT / "candidates" / "weights" / "sam2.1_hiera_tiny.pt"; CFG = "configs/sam2.1/sam2.1_hiera_t.yaml"
ap = argparse.ArgumentParser()
ap.add_argument("site"); ap.add_argument("basemap", type=Path); ap.add_argument("out_dir", type=Path)
ap.add_argument("--points", type=int, default=24); ap.add_argument("--tile", type=int, default=1536); ap.add_argument("--overlap", type=int, default=256)
ap.add_argument("--points-batch", type=int, default=32); ap.add_argument("--pred-iou", type=float, default=0.60)
ap.add_argument("--stability", type=float, default=0.85); ap.add_argument("--mask-threshold", type=float, default=0.0); ap.add_argument("--nms", type=float, default=0.7)
ap.add_argument("--crop-layers", type=int, default=1); ap.add_argument("--max-frac", type=float, default=0.5)
ap.add_argument("--crop-downscale", type=int, default=1, help="points per side in crop layer i = points / downscale**i")
ap.add_argument("--min-m2", type=float, default=81.0); ap.add_argument("--grow-m", type=float, default=1.5)
ap.add_argument("--zoom", type=int, default=18)  # only for the output file names
ap.add_argument("--model", choices=["sam2", "mobilesam"], default="sam2")
a = ap.parse_args(); O = a.out_dir; O.mkdir(parents=True, exist_ok=True); (O / "02_sam_masks").mkdir(exist_ok=True)
LABEL = "MobileSAM" if a.model == "mobilesam" else "SAM2.1-tiny"
T = {}; S = {}; t_all = time.perf_counter()
def done(step, t0, save_s=0.0, **kw):
    T[step] = {"compute_s": round(time.perf_counter() - t0 - save_s, 2), "save_s": round(save_s, 2), **kw}
    print(f"{step}: {T[step]}", flush=True)
def timed_save(fn):
    t = time.perf_counter(); fn(); return time.perf_counter() - t

import rasterio, geopandas as gpd, shapely
from rasterio.features import shapes
from scipy import ndimage
from skimage.segmentation import expand_labels

# 00 load model
t0 = time.perf_counter()
import torch
from sam2.build_sam import build_sam2
from sam2.automatic_mask_generator import SAM2AutomaticMaskGenerator
dev = "cuda" if torch.cuda.is_available() else "cpu"
if dev == "cuda": torch.cuda.reset_peak_memory_stats()
if a.model == "mobilesam":
    from mobile_sam import sam_model_registry, SamAutomaticMaskGenerator
    model = sam_model_registry["vit_t"](checkpoint=str(ROOT / "candidates" / "weights" / "mobile_sam.pt")).to(dev).eval()
    model.mask_threshold = a.mask_threshold
    gen = SamAutomaticMaskGenerator(model, points_per_side=a.points, points_per_batch=a.points_batch, pred_iou_thresh=a.pred_iou,
                                    stability_score_thresh=a.stability, stability_score_offset=1.0, box_nms_thresh=a.nms,
                                    crop_n_layers=a.crop_layers, crop_overlap_ratio=512 / 1500, crop_n_points_downscale_factor=a.crop_downscale,
                                    min_mask_region_area=0, output_mode="binary_mask")
    AMP = torch.float16
else:
    model = build_sam2(CFG, str(CKPT), device=dev, apply_postprocessing=False)
    gen = SAM2AutomaticMaskGenerator(model, points_per_side=a.points, points_per_batch=a.points_batch, pred_iou_thresh=a.pred_iou,
                                     stability_score_thresh=a.stability, stability_score_offset=1.0, mask_threshold=a.mask_threshold,
                                     box_nms_thresh=a.nms, crop_n_layers=a.crop_layers, crop_overlap_ratio=512 / 1500,
                                     crop_n_points_downscale_factor=a.crop_downscale, min_mask_region_area=0, multimask_output=True,
                                     use_m2m=False, output_mode="binary_mask")
    AMP = torch.bfloat16
done("00_load_model", t0)

# 01 read image
t0 = time.perf_counter()
with rasterio.open(a.basemap) as ds:
    rgb = ds.read([1, 2, 3]).transpose(1, 2, 0); tr, crs, prof = ds.transform, ds.crs, ds.profile
H, W = rgb.shape[:2]
lat = math.degrees(2 * math.atan(math.exp((tr.f + tr.e * H / 2) / 6378137.0)) - math.pi / 2); lat_k = math.cos(math.radians(lat))
px_m = abs(tr.a) * lat_k; px_m2 = px_m * abs(tr.e) * lat_k
done("01_read_image", t0, pixels=f"{W}x{H}", pixel_m=round(px_m, 3))
rprof = {**prof, "count": 1, "dtype": "int32", "nodata": 0, "compress": "deflate", "predictor": 2, "tiled": True, "blockxsize": 512, "blockysize": 512}
rprof.pop("photometric", None)
def save_tif(name, arr):
    with rasterio.open(O / name, "w", **rprof) as d: d.write(arr, 1)

# 02 SAM masks (per tile), 03 select, 04 paint - timed separately inside the tile loop
step = a.tile - a.overlap; half = a.overlap // 2
ys = list(range(0, max(H - a.overlap, 1), step)); xs = list(range(0, max(W - a.overlap, 1), step))
inst = np.zeros((H, W), np.int32); nid = 0; t2 = t3 = t4 = s2 = 0.0; n_masks = n_tiles = n_big = n_off = 0; sel = {}
for y0 in ys:
    for x0 in xs:
        y1, x1 = min(y0 + a.tile, H), min(x0 + a.tile, W); tile = rgb[y0:y1, x0:x1]
        if tile.size == 0 or tile.max() == 0: continue
        n_tiles += 1; t = time.perf_counter()
        with torch.inference_mode(), torch.autocast(dev, dtype=AMP, enabled=dev == "cuda"):
            masks = gen.generate(np.ascontiguousarray(tile))
        t2 += time.perf_counter() - t; n_masks += len(masks)
        t = time.perf_counter()                                                    # save every raw mask (bbox crop, packed)
        crops, meta = [], []
        for m in masks:
            bx, by, bw, bh = [int(v) for v in m["bbox"]]; c = m["segmentation"][by:by + bh + 1, bx:bx + bw + 1]
            crops.append(np.packbits(c, axis=None)); meta.append([bx, by, c.shape[1], c.shape[0], m["area"], m["predicted_iou"], m["stability_score"], *m["point_coords"][0]])
        off = np.cumsum([0] + [len(c) for c in crops])
        np.savez_compressed(O / "02_sam_masks" / f"tile_{y0:05d}_{x0:05d}.npz", bits=np.concatenate(crops) if crops else np.zeros(0, np.uint8),
                            offsets=off, meta=np.array(meta, np.float64).reshape(-1, 9), tile_origin=np.array([y0, x0]))
        s2 += time.perf_counter() - t
        t = time.perf_counter()                                                    # 03 select
        cy0 = 0 if y0 == 0 else half; cx0 = 0 if x0 == 0 else half
        cy1 = (y1 - y0) if y1 >= H else (y1 - y0) - half; cx1 = (x1 - x0) if x1 >= W else (x1 - x0) - half
        area_max = a.max_frac * tile.shape[0] * tile.shape[1]; keep = []
        for i, m in enumerate(masks):
            if m["area"] > area_max: n_big += 1; continue
            bx, by, bw, bh = [int(v) for v in m["bbox"]]                   # only the mask's box, not the whole tile
            yy, xx = np.nonzero(m["segmentation"][by:by + bh + 1, bx:bx + bw + 1])
            if len(yy) == 0: continue
            if not (cy0 <= yy.mean() + by < cy1 and cx0 <= xx.mean() + bx < cx1): n_off += 1; continue
            keep.append(i)
        sel[f"tile_{y0:05d}_{x0:05d}"] = keep; t3 += time.perf_counter() - t
        t = time.perf_counter()                                                    # 04 paint
        sub = inst[y0:y1, x0:x1]
        for i in sorted(keep, key=lambda i: -masks[i]["area"]):
            bx, by, bw, bh = [int(v) for v in masks[i]["bbox"]]; c = masks[i]["segmentation"][by:by + bh + 1, bx:bx + bw + 1]
            nid += 1; sub[by:by + c.shape[0], bx:bx + c.shape[1]][c] = nid           # paint inside the box only
        t4 += time.perf_counter() - t
        del masks
T["02_sam_masks"] = {"compute_s": round(t2, 2), "save_s": round(s2, 2), "tiles": n_tiles, "masks": n_masks,
                     "gpu_peak_mb": int(torch.cuda.max_memory_allocated() / 2**20) if dev == "cuda" else 0}; print("02_sam_masks:", T["02_sam_masks"], flush=True)
del model, gen; torch.cuda.empty_cache()
s3 = timed_save(lambda: (O / "03_selected_masks.json").write_text(json.dumps(sel)))
T["03_select_masks"] = {"compute_s": round(t3, 2), "save_s": round(s3, 2), "kept": sum(map(len, sel.values())), "dropped_too_big": n_big, "dropped_centre_outside_core": n_off}
print("03_select_masks:", T["03_select_masks"], flush=True)
s4 = timed_save(lambda: save_tif("04_instance_paint.tif", inst))
T["04_paint"] = {"compute_s": round(t4, 2), "save_s": round(s4, 2), "fields": int(len(np.unique(inst)) - 1)}; print("04_paint:", T["04_paint"], flush=True)
del rgb

# 05 min area (raster)
t0 = time.perf_counter()
cnt = np.bincount(inst.ravel()); small = np.flatnonzero(cnt * px_m2 < a.min_m2); small = small[small > 0]
lut = np.arange(len(cnt), dtype=np.int32); lut[small] = 0; inst = lut[inst]
n5 = int((cnt[1:] > 0).sum() - len(small[cnt[small] > 0]))
done("05_min_area", t0 + 0, save_s=timed_save(lambda: save_tif("05_instance_minarea.tif", inst)), removed=int((cnt[small] > 0).sum()), fields=n5)

# 06 holes (raster): an empty patch touching exactly one field and not the image edge goes to that field
t0 = time.perf_counter()
bg, nbg = ndimage.label(inst == 0)
edge = np.unique(np.concatenate([bg[0], bg[-1], bg[:, 0], bg[:, -1]]))
dil = ndimage.grey_dilation(inst, size=(3, 3))                              # a field id next to each empty pixel
ero = -ndimage.grey_dilation(-np.where(inst == 0, np.iinfo(np.int32).max, inst), size=(3, 3))   # smallest neighbour id
m0 = bg > 0
hi = ndimage.maximum(dil, bg, index=np.arange(1, nbg + 1)); lo = ndimage.minimum(np.where(m0, ero, np.iinfo(np.int32).max), bg, index=np.arange(1, nbg + 1))
fill = np.zeros(nbg + 1, np.int32); ok = (hi == lo) & (hi > 0); fill[1:][ok] = hi[ok]; fill[edge] = 0
n_holes = int((fill > 0).sum()); hole_px = int((fill[bg] > 0).sum())
inst = np.where(m0 & (fill[bg] > 0), fill[bg], inst).astype(np.int32); del bg, dil, ero, m0
done("06_holes", t0, save_s=timed_save(lambda: save_tif("06_instance_holes.tif", inst)), holes_filled=n_holes, acres_added=round(hole_px * px_m2 / 4046.8564, 2))

# 07 grow (raster)
t0 = time.perf_counter(); before = int((inst > 0).sum())
inst = expand_labels(inst, distance=a.grow_m / px_m).astype(np.int32)
done("07_grow", t0, save_s=timed_save(lambda: save_tif("07_instance_grow.tif", inst)), grow_px=round(a.grow_m / px_m, 1),
     acres_added=round((int((inst > 0).sum()) - before) * px_m2 / 4046.8564, 1))

# 08 polygons: raster -> vector, once
t0 = time.perf_counter()
geoms, ids = [], []
for g_, v in shapes(inst, mask=inst > 0, transform=tr): geoms.append(shapely.geometry.shape(g_)); ids.append(int(v))
del inst
gdf = gpd.GeoDataFrame({"field_id": ids}, geometry=geoms, crs=crs).dissolve("field_id", as_index=False)
raw_out = O / f"{a.site}_{LABEL}_z{a.zoom}_STEP08_RAW_direct-from-raster_EPSG4326.gpkg"; raw_out.unlink(missing_ok=True)
def save_raw():
    r = gdf.to_crs(3857); gpd.GeoDataFrame({"field_id": gdf.field_id, "acres": (r.area * lat_k ** 2 / 4046.8564).round(4)}, geometry=gdf.geometry, crs=crs
        ).to_crs(4326).to_file(raw_out, driver="GPKG", layer=raw_out.stem, engine="pyogrio")
done("08_polygons", t0, save_s=timed_save(save_raw), polygons=len(gdf))

# 09 corners (DA v2 step, same parameters)
t0 = time.perf_counter()
from da_regularize_a import regularize
k = 1 / lat_k
P = {"tol": 1.5 * k, "lmin": 5.0 * k, "node_r": 2.5 * k, "dmax": 4.0 * k, "trim": 1.0 * k, "amin": 35.0, "chamfer_rel": 0.4, "chamfer_max": 15.0 * k}
gdf, st9 = regularize(gdf, P)
done("09_corners", t0, polygons=len(gdf), **st9)

# 10 completion (DA v2 step)
t0 = time.perf_counter()
from da_complete import complete
gdf, st10 = complete(gdf, lat_k)
done("10_completion", t0, polygons=len(gdf), **st10)

# 11 clean (DA v2 clean_polygons.py, in this process, holes off: done in 06)
t0 = time.perf_counter(); argv = sys.argv
import tempfile; TMP = Path(tempfile.mkdtemp(prefix="sam2clean_"))              # clean_polygons.py works on files
gdf.to_file(TMP / "in.gpkg", driver="GPKG", engine="pyogrio")
sys.argv = ["clean_polygons.py", str(TMP / "in.gpkg"), "--out", str(TMP / "out.gpkg"), "--no-holes"]
import io, contextlib
buf = io.StringIO()
with contextlib.redirect_stdout(buf): runpy.run_path(str(HERE / "clean_polygons.py"), run_name="__main__")
sys.argv = argv; (O / "11_clean_report.txt").write_text(buf.getvalue())
done("11_clean", t0, note="includes a temporary write/read on the local disk (clean_polygons.py works on files)")

# 12 final: EPSG:4326 + acres, once
t0 = time.perf_counter()
g = gpd.read_file(TMP / "out.gpkg", engine="pyogrio"); [f.unlink() for f in TMP.iterdir()]; TMP.rmdir(); g = g[g.geometry.notna() & ~g.geometry.is_empty].reset_index(drop=True)
g = g.to_crs(3857); fin = gpd.GeoDataFrame({"acres": (g.area * lat_k ** 2 / 4046.8564).round(4)}, geometry=g.geometry, crs=3857).to_crs(4326)
out = O / f"{a.site}_{LABEL}_z{a.zoom}_STEP12_FINAL_after-corners-completion-clean_EPSG4326.gpkg"; out.unlink(missing_ok=True)
done("12_final", t0, save_s=timed_save(lambda: fin.to_file(out, driver="GPKG", layer=out.stem, engine="pyogrio")),
     polygons=len(fin), acres=round(float(fin.acres.sum()), 1), valid=bool(fin.is_valid.all()))

tot_c = sum(v["compute_s"] for v in T.values()); tot_s = sum(v["save_s"] for v in T.values())
summary = {"site": a.site, "basemap": str(a.basemap), "settings": {k_: v for k_, v in vars(a).items() if k_ not in ("site", "basemap", "out_dir")},
           "steps": T, "total_compute_s": round(tot_c, 1), "total_save_s": round(tot_s, 1), "wall_s": round(time.perf_counter() - t_all, 1)}
(O / "pipeline_times.json").write_text(json.dumps(summary, indent=1, default=str))
print(json.dumps({"site": a.site, "total_compute_s": summary["total_compute_s"], "total_save_s": summary["total_save_s"], "wall_s": summary["wall_s"]}))
