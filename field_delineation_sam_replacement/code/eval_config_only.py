"""How close does the repo's own output (config settings only, none of our steps) come to our post-processed result?

Usage: eval_config_only.py <our_site> <site> [<site> ...]   (candidates/da_sites/; <our_site> has final.gpkg and dropped.gpkg)
Per run: fields; acres; specks under 0.02 acre; largest polygon; "junk kept" = acres of the blobs our filter
removes (dropped polygons over 0.02 acre) that this run still covers; "our fields found" = share of our final
fields over 0.1 acre with a matching polygon (IoU >= 0.5); vertices per polygon; metres of shared edges whose
vertices do not match; overlap; holes; model seconds.
"""
import json, sys, warnings
from pathlib import Path
import geopandas as gpd, numpy as np, shapely
warnings.filterwarnings("ignore")
S = Path(__file__).resolve().parent.parent / "candidates" / "da_sites"
ours = gpd.read_file(S / sys.argv[1] / "final.gpkg"); dr = gpd.read_file(S / sys.argv[1] / "dropped.gpkg"); junk = dr[dr.acres >= 0.02].geometry.union_all()
k = float(np.cos(np.radians(ours.to_crs(4326).geometry.representative_point().y.mean()))) ** 2 / 4046.86; big = ours[ours.acres > 0.1].geometry.values
print(f"ours ({sys.argv[1]}): {len(ours)} fields, {ours.geometry.area.sum()*k:.0f} ac; blobs our filter removes: {junk.area*k:.1f} ac")
for n in sys.argv[1:]:
    g = gpd.read_file(S / n / "final.gpkg"); g = g[~g.geometry.is_empty]; v = g.geometry.values; t = shapely.STRtree(v); ac = g.geometry.area * k; i = json.loads((S / n / "info.json").read_text())
    m = 0
    for q in big:
        c = t.query(q, predicate="intersects")
        if len(c) and (shapely.area(shapely.intersection(v[c], q)) / shapely.area(shapely.union(v[c], q))).max() >= 0.5: m += 1
    x, y = t.query(v, predicate="intersects"); mm = x < y; ex = g.geometry.explode(index_parts=False)
    bad = sum(e.length for e in shapely.coverage_invalid_edges(v) if e is not None and not e.is_empty)
    print(f"{n[12:]:40s} fields {len(g):5d} | {ac.sum():6.0f} ac | specks {(ac<0.02).sum():4d} | largest {ac.max():5.1f} | junk kept {shapely.intersection(v, junk).area.sum()*k if False else g.geometry.intersection(junk).area.sum()*k:5.1f} ac | our fields found {100*m/len(big):3.0f}% | verts {np.mean([len(q.exterior.coords)-1 for q in ex]):5.1f} | unmatched edges {bad:6.0f} m | overlap {float(shapely.area(shapely.intersection(v[x[mm]], v[y[mm]])).sum()):5.1f} m2 | holes {sum(len(q.interiors) for q in ex):3d} | {i.get('model_wall_s')} s")
