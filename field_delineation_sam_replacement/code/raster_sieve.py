"""
Raster sieve on the model's own instance raster (rules set by the person running the work, 2026-11-19).

Input: an instance raster (0/1 = no field, n >= 2 = one number per field), e.g. 02b_MODEL-OWN-RAW-MASK_instance-ids.tif.
  0. pieces  - a field number covering several separate pieces keeps its largest piece; the others get new numbers
               and go through the rules below like any field (so every field ends up as ONE piece).
  1. holes   - a patch of empty ground surrounded by ONE field only and smaller than --acres is filled with that
               field's number. Decided on the ORIGINAL raster, before any merge, so empty ground BETWEEN two or
               more fields (usually trees) is never filled.
  2. merge   - a field smaller than --acres is merged into the neighbouring field it shares most border with
               (smallest first; sizes are updated as fields grow).
  3. drop    - a field still smaller than --acres that touches no other field (stand-alone) is removed.
No other pixel changes. Areas use the ground pixel size at the raster's latitude.
Usage: raster_sieve.py <instance-ids.tif> <out_prefix> [--acres 0.1]
Writes <out_prefix>_instance-ids.tif, <out_prefix>_binary.tif (255 = field), <out_prefix>_report.json
"""
import argparse, json, sys, time
from pathlib import Path
import numpy as np, rasterio
from rasterio.warp import transform as warp_xy
from scipy.ndimage import find_objects
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fill_holes_mask import fill_holes


def pixel_acres(ds):
    tr = ds.transform; x, y = ds.xy(ds.height // 2, ds.width // 2); _, lat = warp_xy(ds.crs, "EPSG:4326", [x], [y])
    k = np.cos(np.radians(lat[0])) if ds.crs.to_epsg() == 3857 else 1.0
    return abs(tr.a * tr.e) * k * k / 4046.86


def sieve(a, pxac, acres=0.1):
    lim = int(round(acres / pxac)); st = {"limit_acres": acres, "limit_pixels": lim}
    lab = np.where(a >= 2, a, 0).astype(np.int32)
    # 0. pieces: a field number that covers several separate pieces keeps its largest piece; every other piece
    #    gets a new number, so it is treated by the rules below like any other field (merged, kept or dropped).
    from scipy.ndimage import label as cc_label
    nxt = int(lab.max()) + 1; split = 0
    for i, sl in enumerate(find_objects(lab), start=1):
        if sl is None: continue
        w = lab[sl]; m = w == i; cl, k = cc_label(m, structure=[[0, 1, 0], [1, 1, 1], [0, 1, 0]])
        if k < 2: continue
        sz = np.bincount(cl.ravel()); sz[0] = 0; keep = int(sz.argmax())
        for c in range(1, k + 1):
            if c != keep: w[cl == c] = nxt; nxt += 1; split += 1
    st["extra_pieces_split_off"] = split
    lab, fill, s1, *_ = fill_holes(lab, max_pixels=lim - 1, strip_px=0, between=False)          # 1. holes inside ONE field only
    st.update(holes_filled=s1["holes_filled"], holes_acres=round(int(fill.sum()) * pxac, 3))
    n = int(lab.max()) + 1; cnt = np.bincount(lab.ravel(), minlength=n).astype(np.int64); boxes = list(find_objects(lab)); H, W = lab.shape
    small = [i for i in np.argsort(cnt, kind="stable") if 0 < cnt[i] < lim and i > 0]; st["small_fields"] = len(small); st["small_acres"] = round(float(cnt[small].sum()) * pxac, 3)
    merged = dropped = 0; drop_px = 0
    for s in small:                                                                           # 2. merge into the neighbour with most shared border
        if cnt[s] == 0 or cnt[s] >= lim or boxes[s - 1] is None: continue
        r, c = boxes[s - 1]; r0, r1, c0, c1 = max(r.start - 1, 0), min(r.stop + 1, H), max(c.start - 1, 0), min(c.stop + 1, W); w = lab[r0:r1, c0:c1]; m = w == s
        nb = np.concatenate([w[np.roll(m, sh, (0, 1)) & ~m] for sh in ((1, 0), (-1, 0), (0, 1), (0, -1))]); nb = nb[(nb > 0) & (nb != s)]
        if not len(nb): continue
        t = int(np.bincount(nb).argmax()); w[m] = t; cnt[t] += cnt[s]; cnt[s] = 0; merged += 1
        rt, ct = boxes[t - 1]; boxes[t - 1] = (slice(min(rt.start, r.start), max(rt.stop, r.stop)), slice(min(ct.start, c.start), max(ct.stop, c.stop)))
    for s in small:                                                                           # 3. stand-alone small fields go
        if 0 < cnt[s] < lim and boxes[s - 1] is not None:
            r, c = boxes[s - 1]; w = lab[r, c]; m = w == s; w[m] = 0; drop_px += int(cnt[s]); cnt[s] = 0; dropped += 1
    st.update(merged=merged, dropped_standalone=dropped, dropped_acres=round(drop_px * pxac, 3))
    return lab, st


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("raster"); ap.add_argument("out"); ap.add_argument("--acres", type=float, default=0.1); a = ap.parse_args(); t0 = time.perf_counter()
    with rasterio.open(a.raster) as ds: x = ds.read(1); prof = ds.profile; pxac = pixel_acres(ds)
    lab, st = sieve(x, pxac, a.acres)
    ids = np.unique(lab[lab > 0]); st.update(fields_before=int(len(np.unique(x[x >= 2]))), fields_after=int(len(ids)), field_acres_before=round(int((x >= 2).sum()) * pxac, 2), field_acres_after=round(int((lab > 0).sum()) * pxac, 2), pixel_acres=pxac, seconds=round(time.perf_counter() - t0, 1))
    with rasterio.open(a.out + "_instance-ids.tif", "w", **{**prof, "dtype": "int32"}) as o: o.write(lab, 1)
    with rasterio.open(a.out + "_binary.tif", "w", **{**prof, "dtype": "uint8", "nodata": None}) as o: o.write(((lab > 0) * 255).astype(np.uint8), 1)
    Path(a.out + "_report.json").write_text(json.dumps(st, indent=2)); print(json.dumps(st))


if __name__ == "__main__":
    main()
