#!/usr/bin/env python
"""Print results.tsv of the SAM 2.1 threshold tests as a table. Usage: sam2_tests_table.py <out_dir> [site]"""
import csv, json, sys
rows = list(csv.DictReader(open(sys.argv[1] + "/results.tsv"), delimiter="\t"))
site = sys.argv[2] if len(sys.argv) > 2 else None
print(f"{'test':22s} {'site':10s} {'pol':>5s} {'refIoU':>6s} {'n50':>3s} {'samOnDA':>7s} {'daOnSam':>7s} {'F':>5s} {'junk':>5s} {'junkAc':>6s} {'med':>6s} {'sec':>5s} {'ram':>5s}")
for r in rows:
    if site and r["site"] != site: continue
    R = json.loads(r["run"]); E = json.loads(r["eval"])
    iou = f"{E['ref_mean_iou']:6.3f}" if "ref_mean_iou" in E else "     -"; n50 = f"{E['ref_n50']:3d}" if "ref_n50" in E else "  -"
    print(f"{r['test']:22s} {r['site']:10s} {R['polygons']:5d} {iou} {n50} {E['sam_on_da']:7.3f} {E['da_on_sam']:7.3f} {E['f_score']:5.3f} {E['junk_n']:5d} {E['junk_acres']:6.1f} {E['median_acres']:6.3f} {R['seconds']:5.0f} {r['peak_ram_mb']:>5s}")
