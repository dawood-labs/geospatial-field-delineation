#!/bin/bash
# MobileSAM / SAM settings tests (2026-12-14): one full pipeline run (sam2_pipeline.py via sam2_pipeline.sh, OOM guard)
# for <test> at zoom <z> on <site>, then STEP08 raw and STEP12 final scored by sam2_eval.py; one row in <out>/results.tsv.
# Usage: msam_tests.sh <out> <test> <zoom> <site> [pipeline options, e.g. --model mobilesam --points 32 ...]
set -u
cd "$(dirname "$0")/.." || exit 1
OUT="$1"; TEST="$2"; Z="$3"; SITE="$4"; shift 4
D="$OUT/$TEST/z$Z"; mkdir -p "$D"
[ -f "$OUT/results.tsv" ] || echo -e "test\tzoom\tsite\tsettings\tcompute_s\tsam_s\twall_s\tpeak_ram_mb\tgpu_mb\tmasks\tfields\tcover_raw\tshape_raw\tref_raw\tcover\tshape\tref\tref_n50" > "$OUT/results.tsv"
grep -qP "^$TEST\t$Z\t$SITE\t" "$OUT/results.tsv" && { echo "skip $TEST z$Z $SITE"; exit 0; }
ZOOM=$Z bash local_run/sam2_pipeline.sh "$D" "$SITE" "$@"
S="$D/$SITE"; F=$(ls "$S"/*STEP12_FINAL*.gpkg 2>/dev/null | head -1); R=$(ls "$S"/*STEP08_RAW*.gpkg 2>/dev/null | head -1)
[ -n "$F" ] || { echo -e "$TEST\t$Z\t$SITE\t$*\tFAILED" >> "$OUT/results.tsv"; exit 1; }
EF=$(.venv/bin/python -W ignore local_run/sam2_eval.py "$F" "$SITE" 2>/dev/null | tail -1); ER=$(.venv/bin/python -W ignore local_run/sam2_eval.py "$R" "$SITE" 2>/dev/null | tail -1)
echo "$EF" > "$S/eval_final.json"; echo "$ER" > "$S/eval_raw.json"
.venv/bin/python - "$S" "$TEST" "$Z" "$SITE" "$*" "$OUT/results.tsv" <<'PY'
import json, sys
S, test, z, site, opts, tsv = sys.argv[1:]
p = json.load(open(f"{S}/pipeline_times.json")); f = json.load(open(f"{S}/eval_final.json")); r = json.load(open(f"{S}/eval_raw.json"))
st = p["steps"]; peak = open(f"{S}/peak_ram_mb.txt").read().strip()
row = [test, z, site, opts, p["total_compute_s"], st["02_sam_masks"]["compute_s"], p["wall_s"], peak, st["02_sam_masks"].get("gpu_peak_mb"),
       st["02_sam_masks"]["masks"], f["fields"], r["da_on_sam"], r["shape_iou_mean"], r.get("ref_mean_iou", ""), f["da_on_sam"], f["shape_iou_mean"],
       f.get("ref_mean_iou", ""), f.get("ref_n50", "")]
open(tsv, "a").write("\t".join(map(str, row)) + "\n"); print("\t".join(map(str, row)))
PY
