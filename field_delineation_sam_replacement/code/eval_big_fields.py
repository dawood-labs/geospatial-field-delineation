"""Without ground truth: does a run split the oversized fields of a baseline run, and does it leave the normal ones alone?

Usage: eval_big_fields.py <baseline_site> <site> [<site> ...]   (sites under candidates/da_sites/)
Per run: fields; share of the field area in fields over 2 and over 5 acres; largest field; for the baseline's
fields over 2 acres, how many fields the run has there on average ("pieces", 1.0 = still merged) and how many
of them are still one piece; for the baseline's ordinary fields (0.2-1 acre), the share that still has a
matching field (IoU >= 0.5), which should stay high; fields under 0.1 acre (a sign of shattering); run time.
"""
import json, sys, warnings
from pathlib import Path
import geopandas as gpd, numpy as np, shapely
warnings.filterwarnings("ignore")
S = Path(__file__).resolve().parent.parent / "candidates" / "da_sites"
base = gpd.read_file(S / sys.argv[1] / "final.gpkg"); big = base[base.acres > 2].geometry.values; normal = base[(base.acres >= 0.2) & (base.acres <= 1)].geometry.values
print(f"baseline {sys.argv[1]}: {len(base)} fields, {len(big)} over 2 acres, {len(normal)} ordinary (0.2-1 acre)")
for n in sys.argv[1:]:
    g = gpd.read_file(S / n / "final.gpkg"); i = json.loads((S / n / "info.json").read_text()); tot = g.acres.sum(); v = g.geometry.values; t = shapely.STRtree(v)
    pts = g[g.acres >= 0.05].representative_point().values; pt = shapely.STRtree(pts)
    pieces = np.array([max(1, len(pt.query(q, predicate="contains"))) for q in big])
    m = 0
    for q in normal:
        c = t.query(q, predicate="intersects")
        if len(c) and (shapely.area(shapely.intersection(v[c], q)) / shapely.area(shapely.union(v[c], q))).max() >= 0.5: m += 1
    print(f"{n[12:]:34s} fields {len(g):5d} | area in fields >2 ac {100*g[g.acres>2].acres.sum()/tot:4.1f}% ({(g.acres>2).sum():3d}), >5 ac {100*g[g.acres>5].acres.sum()/tot:4.1f}% ({(g.acres>5).sum():2d}), largest {g.acres.max():5.1f} | baseline big fields: {pieces.mean():.2f} pieces, still one piece {100*(pieces==1).mean():3.0f}% | ordinary fields kept {100*m/len(normal):3.0f}% | under 0.1 ac {(g.acres<0.1).sum():4d} | median {g.acres.median():.2f} | {i.get('model_wall_s')} s {i.get('gpu_peak_mib')} MiB")
