#!/bin/bash
# Round 3 (2026-12-14): 3 MobileSAM candidates on Okara + Suphan Buri (z18); SAM 2.1 tiny final setting at z17 (4 areas);
# DA v2 z18 re-timed on this machine (same default settings as final3).
cd "$(dirname "$0")/.." || exit 1
O=/mnt/d/syed_ahmad/delineation_handover/MobileSAM_TESTS_2026-12-14
B="--model mobilesam --points-batch 64 --grow-m 1.5 --min-m2 81 --tile 1024 --overlap 128"
for s in okara suphanburi; do
  bash local_run/msam_tests.sh $O n1_iou040_st075_nms050 18 $s $B --points 32 --pred-iou 0.40 --stability 0.75 --nms 0.5
  bash local_run/msam_tests.sh $O n5_p32_crop1_ds2_iou040_nms050 18 $s $B --points 32 --pred-iou 0.40 --stability 0.75 --nms 0.5 --crop-downscale 2
  bash local_run/msam_tests.sh $O n6_p24_crop1_iou040_nms050 18 $s $B --points 24 --pred-iou 0.40 --stability 0.75 --nms 0.5
done
S2="--points 32 --pred-iou 0.50 --stability 0.80 --tile 1024 --overlap 128 --points-batch 64 --grow-m 1.5 --min-m2 81"
for s in punjab okara suphanburi; do bash local_run/msam_tests.sh $O SAM2.1_z18final 17 $s $S2; done
bash local_run/msam_tests.sh $O SAM2.1_z18final 17 myanmar $S2 --mask-threshold -1.0
declare -A DD=([pk]=sample_pk [mapco]=mapco_part [okara]=okara [suphanburi]=suphanburi)
for p in pk mapco okara suphanburi; do S=${p}_z18_time1214; [ -f candidates/da_sites/$S/final_clean.gpkg ] && continue
  t0=$(date +%s.%N); nice -n 10 .venv/bin/python -W ignore local_run/da_run_site.py $S data/${DD[$p]}/basemap_z18.tif > /dev/null 2>&1
  echo "$(date +%s.%N) - $t0" | bc > candidates/da_sites/$S/wall_s.txt; echo "$S wall $(cat candidates/da_sites/$S/wall_s.txt)"; done
echo ROUND3 DONE
