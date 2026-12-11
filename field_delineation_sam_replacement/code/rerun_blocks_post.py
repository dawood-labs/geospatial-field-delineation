"""
Redo only the post-processing of a finished run_aoi_blocks.py run with other filter settings; the model is NOT run
again (each block's model output in candidates/da_blocks/<name>/ is copied and reused).

Usage: rerun_blocks_post.py <name> <src_out> <new_name> <new_out> [extra da_run_site.py arguments ...]
  e.g. rerun_blocks_post.py my_aoi_full full_aoi_orignal my_aoi_full_nobig full_aoi_nobig --giant-factor 1e9 --huge-factor 1e9
Writes <new_out>/blocks/block_<b>_AFTER.gpkg (+ _BEFORE.gpkg copied), blocks_plan.gpkg, progress.csv; resumable.
Join afterwards with mosaic_aoi_blocks.py <area> <new_name> --out <new_out>.
"""
import csv, json, shutil, subprocess, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent; name, src_out, new, new_out = sys.argv[1:5]; extra = sys.argv[5:]
SRC = ROOT / src_out; OUT = ROOT / new_out; (OUT / "blocks").mkdir(parents=True, exist_ok=True); shutil.copy2(SRC / "blocks_plan.gpkg", OUT / "blocks_plan.gpkg")
PY = str(ROOT / ".venv" / "bin" / "python"); prog = OUT / "progress.csv"; done = {r["block"] for r in csv.DictReader(prog.open())} if prog.exists() else set()
cols = ["block", "polygons_model", "fields_after", "removed", "dropped_by", "seconds", "status"]
for rec in csv.DictReader((SRC / "progress.csv").open()):
    b = rec["block"]
    if b in done or rec["status"] != "ok": continue
    t0 = time.perf_counter(); s0 = ROOT / "candidates" / "da_blocks" / name / f"{name}_{b}"; site = f"{new}_{b}"; s1 = ROOT / "candidates" / "da_blocks" / new / site; (s1 / "out").mkdir(parents=True, exist_ok=True)
    for f in (s0 / "out").glob(f"{name}_{b}.*"): shutil.copy2(f, s1 / "out" / f.name.replace(f"{name}_{b}", site, 1))
    img = next((SRC / "blocks_images").glob(f"block_{b}_google_z*.tif"))
    r = subprocess.run([PY, str(ROOT / "local_run" / "da_run_site.py"), site, str(img), "--sites-dir", f"da_blocks/{new}", "--viz-dir", f"candidates/da_blocks/{new}/_viz", "--skip-model", "--no-clean", *extra], capture_output=True, text=True)
    row = {"block": b, "seconds": round(time.perf_counter() - t0, 1)}
    if r.returncode == 0:
        i = json.loads(r.stdout.strip().splitlines()[-1]); shutil.copy2(s1 / "final.gpkg", OUT / "blocks" / f"block_{b}_AFTER.gpkg"); shutil.copy2(SRC / "blocks" / f"block_{b}_BEFORE.gpkg", OUT / "blocks" / f"block_{b}_BEFORE.gpkg")
        row.update(polygons_model=i["n_raw"], fields_after=i["n_kept"], removed=i["n_dropped"], dropped_by=json.dumps(i["dropped_by"]), status="ok")
    else: row["status"] = "FAILED: " + (r.stdout + r.stderr)[-300:]
    shutil.rmtree(ROOT / "candidates" / "da_blocks" / new / "_viz", ignore_errors=True); new_file = not prog.exists()
    with prog.open("a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        if new_file: w.writeheader()
        w.writerow({c: row.get(c, "") for c in cols})
    print(b, row["status"][:60], row.get("fields_after"), row["seconds"], flush=True)
