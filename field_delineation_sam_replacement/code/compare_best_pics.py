#!/usr/bin/env python
"""
Pictures of the best run per area per model (2026-12-14): DA v2 final | SAM 2.1 tiny final | MobileSAM final, from the
folder made by assemble_best_per_area.py; zoom-18 image underneath; Punjab: window of the hand-drawn fields (cyan).
Usage: compare_best_pics.py <best_folder>   -> <best_folder>/COMPARE_<area>_DAv2_vs_SAM2.1_vs_MobileSAM_BEST.jpg
"""
import sys, glob, warnings
from pathlib import Path
import cv2, numpy as np, rasterio, geopandas as gpd
warnings.filterwarnings("ignore")
from rasterio.windows import from_bounds
ROOT = Path(__file__).resolve().parent.parent; OUT = Path(sys.argv[1])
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
DD = {"punjab": "sample_pk", "myanmar": "mapco_part", "okara": "okara", "suphanburi": "suphanburi"}
for s, dd in DD.items():
    img = ROOT / "data" / dd / "basemap_z18.tif"
    with rasterio.open(img) as d: B = d.bounds
    cx, cy = (B.left + B.right) / 2, (B.top + B.bottom) / 2; h = min(B.right - B.left, B.top - B.bottom) / 2 * 0.45
    if s == "punjab": c = ref.union_all().centroid; cx, cy, h = c.x, c.y, 160
    bb = (cx - h, cy - h, cx + h, cy + h); R = [(ref, (255, 255, 0))] if s == "punjab" else []; P = []
    for m, lab in [("DAv2", "DA v2"), ("SAM2.1-tiny", "SAM 2.1 tiny"), ("MobileSAM", "MobileSAM")]:
        f = glob.glob(str(OUT / s / m / "*STEP12_FINAL*.gpkg"))[0]; g = gpd.read_file(f).to_crs(3857)
        z = f.split("_z")[-1][:2]; im = panel(img, [(g, (0, 215, 255))] + R, bb); t = f"{lab} best, z{z}: {len(g)} fields"
        cv2.putText(im, t, (10, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 5); cv2.putText(im, t, (10, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2); P.append(im)
    gap = np.full((P[0].shape[0], 12, 3), 255, np.uint8)
    cv2.imwrite(str(OUT / f"COMPARE_{s}_DAv2_vs_SAM2.1_vs_MobileSAM_BEST.jpg"), np.hstack([P[0], gap, P[1], gap, P[2]]), [cv2.IMWRITE_JPEG_QUALITY, 88])
    print(s, "ok")
