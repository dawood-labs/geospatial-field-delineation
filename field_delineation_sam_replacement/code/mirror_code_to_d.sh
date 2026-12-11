#!/bin/bash
# Copy of the code on D: (the person's request, 2026-12-09): local_run/ -> D:\syed_ahmad\Field_Delineation\
# field_delineation_handover\code\ (exact mirror: files deleted here are deleted there too; __pycache__ left out).
# The repo edits are in local_run/patches/, so they are copied too. Called by sync_progress.sh after every sync,
# and can be run by hand: bash local_run/mirror_code_to_d.sh
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DST="${FD_CODE_COPY:-/mnt/d/syed_ahmad/Field_Delineation/field_delineation_handover/code}"
[ -d /mnt/d ] || { echo "D: not mounted, code copy skipped"; exit 0; }
mkdir -p "$DST" && rsync -rt --delete --exclude '__pycache__/' --exclude '*:Zone.Identifier' "$ROOT/local_run/" "$DST/" \
  && date '+%F %T' > "$ROOT/progress/last_code_copy_d.txt"
