#!/bin/bash
# Waits until the Mirpurkhas run and all circle joins are finished, then (2026-12-03, the person's request):
#  1. one combined field file of ALL blocks, fewer vertices, EPSG:4326  (local_run/mosaic_simplify.py)
#  2. every circle's field gpkg (3_FINAL-FIELDS, 4_..._corner-step) rewritten in EPSG:4326
# Log: <work>/finish.log
cd ~/syed_ahmad/Field_Delineation/field_delineation_handover || exit 1
W=/mnt/d/syed_ahmad/delineation_handover/_work_mirpurkhas; O=/mnt/d/syed_ahmad/delineation_handover/Mirpurkhas_DELINEATION; L="$W/finish.log"
log() { echo "$(date '+%m-%d %H:%M:%S') $*" >> "$L"; }
log "waiting for the run to finish"
until [ -f "$W/model_role_finished" ] && grep -q "clean role finished" <(tail -2 "$W/clean.log" 2>/dev/null) && grep -q "all features done" "$W/deliver_by_part.log"; do sleep 60; done
N=$(ls "$W/deliver/vector_conversion" | grep -vc part)
log "run finished ($N blocks); building the combined EPSG:4326 file"
nice -n 10 .venv/bin/python -W ignore -u local_run/mosaic_simplify.py "$W" "$O/mirpurkhas_ALL-${N}-blocks_FIELDS_simplified_EPSG4326.gpkg" --crs 4326 >> "$L" 2>&1
log "reprojecting circle field files to EPSG:4326"
for f in "$O"/*/mirpurkhas_*_3_FINAL-FIELDS.gpkg "$O"/*/mirpurkhas_*_4_FINAL-FIELDS_corner-step.gpkg; do
  [ -f "$f" ] || continue
  t="${f%.gpkg}_EPSG4326.gpkg"; ln=$(basename "${t%.gpkg}")
  nice -n 10 .venv/bin/python -W ignore local_run/to_4326.py "$f" "$t" >> "$L" 2>&1 && rm -f "$f" || log "  FAILED $(basename "$f")"
done
log "finished"
# Step 3, added 2026-12-04 at the person's request (rewritten 2026-12-09): whole-AOI masks and corner-step fields in
# EPSG:4326 as one mosaic each (no image: the person uses Google Satellite Hybrid in QGIS).
log "whole-AOI EPSG:4326 mosaics"
bash local_run/aoi_mosaic_4326.sh "$W" "$O" mirpurkhas 0.12 >> "$L" 2>&1
log "mosaics finished"
