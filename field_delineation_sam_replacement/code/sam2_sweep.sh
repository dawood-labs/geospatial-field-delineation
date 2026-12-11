#!/bin/bash
# SAM 2.1 tiny settings sweep on the Punjab sample (16 reference fields), one run at a time (2026-12-07; rewritten
# 2026-12-09 after the original was lost; NOT run since - the person asked not to start SAM 2.1 runs yet).
# The 2026-12-07 sweep had 29 runs: round 1 (16) over cut-offs, points, crop layers and zoom 18/19/20; round 2 (9)
# around the best; a few extras (nms, crop overlap/downscale, min region, m2m, multimask, points batch).
# Results: one line per run in <out>/sweep_results.tsv.
# Usage: sam2_sweep.sh [out_dir]       (default candidates/sam2_sweep)
set -u
cd "$(dirname "$0")/.." || exit 1
OUT="${1:-candidates/sam2_sweep}"; mkdir -p "$OUT"; TSV="$OUT/sweep_results.tsv"
PY=".venv/bin/python -W ignore local_run/sam2_run_site.py"
[ -f "$TSV" ] || printf 'run\tzoom\tsettings\tresult_json\n' > "$TSV"
run() {   # run <name> <zoom> <settings...>
  local name="$1" z="$2"; shift 2
  local img="data/sample_pk/basemap_z${z}.tif"
  [ -f "$img" ] || { echo "missing $img"; return; }
  local line; line=$($PY "pk_${name}" "$img" --out-dir "$OUT/$name" "$@" 2>>"$OUT/errors.log" | tail -1)
  printf '%s\t%s\t%s\t%s\n' "$name" "$z" "$*" "${line#* }" >> "$TSV"; echo "$name: ${line#* }"
}
# SAM defaults (pred-iou 0.80, stability 0.95, no crops), then looser cut-offs, more points, crops, zooms
run default_z19      19 --pred-iou 0.80 --stability 0.95 --crop-layers 0
for z in 18 19 20; do
  run z${z}_iou70_st90      $z --pred-iou 0.70 --stability 0.90 --crop-layers 0
  run z${z}_iou70_st85_c1   $z --pred-iou 0.70 --stability 0.85 --crop-layers 1
  run z${z}_iou60_st85_c1   $z --pred-iou 0.60 --stability 0.85 --crop-layers 1
done
run z19_p48_iou70_st85_c1  19 --points 48 --pred-iou 0.70 --stability 0.85 --crop-layers 1
run z19_p64_iou70_st85_c1  19 --points 64 --pred-iou 0.70 --stability 0.85 --crop-layers 1
run z19_iou70_st85_c2      19 --pred-iou 0.70 --stability 0.85 --crop-layers 2
run z19_iou50_st85_c1      19 --pred-iou 0.50 --stability 0.85 --crop-layers 1
run z19_iou60_st80_c1      19 --pred-iou 0.60 --stability 0.80 --crop-layers 1
run z19_iou60_st90_c1      19 --pred-iou 0.60 --stability 0.90 --crop-layers 1
run z19_best_nms05         19 --nms 0.5
run z19_best_minreg100     19 --min-region 100
run z19_best_m2m           19 --m2m
run z19_best_single        19 --no-multimask
run z19_best_cdown2        19 --crop-downscale 2
echo "done: $TSV"
