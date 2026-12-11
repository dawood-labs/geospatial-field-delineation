"""Rewrite a field GeoPackage in EPSG:4326 (the person's delivery CRS, 2026-12-03) and check it: same field count,
same total acres, CRS 4326, all valid. Exits 1 (and removes the output) if a check fails.
2026-12-04 (rewritten 2026-12-09, the first fix was lost with the old machine): reprojection can make a few polygons
invalid (1-6 per file in 7 Mirpurkhas circles' corner-step files); those are repaired with make_valid and only their
polygon parts are kept, so the count stays the same.
Usage: to_4326.py <in.gpkg> <out.gpkg>"""
import sys
from pathlib import Path
import geopandas as gpd, shapely
src, dst = sys.argv[1], Path(sys.argv[2])
g = gpd.read_file(src, engine="pyogrio")
if "acres" not in g.columns:                             # e.g. the repo's raw output: add true ground acres (equal-area CRS)
    g["acres"] = (g.to_crs(g.estimate_utm_crs()).area / 4046.8564).round(4)
h = g.to_crs(4326); dst.unlink(missing_ok=True)
bad = ~h.is_valid
if bad.any():
    def poly_only(x):
        x = shapely.make_valid(x)
        if x.geom_type in ("Polygon", "MultiPolygon"): return x
        parts = [p for p in getattr(x, "geoms", []) if p.geom_type in ("Polygon", "MultiPolygon")]
        return shapely.union_all(parts) if parts else x
    h.loc[bad, "geometry"] = h.loc[bad, "geometry"].apply(poly_only)
    print(f"repaired {int(bad.sum())} polygon(s) made invalid by the reprojection", flush=True)
h.to_file(dst, driver="GPKG", layer=dst.stem, engine="pyogrio")
r = gpd.read_file(dst, engine="pyogrio")
ok = len(r) == len(g) and r.crs.to_epsg() == 4326 and abs(float(r.acres.sum()) - float(g.acres.sum())) < 0.01 and bool(r.is_valid.all())
print(f"{dst.name}: {len(r)} fields, {r.acres.sum():.1f} ac, EPSG:{r.crs.to_epsg()}, {'OK' if ok else 'CHECK FAILED'}", flush=True)
if not ok: dst.unlink(missing_ok=True); sys.exit(1)
