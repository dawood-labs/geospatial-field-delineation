# Field delineation: replacing SAM with a lighter model

Handover written on 2026-11-11 (PKT). Give this file to Claude at the start of a session and
it will have the full context. Everything below was measured or read on that day unless it
says otherwise; where something is a guess or an untested idea, it is labelled.

## 1. The goal

Farmdar's field-boundary pipeline uses SAM (ViT-H, through `segment-geospatial`) on Google
satellite tiles. SAM needs large GPUs. The goal is to **replace SAM with a model that is as
precise or better, runs on small hardware, and is fast.** Speeding up the existing pipeline
is a secondary goal.

How quality is judged (the owner's decision): **by eye, on the Google basemap.** Put the
output polygons over the basemap and look. A field has a clear edge and its own tone and
texture. Claude is expected to look at the overlays itself and ask only when unsure.

## 2. Where things stand

- SAM ViT-H does not run on a 6 GB GPU: it crashed on the first tile at 5.5 GB.
- The first candidate, **Delineate Anything v2** (DA v2), runs in about 1.5 GB of GPU memory
  and about 25 seconds per site on the same laptop.
- With zoom 18 and a light post-filter, DA v2 matches **12 of 16** hand-drawn reference
  fields in Punjab (mean IoU 0.71). On a Myanmar paddy area it looks better than the
  production SAM output by eye.
- Open problems: corners are cut instead of sharp; only two sites tested; the DA output is
  not yet connected to the rest of the pipeline (notebooks 03 and 04).

## 3. The existing production pipeline (for reference)

Two Airflow DAGs (code copies: `field_delineation_samgeo_updated.txt` and
`field_delineation_samgeo_batch.txt`; they were copied from the Airflow UI with one token
per line, so they are readable but not runnable; notes in `docs/dag_notes.md`).

- `field_delineation_samgeo_updated`: AOI vector on S3 → split into parts → per part:
  download Google tiles and build a basemap → notebook 02 (SAM, GPU pod) → notebook 03
  (vectorise, merge, clip; CPU pod) → notebook 04 (consolidate to one GeoPackage).
- `field_delineation_samgeo_batch`: scans an S3 prefix for many AOIs, triggers the DAG above
  once per AOI (3 at a time), then merges all outputs with notebook 05.
- Notebooks live in the private repo `Farmdar-Dev/field-delineation-poc` (branch `main`).
- **Production does not run on the DAG's default parameters.** The real parameters of the
  14 Sep 2026 batch are in
  `s3://<production-bucket>/Field_Delineation_Directory/MAPCO-Myanmar-AOI-160/aois_dedup/_batch/run-20260914T135933Z-9a55d8a7/batch_manifest.json`
  (merge start 0.01 acre, step 0.005, morphology on, SAM stability 0.75, crop_n_layers 1).
  They are encoded as the preset `mapco-prod` in `local_run/run_baseline.py`.

Things noticed in the DAG code but **not verified**: `run_sam` and `post_process` are
separate mapped tasks, so post-processing of any part waits for SAM on all parts; the
100-part cap is computed but never applied; `TILE_OVERLAP_PX` is never passed on;
`BATCH_ALLOW_PARTIAL_MERGE` cannot take effect when a child run fails.

## 4. What was done, in order

1. Cloned both company repos, built a Python environment, got S3 read access.
2. Wrote `local_run/run_baseline.py`, a local stand-in for the DAG that runs notebooks 02 and
   03 with papermill on one production part (MAPCO AOI 001, part `r001_c002`, 6 SAM tiles).
3. Notebook 02 (SAM) failed on the laptop GPU: `CUDA driver error: device not ready` after
   reaching 5.5 of 6 GB. Smaller tiles would not help, because SAM resizes every tile to
   1024 px before its encoder.
4. Notebook 03 was run on production's own SAM masks. With DAG defaults the result differed
   from production (36 vs 191 polygons). With the real production parameters it was
   **identical** (191 polygons, zero area difference). So notebook 03 can be trusted locally.
   It took 675 s, most of it uploading intermediate files to S3 over a home connection, so
   that number says nothing about production speed.
5. Looked at production's SAM output on the basemap (`viz/prod_sam_*.png`). Problems: the
   river became one big "field"; thin slivers where the "© Google" watermark is printed
   (a guess at the cause); rounded corners; double lines between neighbouring fields.
6. Chose Delineate Anything v2 as the first candidate and ran it.
7. The owner drew 16 reference fields in QGIS (`fields-sample.gpkg`, Punjab, Pakistan). He
   said they were drawn quickly and are a starting reference, not ground truth.
8. Swept DA v2 settings against those 16 fields (`local_run/da_sweep.py`).
9. Added a post-filter and boundary simplification; packaged it as
   `local_run/da_run_site.py`.

## 5. Delineate Anything v2: facts

- YOLOv11 instance segmentation trained for field boundaries on imagery of 0.25 to 10 m.
  Paper: arXiv 2607.19069 (v2), 2504.02534 (v1). Code: github.com/Lavreniuk/Delineate-Anything,
  tested at commit `653e261`. Weights: HuggingFace `MykolaL/DelineateAnything`,
  `DelineateAnythingv2.pt`, 125 MB.
- **Licence: AGPL-3.0.** The owner says he has discussed this with the people concerned and
  has a go-ahead. Confirm with him before anything ships.
- The model always sees 512 × 512 px tiles, half overlapping; it runs in half precision.
- The authors' speed and accuracy claims (400× faster than SAM2, twice the mAP) are their own
  benchmarks; no independent check was found.

### Settings sweep on the Punjab sample (16 reference fields)

| Zoom | m/px | Confidence | Upscale | Mean IoU | Matched (IoU ≥ 0.5) | Polygons |
|---|---|---|---|---|---|---|
| **18** | 0.60 | **0.15** | **1** | **0.71** | **12** | 106 |
| 17 | 1.19 | 0.15 | 1 | 0.59 | 9 | 175 |
| 19 | 0.30 | 0.05 | 1 | 0.59 | 9 | 333 |
| 19 | 0.30 | 0.15 | 1 | 0.55 | 7 | 77 |
| 18 | 0.60 | 0.30 | 1 | 0.42 | 8 | 50 |
| 19 | 0.30 | 0.50 | 1 | 0.12 | 1 | 7 |
| 17 | 1.19 | 0.15 | 2 | 0.30 | 3 | 648 |
| 18 | 0.60 | 0.15 | 2 | 0.13 | 0 | 1,415 |
| 19 | 0.30 | 0.15 | 2 | 0.05 | 0 | 3,158 |

Lessons: zoom matters most; raising confidence loses real fields; upscaling the image
(`super_resolution`) shatters every field into pieces. The m/px values are Web Mercator
pixel sizes, not ground distance.

### The post-filter

DA v2 sometimes wraps a whole settlement, a forest or a tree belt into one huge polygon. The
filter removes a polygon only if **both** are true:

- its inside is "busy": more than 15 % of interior pixels are Canny edges (60, 150);
- and it is either larger than 10 × the median field at that site, or very ragged
  (area / convex hull below 0.6).

An earlier version dropped every busy polygon. The owner pointed out that it removed real
fields (fallow land, orchards), so it was softened. Result now: Punjab drops 3 polygons (two
settlement blobs, one tree belt); Myanmar drops 4 (river plus forest, one 5-acre fallow
patch that is arguably real farmland, two slivers). The thresholds come from two sites only.

## 6. The owner's decisions (do not re-ask)

- Judge by eye on the basemap; hand labels are not required.
- Basemap zoom: Pakistan 17 or 18, Thailand 18 or 19, Myanmar 18 (he compared 18 and 19).
  Other countries: ask.
- A field is any piece of farmland, even bare or fallow. Empty plots inside a settlement are
  not fields.
- Orchards and fields with a few trees must be kept.
- Roofs or other non-crop leftovers are acceptable: later time-series analysis removes them.
- Neighbouring fields share one boundary line, with no gap and no double line. Edges should
  be straight and corners sharp (see `fields-sample.gpkg`).
- Licence go-ahead obtained (see above).

## 7. Open problems and suggested next steps

1. **Corners.** DA polygons follow straight edges well but cut the corners. Against the 16
   reference fields the reference corners are a median 1.0 m from the model boundary, 4.0 m
   at the 90th percentile, 7.3 m at worst (`viz/corners_zoom.png`). Coverage simplification
   (1.5 m) straightens edges but does not sharpen corners. Untested ideas: fit each polygon
   to its dominant directions; snap junctions where three or four fields meet.
2. **More sites.** Only two were tested. Try Thailand and more of Pakistan at the zoom
   levels in section 6, and check the filter thresholds hold.
3. **Join to the pipeline.** DA output is a GeoPackage of polygons; notebook 03 expects SAM
   mask rasters. Decide whether DA replaces notebooks 02 and 03 together, or whether its
   polygons are rasterised to feed notebook 03.
4. **A second candidate** for comparison (SAM 2.1 tiny, MobileSAM). Not started.
5. **Speed at scale.** Timings are for two small sites on a laptop. Nothing is known yet
   about a full AOI.

## 8. Files in this package

| Path | What it is |
|---|---|
| `HANDOVER.md` | This file |
| `local_run/setup_env.sh` | One-time environment setup |
| `local_run/da_run_site.py` | DA v2 → filter → simplify → overlays, for one basemap |
| `local_run/da_sweep.py` | Settings sweep against `fields-sample.gpkg` |
| `local_run/fetch_basemap.py` | Download a Google basemap for a bounding box and zoom |
| `local_run/render_overlay.py` | Draw any GeoPackage on a basemap |
| `local_run/run_baseline.py` | Run production notebooks 02 and 03 locally (needs S3 access) |
| `local_run/run_candidate_da.sh` | First DA run; superseded by `da_run_site.py` |
| `fields-sample.gpkg` | The owner's 16 reference fields (EPSG:4326) |
| `data/sample_pk/` | Punjab basemaps, zoom 17 to 20 |
| `data/mapco_part/` | Myanmar part basemap, zoom 18 |
| `data/prod_reference/` | Production basemap (zoom 19), SAM masks and outputs for that part |
| `candidates/da_sites/` | Outputs of `da_run_site.py` (raw, filtered, dropped, final) |
| `candidates/da_sweep/` | Sweep configs, outputs and `results.csv` (second round only; the first round's numbers are in the table above) |
| `runs/` | Logs and executed notebooks of the three local baseline runs |
| `viz/` | All overlay images |
| `docs/` | DAG notes and the project tracker as of the handover |
| `CLAUDE.md` | Rules Claude loads automatically when started in this folder |
| `.claude/settings.json` | Hooks that write the diary and sync to S3 (section 11) |
| `progress/PROGRESS.md` | Current status, kept up to date by Claude |
| `local_run/progress_diary.py`, `sync_progress.sh`, `pull_progress.sh` | The progress-sharing scripts (section 11) |

Not in the package (the setup script fetches them): the Python environment, the DA code and
weights, the SAM checkpoint, the two company repos.

## 9. How to start

If you have no GitHub access to `Farmdar-Dev`: the two company repos are on S3 next to this file,
in `repos/` (`field-delineation-poc` at main `0d12f18`, `standard-libraries` at develop `42f6249`,
full clones with history, as pulled on 2026-11-11). Download both zips and unzip them **inside
this folder** before running the setup script; it then skips the clone step.

```bash
bash local_run/setup_env.sh                 # add --with-sam only if you need SAM itself
.venv/bin/python local_run/da_run_site.py pk_z18 data/sample_pk/basemap_z18.tif
# new site:
.venv/bin/python local_run/fetch_basemap.py <lon_min> <lat_min> <lon_max> <lat_max> data/x/basemap_z18.tif --zoom 18
.venv/bin/python local_run/da_run_site.py x_z18 data/x/basemap_z18.tif
```

Outputs land in `candidates/da_sites/<site>/` and `viz/site_<site>_{filter,final}.png`
(yellow = kept, red = dropped).

## 10. Things that will bite you

- **A 16 GB laptop hangs if two heavy jobs run together.** WSL's disk is a file on C:, and
  WSL can take most of the RAM. Run one job at a time. The scripts already wrap the model in
  `systemd-run --user --scope -p MemoryHigh=4G -p MemoryMax=5G nice -n 10`; that needs
  systemd in WSL. Without systemd, remove that prefix in the scripts.
- **Claude Code's auto mode refuses to run code cloned from the internet** unless a
  permission rule allows it. Add to `~/.claude/settings.json` under `permissions.allow`:
  `"Bash(<full path>/local_run/*)"`.
- `pkill -f <pattern>` run through Claude kills Claude's own shell when the pattern appears
  in the command line. Use `ps -eo pid,args | grep "[p]attern"` and `kill <pid>`.
- Config files under `candidates/da_run/` contain absolute paths from the original machine.
  The Python scripts regenerate their configs, so use those.
- S3: bucket `<production-bucket>`, region `ap-southeast-1`, SSO portal
  `https://farmdar.awsapps.com/start`. Test outputs from this work are under
  `Field_Delineation_Directory/_claude_local_baseline/` and can be deleted. **No AWS keys
  are in this package**; get your own access.
- Google tiles come from `mt1.google.com`, the same source the production DAG uses.

## 11. Progress is shared with the project owner through S3

The owner wants to follow this work from his own machine and be able to take it over. So
when Claude Code is started **inside this folder**, three things happen:

1. **Diary (automatic).** After every turn a hook appends the prompt and Claude's final reply
   to `progress/diary/YYYY-MM.md`. AWS keys and other secrets are redacted. Whoever works here
   should know that their prompts are visible to the owner.
2. **Status (Claude's job).** `CLAUDE.md` tells Claude to update `progress/PROGRESS.md` after
   every change, and to write `BLOCKED:` at the top when stuck.
3. **Sync (automatic).** A hook then runs `local_run/sync_progress.sh`, which copies
   `progress/`, the scripts, the outputs, the overlays and the basemaps to
   `s3://<workspace-bucket>/field_delineation_sam_replacement/live/<owner>/`.
   `<owner>` is your login name unless you set `FD_OWNER`. It needs AWS access under the
   profile `farmdar` (or set `FD_AWS_PROFILE`). It never deletes anything on S3 and never
   uploads the environment, weights, repos or credentials.

The first time Claude Code opens this folder it asks whether to trust the project's hooks:
say yes, otherwise nothing is recorded. Check that it works after your first prompt:
`progress/last_sync_ok.txt` should hold a fresh time and `progress/sync_errors.log` should be
empty or absent.

For the owner: `bash local_run/pull_progress.sh` lists who has synced, and
`bash local_run/pull_progress.sh <owner>` downloads that person's folder to
`../field_delineation_live/<owner>/` and prints their status and latest diary entries. That
folder is a complete working copy (scripts, data, outputs), so the work can be continued from
it after running `local_run/setup_env.sh` there.

This bucket is for testing only. Production does not use it.
