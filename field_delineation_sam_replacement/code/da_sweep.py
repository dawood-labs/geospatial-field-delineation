#!/home/da638081/work_dir/field_delineation/.venv/bin/python
"""
Parameter sweep for Delineate Anything v2 on the Punjab sample site.

For every variant: write a config, run the model (memory-capped, low priority, one at a
time), then score its polygons against the user's hand-drawn fields (fields-sample.gpkg)
and render an overlay PNG for visual judgement.

Score per variant, over the 16 reference fields:
  mean_iou   mean of each reference field's best IoU with any model polygon
  n50 / n70  how many reference fields have a match with IoU >= 0.5 / 0.7
  n_in_block how many model polygons lie mostly inside the reference block
             (16 would be ideal: fewer = fields merged, more = fields split)

Usage: da_sweep.py [variant_name ...]     (no names = all variants)
Results: candidates/da_sweep/results.csv, overlays in viz/sweep_<variant>_overview.png
"""
import csv, json, subprocess, sys, time, warnings
from pathlib import Path

import yaml

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent      # the folder that holds local_run/, data/, candidates/
DA = ROOT / "candidates" / "Delineate-Anything"
SW = ROOT / "candidates" / "da_sweep"
WEIGHTS = str(ROOT / "candidates" / "weights" / "DelineateAnythingv2.pt")
PY = str(ROOT / ".venv" / "bin" / "python")
SITE = "sample_pk"
BASEMAPS = {"z19": ROOT / "data" / "sample_pk" / "basemap_z19.tif",
            "z20": ROOT / "data" / "sample_pk" / "basemap_z20.tif",
            "z18": ROOT / "data" / "sample_pk" / "basemap_z18.tif",
            "z17": ROOT / "data" / "sample_pk" / "basemap_z17.tif"}
VIEW_SCALE = {"z20": "0.5", "z19": "1.0", "z18": "2.0", "z17": "3.0"}   # overlay PNG scale per zoom

# name -> overrides. conf = minimal_confidence, sr = super_resolution, zoom = basemap zoom,
# eps = simplification epsilon_scale, dc = delineation_config overrides.
VARIANTS = {
    "base_c015_sr1":  {},
    "c005_sr1":       {"conf": 0.05},
    "c030_sr1":       {"conf": 0.30},
    "c050_sr1":       {"conf": 0.50},
    "c015_sr2":       {"sr": 2},
    "c030_sr2":       {"sr": 2, "conf": 0.30},
    "c005_sr2":       {"sr": 2, "conf": 0.05},
    "z20_c015_sr1":   {"zoom": "z20"},
    "z20_c030_sr1":   {"zoom": "z20", "conf": 0.30},
    # user: zoom 17/18 suits Pakistan (18/19 Thailand)
    "z18_c015_sr1":   {"zoom": "z18"},
    "z18_c030_sr1":   {"zoom": "z18", "conf": 0.30},
    "z18_c015_sr2":   {"zoom": "z18", "sr": 2},
    "z18_c030_sr2":   {"zoom": "z18", "sr": 2, "conf": 0.30},
    "z17_c015_sr1":   {"zoom": "z17"},
    "z17_c015_sr2":   {"zoom": "z17", "sr": 2},
    "z17_c030_sr2":   {"zoom": "z17", "sr": 2, "conf": 0.30},
    "z17_c015_sr4":   {"zoom": "z17", "sr": 4},
}


def make_config(name: str, v: dict) -> Path:
    d = SW / name
    (d / "images" / SITE).mkdir(parents=True, exist_ok=True)
    link = d / "images" / SITE / "basemap.tif"
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(BASEMAPS[v.get("zoom", "z19")])
    conf = yaml.safe_load((DA / "conf_sample.yaml").read_text())
    conf["model"] = [WEIGHTS]
    conf["data_loader"]["bands"] = [1, 2, 3]            # our basemap is RGB in band order
    conf["super_resolution"] = v.get("sr")              # None = auto (1 below 4 m)
    p = conf["passes"][0]
    p["model_args"][0]["name"] = WEIGHTS
    p["model_args"][0]["minimal_confidence"] = v.get("conf", 0.15)
    p["delineation_config"].update(v.get("dc", {}))
    if "eps" in v:
        conf["simplification_args"]["epsilon_scale"] = v["eps"]
    (d / "conf.yaml").write_text(yaml.safe_dump(conf, sort_keys=False))
    batch = {"base_config": str(d / "conf.yaml"), "data_root": str(d / "images"),
             "output_root": str(d / "out"), "temp_root": str(d / "temp"), "keep_temp": False,
             "mask_root": str(d / "masks"), "include": [SITE], "exclude": None, "override": None}
    (d / "batch.yaml").write_text(yaml.safe_dump(batch, sort_keys=False))
    return d


def run(d: Path) -> float:
    cmd = ["systemd-run", "--user", "--scope", "--quiet", "-p", "MemoryHigh=4G", "-p", "MemoryMax=5G",
           "nice", "-n", "10", PY, "delineate.py", "-b", str(d / "batch.yaml")]
    t0 = time.perf_counter()
    with (d / "run.log").open("w") as fh:
        rc = subprocess.run(cmd, cwd=DA, stdout=fh, stderr=subprocess.STDOUT).returncode
    if rc != 0:
        raise RuntimeError(f"{d.name} failed, see {d / 'run.log'}")
    return time.perf_counter() - t0


def score(gpkg: Path) -> dict:
    import geopandas as gpd
    ref = gpd.read_file(ROOT / "fields-sample.gpkg").to_crs(3857)
    out = gpd.read_file(gpkg).to_crs(3857)
    block = ref.geometry.union_all()
    best = []
    for g in ref.geometry:
        cand = out.geometry[out.intersects(g)]
        best.append(max((g.intersection(c).area / g.union(c).area for c in cand), default=0.0))
    inside = out[out.geometry.intersection(block).area / out.geometry.area > 0.5]
    return {"mean_iou": round(sum(best) / len(best), 3), "n50": sum(b >= 0.5 for b in best),
            "n70": sum(b >= 0.7 for b in best), "n_in_block": len(inside), "n_total": len(out),
            "per_field": [round(b, 2) for b in best]}


def main() -> None:
    names = sys.argv[1:] or list(VARIANTS)
    SW.mkdir(parents=True, exist_ok=True)
    rows = []
    for name in names:
        v = VARIANTS[name]
        if not BASEMAPS[v.get("zoom", "z19")].exists():
            print(f"{name}: basemap {v.get('zoom')} missing, skipped", flush=True)
            continue
        d = make_config(name, v)
        dt = run(d)
        gpkg = d / "out" / f"{SITE}.gpkg"
        s = score(gpkg)
        subprocess.run([PY, str(ROOT / "local_run" / "render_overlay.py"), str(BASEMAPS[v.get("zoom", "z19")]),
                        str(gpkg), str(ROOT / "viz" / f"sweep_{name}"), "--scale", VIEW_SCALE[v.get("zoom", "z19")]],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        row = {"variant": name, **{k: s[k] for k in ("mean_iou", "n50", "n70", "n_in_block", "n_total")},
               "wall_s": round(dt, 1), "per_field": json.dumps(s["per_field"])}
        rows.append(row)
        print({k: row[k] for k in row if k != "per_field"}, flush=True)
    res = SW / "results.csv"
    old = list(csv.DictReader(res.open())) if res.exists() else []
    keep = [r for r in old if r["variant"] not in {x["variant"] for x in rows}]
    with res.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else list(old[0]))
        w.writeheader(); w.writerows(keep + rows)


if __name__ == "__main__":
    main()
