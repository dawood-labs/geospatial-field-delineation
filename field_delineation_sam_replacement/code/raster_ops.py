"""
Raster-first cleaning of the model's own instance raster (rules of the person running the work, 2026-11-19/20):
every clean-up is done on the raster; the raster is vectorized once, at the very end, and nothing is done in vector.

Input: instance raster of one image (0/1 = no field, n >= 2 = one number per field) and the image itself.
Stages, in this order (clean_block returns the raster after each):
  model    the model's raster, untouched (numbers below 2 set to 0)
  filter   junk removed: very ragged shapes (area / convex hull < 0.5), ragged shapes on busy ground (< 0.6 where
           edge density > 0.15 and grey std > 38: settlements, tree belts), long slivers (mean width < 2 m and at
           least 6 m long). The two size rules ("giant", "huge") are NOT applied (decided 2026-11-20).
  strips   thin strips sticking out of a field are cut off: parts narrower than 8 m, if the cut piece is at least
           0.0074 acre (30 m2) or 2 % of the field; and thin spikes (narrower than 3 m, 5 m or longer, joined to the
           field by a short base) whatever their size. A field that would lose more than half is left alone.
  sieve    raster_sieve.py: a field in several pieces keeps the largest, the others become fields of their own;
           empty ground inside ONE field (under 0.1 acre) is filled; a field under 0.1 acre is merged into the
           neighbour it shares most border with; a stand-alone field under 0.1 acre is removed.
  nooks    narrow inward nooks (under 8 m wide, 0.0012 acre to 25 % of the field) are filled, only where the empty
           patch touches no other field.
  final    the two shape rules of the old completion step (wide inward notches inside the convex hull; a side
           touched only at a point, "roof"), again only where no other field is within 2 px.
           Empty ground BETWEEN fields is never filled by any stage.
Usage (one image): raster_ops.py <instance-ids.tif> <image.tif> <out_prefix>
"""
import json, sys, time
from pathlib import Path
import cv2, numpy as np
from scipy.ndimage import find_objects, label as cc_label
sys.path.insert(0, str(Path(__file__).resolve().parent))
from raster_sieve import sieve

CROSS = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], np.uint8)
disk = lambda r: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def big_blob_rule(lab, rgb, pxac, factor=20.0, std_min=30.0, dark_max=40.0, rect_min=0.85):
    """K1 rule (2026-11-20). A field larger than <factor> x the median field of this raster (fields of at least 0.02 acre)
    is removed if it is ALSO one of: mixed ground (grey-level std inside > std_min: houses, roofs, roads, trees among
    plots), very dark (mean grey < dark_max: forest), or shaped like the model's box (area / minimum rotated rectangle
    > rect_min). Its ground becomes empty; nothing else changes.
    (First version used edge density > 0.15 instead of the std: on the sharp zoom-19 image every field has edge density
    0.16-0.29, so it also removed a clean 2.3-acre grass field in r02_c15; changed the same day.)
    Returns (raster, limit_acres, [(acres, grey_std, mean_grey, rect)])."""
    n = int(lab.max()) + 1; area = np.bincount(lab.ravel(), minlength=n).astype(float); a = area[2:]; ok = a * pxac >= 0.02
    med = float(np.median(a[ok])) if ok.any() else 1.0
    g = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).ravel().astype(np.float64); mean = np.bincount(lab.ravel(), weights=g, minlength=n) / np.maximum(area, 1)
    std = np.sqrt(np.maximum(np.bincount(lab.ravel(), weights=g * g, minlength=n) / np.maximum(area, 1) - mean * mean, 0))
    out = lab.copy(); gone = []
    for i, sl in enumerate(find_objects(lab), start=1):
        if sl is None or i < 2 or area[i] < factor * med: continue
        m = (lab[sl] == i).astype(np.uint8); cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE); (_, (rw, rh), _) = cv2.minAreaRect(max(cs, key=len)); rect = area[i] / max((rw + 1) * (rh + 1), 1)
        if std[i] > std_min or mean[i] < dark_max or rect > rect_min:
            w = out[sl]; w[lab[sl] == i] = 0; gone.append((round(area[i] * pxac, 2), round(float(std[i]), 1), round(float(mean[i]), 1), round(float(rect), 2)))
    return out, factor * med * pxac, gone


def split_pieces(lab):
    """Every field number ends up as ONE 4-connected piece: the largest keeps the number, the others get new ones."""
    nxt = int(lab.max()) + 1; n = 0
    for i, sl in enumerate(find_objects(lab), start=1):
        if sl is None: continue
        w = lab[sl]; cl, k = cc_label(w == i, structure=CROSS)
        if k < 2: continue
        sz = np.bincount(cl.ravel()); sz[0] = 0; keep = int(sz.argmax())
        for c in range(1, k + 1):
            if c != keep: w[cl == c] = nxt; nxt += 1; n += 1
    return lab, n


def junk_filter(lab, rgb, px_m, size_rules=False, pxac=None):
    n = int(lab.max()) + 1; gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY); edges = (cv2.Canny(gray, 60, 150) > 0).ravel()
    f = lab.astype(np.float32); k5 = np.ones((5, 5), np.uint8); inner = np.where((cv2.erode(f, k5) == f) & (cv2.dilate(f, k5) == f), lab, 0).ravel()   # 2 px inside the field
    cnt = np.bincount(inner, minlength=n).astype(np.float64); cnt[cnt == 0] = np.nan; g = gray.ravel().astype(np.float64)
    edge = np.bincount(inner, weights=edges, minlength=n) / cnt; mean = np.bincount(inner, weights=g, minlength=n) / cnt
    std = np.sqrt(np.maximum(np.bincount(inner, weights=g * g, minlength=n) / cnt - mean * mean, 0)); busy = (np.nan_to_num(edge) > 0.15) & (np.nan_to_num(std) > 38)
    area = np.bincount(lab.ravel(), minlength=n); solid = np.ones(n); width = np.full(n, 1e9); length = np.zeros(n)
    for i, sl in enumerate(find_objects(lab), start=1):
        if sl is None: continue
        m = np.pad((lab[sl] == i).astype(np.uint8), 1); cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE); c = max(cs, key=len)
        per = cv2.arcLength(c, True) + 4.0; hull = cv2.convexHull(c); ha = cv2.contourArea(hull) + cv2.arcLength(hull, True) / 2 + 1    # areas counted in whole pixels
        solid[i] = min(1.0, area[i] / ha); width[i] = 2.0 * area[i] / per * px_m; (_, (a, b), _) = cv2.minAreaRect(c); length[i] = (max(a, b) + 1) * px_m
    very = solid < 0.5; ragged = busy & (solid < 0.6); sliver = (width < 2.0) & (length >= 6.0); junk = very | ragged | sliver
    giant = huge = np.zeros(n, bool)
    if size_rules:                                             # Pakistan profile: the two size rules of the Lahore filter (da_run_site.py)
        acres = area * pxac; norm = (~busy) & (acres >= 0.02); norm[:2] = False; typical = float(np.median(acres[norm])) if norm.any() else 0.5
        giant = busy & (acres > 10 * typical); huge = (acres > 60 * typical) & (area > 512 * 512); junk |= giant | huge
    junk[0] = False
    out = np.where(junk[lab], 0, lab)
    return out, {"giant_busy": int(giant[1:].sum()), "huge": int(huge[1:].sum()), "very_ragged": int(very[1:].sum()), "busy_and_ragged": int((ragged & ~very)[1:].sum()), "sliver": int((sliver & ~very & ~ragged)[1:].sum()), "removed_pixels": int(area[junk].sum())}


def remove_junk_blobs(lab, rgb, px_m, pxac, factor=20.0, min_acres=2.0):
    """NARROW large-blob rule (proposed 2026-11-20, OFF unless asked): a field is removed only if it is far larger than
    the fields around it (over `factor` x the block's typical field and over `min_acres`) AND either it lies on busy
    ground (edge density > 0.15 and grey std > 38: houses, streets, trees) or it is tile-shaped (fills at least 85 % of
    its smallest enclosing rectangle and that rectangle is axis-aligned within 3 degrees, i.e. drawn along the model's
    tile grid). Real large fields with a plain surface and a natural outline stay."""
    n = int(lab.max()) + 1; area = np.bincount(lab.ravel(), minlength=n); ac = area * pxac; sizes = ac[1:][ac[1:] >= 0.02]
    typical = float(np.median(sizes)) if len(sizes) else 0.0; cand = np.flatnonzero((ac > factor * typical) & (ac > min_acres)); cand = cand[cand > 0]
    st = {"typical_acres": round(typical, 3), "candidates": int(len(cand)), "busy": 0, "tile_shaped": 0, "removed_acres": 0.0, "kept_large": 0}
    if not len(cand): return lab, st
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY); edges = cv2.Canny(gray, 60, 150) > 0; boxes = find_objects(lab); drop = []
    for i in cand:
        sl = boxes[i - 1]; m = lab[sl] == i; inner = cv2.erode(m.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
        e = float(edges[sl][inner].mean()) if inner.any() else 0.0; g = float(gray[sl][inner].std()) if inner.any() else 0.0
        cs, _ = cv2.findContours(np.pad(m.astype(np.uint8), 1), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE); c = max(cs, key=len); (_, (rw, rh), ang) = cv2.minAreaRect(c)
        fill = area[i] / max((rw + 1) * (rh + 1), 1); ang = abs(ang) % 90; axis = min(ang, 90 - ang) <= 3
        busy = e > 0.15 and g > 38; tile = fill >= 0.85 and axis
        if busy or tile: drop.append(i); st["busy"] += int(busy); st["tile_shaped"] += int(tile and not busy); st["removed_acres"] += float(ac[i])
        else: st["kept_large"] += 1
    if drop: lab = np.where(np.isin(lab, drop), 0, lab)
    st["removed_acres"] = round(st["removed_acres"], 1); return lab, st


def cut_strips(lab, px_m, width_m=8.0, spike_m=3.0):
    r = max(1, int(round(width_m / 2 / px_m))); rs = max(1, int(round(spike_m / 2 / px_m))); K, Ks = disk(r), disk(rs); floor_px = 30.0 / (px_m * px_m); H, W = lab.shape; st = {"fields_cut": 0, "strips": 0, "spikes": 0, "removed_pixels": 0}
    for i, sl in enumerate(find_objects(lab), start=1):
        if sl is None: continue
        r0, r1, c0, c1 = max(sl[0].start - 1, 0), min(sl[0].stop + 1, H), max(sl[1].start - 1, 0), min(sl[1].stop + 1, W); w = lab[r0:r1, c0:c1]
        m = np.pad((w == i).astype(np.uint8), r + 1); a = int(m.sum()); op = cv2.morphologyEx(m, cv2.MORPH_OPEN, K)
        if not op.any(): continue                                  # the whole field is thin: not touched
        rem = np.zeros_like(m); cut = m & ~op
        if cut.any():
            cl, k = cc_label(cut, structure=CROSS); sz = np.bincount(cl.ravel()); big = np.flatnonzero(sz >= max(floor_px, 0.02 * a)); big = big[big > 0]
            if len(big): rem |= np.isin(cl, big).astype(np.uint8); st["strips"] += len(big)
        cut_s = m & ~cv2.morphologyEx(m, cv2.MORPH_OPEN, Ks) & ~rem
        if cut_s.any():
            cl, k = cc_label(cut_s, structure=CROSS)
            for j, s2 in enumerate(find_objects(cl), start=1):
                p = (cl[s2] == j);
                if p.sum() < 3: continue
                ys, xs = np.nonzero(p); (_, (la, lb), _) = cv2.minAreaRect(np.stack([xs, ys], 1).astype(np.float32))
                if (max(la, lb) + 1) * px_m < 5.0: continue
                pj = (cl == j).astype(np.uint8); body = m & ~pj & ~rem; edge_px = pj & ~cv2.erode(pj, CROSS); base = edge_px & cv2.dilate(body, CROSS)
                if int(base.sum()) <= 0.3 * int(edge_px.sum()): rem |= pj; st["spikes"] += 1
        k = int(rem.sum())
        if k == 0 or a - k < 0.5 * a: continue
        w[rem[r + 1:-(r + 1), r + 1:-(r + 1)].astype(bool)] = 0; st["fields_cut"] += 1; st["removed_pixels"] += k
    return lab, st


def fill_nooks(lab, px_m):
    r = max(1, int(round(4.0 / px_m))); K = disk(r); lo = 5.0 / (px_m * px_m); H, W = lab.shape; st = {"fields_filled": 0, "nooks": 0, "filled_pixels": 0}; p = r + 2
    for i, sl in enumerate(find_objects(lab), start=1):
        if sl is None: continue
        r0, r1, c0, c1 = max(sl[0].start - p, 0), min(sl[0].stop + p, H), max(sl[1].start - p, 0), min(sl[1].stop + p, W); w = lab[r0:r1, c0:c1]
        m = (w == i).astype(np.uint8); a = int(m.sum())
        if a < lo * 4: continue
        mp = np.pad(m, p); add = (cv2.morphologyEx(mp, cv2.MORPH_CLOSE, K)[p:-p, p:-p] & ~m).astype(bool) & (w == 0)
        if not add.any(): continue
        other = ((w > 0) & (w != i)).astype(np.uint8); near_other = cv2.dilate(other, np.ones((5, 5), np.uint8)).astype(bool)     # within 2 px of another field
        cl, k = cc_label(add, structure=CROSS); sz = np.bincount(cl.ravel()); hit = False
        for j in range(1, k + 1):
            if not (lo <= sz[j] <= 0.25 * a): continue
            q = cl == j
            if (q & near_other).any(): continue                    # ground between two fields is never filled
            w[q] = i; st["nooks"] += 1; st["filled_pixels"] += int(sz[j]); hit = True
        st["fields_filled"] += hit
    return lab, st


def complete_shapes(lab, px_m):
    """The two shape rules of the old completion step (da_complete.py rules 3 and 4), on the raster. Only for a field
    that already fills 75 % of its best-fit rectangle, adding at most 30 % of its area, and - new - only where the
    empty piece is not within 2 px of another field, so ground between fields is never filled.
      notch  empty ground inside the field's convex hull (the field on both sides of it)
      roof   a rectangle side touched by the field only at a point (under 3 m) in its middle 60 %, with both edges
             running down from the point shorter than 20 m: the empty pieces along that side are filled"""
    H, W = lab.shape; st = {"fields_changed": 0, "notches": 0, "roofs": 0, "filled_pixels": 0}; k5 = np.ones((5, 5), np.uint8)
    for i, sl in enumerate(find_objects(lab), start=1):
        if sl is None: continue
        pad = 3; r0, r1, c0, c1 = max(sl[0].start - pad, 0), min(sl[0].stop + pad, H), max(sl[1].start - pad, 0), min(sl[1].stop + pad, W); w = lab[r0:r1, c0:c1]
        m = (w == i).astype(np.uint8); a = int(m.sum())
        if a * px_m * px_m < 40: continue
        cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE); c = max(cs, key=len); rect = cv2.minAreaRect(c); (rw, rh) = rect[1]
        if (rw + 1) * (rh + 1) <= 0 or a / ((rw + 1) * (rh + 1)) < 0.75: continue
        hull = np.zeros_like(m); cv2.fillConvexPoly(hull, cv2.convexHull(c), 1); free = w == 0
        near_other = cv2.dilate(((w > 0) & (w != i)).astype(np.uint8), k5).astype(bool); edge_touch = cv2.dilate(m, CROSS).astype(bool)
        cand = []
        cl, k = cc_label((hull.astype(bool)) & free, structure=CROSS)
        for j in range(1, k + 1):
            q = cl == j
            if q.sum() * px_m * px_m >= 0.09 and (q & edge_touch).any() and not (q & near_other).any(): cand.append(("notch", q))
        box = cv2.boxPoints(rect); rmask = np.zeros_like(m); cv2.fillConvexPoly(rmask, np.round(box).astype(np.int32), 1); out_hull = rmask.astype(bool) & ~hull.astype(bool) & free
        if out_hull.any():
            pts = c[:, 0, :].astype(np.float64); poly = cv2.approxPolyDP(c, 1.5 / px_m, True)[:, 0, :].astype(np.float64); cl2, k2 = cc_label(out_hull, structure=CROSS); side_ok = []
            for s_ in range(4):
                p0, p1 = box[s_].astype(np.float64), box[(s_ + 1) % 4].astype(np.float64); L = np.hypot(*(p1 - p0))
                if L * px_m < 12.0: continue
                u = (p1 - p0) / L; d = pts - p0; along = d @ u; dist = np.abs(d[:, 0] * u[1] - d[:, 1] * u[0]); on = dist <= 1.0
                if not on.any() or (along[on].max() - along[on].min()) * px_m > 4.0: continue
                pos = along[on].mean() / L
                if not (0.2 <= pos <= 0.8) or len(poly) < 3: continue
                tip = p0 + u * along[on].mean(); qi = int(np.argmin(np.hypot(*(poly - tip).T))); fl = max(np.hypot(*(poly[qi] - poly[qi - 1])), np.hypot(*(poly[(qi + 1) % len(poly)] - poly[qi])))
                if fl * px_m > 20.0: continue
                side_ok.append((p0, u, L))
            for j in range(1, k2 + 1):
                q = cl2 == j
                if q.sum() * px_m * px_m < 0.09 or not (q & edge_touch).any() or (q & near_other).any(): continue
                ys, xs = np.nonzero(q); P = np.stack([xs, ys], 1).astype(np.float64)
                if any((np.abs((P - p0)[:, 0] * u[1] - (P - p0)[:, 1] * u[0]) <= 1.5).sum() * px_m > 0.3 for p0, u, L in side_ok): cand.append(("roof", q))
        if not cand: continue
        total = 0; hit = {"notch": 0, "roof": 0}
        for kind, q in sorted(cand, key=lambda t: t[1].sum()):
            n_ = int(q.sum())
            if total + n_ <= 0.30 * a: w[q] = i; total += n_; hit[kind] += 1
        if total: st["fields_changed"] += 1; st["notches"] += hit["notch"]; st["roofs"] += int(hit["roof"] > 0); st["filled_pixels"] += total
    return lab, st


def absorb_small(lab, pxac, small=0.05, ratio=8.0):
    """Pakistan profile (raster twin of da_complete.py rule 2): a field under <small> acre that shares a border with a
    field at least <ratio> x larger is merged into the larger neighbour it shares most border with (smallest first)."""
    n = int(lab.max()) + 1; cnt = np.bincount(lab.ravel(), minlength=n).astype(np.int64); boxes = list(find_objects(lab)); H, W = lab.shape; merged = 0
    for s_ in [i for i in np.argsort(cnt, kind="stable") if i > 0 and 0 < cnt[i] * pxac < small]:
        if cnt[s_] == 0 or boxes[s_ - 1] is None: continue
        r, c = boxes[s_ - 1]; r0, r1, c0, c1 = max(r.start - 1, 0), min(r.stop + 1, H), max(c.start - 1, 0), min(c.stop + 1, W); w = lab[r0:r1, c0:c1]; m = w == s_
        nb = np.concatenate([w[np.roll(m, sh, (0, 1)) & ~m] for sh in ((1, 0), (-1, 0), (0, 1), (0, -1))]); nb = nb[(nb > 0) & (nb != s_)]
        if not len(nb): continue
        bc = np.bincount(nb); order = np.argsort(-bc)
        for t in order:
            if bc[t] == 0: break
            if cnt[t] >= ratio * cnt[s_]:
                w[m] = t; cnt[t] += cnt[s_]; cnt[s_] = 0; merged += 1
                rt, ct = boxes[t - 1]; boxes[t - 1] = (slice(min(rt.start, r.start), max(rt.stop, r.stop)), slice(min(ct.start, c.start), max(ct.stop, c.stop))); break
    return lab, {"absorbed": merged}


def clean_block_pakistan(inst, rgb, px_m, pxac):
    """Pakistan profile on the raster (2026-11-20): the Lahore final pipeline step by step, without vector work.
    Stages: model -> filter (repo minimum 0.02 ac, junk filter WITH the giant/huge size rules) -> complete (holes inside
    one field of any size, specks under 0.05 ac absorbed by an 8 x larger neighbour, notches and roof points) ->
    clean (strips < 8 m and thin spikes cut, narrow nooks filled) = final. Small fields are kept; no 0.1-acre merge."""
    from fill_holes_mask import fill_holes
    t0 = time.perf_counter(); out = {}; st = {}
    lab = np.where(inst >= 2, inst, 0).astype(np.int32); out["model"] = lab.copy(); st["model_fields"] = int(len(np.unique(lab)) - 1)
    lab, st["pieces_split_off"] = split_pieces(lab)
    cnt = np.bincount(lab.ravel()); tiny = cnt * pxac < 0.02; tiny[0] = False; st["under_0.02ac_removed"] = int((tiny & (cnt > 0)).sum()); lab[tiny[lab]] = 0
    lab, st["filter"] = junk_filter(lab, rgb, px_m, size_rules=True, pxac=pxac); out["filter"] = lab.copy()
    lab, _, s1, *_ = fill_holes(lab, max_pixels=10 ** 9, strip_px=0, between=False); st["holes_filled"] = s1["holes_filled"]
    lab, st["absorb"] = absorb_small(lab, pxac)
    lab, st["shapes"] = complete_shapes(lab, px_m); out["complete"] = lab.copy()
    lab, st["strips"] = cut_strips(lab, px_m)
    lab, st["nooks"] = fill_nooks(lab, px_m); out["final"] = lab
    for k, v in out.items(): st[f"{k}_fields"] = int(len(np.unique(v)) - 1); st[f"{k}_acres"] = round(int((v > 0).sum()) * pxac, 2)
    st["seconds"] = round(time.perf_counter() - t0, 1)
    return out, st


def clean_block(inst, rgb, px_m, pxac, acres=0.1):
    """Returns ({stage: raster}, stats). Stages: model, filter, strips, sieve, nooks, final."""
    t0 = time.perf_counter(); out = {}; st = {}
    lab = np.where(inst >= 2, inst, 0).astype(np.int32); out["model"] = lab.copy(); st["model_fields"] = int(len(np.unique(lab)) - 1)
    lab, st["pieces_split_off"] = split_pieces(lab)
    lab, st["filter"] = junk_filter(lab, rgb, px_m); out["filter"] = lab.copy()
    lab, st["strips"] = cut_strips(lab, px_m); out["strips"] = lab.copy()
    lab, st["sieve"] = sieve(lab, pxac, acres); out["sieve"] = lab.copy()
    lab, st["nooks"] = fill_nooks(lab, px_m); out["nooks"] = lab.copy()
    lab, st["shapes"] = complete_shapes(lab, px_m); out["final"] = lab
    for k, v in out.items(): st[f"{k}_fields"] = int(len(np.unique(v)) - 1); st[f"{k}_acres"] = round(int((v > 0).sum()) * pxac, 2)
    st["seconds"] = round(time.perf_counter() - t0, 1)
    return out, st


def main():
    import rasterio
    from raster_sieve import pixel_acres
    inst_p, img_p, pre = sys.argv[1:4]
    with rasterio.open(inst_p) as d: inst = d.read(1); prof = d.profile; pxac = pixel_acres(d); px_m = (pxac * 4046.86) ** 0.5
    with rasterio.open(img_p) as d: rgb = d.read([1, 2, 3]).transpose(1, 2, 0)
    out, st = clean_block(inst, np.ascontiguousarray(rgb), px_m, pxac)
    for k, v in out.items():
        with rasterio.open(f"{pre}_{k}_instance-ids.tif", "w", **{**prof, "dtype": "int32"}) as o: o.write(v, 1)
    Path(pre + "_report.json").write_text(json.dumps(st, indent=2)); print(json.dumps(st))


if __name__ == "__main__":
    main()


# ---- techniques borrowed from the SAM post-processing (2026-12-02) ------------------------------------------------
def median_smooth(lab, k=3, iterations=1):
    """SAM's mask smoothing on the instance raster: a k x k median of the field numbers. The median of a window is
    always one of the numbers in it, so no new number appears; it rounds wavy edges and removes 1-2 px specks."""
    u, inv = np.unique(lab, return_inverse=True)
    if len(u) > 65535: return lab, {"skipped": "too many fields for 16-bit"}
    x = inv.reshape(lab.shape).astype(np.uint16)
    for _ in range(iterations): x = cv2.medianBlur(x, k)
    out = u[x].astype(lab.dtype); return out, {"pixels_changed": int((out != lab).sum())}


def bridge_split(lab, px_m, pxac, width_m=4.0, min_acres=0.02, solidity_max=0.85):
    """SAM's 'bridge severing', kept as SPLITTING: a field whose shape is irregular (area / convex hull < solidity_max)
    is opened with a disk of width_m; if that leaves two or more parts of at least min_acres, each part becomes its
    own field and the pixels the opening removed go to the nearest part (no ground is lost, no boundary moves
    except the new cut through the narrow neck)."""
    from scipy.ndimage import distance_transform_edt
    r = max(1, int(round(width_m / 2 / px_m))); K = disk(r); lim = min_acres / pxac; H, W = lab.shape; nxt = int(lab.max()) + 1; st = {"irregular": 0, "split": 0, "new_fields": 0}
    for i, sl in enumerate(find_objects(lab), start=1):
        if sl is None: continue
        r0, r1, c0, c1 = max(sl[0].start - 1, 0), min(sl[0].stop + 1, H), max(sl[1].start - 1, 0), min(sl[1].stop + 1, W); w = lab[r0:r1, c0:c1]
        m = (w == i).astype(np.uint8); a = int(m.sum())
        if a < 2 * lim: continue
        cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE); c = max(cs, key=len); hull = cv2.contourArea(cv2.convexHull(c)) + 1
        if a / hull >= solidity_max: continue
        st["irregular"] += 1
        mp = np.pad(m, r + 1); op = cv2.morphologyEx(mp, cv2.MORPH_OPEN, K)[r + 1:-(r + 1), r + 1:-(r + 1)]
        cl, k = cc_label(op, structure=CROSS)
        if k < 2: continue
        sz = np.bincount(cl.ravel()); big = [j for j in range(1, k + 1) if sz[j] >= lim]
        if len(big) < 2: continue
        keep = np.isin(cl, big) * cl; _, (iy, ix) = distance_transform_edt(keep == 0, return_indices=True); near = keep[iy, ix]
        newid = {big[0]: i}
        for j in big[1:]: newid[j] = nxt; nxt += 1
        mm = m.astype(bool); vals = near[mm]; w[mm] = np.vectorize(newid.get)(vals) if len(vals) else w[mm]
        st["split"] += 1; st["new_fields"] += len(big) - 1
    return lab, st
