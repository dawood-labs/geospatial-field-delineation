"""Compare tuning runs with a baseline run of the same site, over the whole image and on the reference fields.

Usage: compare_to_baseline.py <baseline_site> <site> [<site> ...]
Per run: fields, acres, acres lost and gained against the baseline, share of baseline fields over 0.25 acre that
still have a match (IoU >= 0.5), share of this run's fields over 0.25 acre that the baseline also had, run time,
GPU peak, and (Punjab sample only) the reference score. Rows are appended to candidates/da_sites/tuning_results.csv.
"""
import csv, json, sys, warnings
from pathlib import Path
import geopandas as gpd, numpy as np, shapely
warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent; S = ROOT / "candidates" / "da_sites"
def load(n): return gpd.read_file(S / n / "final.gpkg")
def share(a, b):                       # share of a's fields (over 0.25 acre) with a counterpart in b
    bv = b.geometry.values; t = shapely.STRtree(bv); big = a[a.acres > 0.25].geometry.values; m = 0
    for q in big:
        c = t.query(q, predicate="intersects")
        if len(c) and (shapely.area(shapely.intersection(bv[c], q)) / shapely.area(shapely.union(bv[c], q))).max() >= 0.5: m += 1
    return 100 * m / max(1, len(big))
base = load(sys.argv[1]); bu = base.geometry.union_all(); k = float(np.cos(np.radians(base.to_crs(4326).geometry.representative_point().y.mean()))) ** 2 / 4046.86
rows = []
for n in sys.argv[1:]:
    g = load(n); u = g.geometry.union_all(); info = json.loads((S / n / "info.json").read_text()); f = info.get("final") or {}
    rows.append({"site": n, "changed": json.dumps(info.get("changed", {})), "fields": len(g), "acres": round(g.geometry.area.sum() * k, 1),
                 "lost_ac": round(bu.difference(u).area * k, 1), "gained_ac": round(u.difference(bu).area * k, 1),
                 "base_fields_kept_pct": round(share(base, g)), "fields_also_in_base_pct": round(share(g, base)),
                 "ref_n50": f.get("n50", ""), "ref_iou": f.get("mean_iou", ""), "corner_med": f.get("corner_med_m", ""), "corner_p90": f.get("corner_p90_m", ""),
                 "wall_s": info.get("model_wall_s", ""), "gpu_mib": info.get("gpu_peak_mib", "")})
    r = rows[-1]; print(f"{n:38s} fields {r['fields']:5d} | {r['acres']:6.1f} ac | lost {r['lost_ac']:5.1f} gained {r['gained_ac']:5.1f} | base kept {r['base_fields_kept_pct']:3d}% also-in-base {r['fields_also_in_base_pct']:3d}% | ref {r['ref_n50']}/16 IoU {r['ref_iou']} corner {r['corner_med']}/{r['corner_p90']} | {r['wall_s']} s {r['gpu_mib']} MiB")
res = S / "tuning_results.csv"; old = list(csv.DictReader(res.open())) if res.exists() else []
with res.open("w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows([r for r in old if r["site"] not in {x["site"] for x in rows}] + rows)
