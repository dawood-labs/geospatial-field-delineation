"""
Second look at oversized fields: split them with another run of the model.

The model merges neighbouring plots when the bund between them is faint. A second run of the same model that
is more willing to draw fields (lower confidence, or another image date) often does separate them, but it also
breaks up fields that were fine. So the second run is used ONLY inside the fields of the first run that are
suspiciously large:

  - a field of the base run is "large" if it is over --min-acres AND over --times x the median field;
  - the pieces are the fields of the second run whose centre point lies inside it (at least --piece-acres each);
  - the large field is replaced by the pieces (cut to its outline) only if there are at least two and together
    they cover at least --cover of it; ground the pieces leave uncovered goes to the piece it shares the
    longest border with. Otherwise the large field stays as it was.

Every boundary in the result was drawn by the model; this script only chooses which run to believe where.

Usage: da_split_large.py <base_site> <second_site> <new_site> <basemap.tif> [--min-acres 2] [--times 3]
                         [--cover 0.6] [--piece-acres 0.1]
Reads candidates/da_sites/<base_site>/final.gpkg and <second_site>/final.gpkg; writes <new_site>/final.gpkg,
info.json and viz/site_<new_site>_final.png.
"""
import argparse, json, sys, warnings
from pathlib import Path
import geopandas as gpd, numpy as np, shapely
warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from da_run_site import ROOT, overlay


def _polys(g):
    if g is None or g.is_empty: return []
    if g.geom_type == "Polygon": return [g]
    return [p for p in getattr(g, "geoms", []) if p.geom_type == "Polygon" and not p.is_empty]


def split_large(base: gpd.GeoDataFrame, second: gpd.GeoDataFrame, lat_k: float, min_acres=2.0, times=3.0, cover=0.6, piece_acres=0.1):
    ac = lambda g: g.area * lat_k ** 2 / 4046.86
    med = float(np.median([ac(g) for g in base.geometry])); lim = max(min_acres, times * med)
    sv = second.geometry.values; pts = shapely.STRtree(shapely.points([g.representative_point().coords[0] for g in sv]))
    rows, st = [], {"median_acres": round(med, 2), "large_limit_acres": round(lim, 2), "large_fields": 0, "split": 0, "pieces_made": 0}
    for r in base.itertuples():
        g = r.geometry
        if ac(g) <= lim:
            rows.append((r.id, g)); continue
        st["large_fields"] += 1
        pieces = []
        for j in pts.query(g, predicate="contains"):
            for p in _polys(sv[j].intersection(g)):
                if ac(p) >= piece_acres: pieces.append(p)
        if len(pieces) < 2 or shapely.union_all(pieces).area < cover * g.area:
            rows.append((r.id, g)); continue
        # pieces must not overlap each other (they come from one run, so they do not, but cut to be sure)
        clean = []
        for p in sorted(pieces, key=lambda q: -q.area):
            d = p.difference(shapely.union_all(clean)) if clean else p
            clean += [q for q in _polys(d) if ac(q) >= piece_acres]
        for rest in _polys(g.difference(shapely.union_all(clean))):               # uncovered ground -> the piece with the longest shared border
            k = int(np.argmax([rest.boundary.intersection(p.boundary).length for p in clean]))
            u = shapely.union_all([clean[k], rest])
            if u.geom_type == "Polygon": clean[k] = u
        rows += [(r.id, p) for p in clean]; st["split"] += 1; st["pieces_made"] += len(clean)
    out = gpd.GeoDataFrame({"parent": [a for a, _ in rows]}, geometry=[b for _, b in rows], crs=base.crs)
    out["acres"] = out.geometry.area * lat_k ** 2 / 4046.86; out["id"] = np.arange(1, len(out) + 1)
    return out, st


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("base"); ap.add_argument("second"); ap.add_argument("site"); ap.add_argument("basemap", type=Path)
    ap.add_argument("--min-acres", type=float, default=2.0); ap.add_argument("--times", type=float, default=3.0)
    ap.add_argument("--cover", type=float, default=0.6); ap.add_argument("--piece-acres", type=float, default=0.1)
    a = ap.parse_args(); S = ROOT / "candidates" / "da_sites"
    base = gpd.read_file(S / a.base / "final.gpkg"); second = gpd.read_file(S / a.second / "final.gpkg")
    lat_k = float(np.cos(np.radians(base.to_crs(4326).geometry.representative_point().y.mean())))
    out, st = split_large(base, second, lat_k, a.min_acres, a.times, a.cover, a.piece_acres)
    d = S / a.site; d.mkdir(parents=True, exist_ok=True); out.to_file(d / "final.gpkg", driver="GPKG")
    prev = json.loads((S / a.base / "info.json").read_text())
    info = {"site": a.site, "base": a.base, "second": a.second, "split_large": st, "model_wall_s": prev.get("model_wall_s"), "gpu_peak_mib": prev.get("gpu_peak_mib")}
    (d / "info.json").write_text(json.dumps(info, indent=2)); overlay(a.basemap, [(out, (0, 255, 255))], ROOT / "viz" / f"site_{a.site}_final.png"); print(json.dumps(info))


if __name__ == "__main__":
    main()
