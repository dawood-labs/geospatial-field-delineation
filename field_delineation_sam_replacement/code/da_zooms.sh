#!/bin/bash
# DA v2 at zoom 17 and 19 on the four SAM test areas (2026-12-14), default settings = same as the z18 final3 runs.
# Waits for the PID given as $1 (one heavy job at a time). Wall time per run -> candidates/da_sites/<prefix>_z<z>_final3/wall_s.txt
cd "$(dirname "$0")/.." || exit 1
while [ -n "${1:-}" ] && kill -0 "$1" 2>/dev/null; do sleep 20; done
declare -A DD=([pk]=sample_pk [mapco]=mapco_part [okara]=okara [suphanburi]=suphanburi)
for z in 17 19; do for p in pk mapco okara suphanburi; do
  S=${p}_z${z}_final3; [ -f candidates/da_sites/$S/final_clean.gpkg ] && continue
  t0=$(date +%s.%N); nice -n 10 .venv/bin/python -W ignore local_run/da_run_site.py $S data/${DD[$p]}/basemap_z$z.tif > /tmp/claude-1000/s/790471742768/scratchpad/da_$S.log 2>&1
  echo "$(date +%s.%N) - $t0" | bc > candidates/da_sites/$S/wall_s.txt; echo "$S rc=$? wall $(cat candidates/da_sites/$S/wall_s.txt)"
done; done; echo DA ZOOMS DONE
