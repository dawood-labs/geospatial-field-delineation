"""
Completion step: repair the spots where the model left a piece of a field out and the corner step then drew a
hole, an inward notch or a spike around it. Straight diagonal sides (a field cut by a road or canal) are NOT touched.

Rules, applied in this order:

  1. holes    - a hole inside a field is filled unless another kept field lies in it.
  2. absorb   - a very small polygon (under --small acres) that touches a field at least --ratio times larger and
                lies almost wholly inside that field's best-fit rectangle is merged into it.
  3. notches  - an inward notch (a piece of free ground inside the field's convex hull, i.e. with the field on
                both sides of it) is filled.
  4. spikes   - if one side of the field's best-fit rectangle is touched by the field only at a point somewhere
                along its middle (the field is pointed towards that side, like a roof), the two gaps beside the
                point are filled, so that side becomes straight. Only if both edges running down from the point are
                short (under --flank-m): two long straight sides meeting in a point are a real field shape.

  5. sieve    - (2026-11-19, asked for by the person running the work) an empty space completely closed in by
                fields, no larger than --sieve-acres and at least --sieve-min-width-m wide on average, is added
                whole to the neighbour with the longest shared border. Thin strips between fields are left, and no
                other boundary moves.

Rules 3 and 4 only apply to a field that already fills --rect-min of its best-fit rectangle (the smallest rotated
rectangle around it), stop at the boundary of every neighbouring field, and add at most --add-max of the field's
area. A field whose corner is cut by one straight diagonal, or that is a slanted quadrilateral, touches its
rectangle at the ends of the sides, not in the middle, and has no free ground inside its convex hull: it is left
exactly as it is. (The first version of this step, 2026-11-16, filled every enclosed "pocket" of the rectangle and
squared off fields cut by roads; that was wrong and was replaced the same day.)

Used by da_run_site.py after the corner step (--no-complete switches it off). Stand-alone:
  da_complete.py <source_site> <new_site> <basemap.tif>   reads <source_site>/final.gpkg, writes <new_site>/final.gpkg
"""
import argparse, json, sys, warnings
from pathlib import Path

import geopandas as gpd, numpy as np, shapely

warnings.filterwarnings("ignore")
DEFAULTS = {"small": 0.05, "ratio": 8.0, "inside": 0.8, "rect_min": 0.75, "add_max": 0.30,
            "point_m": 3.0,      # a rectangle side touched along less than this is touched "at a point"
            "middle": 0.2,       # ... and the point must be at least this share of the side away from both ends
            "flank_m": 20.0,     # ... and both edges running down from the point must be shorter than this
            "sieve_acres": 0.0,       # OFF by default since 2026-11-19: the person running the work rejected every vector sieve (it changes field shapes); the sieve is done on the raster mask with local_run/sieve.py instead
            "sieve_min_width_m": 2.0} # ... and only if its mean width (2 x area / perimeter) is at least this: thin strips stay


def _polys(g):
    if g is None or g.is_empty: return []
    if g.geom_type == "Polygon": return [g]
    return [p for p in getattr(g, "geoms", []) if p.geom_type == "Polygon" and not p.is_empty]


def complete(gdf: gpd.GeoDataFrame, lat_k: float, P: dict = None):
    """lat_k = cos(latitude): EPSG:3857 metres * lat_k = ground metres. Returns (new GeoDataFrame, stats)."""
    P = {**DEFAULTS, **(P or {})}
    geoms = list(gdf.geometry.values); n = len(geoms); alive = [True] * n
    acres = lambda g: g.area * lat_k ** 2 / 4046.86
    eps = 0.3 / lat_k                                            # 0.3 m on the ground: shorter contacts do not count
    st = {"holes_filled": 0, "absorbed": 0, "notches_filled": 0, "spikes_flattened": 0, "added_acres": 0.0, "sieved": 0, "sieved_acres": 0.0}

    # 1. holes
    tree = shapely.STRtree(geoms)
    for i, g in enumerate(geoms):
        if g.geom_type != "Polygon" or not g.interiors: continue
        keep = []
        for ring in g.interiors:
            hole = shapely.Polygon(ring)
            if any(j != i and geoms[j].representative_point().within(hole) for j in tree.query(hole)): keep.append(ring)
            else: st["holes_filled"] += 1
        geoms[i] = shapely.Polygon(g.exterior, keep)

    # 2. absorb very small polygons into the big neighbour whose rectangle they sit in
    rects = [g.minimum_rotated_rectangle for g in geoms]; rtree = shapely.STRtree(rects)
    for i in sorted(range(n), key=lambda t: geoms[t].area):
        if acres(geoms[i]) >= P["small"]: break
        best, best_len = None, 0.0
        for j in rtree.query(geoms[i]):
            if j == i or not alive[j] or geoms[j].area < P["ratio"] * geoms[i].area: continue
            if geoms[i].intersection(rects[j]).area < P["inside"] * geoms[i].area: continue
            shared = geoms[i].boundary.intersection(geoms[j].boundary).length
            if shared > max(best_len, eps): best, best_len = j, shared
        if best is not None:
            u = shapely.union_all([geoms[best], geoms[i]])
            if u.geom_type == "Polygon":
                geoms[best] = shapely.Polygon(u.exterior, [r for r in u.interiors if shapely.Polygon(r).area > geoms[i].area])
                alive[i] = False; st["absorbed"] += 1

    # 3 + 4. notches and spikes of nearly rectangular fields
    rects = [g.minimum_rotated_rectangle if alive[k] else shapely.Polygon() for k, g in enumerate(geoms)]; rtree = shapely.STRtree(rects)
    for i in sorted(range(n), key=lambda t: -geoms[t].area):
        if not alive[i]: continue
        g, R = geoms[i], rects[i]
        if g.geom_type != "Polygon" or R.area == 0 or g.area / R.area < P["rect_min"]: continue
        others = [geoms[j] for j in rtree.query(R) if j != i and alive[j]]
        taken = shapely.union_all(others) if others else shapely.Polygon()
        touches_g = lambda p: p.area > eps * eps and p.boundary.intersection(g.boundary).length > eps
        # 3. notches: free ground inside the convex hull
        notch = [p for p in _polys(g.convex_hull.difference(g).difference(taken)) if touches_g(p)]
        # 4. spikes: a rectangle side touched only at a point in its middle -> the free pieces lying along that side
        spike = []
        rc = np.array(R.exterior.coords)[:4, :2]
        outside = [p for p in _polys(R.difference(g.convex_hull).difference(taken)) if touches_g(p)]
        for a in range(4):
            side = shapely.LineString([rc[a], rc[(a + 1) % 4]]); L = side.length
            if L < 4 * P["point_m"] / lat_k: continue
            contact = g.boundary.intersection(side.buffer(0.5 / lat_k))
            if contact.is_empty or contact.length > P["point_m"] / lat_k + 2 * 0.5 / lat_k: continue
            pos = side.project(contact.centroid) / L
            if not (P["middle"] <= pos <= 1 - P["middle"]): continue          # touched at a corner: a slanted side, leave it
            gc = np.array(g.exterior.coords)[:-1, :2]; q = int(np.argmin(np.hypot(*(gc - np.array(contact.centroid.coords[0])).T)))
            flank = max(np.hypot(*(gc[q] - gc[q - 1])), np.hypot(*(gc[(q + 1) % len(gc)] - gc[q])))
            if flank > P["flank_m"] / lat_k: continue                           # two long straight sides meeting: a real pointed field
            spike += [p for p in outside if p.boundary.intersection(side.buffer(0.5 / lat_k)).length > eps]
        add, total, kinds = [], 0.0, {"notch": 0, "spike": 0}
        for kind, p in sorted([("notch", p) for p in notch] + [("spike", p) for p in {id(p): p for p in spike}.values()], key=lambda t: t[1].area):
            if total + p.area <= P["add_max"] * g.area: add.append(p); total += p.area; kinds[kind] += 1
        if not add: continue
        u = shapely.union_all([g] + add).buffer(0)
        if u.geom_type != "Polygon": continue
        keep = [r for r in u.interiors if any(k != i and alive[k] and geoms[k].representative_point().within(shapely.Polygon(r)) for k in rtree.query(shapely.Polygon(r)))]
        geoms[i] = shapely.Polygon(u.exterior, keep)
        st["notches_filled"] += kinds["notch"]; st["spikes_flattened"] += int(kinds["spike"] > 0); st["added_acres"] += acres(shapely.union_all(add))

    def rebuild(vals):
        """All fields from one noded network: neighbours share identical vertices and nothing overlaps."""
        vals = shapely.simplify(np.array(list(vals), dtype=object), 0.05 / lat_k)        # drop collinear points left by unions
        faces = list(shapely.polygonize([shapely.union_all(shapely.boundary(vals))]).geoms); ftree = shapely.STRtree(vals); parts = {}
        for f in faces:
            c = ftree.query(f)
            if len(c) == 0: continue
            ia = shapely.area(shapely.intersection(vals[c], f)); j = int(np.argmax(ia))
            if ia[j] > 0.5 * f.area: parts.setdefault(int(c[j]), []).append(f)
        res = []
        for t in range(len(vals)):
            u = shapely.union_all(parts[t]) if t in parts else vals[t]
            if u.geom_type == "MultiPolygon": u = max(u.geoms, key=lambda q: q.area)
            res.append(u)
        return np.array(res, dtype=object)

    out = gdf.copy(); out["geometry"] = geoms; out = out[alive].copy()
    cur = rebuild(out.geometry.values)

    # 5. sieve: an empty space that is completely closed in by fields (no opening at all, nothing is "sealed") and
    #    is a real pocket, not a thin strip between two fields, is added whole to the neighbour it shares the longest
    #    border with. Nothing else is touched: every other vertex of every field stays exactly where it was, thin
    #    gaps between fields stay, no second rebuild. (The first version, 2026-11-19 morning, sealed 0.5 m openings,
    #    filled thin strips too and rebuilt the layer again, which moved shared boundaries; rejected the same day.)
    if P["sieve_acres"] > 0:
        gaps = [shapely.Polygon(r) for q in _polys(shapely.union_all(cur)) for r in q.interiors]; ctree = shapely.STRtree(cur.copy()); complete.last_pieces = []   # kept for inspection, not in the stats
        for h in gaps:
            if h.area < eps * eps or acres(h) > P["sieve_acres"]: continue
            if 2 * h.area / h.length * lat_k < P["sieve_min_width_m"]: continue            # a thin strip (bund, path) between fields: leave it
            cand = ctree.query(h)
            if len(cand) == 0: continue
            lens = [cur[c].boundary.intersection(h.boundary).length for c in cand]; j = cand[int(np.argmax(lens))]
            if max(lens) <= eps: continue
            u = shapely.union_all([cur[j], h])
            if u.geom_type == "Polygon": cur[j] = u; st["sieved"] += 1; st["sieved_acres"] += acres(h); complete.last_pieces.append(h)
    st["sieved_acres"] = round(st["sieved_acres"], 2)
    out["geometry"] = cur
    st["added_acres"] = round(st["added_acres"], 2)
    return out, st


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from da_run_site import ROOT, overlay
    ap = argparse.ArgumentParser(); ap.add_argument("src"); ap.add_argument("site"); ap.add_argument("basemap", type=Path)
    for k, v in DEFAULTS.items(): ap.add_argument("--" + k.replace("_", "-"), type=float, default=v)
    a = ap.parse_args()
    src = gpd.read_file(ROOT / "candidates" / "da_sites" / a.src / "final.gpkg")
    lat_k = float(np.cos(np.radians(src.to_crs(4326).geometry.representative_point().y.mean())))
    out, st = complete(src, lat_k, {k: getattr(a, k) for k in DEFAULTS})
    d = ROOT / "candidates" / "da_sites" / a.site; d.mkdir(parents=True, exist_ok=True)
    out.to_file(d / "final.gpkg", driver="GPKG"); overlay(a.basemap, [(out, (0, 255, 255))], ROOT / "viz" / f"site_{a.site}_final.png")
    (d / "info.json").write_text(json.dumps({"site": a.site, "source": a.src, "completion": st}, indent=2)); print(json.dumps(st))


if __name__ == "__main__":
    main()
