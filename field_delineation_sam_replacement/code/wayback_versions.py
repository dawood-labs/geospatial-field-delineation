"""List the distinct versions of Esri World Imagery (Wayback archive) at the centre of a basemap.

Many Wayback releases show the same picture at a given place. This downloads one tile per release at the
basemap centre and groups identical tiles, so each line is one really different image and the release where
it first appeared.   Usage: wayback_versions.py <basemap.tif> [--zoom 18]
"""
import argparse, hashlib, math, requests, rasterio
ap = argparse.ArgumentParser(); ap.add_argument("basemap"); ap.add_argument("--zoom", type=int, default=18); a = ap.parse_args()
R = 6378137.0; z = a.zoom
with rasterio.open(a.basemap) as ds:
    cx, cy = (ds.bounds.left + ds.bounds.right) / 2, (ds.bounds.top + ds.bounds.bottom) / 2
res = 2 * math.pi * R / (2 ** z * 256); x = int((cx + math.pi * R) / (res * 256)); y = int((math.pi * R - cy) / (res * 256))
s = requests.Session(); s.headers["User-Agent"] = "Mozilla/5.0"
cfg = s.get("https://s3-us-west-2.amazonaws.com/config.maptiles.arcgis.com/waybackconfig.json", timeout=30).json()
rel = sorted((v["itemTitle"][-11:-1], int(k)) for k, v in cfg.items())
seen = {}
for date, num in rel:
    r = s.get(f"https://wayback.maptiles.arcgis.com/arcgis/rest/services/World_Imagery/WMTS/1.0.0/default028mm/MapServer/tile/{num}/{z}/{y}/{x}", timeout=30)
    if r.status_code != 200 or len(r.content) < 1500: continue          # missing or blank tile
    h = hashlib.md5(r.content).hexdigest()
    if h not in seen: seen[h] = (date, num, len(r.content)); print(f"first seen in release {date}  number {num:6d}  tile {len(r.content)} bytes", flush=True)
print(f"{len(seen)} distinct versions in {len(rel)} releases")
