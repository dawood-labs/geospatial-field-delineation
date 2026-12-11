"""
clean_polygons.py: khait ke polygons ki safai (post-processing).

KYA KARTA HAI
=============
Kisi bhi polygon output (GPKG / SHP / GeoParquet) ko leta hai aur har polygon ki shakal saaf karta hai:

  1. PATLI PATTI HATANA (strips / streets / tails)
     Khait ke kisi kinaare se nikli `--width` (default 8 m) se patli patti, jaise street, nali ya
     khaal ke saath chalti lakeer, kaat deta hai.
     Tareeqa: "opening" = polygon ko width/2 andar sukedo (negative buffer), phir width/2 wapis
     phailao (positive buffer), aur asal polygon se clip karo. Jo hissa width se patla tha woh
     sukedne mein ghayab ho jaata hai aur wapis nahi aata; baqi khait apni jagah rehta hai.
     Hifazat:
       - sirf woh kata hua tukda hatta hai jo khud kam az kam STRIP_MIN_M2 (30 m2) ya polygon ke
         area ka STRIP_MIN_FRACTION (2%) ho, jo bhi bara ho. Kinaaron ke chhote kone aur daant
         (kuch m2) nahi chhede jaate, sirf asal patti jaati hai;
       - is ke ilawa patli lambi nok ("minaar": >= 5 m lambi, 3 m se patli, khait se bahar nikli
         hui) hamesha hatti hai, chahe us ka area 30 m2 se kam ho (2026-11-19 ko joda;
         asal file: clean_polygons_original_2026-11-19.py);
       - agar safai ke baad polygon ka aadhe se kam bachta hai (poora khait hi patla hai, jaise
         ek lamba patla khait), to polygon ko NAHI chheda jaata, asal hi rehta hai;
       - patti kaatne se polygon do tukde ho jaaye to har tukda rakha jaata hai jo MIN_AREA_AC se
         bara ho.

  2. NOOKS BHARNA (andar ki taraf daant / notches / tang kataav)
     Boundary mein andar ki taraf `--width` se tang kataav bhar deta hai.
     Tareeqa: "closing" = polygon ko width/2 phailao, phir width/2 sukedo. Sirf woh hissa jo is se
     naya juda (nooks) liya jaata hai.
     Hifazat:
       - jo hissa kisi PADOSI polygon ke andar (ya NEIGHBOUR_GAP_M ke andar) aata hai woh nahi
         bhara jaata, is liye koi overlap ya chhoona paida nahi hota;
       - sirf MIN_CHANGE_M2 se bara badlaav lagta hai;
       - aik nook ka area polygon ke area ke MAX_FILL_FRACTION (default 25%) se zyada nahi ho sakta,
         taake do alag khaiton ke beech ki khaali zameen ek khait mein na chali jaaye;
       - aakhir mein OVERLAP CHECK: jo do polygons ek doosre pe chadhe hon ya ek doosre ko chhoo
         rahe hon (jaise do padosiyon ne ek hi khaali jagah ko nook samajh ke bhar liya), un mein
         jo polygon safai mein badla tha woh doosre se NEIGHBOUR_GAP_M (0.1 m) peeche hatta hai
         (dono badle hon to bara wala). Is se output mein naya overlap paida nahi hota. Jo jode
         input mein pehle se chadhe hue the aur safai ne nahi chhede, woh waise hi rehte hain.

  3. CHHOTE HOLES BHARNA
     Polygon ke andar `--hole-ac` (default 0.05 acre) se chhote holes bhar deta hai.

  4. CHHOTE TUKDE HATANA
     Safai ke baad `--min-area-ac` (default 0.15 acre) se chhote polygons / tukde hata deta hai.
     YEH AB DEFAULT MEIN BAND HAI (2026-11-19, kaam karne wale ne tay kiya: chhote khait rakhne hain,
     kyun ke 0.15 acre se chhote asli khait bhi hote hain). Chalu karne ke liye `--remove-small`.

  5. OUTPUT
     - Har polygon ke asal columns waise hi rehte hain. Do naye columns:
         clean_change : none / strips / nooks / holes ka mel (e.g. "strips+nooks")
         area_ac_clean: safai ke baad area (acres, metric CRS mein naapa hua)
     - Jo polygon nahi badla, us ki geometry BILKUL asal (same CRS, same vertices) rehti hai.
     - Badle hue polygons 1 cm grid pe snap aur make_valid kiye jaate hain.
     - Output asal file ki CRS mein likha jaata hai; GPKG ke andar layer ka naam = file ka naam.
     - Aakhir mein QC print hota hai: invalid, multipart, overlap wale jode, kitne badle, area farq.

  Saara geometric kaam (buffer, area) us jagah ke UTM zone mein hota hai, meters mein.
  Agar GEOS kisi polygon pe error de to 1 cm grid, phir 10 cm grid pe dobara try hota hai;
  phir bhi na chale to woh polygon asal hi rehta hai.

CHALANA
=======
    python3 clean_polygons.py INPUT.gpkg
        -> INPUT_clean.gpkg (isi folder mein)

    python3 clean_polygons.py INPUT.gpkg --out OUT.gpkg --width 8 --min-area-ac 0.15 --hole-ac 0.05

    Options:
      --width        patti / nook ki max chaudai, meters (default 8)
      --min-area-ac  is se chhote polygon hatao, acres (default 0.15)
      --hole-ac      is se chhote holes bharo, acres (default 0.05)
      --no-strips    patti hatana band
      --no-nooks     nooks bharna band
      --no-holes     holes bharna band
      --remove-small chhote polygons hatao (default: nahi hatte)
      --layer        input GPKG ki layer (default: pehli layer)
"""
from __future__ import annotations

import argparse
import logging
import time
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely import STRtree
from shapely.errors import GEOSException
from shapely.geometry import Polygon

log = logging.getLogger("clean_polygons")

ACRE = 4046.8564224          # m2 in one acre
MIN_CHANGE_M2 = 5.0          # is se chhota nook nazarandaz (noise)
STRIP_MIN_M2 = 30.0          # patti ka kata hua tukda kam az kam itna bara ho...
STRIP_MIN_FRACTION = 0.02    # ...ya polygon ke area ka itna hissa (jo bhi bara)
KEEP_AT_LEAST = 0.5          # patti hatane ke baad polygon ka kam az kam itna hissa bachna chahiye
MAX_FILL_FRACTION = 0.25     # aik nook polygon ke area ke 25% se bara nahi bhara jaata
NEIGHBOUR_GAP_M = 0.1        # nook bharte waqt padosi se itna faasla rakho
SNAP_M = 0.01                # badle hue polygons ka grid (1 cm)
SPIKE_MIN_LEN_M = 5.0        # nok kam az kam itni lambi ho
SPIKE_MAX_WIDTH_M = 3.0      # nok ki ausat chaudai zyada se zyada itni
SPIKE_MIN_EXPOSED = 0.7      # nok ke kinaare ka kam az kam itna hissa khait ki bahar wali boundary ho


# ----------------------------------------------------------------------------- helpers
def safe(fn, *geoms):
    """GEOS error aaye to 1 cm, phir 10 cm grid pe dobara; phir bhi na chale to None (asal rakho)."""
    try:
        return fn(*geoms)
    except GEOSException:
        pass
    for grid in (0.01, 0.1):
        try:
            return fn(*[shapely.set_precision(g, grid) for g in geoms])
        except GEOSException:
            continue
    return None


def parts(g) -> list:
    """Kisi bhi geometry mein se sirf Polygon hisse."""
    if g is None or g.is_empty:
        return []
    if g.geom_type == "Polygon":
        return [g]
    if g.geom_type in ("MultiPolygon", "GeometryCollection"):
        return [p for x in g.geoms for p in parts(x)]
    return []


def as_poly(g):
    ps = parts(g)
    if not ps:
        return None
    return ps[0] if len(ps) == 1 else shapely.MultiPolygon(ps)


# ----------------------------------------------------------------------------- step 1: strips
def is_spike(piece, original) -> bool:
    """Patli lambi nok: kam az kam SPIKE_MIN_LEN_M lambi aur khait se BAHAR nikli hui, yani us ke kinaare ka
    kam az kam SPIKE_MIN_EXPOSED hissa khait ki asal bahar wali boundary ho (nok dono lambi taraf se khuli hoti
    hai; kinaare ke saath lagi ubhaar sirf ek taraf se). Tukda SPIKE_MAX_WIDTH_M ki opening se aata hai, is liye
    us ki chaudai pehle hi us se kam hai.
    (2026-11-19 ko joda gaya: aisi nok ka area 30 m2 se kam hota hai, is liye area wala qaida use chhod deta tha.)"""
    if piece.area < 1.0:
        return False
    c = np.asarray(piece.minimum_rotated_rectangle.exterior.coords)
    length = max(np.hypot(*(c[1] - c[0])), np.hypot(*(c[2] - c[1])))
    if length < SPIKE_MIN_LEN_M:
        return False
    exposed = piece.boundary.intersection(original.boundary.buffer(0.02)).length
    return exposed >= SPIKE_MIN_EXPOSED * piece.length


def find_spikes(g) -> list:
    """Chhoti opening (SPIKE_MAX_WIDTH_M) se kate hue tukdon mein se nokein."""
    rs = SPIKE_MAX_WIDTH_M / 2.0
    opened = safe(lambda a: a.buffer(-rs, join_style="mitre").buffer(rs, join_style="mitre").intersection(a), g)
    if opened is None or opened.is_empty:
        return []
    cut = safe(shapely.difference, g, opened)
    return [p for p in parts(cut) if is_spike(p, g)]


def remove_strips(g, r):
    """Opening (sukedo r, phailao r, asal se clip). None = badlaav nahi."""
    opened = safe(lambda a: a.buffer(-r, join_style="mitre").buffer(r, join_style="mitre").intersection(a), g)
    if opened is None or opened.is_empty:
        return None                                    # poora polygon hi patla hai: chhedo mat
    cut = safe(shapely.difference, g, opened)          # jo opening ne hataya, tukdon mein
    floor = max(STRIP_MIN_M2, STRIP_MIN_FRACTION * g.area)
    # bari patti (area se) + patli lambi nokein ("minaar"/spike) chahe un ka area chhota ho; chhote kone/daant chhodo
    strips = [p for p in parts(cut) if p.area >= floor] + find_spikes(g)
    if not strips:
        return None
    new = safe(shapely.difference, g, shapely.union_all(strips))
    if new is None or new.is_empty or new.area < KEEP_AT_LEAST * g.area:
        return None
    return as_poly(new)


def resolve_overlaps(g, changed):
    """Jo jode ek doosre pe chadhe hain: badla hua polygon peeche hate (dono badle hon to bara).
    Na badle hue jode (input mein pehle se overlap) ko nahi chheda jaata. Lautata hai: kitne hataye."""
    # Chhoone wale jode bhi (sirf chadhne wale nahi): badla hua polygon output CRS mein wapis jaate
    # waqt millimeter se kam khisakta hai, aur jo padosi ko boundary pe chhoo raha ho woh us pe
    # bareek sa chadh jaata hai. Is liye badla hua polygon har chhoone wale padosi se 0.1 m hatta hai.
    tree = STRtree(g)
    i, j = tree.query(g, predicate="dwithin", distance=0.01)
    keep = i < j
    i, j = i[keep], j[keep]
    if not len(i):
        return 0
    ov = np.ones(len(i), bool)
    n = 0
    for a_, b_ in zip(i[ov], j[ov]):
        if not (changed[a_] or changed[b_]):
            continue
        if changed[a_] and changed[b_]:
            loser, winner = (a_, b_) if g[a_].area >= g[b_].area else (b_, a_)
        else:
            loser, winner = (a_, b_) if changed[a_] else (b_, a_)
        new = safe(shapely.difference, g[loser], g[winner].buffer(NEIGHBOUR_GAP_M, join_style="mitre"))
        if new is not None and not new.is_empty:
            g[loser] = as_poly(new); n += 1
    return n


# ----------------------------------------------------------------------------- step 2: nooks
def fill_nooks(g, r, neighbours):
    """Closing se nooks bharo, lekin padosi polygons ki jagah ko chhod ke. None = badlaav nahi."""
    closed = safe(lambda a: a.buffer(r, join_style="mitre").buffer(-r, join_style="mitre"), g)
    if closed is None:
        return None
    added = safe(shapely.difference, closed, g)
    if added is None or added.is_empty:
        return None
    if neighbours is not None:
        added = safe(shapely.difference, added, neighbours)
        if added is None or added.is_empty:
            return None
    keep = [p for p in parts(added) if MIN_CHANGE_M2 <= p.area <= MAX_FILL_FRACTION * g.area]
    if not keep:
        return None
    new = safe(lambda a, b: shapely.union_all([a, b]), g, shapely.union_all(keep))
    return as_poly(new)


# ----------------------------------------------------------------------------- step 3: holes
def fill_holes(g, max_m2):
    """max_m2 se chhote holes bharo. None = badlaav nahi."""
    out, hit = [], False
    for p in parts(g):
        keep = [h for h in p.interiors if Polygon(h).area >= max_m2]
        hit |= len(keep) < len(p.interiors)
        out.append(Polygon(p.exterior, keep))
    if not hit:
        return None
    return out[0] if len(out) == 1 else shapely.MultiPolygon(out)


# ----------------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description="Khait ke polygons ki safai: patli patti, nooks, holes, chhote tukde.")
    ap.add_argument("input", type=Path)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--layer", default=None)
    ap.add_argument("--width", type=float, default=8.0, help="patti / nook ki max chaudai (m)")
    ap.add_argument("--min-area-ac", type=float, default=0.15)
    ap.add_argument("--hole-ac", type=float, default=0.05)
    ap.add_argument("--no-strips", action="store_true")
    ap.add_argument("--no-nooks", action="store_true")
    ap.add_argument("--no-holes", action="store_true")
    ap.add_argument("--remove-small", action="store_true", help="--min-area-ac se chhote polygons hatao (default: rakho)")
    ap.add_argument("--keep-small", action="store_true", help="purana option; ab yehi default hai")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    t0 = time.time()
    out_path = a.out or a.input.with_name(f"{a.input.stem}_clean.gpkg")
    r = a.width / 2.0

    # --- read: asal geometry aur CRS yaad rakho
    src = (gpd.read_parquet(a.input) if a.input.suffix.lower() == ".parquet"
           else gpd.read_file(a.input, layer=a.layer, engine="pyogrio"))
    src = src[src.geometry.notna() & ~src.geometry.is_empty].reset_index(drop=True)
    src_crs = src.crs
    utm = src.estimate_utm_crs()
    log.info("%d polygons, CRS %s, metric kaam %s mein", len(src), src_crs, utm)

    # --- metric CRS, valid, single-part (multipart ko alag alag polygon banao, columns copy)
    m = src.to_crs(utm)
    invalid = ~m.geometry.is_valid
    m.loc[invalid, "geometry"] = [as_poly(shapely.make_valid(g)) for g in m.geometry[invalid]]
    m["_src"] = np.arange(len(m))
    m["_changed"] = invalid.to_numpy()
    m["_note"] = np.where(invalid, "repaired", "")
    multi = m.geom_type != "Polygon"
    m.loc[multi, "_changed"] = True
    m = m[m.geometry.notna()].explode(index_parts=False).reset_index(drop=True)
    g = m.geometry.values.copy()
    changed = m["_changed"].to_numpy().copy()
    notes = [set([n]) if n else set() for n in m["_note"]]

    # --- 1. patli patti
    n_strips = 0
    if not a.no_strips:
        for k in range(len(g)):
            new = remove_strips(g[k], r)
            if new is not None:
                g[k] = new; changed[k] = True; notes[k].add("strips"); n_strips += 1
        log.info("patli patti hatai: %d polygons", n_strips)

    # --- 2. nooks (padosi = baqi sab polygons, NEIGHBOUR_GAP_M phaila ke)
    n_nooks = 0
    if not a.no_nooks:
        tree = STRtree(g)
        for k in range(len(g)):
            nb = tree.query(g[k].buffer(r + NEIGHBOUR_GAP_M), predicate="intersects")
            nb = nb[nb != k]
            neighbours = (shapely.union_all([g[b].buffer(NEIGHBOUR_GAP_M, join_style="mitre") for b in nb])
                          if len(nb) else None)
            new = fill_nooks(g[k], r, neighbours)
            if new is not None:
                g[k] = new; changed[k] = True; notes[k].add("nooks"); n_nooks += 1
        log.info("nooks bhare: %d polygons", n_nooks)

    # --- 3. holes
    n_holes = 0
    if not a.no_holes:
        for k in range(len(g)):
            new = fill_holes(g[k], a.hole_ac * ACRE)
            if new is not None:
                g[k] = new; changed[k] = True; notes[k].add("holes"); n_holes += 1
        log.info("holes bhare: %d polygons", n_holes)

    # --- badle hue polygons pehle 1 cm grid pe snap (snap boundary ko thora khiska sakta hai,
    #     is liye yeh overlap check se PEHLE hona chahiye, baad mein nahi)
    for k in np.flatnonzero(changed):
        g[k] = as_poly(shapely.make_valid(shapely.set_precision(g[k], SNAP_M)))

    # --- overlap check (nooks aur snap ke baad)
    n_ov = resolve_overlaps(g, changed)
    log.info("overlap theek kiye: %d", n_ov)

    # --- badle hue: 1 cm snap + make_valid; multipart ho gaye to alag tukde
    m = m.copy()
    m["geometry"] = g
    m["_changed"] = changed
    m["_note"] = ["+".join(sorted(n)) if n else "none" for n in notes]
    ch = m["_changed"].to_numpy()
    m.loc[ch, "geometry"] = [as_poly(shapely.make_valid(x)) if x is not None else None for x in m.geometry[ch]]
    m = m[m.geometry.notna()].explode(index_parts=False).reset_index(drop=True)

    # --- 4. chhote tukde
    n_small = 0
    if a.remove_small and not a.keep_small:
        small = m.area < a.min_area_ac * ACRE
        n_small = int(small.sum())
        m = m[~small].reset_index(drop=True)
        log.info("%.2f acre se chhote hataye: %d", a.min_area_ac, n_small)

    # --- 5. output: asal columns + clean_change + area_ac_clean; na badle polygons ki asal geometry
    area_clean = (m.area / ACRE).round(3).to_numpy()
    geom_out = m.geometry.to_crs(src_crs).values
    keep_orig = ~m["_changed"].to_numpy()
    geom_out[keep_orig] = src.geometry.values[m["_src"].to_numpy()[keep_orig]]
    cols = [c for c in src.columns if c != src.geometry.name]
    out = gpd.GeoDataFrame(src.iloc[m["_src"].to_numpy()][cols].reset_index(drop=True),
                           geometry=geom_out, crs=src_crs)
    out["clean_change"] = m["_note"].to_numpy()
    out["area_ac_clean"] = area_clean
    if out_path.exists():
        out_path.unlink()
    out.to_file(out_path, layer=out_path.stem, driver="GPKG", engine="pyogrio")

    # --- QC
    q = out.to_crs(utm).geometry.values
    tree = STRtree(q)
    i, j = tree.query(q, predicate="intersects")
    keep_pairs = i < j
    i, j = i[keep_pairs], j[keep_pairs]
    ov_area = float(shapely.area(shapely.intersection(q[i], q[j])).sum()) if len(i) else 0.0
    before = src.to_crs(utm).area.sum() / ACRE
    after = float(area_clean.sum())
    print(f"\nInput : {len(src):,} polygons, {before:,.1f} acres")
    print(f"Output: {len(out):,} polygons, {after:,.1f} acres  (farq {after - before:+,.1f} acres)")
    print(f"Badle : patti {n_strips:,} | nooks {n_nooks:,} | holes {n_holes:,} | chhote hataye {n_small:,} | "
          f"na badle {int((out.clean_change == 'none').sum()):,}")
    print(f"QC    : invalid {int((~out.geometry.is_valid).sum())} | multipart {int((out.geom_type != 'Polygon').sum())} | "
          f"overlap area {ov_area:.2f} m2 (input mein jo pehle se tha woh bhi is mein)")
    print(f"-> {out_path}  (layer {out_path.stem}, {time.time() - t0:.0f} s)")


if __name__ == "__main__":
    main()
