#!/bin/bash
# Round 4 (2026-12-14): MobileSAM best setting n5 at zoom 17 and 19 on the four areas.
cd "$(dirname "$0")/.." || exit 1
O=/mnt/d/syed_ahmad/delineation_handover/MobileSAM_TESTS_2026-12-14
B="--model mobilesam --points-batch 64 --grow-m 1.5 --min-m2 81 --tile 1024 --overlap 128 --points 32 --pred-iou 0.40 --stability 0.75 --nms 0.5 --crop-downscale 2"
for z in 17 19; do for s in punjab myanmar okara suphanburi; do bash local_run/msam_tests.sh $O n5_p32_crop1_ds2_iou040_nms050 $z $s $B; done; done
echo ROUND4 DONE
