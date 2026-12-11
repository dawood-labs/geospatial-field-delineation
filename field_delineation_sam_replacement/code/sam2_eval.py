#!/usr/bin/env python
"""
Score one SAM 2.1 tiny result against DA v2 (2026-12-10, threshold tests). Only Punjab has hand-drawn reference fields,
so on every site the result is also compared with the delivered DA v2 final fields
(`candidates/da_sites/<site>_z18_final3/final_clean.gpkg`), inside the area both images cover:
  sam_on_da   share of SAM's field area that lies on DA fields       (high = little junk; a precision proxy)
  da_on_sam   share of DA's field area that SAM covers               (high = few fields missed; a recall proxy)
  f_score     2 x sam_on_da x da_on_sam / (sum)
  junk        SAM polygons with less than 30 % of their area on DA fields: count and acres (houses, trees, water)
  fields, acres, median_acres, n_under_0.02ac
  shape_iou   for each DA field over 0.05 ac, the best IoU with one SAM polygon: mean, and share above 0.7
              (the person, 2026-12-10: area cover and correct polygon shape matter; rivers/trees/junk do not)
DA v2 is not the truth (it misses fields too); these are agreement numbers, to rank settings, and every chosen setting
must still be judged on the overlay.
Usage: sam2_eval.py <sam_fields.gpkg> <site: punjab|myanmar|okara|suphanburi>   -> one JSON line
"""
import json, sys, warnings
from pathlib import Path
import numpy as np, rasterio, geopandas as gpd, shapely
warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
SITES = {"punjab": ("pk", "sample_pk"), "myanmar": ("mapco", "mapco_part"), "okara": ("okara", "okara"), "suphanburi": ("suphanburi", "suphanburi")}
f, site = sys.argv[1], sys.argv[2]; da_prefix, data_dir = SITES[site]
sam = gpd.read_file(f).to_crs(3857)
da = gpd.read_file(ROOT / "candidates" / "da_sites" / f"{da_prefix}_z18_final3" / "final_clean.gpkg").to_crs(3857)
with rasterio.open(ROOT / "data" / data_dir / "basemap_z18.tif") as d: b18 = shapely.box(*d.bounds)
with rasterio.open(ROOT / "data" / data_dir / "basemap_z19.tif") as d: b19 = shapely.box(*d.bounds)
common = b18.intersection(b19)
k2 = float(np.cos(np.radians(gpd.GeoSeries([common.centroid], crs=3857).to_crs(4326).y.iloc[0])) ** 2)
s = sam[sam.intersects(common)].copy(); s["geometry"] = s.intersection(common); s = s[s.area > 0]
a = da[da.intersects(common)].copy(); a["geometry"] = a.intersection(common); a = a[a.area > 0]
su, du = s.union_all(), a.union_all(); inter = su.intersection(du).area
p, r = inter / max(su.area, 1), inter / max(du.area, 1)
on_da = s.geometry.intersection(du).area / s.area
junk = s[on_da < 0.3]; ac = s.area * k2 / 4046.8564
out = {"fields": len(s), "acres": round(float(ac.sum()), 1), "median_acres": round(float(ac.median()), 3) if len(s) else 0,
       "n_under_0.02ac": int((ac < 0.02).sum()), "sam_on_da": round(p, 3), "da_on_sam": round(r, 3),
       "f_score": round(2 * p * r / max(p + r, 1e-9), 3), "junk_n": len(junk), "junk_acres": round(float(junk.area.sum() * k2 / 4046.8564), 1),
       "da_fields": len(a)}
# shape: for every DA field (over 0.05 ac, so tiny slivers do not decide) the best IoU with one SAM polygon
big = a[a.area * k2 / 4046.8564 > 0.05].reset_index(drop=True); sidx = s.sindex; best = []
for g in big.geometry:
    c = s.geometry.iloc[sidx.query(g, predicate="intersects")]
    best.append(max([g.intersection(h).area / g.union(h).area for h in c], default=0.0))
best = np.array(best)
out.update(shape_iou_mean=round(float(best.mean()), 3) if len(best) else 0, shape_iou_over07=round(float((best > 0.7).mean()), 3) if len(best) else 0,
           da_fields_over_005ac=len(best))
if site == "punjab":
    sys.path.insert(0, str(Path(__file__).resolve().parent)); from da_run_site import score
    ref = gpd.read_file(ROOT / "fields-sample.gpkg").to_crs(3857); sc = score(sam, ref)
    out.update(ref_mean_iou=sc["mean_iou"], ref_n50=sc["n50"], ref_n70=sc["n70"])
print(json.dumps(out))
