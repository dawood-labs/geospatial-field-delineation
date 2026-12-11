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
| `code/mobilesam_check.py` | MobileSAM setup check (third candidate, started 2026-12-11) |

## Results in short (measured, see docs/PROGRESS.md)

- DA v2 is the working candidate: Punjab reference IoU 0.843 (15/16 fields), about 6.4 s per 100 acres.
- SAM 2.1 tiny, zoom 18 final settings: Punjab reference IoU 0.728 (13/16), about 4.5 x slower than DA v2;
  zoom 19: 0.810 (15/16), about 7 x slower. Details in `code/sam2_settings/README.md`.
- MobileSAM: installed and checked on one tile; full comparison not yet run.
