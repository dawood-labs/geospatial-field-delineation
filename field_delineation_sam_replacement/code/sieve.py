"""Strict directional sieve, the same one the cropstack pipeline applies to both of its classification rasters.

Copied as a standalone file from cropstack/postprocess.py (`apply_strict_directional_sieve`); the pipeline itself
still uses the version in postprocess.py.

What it does
  Phase 1: rasterio's sieve removes every blob smaller than `min_pixel_size` pixels by merging it into its
           neighbouring class.
  Phase 2: any non-target clump that the sieve turned into a target (crop) class is reverted, unless it was fully
           surrounded by target pixels. If it touched NoData or another class, the merge is undone, so the sieve
           never grows a crop field across a real class boundary.

How the pipeline calls it (every crop uses min_pixel_size=20 at 10 m, 1 for Landsat at 30 m; connectivity 4):
  NDVI / time-series map: target_classes = the crop's ndvi_crop_classes (e.g. [1]), nodata_val=255
  static / XGBoost map:   target_classes = [static_crop_label] (e.g. [1]),         nodata_val=None
    (None because every static pixel is a real class; naming the background class as nodata would mask it out
     of the sieve and the whole step would silently do nothing.)

Command line:
  python sieve.py <input.tif> --classes 1 [--min-pixels 20] [--connectivity 4] [--nodata 255 | --no-nodata]
Output: <input>_sieved_p<min-pixels>.tif next to the input (skipped if it already exists).
"""
from __future__ import annotations

import argparse
import gc
import os
from pathlib import Path
from typing import List, Optional, Sequence, Union

import numpy as np
import rasterio
from rasterio.features import sieve
from scipy.ndimage import binary_dilation, generate_binary_structure, label


def _class_membership_mask(data: np.ndarray, class_values: Sequence[int]) -> np.ndarray:
    """Boolean "is this pixel one of these classes" mask (a 256-entry lookup for uint8)."""
    if data.dtype == np.uint8:
        lookup = np.zeros(256, dtype=bool)
        valid = [value for value in class_values if 0 <= int(value) <= 255]
        lookup[np.asarray(valid, dtype=np.uint8)] = True
        return lookup[data]
    return np.isin(data, class_values)


def apply_strict_directional_sieve(
    input_raster_path: Union[str, Path],
    target_classes: List[int],
    min_pixel_size: int = 15,
    connectivity: int = 4,
    nodata_val: Optional[int] = 255,
) -> str:
    """Sieves blobs smaller than `min_pixel_size`, then reverts any merge of a non-target clump into a target class
    unless that clump is fully encapsulated by target pixels -- touching NoData or another class aborts the merge.

    `nodata_val`: 255 for the NDVI/RF map (unclassified pixels are absent); None for the static map, where every
    pixel carries a real class.
    """
    in_path = Path(input_raster_path)
    out_path = in_path.parent / f"{in_path.stem}_sieved_p{min_pixel_size}{in_path.suffix}"

    if out_path.exists():
        print(f"[Skipped] Sieved raster already exists at: {out_path}")
        return str(out_path)

    print(f"Loading categorical map for strict sieving: {in_path.name}")
    with rasterio.open(in_path) as src:
        profile = src.profile
        data = src.read(1)
        if data.dtype != np.uint8:
            data = data.astype(np.uint8)
            profile.update(dtype=rasterio.uint8)

    print(f"Phase 1: base sieve filter (removing blobs < {min_pixel_size} px)...")
    if nodata_val is None:
        sieved = sieve(data, size=min_pixel_size, connectivity=connectivity)
    else:
        valid_mask = data != nodata_val
        sieved = sieve(data, size=min_pixel_size, connectivity=connectivity, mask=valid_mask)
        del valid_mask

    print("Phase 2: enforcing strict topological encapsulation...")
    structure = generate_binary_structure(2, 1 if connectivity == 4 else 2)

    target_originally = _class_membership_mask(data, target_classes)
    not_target = ~target_originally
    del target_originally

    # Pixels the sieve flipped from non-target into a target class.
    changed = not_target & _class_membership_mask(sieved, target_classes)

    # "Bad" neighbours: originally non-target pixels that the sieve did NOT flip. A changed clump touching one of
    # these was merged across a real class boundary.
    bad_neighbours = not_target & ~changed
    del not_target

    touching_bad = binary_dilation(bad_neighbours, structure=structure)
    del bad_neighbours
    touching_bad &= changed

    clump_ids, clump_count = label(changed, structure=structure)
    del changed

    if clump_count:
        bad_clump_ids = np.unique(clump_ids[touching_bad])
        bad_clump_ids = bad_clump_ids[bad_clump_ids != 0]
        del touching_bad
        if bad_clump_ids.size:
            print(f"  -> Reverting {bad_clump_ids.size} illegal edge-merges...")
            is_bad_clump = np.zeros(clump_count + 1, dtype=bool)
            is_bad_clump[bad_clump_ids] = True
            revert = is_bad_clump[clump_ids]
            del clump_ids, is_bad_clump
            np.copyto(sieved, data, where=revert)
            del revert
        else:
            del clump_ids
    else:
        del touching_bad, clump_ids

    if nodata_val is not None:
        np.copyto(sieved, np.uint8(nodata_val), where=(data == nodata_val))
    del data
    gc.collect()

    print("Writing topologically-enforced output to disk...")
    profile.update(driver="GTiff", compress="lzw", tiled=True, blockxsize=256, blockysize=256, bigtiff="YES")
    staging_path = Path(str(out_path) + ".tmp.tif")
    try:
        with rasterio.open(staging_path, "w", **profile) as dst:
            dst.write(sieved, 1)
    except BaseException:
        staging_path.unlink(missing_ok=True)
        raise
    os.replace(staging_path, out_path)
    del sieved
    gc.collect()

    print(f"SUCCESS: sieved raster saved to: {out_path}")
    return str(out_path)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Strict directional sieve (cropstack pipeline).")
    ap.add_argument("raster", help="classification GeoTIFF (single band)")
    ap.add_argument("--classes", type=int, nargs="+", required=True, help="target (crop) class values, e.g. 1")
    ap.add_argument("--min-pixels", type=int, default=20, help="blobs smaller than this are sieved (pipeline: 20)")
    ap.add_argument("--connectivity", type=int, choices=(4, 8), default=4)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--nodata", type=int, default=255, help="NoData value (NDVI map: 255)")
    g.add_argument("--no-nodata", action="store_true", help="every pixel is a real class (static map)")
    a = ap.parse_args()
    apply_strict_directional_sieve(a.raster, a.classes, a.min_pixels, a.connectivity,
                                   None if a.no_nodata else a.nodata)
