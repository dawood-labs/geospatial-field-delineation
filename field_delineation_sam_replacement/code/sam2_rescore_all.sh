#!/bin/bash
# Re-score every finished SAM 2.1 threshold test with the current sam2_eval.py -> <out>/rescore.tsv (test, site, eval json)
cd "$(dirname "$0")/.." || exit 1
OUT="$1"; T="$OUT/rescore.tsv"; printf 'test\tsite\teval\n' > "$T"
for g in "$OUT"/[ra][0-9]*/*_SAM2.1-tiny_fields_EPSG4326.gpkg /mnt/d/syed_ahmad/delineation_handover/SAM2.1_tiny_z19_crop1_iou0.60_stab0.85_run2026-12-09/*_SAM2.1-tiny_fields_EPSG4326.gpkg; do
  site=$(basename "$g" | cut -d_ -f1); test=$(basename "$(dirname "$g")"); [ "${test#SAM2.1}" != "$test" ] && test=yesterday_base
  printf '%s\t%s\t%s\n' "$test" "$site" "$(nice -n 10 .venv/bin/python -W ignore local_run/sam2_eval.py "$g" "$site")" >> "$T"
done
