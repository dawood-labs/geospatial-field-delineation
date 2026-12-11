#!/bin/bash
# Whole-AOI EPSG:4326 deliverables after a run_aoi_raster.py --deliver run (2026-12-04 for Mirpurkhas; rewritten
# 2026-12-09 after the original was lost). One file per kind for the whole AOI, written one after the other
# (one heavy job at a time; the joins need about 1 GB RAM with GDAL_CACHEMAX=512):
#   <prefix>_ALL_1_MODEL-MASK_conf<c>_instance-ids_EPSG4326.tif, <prefix>_ALL_2_FINAL-MASK_instance-ids_EPSG4326.tif,
#   <prefix>_ALL_4_FINAL-FIELDS_corner-step_EPSG4326.gpkg, and with --image <prefix>_ALL_0_IMAGE_EPSG4326.tif
#   (only if the out folder's drive has at least 9 GB free). The simplified conversion-only fields come from
#   mosaic_simplify.py --crs 4326 (see mirpurkhas_finish.sh).
# Usage: aoi_mosaic_4326.sh <work_dir> <out_dir> <prefix> <conf> [--image]     Log: <out_dir>/<prefix>_mosaic4326.log
set -u
cd "$(dirname "$0")/.." || exit 1
W="$1"; O="$2"; P="$3"; C="$4"; IMG="${5:-}"; mkdir -p "$O"; L="$O/${P}_mosaic4326.log"
PY=".venv/bin/python -W ignore -u local_run/warp_4326.py"
log() { echo "$(date '+%m-%d %H:%M:%S') $*" | tee -a "$L"; }
log "start: $W -> $O"
nice -n 10 $PY mask "$W" model "$O/${P}_ALL_1_MODEL-MASK_conf${C}_instance-ids_EPSG4326.tif" >> "$L" 2>&1 || log "FAILED model mask"
nice -n 10 $PY mask "$W" final "$O/${P}_ALL_2_FINAL-MASK_instance-ids_EPSG4326.tif" >> "$L" 2>&1 || log "FAILED final mask"
nice -n 10 $PY vector "$W" vector_corner "$O/${P}_ALL_4_FINAL-FIELDS_corner-step_EPSG4326.gpkg" >> "$L" 2>&1 || log "FAILED corner-step gpkg"
if [ "$IMG" = "--image" ]; then
  FREE=$(df -BG --output=avail "$O" | tail -1 | tr -dc 0-9)
  if [ "$FREE" -ge 9 ]; then nice -n 10 $PY image "$W" "$O/${P}_ALL_0_IMAGE_EPSG4326.tif" >> "$L" 2>&1 || log "FAILED image"
  else log "image SKIPPED: only ${FREE} GB free (needs about 9 GB)"; fi
fi
log "finished"
