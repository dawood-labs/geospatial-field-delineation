#!/usr/bin/env python
"""
Post-processing tests for SAM 2.1 tiny output (2026-12-10). SAM stops each field mask short of the bund, so two
neighbours are separated by a strip (a double line), and its edges are wobbly. The model run is not repeated: this
works on an existing <site>_SAM2.1-tiny_fields_EPSG4326.gpkg.
  --grow-m M   every field grows into the empty pixels around it, up to M ground metres, the nearest field wins
               (skimage expand_labels on the zoom-19 grid of the site), so neighbours meet on one line in the bund
  --corners    then DA v2's own steps, unchanged: corner step (da_regularize_a.regularize, same parameters as
               da_run_site.py), completion (da_complete.complete) and clean_polygons.py -> as DA v2 final_clean
  --smooth-m S instead of --corners: shapely coverage_simplify with S ground metres (keeps one shared line)
Writes <out_dir>/<site>_SAM2.1-tiny_fields_EPSG4326.gpkg and <site>_post.json; the same name as a model run, so
sam2_eval.py and the results table treat it as one more test.
Usage: sam2_post.py <in.gpkg> <site> <basemap_z19.tif> <out_dir> [--grow-m 1.5] [--corners | --smooth-m 1.0]
"""
import argparse, json, math, subprocess, sys, time, warnings
from pathlib import Path
import numpy as np, rasterio, geopandas as gpd, shapely
from rasterio.features import rasterize, shapes
from skimage.segmentation import expand_labels
warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parent))
ap = argparse.ArgumentParser()
ap.add_argument("src"); ap.add_argument("site"); ap.add_argument("basemap"); ap.add_argument("out_dir", type=Path)
ap.add_argument("--grow-m", type=float, default=0); ap.add_argument("--corners", action="store_true")
ap.add_argument("--smooth-m", type=float, default=0); ap.add_argument("--min-m2", type=float, default=81)
a = ap.parse_args(); t0 = time.time(); a.out_dir.mkdir(parents=True, exist_ok=True)
g = gpd.read_file(a.src).to_crs(3857).reset_index(drop=True)
with rasterio.open(a.basemap) as ds: tr, H, W = ds.transform, ds.height, ds.width
lat = math.degrees(2 * math.atan(math.exp((tr.f + tr.e * H / 2) / 6378137.0)) - math.pi / 2); lat_k = math.cos(math.radians(lat))
px_m = abs(tr.a) * lat_k; info = {"src": a.src, "settings": {k: v for k, v in vars(a).items() if k not in ("src", "out_dir")}, "n_in": len(g)}
if a.grow_m > 0:
    lab = rasterize(((geom, i + 1) for i, geom in enumerate(g.geometry)), out_shape=(H, W), transform=tr, dtype="int32")
    lab = expand_labels(lab, distance=a.grow_m / px_m)
    geoms, ids = [], []
    for s_, v in shapes(lab, mask=lab > 0, transform=tr): geoms.append(shapely.geometry.shape(s_)); ids.append(int(v))
    g = gpd.GeoDataFrame({"field_id": ids}, geometry=geoms, crs=3857).dissolve("field_id", as_index=False)
    info["grow_px"] = round(a.grow_m / px_m, 1)
if a.corners:
    from da_regularize_a import regularize
    from da_complete import complete
    k = 1 / lat_k
    P = {"tol": 1.5 * k, "lmin": 5.0 * k, "node_r": 2.5 * k, "dmax": 4.0 * k, "trim": 1.0 * k, "amin": 35.0, "chamfer_rel": 0.4, "chamfer_max": 15.0 * k}
    g, info["corners"] = regularize(g, P); g, info["completion"] = complete(g, lat_k)
    tmp = a.out_dir / f"{a.site}_tmp_final.gpkg"; tmp_c = a.out_dir / f"{a.site}_tmp_clean.gpkg"
    g.to_file(tmp, driver="GPKG")
    rc = subprocess.run([sys.executable, "-W", "ignore", str(Path(__file__).resolve().parent / "clean_polygons.py"), str(tmp), "--out", str(tmp_c)], capture_output=True, text=True)
    if rc.returncode == 0: g = gpd.read_file(tmp_c).to_crs(3857); info["clean"] = "done"
    else: info["clean"] = "FAILED: " + (rc.stdout + rc.stderr)[-300:]
    tmp.unlink(missing_ok=True); tmp_c.unlink(missing_ok=True)
elif a.smooth_m > 0:
    g["geometry"] = shapely.coverage_simplify(g.geometry.values, tolerance=a.smooth_m / lat_k)
g = g[g.geometry.notna() & ~g.geometry.is_empty]
g = g[g.area * lat_k ** 2 >= a.min_m2].reset_index(drop=True)
g = g[["geometry"]].copy(); g["acres"] = g.area * lat_k ** 2 / 4046.8564
out = a.out_dir / f"{a.site}_SAM2.1-tiny_fields_EPSG4326.gpkg"; out.unlink(missing_ok=True)
g.to_crs(4326).to_file(out, driver="GPKG", layer=out.stem, engine="pyogrio")
info.update(polygons=len(g), acres=round(float(g.acres.sum()), 1), seconds=round(time.time() - t0, 1))
(a.out_dir / f"{a.site}_post.json").write_text(json.dumps(info, indent=1, default=str)); print(json.dumps({k: info[k] for k in ("n_in", "polygons", "acres", "seconds")}))
