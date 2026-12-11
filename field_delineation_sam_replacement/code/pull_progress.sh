#!/bin/bash
# For the project owner: fetch a teammate's synced work from S3 and show where they are.
#   bash local_run/pull_progress.sh            -> list who has synced
#   bash local_run/pull_progress.sh <owner>    -> download their folder and print their status
# Downloads to ../field_delineation_live/<owner>/ (next to this folder). Read-only on S3.
PROFILE="${FD_AWS_PROFILE:-farmdar}"
BASE="s3://<workspace-bucket>/field_delineation_sam_replacement/live"
AWS="$(command -v aws || echo "$HOME/.local/bin/aws")"
if [ -z "$1" ]; then "$AWS" --profile "$PROFILE" s3 ls "$BASE/"; exit; fi
OUT="$(cd "$(dirname "$0")/../.." && pwd)/field_delineation_live/$1"
mkdir -p "$OUT"
"$AWS" --profile "$PROFILE" s3 sync "$BASE/$1" "$OUT" --only-show-errors
echo "=== last sync: $(cat "$OUT/progress/last_sync_ok.txt" 2>/dev/null)   folder: $OUT"
echo "=== PROGRESS.md"; cat "$OUT/progress/PROGRESS.md" 2>/dev/null
echo "=== last diary entries"; tail -c 3000 "$(ls -t "$OUT"/progress/diary/*.md 2>/dev/null | head -1)" 2>/dev/null
