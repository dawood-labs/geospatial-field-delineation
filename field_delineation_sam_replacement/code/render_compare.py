"""Side-by-side close-ups for judging by eye: every panel shows one result over its own basemap, same window.

Usage: render_compare.py <out.png> --win <col> <row> <width> [<height>] [--scale 1.5]
                         --panel <basemap.tif> <result.gpkg> <label>  [--panel ...]
The window is in pixels of the basemaps, which must share one pixel grid (fetch_basemap.py --like).
"""
import argparse, warnings
import cv2, numpy as np, rasterio, geopandas as gpd
from rasterio.windows import Window
warnings.filterwarnings("ignore")
ap = argparse.ArgumentParser()
ap.add_argument("out"); ap.add_argument("--win", type=int, nargs="+", default=[0, 0, 640], help="col row width [height]"); ap.add_argument("--scale", type=float, default=1.5)
ap.add_argument("--panel", nargs=3, action="append", required=True, metavar=("BASEMAP", "GPKG", "LABEL"))
a = ap.parse_args(); c0, r0, n = a.win[:3]; nh = a.win[3] if len(a.win) > 3 else n; panels = []
for bm, path, label in a.panel:
    with rasterio.open(bm) as ds:
        img = cv2.cvtColor(ds.read([1, 2, 3], window=Window(c0, r0, n, nh)).transpose(1, 2, 0), cv2.COLOR_RGB2BGR); inv = ~ds.transform
        box = rasterio.windows.bounds(Window(c0, r0, n, nh), ds.transform)
    p = cv2.resize(img, None, fx=a.scale, fy=a.scale, interpolation=cv2.INTER_CUBIC if a.scale >= 1 else cv2.INTER_AREA)
    for geom in gpd.read_file(path, bbox=box).geometry:
        for poly in getattr(geom, "geoms", [geom]):
            for ring in [poly.exterior, *poly.interiors]:
                xy = np.array(ring.coords)[:, :2]; c, r = inv * (xy[:, 0], xy[:, 1])
                cv2.polylines(p, [(np.stack([c - c0, r - r0], 1) * a.scale).round().astype(np.int32)], True, (0, 255, 255), 2, cv2.LINE_AA)
    cv2.rectangle(p, (0, 0), (14 * len(label) + 16, 34), (0, 0, 0), -1)
    cv2.putText(p, label, (8, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (255, 255, 255), 2, cv2.LINE_AA)
    if panels: panels.append(np.full((p.shape[0], 6, 3), 255, np.uint8))
    panels.append(p)
cv2.imwrite(a.out, np.hstack(panels)); print(a.out)
