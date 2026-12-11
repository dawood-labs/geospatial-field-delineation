"""Numbered close-ups of one site's result, so a person can point at a problem by image name and number.

The site is cut into cells (A1, A2, ... rows are letters, columns are numbers). In every cell image:
  yellow = kept fields (final.gpkg), each with its id;  red = dropped by the filter (dropped.gpkg), id with a D in front.
Usage: render_numbered.py <site> <basemap.tif> [--cell 700] [--scale 2]
Output: viz/numbered/<site>/<site>_<cell>.png and <site>_INDEX.png (the whole site with the cell grid).
"""
import argparse, warnings
from pathlib import Path
import cv2, numpy as np, rasterio, geopandas as gpd
from rasterio.windows import Window
warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser(); ap.add_argument("site"); ap.add_argument("basemap"); ap.add_argument("--cell", type=int, default=700); ap.add_argument("--scale", type=float, default=2.0)
a = ap.parse_args(); d = ROOT / "candidates" / "da_sites" / a.site; out = ROOT / "viz" / "numbered" / a.site; out.mkdir(parents=True, exist_ok=True)
layers = [(gpd.read_file(d / "final.gpkg"), (0, 255, 255), "")]
if (d / "dropped.gpkg").exists(): layers.append((gpd.read_file(d / "dropped.gpkg"), (0, 0, 255), "D"))
with rasterio.open(a.basemap) as ds:
    W, H, tr = ds.width, ds.height, ds.transform; inv = ~tr
    nx, ny = max(1, round(W / a.cell)), max(1, round(H / a.cell)); cw, ch = int(np.ceil(W / nx)), int(np.ceil(H / ny))
    def draw(img, c0, r0, k, label):
        for g, col, pre in layers:
            for gid, geom in zip(g["id"], g.geometry):
                for poly in getattr(geom, "geoms", [geom]):
                    xy = np.array(poly.exterior.coords)[:, :2]; c, r = inv * (xy[:, 0], xy[:, 1])
                    cv2.polylines(img, [(np.stack([c - c0, r - r0], 1) * k).round().astype(np.int32)], True, col, 2, cv2.LINE_AA)
                if label:
                    p = geom.representative_point(); c, r = inv * (p.x, p.y); x, y = int((c - c0) * k), int((r - r0) * k)
                    if 0 <= x < img.shape[1] and 0 <= y < img.shape[0]:
                        t = f"{pre}{int(gid)}"; (tw, th), _ = cv2.getTextSize(t, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
                        cv2.rectangle(img, (x - tw // 2 - 2, y - th - 2), (x + tw // 2 + 2, y + 3), (0, 0, 0), -1)
                        cv2.putText(img, t, (x - tw // 2, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, col, 1, cv2.LINE_AA)
    n = 0
    for j in range(ny):
        for i in range(nx):
            c0, r0 = i * cw, j * ch; w, h = min(cw, W - c0), min(ch, H - r0); name = f"{chr(65 + j)}{i + 1}"
            img = cv2.cvtColor(ds.read([1, 2, 3], window=Window(c0, r0, w, h)).transpose(1, 2, 0), cv2.COLOR_RGB2BGR)
            img = cv2.resize(img, None, fx=a.scale, fy=a.scale, interpolation=cv2.INTER_CUBIC); draw(img, c0, r0, a.scale, True)
            cv2.rectangle(img, (0, 0), (300, 30), (0, 0, 0), -1); cv2.putText(img, f"{a.site}  cell {name}", (6, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
            cv2.imwrite(str(out / f"{a.site}_{name}.png"), img); n += 1
    k = 1600 / max(W, H); idx = cv2.resize(cv2.cvtColor(ds.read([1, 2, 3]).transpose(1, 2, 0), cv2.COLOR_RGB2BGR), None, fx=k, fy=k, interpolation=cv2.INTER_AREA); draw(idx, 0, 0, k, False)
    for j in range(ny):
        for i in range(nx):
            x0, y0 = int(i * cw * k), int(j * ch * k); cv2.rectangle(idx, (x0, y0), (int(min((i + 1) * cw, W) * k), int(min((j + 1) * ch, H) * k)), (255, 255, 255), 2)
            cv2.rectangle(idx, (x0 + 4, y0 + 4), (x0 + 58, y0 + 40), (0, 0, 0), -1); cv2.putText(idx, f"{chr(65 + j)}{i + 1}", (x0 + 8, y0 + 32), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2, cv2.LINE_AA)
    cv2.imwrite(str(out / f"{a.site}_INDEX.png"), idx)
print(f"{a.site}: {n} cells ({ny} rows x {nx} columns) -> {out}")
