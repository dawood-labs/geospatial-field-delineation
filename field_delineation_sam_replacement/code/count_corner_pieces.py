"""Count the "wet patch" pattern in a result: a small polygon (under 0.15 acre) that sits in a corner of a bigger
neighbour's best-fit rectangle and completes it. Usage: count_corner_pieces.py <site> [<site> ...]"""
import sys, warnings
from pathlib import Path
import geopandas as gpd, numpy as np, shapely
warnings.filterwarnings("ignore")
S = Path(__file__).resolve().parent.parent / "candidates" / "da_sites"
for n in sys.argv[1:]:
    g = gpd.read_file(S / n / "final.gpkg"); v = g.geometry.values; ac = g.acres.values; t = shapely.STRtree(v); rect = [q.minimum_rotated_rectangle for q in v]; hit = []
    for i in np.nonzero(ac < 0.15)[0]:
        for j in t.query(v[i], predicate="intersects"):
            if j == i or ac[j] < 3 * ac[i] or v[i].boundary.intersection(v[j].boundary).length < 3: continue
            if v[i].intersection(rect[j]).area >= 0.8 * v[i].area and (v[j].area + v[i].area) / rect[j].area <= 1.02 and v[j].area / rect[j].area >= 0.7:
                hit.append(i); break
    print(f"{n:44s} fields {len(g):5d} | corner pieces {len(hit):3d} ({100*len(hit)/len(g):.1f}% of fields, {100*ac[hit].sum()/ac.sum():.2f}% of area)")
