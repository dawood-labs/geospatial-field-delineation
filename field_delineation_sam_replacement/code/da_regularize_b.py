"""
Corner test "route B": regularise DA v2 polygons with the buildingregulariser library
(each polygon's edges are turned to its main direction, 90 and optionally 45 degrees).

Usage: da_regularize_b.py <source_site> <new_site> <basemap.tif> [--tol 1.5] [--no45] [--neighbours]
Reads candidates/da_sites/<source_site>/filtered.gpkg, writes candidates/da_sites/<new_site>/final.gpkg,
viz/site_<new_site>_{final,ref}.png and info.json (score against fields-sample.gpkg, overlaps, shape change).
"""
import argparse, json, sys, warnings
from pathlib import Path
import geopandas as gpd, numpy as np, shapely
warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from da_run_site import ROOT, overlay, score, corner_dist
from buildingregulariser import regularize_geodataframe

ap = argparse.ArgumentParser()
ap.add_argument("src"); ap.add_argument("site"); ap.add_argument("basemap", type=Path)
ap.add_argument("--tol", type=float, default=1.5); ap.add_argument("--no45", action="store_true")
ap.add_argument("--neighbours", action="store_true")
a = ap.parse_args()
src = gpd.read_file(ROOT / "candidates" / "da_sites" / a.src / "filtered.gpkg")
out = regularize_geodataframe(src, simplify=True, simplify_tolerance=a.tol, allow_45_degree=not a.no45,
                              allow_circles=False, num_cores=2, neighbor_alignment=a.neighbours,
                              neighbor_search_distance=30.0)
out = out[~out.geometry.is_empty & out.geometry.notna()].copy()
d = ROOT / "candidates" / "da_sites" / a.site; d.mkdir(parents=True, exist_ok=True)
out.to_file(d / "final.gpkg", driver="GPKG")

def overlap_m2(g):
    v = g.geometry.values; t = shapely.STRtree(v); i, j = t.query(v, predicate="intersects"); m = i < j
    return float(shapely.area(shapely.intersection(v[i[m]], v[j[m]])).sum())
def touching_pairs(g):
    v = g.geometry.values; t = shapely.STRtree(v); i, j = t.query(v, predicate="intersects"); return int((i < j).sum())
iou = [s.intersection(o).area / s.union(o).area for s, o in zip(src.geometry, out.geometry)] if len(src) == len(out) else []
info = {"site": a.site, "source": a.src, "settings": {"tol": a.tol, "allow_45": not a.no45, "neighbours": a.neighbours},
        "n_in": len(src), "n_out": len(out),
        "vertices_per_polygon": round(float(np.mean([len(p.exterior.coords) - 1 for p in out.geometry.explode(index_parts=False)])), 1),
        "overlap_m2_before": round(overlap_m2(src), 1), "overlap_m2_after": round(overlap_m2(out), 1),
        "touching_pairs_before": touching_pairs(src), "touching_pairs_after": touching_pairs(out),
        "shape_kept_iou_median": round(float(np.median(iou)), 3) if iou else None,
        "shape_kept_iou_min": round(float(np.min(iou)), 3) if iou else None}
ref = gpd.read_file(ROOT / "fields-sample.gpkg").to_crs(3857)
if out.to_crs(3857).intersects(ref.geometry.union_all()).any():
    info["final"] = {**score(out, ref), **corner_dist(out, ref)}
    overlay(a.basemap, [(out, (0, 255, 255)), (ref.to_crs(out.crs), (255, 255, 0))], ROOT / "viz" / f"site_{a.site}_ref.png")
overlay(a.basemap, [(out, (0, 255, 255))], ROOT / "viz" / f"site_{a.site}_final.png")
(d / "info.json").write_text(json.dumps(info, indent=2)); print(json.dumps(info))
