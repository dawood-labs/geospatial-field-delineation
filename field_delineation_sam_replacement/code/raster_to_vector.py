"""
The ONE conversion of the raster-first pipeline: final instance raster -> polygons. Nothing else is done to the
shapes here; the optional second file adds the corner step (straight sides, sharp corners), which cannot be done
on a raster. Acres come from the raster's pixel counts.
Usage: raster_to_vector.py <instance-ids.tif> <out.gpkg> [--corners <out_corners.gpkg>]
"""
import argparse, json, sys, time, warnings
from pathlib import Path
import geopandas as gpd, numpy as np, rasterio, shapely
from rasterio.features import shapes
warnings.filterwarnings("ignore"); sys.path.insert(0, str(Path(__file__).resolve().parent))
from raster_sieve import pixel_acres
ap = argparse.ArgumentParser(); ap.add_argument("raster"); ap.add_argument("out"); ap.add_argument("--corners"); a = ap.parse_args(); t0 = time.perf_counter()
with rasterio.open(a.raster) as d: x = d.read(1); tr = d.transform; crs = d.crs; pxac = pixel_acres(d)
x = np.where(x >= 2, x, 0).astype(np.int32); parts = {}
for g, v in shapes(x, mask=x > 0, transform=tr, connectivity=4): parts.setdefault(int(v), []).append(shapely.geometry.shape(g))
ids = sorted(parts); geoms = [parts[i][0] if len(parts[i]) == 1 else shapely.union_all(parts[i]) for i in ids]; cnt = np.bincount(x.ravel())
g = gpd.GeoDataFrame({"id": ids, "acres": [round(float(cnt[i] * pxac), 4) for i in ids]}, geometry=geoms, crs=crs); g.to_file(a.out, driver="GPKG", layer=Path(a.out).stem)
v = g.geometry.values; rep = {"fields": len(g), "acres": round(float(g.acres.sum()), 2), "multi_part": int((g.geom_type != "Polygon").sum()), "invalid": int((~g.is_valid).sum()), "vertices": int(shapely.get_num_coordinates(v).sum()), "seconds": round(time.perf_counter() - t0, 1)}
if a.corners:
    from da_regularize_a import regularize
    t1 = time.perf_counter(); lat_k = (pxac * 4046.86) ** 0.5 / abs(tr.a); k = 1 / lat_k
    P = {"tol": 1.5 * k, "lmin": 5.0 * k, "node_r": 2.5 * k, "dmax": 4.0 * k, "trim": 1.0 * k, "amin": 35.0, "chamfer_rel": 0.4, "chamfer_max": 15.0 * k}
    c, st = regularize(g, P); c["acres"] = (c.geometry.area * lat_k ** 2 / 4046.8564).round(4); c.to_file(a.corners, driver="GPKG", layer=Path(a.corners).stem)
    w = c.geometry.values; t = shapely.STRtree(w); i, j = t.query(w, predicate="intersects"); m = i < j
    rep["corners"] = {"fields": len(c), "acres": round(float(c.acres.sum()), 2), "vertices": int(shapely.get_num_coordinates(w).sum()), "overlap_acres": round(float(shapely.area(shapely.intersection(w[i[m]], w[j[m]])).sum()) * lat_k ** 2 / 4046.8564, 4),
                      "invalid": int((~c.is_valid).sum()), "multi_part": int((c.geom_type != "Polygon").sum()), "seconds": round(time.perf_counter() - t1, 1)}
print(json.dumps(rep))
