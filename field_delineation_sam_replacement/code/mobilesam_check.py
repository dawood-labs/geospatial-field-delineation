#!/usr/bin/env python
# MobileSAM check (2026-12-11): load on GPU, automatic masks on one 1024 px Punjab z18 tile, time + GPU memory.
# Usage (from field_delineation_handover/): .venv/bin/python -W ignore local_run/mobilesam_check.py fp16
import torch
import time, torch, rasterio, numpy as np
import sys; DT={"bf16":torch.bfloat16,"fp16":torch.float16}[sys.argv[1]]
from mobile_sam import sam_model_registry, SamAutomaticMaskGenerator
t=time.perf_counter(); m=sam_model_registry["vit_t"](checkpoint="candidates/weights/mobile_sam.pt").to("cuda").eval(); print("load s", round(time.perf_counter()-t,2))
print("params M", round(sum(p.numel() for p in m.parameters())/1e6,1), "encoder M", round(sum(p.numel() for p in m.image_encoder.parameters())/1e6,1))
with rasterio.open("data/sample_pk/basemap_z18.tif") as d: img=d.read([1,2,3])[:, :1024, :1024].transpose(1,2,0).copy()
g=SamAutomaticMaskGenerator(m, points_per_side=32, points_per_batch=64, pred_iou_thresh=0.5, stability_score_thresh=0.8, crop_n_layers=0)
torch.cuda.reset_peak_memory_stats()
for i in range(2):
    torch.cuda.synchronize(); t=time.perf_counter()
    with torch.autocast("cuda", dtype=DT): r=g.generate(img)
    torch.cuda.synchronize(); print(f"run{i} 1024px tile: {len(r)} masks, {time.perf_counter()-t:.2f} s")
print("GPU peak MB", round(torch.cuda.max_memory_allocated()/1e6))
