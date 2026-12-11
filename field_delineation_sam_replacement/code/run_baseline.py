#!/usr/bin/env python
"""
Local stand-in for the Airflow DAG `field_delineation_samgeo_updated`, for ONE AOI part.

What it does (same order as the DAG, same default parameters):
  1. copies the part's aoi_part_bounds.gpkg into the test run folder on S3
  2. runs 02_samgeo_segmentation_v2_updated.ipynb  (SAM, GPU)
  3. runs 03_samgeo_postprocess_v9.ipynb           (vectorise + merge, CPU)
and records the wall-clock time of every step in <run_dir>/timings.json.

The notebooks are executed UNMODIFIED except for one harness-only detail: the last
cell writes the Airflow XCom file to /airflow/xcom/return.json, which does not exist
on a laptop. A temporary copy of each notebook gets that path pointed at the run
folder. Nothing inside the repo clone is edited.

The basemap is read straight from a finished production run (read-only), so the
input is byte-identical to what production saw. All writes go under
s3://<bucket>/<TEST_PREFIX>/<run_tag>/ and nowhere else.

Usage:
  AWS_PROFILE=farmdar python run_baseline.py --run-tag run-local-baseline-01 [--steps 02,03]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent              # ~/work_dir/field_delineation
REPO = ROOT / "field-delineation-poc"
CKPT = ROOT / "models" / "sam_vit_h_4b8939.pth"
REF = ROOT / "data" / "prod_reference"

BUCKET = "<production-bucket>"
TEST_PREFIX = "Field_Delineation_Directory/_claude_local_baseline"
REGION = "ap-southeast-1"

# The production part this baseline reproduces (smallest part of that run: 6 SAM tiles).
PART_NAME = "MAPCO-Myanmar-AOI-160_001_delineation_r001_c002"
CHUNK_ID = "r001_c002"
BASEMAP_S3_URI = (
    f"s3://{BUCKET}/Field_Delineation_Directory/MAPCO-Myanmar-AOI-160/aois_dedup/"
    "MAPCO-Myanmar-AOI-160_001/MAPCO-Myanmar-AOI-160_001_delineation/_basemap_cache/"
    f"sam_input/tiles/{PART_NAME}/z19_y237354-237375_x400250-400258/mosaic.tif"
)

# DAG defaults (field_delineation_samgeo_updated PARAMS), kept in one place.
SAM_EXTRA_TAGS = {
    "model": {"family": "sam"},
    "sam": {
        "mode": "auto",
        "defaults": {
            "points_per_batch": 16,
            "pred_iou_thresh": 0.4,
            "stability_score_thresh": 0.85,
            "crop_n_layers": 0,
            "box_nms_thresh": 0.80,
        },
    },
}
TILE_SIZE = 2048
HALO_PX = 64

# Parameters the production batch run-20260914T135933Z-9a55d8a7 actually used
# (from its _batch/<tag>/batch_manifest.json). They differ a lot from the DAG defaults.
PRESETS = {
    "dag-defaults": {},
    "mapco-prod": {
        "sam_defaults": {"stability_score_thresh": 0.75, "crop_n_layers": 1, "box_nms_thresh": 0.85},
        "SMOOTHING_ITERATIONS": 5,
        "MERGE_PARAMS": {"START_THRESHOLD_ACRES": 0.01, "STEP": 0.005},
        "FILTER_PARAMS": {"MIN_AREA_ACRES": 0.01},
        "PART_MERGE_PARAMS": {"START_THRESHOLD_ACRES": 0.005, "STEP": 0.005, "FINAL_REMOVE_THRESHOLD": 0.005},
        "PART_FILTER_PARAMS": {"MIN_AREA_ACRES": 0.01},
        "DO_MORPHOLOGY": True,
    },
}


def apply_preset(params: dict, preset: str) -> dict:
    """Overlay a preset on DAG-default params (nested dicts are merged, not replaced)."""
    for k, v in PRESETS[preset].items():
        if k == "sam_defaults":
            if "SAM_EXTRA_TAGS" in params:
                params["SAM_EXTRA_TAGS"] = json.loads(json.dumps(params["SAM_EXTRA_TAGS"]))
                params["SAM_EXTRA_TAGS"]["sam"]["defaults"].update(v)
        elif k in params:
            params[k] = {**params[k], **v} if isinstance(v, dict) else v
    return params


def seg_params(run_tag: str, run_dir: Path) -> dict:
    """Same keys as the DAG task build_all_segmentation_params."""
    return {
        "AWS_REGION": REGION,
        "LOCAL_SAM_DIR": str(run_dir / "sam_work"),
        "SAM_CHECKPOINT_PATH": str(CKPT),          # image has it at /opt/models/sam/
        "RUN_TAG": run_tag,
        "AOI_PART_NAME": PART_NAME,
        "CHUNK_ID": CHUNK_ID,
        "BASEMAP_S3_URI": BASEMAP_S3_URI,
        "SEGMENTED_S3_URI": f"s3://{BUCKET}/{TEST_PREFIX}/{run_tag}/{PART_NAME}",
        "TILE_SIZE": TILE_SIZE,
        "ALLOW_EDGE_TILES": True,
        "MIN_TILE_SIDE": 64,
        "MIN_VALID_FRACTION": 0.01,
        "SAM_MOSAIC_HALO_PX": HALO_PX,
        "SAM_BATCH_MODE": False,
        "SAM_BATCH_PARTS_PER_SIDE": None,
        "SAM_EXTRA_TAGS": SAM_EXTRA_TAGS,
        "APPLY_KERNEL_SMOOTHING": True,
        "SMOOTHING_KERNEL_SIZE": 5,
        "SMOOTHING_ITERATIONS": 3,
    }


def postprocess_params(run_tag: str, run_dir: Path, workers: int) -> dict:
    """Same keys as the DAG task build_postprocess_script_params."""
    run_root = f"s3://{BUCKET}/{TEST_PREFIX}/{run_tag}"
    part_root = f"{run_root}/{PART_NAME}"
    return {
        "AWS_REGION": REGION,
        "LOCAL_POSTPROC_DIR": str(run_dir / "postproc_work"),
        "SAM_RUN_ROOT_S3": run_root,
        "SAM_RUN_BUCKET": BUCKET,
        "SAM_RUN_PREFIX": f"{TEST_PREFIX}/{run_tag}",
        "TILE_ID": PART_NAME,
        "TILE_SIZE": TILE_SIZE,
        "SAM_MOSAIC_HALO_PX": HALO_PX,
        "BOUNDARY_DILATE_PX": 0,
        "CC_CONNECTIVITY": 2,
        "AOI_PART_NAME": PART_NAME,
        "CHUNK_ID": CHUNK_ID,
        "PART_ROOT_S3": part_root,
        "MERGE_PARAMS": {
            "START_THRESHOLD_ACRES": 0.50, "STEP": 0.05,
            "FINAL_REMOVE_THRESHOLD": None, "SERIAL_FALLBACK_LIMIT": 5000,
        },
        "FILTER_PARAMS": {"MIN_AREA_ACRES": 0.01},
        "DO_MORPHOLOGY": False,
        "MORPHOLOGY_PARAMS": {
            "BRIDGE_WIDTH_M": 15.0, "MIN_RECOVERED_AREA_ACRES": 0.15, "MAX_WORKERS_MORPH": 0,
        },
        "PART_MERGE_PARAMS": {
            "START_THRESHOLD_ACRES": 0.50, "STEP": 0.05,
            "FINAL_REMOVE_THRESHOLD": 0.05, "SERIAL_FALLBACK_LIMIT": 5000,
        },
        "DO_PART_FILTER": False,
        "PART_FILTER_PARAMS": {"MIN_AREA_ACRES": 0.05},
        "INTER_TILE_WORKERS": workers,
        "INTRA_TILE_WORKERS": workers,
        "AOI_PART_BOUNDS_S3": f"{part_root}/aoi_part_bounds.gpkg",
        "TARGET_CRS": None,
        "OUTPUT_BASENAME": "MAPCO-Myanmar-AOI-160_001",
        "SKIP_IF_OUTPUT_EXISTS": False,
        "PK_UTC_OFFSET_HOURS": 5,
    }


def run_notebook(name: str, params: dict, run_dir: Path) -> float:
    """Execute a notebook with papermill from inside the repo; return seconds."""
    src = json.loads((REPO / name).read_text())
    xcom = str(run_dir / f"xcom_{Path(name).stem}.json")
    for cell in src["cells"]:
        cell["source"] = [
            line.replace("/airflow/xcom/return.json", xcom) for line in cell["source"]
        ]
    tmp_in = run_dir / f"_in_{name}"
    tmp_in.write_text(json.dumps(src))
    out_nb = run_dir / f"out_{name}"
    params_file = run_dir / f"params_{Path(name).stem}.json"
    params_file.write_text(json.dumps(params, indent=2))

    cmd = [
        sys.executable, "-m", "papermill", str(tmp_in), str(out_nb),
        "-f", str(params_file), "--cwd", str(REPO), "-k", "python3",
        "--log-output", "--no-progress-bar",
    ]
    env = dict(os.environ, PYTHONPATH=str(REPO), AWS_REGION=REGION, AWS_DEFAULT_REGION=REGION)
    log = run_dir / f"log_{Path(name).stem}.txt"
    t0 = time.perf_counter()
    with log.open("w") as fh:
        rc = subprocess.run(cmd, env=env, stdout=fh, stderr=subprocess.STDOUT).returncode
    dt = time.perf_counter() - t0
    tmp_in.unlink(missing_ok=True)
    if rc != 0:
        raise SystemExit(f"{name} FAILED (exit {rc}) after {dt:.0f}s - see {log}")
    return dt


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-tag", required=True)
    ap.add_argument("--steps", default="02,03")
    ap.add_argument("--workers", type=int, default=0, help="nb03 workers, 0 = all CPUs (DAG default)")
    ap.add_argument("--preset", default="dag-defaults", choices=sorted(PRESETS))
    args = ap.parse_args()
    steps = set(args.steps.split(","))

    run_dir = ROOT / "runs" / args.run_tag
    run_dir.mkdir(parents=True, exist_ok=True)
    timings_file = run_dir / "timings.json"
    timings = json.loads(timings_file.read_text()) if timings_file.exists() else {}

    import boto3
    s3 = boto3.client("s3", region_name=REGION)
    key = f"{TEST_PREFIX}/{args.run_tag}/{PART_NAME}/aoi_part_bounds.gpkg"
    s3.upload_file(str(REF / "part" / "aoi_part_bounds.gpkg"), BUCKET, key)
    print(f"[setup] part bounds -> s3://{BUCKET}/{key}", flush=True)

    if "02" in steps:
        if not CKPT.exists():
            raise SystemExit(f"SAM checkpoint missing: {CKPT}")
        dt = run_notebook("02_samgeo_segmentation_v2_updated.ipynb", apply_preset(seg_params(args.run_tag, run_dir), args.preset), run_dir)
        timings["nb02_wall_s"] = round(dt, 1)
        print(f"[nb02] {dt:.0f}s", flush=True)
        timings_file.write_text(json.dumps(timings, indent=2))
    if "03" in steps:
        dt = run_notebook("03_samgeo_postprocess_v9.ipynb", apply_preset(postprocess_params(args.run_tag, run_dir, args.workers), args.preset), run_dir)
        timings["nb03_wall_s"] = round(dt, 1)
        print(f"[nb03] {dt:.0f}s", flush=True)
        timings_file.write_text(json.dumps(timings, indent=2))
    print(json.dumps(timings, indent=2))


if __name__ == "__main__":
    main()
