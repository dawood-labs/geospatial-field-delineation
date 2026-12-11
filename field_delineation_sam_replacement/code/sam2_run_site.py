#!/usr/bin/env python
"""
SAM 2.1 tiny (the second candidate in HANDOVER.md section 7) on one basemap, scored like DA v2.

Written 2026-12-07 and lost with the old machine; this is a REWRITE of 2026-12-09 from what the chat reported.
The person asked on 2026-12-09 NOT to start the SAM 2.1 run yet: this file is ready but has not been run here.
Numbers of a new run may differ a little from the lost version (its tiling / mask-joining details were not recorded).

Steps
  1. image   Google basemap (the best result of 2026-12-07 used zoom 19; fetch with fetch_basemap.py --zoom 19)
  2. model   SAM2AutomaticMaskGenerator (sam2.1_hiera_tiny) on tiles of --tile px (the generator resizes each tile to
             1024 internally); a grid of points_per_side^2 prompts per tile, 3 masks per point (multimask), cut-offs
             pred_iou_thresh / stability_score_thresh, NMS box_nms_thresh, optional crop layers
  3. join    (--join paint, default) masks -> one instance raster: masks covering more than --max-frac of a tile are dropped (whole-scene
             masks), then painted largest first so smaller masks stay on top; a mask is kept only from the tile whose
             core holds its centre (tile overlaps do not double fields); pieces under --min-m2 are dropped
  4. vector  the raster turned into polygons once (EPSG:3857), acres at the site's latitude
  5. score   if the site overlaps fields-sample.gpkg (16 Punjab reference fields): da_run_site.score() - each reference
             field's best IoU, n50, n70, n_in_block - the same score DA v2 gets

Best setting found on 2026-12-07 (Punjab, 29 settings): zoom 19, --points 32, --crop-layers 1, --pred-iou 0.60,
--stability 0.85, --nms 0.7, multimask on, m2m off -> mean IoU 0.834, 16/16 >= 0.5, 13/16 >= 0.7, 58-67 s, GPU 2.0 GB.
Defaults here = that setting. SAM's own defaults (pred-iou 0.80, stability 0.95, crop 0) gave 0.233, 2/16.

Usage: sam2_run_site.py <site> <basemap.tif> [--out-dir DIR] [--points 32] [--pred-iou 0.60] [--stability 0.85]
                        [--stability-offset 1.0] [--mask-threshold 0.0] [--nms 0.7] [--crop-layers 1]
                        [--crop-overlap 0.34] [--crop-downscale 1] [--min-region 0] [--no-multimask] [--m2m]
                        [--points-batch 64] [--tile 1024] [--overlap 128] [--max-frac 0.5] [--min-m2 81]
Output: <out-dir>/<site>_SAM2.1-tiny_fields.gpkg, <site>_info.json, <site>_overlay.png; one JSON line on stdout
        (masks, polygons, mean_iou, n50, n70, n_in_block, acres, seconds, gpu_mb, tiles, per_field).
Needs: the sam2 package and candidates/weights/sam2.1_hiera_tiny.pt (bash local_run/setup_env.sh --with-sam2).
"""
import argparse, json, math, sys, time, warnings
from pathlib import Path
import numpy as np, rasterio, geopandas as gpd, shapely
from rasterio.features import shapes

warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
CKPT = ROOT / "candidates" / "weights" / "sam2.1_hiera_tiny.pt"
CFG = "configs/sam2.1/sam2.1_hiera_t.yaml"

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("site"); ap.add_argument("basemap", type=Path)
ap.add_argument("--out-dir", type=Path, default=ROOT / "candidates" / "sam2_sites")
ap.add_argument("--points", type=int, default=32, help="points_per_side: a grid of N x N prompt points per tile")
ap.add_argument("--pred-iou", type=float, default=0.60, help="pred_iou_thresh: drop masks the model itself rates below this")
ap.add_argument("--stability", type=float, default=0.85, help="stability_score_thresh: drop masks whose shape changes with the cut-off")
ap.add_argument("--stability-offset", type=float, default=1.0); ap.add_argument("--mask-threshold", type=float, default=0.0)
ap.add_argument("--nms", type=float, default=0.7, help="box_nms_thresh: duplicate masks above this box overlap are removed")
ap.add_argument("--crop-layers", type=int, default=1, help="crop_n_layers: run again on zoomed-in crops of each tile")
ap.add_argument("--crop-overlap", type=float, default=512 / 1500); ap.add_argument("--crop-downscale", type=int, default=1)
ap.add_argument("--min-region", type=int, default=0, help="min_mask_region_area (px): remove small holes/islands inside masks")
ap.add_argument("--no-multimask", action="store_true", help="one mask per point instead of three")
ap.add_argument("--m2m", action="store_true", help="use_m2m: one extra refinement pass per mask")
ap.add_argument("--points-batch", type=int, default=64)
ap.add_argument("--tile", type=int, default=1024); ap.add_argument("--overlap", type=int, default=128)
ap.add_argument("--max-frac", type=float, default=0.5, help="masks covering more than this share of a tile are dropped")
ap.add_argument("--min-m2", type=float, default=81.0, help="smallest field kept, m2 (81 = 0.02 acre, as DA v2)")
ap.add_argument("--max-m2", type=float, default=0, help="largest field kept, m2 (0 = no limit); per region, e.g. to drop river pieces in Myanmar")
ap.add_argument("--precision", choices=["fp32", "bf16"], default="bf16", help="GPU number format for SAM (bf16 = faster, less memory)")
ap.add_argument("--crs", type=int, default=4326, help="CRS of the written gpkg (delivery rule: 4326; scoring is done in 3857 before)")
ap.add_argument("--edge-drop", action="store_true", help="drop masks that touch an inner tile border (cut-off pieces; the neighbour tile holds the whole field); use with a larger --overlap")
ap.add_argument("--join", choices=["paint", "masks"], default="paint", help="paint = one instance raster, smaller masks on top (no overlaps); masks = every kept mask its own polygon (overlaps allowed; test added 2026-12-09 to explain the gap to the lost version)")
a = ap.parse_args()

import torch
from sam2.build_sam import build_sam2
from sam2.automatic_mask_generator import SAM2AutomaticMaskGenerator

t0 = time.time(); a.out_dir.mkdir(parents=True, exist_ok=True)
dev = "cuda" if torch.cuda.is_available() else "cpu"
if dev == "cuda": torch.cuda.reset_peak_memory_stats()
model = build_sam2(CFG, str(CKPT), device=dev, apply_postprocessing=False)
gen = SAM2AutomaticMaskGenerator(model, points_per_side=a.points, points_per_batch=a.points_batch, pred_iou_thresh=a.pred_iou,
                                 stability_score_thresh=a.stability, stability_score_offset=a.stability_offset,
                                 mask_threshold=a.mask_threshold, box_nms_thresh=a.nms, crop_n_layers=a.crop_layers,
                                 crop_overlap_ratio=a.crop_overlap, crop_n_points_downscale_factor=a.crop_downscale,
                                 min_mask_region_area=a.min_region, multimask_output=not a.no_multimask, use_m2m=a.m2m,
                                 output_mode="binary_mask")

with rasterio.open(a.basemap) as ds:
    rgb = ds.read([1, 2, 3]).transpose(1, 2, 0); tr, crs = ds.transform, ds.crs
H, W = rgb.shape[:2]
inst = np.zeros((H, W), np.int32); nid = 0; n_masks = 0; n_tiles = 0; mask_geoms = []
step = a.tile - a.overlap; half = a.overlap // 2
ys = list(range(0, max(H - a.overlap, 1), step)); xs = list(range(0, max(W - a.overlap, 1), step))
for y0 in ys:
    for x0 in xs:
        y1, x1 = min(y0 + a.tile, H), min(x0 + a.tile, W); tile = rgb[y0:y1, x0:x1]
        if tile.size == 0 or tile.max() == 0: continue
        n_tiles += 1
        with torch.inference_mode(), torch.autocast(dev, dtype=torch.bfloat16, enabled=dev == "cuda" and a.precision == "bf16"):
            masks = gen.generate(np.ascontiguousarray(tile))
        n_masks += len(masks)
        # core of this tile: the part not shared with a neighbour (half the overlap on inner sides)
        cy0 = 0 if y0 == 0 else half; cx0 = 0 if x0 == 0 else half
        cy1 = (y1 - y0) if y1 >= H else (y1 - y0) - half; cx1 = (x1 - x0) if x1 >= W else (x1 - x0) - half
        area_max = a.max_frac * tile.shape[0] * tile.shape[1]
        for m in sorted(masks, key=lambda m: -m["area"]):      # largest first, smaller ones painted on top
            if m["area"] > area_max: continue
            seg = m["segmentation"]; yy, xx = np.nonzero(seg)
            if len(yy) == 0: continue
            if a.edge_drop and ((y0 > 0 and yy.min() == 0) or (x0 > 0 and xx.min() == 0) or
                                (y1 < H and yy.max() == seg.shape[0] - 1) or (x1 < W and xx.max() == seg.shape[1] - 1)):
                continue                                         # a piece cut by an inner tile border
            cy, cx = yy.mean(), xx.mean()
            if not (cy0 <= cy < cy1 and cx0 <= cx < cx1): continue
            nid += 1; sub = inst[y0:y1, x0:x1]; sub[seg] = nid
            if a.join == "masks":
                for g_, v_ in shapes(seg.astype(np.uint8), mask=seg, transform=tr * rasterio.Affine.translation(x0, y0)):
                    mask_geoms.append((shapely.geometry.shape(g_), nid))

# vector, once
lat = math.degrees(2 * math.atan(math.exp((tr.f + tr.e * H / 2) / 6378137.0)) - math.pi / 2)
k = math.cos(math.radians(lat)); px_m2 = abs(tr.a * tr.e) * k * k
geoms, ids = [], []
if a.join == "masks":
    geoms = [g for g, _ in mask_geoms]; ids = [i for _, i in mask_geoms]
else:
    for g, v in shapes(inst, mask=inst > 0, transform=tr):
        geoms.append(shapely.geometry.shape(g)); ids.append(int(v))
gdf = gpd.GeoDataFrame({"field_id": ids}, geometry=geoms, crs=crs).dissolve("field_id", as_index=False)
gdf["acres"] = gdf.area * k * k / 4046.8564
gdf = gdf[(gdf.area * k * k >= a.min_m2) & ((a.max_m2 <= 0) | (gdf.area * k * k <= a.max_m2))].reset_index(drop=True)
out = a.out_dir / f"{a.site}_SAM2.1-tiny_fields{'_EPSG4326' if a.crs == 4326 else ''}.gpkg"; out.unlink(missing_ok=True)
gdf.to_crs(a.crs).to_file(out, driver="GPKG", layer=out.stem, engine="pyogrio")

info = {"site": a.site, "basemap": str(a.basemap), "settings": {k_: v for k_, v in vars(a).items() if k_ not in ("site", "basemap", "out_dir")},
        "masks": n_masks, "polygons": len(gdf), "acres": round(float(gdf.acres.sum()), 1), "tiles": n_tiles}
ref = gpd.read_file(ROOT / "fields-sample.gpkg").to_crs(3857)
if len(gdf) and gdf.to_crs(3857).intersects(ref.geometry.union_all()).any():
    from da_run_site import score
    info.update(score(gdf, ref))
else:
    info.update(mean_iou=None, note="no reference fields in this site")
info.update(seconds=round(time.time() - t0, 1), gpu_mb=int(torch.cuda.max_memory_allocated() / 2**20) if dev == "cuda" else 0)
try:
    from da_run_site import overlay
    overlay(a.basemap, [(gdf, (0, 255, 255)), (ref.to_crs(gdf.crs), (255, 255, 0))], a.out_dir / f"{a.site}_overlay.png")
except Exception as e:
    info["overlay_error"] = repr(e)[:200]
(a.out_dir / f"{a.site}_info.json").write_text(json.dumps(info, indent=2))
print(a.site, json.dumps({k_: info.get(k_) for k_ in ("masks", "polygons", "mean_iou", "n50", "n70", "n_in_block", "acres", "seconds", "gpu_mb", "tiles", "per_field")}), flush=True)
