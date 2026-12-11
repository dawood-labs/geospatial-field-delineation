"""
Run the DA v2 pipeline over a large area, one block at a time, so it fits a small machine.

The area (any vector file) is covered by a grid of blocks on the Google tile grid. Each block has a CORE
(--core tiles a side) and a HALO of --halo tiles all round, so neighbouring blocks overlap by twice the halo.
Only blocks whose core touches the area are run. For each block:
  1. download the Google tiles (several at a time) into one GeoTIFF,
  2. run local_run/da_run_site.py on it (model, filter, corner step, completion),
  3. optionally (--second-conf 0.05; off by default) run the model a second time at a lower confidence and use
     that run only to split the oversized fields of the first (local_run/da_split_large.py),
  3b. also write the model-only result (no post-processing) from the first model output,
  4. copy the results to the output folder and add a line to progress.csv.
Finished blocks are skipped when the script is started again, so it can be stopped and resumed.
Joining the blocks into one layer is a separate step (local_run/mosaic_aoi_blocks.py): a field belongs to
the block whose core holds its centre point.

Usage: run_aoi_blocks.py <area.shp|gpkg> <name> [--out boss_review/orignal_data] [--zoom 18] [--core 16] [--halo 2]
                         [--conf 0.12] [--imgsz 416] [--second-conf 0] [--threads 8] [--limit N] [--only r03_c05 ...]
Outputs in <out>/: blocks_plan.gpkg, progress.csv, blocks/block_rXX_cYY_{AFTER,BEFORE}.gpkg and _overlay.jpg,
                   blocks_images/block_rXX_cYY_google_z<zoom>.tif
Working files (model outputs per block): candidates/da_blocks/<name>/
"""
import argparse, csv, io, json, math, shutil, subprocess, sys, time, warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import geopandas as gpd, numpy as np, rasterio, requests, shapely
from PIL import Image
from rasterio.transform import from_origin

warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from da_run_site import ROOT, overlay
from da_split_large import split_large

R = 6378137.0
ap = argparse.ArgumentParser()
ap.add_argument("area"); ap.add_argument("name"); ap.add_argument("--out", default="boss_review/orignal_data")
ap.add_argument("--zoom", type=int, default=18); ap.add_argument("--core", type=int, default=16); ap.add_argument("--halo", type=int, default=2)
ap.add_argument("--conf", type=float, default=0.12); ap.add_argument("--imgsz", type=int, default=416)
ap.add_argument("--second-conf", type=float, default=0.0, help="confidence of a second run used to split oversized fields (e.g. 0.05); 0 = off, the default")
ap.add_argument("--threads", type=int, default=8); ap.add_argument("--limit", type=int); ap.add_argument("--only", nargs="*")
a = ap.parse_args()
PY = str(ROOT / ".venv" / "bin" / "python"); OUT = ROOT / a.out; (OUT / "blocks").mkdir(parents=True, exist_ok=True); (OUT / "blocks_images").mkdir(exist_ok=True)
SITES = f"da_blocks/{a.name}"; WORKVIZ = f"candidates/da_blocks/{a.name}/_viz"
z = a.zoom; res = 2 * math.pi * R / (2 ** z * 256); T = res * 256                      # metres per pixel / per tile, EPSG:3857
area = gpd.read_file(a.area).to_crs(3857); au = area.geometry.union_all(); b = area.total_bounds
tx0, tx1 = int((b[0] + math.pi * R) // T), int((b[2] + math.pi * R) // T); ty0, ty1 = int((math.pi * R - b[3]) // T), int((math.pi * R - b[1]) // T)
def tile_box(x0, y0, x1, y1):                                                           # tiles x0..x1, y0..y1 inclusive -> EPSG:3857 box
    return shapely.box(x0 * T - math.pi * R, math.pi * R - (y1 + 1) * T, (x1 + 1) * T - math.pi * R, math.pi * R - y0 * T)
blocks = []
for r, y in enumerate(range(ty0, ty1 + 1, a.core)):
    for c, x in enumerate(range(tx0, tx1 + 1, a.core)):
        core = tile_box(x, y, min(x + a.core - 1, tx1), min(y + a.core - 1, ty1))
        if core.intersects(au):
            blocks.append({"block": f"r{r:02d}_c{c:02d}", "x": x, "y": y, "nx": min(a.core, tx1 - x + 1), "ny": min(a.core, ty1 - y + 1),
                           "share_in_area": round(core.intersection(au).area / core.area, 3), "geometry": core})
plan = gpd.GeoDataFrame(blocks, crs=3857); plan.to_file(OUT / "blocks_plan.gpkg", driver="GPKG")
print(f"{a.name}: tiles x {tx0}-{tx1}, y {ty0}-{ty1}; {len(blocks)} blocks of {a.core} tiles (+{a.halo} halo) touch the area", flush=True)

s = requests.Session(); s.headers["User-Agent"] = "Mozilla/5.0"
def get_tile(xy):
    x, y = xy
    for attempt in range(6):
        try:
            r = s.get(f"https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}", timeout=30)
            if r.status_code == 200: return xy, np.array(Image.open(io.BytesIO(r.content)).convert("RGB"))
        except requests.exceptions.RequestException: pass
        time.sleep(1 + 2 * attempt)
    raise RuntimeError(f"tile {x},{y} failed")
def download(bl, path):
    x0, y0 = bl["x"] - a.halo, bl["y"] - a.halo; nx, ny = bl["nx"] + 2 * a.halo, bl["ny"] + 2 * a.halo
    mosaic = np.zeros((ny * 256, nx * 256, 3), np.uint8)
    with ThreadPoolExecutor(a.threads) as ex:
        for (x, y), img in ex.map(get_tile, [(x, y) for y in range(y0, y0 + ny) for x in range(x0, x0 + nx)]):
            mosaic[(y - y0) * 256:(y - y0 + 1) * 256, (x - x0) * 256:(x - x0 + 1) * 256] = img
    with rasterio.open(path, "w", driver="GTiff", width=nx * 256, height=ny * 256, count=3, dtype="uint8", crs="EPSG:3857",
                       transform=from_origin(x0 * T - math.pi * R, math.pi * R - y0 * T, res, res), compress="deflate") as d:
        d.write(mosaic.transpose(2, 0, 1))
    return nx * ny

prog = OUT / "progress.csv"; done = {r["block"] for r in csv.DictReader(prog.open())} if prog.exists() else set()
todo = [bl for bl in blocks if bl["block"] not in done and (not a.only or bl["block"] in a.only)]
if a.limit: todo = todo[:a.limit]
print(f"already done: {len(done)}; to run now: {len(todo)}", flush=True)
for k, bl in enumerate(todo, 1):
    name = bl["block"]; site = f"{a.name}_{name}"; img = OUT / "blocks_images" / f"block_{name}_google_z{z}.tif"; row = {"block": name, "share_in_area": bl["share_in_area"]}
    try:
        t0 = time.perf_counter()
        row["tiles"] = download(bl, img) if not img.exists() else (bl["nx"] + 2 * a.halo) * (bl["ny"] + 2 * a.halo)
        row["download_s"] = round(time.perf_counter() - t0, 1); t1 = time.perf_counter()
        common = [PY, str(ROOT / "local_run" / "da_run_site.py"), "--sites-dir", SITES, "--viz-dir", WORKVIZ, "--conf", str(a.conf), "--pred", f"imgsz={a.imgsz}"]
        r1 = subprocess.run(common[:2] + [site, str(img)] + common[2:], capture_output=True, text=True)
        if r1.returncode != 0: raise RuntimeError("pipeline failed: " + (r1.stdout + r1.stderr)[-400:])
        info = json.loads(r1.stdout.strip().splitlines()[-1]); row["pipeline_s"] = round(time.perf_counter() - t1, 1)
        d = ROOT / "candidates" / SITES / site; d2 = ROOT / "candidates" / SITES / f"{site}_nopost"; (d2 / "out").mkdir(parents=True, exist_ok=True)
        for f in (d / "out").glob(f"{site}.*"): shutil.copy2(f, d2 / "out" / f.name.replace(site, f"{site}_nopost", 1))
        r2 = subprocess.run(common[:2] + [f"{site}_nopost", str(img)] + common[2:] + ["--skip-model", "--no-post"], capture_output=True, text=True)
        if r2.returncode != 0: raise RuntimeError("model-only step failed: " + (r2.stdout + r2.stderr)[-400:])
        final = gpd.read_file(d / "final.gpkg")
        if a.second_conf > 0:                                     # second look at oversized fields (da_split_large.py)
            site2 = f"{site}_second"
            r3 = subprocess.run(common[:2] + [site2, str(img), "--sites-dir", SITES, "--viz-dir", WORKVIZ, "--conf", str(a.second_conf), "--pred", f"imgsz={a.imgsz}"], capture_output=True, text=True)
            if r3.returncode != 0: raise RuntimeError("second run failed: " + (r3.stdout + r3.stderr)[-400:])
            lat_k = float(np.cos(np.radians(final.to_crs(4326).geometry.representative_point().y.mean())))
            final, st = split_large(final, gpd.read_file(ROOT / "candidates" / SITES / site2 / "final.gpkg"), lat_k)
            row.update(large_fields=st["large_fields"], large_split=st["split"])
        final.to_file(OUT / "blocks" / f"block_{name}_AFTER.gpkg", driver="GPKG"); shutil.copy2(d2 / "final.gpkg", OUT / "blocks" / f"block_{name}_BEFORE.gpkg")
        overlay(img, [(final, (0, 255, 255))], OUT / "blocks" / f"block_{name}_overlay.jpg", view_px=1600)
        shutil.rmtree(ROOT / WORKVIZ, ignore_errors=True)
        row.update(model_s=info.get("model_wall_s"), gpu_mib=info.get("gpu_peak_mib"), polygons_model=info["n_raw"], fields_after=len(final),
                   removed=info["n_dropped"], median_acres=info["typical_field_acres"], total_s=round(time.perf_counter() - t0, 1), status="ok")
    except Exception as e:
        row.update(status="FAILED: " + repr(e)[:300], total_s=round(time.perf_counter() - t0, 1))
    cols = ["block", "share_in_area", "tiles", "download_s", "pipeline_s", "model_s", "gpu_mib", "polygons_model", "fields_after", "removed", "median_acres", "large_fields", "large_split", "total_s", "status"]
    new = not prog.exists()
    with prog.open("a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        if new: w.writeheader()
        w.writerow({c: row.get(c, "") for c in cols})
    print(f"[{k}/{len(todo)}] {name}: {row.get('status')} | fields {row.get('fields_after', '-')} | download {row.get('download_s', '-')} s, pipeline {row.get('pipeline_s', '-')} s, total {row.get('total_s')} s", flush=True)
print("finished this pass", flush=True)
