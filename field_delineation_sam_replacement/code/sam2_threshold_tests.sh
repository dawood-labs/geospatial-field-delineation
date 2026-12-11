#!/bin/bash
# SAM 2.1 tiny threshold tests on the four test areas (2026-12-10, the person's request: try different thresholds one
# by one and suggest good settings). One run at a time, each under an OOM guard (stops a run if MemAvailable < 800 MB).
# Every run: <out>/<test>/<site>_SAM2.1-tiny_fields_EPSG4326.gpkg + info/overlay, and one row in <out>/results.tsv with the
# run numbers (masks, polygons, reference IoU on Punjab, seconds, GPU) and sam2_eval.py (agreement with DA v2, junk).
# Usage: sam2_threshold_tests.sh <out_dir> <site> <test_name> [sam2_run_site options...]
#        (a finished <site>/<test> is skipped; the TSV says which settings each test used)
set -u
cd "$(dirname "$0")/.." || exit 1
OUT="$1"; SITE="$2"; NAME="$3"; shift 3
Z=${ZOOM:-19}   # ZOOM=18 runs SAM on the same zoom-18 image as DA v2
declare -A IMG=([punjab]=data/sample_pk/basemap_z$Z.tif [myanmar]=data/mapco_part/basemap_z$Z.tif [okara]=data/okara/basemap_z$Z.tif [suphanburi]=data/suphanburi/basemap_z$Z.tif)
D="$OUT/$NAME"; mkdir -p "$D"; TSV="$OUT/results.tsv"; LOG="$OUT/run.log"
[ -f "$TSV" ] || printf 'time\ttest\tsite\tsettings\trun\teval\tpeak_ram_mb\n' > "$TSV"
[ -f "$D/${SITE}_SAM2.1-tiny_fields_EPSG4326.gpkg" ] && { echo "$(date +%H:%M) skip $NAME/$SITE (done)" >> "$LOG"; exit 0; }
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
echo "$(date +%H:%M) start $NAME/$SITE: $*" >> "$LOG"
( nice -n 10 .venv/bin/python -W ignore local_run/sam2_run_site.py "$SITE" "${IMG[$SITE]}" --out-dir "$D" "$@" 2>>"$D/errors.log" | tail -1 > "$D/${SITE}_run.json" ) &
pid=$!; low=${FD_MIN_FREE_MB:-800}; peak=0; total=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
while kill -0 "$pid" 2>/dev/null; do
  avail=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo); used=$((total - avail)); [ "$used" -gt "$peak" ] && peak=$used
  if [ "$avail" -lt "$low" ]; then
    echo "$(date +%H:%M) STOPPED $NAME/$SITE: low memory (${avail} MB available)" >> "$LOG"
    pkill -TERM -P "$pid"; kill -TERM "$pid"; sleep 10; pkill -KILL -P "$pid"; kill -KILL "$pid" 2>/dev/null; break
  fi
  sleep 2
done
wait "$pid" 2>/dev/null
G="$D/${SITE}_SAM2.1-tiny_fields_EPSG4326.gpkg"
if [ -f "$G" ]; then
  EV=$(.venv/bin/python -W ignore local_run/sam2_eval.py "$G" "$SITE" 2>>"$D/errors.log")
  RUN=$(sed 's/^[a-z]* //' "$D/${SITE}_run.json")
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$(date '+%F %H:%M')" "$NAME" "$SITE" "$*" "$RUN" "$EV" "$peak" >> "$TSV"
  echo "$(date +%H:%M) done $NAME/$SITE (peak RAM ${peak} MB): $EV" >> "$LOG"
else
  echo "$(date +%H:%M) FAILED $NAME/$SITE (see $D/errors.log)" >> "$LOG"
fi
sync; sleep 5
