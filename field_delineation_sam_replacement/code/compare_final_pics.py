#!/usr/bin/env python
"""
Side-by-side pictures for a SAM final folder (2026-12-11; 3 panels since 2026-12-11 evening): left DA v2 raw-from-raster (`candidates/da_sites/<site>_z18_final3/
out/<site>_z18_final3.gpkg`), middle SAM before the corner step (= step 08: 07_instance_grow.tif polygonized; read from the STEP08_RAW gpkg), right the SAM final vector; both on the zoom-18 image (the image both use), same window;
Punjab reference fields in cyan. Usage: compare_final_pics.py <final_folder>  -> <folder>/COMPARE_<site>_DA-raw_vs_SAM-before-corners_vs_SAM-final_z18.jpg
"""
import sys, warnings
from pathlib import Path
import cv2, numpy as np, rasterio, geopandas as gpd, shapely
from rasterio.windows import from_bounds
from rasterio.features import shapes
warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent; F = Path(sys.argv[1])
D = {"punjab": ("pk", "sample_pk"), "myanmar": ("mapco", "mapco_part"), "okara": ("okara", "okara"), "suphanburi": ("suphanburi", "suphanburi")}
ref = gpd.read_file(ROOT / "fields-sample.gpkg").to_crs(3857)
def before_corners(tif):
    with rasterio.open(tif) as d: inst = d.read(1); tr = d.transform; crs = d.crs
    g = [(shapely.geometry.shape(a), int(v)) for a, v in shapes(inst, mask=inst > 0, transform=tr)]
    return gpd.GeoDataFrame({"field_id": [v for _, v in g]}, geometry=[a for a, _ in g], crs=crs).dissolve("field_id", as_index=False).to_crs(3857)
def panel(img, layers, b, width=900):
    with rasterio.open(img) as d:
        w = from_bounds(*b, transform=d.transform); rgb = d.read([1, 2, 3], window=w, boundless=True).transpose(1, 2, 0); tr = d.window_transform(w)
    k = width / rgb.shape[1]; im = cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC); inv = ~tr
    for g, col in layers:
        for geom in g.geometry:
            for p in getattr(geom, "geoms", [geom]):
                if p.geom_type != "Polygon": continue
                for ring in [p.exterior, *p.interiors]:
                    xy = np.array(ring.coords)[:, :2]; c, r = inv * (xy[:, 0], xy[:, 1])
                    cv2.polylines(im, [(np.stack([c, r], 1) * k).round().astype(np.int32)], True, col, 2, cv2.LINE_AA)
    return im
for s, (dap, dd) in D.items():
    f = F / s / f"{s}_SAM2.1-tiny_z18_STEP12_FINAL_after-corners-completion-clean_EPSG4326.gpkg"
    if not f.exists(): continue
    img = ROOT / "data" / dd / "basemap_z18.tif"
    with rasterio.open(img) as d: B = d.bounds
    sam = gpd.read_file(f).to_crs(3857); da = gpd.read_file(ROOT / "candidates" / "da_sites" / f"{dap}_z18_final3" / "out" / f"{dap}_z18_final3.gpkg").to_crs(3857)
    cx, cy = (B.left + B.right) / 2, (B.top + B.bottom) / 2; h = min(B.right - B.left, B.top - B.bottom) / 2 * (1.0 if s == "punjab" else 0.45)
    if s == "punjab": c = ref.union_all().centroid; cx, cy, h = c.x, c.y, 160
    bb = (cx - h, cy - h, cx + h, cy + h); R = [(ref, (255, 255, 0))] if s == "punjab" else []
    pre = gpd.read_file(F / s / f"{s}_SAM2.1-tiny_z18_STEP08_RAW_direct-from-raster_EPSG4326.gpkg").to_crs(3857)
    P = [(panel(img, [(da, (0, 215, 255))] + R, bb), f"DA v2 raw (from raster), z18: {len(da)}"),
         (panel(img, [(pre, (0, 215, 255))] + R, bb), f"SAM STEP08 raw from raster: {len(pre)}"),
         (panel(img, [(sam, (0, 215, 255))] + R, bb), f"SAM STEP12 final (corners+clean): {len(sam)}")]
    for im, t in P:
        cv2.putText(im, t, (10, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 5); cv2.putText(im, t, (10, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
    gap = np.full((P[0][0].shape[0], 12, 3), 255, np.uint8)
    cv2.imwrite(str(F / f"COMPARE_{s}_DA-raw_vs_SAM-before-corners_vs_SAM-final_z18.jpg"), np.hstack([P[0][0], gap, P[1][0], gap, P[2][0]]), [cv2.IMWRITE_JPEG_QUALITY, 88])
    print(s, "ok")
