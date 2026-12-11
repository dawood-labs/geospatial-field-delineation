#!/bin/bash
# One-time setup on a new machine (Linux or WSL2, NVIDIA GPU, Python 3.12).
# Run from the unzipped handover folder:   bash local_run/setup_env.sh
#
# What it does, in order (each step is skipped if already done):
#   1. Python virtual environment in .venv with the exact package versions used on 2026-11-11
#   2. Candidate model code (Delineate Anything, public, AGPL-3.0) pinned to the tested commit
#   3. Candidate model weights (125 MB, public)
#   4. The two company repos (need your GitHub access to Farmdar-Dev) - only for the SAM pipeline
#   5. SAM ViT-H checkpoint (2.4 GB) - only if you pass --with-sam
#   6. SAM 2.1 tiny package + checkpoint (150 MB) - only if you pass --with-sam2 (added 2026-12-09)
#   7. MobileSAM package + timm + checkpoint (41 MB) - only if you pass --with-mobilesam (added 2026-12-11)
#   The local changes to the Delineate Anything repo are applied from local_run/patches/ (added 2026-12-09).
#
# It is deliberately gentle: one download at a time. On a laptop the first run of this
# script made Windows hang when two heavy jobs ran together.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OPT="${1:-}"   # --with-sam / --with-sam2 / --with-mobilesam (kept here: the repo loop below overwrites $1 with set --; fixed 2026-12-09)
cd "$ROOT"

if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q --upgrade pip
fi
.venv/bin/pip install --progress-bar off \
  torch==2.15.0 torchvision==0.29.2 segment-geospatial==1.4.2 segment-anything-py==1.0.1 \
  rasterio==1.5.2 geopandas==1.2.0 fiona==1.10.1 pyogrio==0.13.0 shapely==2.2.0 pyproj==3.8.0 \
  scipy==1.18.1 scikit-image==0.26.0 opencv-python-headless==5.0.0.93 numpy==2.5.4 pandas==3.1.1 \
  boto3==1.44.0 papermill==2.7.0 ipykernel==7.4.0 PyYAML==6.0.3 requests==2.34.2 pillow==13.0.0 \
  ultralytics==8.4.210 numba==0.68.1 tqdm pytest
# GDAL Python bindings: no official wheel, this index ships prebuilt ones (used version 3.13.3).
.venv/bin/pip install --progress-bar off --only-binary :all: gdal \
  -f https://girder.github.io/large_image_wheels

mkdir -p candidates/weights models
if [ ! -d candidates/Delineate-Anything/.git ]; then
  git clone -q https://github.com/Lavreniuk/Delineate-Anything.git candidates/Delineate-Anything
  git -C candidates/Delineate-Anything checkout -q 653e261c856356b9614cd15e964cf437bf8b846e
fi
# Our local changes to the repo (config pass-through, giant-filter key, DA_DUMP_DIR raster dump, LIGHT TILE).
# Kept as a patch in local_run/ so they reach S3 (the repo folder itself is not synced; they were lost once, 2026-12).
if ! grep -q "LOCAL CHANGE" candidates/Delineate-Anything/methods/main/PolygonizationWorker.py; then
  git -C candidates/Delineate-Anything apply "$ROOT/local_run/patches/delineate_anything_local_changes.patch"
fi
if [ ! -s candidates/weights/DelineateAnythingv2.pt ]; then
  curl -fsSL -o candidates/weights/DelineateAnythingv2.pt \
    "https://huggingface.co/MykolaL/DelineateAnything/resolve/main/DelineateAnythingv2.pt?download=true"
fi

for repo in "field-delineation-poc main" "standard-libraries develop"; do
  set -- $repo
  if [ ! -d "$1/.git" ]; then
    git clone -q --branch "$2" "git@github.com:Farmdar-Dev/$1.git" || \
      echo "WARN: could not clone $1 (needs GitHub access to Farmdar-Dev). Only the SAM pipeline needs it."
  fi
done

if [ "$OPT" = "--with-sam" ] && [ ! -s models/sam_vit_h_4b8939.pth ]; then
  curl -fL --retry 3 -C - -o models/sam_vit_h_4b8939.pth \
    https://dl.fbaipublicfiles.com/segment_anything/sam_vit_h_4b8939.pth
fi

# SAM 2.1 tiny (second candidate, 2026-12-07): package + 150 MB checkpoint, only with --with-sam2
if [ "$OPT" = "--with-sam2" ]; then
  .venv/bin/python -c "import sam2" 2>/dev/null || SAM2_BUILD_CUDA=0 .venv/bin/pip install --progress-bar off "git+https://github.com/facebookresearch/sam2.git"
  [ -s candidates/weights/sam2.1_hiera_tiny.pt ] || curl -fL --retry 3 -o candidates/weights/sam2.1_hiera_tiny.pt \
    https://dl.fbaipublicfiles.com/segment_anything_2/092824/sam2.1_hiera_tiny.pt
fi

# MobileSAM (third candidate, 2026-12-11): pinned commit; torch/numpy/opencv held at the installed versions
if [ "$OPT" = "--with-mobilesam" ]; then
  MS=f706ad9c4eb7f219c00d9050e46328518ffb65d2; PINS=$(mktemp)
  .venv/bin/pip freeze | grep -i -E "^(torch|torchvision|numpy|opencv-python|opencv-python-headless)==" > "$PINS"
  .venv/bin/python -c "import mobile_sam, timm" 2>/dev/null || .venv/bin/pip install --progress-bar off -c "$PINS" timm "git+https://github.com/ChaoningZhang/MobileSAM.git@$MS"
  rm -f "$PINS"
  [ -s candidates/weights/mobile_sam.pt ] || curl -fL --retry 3 -o candidates/weights/mobile_sam.pt \
    "https://github.com/ChaoningZhang/MobileSAM/raw/$MS/weights/mobile_sam.pt"
  echo "6dbb90523a35330fedd7f1d3dfc66f995213d81b29a5ca8108dbcdd4e37d6c2f  candidates/weights/mobile_sam.pt" | sha256sum -c -
fi

.venv/bin/python -c "import torch; print('torch', torch.__version__, 'GPU:', torch.cuda.is_available())"
echo "Setup done. Next: .venv/bin/python local_run/da_run_site.py pk_z18 data/sample_pk/basemap_z18.tif"
