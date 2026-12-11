#!/usr/bin/env python
"""Download Google satellite XYZ tiles for a bounding box and save one GeoTIFF mosaic (EPSG:3857).

Same tile source and zoom the production DAG uses (XYZ_URL_TEMPLATE, BASEMAP_ZOOM=19).
Usage: fetch_basemap.py <lon_min> <lat_min> <lon_max> <lat_max> <out.tif> [--zoom 19] [--pad 1]
                        [--source google|esri|bing|wayback] [--release N] [--like other.tif]
--source  google = production source (default); esri = Esri World Imagery; bing = Bing Aerial;
          wayback = an older release of Esri World Imagery (--release N). These were
          added on 2026-11-16 to compare imagery sources; check each provider's terms before any production use.
--like    take the tile range from an existing basemap made by this script (same zoom), so the new mosaic
          has exactly the same pixel grid; the four bounding-box numbers are then ignored (pass 0 0 0 0).
"""
import argparse, io, math, time
import numpy as np, requests, rasterio
from rasterio.transform import from_origin
from PIL import Image

URL = "https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}"
R = 6378137.0

def quadkey(x, y, z):
    q = ""
    for i in range(z, 0, -1):
        m = 1 << (i - 1); q += str((1 if x & m else 0) + (2 if y & m else 0))
    return q

def tile_url(source, x, y, z):
    if source == "esri": return f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
    if source == "wayback": return f"https://wayback.maptiles.arcgis.com/arcgis/rest/services/World_Imagery/WMTS/1.0.0/default028mm/MapServer/tile/{RELEASE}/{z}/{y}/{x}"
    if source == "bing": return f"https://ecn.t{(x + y) % 4}.tiles.virtualearth.net/tiles/a{quadkey(x, y, z)}.jpeg?g=1"
    return URL.format(x=x, y=y, z=z)

def tile_xy(lon, lat, z):
    n = 2 ** z
    x = int((lon + 180.0) / 360.0 * n)
    y = int((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n)
    return x, y

ap = argparse.ArgumentParser()
ap.add_argument("lon_min", type=float); ap.add_argument("lat_min", type=float)
ap.add_argument("lon_max", type=float); ap.add_argument("lat_max", type=float)
ap.add_argument("out"); ap.add_argument("--zoom", type=int, default=19); ap.add_argument("--pad", type=int, default=1)
ap.add_argument("--source", choices=["google", "esri", "bing", "wayback"], default="google"); ap.add_argument("--like")
ap.add_argument("--threads", type=int, default=8, help="tiles downloaded at the same time")
ap.add_argument("--release", type=int, help="Esri Wayback release number (see wayback_versions.py), with --source wayback")
a = ap.parse_args()
RELEASE = a.release
z = a.zoom
if a.like:
    with rasterio.open(a.like) as ref:
        _res = 2 * math.pi * R / (2 ** z * 256)
        assert abs(ref.transform.a - _res) < 1e-6, "--like basemap has a different zoom"
        x0 = round((ref.bounds.left + math.pi * R) / (_res * 256)); y0 = round((math.pi * R - ref.bounds.top) / (_res * 256))
        x1 = x0 + ref.width // 256 - 1; y1 = y0 + ref.height // 256 - 1
else:
    x0, y1 = tile_xy(a.lon_min, a.lat_min, z); x1, y0 = tile_xy(a.lon_max, a.lat_max, z)
    x0 -= a.pad; y0 -= a.pad; x1 += a.pad; y1 += a.pad
W, H = (x1 - x0 + 1) * 256, (y1 - y0 + 1) * 256
mosaic = np.zeros((H, W, 3), np.uint8)
s = requests.Session(); s.headers["User-Agent"] = "Mozilla/5.0"
def one(txy):
    tx, ty = txy
    for attempt in range(6):
        try:
            r = s.get(tile_url(a.source, tx, ty, z), timeout=30)
            if r.status_code == 200: return tx, ty, np.array(Image.open(io.BytesIO(r.content)).convert("RGB"))
        except requests.exceptions.RequestException: pass
        time.sleep(1 + 2 * attempt)
    raise SystemExit(f"tile {tx},{ty} could not be downloaded")
from concurrent.futures import ThreadPoolExecutor
with ThreadPoolExecutor(a.threads) as ex:
    for tx, ty, img in ex.map(one, [(tx, ty) for ty in range(y0, y1 + 1) for tx in range(x0, x1 + 1)]):
        mosaic[(ty - y0) * 256:(ty - y0 + 1) * 256, (tx - x0) * 256:(tx - x0 + 1) * 256] = img
world = 2 * math.pi * R
res = world / (2 ** z * 256)
west = x0 * 256 * res - world / 2; north = world / 2 - y0 * 256 * res
with rasterio.open(a.out, "w", driver="GTiff", width=W, height=H, count=3, dtype="uint8", crs="EPSG:3857",
                   transform=from_origin(west, north, res, res), compress="deflate") as d:
    d.write(np.transpose(mosaic, (2, 0, 1)))
print(f"tiles {(x1-x0+1)}x{(y1-y0+1)} -> {W}x{H}px res {res:.3f} m -> {a.out}")
