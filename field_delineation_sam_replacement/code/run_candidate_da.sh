#!/bin/bash
# Run Delineate Anything v2 (third-party repo, AGPL-3.0) on the baseline part's basemap.
# Records wall time and peak GPU memory. Reads only local files; writes only under
# candidates/da_run/. Nothing goes to S3.
#
# Memory is capped at 5 GB and the job runs at low priority so the laptop stays usable.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
R=$ROOT/candidates/da_run

if [ -z "$DA_INNER" ]; then
  exec systemd-run --user --scope --quiet -p MemoryHigh=4G -p MemoryMax=5G \
       env DA_INNER=1 nice -n 10 "$0"
fi

cd "$ROOT/candidates/Delineate-Anything" || exit 1
: > "$R/vram.log"
( while true; do
    nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits >> "$R/vram.log"
    read -t 1 -r _ < /dev/zero
  done ) &
MON=$!
T0=$(date +%s)
"$ROOT/.venv/bin/python" delineate.py -b "$R/batch.yaml" > "$R/run.log" 2>&1
RC=$?
T1=$(date +%s)
kill $MON 2>/dev/null
echo "rc=$RC wall_s=$((T1 - T0)) peak_vram_mib=$(sort -n "$R/vram.log" | tail -1)" | tee "$R/result.txt"
tail -5 "$R/run.log"
