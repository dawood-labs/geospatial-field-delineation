"""
Join the per-block results of run_aoi_blocks.py into one layer for the whole area.

Blocks overlap (core + halo), so a field near a block edge was drawn by two or more blocks. Rules:
  1. ownership  - a field is taken from the block whose CORE contains its centre point (a point inside the field);
                  fields whose centre point is outside the area polygons are left out.
  2. duplicates - the two blocks rarely draw exactly the same shape, so a field on a core edge can be owned by
                  both. Two fields from different blocks that overlap by more than half (IoU > 0.5) are one field:
                  the copy lying deeper inside its own block's image is kept.
  3. overlaps   - any smaller remaining overlap between fields from different blocks is cut off the smaller field.
A field wider than the halo that crosses a block edge is cut at the edge of the image in both blocks; such
fields are counted in the report (fields touching the edge of their block's image).

Usage: mosaic_aoi_blocks.py <area.shp|gpkg> <name> [--out boss_review/orignal_data] [--halo 2] [--zoom 18]
Field numbers: id = (block's position in the plan, from 1) * 100000 + the field's number inside its block, so a
field has the same id in the AFTER and the BEFORE layer (as long as both are owned by the same block).
Outputs in <out>/: <name>_ALL_AFTER.gpkg (post-processed), <name>_ALL_BEFORE.gpkg (model output only, ownership
rule only), <name>_mosaic_report.json
"""
import argparse, json, math, sys, warnings
from pathlib import Path
import geopandas as gpd, numpy as np, pandas as pd, shapely
warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from da_run_site import ROOT
ap = argparse.ArgumentParser(); ap.add_argument("area"); ap.add_argument("name"); ap.add_argument("--out", default="boss_review/orignal_data")
ap.add_argument("--halo", type=int, default=2); ap.add_argument("--zoom", type=int, default=18); a = ap.parse_args()
OUT = ROOT / a.out; T = 2 * math.pi * 6378137.0 / 2 ** a.zoom                              # one tile, EPSG:3857 metres
area = gpd.read_file(a.area).to_crs(3857); au = area.geometry.union_all(); shapely.prepare(au)
plan = gpd.read_file(OUT / "blocks_plan.gpkg"); rep = {"blocks_in_plan": len(plan), "blocks_found": 0}
def gather(kind):
    parts = []
    for bl in plan.itertuples():
        f = OUT / "blocks" / f"block_{bl.block}_{kind}.gpkg"
        if not f.exists(): continue
        g = gpd.read_file(f); pts = g.representative_point()
        own = pts.within(bl.geometry) | (pts.x == bl.geometry.bounds[0]) & pts.within(bl.geometry.buffer(1e-6))
        g = g[own.values & shapely.contains_xy(au, pts.x.values, pts.y.values)].copy()
        img = bl.geometry.buffer(a.halo * T, join_style="mitre")                            # the block's whole image
        g["block"] = bl.block; g["edge_dist"] = g.geometry.distance(img.boundary).values
        g["block_field_id"] = g["id"].astype(int); g["id"] = (bl.Index + 1) * 100000 + g["block_field_id"]   # one number per field for the whole area, the same in AFTER and BEFORE
        parts.append(g)
    return gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=3857) if parts else None, len(parts)
after, n = gather("AFTER"); rep["blocks_found"] = n
if after is None: raise SystemExit("no finished blocks found")
rep["fields_after_ownership"] = len(after)
v = after.geometry.values; tree = shapely.STRtree(v); i, j = tree.query(v, predicate="intersects"); m = (i < j) & (after.block.values[i] != after.block.values[j])
drop = set(); cut = 0
for x, y in zip(i[m], j[m]):
    if x in drop or y in drop: continue
    inter = v[x].intersection(v[y]).area
    if inter < 1.0: continue
    if inter / (v[x].area + v[y].area - inter) > 0.5:                                      # the same field twice
        drop.add(y if after.edge_dist.values[x] >= after.edge_dist.values[y] else x)
    else:                                                                                   # partial overlap: trim the smaller one
        s, b = (x, y) if v[x].area < v[y].area else (y, x); d = v[s].difference(v[b])
        if d.geom_type == "MultiPolygon": d = max(d.geoms, key=lambda q: q.area)
        if d.is_empty or d.geom_type != "Polygon": drop.add(s)
        else: v[s] = d; cut += 1
after["geometry"] = v; after = after[~after.index.isin(drop)].copy()
k = float(np.cos(np.radians(gpd.GeoSeries([au.centroid], crs=3857).to_crs(4326).y.iloc[0])))
after["acres"] = after.geometry.area * k * k / 4046.86
after["on_image_edge"] = after.edge_dist < 0.5
after[["id", "block", "block_field_id", "acres", "on_image_edge", "geometry"]].to_file(OUT / f"{a.name}_ALL_AFTER.gpkg", driver="GPKG")
before, _ = gather("BEFORE")
before[["id", "block", "block_field_id", "acres", "geometry"]].to_file(OUT / f"{a.name}_ALL_BEFORE.gpkg", driver="GPKG")
vv = after.geometry.values; t2 = shapely.STRtree(vv); p, q = t2.query(vv, predicate="intersects"); mm = p < q
rep.update(duplicates_removed=len(drop), overlaps_trimmed=cut, fields_final=len(after), acres_final=round(float(after.acres.sum()), 1),
           median_acres=round(float(after.acres.median()), 2), largest_acres=round(float(after.acres.max()), 1),
           fields_touching_image_edge=int(after.on_image_edge.sum()), remaining_overlap_m2=round(float(shapely.area(shapely.intersection(vv[p[mm]], vv[q[mm]])).sum()), 1),
           area_acres=round(float(au.area * k * k / 4046.86), 1), share_of_area_in_fields=round(float(after.acres.sum() / (au.area * k * k / 4046.86)), 3),
           model_only_polygons=len(before))
(OUT / f"{a.name}_mosaic_report.json").write_text(json.dumps(rep, indent=2)); print(json.dumps(rep))
