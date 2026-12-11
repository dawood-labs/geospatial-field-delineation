"""
Vectorize a large instance raster without loading it into memory (GDAL Polygonize reads it line by line).
This is the ONE conversion of the raster-first pipeline; acres come from the raster's pixel counts (<prefix>_pixels.npy
written by join_aoi_raster.py). Optional second file: the same with the corner step (the one step a raster cannot do).
Usage: raster_to_vector_big.py <instance-ids.tif> <pixels.npy> <out.gpkg> [--corners <out_corners.gpkg>]
"""
import argparse, json, math, sys, time, warnings
from pathlib import Path
import numpy as np
from osgeo import gdal, ogr, osr
warnings.filterwarnings("ignore"); sys.path.insert(0, str(Path(__file__).resolve().parent))
ap = argparse.ArgumentParser(); ap.add_argument("raster"); ap.add_argument("pixels"); ap.add_argument("out"); ap.add_argument("--corners"); a = ap.parse_args(); t0 = time.perf_counter()
src = gdal.Open(a.raster); band = src.GetRasterBand(1); tmp = a.out + ".tmp.gpkg"; Path(tmp).unlink(missing_ok=True)
drv = ogr.GetDriverByName("GPKG"); ds = drv.CreateDataSource(tmp); srs = osr.SpatialReference(); srs.ImportFromWkt(src.GetProjection())
lyr = ds.CreateLayer("parts", srs, ogr.wkbPolygon); lyr.CreateField(ogr.FieldDefn("id", ogr.OFTInteger))
gdal.Polygonize(band, band, lyr, 0, ["8CONNECTED=NO"], callback=None); ds = None
print(f"polygonize {time.perf_counter() - t0:.0f} s", flush=True)
import geopandas as gpd, shapely
g = gpd.read_file(tmp, engine="pyogrio"); g = g[g.id > 0]
if g.id.duplicated().any(): g = g.dissolve(by="id", as_index=False)                   # a number in two pieces becomes one feature
bad = ~g.is_valid
if bad.any(): g.loc[bad, "geometry"] = shapely.make_valid(g.geometry[bad].values, method="structure")   # rings touching at a corner pixel
tab = np.load(a.pixels); gt = src.GetGeoTransform(); yc = gt[3] + gt[5] * src.RasterYSize / 2; lat = math.degrees(2 * math.atan(math.exp(yc / 6378137.0)) - math.pi / 2)
pxac = (gt[1] * math.cos(math.radians(lat))) ** 2 / 4046.8564; px = dict(zip(tab[:, 0].tolist(), tab[:, 1].tolist()))
g["acres"] = [round(px.get(int(i), 0) * pxac, 4) for i in g.id]; g = g[["id", "acres", "geometry"]].sort_values("id").reset_index(drop=True)
g.to_file(a.out, driver="GPKG", layer=Path(a.out).stem, engine="pyogrio"); Path(tmp).unlink(missing_ok=True)
v = g.geometry.values; rep = {"fields": len(g), "acres": round(float(g.acres.sum()), 1), "multi_part": int((g.geom_type != "Polygon").sum()), "invalid": int((~g.is_valid).sum()), "seconds": round(time.perf_counter() - t0, 1)}
print(json.dumps(rep), flush=True)
if a.corners:
    from da_regularize_a import regularize
    t1 = time.perf_counter(); lat_k = math.cos(math.radians(lat)); k = 1 / lat_k
    P = {"tol": 1.5 * k, "lmin": 5.0 * k, "node_r": 2.5 * k, "dmax": 4.0 * k, "trim": 1.0 * k, "amin": 35.0, "chamfer_rel": 0.4, "chamfer_max": 15.0 * k}
    c, st = regularize(g, P); c["acres"] = (c.geometry.area * lat_k ** 2 / 4046.8564).round(4); c.to_file(a.corners, driver="GPKG", layer=Path(a.corners).stem, engine="pyogrio")
    w = c.geometry.values; t = shapely.STRtree(w); i, j = t.query(w, predicate="intersects"); m = i < j
    rep["corners"] = {"fields": len(c), "acres": round(float(c.acres.sum()), 1), "overlap_acres": round(float(shapely.area(shapely.intersection(w[i[m]], w[j[m]])).sum()) * lat_k ** 2 / 4046.8564, 3), "invalid": int((~c.is_valid).sum()), "seconds": round(time.perf_counter() - t1, 1)}
print(json.dumps(rep))
