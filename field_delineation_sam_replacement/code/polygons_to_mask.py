"""Turn a polygon result into raster masks on the grid of its basemap (the DA v2 pipeline itself only writes polygons).

Usage: polygons_to_mask.py <fields.gpkg> <basemap.tif> <out_prefix>
Writes  <out_prefix>_mask_ids.tif     every pixel = the id of the field it lies in, 0 = no field (int32)
        <out_prefix>_mask_binary.tif  255 = inside a field, 0 = not (uint8)
        <out_prefix>_mask_boundaries.tif  255 = field boundary line, 2 px wide, 0 = elsewhere (uint8)
"""
import sys, warnings
import geopandas as gpd, numpy as np, rasterio, cv2
from rasterio.features import rasterize
warnings.filterwarnings("ignore")
src, bm, out = sys.argv[1:4]
g = gpd.read_file(src)
with rasterio.open(bm) as ds:
    g = g.to_crs(ds.crs); shape = (ds.height, ds.width); tr = ds.transform; prof = dict(driver="GTiff", width=ds.width, height=ds.height, count=1, crs=ds.crs, transform=tr, compress="deflate")
ids = g["id"].astype(int).values if "id" in g.columns else np.arange(1, len(g) + 1)
lab = rasterize([(q, int(i)) for q, i in zip(g.geometry, ids)], out_shape=shape, transform=tr, fill=0, dtype="int32")
inv = ~tr; edge = np.zeros(shape, np.uint8)
for q in g.geometry:
    for p in getattr(q, "geoms", [q]):
        for ring in [p.exterior, *p.interiors]:
            xy = np.array(ring.coords)[:, :2]; c, r = inv * (xy[:, 0], xy[:, 1]); cv2.polylines(edge, [np.stack([c, r], 1).round().astype(np.int32)], True, 255, 2)
for name, arr, dt in (("_mask_ids.tif", lab, "int32"), ("_mask_binary.tif", ((lab > 0) * 255).astype(np.uint8), "uint8"), ("_mask_boundaries.tif", edge, "uint8")):
    with rasterio.open(out + name, "w", dtype=dt, nodata=0 if dt == "int32" else None, **prof) as o: o.write(arr.astype(dt), 1)
print(f"{len(g)} fields -> {shape[1]} x {shape[0]} px | inside a field: {100 * (lab > 0).mean():.1f}% of pixels | distinct ids in the raster: {len(np.unique(lab)) - 1}")
