#!/usr/bin/env python
"""
Side-by-side pictures of several models on the zoom-18 image (2026-12-14): DA v2 raw-from-raster, SAM 2.1 tiny final
(z18 FINAL folder) and MobileSAM final (best setting n5); same window as compare_final_pics.py; Punjab reference in cyan.
Usage: compare_models_pics.py <out_folder>   -> <out_folder>/COMPARE_<site>_DA-raw_vs_SAM2.1_vs_MobileSAM_z18.jpg
"""
import sys, glob, warnings
from pathlib import Path
import cv2, numpy as np, rasterio, geopandas as gpd
from rasterio.windows import from_bounds
warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent; OUT = Path(sys.argv[1])
SAM2 = Path("/mnt/d/syed_ahmad/delineation_handover/SAM2.1_tiny_z18_FINAL_per-step_2026-12-11")
MS = Path("/mnt/d/syed_ahmad/delineation_handover/MobileSAM_TESTS_2026-12-14/n5_p32_crop1_ds2_iou040_nms050/z18")
D = {"punjab": ("pk", "sample_pk"), "myanmar": ("mapco", "mapco_part"), "okara": ("okara", "okara"), "suphanburi": ("suphanburi", "suphanburi")}
ref = gpd.read_file(ROOT / "fields-sample.gpkg").to_crs(3857)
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
    img = ROOT / "data" / dd / "basemap_z18.tif"
    with rasterio.open(img) as d: B = d.bounds
    da = gpd.read_file(ROOT / "candidates" / "da_sites" / f"{dap}_z18_final3" / "out" / f"{dap}_z18_final3.gpkg").to_crs(3857)
    s2 = gpd.read_file(glob.glob(str(SAM2 / s / "*STEP12_FINAL*.gpkg"))[0]).to_crs(3857)
    ms = gpd.read_file(glob.glob(str(MS / s / "*STEP12_FINAL*.gpkg"))[0]).to_crs(3857)
    cx, cy = (B.left + B.right) / 2, (B.top + B.bottom) / 2; h = min(B.right - B.left, B.top - B.bottom) / 2 * (1.0 if s == "punjab" else 0.45)
    if s == "punjab": c = ref.union_all().centroid; cx, cy, h = c.x, c.y, 160
    bb = (cx - h, cy - h, cx + h, cy + h); R = [(ref, (255, 255, 0))] if s == "punjab" else []
    P = [(panel(img, [(da, (0, 215, 255))] + R, bb), f"DA v2 raw, z18: {len(da)}"),
         (panel(img, [(s2, (0, 215, 255))] + R, bb), f"SAM 2.1 tiny final, z18: {len(s2)}"),
         (panel(img, [(ms, (0, 215, 255))] + R, bb), f"MobileSAM final (n5), z18: {len(ms)}")]
    for im, t in P:
        cv2.putText(im, t, (10, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 5); cv2.putText(im, t, (10, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
    gap = np.full((P[0][0].shape[0], 12, 3), 255, np.uint8)
    cv2.imwrite(str(OUT / f"COMPARE_{s}_DA-raw_vs_SAM2.1_vs_MobileSAM_z18.jpg"), np.hstack([P[0][0], gap, P[1][0], gap, P[2][0]]), [cv2.IMWRITE_JPEG_QUALITY, 88])
    print(s, "ok")
