# Best setting per area per model: DA v2, SAM 2.1 tiny, MobileSAM (2026-12-14, Punjab SAM 2.1 changed to z18 on 2026-12-16)

**All results are at zoom 18.** Zoom 19 was dropped on 2026-12-16 because it is rarely available and costs too much processing (SAM 2.1 z19 Punjab: ref 0.810 against 0.728 at z18, about 2x the time for all 4 areas). Zoom 17 is worse for every model (Punjab ref: DA 0.624, SAM 2.1 0.494, MobileSAM 0.505).

This is now the only results folder of the 3-model work. The old test folders (SAM2.1_tiny_PIPELINE_per-step_2026-12-10, SAM2.1_tiny_z18_FINAL_per-step_2026-12-11, MobileSAM_TESTS_2026-12-14, tests/) were deleted from D: on 2026-12-16 after an upload to S3 was checked by file count and bytes: s3://<workspace-bucket>/field_delineation_sam_replacement/live/<owner>/sam2_results/. Their tables, logs, pictures and settings are kept in records/.

Folder: `<area>/<model>/`
- `*_STEP08_RAW_direct-from-raster_EPSG4326.gpkg` is the vector straight from the model output.
- `*_STEP12_FINAL_*_EPSG4326.gpkg` is the final output, after the junk filter, corners, completion and clean.
- `pipeline_times.json` holds the time of each step (DA v2: `wall_s.txt`).
- `04-07_*.tif` are the per-step rasters (SAM models).

Nothing was run again. Every best setting had already been run in a test, and those outputs were copied
(`local_run/assemble_best_per_area.py`). Pictures: `COMPARE_<area>_DAv2_vs_SAM2.1_vs_MobileSAM_BEST.jpg`.

How the best setting was chosen:
- Punjab: the 16 hand-drawn fields (ref IoU). This is the only real truth.
- Other areas: cover and shape against DA z18, then judged by eye. Where two settings were within 0.01, the faster one was taken.

| Area | Model | Zoom | Best setting | Time (s) | Final fields | Acres | Score |
|---|---|---|---|---|---|---|---|
| Punjab | DA v2 | 18 | default conf 0.12, imgsz 416 | 23.0 | 140 | 31.3 | ref 0.842 (15/16) |
| Punjab | SAM 2.1 tiny | 18 | z18 final: p32, tile 1024/128, iou 0.5, st 0.8, nms 0.7 | 38.0 | 553 | 59.3 | ref 0.728 (13/16) |
| Punjab | MobileSAM | 18 | n1: p32, crop1, ds1, iou 0.4, st 0.75, nms 0.5 | 46.7 | 712 | 70.4 | ref 0.759 (14/16) |
| Myanmar | DA v2 | 18 | default | 22.7 | 184 | 176.3 | (reference) |
| Myanmar | SAM 2.1 tiny | 18 | c4: p32, iou 0.5, st 0.8, mask_threshold -1 | 82.7 | 442 | 254.4 | cover 0.969 / shape 0.737 |
| Myanmar | MobileSAM | 18 | n6: p24, crop1, iou 0.4, st 0.75, nms 0.5 | 58.3 | 369 | 235.2 | 0.880 / 0.645 (takes river) |
| Okara | DA v2 | 18 | default | 32.8 | 1285 | 444.3 | (reference) |
| Okara | SAM 2.1 tiny | 18 | p32, iou 0.4, st 0.75, nms 0.5 | 198.5 | 2202 | 498.6 | 0.967 / 0.682 |
| Okara | MobileSAM | 18 | n4: n5 + tile 1536 | 152.5 | 2206 | 527.5 | 0.972 / 0.686 |
| Suphan Buri | DA v2 | 18 | default | 31.4 | 717 | 529.9 | (reference) |
| Suphan Buri | SAM 2.1 tiny | 18 | p32, iou 0.4, st 0.75, nms 0.5 | 155.6 | 1720 | 604.9 | 0.959 / 0.587 |
| Suphan Buri | MobileSAM | 18 | n5: p32, crop1, ds2, iou 0.4, st 0.75, nms 0.5 | 97.8 | 1677 | 619.9 | 0.969 / 0.575 |

MobileSAM Punjab: 712 fields over the whole z18 image, many of them small pieces on houses and trees (290 fields inside the scored z19 box).

DA v2 per-area tests (conf 0.08 / 0.15 / 0.20; img 512 Suphan Buri; img 480 Myanmar) are in `tests/DA_pics/` and were judged by eye:
- conf 0.08 splits fields and picks up road pieces.
- conf 0.20 merges fields.
- img 480 takes part of the river.
- The default (0.12 / 416) stays the best everywhere.
- This cannot be scored with numbers, because DA is the reference itself.

All gap tests (SAM 2.1 and MobileSAM) are in `tests/results.tsv`.
