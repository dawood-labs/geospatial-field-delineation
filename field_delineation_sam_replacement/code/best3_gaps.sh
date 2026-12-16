#!/bin/bash
# 2026-12-14: fill the gaps before the per-area finals, one run at a time.
#  A) MobileSAM screening on Okara + Suphan Buri (z18)   B) SAM 2.1 tiny new combinations (z18, 4 areas)
#  C) DA v2 conf / imgsz per area (Myanmar, Okara, Suphan Buri; Punjab was tuned on 2026-11-18)
cd "$(dirname "$0")/.." || exit 1
O=/mnt/d/syed_ahmad/delineation_handover/BEST_PER_AREA_3MODELS_2026-12-14/tests
M="--model mobilesam --points-batch 64 --grow-m 1.5 --min-m2 81 --tile 1024 --overlap 128"
for s in okara suphanburi; do
  bash local_run/msam_tests.sh $O ms_m1_p32_iou050_st080 18 $s $M --points 32 --pred-iou 0.50 --stability 0.80
  bash local_run/msam_tests.sh $O ms_m8_iou040_st075 18 $s $M --points 32 --pred-iou 0.40 --stability 0.75
  bash local_run/msam_tests.sh $O ms_m11_nms050 18 $s $M --points 32 --pred-iou 0.50 --stability 0.80 --nms 0.5
  bash local_run/msam_tests.sh $O ms_m9_mthr-1 18 $s $M --points 32 --pred-iou 0.50 --stability 0.80 --mask-threshold -1.0
  bash local_run/msam_tests.sh $O ms_n2_n1_mthr-1 18 $s $M --points 32 --pred-iou 0.40 --stability 0.75 --nms 0.5 --mask-threshold -1.0
  bash local_run/msam_tests.sh $O ms_m4_p16 18 $s $M --points 16 --pred-iou 0.40 --stability 0.75 --nms 0.5
  bash local_run/msam_tests.sh $O ms_m2_crop0 18 $s $M --points 32 --pred-iou 0.40 --stability 0.75 --nms 0.5 --crop-layers 0
  bash local_run/msam_tests.sh $O ms_n4_t1536 18 $s --model mobilesam --points-batch 64 --grow-m 1.5 --min-m2 81 --tile 1536 --overlap 256 --points 32 --pred-iou 0.40 --stability 0.75 --nms 0.5
  bash local_run/msam_tests.sh $O ms_n5ds2_st080 18 $s $M --points 32 --pred-iou 0.40 --stability 0.80 --nms 0.5 --crop-downscale 2
done
S="--points-batch 64 --grow-m 1.5 --min-m2 81 --tile 1024 --overlap 128 --points 32"
for s in punjab myanmar okara suphanburi; do
  bash local_run/msam_tests.sh $O s2_iou040_st075_nms050 18 $s $S --pred-iou 0.40 --stability 0.75 --nms 0.5
  bash local_run/msam_tests.sh $O s2_c1_nms050 18 $s $S --pred-iou 0.50 --stability 0.80 --nms 0.5
  bash local_run/msam_tests.sh $O s2_c1_crop1ds2 18 $s $S --pred-iou 0.50 --stability 0.80 --crop-downscale 2
done
for s in myanmar okara suphanburi; do
  bash local_run/msam_tests.sh $O s2_c4_mthr-1 18 $s $S --pred-iou 0.50 --stability 0.80 --mask-threshold -1.0
  bash local_run/msam_tests.sh $O s2_c4_nms050 18 $s $S --pred-iou 0.50 --stability 0.80 --mask-threshold -1.0 --nms 0.5
done
declare -A DD=([pk]=sample_pk [mapco]=mapco_part [okara]=okara [suphanburi]=suphanburi)
da() { S=$1; img=$2; shift 2; [ -f candidates/da_sites/$S/final_clean.gpkg ] && return
  t0=$(date +%s.%N); nice -n 10 .venv/bin/python -W ignore local_run/da_run_site.py $S $img "$@" > /dev/null 2>&1
  echo "$(date +%s.%N) - $t0" | bc > candidates/da_sites/$S/wall_s.txt; echo "DA $S wall $(cat candidates/da_sites/$S/wall_s.txt)"; }
for p in mapco okara suphanburi; do for c in 0.08 0.15 0.20; do da ${p}_z18_conf${c/./} data/${DD[$p]}/basemap_z18.tif --conf $c; done; done
da suphanburi_z18_img512 data/suphanburi/basemap_z18.tif --pred imgsz=512
da mapco_z18_img480 data/mapco_part/basemap_z18.tif --pred imgsz=480
echo GAPS DONE
