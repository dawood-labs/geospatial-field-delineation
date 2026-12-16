#!/usr/bin/env python
"""
Collect the best run per area per model (2026-12-14) into one folder: <out>/<area>/<model>/ with the per-step files,
STEP08 raw-from-raster and STEP12 final GeoPackages (EPSG:4326) and the times. z18 only (z19 dropped 2026-12-16: rare, too much processing). Nothing is re-run: every best setting
was already run in a test; this only copies (DA v2 files are rewritten to 4326 with to_4326.py).
Also writes <out>/SUMMARY_best_per_area.tsv.
Usage: assemble_best_per_area.py <out_folder>
NOTE 2026-12-16: the source test folders were deleted from D: after upload; they are in S3 under live/<owner>/sam2_results/.
"""
import sys, json, shutil, subprocess
from pathlib import Path
import pyogrio
ROOT = Path(__file__).resolve().parent.parent; OUT = Path(sys.argv[1]); PY = sys.executable
D = Path("/mnt/d/syed_ahmad/delineation_handover")
T = D / "BEST_PER_AREA_3MODELS_2026-12-14" / "tests"; MS = D / "MobileSAM_TESTS_2026-12-14"
DA = {"punjab": "pk", "myanmar": "mapco", "okara": "okara", "suphanburi": "suphanburi"}
# area -> (model folder, source run folder, setting name, zoom)
BEST = {
 "punjab": [("SAM2.1-tiny", D / "SAM2.1_tiny_z18_FINAL_per-step_2026-12-11/punjab", "z18 final: p32 tile1024/128 iou0.5 st0.8 nms0.7 crop1", 18),
            ("MobileSAM", MS / "n1_iou040_st075_nms050/z18/punjab", "n1: p32 crop1 ds1 iou0.4 st0.75 nms0.5", 18)],
 "myanmar": [("SAM2.1-tiny", T / "s2_c4_mthr-1/z18/myanmar", "c4: p32 iou0.5 st0.8 nms0.7 crop1 mask_threshold -1", 18),
             ("MobileSAM", MS / "n6_p24_crop1_iou040_nms050/z18/myanmar", "n6: p24 crop1 ds1 iou0.4 st0.75 nms0.5", 18)],
 "okara": [("SAM2.1-tiny", T / "s2_iou040_st075_nms050/z18/okara", "p32 iou0.4 st0.75 nms0.5 crop1", 18),
           ("MobileSAM", T / "ms_n4_t1536/z18/okara", "n4: n5 + tile1536", 18)],
 "suphanburi": [("SAM2.1-tiny", T / "s2_iou040_st075_nms050/z18/suphanburi", "p32 iou0.4 st0.75 nms0.5 crop1", 18),
                ("MobileSAM", MS / "n5_p32_crop1_ds2_iou040_nms050/z18/suphanburi", "n5: p32 crop1 ds2 iou0.4 st0.75 nms0.5", 18)],
}
def stats(f):
    import geopandas as gpd
    g = gpd.read_file(f); a = g["acres"].sum() if "acres" in g else (g.to_crs(g.estimate_utm_crs()).area / 4046.8564).sum()
    return len(g), round(float(a), 1)
rows = [("area", "model", "zoom", "setting", "wall_s", "fields_raw", "fields_final", "acres_final", "folder")]
for area, runs in BEST.items():
    for model, src, setting, z in runs:
        dst = OUT / area / model
        if dst.exists(): shutil.rmtree(dst)
        shutil.copytree(src, dst)
        r = json.load(open(dst / "pipeline_times.json"))
        f8 = next(dst.glob("*STEP08_RAW*.gpkg")); f12 = next(dst.glob("*STEP12_FINAL*.gpkg"))
        n12, ac = stats(f12)
        rows.append((area, model, z, setting, r["wall_s"], pyogrio.read_info(f8)["features"], n12, ac, f"{area}/{model}"))
    # DA v2: default conf 0.12 imgsz 416 z18 (final3); time from the 12-14 re-time run
    p = DA[area]; src = ROOT / "candidates/da_sites" / f"{p}_z18_final3"; dst = OUT / area / "DAv2"
    if dst.exists(): shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for f in ["conf.yaml", "batch.yaml", "info.json", "run.log", "dropped.gpkg", "filtered.gpkg", "final.gpkg"]:
        shutil.copy2(src / f, dst / f"step_{f}" if f.endswith(".gpkg") else dst / f)
    s8 = dst / f"{area}_DAv2_z18_STEP08_RAW_direct-from-raster_EPSG4326.gpkg"
    s12 = dst / f"{area}_DAv2_z18_STEP12_FINAL_after-filter-corners-completion-clean_EPSG4326.gpkg"
    subprocess.run([PY, ROOT / "local_run/to_4326.py", src / "raw.gpkg", s8], check=True)
    subprocess.run([PY, ROOT / "local_run/to_4326.py", src / "final_clean.gpkg", s12], check=True)
    w = float((ROOT / "candidates/da_sites" / f"{p}_z18_time1214/wall_s.txt").read_text().split()[0])
    (dst / "wall_s.txt").write_text(f"{w:.1f}\n")
    n12, ac = stats(s12)
    rows.append((area, "DAv2", 18, "default: conf0.12 imgsz416 + junk filter, corners, completion, clean", round(w, 1),
                 pyogrio.read_info(s8)["features"], n12, ac, f"{area}/DAv2"))
    print(area, "ok")
(OUT / "SUMMARY_best_per_area.tsv").write_text("\n".join("\t".join(map(str, r)) for r in rows) + "\n")
print(open(OUT / "SUMMARY_best_per_area.tsv").read())
