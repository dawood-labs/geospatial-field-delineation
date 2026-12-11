"""Fetch a Sentinel-2 L2A true-colour image (10 m) for the area of an existing basemap, near a given date.

Open data from the Element84 Earth Search STAC (no account needed). Writes two files:
  <out>_native.tif   10 m ground pixels, EPSG:3857, at least --min-km wide around the basemap (the model needs context)
  <out>_ongrid.tif   the same picture resampled onto the basemap's pixel grid, for side-by-side display only
Usage: fetch_sentinel2.py <basemap.tif> <out_prefix> --date YYYY-MM-DD [--days 20] [--cloud 20] [--min-km 5.2]
"""
import argparse, datetime as dt, math, requests, numpy as np, rasterio
from rasterio.warp import transform_bounds, reproject, Resampling
from rasterio.transform import from_origin
ap = argparse.ArgumentParser()
ap.add_argument("basemap"); ap.add_argument("out"); ap.add_argument("--date", required=True)
ap.add_argument("--days", type=int, default=20); ap.add_argument("--cloud", type=float, default=20); ap.add_argument("--min-km", type=float, default=5.2)
a = ap.parse_args(); d0 = dt.date.fromisoformat(a.date)
with rasterio.open(a.basemap) as ds:
    b = ds.bounds; grid = (ds.transform, ds.width, ds.height, ds.crs)
ll = transform_bounds("EPSG:3857", "EPSG:4326", *b); lat = (ll[1] + ll[3]) / 2; k = 1 / math.cos(math.radians(lat))
r = requests.post("https://earth-search.aws.element84.com/v1/search", timeout=90, json={"collections": ["sentinel-2-l2a"], "bbox": list(ll), "limit": 100,
    "datetime": f"{d0 - dt.timedelta(days=a.days)}T00:00:00Z/{d0 + dt.timedelta(days=a.days)}T23:59:59Z", "query": {"eo:cloud_cover": {"lt": a.cloud}}}).json()
f = r.get("features", [])
if not f: raise SystemExit(f"no Sentinel-2 scene within {a.days} days of {a.date} under {a.cloud} % cloud")
f.sort(key=lambda x: (abs((dt.date.fromisoformat(x["properties"]["datetime"][:10]) - d0).days), x["properties"]["eo:cloud_cover"]))
it = f[0]; when = it["properties"]["datetime"][:10]; href = it["assets"]["visual"]["href"]
px = 10.0 * k; half = max(a.min_km * 1000 * k, b.right - b.left, b.top - b.bottom) / 2; cx, cy = (b.left + b.right) / 2, (b.top + b.bottom) / 2
n = int(math.ceil(2 * half / px)); tr = from_origin(cx - n * px / 2, cy + n * px / 2, px, px)
with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", AWS_NO_SIGN_REQUEST="YES"), rasterio.open(href) as src:
    nat = np.zeros((3, n, n), np.uint8)
    reproject(rasterio.band(src, [1, 2, 3]), nat, dst_transform=tr, dst_crs="EPSG:3857", resampling=Resampling.bilinear)
    ong = np.zeros((3, grid[2], grid[1]), np.uint8)
    reproject(rasterio.band(src, [1, 2, 3]), ong, dst_transform=grid[0], dst_crs=grid[3], resampling=Resampling.cubic)
for arr, t, name in ((nat, tr, "_native.tif"), (ong, grid[0], "_ongrid.tif")):
    with rasterio.open(a.out + name, "w", driver="GTiff", width=arr.shape[2], height=arr.shape[1], count=3, dtype="uint8", crs="EPSG:3857", transform=t, compress="deflate") as o: o.write(arr)
print(f"Sentinel-2 {it['id']} date {when} cloud {it['properties']['eo:cloud_cover']:.1f} % -> {a.out}_native.tif {n}x{n}px ({px:.2f} m in EPSG:3857 = 10 m ground), blank share {(nat.max(axis=0) == 0).mean():.3f}")
