# Field delineation: replacing SAM with a lighter model (work of Nov-Dec 2026)

Code, settings and notes of the "replace SAM" field-delineation work. Data, basemaps, model weights and outputs are
NOT in this repository (they are large and stay on the team's storage). Bucket names, the AWS account id and local
user paths are replaced by placeholders (`<workspace-bucket>`, `<production-bucket>`, `<aws-account-id>`, `~`, `<user>`, `<owner>`).

## What is here

| Path | What it is |
|---|---|
| `docs/HANDOVER.md` | Goal, what was tried, measured results, decisions (start here) |
| `docs/PROGRESS.md`, `docs/PROGRESS_archive.md` | Day-by-day log with numbers (current state at the top) |
| `docs/CLAUDE.md` | Working rules used in this project |
| `code/setup_env.sh` | Builds the Python environment; `--with-sam2` (SAM 2.1 tiny), `--with-mobilesam` (MobileSAM) |
| `code/da_run_site.py` + `da_regularize_a.py`, `da_complete.py`, `clean_polygons.py` | Delineate Anything v2 (DA v2) pipeline: model, corner step, completion, clean |
| `code/patches/` | Local changes to the Delineate-Anything repo (apply on commit 653e261) |
| `code/run_aoi_*.py`, `aoi_*.sh`, `finalize_aoi_raster.py`, `to_4326.py`, ... | Running DA v2 over a whole AOI and delivering EPSG:4326 |
| `code/sam2_pipeline.py` / `.sh` | SAM 2.1 tiny 12-step pipeline (raster per step, STEP08 raw and STEP12 final vectors, time per step) |
| `code/sam2_settings/` | **Final SAM 2.1 tiny settings for zoom 18 and zoom 19** (JSON + README table) |
| `code/sam2_eval.py`, `sam2_threshold_tests.sh`, `compare_final_pics.py` | SAM scoring against DA v2 and reference fields, tests, comparison pictures |
| `code/mobilesam_check.py`, `msam_tests.sh`, `msam_round1-4.sh` | MobileSAM (third candidate): setup check and settings tests at zoom 17/18/19 |
| `code/best3_gaps.sh`, `assemble_best_per_area.py`, `compare_best_pics.py`, `compare_models_pics.py` | Per-area best setting of all 3 models: missing tests, collecting the best outputs, comparison pictures |
| `code/sam2_settings/PER_AREA_BEST.md` | **Final table: best setting, time and output per area for DA v2, SAM 2.1 tiny and MobileSAM (zoom 18)** |

## Results in short (measured, see docs/PROGRESS.md and code/sam2_settings/PER_AREA_BEST.md)

All at zoom 18. Zoom 19 was dropped (rare imagery, too much processing); zoom 17 is worse for every model.
Punjab is scored against 16 hand-drawn fields (the only truth); other areas by agreement with DA v2.

| Area | DA v2 | SAM 2.1 tiny | MobileSAM |
|---|---|---|---|
| Punjab | 23 s, ref IoU 0.842 (15/16) | 38 s, ref IoU 0.728 (13/16) | 47 s, ref IoU 0.759 (14/16) |
| Myanmar | 23 s | 83 s | 58 s (takes part of the river) |
| Okara | 33 s | 199 s | 153 s |
| Suphan Buri | 31 s | 156 s | 98 s |

DA v2 (default conf 0.12, imgsz 416) stays the most accurate and the fastest in every area.
