#!/bin/bash
# MobileSAM round 1 (2026-12-14): settings screening at zoom 18 on Punjab + Myanmar, one run at a time.
cd "$(dirname "$0")/.." || exit 1
O=/mnt/d/syed_ahmad/delineation_handover/MobileSAM_TESTS_2026-12-14
B="--model mobilesam --tile 1024 --overlap 128 --points-batch 64 --grow-m 1.5 --min-m2 81"
run() { name=$1; shift; for s in punjab myanmar; do bash local_run/msam_tests.sh $O $name 18 $s $B "$@"; done; }
run m1_p32_crop1      --points 32 --pred-iou 0.50 --stability 0.80
run m2_p32_crop0      --points 32 --pred-iou 0.50 --stability 0.80 --crop-layers 0
run m3_p24_crop1      --points 24 --pred-iou 0.50 --stability 0.80
run m4_p16_crop1      --points 16 --pred-iou 0.50 --stability 0.80
run m5_iou060_st085   --points 32 --pred-iou 0.60 --stability 0.85
run m6_iou070         --points 32 --pred-iou 0.70 --stability 0.80
run m7_st090          --points 32 --pred-iou 0.50 --stability 0.90
run m8_iou040_st075   --points 32 --pred-iou 0.40 --stability 0.75
run m9_mthr-1         --points 32 --pred-iou 0.50 --stability 0.80 --mask-threshold -1.0
run m10_mthr+1        --points 32 --pred-iou 0.50 --stability 0.80 --mask-threshold 1.0
run m11_nms050        --points 32 --pred-iou 0.50 --stability 0.80 --nms 0.5
run m12_p24_crop0     --points 24 --pred-iou 0.50 --stability 0.80 --crop-layers 0
echo ROUND1 DONE
