"""
Image-side tests (2026-11-20): does a different way of giving the image to the model make it see field shapes better?
Each variant is run with the final settings on the Lahore 2 km block and on the Punjab sample (16 reference fields),
through the normal pipeline up to the completion step (no cleaning), and compared with the base run.
Usage: eval_image_tests.py [variant ...]      (no arguments = all)    Results: candidates/da_imgtests/results.csv
"""
import csv, json, subprocess, sys, time, warnings
from pathlib import Path
import cv2, geopandas as gpd, numpy as np, rasterio
from rasterio.features import rasterize
warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent; PY = str(ROOT / ".venv" / "bin" / "python"); SD = "da_imgtests"; OUT = ROOT / "candidates" / SD; OUT.mkdir(exist_ok=True)
AREAS = {"lahore": ROOT / "data/my_aoi_pilot/basemap_z18.tif", "punjab": ROOT / "data/sample_pk/basemap_z18.tif"}
def pct(img, lo, hi):
    a = rasterio.open(img).read([1, 2, 3]); return [float(np.percentile(a[i], lo)) for i in range(3)], [float(np.percentile(a[i], hi)) for i in range(3)]
def z19down(area):                                              # zoom 19 shrunk to the zoom 18 grid by area averaging
    src = AREAS[area].with_name("basemap_z19.tif"); dst = OUT / f"{area}_z19down.tif"
    if not dst.exists():
        with rasterio.open(src) as d: a = d.read([1, 2, 3]).transpose(1, 2, 0); prof = d.profile; tr = d.transform
        b = cv2.resize(a, (a.shape[1] // 2, a.shape[0] // 2), interpolation=cv2.INTER_AREA); prof.update(width=b.shape[1], height=b.shape[0], transform=tr * tr.scale(2, 2), count=3)
        with rasterio.open(dst, "w", **prof) as o: o.write(b.transpose(2, 0, 1))
    return dst
def variant(name, area):
    img = AREAS[area]
    if name == "base": return img, []
    if name == "norm_0_255": return img, ["--set", "data_loader.min=[0,0,0]", "data_loader.max=[255,255,255]"]
    if name.startswith("norm_p"):
        lo, hi = map(float, name[6:].split("_")); mn, mx = pct(img, lo, hi); return img, ["--set", f"data_loader.min={mn}", f"data_loader.max={mx}"]
    if name == "nodata_null": return img, ["--set", "data_loader.nodata_value=null"]
    if name == "z19down": return z19down(area), []
    if name.startswith("z19down+"): return z19down(area), ["--prep", name.split("+", 1)[1]]
    return img, ["--prep", name]
ALL = ["base", "norm_0_255", "norm_p5_95", "norm_p0.1_99.9", "nodata_null", "gamma0.8", "gamma0.65", "gamma1.25", "sat1.4", "sat0.7", "bilateral", "clahe1", "wb", "z19down"]
names = sys.argv[1:] or ALL; rows = []
def mask(g, ref):
    with rasterio.open(ref) as d: return rasterize([(q, 1) for q in g.geometry], out_shape=(d.height, d.width), transform=d.transform, fill=0, dtype="uint8") if len(g) else np.zeros((d.height, d.width), "uint8")
for area in AREAS:
    base_mask = None
    for name in (["base"] + [n for n in names if n != "base"]):
        site = f"{area}_{name}"; d = OUT / site; t0 = time.perf_counter()
        if not (d / "final.gpkg").exists():
            img, extra = variant(name, area)
            r = subprocess.run([PY, str(ROOT / "local_run/da_run_site.py"), site, str(img), "--sites-dir", SD, "--viz-dir", f"candidates/{SD}/_viz", "--no-clean", *extra], capture_output=True, text=True)
            if r.returncode != 0 or not (d / "final.gpkg").exists(): print(site, "FAILED", (r.stdout + r.stderr)[-300:], flush=True); continue
        info = json.loads((d / "info.json").read_text()); g = gpd.read_file(d / "final.gpkg"); raw = gpd.read_file(d / "raw.gpkg"); k = float(np.cos(np.radians(g.to_crs(4326).geometry.representative_point().y.mean()))) ** 2 / 4046.86
        ac = g.area.values * k; rac = raw.area.values * k; m = mask(g, AREAS[area]); px_ac = abs(rasterio.open(AREAS[area]).transform.a) ** 2 * k
        if name == "base": base_mask = m
        row = {"area": area, "variant": name, "model_polygons": len(raw), "fields": len(g), "acres": round(ac.sum(), 1), "median_ac": round(float(np.median(ac)), 2), "over2ac_n": int((ac > 2).sum()), "over2ac_acres": round(ac[ac > 2].sum(), 1),
               "largest_ac": round(ac.max(), 1), "raw_under0.1ac_n": int((rac < 0.1).sum()), "lost_vs_base_ac": round(((base_mask == 1) & (m == 0)).sum() * px_ac, 1), "gained_vs_base_ac": round(((base_mask == 0) & (m == 1)).sum() * px_ac, 1),
               "model_s": info.get("model_wall_s")}
        f = info.get("final")
        if f: row.update(ref_matched=f["n50"], ref_iou=f["mean_iou"], corner_med_m=f["corner_med_m"], corner_p90_m=f["corner_p90_m"])
        rows.append(row); print(json.dumps(row), flush=True)
cols = ["area", "variant", "model_polygons", "fields", "acres", "median_ac", "over2ac_n", "over2ac_acres", "largest_ac", "raw_under0.1ac_n", "lost_vs_base_ac", "gained_vs_base_ac", "ref_matched", "ref_iou", "corner_med_m", "corner_p90_m", "model_s"]
with (OUT / "results.csv").open("a", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=cols)
    if fh.tell() == 0: w.writeheader()
    [w.writerow({c: r.get(c, "") for c in cols}) for r in rows]
