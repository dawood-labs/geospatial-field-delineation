"""
Corner test "route A": straighten edges and sharpen corners on the SHARED boundary network, so
neighbouring fields keep one common line.

Steps
  1. network  - all polygon boundaries are noded into one planar network; an edge is the piece of
                boundary between two junctions (points where three or more lines meet), or a closed
                ring for a field with no neighbour.
  2. junctions- two junctions joined by an edge shorter than --node-r are merged (a 4-way corner that the model split into
                two 3-way corners becomes one point again); the tiny edges between them disappear.
  3. split    - each edge is cut at its bends (Douglas-Peucker, --tol). Pieces shorter than --lmin
                between two long pieces are cut corners ("chamfers").
  4. fit      - a least-squares line is fitted to the original dense points of every long piece.
  5. corners  - a corner is put where two consecutive fitted lines cross (the chamfer between them
                is dropped); a junction is put at the point closest to all lines that meet there.
                If the lines are nearly parallel or the new point would move more than --dmax from
                the original, the original points are kept.
  6. rebuild  - the new edges are polygonized and every face is given back to the field it mostly
                overlaps. Nothing can overlap, because all fields are cut from one network.

All distances are ground metres. Usage:
  da_regularize_a.py <source_site> <new_site> <basemap.tif> [--tol 1.5] [--lmin 5] [--node-r 2.5] [--dmax 4]
                      [--amin 35] [--chamfer-rel 0.4] [--chamfer-max 15]
Reads candidates/da_sites/<source_site>/filtered.gpkg; writes candidates/da_sites/<new_site>/final.gpkg,
info.json and viz/site_<new_site>_{final,ref}.png.
"""
import argparse, json, sys, warnings
from pathlib import Path

import geopandas as gpd, numpy as np, shapely
from scipy.spatial import cKDTree

warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from da_run_site import ROOT, overlay, score, corner_dist


def dp_indices(pts, tol):
    """Douglas-Peucker: indices of the points that stay."""
    keep = np.zeros(len(pts), bool); keep[0] = keep[-1] = True; stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1: continue
        a, ab = pts[i], pts[j] - pts[i]; L = np.hypot(*ab); seg = pts[i + 1:j]
        d = np.hypot(*(seg - a).T) if L < 1e-9 else np.abs(ab[0] * (seg[:, 1] - a[1]) - ab[1] * (seg[:, 0] - a[0])) / L
        k = int(np.argmax(d))
        if d[k] > tol:
            m = i + 1 + k; keep[m] = True; stack += [(i, m), (m, j)]
    return np.nonzero(keep)[0]


def fit_line(p):
    c = p.mean(axis=0)
    if len(p) < 2: return c, np.array([1.0, 0.0])
    u = np.linalg.svd(p - c, full_matrices=False)[2][0]
    return c, u / np.hypot(*u)


def cross_point(l1, l2):
    (c1, u1), (c2, u2) = l1, l2; det = u1[0] * u2[1] - u1[1] * u2[0]
    if abs(det) < 1e-9: return None
    t = ((c2[0] - c1[0]) * u2[1] - (c2[1] - c1[1]) * u2[0]) / det
    return c1 + t * u1


def angle_deg(l1, l2):
    return float(np.degrees(np.arccos(min(1.0, abs(float(l1[1] @ l2[1]))))))


def pieces(pts, P, cyclic=False):
    """Cut a chain at its bends. Returns (breakpoint indices, [(is_long, line or None), ...]).
    A piece is a cut corner (not long) if it is shorter than lmin, or if it is short next to both
    neighbours (below chamfer_rel x the shorter one, at most chamfer_max) and the chain turns the
    same way at both of its ends."""
    idx = dp_indices(pts, P["tol"]); n = len(idx) - 1
    vec = np.array([pts[b] - pts[a] for a, b in zip(idx[:-1], idx[1:])]); chord = np.hypot(*vec.T)
    is_long = chord >= P["lmin"]
    for j in range(n):
        if not is_long[j] or chord[j] > P["chamfer_max"]: continue
        if not cyclic and (j == 0 or j == n - 1): continue
        a, b = (j - 1) % n, (j + 1) % n
        if a == b or chord[j] >= P["chamfer_rel"] * min(chord[a], chord[b]): continue
        t1 = vec[a][0] * vec[j][1] - vec[a][1] * vec[j][0]; t2 = vec[j][0] * vec[b][1] - vec[j][1] * vec[b][0]
        if t1 * t2 > 0: is_long[j] = False
    out = []
    for (a, b), lg in zip(zip(idx[:-1], idx[1:]), is_long):
        if not lg:
            out.append((False, None)); continue
        sub = pts[a:b + 1]                                    # fit on the dense points, away from the two ends
        m = (np.hypot(*(sub - sub[0]).T) >= P["trim"]) & (np.hypot(*(sub - sub[-1]).T) >= P["trim"])
        out.append((True, fit_line(sub[m] if m.sum() >= 3 else sub)))
    return idx, out


def corner_between(pts, idx, segs, p, q, P, stats, cyclic=False):
    """Vertices between long pieces p and q: the crossing of their lines, or the original breakpoints."""
    m = len(segs); t = p + 1; bps = []
    while True:
        bps.append(pts[idx[t % m] if cyclic else idx[t]])
        if (t % m if cyclic else t) == (q % m if cyclic else q): break
        t += 1
    bps = np.array(bps); anchor = bps.mean(axis=0)
    zone = float(np.hypot(*np.diff(bps, axis=0).T).sum()) if len(bps) > 1 else 0.0
    x = cross_point(segs[p][1], segs[q][1])
    limit = P["dmax"] if zone < P["tol"] else min(P["dmax"] + 0.5 * zone, 0.9 * zone + P["trim"])   # a far crossing is a spike, not a corner
    if x is not None and angle_deg(segs[p][1], segs[q][1]) >= P["amin"] and np.hypot(*(x - anchor)) <= limit:
        stats["sharp"] += 1; stats["chamfer"] += int(len(bps) > 1); return [x]
    stats["kept"] += 1; return list(bps)


def open_chain(pts, P, stats):
    """Interior vertices of an edge between two junctions, plus the fitted line at each end."""
    idx, segs = pieces(pts, P); longs = [k for k, s in enumerate(segs) if s[0]]
    if not longs:
        total = float(np.hypot(*np.diff(pts, axis=0).T).sum())
        return ([] if total < 1.5 * P["lmin"] else [pts[i] for i in idx[1:-1]]), None, None
    inner = []
    for p, q in zip(longs[:-1], longs[1:]):
        inner += corner_between(pts, idx, segs, p, q, P, stats)
    return inner, segs[longs[0]][1], segs[longs[-1]][1]


def ring(pts, P, stats):
    """A field with no neighbour: closed chain, corners all the way round."""
    pts = pts[:-1]; start = int(np.argmax(np.hypot(*(pts - pts.mean(axis=0)).T)))
    pts = np.vstack([np.roll(pts, -start, axis=0), pts[start]])
    idx, segs = pieces(pts, P, cyclic=True); longs = [k for k, s in enumerate(segs) if s[0]]
    if len(longs) < 3:
        return [pts[i] for i in idx[:-1]]
    out = []
    for i, p in enumerate(longs):
        out += corner_between(pts, idx, segs, p, longs[(i + 1) % len(longs)], P, stats, cyclic=True)
    return out


def regularize(src: gpd.GeoDataFrame, P: dict):
    geoms = src.geometry.values; stats = {"sharp": 0, "chamfer": 0, "kept": 0}
    net = shapely.line_merge(shapely.union_all(shapely.boundary(geoms)))
    edges = [np.array(l.coords)[:, :2] for l in getattr(net, "geoms", [net])]
    closed = [bool(np.array_equal(e[0], e[-1])) for e in edges]
    # 2. junctions: cluster the open edges' end points
    ends = np.array([e[k] for e, c in zip(edges, closed) if not c for k in (0, -1)])
    parent = list(range(len(ends)))
    def find(i):
        while parent[i] != i: parent[i] = parent[parent[i]]; i = parent[i]
        return i
    if len(ends):
        for i, j in cKDTree(ends).query_pairs(1e-6): parent[find(i)] = find(j)      # the same point
        m = 0
        for e, c in zip(edges, closed):                                           # two junctions joined by a short edge;
            if c: continue                                                        # NOT junctions that are merely close: those
            if float(np.hypot(*np.diff(e, axis=0).T).sum()) < P["node_r"]:        # can belong to fields on either side of a bund
                parent[find(2 * m)] = find(2 * m + 1)
            m += 1
    root = np.array([find(i) for i in range(len(ends))]) if len(ends) else np.array([], int)
    centre = {r: ends[root == r].mean(axis=0) for r in set(root.tolist())}
    stats["junctions_in"] = len({tuple(np.round(p, 3)) for p in ends}); stats["junctions_out"] = len(centre)
    # 3-5. model every edge
    chains, rings, node_lines, k = [], [], {}, 0
    for e, c in zip(edges, closed):
        if c:
            rings.append(ring(e, P, stats)); continue
        a, b = root[k], root[k + 1]; k += 2
        length = float(np.hypot(*np.diff(e, axis=0).T).sum())
        if a == b and length < 3 * P["node_r"]:
            continue                                           # tiny edge inside a merged junction
        inner, first, last = open_chain(e, P, stats)
        chains.append((a, b, inner))
        if first is not None: node_lines.setdefault(a, []).append(first)
        if last is not None: node_lines.setdefault(b, []).append(last)
    # junction position: the point closest to all fitted lines that end there
    pos, moved = {}, 0
    for r, c0 in centre.items():
        L = node_lines.get(r, []); x = c0
        if len(L) >= 2 and max(angle_deg(L[0], l) for l in L[1:]) >= P["amin"]:
            A = sum(np.eye(2) - np.outer(u, u) for _, u in L); bvec = sum((np.eye(2) - np.outer(u, u)) @ c for c, u in L)
            cand = np.linalg.lstsq(A, bvec, rcond=None)[0]
            if np.hypot(*(cand - c0)) <= P["dmax"]: x = cand; moved += 1
        pos[r] = x
    stats["junctions_fitted"] = moved
    # 6. rebuild
    lines = [shapely.LineString([pos[a], *inner, pos[b]]) for a, b, inner in chains if not (a == b and not inner)]
    lines += [shapely.LineString([*r, r[0]]) for r in rings if len(r) >= 3]
    lines = [l for l in lines if l.length > 0]
    faces = list(shapely.polygonize([shapely.union_all(lines)]).geoms)
    tree = shapely.STRtree(geoms); parts = {}
    for f in faces:
        cand = tree.query(f);
        if len(cand) == 0: continue
        ia = shapely.area(shapely.intersection(geoms[cand], f)); j = int(np.argmax(ia))
        if ia[j] > 0.5 * f.area: parts.setdefault(int(cand[j]), []).append(f)
    out_geom, lost = [], 0
    for i in range(len(geoms)):
        if i not in parts:
            out_geom.append(None); lost += 1; continue
        g = shapely.union_all(parts[i])
        if g.geom_type == "MultiPolygon": g = max(g.geoms, key=lambda x: x.area)
        out_geom.append(g)
    if lost:                                                    # no face won: the original shape, minus what the others now cover
        taken = shapely.union_all([g for g in out_geom if g is not None])
        for i in range(len(geoms)):
            if out_geom[i] is None:
                g = shapely.difference(geoms[i], taken)
                if g.geom_type == "MultiPolygon": g = max(g.geoms, key=lambda x: x.area)
                out_geom[i] = g if (not g.is_empty and g.geom_type == "Polygon") else geoms[i]
    stats["reverted_to_original"] = lost
    out = src.copy(); out["geometry"] = out_geom
    return out, stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src"); ap.add_argument("site"); ap.add_argument("basemap", type=Path)
    ap.add_argument("--tol", type=float, default=1.5, help="bend detection tolerance")
    ap.add_argument("--lmin", type=float, default=5.0, help="pieces shorter than this are cut corners")
    ap.add_argument("--node-r", type=float, default=2.5, help="junctions closer than this are merged")
    ap.add_argument("--dmax", type=float, default=4.0, help="a new corner may move at most this far")
    ap.add_argument("--amin", type=float, default=35.0, help="lines flatter than this angle are not crossed")
    ap.add_argument("--chamfer-rel", type=float, default=0.4, help="a piece this short next to both neighbours is a cut corner")
    ap.add_argument("--chamfer-max", type=float, default=15.0, help="... but never longer than this")
    a = ap.parse_args()
    src = gpd.read_file(ROOT / "candidates" / "da_sites" / a.src / "filtered.gpkg")
    lat = src.to_crs(4326).geometry.representative_point().y.mean(); k = 1 / np.cos(np.radians(lat))   # ground m -> EPSG:3857 m
    P = {"tol": a.tol * k, "lmin": a.lmin * k, "node_r": a.node_r * k, "dmax": a.dmax * k, "trim": 1.0 * k, "amin": a.amin,
         "chamfer_rel": a.chamfer_rel, "chamfer_max": a.chamfer_max * k}
    out, stats = regularize(src, P)
    d = ROOT / "candidates" / "da_sites" / a.site; d.mkdir(parents=True, exist_ok=True)
    out.to_file(d / "final.gpkg", driver="GPKG")
    v = out.geometry.values; t = shapely.STRtree(v); i, j = t.query(v, predicate="intersects"); m = i < j
    iou = np.array([s.intersection(o).area / s.union(o).area for s, o in zip(src.geometry, out.geometry)])
    bad = [x for x in shapely.coverage_invalid_edges(v) if x is not None and not x.is_empty]
    info = {"site": a.site, "source": a.src, "settings_m": {"tol": a.tol, "lmin": a.lmin, "node_r": a.node_r, "dmax": a.dmax, "amin": a.amin,
                                                  "chamfer_rel": a.chamfer_rel, "chamfer_max": a.chamfer_max},
            "n": len(out), **stats,
            "vertices_per_polygon": round(float(np.mean([len(p.exterior.coords) - 1 for p in out.geometry.explode(index_parts=False)])), 1),
            "overlap_m2": round(float(shapely.area(shapely.intersection(v[i[m]], v[j[m]])).sum()), 2),
            "touching_pairs": int(m.sum()), "non_matching_shared_edges_m": round(float(sum(x.length for x in bad)), 1),
            "shape_kept_iou_median": round(float(np.median(iou)), 3), "shape_kept_iou_min": round(float(iou.min()), 3),
            "polygons_iou_below_0.8": int((iou < 0.8).sum())}
    ref = gpd.read_file(ROOT / "fields-sample.gpkg").to_crs(3857)
    if out.to_crs(3857).intersects(ref.geometry.union_all()).any():
        info["final"] = {**score(out, ref), **corner_dist(out, ref)}
        overlay(a.basemap, [(out, (0, 255, 255)), (ref.to_crs(out.crs), (255, 255, 0))], ROOT / "viz" / f"site_{a.site}_ref.png")
    overlay(a.basemap, [(out, (0, 255, 255))], ROOT / "viz" / f"site_{a.site}_final.png")
    (d / "info.json").write_text(json.dumps(info, indent=2)); print(json.dumps(info))


if __name__ == "__main__":
    main()
