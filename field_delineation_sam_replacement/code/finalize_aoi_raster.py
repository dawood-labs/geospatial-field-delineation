"""
Join the per-block deliveries of run_aoi_raster.py --deliver into the final files (2026-11-23). Nothing is recomputed:
  rasters  a VRT over the per-block owned-field rasters (nodata 0, so an empty pixel never covers a field), then one
           compressed GeoTIFF per raster written from it with GDAL's multithreaded translate, plus a 255/0 binary
  image    a VRT over the per-block images, translated to one JPEG GeoTIFF with overviews
  vectors  the per-block GeoPackages appended into one per kind (conversion only, corner step)
Usage: finalize_aoi_raster.py <work_dir> <out_dir> [--prefix NAME]
"""
import argparse, json, subprocess, sys, time
from pathlib import Path
import numpy as np
from osgeo import gdal
gdal.UseExceptions()
ap = argparse.ArgumentParser(); ap.add_argument("work"); ap.add_argument("out"); ap.add_argument("--prefix", default=""); ap.add_argument("--conf", default="0.05", help="model confidence of the run, only for the file name"); ap.add_argument("--blocks", help="comma-separated blocks to join (default: all)"); ap.add_argument("--no-image", action="store_true", help="skip the image mosaic (saves disk; the block images stay in the work folder)"); a = ap.parse_args()
W, O = Path(a.work), Path(a.out); O.mkdir(parents=True, exist_ok=True); D = W / "deliver"; t0 = time.perf_counter(); rep = {}; P = a.prefix
KEEP = set(a.blocks.split(",")) if a.blocks else None
ok = lambda f: (".part" not in f.name) and (KEEP is None or f.stem in KEEP)
def say(*x): print(time.strftime("%H:%M:%S"), *x, flush=True)
co = ["COMPRESS=DEFLATE", "PREDICTOR=2", "TILED=YES", "BIGTIFF=IF_SAFER", "NUM_THREADS=2", "SPARSE_OK=TRUE"]
for kind, name in (("model", f"1_MODEL-MASK_conf{a.conf}"), ("final", "2_FINAL-MASK")):
    files = sorted(str(f) for f in (D / kind).glob("*.tif") if ok(f))
    vrt = O / f"{P}{name}_instance-ids.vrt"; gdal.BuildVRT(str(vrt), files, srcNodata=0, VRTNodata=0)
    tif = O / f"{P}{name}_instance-ids.tif"; gdal.Translate(str(tif), str(vrt), creationOptions=co); vrt.unlink()
    ds = gdal.Open(str(tif)); b = ds.GetRasterBand(1); xs, ys = ds.RasterXSize, ds.RasterYSize
    drv = gdal.GetDriverByName("GTiff"); bo = drv.Create(str(O / f"{P}{name}_binary.tif"), xs, ys, 1, gdal.GDT_Byte, ["COMPRESS=DEFLATE", "TILED=YES", "BIGTIFF=IF_SAFER", "SPARSE_OK=TRUE"])
    bo.SetGeoTransform(ds.GetGeoTransform()); bo.SetProjection(ds.GetProjection()); counts = {}
    for r in range(0, ys, 1024):                                # 1024 rows at a time: 4096 rows of a big circle used about 3 GB (OOM 2026-12-03)
        h = min(1024, ys - r); x = b.ReadAsArray(0, r, xs, h); bo.GetRasterBand(1).WriteArray(((x > 0) * 255).astype(np.uint8), 0, r)
        u, c = np.unique(x[x > 0], return_counts=True)
        for k_, v in zip(u.tolist(), c.tolist()): counts[k_] = counts.get(k_, 0) + v
    bo = None; ds = None
    for f in (tif, O / f"{P}{name}_binary.tif"):
        d = gdal.Open(str(f), gdal.GA_Update); d.BuildOverviews("NEAREST", [f_ for f_ in (2, 4, 8, 16, 32, 64) if min(xs, ys) // f_ >= 256]); d = None
    gt = gdal.Open(str(tif)).GetGeoTransform(); lat = np.degrees(2 * np.arctan(np.exp((gt[3] + gt[5] * ys / 2) / 6378137.0)) - np.pi / 2); pxac = (gt[1] * np.cos(np.radians(lat))) ** 2 / 4046.8564
    rep[name] = {"blocks": len(files), "fields": len(counts), "acres": round(sum(counts.values()) * pxac, 1), "width_px": xs, "height_px": ys}; say(name, rep[name])
if not a.no_image:
    imgs = sorted(str(f) for f in (W / "images").glob("*.tif") if ok(f))
    vrt = O / f"{P}0_IMAGE.vrt"; gdal.BuildVRT(str(vrt), imgs)
    img = O / f"{P}0_IMAGE.tif"; gdal.Translate(str(img), str(vrt), creationOptions=["COMPRESS=JPEG", "PHOTOMETRIC=YCBCR", "JPEG_QUALITY=90", "TILED=YES", "BIGTIFF=IF_SAFER", "NUM_THREADS=2"]); vrt.unlink()
    d = gdal.Open(str(img), gdal.GA_Update); d.BuildOverviews("AVERAGE", [f for f in (2, 4, 8, 16, 32, 64) if min(d.RasterXSize, d.RasterYSize) // f >= 256]); d = None; say("image done")
import geopandas as gpd, shapely
for kind, name in (("vector_conversion", "3_FINAL-FIELDS"), ("vector_corner", "4_FINAL-FIELDS_corner-step")):
    out = O / f"{P}{name}.gpkg"; out.unlink(missing_ok=True); n = 0; ac = 0.0
    for f in sorted((D / kind).glob("*.gpkg")):
        if not ok(f): continue
        g = gpd.read_file(f, engine="pyogrio"); g.to_file(out, driver="GPKG", layer=out.stem, engine="pyogrio", append=out.exists()); n += len(g); ac += float(g.acres.sum())
    rep[name] = {"fields": n, "acres": round(ac, 1)}; say(name, rep[name])
rep["seconds"] = round(time.perf_counter() - t0); (O / f"{P}_report.json").write_text(json.dumps(rep, indent=2)); say(json.dumps(rep))
