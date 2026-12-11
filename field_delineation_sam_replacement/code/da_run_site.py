#!/home/da638081/work_dir/field_delineation/.venv/bin/python
"""
Run the Delineate Anything v2 candidate on one basemap and post-process the result.

Steps:
  1. model   - DA v2 with the settings fixed on 2026-11-18: confidence 0.12, model image size 416, no upscaling,
               on a Google basemap of zoom 18 (--conf and --pred imgsz=... change them for a test)
  2. filter  - drop only the obvious junk: polygons whose inside is busy (many edges and strong
               contrast: settlement, tree belts) AND that are either giant compared with the local field size
               or very ragged. Busy but field-shaped polygons (orchards, fallow fields, small
               plots) are KEPT - the user wants them, and later time-series analysis removes
               non-crop leftovers such as roofs.
               Two more rules need no texture: very ragged (area / convex hull < 0.5), or far larger than
               the local fields AND larger than one model tile. They catch water, which is smooth.
               Thin slivers go too (under 2 m wide on average). Specks under 0.02 acre are no longer our job:
               the repo's own config removes them (filtering_args.minimum_area_m2 = 81).
  3. corners - straight edges, sharp corners, one shared line between neighbours (da_regularize_a.py);
               --no-corners gives the older 1.5 m coverage simplify instead
               --no-post switches off the filter, the corner step and the completion step together
  3b. complete- holes filled, specks absorbed, nearly rectangular fields taken out to straight sides, stopping at
               every neighbour (da_complete.py); --no-complete skips it
  4. render  - overlay PNGs for visual judgement (kept = yellow, dropped = red)

Usage: da_run_site.py <site_name> <basemap.tif> [--edge-max 0.15] [--simplify-m 1.5] [--skip-model]
       model settings to try: [--conf 0.12] [--tile-step 0.5] [--no-half] [--eps 2]
                              [--dc key=value ...]   (passes[0].delineation_config, e.g. pixel_area_threshold=256)
                              [--filt key=value ...] (filtering_args, e.g. minimum_area_m2=1000)
                              [--pred key=value ...] (prediction: iou, max_det, imgsz, augment, clean_masks)
                              [--prep clahe|sharpen|stretch] (image treatment before the model)
Output: candidates/da_sites/<site_name>/{raw,filtered,dropped,final}.gpkg + viz/site_<site_name>_*.png
If the site overlaps fields-sample.gpkg, the result is also scored against those reference fields
(info.json, one row in candidates/da_sites/results.csv, viz/site_<site_name>_ref.png with them in cyan).
"""
import argparse, csv, json, shutil, subprocess, sys, threading, time, warnings
from pathlib import Path

import cv2, numpy as np, rasterio, yaml
import geopandas as gpd, shapely
from rasterio.features import geometry_mask, rasterize

warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent      # the folder that holds local_run/, data/, candidates/
DA = ROOT / "candidates" / "Delineate-Anything"
WEIGHTS = str(ROOT / "candidates" / "weights" / "DelineateAnythingv2.pt")
PY = str(ROOT / ".venv" / "bin" / "python")
# Settings fixed on 2026-11-18 by the person running this work ("final for now"), on Google basemap zoom 18:
# confidence 0.12 and model image size 416 (the repo's own defaults are 0.15 and 512). Tile step 0.5, half precision.
FINAL_CONF, FINAL_IMGSZ = 0.12, 416
FINAL_MIN_AREA_M2 = 81                              # smallest polygon the repo writes (its config), = 0.02 acre


def gpu_used_mib() -> int:
    try:
        return int(subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                  capture_output=True, text=True, timeout=5).stdout.split()[0])
    except Exception:
        return -1


def prep_image(basemap: Path, out: Path, how: str) -> None:
    """Image treatment before the model: clahe (local contrast), sharpen (unsharp mask), stretch (2-98 % per band),
    contrast<gain>, gamma<g>, sat<s>, bilateral, clahe1, wb (the last five added 2026-11-20 for the image tests)."""
    with rasterio.open(basemap) as ds:
        rgb = ds.read([1, 2, 3]).transpose(1, 2, 0); prof = ds.profile
    if how == "clahe":
        lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB); lab[:, :, 0] = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(lab[:, :, 0])
        rgb = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)
    elif how == "sharpen":
        rgb = cv2.addWeighted(rgb, 1.6, cv2.GaussianBlur(rgb, (0, 0), 2), -0.6, 0)
    elif how == "stretch":
        lo, hi = np.percentile(rgb.reshape(-1, 3), [2, 98], axis=0)
        rgb = np.clip((rgb.astype(np.float32) - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8)
    elif how.startswith("contrast"):                    # contrast1.3 = spread every pixel 1.3 x further from the image mean
        gain = float(how[len("contrast"):]); mean = rgb.reshape(-1, 3).mean(axis=0)
        rgb = np.clip((rgb.astype(np.float32) - mean) * gain + mean, 0, 255).astype(np.uint8)
    elif how.startswith("gamma"):                       # gamma0.8 lifts the dark parts, gamma1.25 darkens them
        g = float(how[len("gamma"):]); rgb = (255 * (np.arange(256) / 255.0) ** g).astype(np.uint8)[rgb]
    elif how.startswith("sat"):                         # sat1.4 = colours 1.4 x stronger, sat0.7 = weaker
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV).astype(np.float32); hsv[:, :, 1] = np.clip(hsv[:, :, 1] * float(how[3:]), 0, 255)
        rgb = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB)
    elif how == "bilateral":                            # edge-preserving smoothing: texture inside fields is flattened, edges stay
        rgb = cv2.bilateralFilter(rgb, 7, 30, 5)
    elif how == "clahe1":                               # mild local contrast on lightness only
        lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB); lab[:, :, 0] = cv2.createCLAHE(clipLimit=1.0, tileGridSize=(16, 16)).apply(lab[:, :, 0])
        rgb = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)
    elif how == "wb":                                   # grey-world white balance
        m = rgb.reshape(-1, 3).mean(axis=0); rgb = np.clip(rgb.astype(np.float32) * (m.mean() / m), 0, 255).astype(np.uint8)
    else:
        raise SystemExit(f"unknown --prep {how}")
    prof.update(count=3, dtype="uint8")
    with rasterio.open(out, "w", **prof) as o: o.write(rgb.transpose(2, 0, 1))


def run_model(d: Path, basemap: Path, site: str, ov: dict = None) -> tuple:
    """Run DA v2. ov = settings to change from the sweep's best. Returns (seconds, peak GPU MiB above idle)."""
    ov = ov or {}
    (d / "images" / site).mkdir(parents=True, exist_ok=True)
    link = d / "images" / site / "basemap.tif"
    if link.is_symlink() or link.exists():
        link.unlink()
    src = basemap.resolve()
    if ov.get("prep"):                                   # the model sees a treated copy; filter and overlays use the original
        src = d / "prep.tif"; prep_image(basemap, src, ov["prep"])
    link.symlink_to(src)
    conf = yaml.safe_load((DA / "conf_sample.yaml").read_text())
    conf["model"] = [WEIGHTS]
    conf["data_loader"]["bands"] = [1, 2, 3]
    conf["passes"][0]["model_args"][0].update(name=WEIGHTS, minimal_confidence=ov.get("conf", FINAL_CONF),
                                              use_half=ov.get("half", True))
    conf["passes"][0]["model_args"][0].update({"imgsz": FINAL_IMGSZ, **ov.get("pred", {})})   # iou, max_det, imgsz, augment, clean_masks
    conf["passes"][0]["tile_step"] = ov.get("tile_step", 0.5)
    conf["passes"][0]["delineation_config"].update(ov.get("dc", {}))
    # Specks are removed by the repo itself (decided 2026-11-18: what its config does well is not repeated in our
    # steps): minimum polygon area 81 m2 = 0.02 acre, in real square metres. The hole limit is kept at the repo's
    # own effective value (9 m2): a larger one would also fill "holes" that hold another field.
    conf["filtering_args"].update(automatic_area_scale=False, minimum_area_m2=FINAL_MIN_AREA_M2, minimum_hole_area_m2=9)
    conf["filtering_args"].update(ov.get("filt", {}))
    if "eps" in ov:
        conf["simplification_args"]["epsilon_scale"] = ov["eps"]
    for key, val in ov.get("set", {}).items():           # any key of the repo's config, dotted: giant_filter.min_pixel_m=0
        node = conf; parts = key.split(".")
        for k in parts[:-1]: node = node[int(k)] if isinstance(node, list) else node[k]
        node[parts[-1]] = val
    if ov.get("lclu"):                                   # land-cover raster: the repo reads <mask_root>/<site>.tif
        (d / "masks").mkdir(exist_ok=True); shutil.copy2(ov["lclu"], d / "masks" / f"{site}.tif")
    (d / "conf.yaml").write_text(yaml.safe_dump(conf, sort_keys=False))
    batch = {"base_config": str(d / "conf.yaml"), "data_root": str(d / "images"), "output_root": str(d / "out"),
             "temp_root": str(d / "temp"), "keep_temp": bool(ov.get("keep_temp", False)), "mask_root": str(d / "masks"),
             "include": [site], "exclude": None, "override": None}
    (d / "batch.yaml").write_text(yaml.safe_dump(batch, sort_keys=False))
    cmd = ["systemd-run", "--user", "--scope", "--quiet", "-p", "MemoryHigh=4G", "-p", "MemoryMax=5G",
           "nice", "-n", "10", PY, "delineate.py", "-b", str(d / "batch.yaml")]
    idle, peak, stop = gpu_used_mib(), [0], threading.Event()
    def watch():
        while not stop.wait(0.3):
            peak[0] = max(peak[0], gpu_used_mib())
    th = threading.Thread(target=watch, daemon=True); th.start()
    t0 = time.perf_counter()
    with (d / "run.log").open("w") as fh:
        rc = subprocess.run(cmd, cwd=DA, stdout=fh, stderr=subprocess.STDOUT).returncode
    dt = time.perf_counter() - t0
    stop.set(); th.join()
    if rc != 0:
        raise SystemExit(f"model run failed, see {d / 'run.log'}")
    return dt, max(peak[0] - idle, 0)


def score(out: gpd.GeoDataFrame, ref: gpd.GeoDataFrame) -> dict:
    """Same score as da_sweep.py: each reference field's best IoU with any model polygon."""
    out = out.to_crs(3857); best = []
    for g in ref.geometry:
        cand = out.geometry[out.intersects(g)]
        best.append(max((g.intersection(c).area / g.union(c).area for c in cand), default=0.0))
    block = ref.geometry.union_all()
    inside = out[out.geometry.intersection(block).area / out.geometry.area > 0.5]
    return {"mean_iou": round(sum(best) / len(best), 3), "n50": int(sum(b >= 0.5 for b in best)),
            "n70": int(sum(b >= 0.7 for b in best)), "n_in_block": len(inside), "per_field": [round(b, 2) for b in best]}


def corner_dist(out: gpd.GeoDataFrame, ref: gpd.GeoDataFrame) -> dict:
    """Distance (ground metres) from each reference corner (ring turns > 30 degrees) to the nearest model boundary."""
    utm = ref.estimate_utm_crs(); r = ref.to_crs(utm); bnd = shapely.union_all(out.to_crs(utm).boundary.values); dist = []
    for g in r.geometry:
        for poly in getattr(g, "geoms", [g]):
            c = np.array(poly.exterior.coords)[:-1, :2]
            for i in range(len(c)):
                a, b = c[i] - c[i - 1], c[(i + 1) % len(c)] - c[i]
                if abs(np.degrees(np.arctan2(a[0] * b[1] - a[1] * b[0], a @ b))) > 30:
                    dist.append(shapely.Point(c[i]).distance(bnd))
    return {"corner_med_m": round(float(np.median(dist)), 2), "corner_p90_m": round(float(np.percentile(dist, 90)), 2)}


def texture_stats(gdf: gpd.GeoDataFrame, basemap: Path) -> gpd.GeoDataFrame:
    """Edge density and brightness inside each polygon (boundary strip excluded)."""
    with rasterio.open(basemap) as ds:
        rgb = ds.read([1, 2, 3]).transpose(1, 2, 0); tr = ds.transform; shape = (ds.height, ds.width)
        inner_m = 2.5 * abs(tr.a)                       # ~2.5 px inside, whatever the zoom
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(gray, 60, 150) > 0
    # All polygons are burnt into one label image and measured in one pass (the earlier version masked the whole
    # image once per polygon: 83 s of a 91 s post-processing on a 5120 px block with 2,000 polygons).
    inner = [g.buffer(-inner_m) for g in gdf.geometry]
    shapes = [(g, i + 1) for i, g in enumerate(inner) if not g.is_empty]
    lab = rasterize(shapes, out_shape=shape, transform=tr, fill=0, dtype="int32") if shapes else np.zeros(shape, "int32")
    n = len(inner) + 1; flat = lab.ravel(); gf = gray.ravel().astype(np.float64)
    cnt = np.bincount(flat, minlength=n).astype(np.float64); se = np.bincount(flat, weights=edges.ravel(), minlength=n)
    sg = np.bincount(flat, weights=gf, minlength=n); sg2 = np.bincount(flat, weights=gf * gf, minlength=n)
    ok = cnt[1:] >= 30; c = np.where(ok, cnt[1:], 1.0)
    edge = np.where(ok, se[1:] / c, np.nan); bright = np.where(ok, sg[1:] / c, np.nan)
    contrast = np.where(ok, np.sqrt(np.maximum(sg2[1:] / c - (sg[1:] / c) ** 2, 0)), np.nan)
    gdf = gdf.copy(); gdf["edge"] = edge; gdf["bright"] = bright; gdf["contrast"] = contrast
    lat = gdf.to_crs(4326).geometry.representative_point().y.mean()
    gdf["acres"] = gdf.area * np.cos(np.radians(lat)) ** 2 / 4046.86     # EPSG:3857 area -> ground acres
    gdf["solid"] = gdf.area / gdf.convex_hull.area
    return gdf


def overlay(basemap: Path, layers: list, out_png: Path, view_px: int = 2000) -> None:
    with rasterio.open(basemap) as ds:
        img = cv2.cvtColor(ds.read([1, 2, 3]).transpose(1, 2, 0), cv2.COLOR_RGB2BGR); inv = ~ds.transform
    k = view_px / max(img.shape[:2])
    img = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC if k > 1 else cv2.INTER_AREA)
    for gdf, color in layers:
        for geom in gdf.geometry:
            for poly in getattr(geom, "geoms", [geom]):
                for ring in [poly.exterior, *poly.interiors]:
                    xy = np.array(ring.coords)[:, :2]
                    c, r = inv * (xy[:, 0], xy[:, 1])
                    cv2.polylines(img, [(np.stack([c, r], 1) * k).round().astype(np.int32)], True, color, 2, cv2.LINE_AA)
    cv2.imwrite(str(out_png), img)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("site"); ap.add_argument("basemap", type=Path)
    ap.add_argument("--edge-max", type=float, default=0.15)
    ap.add_argument("--giant-factor", type=float, default=10.0, help="busy polygon is junk if larger than this x median field")
    ap.add_argument("--solid-min", type=float, default=0.6, help="busy polygon is junk if area/convex-hull below this")
    ap.add_argument("--contrast-min", type=float, default=38.0, help="grey-level std inside a polygon above which edges count as busy")
    ap.add_argument("--solid-hard", type=float, default=0.5, help="any polygon with area/convex-hull below this is junk")
    ap.add_argument("--huge-factor", type=float, default=60.0, help="any polygon larger than this x median field and larger than one tile is junk")
    ap.add_argument("--min-acres", type=float, default=0.02, help="polygons below this are ignored when the local field size is estimated")
    ap.add_argument("--min-width", type=float, default=2.0, help="polygons thinner than this (2*area/perimeter, m) are slivers")
    ap.add_argument("--simplify-m", type=float, default=1.5)
    ap.add_argument("--skip-model", action="store_true")
    ap.add_argument("--no-corners", action="store_true", help="final = 1.5 m coverage simplify instead of the corner step")
    ap.add_argument("--no-complete", action="store_true", help="skip the completion step after the corner step")
    ap.add_argument("--no-clean", action="store_true", help="skip the last step (clean_polygons.py -> final_clean.gpkg)")
    ap.add_argument("--mask-only", action="store_true", help="run the model and stop: no simplification by the repo, none of our steps, no overlays (use with DA_DUMP_DIR)")
    ap.add_argument("--keep-temp", action="store_true", help="keep the repo's temporary files (the model's own raster mask) in <site>/temp")
    ap.add_argument("--sites-dir", default="da_sites", help="folder under candidates/ for this run's outputs")
    ap.add_argument("--viz-dir", default="viz", help="folder for the overlay images")
    ap.add_argument("--no-post", action="store_true", help="no filter, no corner step, no completion: final = the model's output")
    ap.add_argument("--conf", type=float); ap.add_argument("--tile-step", type=float)
    ap.add_argument("--no-half", action="store_true"); ap.add_argument("--eps", type=float)
    ap.add_argument("--dc", nargs="*", default=[]); ap.add_argument("--filt", nargs="*", default=[])
    ap.add_argument("--pred", nargs="*", default=[], help="prediction settings: iou=0.5 max_det=300 imgsz=512 augment=true clean_masks=false")
    ap.add_argument("--prep", help="treat the image before the model: clahe, sharpen, stretch, or contrast<gain> (contrast1.3)")
    ap.add_argument("--set", nargs="*", default=[], help="any key of the repo's config, dotted, e.g. filtering_args.minimum_area_m2=81")
    ap.add_argument("--lclu", help="land-cover raster given to the repo as its mask (see mask_info in the config)")
    ap.add_argument("--minimal-post", action="store_true", help="the repo's simplified output + only our junk filter (no corner step, no completion)")
    ap.add_argument("--repo-final", action="store_true", help="none of our steps: final = the repo's own simplified output")
    a = ap.parse_args()
    kv = lambda items: {k: yaml.safe_load(v) for k, v in (x.split("=", 1) for x in items)}
    ov = {k: v for k, v in (("conf", a.conf), ("tile_step", a.tile_step), ("eps", a.eps)) if v is not None}
    if a.no_half: ov["half"] = False
    if a.dc: ov["dc"] = kv(a.dc)
    if a.filt: ov["filt"] = kv(a.filt)
    if a.pred: ov["pred"] = kv(a.pred)
    if a.prep: ov["prep"] = a.prep
    if a.set: ov["set"] = kv(a.set)
    if a.keep_temp: ov["keep_temp"] = True
    if a.mask_only: ov.setdefault("set", {})["simplification_args.simplify"] = False
    if a.lclu: ov["lclu"] = a.lclu
    d = ROOT / "candidates" / a.sites_dir / a.site
    d.mkdir(parents=True, exist_ok=True)
    info = {"site": a.site, "basemap": str(a.basemap), "changed": ov}
    if a.skip_model and (d / "info.json").exists():
        prev = json.loads((d / "info.json").read_text())
        info.update({k: prev[k] for k in ("model_wall_s", "gpu_peak_mib") if k in prev})
        if not ov: info["changed"] = prev.get("changed", {})
    if not a.skip_model:
        dt, vram = run_model(d, a.basemap, a.site, ov)
        info.update(model_wall_s=round(dt, 1), gpu_peak_mib=vram)
    if a.mask_only:                                      # raster-first runs: only the model's own raster (DA_DUMP_DIR) is wanted
        print(json.dumps(info)); return
    # --minimal-post: start from the repo's own simplified output and only take the junk blobs out (our filter);
    # no corner step, no completion step.
    raw = gpd.read_file(d / "out" / (f"{a.site}.simp.gpkg" if a.minimal_post else f"{a.site}.gpkg"))
    raw = texture_stats(raw, a.basemap)
    # "Busy" = many edges AND strong light/dark contrast inside (roofs, walls, tree shadows). Edges alone are not
    # enough: harvested paddy with stubble rows has many edges but low contrast (grey std 19-32 on the Thai site,
    # against 43-50 for the settlement and tree-belt blobs on the two Punjab sites).
    busy = (raw["edge"] > a.edge_max) & (raw["contrast"] > a.contrast_min)
    # local field size: the median of real-sized polygons. Specks are left out, otherwise the median (and with it
    # the "giant" and "huge" limits) depends on how many specks the model happened to produce.
    typical = float(raw.loc[~busy & (raw["acres"] >= a.min_acres), "acres"].median())
    giant = raw["acres"] > a.giant_factor * typical
    ragged = raw["solid"] < a.solid_min
    # Smooth junk (water: a river is not "busy") is caught by shape and size alone:
    with rasterio.open(a.basemap) as ds:
        tile_m2 = 512 * 512 * abs(ds.transform.a * ds.transform.e)             # one model tile
    very_ragged = raw["solid"] < a.solid_hard                                 # winding shape, whatever is inside
    huge = (raw["acres"] > a.huge_factor * typical) & (raw.area > tile_m2)    # far beyond local fields AND bigger than a tile
    # Slivers (thin strips along roads and bunds, specks): too small or too thin to be a field.
    lat_k = float(np.cos(np.radians(raw.to_crs(4326).geometry.representative_point().y.mean())))
    width_m = 2 * raw.area / raw.length * lat_k                               # mean width of the shape, ground metres
    sliver = width_m < a.min_width                                           # specks by area: the repo's config does that now
    junk = (busy & (giant | ragged)) | very_ragged | huge | sliver
    info["dropped_by"] = {"busy_giant_or_ragged": int((busy & (giant | ragged)).sum()), "very_ragged": int(very_ragged.sum()),
                          "huge": int(huge.sum()), "sliver": int(sliver.sum())}
    if a.no_post or a.repo_final:                        # compare mode: the model's output exactly as it comes
        junk = junk & False
    kept, dropped = raw[~junk].copy(), raw[junk].copy()
    info.update(typical_field_acres=round(typical, 2), n_busy=int(busy.sum()))
    final = kept.copy()
    if a.repo_final:                                     # config-only mode: what the repo itself would hand over
        final = gpd.read_file(d / "out" / f"{a.site}.simp.gpkg"); final["acres"] = final.area * lat_k ** 2 / 4046.86
        kept, dropped = final.copy(), raw.iloc[0:0].copy()
        info["simplify"] = "none of ours: the repo's own output (.simp.gpkg)"
    elif a.minimal_post:
        info["simplify"] = "the repo's own simplification; of ours only the junk filter"
    elif a.no_post:
        info["simplify"] = "none: model output as is (no filter, no corner step, no completion)"
    elif a.no_corners:
        # Coverage simplify moves shared edges once, so neighbours stay gap-free.
        try:
            final["geometry"] = shapely.coverage_simplify(kept.geometry.values, tolerance=a.simplify_m)
            info["simplify"] = "coverage"
        except Exception as e:                           # not a valid coverage -> leave as is, and say so
            info["simplify"] = f"skipped: {e!r}"[:200]
    else:
        # Straight edges and sharp corners on the shared boundary network (local_run/da_regularize_a.py).
        from da_regularize_a import regularize
        k = 1 / lat_k                                    # ground metres -> EPSG:3857 metres
        P = {"tol": 1.5 * k, "lmin": 5.0 * k, "node_r": 2.5 * k, "dmax": 4.0 * k, "trim": 1.0 * k, "amin": 35.0,
             "chamfer_rel": 0.4, "chamfer_max": 15.0 * k}
        final, st = regularize(kept, P)
        info["simplify"] = "corners (route A)"; info["corners"] = st
        if not a.no_complete:
            # Fill holes, absorb specks, and take nearly rectangular fields out to straight sides (local_run/da_complete.py).
            from da_complete import complete
            final, cst = complete(final, lat_k)
            info["simplify"] += " + completion"; info["completion"] = cst
    for name, g in (("raw", raw), ("filtered", kept), ("dropped", dropped), ("final", final)):
        if len(g):
            g.to_file(d / f"{name}.gpkg", driver="GPKG")
    # Last step (final since 2026-11-19): clean_polygons.py on the final layer -> final_clean.gpkg. Cuts strips
    # narrower than 8 m and thin spikes, fills narrow nooks and holes under 0.05 acre; small fields are kept.
    if len(final) and not a.no_clean and not a.no_post and not a.repo_final and not a.minimal_post:
        rc = subprocess.run([sys.executable, "-W", "ignore", str(Path(__file__).resolve().parent / "clean_polygons.py"), str(d / "final.gpkg"), "--out", str(d / "final_clean.gpkg")], capture_output=True, text=True)
        if rc.returncode == 0:
            clean = gpd.read_file(d / "final_clean.gpkg"); info["clean"] = {"fields": len(clean), "changed": int((clean.clean_change != "none").sum()), "acres": round(float(clean.area_ac_clean.sum()), 1)}
        else: info["clean"] = {"error": (rc.stdout + rc.stderr)[-300:]}
    viz = ROOT / a.viz_dir; viz.mkdir(parents=True, exist_ok=True)
    overlay(a.basemap, [(dropped, (0, 0, 255)), (kept, (0, 255, 255))], viz / f"site_{a.site}_filter.png")
    overlay(a.basemap, [(final, (0, 255, 255))], viz / f"site_{a.site}_final.png")
    info.update(n_raw=len(raw), n_kept=len(kept), n_dropped=len(dropped))
    ref = gpd.read_file(ROOT / "fields-sample.gpkg").to_crs(3857)
    if raw.to_crs(3857).intersects(ref.geometry.union_all()).any():            # this site has reference fields
        info["raw"] = {**score(raw, ref), **corner_dist(raw, ref)}
        info["final"] = {**score(final, ref), **corner_dist(final, ref)}
        overlay(a.basemap, [(final, (0, 255, 255)), (ref.to_crs(final.crs), (255, 255, 0))], viz / f"site_{a.site}_ref.png")
        res = ROOT / "candidates" / "da_sites" / "results.csv"
        row = {"site": a.site, "changed": json.dumps(ov), "n_raw": len(raw), "n_dropped": len(dropped),
               **{f"raw_{k}": v for k, v in info["raw"].items() if k != "per_field"},
               **{f"final_{k}": v for k, v in info["final"].items() if k != "per_field"},
               "wall_s": info.get("model_wall_s", ""), "gpu_peak_mib": info.get("gpu_peak_mib", ""),
               "per_field_raw": json.dumps(info["raw"]["per_field"])}
        old = [r for r in csv.DictReader(res.open())] if res.exists() else []
        with res.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(row)); w.writeheader()
            w.writerows([r for r in old if r["site"] != a.site] + [row])
    (d / "info.json").write_text(json.dumps(info, indent=2))
    print(json.dumps(info))


if __name__ == "__main__":
    main()
