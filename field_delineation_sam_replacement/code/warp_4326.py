"""
Whole-AOI deliverables in EPSG:4326 as ONE mosaic each, straight from the per-block files of a run_aoi_raster.py
--deliver run (the person's rule of 2026-12-03/04: EPSG:4326, one file per AOI, never per block or circle).
Written 2026-12-04 for Mirpurkhas; the original was lost with the old machine and this is a rewrite (2026-12-09)
following what was reported then (2,908 of 2,908 fields kept on a two-block test; model mask 1,019 MB, 29 min).

  mask   <work>/deliver/<model|final>/*.tif  -> VRT (nodata 0) -> gdalwarp to EPSG:4326, NEAREST (field ids are labels,
         never averaged), int32, deflate, tiled, BigTIFF, overviews (NEAREST). Pixel size: GDAL's default for the warp.
  vector <work>/deliver/vector_corner/*.gpkg (or vector_conversion) appended block by block into one gpkg in 4326,
         polygons made invalid by the reprojection repaired (polygon parts kept).
  image  <work>/images/*.tif -> JPEG GeoTIFF in 4326 (only with --image; about 9 GB free needed for Mirpurkhas).

Usage: warp_4326.py mask   <work> <kind: model|final> <out.tif>
       warp_4326.py vector <work> <kind: vector_corner|vector_conversion> <out.gpkg>
       warp_4326.py image  <work> <out.tif>
Afterwards it prints field count and acres of the result (masks: from the pixels at the AOI's latitude).
"""
import sys, time, json
from pathlib import Path
import numpy as np
from osgeo import gdal
gdal.UseExceptions()
gdal.SetConfigOption("GDAL_CACHEMAX", "512")
def say(*x): print(time.strftime("%H:%M:%S"), *x, flush=True)
mode = sys.argv[1]; W = Path(sys.argv[2]); t0 = time.time()

def overviews(path, resampling):
    d = gdal.Open(str(path), gdal.GA_Update)
    d.BuildOverviews(resampling, [f for f in (2, 4, 8, 16, 32, 64, 128) if min(d.RasterXSize, d.RasterYSize) // f >= 256]); d = None

if mode == "mask":
    kind, out = sys.argv[3], Path(sys.argv[4])
    files = sorted(str(f) for f in (W / "deliver" / kind).glob("*.tif") if ".part" not in f.name)
    if not files: sys.exit(f"no block rasters in {W / 'deliver' / kind}")
    vrt = out.with_suffix(".vrt"); gdal.BuildVRT(str(vrt), files, srcNodata=0, VRTNodata=0)
    tmp = out.with_suffix(".part.tif")
    gdal.Warp(str(tmp), str(vrt), dstSRS="EPSG:4326", resampleAlg="near", srcNodata=0, dstNodata=0, outputType=gdal.GDT_Int32,
              multithread=True, warpMemoryLimit=256, creationOptions=["COMPRESS=DEFLATE", "PREDICTOR=2", "TILED=YES", "BIGTIFF=YES", "NUM_THREADS=2", "SPARSE_OK=TRUE"])
    vrt.unlink(); overviews(tmp, "NEAREST"); tmp.rename(out)
    ds = gdal.Open(str(out)); b = ds.GetRasterBand(1); xs, ys = ds.RasterXSize, ds.RasterYSize; gt = ds.GetGeoTransform(); counts = {}
    for r in range(0, ys, 1024):
        x = b.ReadAsArray(0, r, xs, min(1024, ys - r)); u, c = np.unique(x[x > 0], return_counts=True)
        for k, v in zip(u.tolist(), c.tolist()): counts[k] = counts.get(k, 0) + v
    lat = gt[3] + gt[5] * ys / 2; m_per_deg = 111320.0
    pxac = (gt[1] * m_per_deg * np.cos(np.radians(lat))) * (abs(gt[5]) * m_per_deg) / 4046.8564
    say(json.dumps({"file": out.name, "blocks": len(files), "fields": len(counts), "acres": round(sum(counts.values()) * pxac, 1),
                    "width_px": xs, "height_px": ys, "seconds": round(time.time() - t0)}))
elif mode == "vector":
    import geopandas as gpd, shapely
    kind, out = sys.argv[3], Path(sys.argv[4]); out.unlink(missing_ok=True); n = 0; ac = 0.0; fixed = 0
    fs = sorted(f for f in (W / "deliver" / kind).glob("*.gpkg") if ".part" not in f.name)
    for i, f in enumerate(fs):
        g = gpd.read_file(f, engine="pyogrio")
        if len(g) == 0: continue
        g = g.to_crs(4326); bad = ~g.is_valid
        if bad.any():
            fixed += int(bad.sum())
            g.loc[bad, "geometry"] = [shapely.union_all([p for p in getattr(x, "geoms", [x]) if p.geom_type in ("Polygon", "MultiPolygon")]) for x in shapely.make_valid(g.loc[bad, "geometry"].values)]
        g.to_file(out, driver="GPKG", layer=out.stem, engine="pyogrio", append=out.exists()); n += len(g); ac += float(g.acres.sum())
        if i % 100 == 0: say(f"{i}/{len(fs)} blocks")
    say(json.dumps({"file": out.name, "blocks": len(fs), "fields": n, "acres": round(ac, 1), "repaired": fixed, "seconds": round(time.time() - t0)}))
elif mode == "image":
    out = Path(sys.argv[3]); imgs = sorted(str(f) for f in (W / "images").glob("*.tif") if ".part" not in f.name)
    vrt = out.with_suffix(".vrt"); gdal.BuildVRT(str(vrt), imgs); tmp = out.with_suffix(".part.tif")
    gdal.Warp(str(tmp), str(vrt), dstSRS="EPSG:4326", resampleAlg="bilinear", multithread=True, warpMemoryLimit=256,
              creationOptions=["COMPRESS=JPEG", "PHOTOMETRIC=YCBCR", "JPEG_QUALITY=90", "TILED=YES", "BIGTIFF=YES", "NUM_THREADS=2"])
    vrt.unlink(); overviews(tmp, "AVERAGE"); tmp.rename(out); say(f"image done, {round(time.time() - t0)} s")
else:
    sys.exit(__doc__)
