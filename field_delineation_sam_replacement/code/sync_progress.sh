#!/bin/bash
# Copy this folder's progress and results to the team's S3 testing workspace, so the project
# owner can see what changed and take over if needed. Called by the Stop hook after every
# Claude turn; safe to run by hand:   bash local_run/sync_progress.sh
#
#   target: s3://<workspace-bucket>/field_delineation_sam_replacement/live/<owner>/
#   owner : $FD_OWNER, else your login name
#   AWS   : profile $FD_AWS_PROFILE (default "farmdar")
#
# Uploads: progress/ (PROGRESS.md + diary), HANDOVER.md, CLAUDE.md, local_run/ (scripts),
# candidates/da_sites and candidates/da_sweep (outputs), viz/ (overlays), data/ (basemaps),
# *.gpkg in the top folder. Never uploads the Python environment, model weights, cloned
# repos or credentials. Never deletes anything on S3. Never fails the caller: errors go to
# progress/sync_errors.log.
ROOT="${FD_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
OWNER="${FD_OWNER:-$(id -un)}"
PROFILE="${FD_AWS_PROFILE:-farmdar}"
DEST="s3://<workspace-bucket>/field_delineation_sam_replacement/live/${OWNER}"
AWS="$(command -v aws || echo "$HOME/.local/bin/aws")"
mkdir -p "$ROOT/progress"
LOG="$ROOT/progress/sync_errors.log"
exec 9>"$ROOT/progress/.sync.lock"
flock -n 9 || exit 0                                   # a sync is already running
{
  date '+%F %T' > "$ROOT/progress/last_sync_attempt.txt"
  "$AWS" --profile "$PROFILE" s3 sync "$ROOT" "$DEST" --only-show-errors --no-follow-symlinks \
    --exclude "*" \
    --include "progress/*" --include "HANDOVER.md" --include "CLAUDE.md" --include "*.gpkg" \
    --include "local_run/*" --include "candidates/da_sites/*" --include "candidates/da_sweep/*" \
    --include "viz/*" --include "data/*" \
    --exclude ".venv/*" --exclude "*/__pycache__/*" --exclude "*/temp/*" --exclude "*/images/*" --exclude "progress/.sync.lock" \
    --exclude "progress/sync_errors.log" \
  && date '+%F %T' > "$ROOT/progress/last_sync_ok.txt"
} 2>>"$LOG" || echo "$(date '+%F %T') sync failed (profile=$PROFILE dest=$DEST)" >> "$LOG"
# 2026-12-09: keep the copy of the code on D: up to date as well (the person's request)
bash "$ROOT/local_run/mirror_code_to_d.sh" >> "$LOG" 2>&1
exit 0
