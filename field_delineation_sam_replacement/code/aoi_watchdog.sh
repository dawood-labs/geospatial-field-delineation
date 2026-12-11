#!/bin/bash
# Generic watchdog for a long run_aoi_raster.py run (2026-12-02). Runs the model role and the clean role side by side,
# restarts whichever dies (the end of its log goes to watchdog.log), restarts both on a 25-min stall of the model log,
# pauses both when C: (WSL disk file + Windows page file) or D: (run data) gets too full, and resumes after.
# Usage: aoi_watchdog.sh <area_file> <name> <work_dir> "<model-role options>" "<clean-role options>"
# Stop: kill the pid in <work_dir>/watchdog.pid, then the run processes.
cd ~/syed_ahmad/Field_Delineation/field_delineation_handover || exit 1
AREA="$1"; NAME="$2"; W="$3"; MOPT="$4"; COPT="$5"
L="$W/watchdog.log"; mkdir -p "$W/_sites"; ln -sfn "$W/_sites" "candidates/da_blocks/$NAME"; echo $$ > "$W/watchdog.pid"
C_PAUSE=${C_PAUSE:-1}; C_RESUME=${C_RESUME:-2}; D_PAUSE=${D_PAUSE:-3}
log() { echo "$(date '+%m-%d %H:%M:%S') $*" >> "$L"; }
free_gb() { df -BG --output=avail "$1" | tail -1 | tr -dc '0-9'; }
alive() { pgrep -f "run_aoi_raster.py .* $NAME .*--role $1" > /dev/null; }
kill_all() {
  pkill -f "run_aoi_raster.py .* $NAME "; sleep 3; pkill -f "da_run_site.py ${NAME}_"; pkill -f "delineate.py"; sleep 5
  pkill -9 -f "Delineate-Anything" 2>/dev/null; pkill -9 -f "da_run_site.py ${NAME}_" 2>/dev/null; sleep 2
  rm -f "$W"/raw/*.part.tif "$W"/img_tmp/*.part.tif "$W"/stages/*/*.part.tif "$W"/deliver/*/*.part.*
}
start() { log "start $1 role (C: $(free_gb /mnt/c) GB, D: $(free_gb /mnt/d) GB free)"
  if [ "$1" = model ]; then touch "$W/model.log"; nohup .venv/bin/python local_run/run_aoi_raster.py "$AREA" "$NAME" "$W" --role model $MOPT >> "$W/model.log" 2>&1 &
  else nohup .venv/bin/python -W ignore local_run/run_aoi_raster.py "$AREA" "$NAME" "$W" --role clean $COPT >> "$W/clean.log" 2>&1 & fi; }
log "watchdog started (pid $$): $NAME"; paused=0
while true; do
  c=$(free_gb /mnt/c); d=$(free_gb /mnt/d)
  if [ "$c" -lt "$C_PAUSE" ] || [ "$d" -lt "$D_PAUSE" ]; then
    if [ $paused -eq 0 ]; then log "PAUSE: C: $c GB, D: $d GB free"; kill_all; rm -rf ~/.cache/pip 2>/dev/null; paused=1; fi
    sleep 120; continue
  fi
  if [ $paused -eq 1 ] && [ "$c" -lt "$C_RESUME" ]; then sleep 120; continue; fi
  if [ $paused -eq 1 ]; then log "RESUME: C: $c GB, D: $d GB free"; paused=0; fi
  if [ -f "$W/model_role_finished" ] && ! alive clean && grep -q "clean role finished" <(tail -2 "$W/clean.log" 2>/dev/null); then log "all done"; break; fi
  if [ ! -f "$W/model_role_finished" ] && ! alive model; then [ -f "$W/model.log" ] && { log "model role not running; last lines:"; tail -4 "$W/model.log" | sed 's/^/      /' >> "$L"; }; start model; fi
  if ! alive clean; then [ -f "$W/clean.log" ] && { log "clean role not running; last lines:"; tail -4 "$W/clean.log" | sed 's/^/      /' >> "$L"; }; start clean; fi
  if [ -f "$W/model.log" ] && [ ! -f "$W/model_role_finished" ]; then
    age=$(( $(date +%s) - $(stat -c %Y "$W/model.log") ))
    if [ "$age" -gt 1500 ]; then log "STALL: model.log unchanged for $age s; restarting"; kill_all; sleep 20; continue; fi
  fi
  sleep 60
done
