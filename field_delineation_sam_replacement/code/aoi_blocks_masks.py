"""
Per-block raster masks for a run of run_aoi_blocks.py, the same set as in
boss_review/orignal_data/22_FRESH-FULL-PROCESS_2km-block (the pipeline the person running the work accepted on 2026-11-19):
  block_<b>_RAW-MODEL_mask_ids.tif / _mask_binary.tif / _mask_boundaries.tif     model output only
  block_<b>_FINAL_mask_ids.tif / _mask_binary.tif / _mask_boundaries.tif         after filter, corner step, completion
  block_<b>_RAW-MODEL_HOLES-FILLED_mask_ids.tif / _mask_binary.tif / _filled-holes.gpkg   raw model -> sieve
  block_<b>_FINAL_HOLES-FILLED_mask_ids.tif / _mask_binary.tif                            final -> sieve
The sieve fills only holes lying inside ONE field (fill_holes_mask.py, defaults); no boundary moves.
Field numbers are the "id" column of the block's gpkg; they are unique inside a block, not across blocks.
Finished blocks are skipped, so it can be run again.

Usage: aoi_blocks_masks.py <out_folder>      e.g. full_aoi_orignal   -> writes <out_folder>/blocks_masks/ and masks_report.csv
"""
import csv, json, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent; OUT = ROOT / sys.argv[1]; M = OUT / "blocks_masks"; M.mkdir(exist_ok=True)
PY = str(ROOT / ".venv" / "bin" / "python"); rows = []
def run(*a):
    r = subprocess.run([PY, "-W", "ignore", *map(str, a)], capture_output=True, text=True)
    if r.returncode != 0: raise RuntimeError((r.stdout + r.stderr)[-300:])
    return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
for rec in csv.DictReader((OUT / "progress.csv").open()):
    b = rec["block"]
    if rec["status"] != "ok": rows.append({"block": b, "status": "block not finished"}); continue
    img = next((OUT / "blocks_images").glob(f"block_{b}_google_z*.tif")); row = {"block": b}
    try:
        for kind, tag in (("BEFORE", "RAW-MODEL"), ("AFTER", "FINAL")):
            pre = M / f"block_{b}_{tag}"
            if not Path(f"{pre}_HOLES-FILLED_mask_ids.tif").exists():
                run(ROOT / "local_run" / "polygons_to_mask.py", OUT / "blocks" / f"block_{b}_{kind}.gpkg", img, pre)
                st = json.loads(run(ROOT / "local_run" / "fill_holes_mask.py", f"{pre}_mask_ids.tif", f"{pre}_HOLES-FILLED"))
                (M / f"block_{b}_{tag}_holes.json").write_text(json.dumps(st))
            st = json.loads((M / f"block_{b}_{tag}_holes.json").read_text())
            row[f"{tag}_holes_filled"] = st["holes_filled"]; row[f"{tag}_pixels_filled"] = st["pixels_filled"]
        row["status"] = "ok"
    except Exception as e: row["status"] = "FAILED: " + repr(e)[:200]
    rows.append(row); print(row, flush=True)
cols = ["block", "RAW-MODEL_holes_filled", "RAW-MODEL_pixels_filled", "FINAL_holes_filled", "FINAL_pixels_filled", "status"]
with (OUT / "masks_report.csv").open("w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=cols); w.writeheader(); [w.writerow({c: r.get(c, "") for c in cols}) for r in rows]
print("done:", sum(r["status"] == "ok" for r in rows), "of", len(rows))
