#!/usr/bin/env python
"""
SAM 2.1 tiny against DA v2 on the four test areas (2026-12-09). For each site, inside the area BOTH runs cover:
  numbers  fields, acres, median field acres, share of SAM's field area that lies on DA v2 fields and the reverse,
           fields over 2 acres
  picture  side by side, same window: left DA v2 final (delivered 2026-11-19, `candidates/da_sites/<site>_z18_final3/
           final_clean.gpkg`) on its zoom 18 image, right SAM 2.1 on its zoom 19 image; reference fields in cyan (Punjab)
Usage: compare_sam2_da.py <sam_run_folder>      writes <folder>/COMPARE_<site>.jpg and <folder>/COMPARE_summary.json
"""
import json, sys, warnings
from pathlib import Path
import cv2, numpy as np, rasterio, geopandas as gpd, shapely
from rasterio.windows import from_bounds
warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
OUT = Path(sys.argv[1])
SITES = {"punjab": ("pk", "sample_pk"), "myanmar": ("mapco", "mapco_part"), "okara": ("okara", "okara"), "suphanburi": ("suphanburi", "suphanburi")}
ref = gpd.read_file(ROOT / "fields-sample.gpkg").to_crs(3857)

def panel(img_path, layers, bounds, width=1100):
    with rasterio.open(img_path) as d:
        w = from_bounds(*bounds, transform=d.transform); rgb = d.read([1, 2, 3], window=w, boundless=True).transpose(1, 2, 0); tr = d.window_transform(w)
    k = width / rgb.shape[1]; img = cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), None, fx=k, fy=k, interpolation=cv2.INTER_AREA); inv = ~tr
    for gdf, col in layers:
        for geom in gdf.geometry:
            for p in getattr(geom, "geoms", [geom]):
                if p.geom_type != "Polygon": continue           # clipping at the window can leave points / lines
                for ring in [p.exterior, *p.interiors]:
                    xy = np.array(ring.coords)[:, :2]; c, r = inv * (xy[:, 0], xy[:, 1])
                    cv2.polylines(img, [(np.stack([c, r], 1) * k).round().astype(np.int32)], True, col, 2, cv2.LINE_AA)
    return img

summary = {}
for site, (da_prefix, data_dir) in SITES.items():
    sam = gpd.read_file(OUT / f"{site}_SAM2.1-tiny_fields.gpkg").to_crs(3857)
    da = gpd.read_file(ROOT / "candidates" / "da_sites" / f"{da_prefix}_z18_final3" / "final_clean.gpkg").to_crs(3857)
    with rasterio.open(ROOT / "data" / data_dir / "basemap_z18.tif") as d: b18 = shapely.box(*d.bounds)
    with rasterio.open(ROOT / "data" / data_dir / "basemap_z19.tif") as d: b19 = shapely.box(*d.bounds)
    common = b18.intersection(b19); k2 = np.cos(np.radians(gpd.GeoSeries([common.centroid], crs=3857).to_crs(4326).y[0])) ** 2
    keep_poly = lambda g: g[g.geometry.area > 0].explode(index_parts=False).pipe(lambda x: x[x.geom_type == "Polygon"]).dissolve(level=0)
    s = sam[sam.intersects(common)].copy(); s["geometry"] = s.intersection(common); s = keep_poly(s)
    a = da[da.intersects(common)].copy(); a["geometry"] = a.intersection(common); a = keep_poly(a)
    ac = lambda g: g.area * k2 / 4046.8564
    su, du = s.union_all(), a.union_all(); inter = su.intersection(du).area
    row = {"common_area_acres": round(common.area * k2 / 4046.8564, 1),
           "DA_v2": {"fields": len(a), "acres": round(float(ac(a).sum()), 1), "median_acres": round(float(ac(a).median()), 3), "fields_over_2ac": int((ac(a) > 2).sum())},
           "SAM_2.1": {"fields": len(s), "acres": round(float(ac(s).sum()), 1), "median_acres": round(float(ac(s).median()), 3), "fields_over_2ac": int((ac(s) > 2).sum())},
           "share_of_SAM_area_on_DA_fields": round(inter / max(su.area, 1), 3), "share_of_DA_area_on_SAM_fields": round(inter / max(du.area, 1), 3)}
    summary[site] = row
    layers_ref = [(ref, (255, 255, 0))] if site == "punjab" else []
    bounds = common.bounds
    left = panel(ROOT / "data" / data_dir / "basemap_z18.tif", [(a, (0, 215, 255))] + layers_ref, bounds)
    right = panel(ROOT / "data" / data_dir / "basemap_z19.tif", [(s, (0, 215, 255))] + layers_ref, bounds)
    h = min(left.shape[0], right.shape[0]); gap = np.full((h, 12, 3), 255, np.uint8)
    pic = np.hstack([left[:h], gap, right[:h]])
    for txt, x in ((f"DA v2 final ({len(a)} fields, {row['DA_v2']['acres']} ac)", 10), (f"SAM 2.1 tiny ({len(s)} fields, {row['SAM_2.1']['acres']} ac)", left.shape[1] + 22)):
        cv2.putText(pic, txt, (x, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 5, cv2.LINE_AA); cv2.putText(pic, txt, (x, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2, cv2.LINE_AA)
    cv2.imwrite(str(OUT / f"COMPARE_{site}.jpg"), pic, [cv2.IMWRITE_JPEG_QUALITY, 88])
    print(site, json.dumps(row), flush=True)
(OUT / "COMPARE_summary.json").write_text(json.dumps(summary, indent=2))
