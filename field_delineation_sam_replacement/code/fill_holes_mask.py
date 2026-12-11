"""
Fill the holes of a field-number mask without moving any field boundary.

Input: a <...>_mask_ids.tif from polygons_to_mask.py (0 = no field, n = field number).
By DEFAULT only holes that lie inside a single field are filled: a closed patch of empty pixels (4-connected, not
touching the image edge, at most --max-pixels) whose surrounding pixels all belong to ONE field gets that field's
number. This is the rule the person running the work accepted on 2026-11-19. No pixel that already has a field
number is changed, nothing is removed, and ground between two different fields is never filled.
  --between-fields  also fill holes closed in by several fields (tried and rejected 2026-11-19)
  --strip-px N      set empty ground narrower than about 2N+1 px aside first (0 = off, the accepted rule)

Usage: fill_holes_mask.py <mask_ids.tif> <out_prefix> [--max-pixels 8000] [--strip-px 0] [--between-fields]
Writes <out_prefix>_mask_ids.tif, <out_prefix>_mask_binary.tif, <out_prefix>_filled-holes.gpkg
fill_holes(ids, ...) is also imported by aoi_full_mask.py.
"""
import argparse, json
import numpy as np
from scipy.ndimage import label, binary_erosion, binary_dilation, distance_transform_edt

CROSS = [[0, 1, 0], [1, 1, 1], [0, 1, 0]]


def fill_holes(ids, max_pixels=8000, strip_px=0, between=False):
    """Returns (new ids, boolean mask of filled pixels, stats, labels of the patches, owner per label, fields around per label)."""
    empty = ids == 0; r = strip_px
    if r > 0:
        yy, xx = np.ogrid[-r:r + 1, -r:r + 1]; disk = yy * yy + xx * xx <= r * r
        thick = binary_dilation(binary_erosion(empty, disk, border_value=1), disk) & empty
    else: thick = empty
    lab, n = label(thick, structure=CROSS)
    size = np.bincount(lab.ravel(), minlength=n + 1); edge = np.zeros(n + 1, bool); edge[np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))] = True
    _, (iy, ix) = distance_transform_edt(empty, return_indices=True); near = ids[iy, ix]               # nearest field for every empty pixel
    ok = (size <= max_pixels) & ~edge; ok[0] = False; owner = np.zeros(n + 1, ids.dtype); nfields = np.zeros(n + 1, int)
    ring = binary_dilation(thick, np.ones((2 * r + 3, 2 * r + 3), bool)) & ~empty                       # field pixels just around the patches
    _, (jy, jx) = distance_transform_edt(~thick, return_indices=True); ring_lab = lab[jy, jx][ring]; ring_id = ids[ring]
    if len(ring_lab):
        pairs = np.unique(np.stack([ring_lab, ring_id], 1), axis=0); nfields += np.bincount(pairs[:, 0], minlength=n + 1)
    m = lab > 0; pl = lab[m]; pn = near[m]
    if len(pl):
        o = np.lexsort((pn, pl)); pl, pn = pl[o], pn[o]
        cut = np.flatnonzero(np.r_[True, (pl[1:] != pl[:-1]) | (pn[1:] != pn[:-1])]); cnt = np.diff(np.r_[cut, len(pl)])
        for k in np.argsort(cnt): owner[pl[cut[k]]] = pn[cut[k]]                                        # the most frequent nearest field wins
    if not between: ok &= nfields == 1                                                                  # default: only holes inside ONE field
    fill = ok[lab]; out = ids.copy(); out[fill] = owner[lab][fill]
    assert (out[~empty] == ids[~empty]).all()
    st = {"empty_patches": int(n), "holes_filled": int(ok.sum()), "pixels_filled": int(fill.sum()), "inside_one_field": int((ok & (nfields == 1)).sum()),
          "between_2": int((ok & (nfields == 2)).sum()), "between_3_or_more": int((ok & (nfields >= 3)).sum()), "field_pixels_changed": 0}
    return out, fill, st, lab, owner, nfields, size


def main():
    import rasterio, geopandas as gpd, shapely
    from rasterio.features import shapes
    ap = argparse.ArgumentParser(); ap.add_argument("mask"); ap.add_argument("out")
    ap.add_argument("--max-pixels", type=int, default=8000); ap.add_argument("--strip-px", type=int, default=0); ap.add_argument("--between-fields", action="store_true")
    a = ap.parse_args()
    with rasterio.open(a.mask) as ds: ids = ds.read(1); prof = ds.profile; tr = ds.transform; crs = ds.crs
    out, fill, st, lab, owner, nfields, size = fill_holes(ids, a.max_pixels, a.strip_px, a.between_fields)
    with rasterio.open(a.out + "_mask_ids.tif", "w", **prof) as d: d.write(out, 1)
    with rasterio.open(a.out + "_mask_binary.tif", "w", **{**prof, "dtype": "uint8", "nodata": None}) as d: d.write(((out > 0) * 255).astype(np.uint8), 1)
    g = [(shapely.geometry.shape(s), int(v)) for s, v in shapes(np.where(fill, lab, 0).astype(np.int32), mask=fill, transform=tr, connectivity=4)]
    if g: gpd.GeoDataFrame({"given_to_field": [int(owner[v]) for _, v in g], "fields_around": [int(nfields[v]) for _, v in g], "pixels": [int(size[v]) for _, v in g]}, geometry=[s for s, _ in g], crs=crs).to_file(a.out + "_filled-holes.gpkg", driver="GPKG")
    print(json.dumps(st))


if __name__ == "__main__":
    main()
