"""Run a Fields of The World (FTW) model on one of our sites and bring the result into our comparison format.

FTW models are U-Nets for Sentinel-2 (10 m): they need an 8-band stack (red, green, blue, near-infrared of two
dates, start and end of the growing season) and give a 3-class raster (background, field, boundary) that is then
polygonized. They cannot take the Google RGB basemap. So: the FTW tool fetches the two Sentinel-2 scenes for a
5 km box around the site (the model needs context), predicts, polygonizes; this script then cuts the polygons
to the site extent, scores them like the DA runs and draws them over the Google basemap.

Usage: ftw_run_site.py <place> <google_basemap.tif> <bbox "minx,miny,maxx,maxy"> [--model FTW_PRUE_EFNET_B5] [--year 2025] [--cloud 20] [--buffer 14]
Output: candidates/ftw_sites/<place>_<model>/ (inference_data.tif, inference_output.tif, polygons.gpkg,
        final_in_site.gpkg, info.json) and viz/site_<place>_ftw_<model>_final.png
"""
import argparse, json, shutil, subprocess, sys, threading, time, warnings
from pathlib import Path
import geopandas as gpd, numpy as np, rasterio, shapely
warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from da_run_site import ROOT, overlay, score, corner_dist, gpu_used_mib
ap = argparse.ArgumentParser(); ap.add_argument("place"); ap.add_argument("basemap", type=Path); ap.add_argument("bbox")
ap.add_argument("--model", default="FTW_PRUE_EFNET_B5"); ap.add_argument("--year", type=int, default=2025)
ap.add_argument("--cloud", type=int, default=20, help="maximum cloud cover of a Sentinel-2 scene, percent"); ap.add_argument("--buffer", type=int, default=14, help="days searched around each season date")
a = ap.parse_args(); FTW = str(ROOT / ".venv" / "bin" / "ftw")
d = ROOT / "candidates" / "ftw_sites" / f"{a.place}_{a.model}"; d.mkdir(parents=True, exist_ok=True)
data = ROOT / "candidates" / "ftw_sites" / f"{a.place}_inference_data.tif"       # the Sentinel-2 stack, shared by all models of a site
idle, peak, stop = gpu_used_mib(), [0], threading.Event()
def watch():
    while not stop.wait(0.3): peak[0] = max(peak[0], gpu_used_mib())
th = threading.Thread(target=watch, daemon=True); th.start(); t0 = time.perf_counter(); log = (d / "run.log").open("w")
if not data.exists():
    rc = subprocess.run([FTW, "inference", "all", f"--bbox={a.bbox}", f"--year={a.year}", f"--out={d}", f"--model={a.model}", "--gpu=0", "--overwrite", f"--cloud_cover_max={a.cloud}", f"--buffer_days={a.buffer}"], stdout=log, stderr=subprocess.STDOUT).returncode
    if (d / "inference_data.tif").exists(): shutil.copy2(d / "inference_data.tif", data)
else:
    rc = subprocess.run([FTW, "inference", "run", str(data), "--model", a.model, "--out", str(d / "inference_output.tif"), "--gpu", "0", "--overwrite"], stdout=log, stderr=subprocess.STDOUT).returncode
dt = time.perf_counter() - t0; stop.set(); th.join()
if rc != 0 or not (d / "inference_output.tif").exists(): raise SystemExit(f"FTW failed, see {d / 'run.log'}")
subprocess.run([FTW, "inference", "polygonize", str(d / "inference_output.tif"), "--out", str(d / "polygons.gpkg"), "--overwrite"], stdout=log, stderr=subprocess.STDOUT)
with rasterio.open(a.basemap) as ds: ext = shapely.box(*ds.bounds)
g = gpd.read_file(d / "polygons.gpkg").to_crs(3857); allf = len(g)
g["geometry"] = g.geometry.intersection(ext); g = g[~g.geometry.is_empty & g.geom_type.isin(["Polygon", "MultiPolygon"])].explode(index_parts=False)
k = float(np.cos(np.radians(gpd.GeoSeries([ext.centroid], crs=3857).to_crs(4326).y.iloc[0])))
g["acres"] = g.area * k * k / 4046.86; g = g[g.acres >= 0.02].reset_index(drop=True); g = g[["geometry", "acres"]]; g["id"] = np.arange(1, len(g) + 1)
g.to_file(d / "final_in_site.gpkg", driver="GPKG")
with rasterio.open(d / "inference_output.tif") as o: cls = o.read(1)
info = {"place": a.place, "model": a.model, "year": a.year, "bbox": a.bbox, "cloud_cover_max": a.cloud, "buffer_days": a.buffer, "wall_s": round(dt, 1), "gpu_peak_mib": max(peak[0] - idle, 0),
        "fields_in_5km_box": allf, "fields_in_site": len(g), "acres_in_site": round(float(g.acres.sum()), 1), "median_acres": round(float(g.acres.median()), 2) if len(g) else None,
        "class_share": {str(int(c)): round(float((cls == c).mean()), 3) for c in np.unique(cls)}}
ref = gpd.read_file(ROOT / "fields-sample.gpkg").to_crs(3857)
if len(g) and g.intersects(ref.geometry.union_all()).any(): info["final"] = {**score(g, ref), **corner_dist(g, ref)}
overlay(a.basemap, [(g, (0, 255, 255))], ROOT / "viz" / f"site_{a.place}_ftw_{a.model}_final.png")
(d / "info.json").write_text(json.dumps(info, indent=2)); print(json.dumps(info))
