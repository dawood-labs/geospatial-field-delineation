#!/bin/bash
# MobileSAM round 2 (2026-12-14): combinations of round-1 winners + bigger tiles + crop downscale, z18, Punjab + Myanmar.
cd "$(dirname "$0")/.." || exit 1
while pgrep -f da_zooms.sh >/dev/null; do sleep 20; done
O=/mnt/d/syed_ahmad/delineation_handover/MobileSAM_TESTS_2026-12-14
B="--model mobilesam --points-batch 64 --grow-m 1.5 --min-m2 81"
T1="--tile 1024 --overlap 128"; T2="--tile 1536 --overlap 256"
run() { name=$1; shift; for s in punjab myanmar; do bash local_run/msam_tests.sh $O $name 18 $s $B "$@"; done; }
run n1_iou040_st075_nms050          $T1 --points 32 --pred-iou 0.40 --stability 0.75 --nms 0.5
run n2_iou040_st075_nms050_mthr-1   $T1 --points 32 --pred-iou 0.40 --stability 0.75 --nms 0.5 --mask-threshold -1.0
run n3_t1536_p32                    $T2 --points 32 --pred-iou 0.50 --stability 0.80
run n4_t1536_p32_iou040_nms050      $T2 --points 32 --pred-iou 0.40 --stability 0.75 --nms 0.5
run n5_p32_crop1_ds2_iou040_nms050  $T1 --points 32 --pred-iou 0.40 --stability 0.75 --nms 0.5 --crop-downscale 2
run n6_p24_crop1_iou040_nms050      $T1 --points 24 --pred-iou 0.40 --stability 0.75 --nms 0.5
run n7_t1536_p32_crop0_iou040_nms050 $T2 --points 32 --pred-iou 0.40 --stability 0.75 --nms 0.5 --crop-layers 0
run n8_t2048_p32_crop0_iou040_nms050 --tile 2048 --overlap 256 --points 32 --pred-iou 0.40 --stability 0.75 --nms 0.5 --crop-layers 0
echo ROUND2 DONE
