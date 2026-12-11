"""
Raster-first run of a large area, block by block (2026-11-20). Two roles, run as two processes side by side:

  --role model   for every block: download the Google tiles, run the model with DA_DUMP_DIR set (our local change
                 in the repo writes the model's own instance raster), join the pieces into
                 <work>/raw/instances_<block>.tif. The lossless image stays in <work>/img_tmp/ for the cleaner.
  --role clean   for every block that has a raw raster: all raster cleaning stages (raster_ops.clean_block: junk
                 filter without the two size rules, strips and spikes, sieve, nooks) -> <work>/stages/<stage>/<block>.tif,
                 the image as a JPEG GeoTIFF in <work>/images/, then the lossless image is deleted.
Both are resumable (finished blocks are skipped). Nothing is vectorized here. Areas in the logs are acres.
Join afterwards with join_aoi_raster.py.

Usage: run_aoi_raster.py <area.shp|gpkg> <name> <work_dir> --role model|clean [--zoom 18] [--core 16] [--halo 2] [--threads 8]
"""
import argparse, csv, glob, io, json, math, os, shutil, subprocess, sys, time, warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import geopandas as gpd, numpy as np, rasterio, requests, shapely
from PIL import Image
from rasterio.transform import from_origin
warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT / "local_run"))
ap = argparse.ArgumentParser(); ap.add_argument("area"); ap.add_argument("name"); ap.add_argument("work"); ap.add_argument("--role", required=True, choices=["model", "clean"])
ap.add_argument("--zoom", type=int, default=18); ap.add_argument("--core", type=int, default=16); ap.add_argument("--halo", type=int, default=2); ap.add_argument("--threads", type=int, default=8)
ap.add_argument("--source", default="z18", choices=["z18", "z19down"], help="z19down = Google zoom 19 averaged 2 x 2 down to the zoom 18 grid (tested best on 2026-11-20)")
ap.add_argument("--only", help="comma-separated block names: run only these")
ap.add_argument("--conf", type=float, help="model confidence (default: the pipeline default 0.12)")
ap.add_argument("--once", action="store_true", help="clean role: clean what is waiting and exit")
ap.add_argument("--deliver", action="store_true", help="clean role: also write, per block, the owned-field rasters (model and final, area-wide numbers) and both vectors (conversion, corner step); finalize_aoi_raster.py then only joins them")
ap.add_argument("--no-box-test", action="store_true", help="k1: the big-blob rule does not use the box-shape test (2026-11-23: it removed large rectangular rice paddies in Pangasinan)")
ap.add_argument("--smooth", type=int, default=0, help="k1: median smoothing kernel on the raster (3 or 5; 0 = off)")
ap.add_argument("--bridge-m", type=float, default=0, help="k1: split irregular fields at necks narrower than this (m; 0 = off)")
ap.add_argument("--fill-holes", action="store_true", help="k1: fill holes lying inside ONE field")
ap.add_argument("--strip-m", type=float, default=0, help="k1: cut strips narrower than this (m) and thin spikes (< 3 m); 0 = off")
ap.add_argument("--order-parts", action="store_true", help="model role: run the blocks of the smallest AOI feature first, then the next (blocks shared by two features go with the smaller)")
ap.add_argument("--profile", default="default", choices=["default", "k1", "k1clean", "pakistan"], help="raster cleaning: k1 = Sarrai (big-blob rule, split pieces, 0.02 ac minimum); pakistan = the Lahore rules on the raster")
ap.add_argument("--clean-inline", action="store_true", help="model role: clean each block right after its model run, in turn (less memory than two processes side by side)"); a = ap.parse_args()
WORK = Path(a.work); PY = str(ROOT / ".venv" / "bin" / "python"); R = 6378137.0; z = a.zoom; res = 2 * math.pi * R / (2 ** z * 256); T = res * 256
for sub in ("raw", "img_tmp", "images", "stages"): (WORK / sub).mkdir(parents=True, exist_ok=True)
STAGES = {"default": ("filter", "strips", "sieve", "nooks", "final"), "k1": ("final",), "k1clean": ("final",), "pakistan": ("filter", "complete", "final")}[a.profile]
for s in STAGES: (WORK / "stages" / s).mkdir(exist_ok=True)
area = gpd.read_file(a.area).to_crs(3857); au = area.geometry.union_all(); b = area.total_bounds
tx0, tx1 = int((b[0] + math.pi * R) // T), int((b[2] + math.pi * R) // T); ty0, ty1 = int((math.pi * R - b[3]) // T), int((math.pi * R - b[1]) // T)
box = lambda x0, y0, x1, y1: shapely.box(x0 * T - math.pi * R, math.pi * R - (y1 + 1) * T, (x1 + 1) * T - math.pi * R, math.pi * R - y0 * T)
blocks = []
for r, y in enumerate(range(ty0, ty1 + 1, a.core)):
    for c, x in enumerate(range(tx0, tx1 + 1, a.core)):
        core = box(x, y, min(x + a.core - 1, tx1), min(y + a.core - 1, ty1))
        if core.intersects(au): blocks.append({"block": f"r{r:02d}_c{c:02d}", "x": x, "y": y, "nx": min(a.core, tx1 - x + 1), "ny": min(a.core, ty1 - y + 1), "share_in_area": round(core.intersection(au).area / core.area, 3), "geometry": core})
if a.role == "model" and not (WORK / "blocks_plan.gpkg").exists(): gpd.GeoDataFrame(blocks, crs=3857).to_file(WORK / "blocks_plan.gpkg", driver="GPKG")   # only one role writes it
print(f"{a.name} [{a.role}]: {len(blocks)} blocks of {a.core} tiles (+{a.halo} margin), tiles x {tx0}-{tx1}, y {ty0}-{ty1}", flush=True)

def log(path, row, cols):
    new = not path.exists()
    with path.open("a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        if new: w.writeheader()
        w.writerow({c: row.get(c, "") for c in cols})

if a.role == "model":
    s = requests.Session(); s.headers["User-Agent"] = "Mozilla/5.0"
    def get_tile(xy, zz=None):
        x, y = xy; zz = zz or z
        for attempt in range(8):
            try:
                r = s.get(f"https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={zz}", timeout=30)
                if r.status_code == 200: return xy, np.array(Image.open(io.BytesIO(r.content)).convert("RGB"))
            except Exception: pass
            time.sleep(1 + 3 * attempt)
        raise RuntimeError(f"tile {x},{y} failed")
    def download(bl, path):
        x0, y0 = bl["x"] - a.halo, bl["y"] - a.halo; nx, ny = bl["nx"] + 2 * a.halo, bl["ny"] + 2 * a.halo
        if a.source == "z19down":                                # the same ground at zoom 19 (2 x 2 tiles per zoom 18 tile), then averaged down
            import cv2
            big = np.zeros((ny * 512, nx * 512, 3), np.uint8); X0, Y0 = 2 * x0, 2 * y0
            with ThreadPoolExecutor(a.threads) as ex:
                for (x, y), img in ex.map(lambda xy: get_tile(xy, z + 1), [(x, y) for y in range(Y0, Y0 + 2 * ny) for x in range(X0, X0 + 2 * nx)]): big[(y - Y0) * 256:(y - Y0 + 1) * 256, (x - X0) * 256:(x - X0 + 1) * 256] = img
            mosaic = cv2.resize(big, (nx * 256, ny * 256), interpolation=cv2.INTER_AREA); del big
        else:
            mosaic = np.zeros((ny * 256, nx * 256, 3), np.uint8)
            with ThreadPoolExecutor(a.threads) as ex:
                for (x, y), img in ex.map(get_tile, [(x, y) for y in range(y0, y0 + ny) for x in range(x0, x0 + nx)]): mosaic[(y - y0) * 256:(y - y0 + 1) * 256, (x - x0) * 256:(x - x0 + 1) * 256] = img
        tmp = path.with_suffix(".part.tif")
        with rasterio.open(tmp, "w", driver="GTiff", width=nx * 256, height=ny * 256, count=3, dtype="uint8", crs="EPSG:3857", transform=from_origin(x0 * T - math.pi * R, math.pi * R - y0 * T, res, res), compress="deflate") as d: d.write(mosaic.transpose(2, 0, 1))
        tmp.rename(path)
    cols = ["block", "share_in_area", "download_s", "model_s", "instances", "total_s", "status"]; todo = [bl for bl in blocks if not (WORK / "raw" / f"instances_{bl['block']}.tif").exists()]
    if a.only: keep = set(a.only.split(",")); todo = [bl for bl in todo if bl["block"] in keep]
    if a.order_parts:                                            # smallest AOI feature first
        feats = area.copy(); feats["_a"] = feats.geometry.area; feats = feats.sort_values("_a").reset_index(drop=True)
        def rank(bl):
            hit = [i for i, q in enumerate(feats.geometry) if q.intersects(bl["geometry"])]
            return (min(hit) if hit else 10 ** 6, bl["y"], bl["x"])
        todo.sort(key=rank)
    print(f"to run: {len(todo)}", flush=True)
    import threading; dl_lock = threading.Lock()
    def prefetch():                                              # images are downloaded ahead while the model works (at most 3 waiting)
        for bl in todo:
            p = WORK / "img_tmp" / f"{bl['block']}.tif"
            while len([f for f in (WORK / "img_tmp").glob("*.tif") if ".part" not in f.name]) >= 4: time.sleep(5)
            if (WORK / "raw" / f"instances_{bl['block']}.tif").exists(): continue
            with dl_lock:
                if not p.exists() and not (WORK / "images" / f"{bl['block']}.tif").exists():
                    try: download(bl, p)
                    except Exception as e: print("prefetch failed", bl["block"], repr(e)[:100], flush=True)
    threading.Thread(target=prefetch, daemon=True).start()
    for k, bl in enumerate(todo, 1):
        name = bl["block"]; t0 = time.perf_counter(); row = {"block": name, "share_in_area": bl["share_in_area"]}; img = WORK / "img_tmp" / f"{name}.tif"; site = f"{a.name}_{name}"; sd = ROOT / "candidates" / "da_blocks" / a.name / site
        try:
            with dl_lock:                                        # the prefetch thread may be writing this very image
                if not img.exists() and not (WORK / "images" / f"{name}.tif").exists(): download(bl, img)
            if not img.exists(): raise RuntimeError("lossless image missing (already cleaned?)")
            row["download_s"] = round(time.perf_counter() - t0, 1); t1 = time.perf_counter(); shutil.rmtree(sd, ignore_errors=True); pieces = sd / "pieces"; pieces.mkdir(parents=True)
            r = subprocess.run(["timeout", "3600", PY, str(ROOT / "local_run" / "da_run_site.py"), site, str(img), "--sites-dir", f"da_blocks/{a.name}", "--viz-dir", f"candidates/da_blocks/{a.name}/_viz", "--mask-only"] + (["--conf", str(a.conf)] if a.conf else []), capture_output=True, text=True, env={**os.environ, "DA_DUMP_DIR": str(pieces)})
            fs = sorted(glob.glob(str(pieces / "*.tif")))
            if r.returncode != 0: raise RuntimeError("model failed: " + (r.stdout + r.stderr)[-300:])
            with rasterio.open(img) as ref: h, w, tr, crs = ref.height, ref.width, ref.transform, ref.crs
            big = np.zeros((h + 1024, w + 1024), np.int32); inv = ~tr
            for f in fs:
                with rasterio.open(f) as d: x = d.read(1); c, rr = inv * (d.transform.c, d.transform.f); c, rr = int(round(c)), int(round(rr)); big[rr:rr + x.shape[0], c:c + x.shape[1]] = x
            dst = WORK / "raw" / f"instances_{name}.tif"; tmp = dst.with_suffix(".part.tif")
            with rasterio.open(tmp, "w", driver="GTiff", width=w, height=h, count=1, dtype="int32", crs=crs, transform=tr, compress="deflate", tiled=True) as o: o.write(big[:h, :w], 1)
            tmp.rename(dst); row.update(model_s=round(time.perf_counter() - t1, 1), instances=int(len(np.unique(big[:h, :w])) - 1), status="ok")
        except Exception as e: row["status"] = "FAILED: " + repr(e)[:300]
        shutil.rmtree(sd, ignore_errors=True); shutil.rmtree(ROOT / "candidates" / "da_blocks" / a.name / "_viz", ignore_errors=True); row["total_s"] = round(time.perf_counter() - t0, 1)
        log(WORK / "progress_model.csv", row, cols); print(f"[{k}/{len(todo)}] {name}: {row['status'][:80]} | instances {row.get('instances', '-')} | {row['total_s']} s", flush=True)
        if a.clean_inline:
            rc = subprocess.run([PY, str(Path(__file__).resolve()), a.area, a.name, str(WORK), "--role", "clean", "--once", "--profile", a.profile], capture_output=True, text=True)
            print("   clean:", (rc.stdout.strip().splitlines() or ["-"])[-2 if len(rc.stdout.strip().splitlines()) > 1 else -1][:110], flush=True)
    (WORK / "model_role_finished").write_text(time.strftime("%Y-%m-%d %H:%M")); print("model role finished", flush=True)
else:
    from raster_ops import clean_block, clean_block_pakistan, big_blob_rule, split_pieces, median_smooth, bridge_split, cut_strips
    def clean_k1(inst, rgb, px_m, pxac):
        """K1 (Sarrai, approved 2026-11-20): big-blob rule, every separate piece its own field, pieces under 0.02 ac removed."""
        t0 = time.perf_counter(); lab = np.where(inst >= 2, inst, 0).astype(np.int32); st = {"model_fields": int(len(np.unique(lab)) - 1), "model_acres": round(int((lab > 0).sum()) * pxac, 2)}
        lab, lim, gone = big_blob_rule(lab, rgb, pxac, **({'rect_min': 9.9} if a.no_box_test else {})); lab, n_split = split_pieces(lab)
        if a.smooth: lab, st_sm = median_smooth(lab, a.smooth); lab, n2 = split_pieces(lab); n_split += n2
        if a.bridge_m: lab, st_br = bridge_split(lab, px_m, pxac, a.bridge_m)
        if a.fill_holes:
            from fill_holes_mask import fill_holes
            lab, _, s_h, *_ = fill_holes(lab, max_pixels=10 ** 9, strip_px=0, between=False); st_h = s_h["holes_filled"]
        if a.strip_m: lab, st_st = cut_strips(lab, px_m, a.strip_m, min(3.0, a.strip_m))
        cnt = np.bincount(lab.ravel()); tiny = cnt * pxac < 0.02; tiny[0] = False; n_tiny = int((tiny & (cnt > 0)).sum()); lab[tiny[lab]] = 0
        st.update(holes_filled=(st_h if a.fill_holes else None), strips=(st_st if a.strip_m else None), smooth=(st_sm if a.smooth else None), bridge=(st_br if a.bridge_m else None), blob_limit_acres=round(lim, 2), blobs_removed=len(gone), blob_acres=round(sum(g[0] for g in gone), 2), pieces_split_off=n_split, under_002ac_removed=n_tiny,
                  final_fields=int(len(np.unique(lab)) - 1), final_acres=round(int((lab > 0).sum()) * pxac, 2), seconds=round(time.perf_counter() - t0, 1))
        return {"final": lab}, st
    def deliver_block(name, pos, core, inst, final, tr, crs, prof, lat):
        """Per block, while the GPU works on the next one: fields owned by this block (centre of mass in its core and
        inside the area) get area-wide numbers (pos * 1,000,000 + local); rasters of owned fields (0 elsewhere) and the
        two vectors of the owned fields are written. The corner step sees the whole block (owned fields + neighbours)."""
        from rasterio.features import shapes
        from da_regularize_a import regularize
        D = WORK / "deliver"; x0, y0, x1, y1 = core.bounds; c0, r0 = round((x0 - tr.c) / res), round((tr.f - y1) / res); cw, ch = round((x1 - x0) / res), round((y1 - y0) / res)
        def owned_ids(lab):
            m = lab > 0; l = lab[m]; n = int(lab.max()) + 1; rr, cc = np.nonzero(m); cnt = np.bincount(l, minlength=n).astype(float); has = cnt > 0; cnt[~has] = 1
            mr = np.bincount(l, weights=rr, minlength=n) / cnt; mc = np.bincount(l, weights=cc, minlength=n) / cnt
            own = has & (mr >= r0) & (mr < r0 + ch) & (mc >= c0) & (mc < c0 + cw) & shapely.contains_xy(au, tr.c + (mc + 0.5) * res, tr.f - (mr + 0.5) * res); own[0] = False
            return own
        out = {}
        for kind, lab in (("model", np.where(inst >= 2, inst, 0).astype(np.int32)), ("final", final)):
            own = owned_ids(lab); gid = np.where(own, pos * 1000000 + np.arange(len(own)), 0).astype(np.int32); g = gid[lab]
            (D / kind).mkdir(parents=True, exist_ok=True); tmp = D / kind / f"{name}.part.tif"
            with rasterio.open(tmp, "w", **{**prof, "dtype": "int32", "nodata": 0, "compress": "deflate", "tiled": True, "blockxsize": 512, "blockysize": 512}) as o: o.write(g, 1)
            tmp.rename(D / kind / f"{name}.tif"); out[kind] = (own, g)
        own, g = out["final"]; parts = {}
        for geom, v in shapes(final, mask=final > 0, transform=tr, connectivity=4): parts.setdefault(int(v), []).append(shapely.geometry.shape(geom))
        ids = np.array(sorted(parts), dtype=np.int64); geoms = [parts[i][0] if len(parts[i]) == 1 else shapely.union_all(parts[i]) for i in ids]
        gdf = gpd.GeoDataFrame({"id": ids}, geometry=geoms, crs=crs); bad = ~gdf.is_valid
        if bad.any(): gdf.loc[bad, "geometry"] = shapely.make_valid(gdf.geometry[bad].values, method="structure")
        lat_k = math.cos(math.radians(lat)); k = 1 / lat_k; keep = own[gdf.id.values]; edge = set(np.unique(np.concatenate([final[0], final[-1], final[:, 0], final[:, -1]])).tolist())
        P = {"tol": 1.5 * k, "lmin": 5.0 * k, "node_r": 2.5 * k, "dmax": 4.0 * k, "trim": 1.0 * k, "amin": 35.0, "chamfer_rel": 0.4, "chamfer_max": 15.0 * k}
        cor, _ = regularize(gdf, P); cor = cor[own[cor.id.values]].copy(); conv = gdf[keep].copy()
        for kind, v in (("vector_conversion", conv), ("vector_corner", cor)):
            v["at_block_edge"] = v.id.isin(edge); v["id"] = pos * 1000000 + v.id; v["acres"] = (v.area * lat_k ** 2 / 4046.8564).round(4)
            (D / kind).mkdir(parents=True, exist_ok=True); tmp = D / kind / f"{name}.part.gpkg"; tmp.unlink(missing_ok=True)
            v[["id", "acres", "at_block_edge", "geometry"]].to_file(tmp, driver="GPKG", layer="fields", engine="pyogrio"); tmp.rename(D / kind / f"{name}.gpkg")
        return {"owned_fields": int(keep.sum()), "owned_acres": round(float(conv.area.sum()) * lat_k ** 2 / 4046.8564, 2)}
    pos_of = {bl["block"]: i + 1 for i, bl in enumerate(blocks)}; core_of = {bl["block"]: bl["geometry"] for bl in blocks}
    def clean_k1clean(inst, rgb, px_m, pxac):
        """K1 + the raster clean-up of the Lahore pipeline (2026-11-23, Pangasinan step 1): after K1, junk (very ragged
        shapes, long slivers under 2 m wide), holes inside ONE field filled, strips and thin spikes cut, narrow nooks
        and wide notches filled (never where another field is near). No 0.1-acre merge: small plots are kept."""
        from raster_ops import junk_filter, cut_strips, fill_nooks, complete_shapes
        from fill_holes_mask import fill_holes
        out, st = clean_k1(inst, rgb, px_m, pxac); lab = out["final"]; t0 = time.perf_counter()
        lab, st["filter"] = junk_filter(lab, rgb, px_m)
        lab, _, s1, *_ = fill_holes(lab, max_pixels=10 ** 9, strip_px=0, between=False); st["holes_filled"] = s1["holes_filled"]
        lab, st["strips"] = cut_strips(lab, px_m)
        cnt = np.bincount(lab.ravel()); tiny = cnt * pxac < 0.02; tiny[0] = False; lab[tiny[lab]] = 0      # bits left after cutting
        lab, st["nooks"] = fill_nooks(lab, px_m); lab, st["shapes"] = complete_shapes(lab, px_m)
        st.update(final_fields=int(len(np.unique(lab)) - 1), final_acres=round(int((lab > 0).sum()) * pxac, 2), seconds=round(st["seconds"] + time.perf_counter() - t0, 1))
        return {"final": lab}, st
    clean_fn = {"default": clean_block, "k1": clean_k1, "k1clean": clean_k1clean, "pakistan": clean_block_pakistan}[a.profile]
    cols = ["block", "model_fields", "final_fields", "model_acres", "final_acres", "seconds", "stats", "status"]; idle = 0
    while True:
        todo = [bl for bl in blocks if (WORK / "raw" / f"instances_{bl['block']}.tif").exists() and not (WORK / "stages" / "final" / f"{bl['block']}.tif").exists()]
        if not todo:
            if a.once: break
            if (WORK / "model_role_finished").exists(): idle += 1
            if idle >= 2: break
            time.sleep(30); continue
        idle = 0
        for bl in todo:
            name = bl["block"]; row = {"block": name}; img = WORK / "img_tmp" / f"{name}.tif"
            try:
                with rasterio.open(WORK / "raw" / f"instances_{name}.tif") as d: inst = d.read(1); prof = d.profile; tr = d.transform; lat = math.degrees(2 * math.atan(math.exp((tr.f - d.height / 2 * res) / R)) - math.pi / 2)
                px_m = res * math.cos(math.radians(lat)); pxac = px_m * px_m / 4046.8564
                with rasterio.open(img if img.exists() else WORK / "images" / f"{name}.tif") as d: rgb = np.ascontiguousarray(d.read([1, 2, 3]).transpose(1, 2, 0)); iprof = d.profile   # rerun: the lossless copy is gone, use the JPEG one
                out, st = clean_fn(inst, rgb, px_m, pxac)
                if a.deliver: st["deliver"] = deliver_block(name, pos_of[name], core_of[name], inst, out["final"], tr, prof["crs"], prof, lat)
                for sname in STAGES:
                    dst = WORK / "stages" / sname / f"{name}.tif"; tmp = dst.with_suffix(".part.tif")
                    with rasterio.open(tmp, "w", **{**prof, "dtype": "int32"}) as o: o.write(out[sname], 1)
                    if sname != "final": tmp.rename(dst)
                jp = WORK / "images" / f"{name}.tif"
                with rasterio.open(jp, "w", driver="GTiff", width=iprof["width"], height=iprof["height"], count=3, dtype="uint8", crs=iprof["crs"], transform=iprof["transform"], tiled=True, blockxsize=512, blockysize=512, compress="jpeg", photometric="ycbcr", jpeg_quality=90) as o: o.write(rgb.transpose(2, 0, 1))
                (WORK / "stages" / "final" / f"{name}.part.tif").rename(WORK / "stages" / "final" / f"{name}.tif"); img.unlink(missing_ok=True)        # 'final' appears last: it marks the block as cleaned
                row.update(model_fields=st["model_fields"], final_fields=st["final_fields"], model_acres=st["model_acres"], final_acres=st["final_acres"], seconds=st["seconds"], stats=json.dumps(st), status="ok")
            except Exception as e: row["status"] = "FAILED: " + repr(e)[:300]
            log(WORK / "progress_clean.csv", row, cols); print(f"{name}: {row['status'][:80]} | fields {row.get('model_fields', '-')} -> {row.get('final_fields', '-')} | {row.get('seconds', '-')} s", flush=True)
            if row["status"] != "ok": time.sleep(60)
    print("clean role finished", flush=True)
