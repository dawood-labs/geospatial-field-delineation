#!/usr/bin/env python
"""Draw polygon outlines from a GeoPackage on top of the basemap and save PNGs for visual QC.

Usage: render_overlay.py <basemap.tif> <polygons.gpkg> <out_prefix> [--crop x0,y0,size]
Writes <out_prefix>_overview.png (whole basemap, downscaled) and, with --crop,
<out_prefix>_crop.png at full resolution so individual field edges can be judged.
"""
import argparse, warnings
import cv2, numpy as np, rasterio, geopandas as gpd
warnings.filterwarnings("ignore")

def draw(img, gdf, transform, thickness, color=(0, 255, 255)):
    inv = ~transform
    for geom in gdf.geometry:
        if geom is None or geom.is_empty:
            continue
        for poly in getattr(geom, "geoms", [geom]):
            for ring in [poly.exterior, *poly.interiors]:
                xy = np.array(ring.coords)[:, :2]
                cols, rows = inv * (xy[:, 0], xy[:, 1])
                pts = np.stack([cols, rows], axis=1).round().astype(np.int32)
                cv2.polylines(img, [pts], True, color, thickness, cv2.LINE_AA)
    return img

ap = argparse.ArgumentParser()
ap.add_argument("basemap"); ap.add_argument("gpkg"); ap.add_argument("out")
ap.add_argument("--crop", default=None); ap.add_argument("--scale", type=float, default=0.35)
a = ap.parse_args()
with rasterio.open(a.basemap) as ds:
    rgb = np.transpose(ds.read([1, 2, 3]), (1, 2, 0)).copy(); tr = ds.transform; crs = ds.crs
gdf = gpd.read_file(a.gpkg).to_crs(crs)
bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
full = draw(bgr.copy(), gdf, tr, 3)
cv2.imwrite(a.out + "_overview.png", cv2.resize(full, None, fx=a.scale, fy=a.scale, interpolation=cv2.INTER_AREA))
if a.crop:
    x0, y0, s = map(int, a.crop.split(","))
    cv2.imwrite(a.out + "_crop.png", draw(bgr.copy(), gdf, tr, 2)[y0:y0 + s, x0:x0 + s])
print("polygons:", len(gdf), "->", a.out)
