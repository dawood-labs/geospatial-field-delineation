"""
One field-number mask for a whole area at full resolution, written window by window so it fits a small machine.

The polygons of <fields.gpkg> (column "id" = field number) are burned into one tiled, compressed GeoTIFF on the
Google tile grid of the model's image (zoom 18: 0.597 m in EPSG:3857, about 0.5 m on the ground), covering the
bounds of <plan.gpkg> (blocks_plan.gpkg of run_aoi_blocks.py). Nothing is resampled or coarsened. Reduced-size
overviews are added so the file opens quickly in QGIS. The same windows are also passed through fill_holes()
(only holes inside ONE field; see fill_holes_mask.py); each window is read with a margin of --halo pixels so a
hole on a window edge is seen whole.

Usage: aoi_full_mask.py <fields.gpkg> <plan.gpkg> <out_prefix> [--zoom 18] [--win 4096] [--halo 512]
Writes <out_prefix>_mask_ids.tif, _mask_binary.tif, _HOLES-FILLED_mask_ids.tif, _HOLES-FILLED_mask_binary.tif,
       _filled-holes.gpkg (if any), _mask_report.json
"""
import argparse, json, math, sys, time, warnings
from pathlib import Path
import numpy as np, geopandas as gpd, rasterio, shapely
from rasterio.enums import Resampling
from rasterio.features import rasterize, shapes
from rasterio.transform import from_origin
from rasterio.windows import Window
warnings.filterwarnings("ignore"); sys.path.insert(0, str(Path(__file__).resolve().parent))
from fill_holes_mask import fill_holes

ap = argparse.ArgumentParser(); ap.add_argument("fields"); ap.add_argument("plan"); ap.add_argument("out")
ap.add_argument("--zoom", type=int, default=18); ap.add_argument("--win", type=int, default=4096); ap.add_argument("--halo", type=int, default=512)
a = ap.parse_args(); t0 = time.perf_counter()
res = 2 * math.pi * 6378137.0 / (2 ** a.zoom * 256)
g = gpd.read_file(a.fields).to_crs(3857); b = gpd.read_file(a.plan).to_crs(3857).total_bounds
W, H = int(round((b[2] - b[0]) / res)), int(round((b[3] - b[1]) / res)); tr = from_origin(b[0], b[3], res, res)
ids = g["id"].astype(np.int64).values; assert len(np.unique(ids)) == len(ids) and ids.min() > 0 and ids.max() < 2 ** 31
geoms = g.geometry.values; tree = shapely.STRtree(geoms)
prof = dict(driver="GTiff", width=W, height=H, count=1, crs="EPSG:3857", transform=tr, tiled=True, blockxsize=512, blockysize=512, compress="deflate", predictor=2, BIGTIFF="IF_SAFER")
names = {k: a.out + s for k, s in (("ids", "_mask_ids.tif"), ("bin", "_mask_binary.tif"), ("fids", "_HOLES-FILLED_mask_ids.tif"), ("fbin", "_HOLES-FILLED_mask_binary.tif"))}
ds = {k: rasterio.open(p, "w", **{**prof, "dtype": "int32" if "ids" in k else "uint8"}) for k, p in names.items()}
rep = {"width_px": W, "height_px": H, "pixels": W * H, "pixel_m_epsg3857": round(res, 4), "fields": len(g), "field_pixels": 0, "holes_filled": 0, "pixels_filled": 0}; hole_shapes = []
for r0 in range(0, H, a.win):
    for c0 in range(0, W, a.win):
        h, w = min(a.win, H - r0), min(a.win, W - c0)
        pr0, pc0 = max(0, r0 - a.halo), max(0, c0 - a.halo); pr1, pc1 = min(H, r0 + h + a.halo), min(W, c0 + w + a.halo)
        ptr = tr * rasterio.Affine.translation(pc0, pr0); box = shapely.box(*(ptr * (0, pr1 - pr0)), *(ptr * (pc1 - pc0, 0)))
        idx = np.sort(tree.query(box, predicate="intersects"))
        lab = rasterize([(geoms[i], int(ids[i])) for i in idx], out_shape=(pr1 - pr0, pc1 - pc0), transform=ptr, fill=0, dtype="int32") if len(idx) else np.zeros((pr1 - pr0, pc1 - pc0), np.int32)
        core = (slice(r0 - pr0, r0 - pr0 + h), slice(c0 - pc0, c0 - pc0 + w)); win = Window(c0, r0, w, h)
        if len(idx): out, fill, st, plab, owner, nf, size = fill_holes(lab)
        else: out, fill = lab, np.zeros(lab.shape, bool)
        ds["ids"].write(lab[core], 1, window=win); ds["bin"].write(((lab[core] > 0) * 255).astype(np.uint8), 1, window=win)
        ds["fids"].write(out[core], 1, window=win); ds["fbin"].write(((out[core] > 0) * 255).astype(np.uint8), 1, window=win)
        rep["field_pixels"] += int((lab[core] > 0).sum()); fc = fill[core]; rep["pixels_filled"] += int(fc.sum())
        if fc.any():
            ctr = tr * rasterio.Affine.translation(c0, r0); pl = np.where(fc, plab[core], 0).astype(np.int32)
            first = np.unique(plab[fill], return_index=True)                                         # a hole is counted in the window holding its first pixel
            rr, cc = np.nonzero(fill); fr, fcx = rr[first[1]], cc[first[1]]
            rep["holes_filled"] += int(((fr >= core[0].start) & (fr < core[0].stop) & (fcx >= core[1].start) & (fcx < core[1].stop)).sum())
            hole_shapes += [(shapely.geometry.shape(s), int(owner[int(v)])) for s, v in shapes(pl, mask=fc, transform=ctr, connectivity=4)]
    print(f"rows {r0}-{min(H, r0 + a.win)} of {H} done, {time.perf_counter() - t0:.0f} s", flush=True)
for d in ds.values(): d.close()
for k, p in names.items():
    with rasterio.open(p, "r+") as d: d.build_overviews([2, 4, 8, 16, 32, 64], Resampling.nearest)
if hole_shapes: gpd.GeoDataFrame({"given_to_field": [v for _, v in hole_shapes]}, geometry=[s for s, _ in hole_shapes], crs=3857).to_file(a.out + "_filled-holes.gpkg", driver="GPKG")
rep.update(share_field=round(rep["field_pixels"] / (W * H), 4), seconds=round(time.perf_counter() - t0, 1), files_mb={k: round(Path(p).stat().st_size / 1e6, 1) for k, p in names.items()})
Path(a.out + "_mask_report.json").write_text(json.dumps(rep, indent=2)); print(json.dumps(rep))
