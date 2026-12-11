#!/bin/bash
# Watchdog for the full Sarrai K1 run (2026-11-21). Started detached; it keeps the run going while nobody watches.
#  - starts the run; if the run process is gone and not all blocks are done, writes the reason (end of run.log) and restarts it
#  - if run.log has not changed for 25 min (a block hangs), kills the run and restarts it
#  - C: drive (holds the WSL disk file and the Windows page file): below 3 GB free -> pause the run and free WSL space
#    (pip cache, scratch, __pycache__); resume once C: is above 5 GB again
#  - D: drive (holds all run data): below 3 GB free -> delete useless files there (old test folders); if still low, pause
# Log: <work>/watchdog.log. Stop it: kill the PID in <work>/watchdog.pid (the run keeps going until killed too).
cd ~/syed_ahmad/Field_Delineation/field_delineation_handover || exit 1
W=/mnt/d/syed_ahmad/delineation_handover/_work_sarrai_full
L="$W/watchdog.log"; echo $$ > "$W/watchdog.pid"
CMD=(.venv/bin/python local_run/run_aoi_raster.py data/Sarrai_aoi_boundary/Sarrai_aoi_boundary.shp sarrai_full "$W" --role model --clean-inline --profile k1 --source z19down --conf 0.05 --threads 16)
log() { echo "$(date '+%m-%d %H:%M:%S') $*" >> "$L"; }
free_gb() { df -BG --output=avail "$1" | tail -1 | tr -dc '0-9'; }
running() { pgrep -f "run_aoi_raster.py data/Sarrai" > /dev/null; }
done_blocks() { ls "$W/stages/final" 2>/dev/null | grep -vc part; }
kill_run() {
  pkill -f "run_aoi_raster.py data/Sarrai"; sleep 3; pkill -f "da_run_site.py sarrai_full"; pkill -f "delineate.py"; sleep 5
  pkill -9 -f "Delineate-Anything" 2>/dev/null; pkill -9 -f "da_run_site.py sarrai_full" 2>/dev/null; sleep 2
  rm -f "$W"/raw/*.part.tif "$W"/img_tmp/*.part.tif "$W"/stages/final/*.part.tif
}
start_run() { log "start run (blocks done: $(done_blocks), C: $(free_gb /mnt/c) GB, D: $(free_gb /mnt/d) GB free)"; nohup "${CMD[@]}" >> "$W/run.log" 2>&1 & }
free_c() {
  rm -rf ~/.cache/pip /tmp/claude-1000/*/*/scratchpad/* 2>/dev/null
  find local_run candidates/Delineate-Anything -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null
  log "freed WSL space; C: now $(free_gb /mnt/c) GB"
}
free_d() {
  S=/mnt/d/syed_ahmad/delineation_handover/Sarrai_aoi_delineation
  rm -rf "$S/PARTIAL_first-blocks_mosaic" "$S/TESTS_block-r00_c15" "$S/TESTS_one-block_r00_c16" /mnt/d/syed_ahmad/delineation_handover/_work_sarrai_K1/_prof 2>/dev/null
  rm -rf "$W"/_sites/* 2>/dev/null
  log "freed D: space (old Sarrai test folders); D: now $(free_gb /mnt/d) GB"
}
log "watchdog started (pid $$)"
paused=0
while true; do
  n=$(done_blocks)
  if [ "$n" -ge 581 ] || grep -q "^exit 0" "$W/run.log.finished" 2>/dev/null; then log "all $n blocks done; watchdog ends"; break; fi
  c=$(free_gb /mnt/c); d=$(free_gb /mnt/d)
  if [ "$d" -lt 3 ]; then log "D: low ($d GB)"; free_d; d=$(free_gb /mnt/d); fi
  if [ "$c" -lt 3 ] || [ "$d" -lt 2 ]; then
    if [ $paused -eq 0 ]; then log "PAUSE: C: $c GB, D: $d GB free"; kill_run; free_c; paused=1; fi
    sleep 120; continue
  fi
  if [ $paused -eq 1 ] && [ "$c" -lt 5 ]; then sleep 120; continue; fi
  paused=0
  if ! running; then
    if grep -q "model role finished" <(tail -3 "$W/run.log" 2>/dev/null) && [ "$(grep -c FAILED "$W/progress_model.csv" 2>/dev/null)" -eq 0 ] && [ "$n" -ge 581 ]; then log "finished"; break; fi
    if [ -f "$W/run.log" ]; then log "run not running; last lines of run.log:"; tail -6 "$W/run.log" | sed 's/^/      /' >> "$L"; fi
    kill_run; sleep 20; start_run; sleep 120; continue
  fi
  age=$(( $(date +%s) - $(stat -c %Y "$W/run.log") ))
  if [ "$age" -gt 1500 ]; then log "STALL: run.log unchanged for $age s; restarting"; tail -4 "$W/run.log" | sed 's/^/      /' >> "$L"; kill_run; sleep 20; start_run; sleep 120; continue; fi
  sleep 60
done
