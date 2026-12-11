# SAM 2.1 tiny: final settings per zoom (2026-12-11)

| | zoom 18 (FINAL, in use) | zoom 19 (FINAL, slower) |
|---|---|---|
| points | 32 all areas | 24 (Myanmar 32) |
| tile / overlap | 1024 / 128 | 1536 / 256 (Punjab 1024 / 128) |
| pred_iou / stability | 0.50 / 0.80 | 0.60 / 0.85 |
| mask_threshold | 0 (Myanmar -1.0) | 0 |
| crop layers, nms, min area, grow | 1, 0.7, 81 m2, 1.5 m | same |
| post | corners + completion + clean | same |
| Punjab ref IoU (16 fields) | 0.728, 13/16 | 0.810, 15/16 |
| cover / shape Myanmar | 0.969 / 0.737 | 0.960 / 0.744 |
| cover / shape Okara | 0.951 / 0.665 | 0.945 / 0.619 |
| cover / shape Suphan Buri | 0.951 / 0.575 | 0.931 / 0.539 |
| compute, 4 areas | 7.6 min | 13.8 min |

Details and exact commands: `SAM2.1_tiny_z18_FINAL_settings.json`, `SAM2.1_tiny_z19_FINAL_settings.json`.
cover/shape = agreement with DA v2 final fields (not truth); Punjab ref = 16 hand-drawn fields.
