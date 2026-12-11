#!/bin/bash
# Run sam2_pipeline.py for one site under the OOM guard (stops it if MemAvailable < FD_MIN_FREE_MB, default 800) and
# record the peak RAM. Usage: sam2_pipeline.sh <out_root> <site> [pipeline options...]   -> <out_root>/<site>/
set -u
cd "$(dirname "$0")/.." || exit 1
OUT="$1"; SITE="$2"; shift 2
Z=${ZOOM:-18}   # 2026-12-11: zoom 18 is the default (person); ZOOM=19 for the old runs
declare -A IMG=([punjab]=data/sample_pk/basemap_z$Z.tif [myanmar]=data/mapco_part/basemap_z$Z.tif [okara]=data/okara/basemap_z$Z.tif [suphanburi]=data/suphanburi/basemap_z$Z.tif)
D="$OUT/$SITE"; mkdir -p "$D"; LOG="$OUT/run.log"
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
echo "$(date +%H:%M:%S) start $SITE: $*" >> "$LOG"
( nice -n 10 .venv/bin/python -W ignore local_run/sam2_pipeline.py "$SITE" "${IMG[$SITE]}" "$D" --zoom "$Z" "$@" > "$D/steps.log" 2> "$D/errors.log" ) &
pid=$!; low=${FD_MIN_FREE_MB:-800}; peak=0; total=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
while kill -0 "$pid" 2>/dev/null; do
  avail=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo); used=$((total - avail)); [ "$used" -gt "$peak" ] && peak=$used
  if [ "$avail" -lt "$low" ]; then
    echo "$(date +%H:%M:%S) STOPPED $SITE: low memory (${avail} MB available)" >> "$LOG"
    pkill -TERM -P "$pid"; kill -TERM "$pid"; sleep 10; pkill -KILL -P "$pid"; kill -KILL "$pid" 2>/dev/null; break
  fi
  sleep 1
done
wait "$pid"; rc=$?
echo "$peak" > "$D/peak_ram_mb.txt"
echo "$(date +%H:%M:%S) end $SITE rc=$rc peak RAM ${peak} MB: $(tail -1 "$D/steps.log")" >> "$LOG"
sync; sleep 5
