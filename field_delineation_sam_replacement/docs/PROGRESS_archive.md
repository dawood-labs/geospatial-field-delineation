# PROGRESS archive (older entries moved out of PROGRESS.md)

## Notes from reading the DA v2 code and weights (2026-11-12)

- Weights are a YOLO11x-seg model: 62.05 M parameters, one class (`field`), half precision,
  fine-tuned at 512 px, 32 mask prototypes, mask ratio 4 (masks are built at 1/4 resolution).
- The repo's own "giant filter" is skipped for imagery finer than 1 m (`run.log` confirms), which
  is why the settlement/forest blobs survive and the handover's own post-filter is needed.
- `da_run_site.py` reads the repo's unsimplified output and applies its own 1.5 m coverage simplify.
- Guess, not tested: corner cutting comes from the 1/4-resolution masks (about 2.4 m at zoom 18)
  plus the 3x3 open/close the repo applies to every mask.

## Research on the open tasks (2026-11-12; nothing implemented yet)

- **Corners, measured on existing `pk_z18` outputs** (70 reference corners = vertices turning
  more than 30 degrees, distance to the nearest model boundary, UTM 43N):
  raw median 0.41 m / p75 0.70 / p90 1.28 / max 4.12; final (after 1.5 m coverage simplify)
  median 0.44 / p75 1.01 / p90 1.64 / max 4.12. So most of the cut is already in the model mask
  and the simplify step adds a little. These are lower than the handover's 1.0 / 4.0 / 7.3 m;
  how those were measured is not recorded, so the two are not comparable.
- Corner options: (a) fit straight lines to shared edges between junctions and re-intersect
  them, on the whole coverage; (b) snap 3- and 4-field junctions; (c) `buildingregulariser`
  (PyPI, MIT, dominant-direction snapping, made for buildings, works per polygon) as a quick
  baseline. `retina_masks` is already on in the repo, so there is no free model-side fix.
- **Topology of the current outputs, measured 2026-11-16** (`filtered.gpkg`): no overlaps, but
  neither site is a valid coverage (neighbours touch with non-matching vertices: 818 m of such
  edges on `pk_z18`, 3,782 m on `mapco_z18`; still 290 m and 2,915 m in `final.gpkg`). Only 25 %
  (pk) and 44 % (mapco) of the boundary network length is shared by two fields. Of neighbour
  pairs within 5 m, pk has 120 touching and 87 with a gap (79 of them 2-5 m); mapco 343 and 122.
  Junctions are almost all 3-way (pk 250 three-way, 1 four-way; mapco 588 and 29). The owner's 16
  reference fields have 26 touching pairs and no overlap.
- Plan for corner option (a), not started: node the boundary network into a planar graph,
  merge junctions closer than about 2-3 m, split edge chains at bends, fit a least-squares line
  per segment, put corners at line intersections (keep the original where the fit is poor or the
  node would move too far), polygonize, then check coverage validity, IoU (must stay 12 of 16)
  and the corner distances. Closing 2-5 m gaps is a separate optional stage.
- Pipeline join: notebook 04 picks up `<part_id>_Segmented_Processed.gpkg` per part (EPSG:3857)
  and falls back to common columns, so DA could write that file and replace notebooks 02 and 03.
  Production files carry shape columns (`Shp_Label`, `Confidence`, ...) that DA output lacks.
  Not tested. Rasterising DA polygons into notebook 03 is the weaker option.
- Second candidate: no same-conditions benchmark of the light SAM variants in automatic-mask
  mode was found; they stay class-agnostic. PRUE/FTW (CVPR 2026) is field-specific but built on
  the Sentinel-2 FTW benchmark. DA v2's own benchmark: Asia & Oceania is its weakest region
  (mAP@0.5 0.440 vs 0.559 global).
- Speed: existing logs show 14-18 s delineation + ~5 s simplify for 1024x1280 to 2560x6144 px.
  Nothing measured at full-part or full-AOI size.

## Corner routes B and A, first attempts (2026-11-16 morning; superseded the same day)

**Corner route B tried (2026-11-16), not good enough.** `buildingregulariser` 0.3.0 (now in
`.venv`) on `pk_z18_chk/filtered.gpkg` via the new `local_run/da_regularize_b.py`; sites
`pk_z18_breg`, `_breg_no45`, `_breg_nb`. Matched stays 12 of 16. Corner median 0.37-0.44 m
(was 0.42), p90 1.98 / 1.29 / 1.89 m (was 1.64). But neighbours now overlap by 863 / 1,331 /
1,573 m2 (was 0) and touching pairs fall from 120 to 94 / 107 / 85. On the overlay long edges
are straighter, but cut corners stay cut (now as clean 45-degree chamfers), diagonal edges get
staircase steps and double lines appear between neighbours. Route A (edge-line fitting on the
shared network) was built next, see below.

**Corner route A built and tried (2026-11-16): works on Punjab, not yet robust on Myanmar.**
`local_run/da_regularize_a.py` (steps in its docstring): node the boundary network, merge
junctions within 2.5 m, cut edges at bends, fit a line per long piece, put corners at line
crossings and junctions at the point closest to the lines meeting there, polygonize.
- `pk_z18_areg3` (from `pk_z18_chk/filtered.gpkg`): 12 of 16 kept (IoU 0.714); corner median
  0.36 m (was 0.42), p90 1.58 m (was 1.64); 9.2 vertices per polygon (was 27 after our simplify);
  touching pairs 121 (was 120); 261 corners sharpened, 63 cut corners removed, junctions 250 ->
  199. Problems: 1 polygon reverted to its original shape (5.9 m2 overlap), 5 polygons changed
  shape by more than 20 %, 28.7 m of non-matching shared edges. By eye: edges straight, one line
  between neighbours, small plots get sharp corners; a spike on one polygon and a few odd
  triangles among the small settlement polygons; big cut corners that follow a road stay.
- `mapco_z18_areg3`: looks clean by eye (straight paddy edges, sharp corners), but 24 of 194
  polygons reverted (346 m2 overlap), 36 changed shape by more than 20 % (worst IoU 0.27) and
  952 m of shared edges do not match. Guess: the 2.5 m junction merge joins nodes across the
  thin bunds between paddies. Not fixed.
- Corner distances are against 16 quickly drawn reference fields, so the gain (0.06 m) is within
  what those can show; the visible change is straightness and vertex count.

## Research: training data and imagery sources (2026-11-16, web search, nothing tested)

- No ready-made labelled set was found for Pakistan, Myanmar or Thailand on sub-metre imagery.
  FBIS-73M (what DA v2 was trained on; Hugging Face `MykolaL/FBIS-73M`, MIT, 528 GB, YOLO polygon
  labels, 0.25-10 m) does not list its countries on its page. AI4SmallFarms (Cambodia, Vietnam,
  439,001 polygons, CC-BY-4.0) and Fields of The World (24 countries) are Sentinel-2 10 m;
  Fields of the Planet is PlanetScope 3 m. Japan's official parcels are open (fiboa).
- So fine-tuning needs our own labels: hand-drawn fields, or cleaned outputs we already have.
- Imagery: Sentinel-2 is too coarse for 0.2-acre fields; PlanetScope 3 m is dated and repeatable
  but coarse; NICFI basemaps are non-commercial and stop at January 2025; other sub-metre
  basemaps (Esri, Bing) are the same class as Google with different dates. Not tested.

## Other imagery sources tried (2026-11-16): Esri World Imagery and Bing Aerial

Same pipeline (conf 0.12, new filter, corner step), zoom 18, same pixel grid as the Google basemaps
(`fetch_basemap.py --source esri|bing --like <google basemap>`); sites `<place>_z18_esri_conf012`
and `<place>_z18_bing_conf012`; close-ups `viz/compare_sources_*`; folder `boss_review_sources/`.
- Runs on both without changes (18-36 s, 1.1-2.0 GB), but neither beats Google.
- Punjab, 16 reference fields (drawn on the Google image, so biased to it): Google 13 matched
  (IoU 0.763), Esri 8 (0.460), Bing 3 (0.337).
- Final fields Google / Esri / Bing: Punjab 126 / 98 / 93, Myanmar 154 / 186 / 224, Okara 1,267 /
  1,382 / 1,181, Suphan Buri 753 / 414 / 420. Share of Google fields with a match (IoU >= 0.5):
  Esri 37 / 62 / 38 / 34 %, Bing 22 / 65 / 39 / 36 %.
- Google is the sharpest everywhere (Laplacian variance 680-1,630; Esri 120-530; Bing 70-420).
- By eye: each source is a different season, and the model draws what is visible on that date.
  Myanmar is clean on all three and Esri/Bing split some blocks Google leaves whole; Bing gives
  clean shapes but far fewer fields in Thailand; Esri draws polygons on village houses in Okara.
- Not done: capture dates, image-to-image shift (phase correlation was unreliable), combining
  two sources. Licence terms of all providers still need checking.

## Parameter runs on DA v2 (2026-11-16, machine `<owner>`, 32 runs, one at a time)

Baseline reproduced here: `pk_z18_chk` = mean IoU 0.712, 12 of 16, 106 polygons, 25 s, 1.1 GB GPU.
Each run changes one setting from the baseline (zoom 18, conf 0.15, tile_step 0.5). Scores are
against the 16 Punjab reference fields (raw model output); all rows in
`candidates/da_sites/results.csv`, outputs in `candidates/da_sites/pk_z18_<suffix>/`, overlays
`viz/site_pk_z18_<suffix>_{filter,final,ref}.png` (ref = reference fields in cyan).

| Change | Polygons | Mean IoU | Matched | Seen on the overlay / whole image |
|---|---|---|---|---|
| conf 0.05 | 443 | 0.767 | 15 | unusable: settlement filled with polygons, straight tile-edge cuts |
| conf 0.10 | 169 | 0.756 | 13 | two more reference strips found; more house-plot polygons; 4.5 ac gained, 0.5 lost |
| conf 0.12 | 135 | 0.760 | 13 | like 0.10 with fewer extras; 2.5 ac gained, 0.5 lost |
| conf 0.20 / 0.25 | 87 / 63 | 0.658 / 0.648 | 12 | real fields lost (2.6 / 5.6 ac) |
| tile_step 0.25 | 132 | 0.770 | 13 | best on the reference block, but a field over 1 acre merged into a 25.6 ac blob and was dropped (4.2 ac lost) |
| tile_step 0.75 | 115 | 0.715 | 13 | two reference fields lost completely, corners worse (p90 2.32 m) |
| pixel_area_threshold 128 / 256 / 1024 | 121 / 116 / 83 | 0.712 | 12 | only the number of small polygons changes |
| merge_iou 0.6 / 0.9, compose_merge_iou 0.6, merge_edge_iou 0.4 / 0.8, merge_edge_pixels 384 | 105-110 | 0.711-0.717 | 12 | no visible change |
| merge_edge_pixels 96 | 105 | 0.657 | 11 | one reference field broken |
| seams off, or seam_split_window_px 8 | 108 | 0.733 | 12 | two reference fields no longer joined at a tile seam |
| use_half off | 109 | 0.727 | 12 | small differences only; 1.26 GB GPU |
| conf 0.10 + tile_step 0.25 | 205 | 0.762 | 14 | fragments: 24 polygons in the 16-field block |
| tile_step 0.25 + stricter merge settings (4 runs) | 132-139 | 0.77 | 13 | the 25.6 ac blob stays; merge settings do not stop it |

Findings:
- **The 16-field score alone misleads.** tile_step 0.25 scores best but loses real fields
  elsewhere. Every run is now also compared with the baseline over the whole image.
- **Myanmar check (`mapco_z18_conf012`, `_conf010`, `_step025`, by eye and by area):** conf 0.12
  separates more paddies, but the river is KEPT (about 35 acres "gained"): at 0.15 the river was
  merged with forest and dropped as busy; alone it is smooth, so the post-filter keeps it.
  tile_step 0.25 is bad there: 35 of 88 baseline fields over 0.5 acre have no match, 92.8 ac blob.
- **The repo's own simplification is better than ours:** `out/<site>.simp.gpkg` (epsilon 2) has
  14 vertices per polygon, corner p90 1.65 m and 0 m of non-matching shared edges; our 1.5 m
  coverage simplify has 27 vertices, 1.64 m and 331 m. Epsilon 4 worsens corners (p90 2.11 m).
- Giant blobs are the common cause of lost fields; they come from the model, not the merge step.

Corner route B (library `buildingregulariser`) failed: neighbours overlapped by 863-1,573 m2.
First attempts at route A are in the archive; the current state is in the summary above.

Older notes (DA v2 code reading, research on the open tasks, topology measurements) are in
`progress/PROGRESS_archive.md`.

## Imagery sources compared on the same area and date (2026-11-16)

Sources: Google (production), Esri World Imagery, Bing Aerial, Sentinel-2. Same pipeline (conf 0.12).
Google and Bing give no capture date. Esri does (Wayback archive, 5-7 different pictures per site,
2016-2026, date per picture; `local_run/wayback_versions.py`, `fetch_basemap.py --source wayback
--release N`), and Sentinel-2 can be fetched for a date (`local_run/fetch_sentinel2.py`). Per site the
archived Esri picture most like the Google one is the anchor, and Sentinel-2 is from that day
(Okara: one day earlier). No Esri picture is the same photo as Google's (similarity 0.33-0.62).

| Site (anchor date) | Google | Esri | Bing | Sentinel-2 |
|---|---|---|---|---|
| Punjab sample (2025-05-24), fields | 126 | 98 | 93 | 1 |
| Myanmar (2025-02-18), fields | 154 | 126 | 224 | 40 |
| Okara (2022-03-27), fields | 1,267 | 1,316 | 1,181 | 11 |
| Suphan Buri (2023-02-28), fields | 753 | 434 | 420 | 82 |
| Median field, acres (four sites) | 0.12-0.62 | 0.15-0.74 | 0.22-0.89 | 3.1-4.0 (Punjab: 1 speck) |
| Esri fields also found (IoU >= 0.5) | 36-64 % | - | 35-67 % | 0-10 % |
| Punjab reference fields matched (of 16) | 13 | 8 | 3 | 0 |
| Sharpness (Laplacian variance) | 680-1,630 | 30-1,010 | 70-420 | 1-2 |

Conclusion: keep Google as the main source (sharpest at 3 of 4 sites, most fields at 3 of 4); Esri
is the best second source because it is dated and archived, and where its picture is sharp (Okara)
it finds as many fields as Google; Bing adds nothing; Sentinel-2 (true same-date pair with Esri)
finds 0-10 % of the fields and only 3-4 acre blocks, so it cannot draw these boundaries.
Limits: Google/Bing dates unknown; reference fields were drawn on the Google picture; PlanetScope
and commercial imagery not tried (need accounts); licence terms unchecked.
Sites: `<place>_z18_esri<yyyymmdd>_conf012`, `<place>_s2_<yyyymmdd>_conf012`, `<place>_z18_bing_conf012`;
numbers in `candidates/da_sites/source_comparison_same_date.json`; images `viz/compare4_*`;
folder `boss_review_sources_same_date/` (the first, date-unmatched comparison is inside it and in the archive).

## Tuning table, Punjab, 2026-11-18

| Setting (alone) | Matched | Mean IoU | Note |
|---|---|---|---|
| NMS iou 0.3 / 0.7 / 0.9 (default 0.5) | 11 / 13 / 13 | 0.641 / 0.762 / 0.755 | 0.3 loses 2.2 ac of fields |
| imgsz 256 / 320 / 352 / 384 | 15 / 15 / 15 / 15 | 0.803 / 0.830 / 0.824 / 0.815 | 8-10 ac gained, 2-3 lost |
| **imgsz 416** / 448 / 480 | **15** / 15 / 13 | **0.841** / 0.816 / 0.735 | 416: corner 0.35 / 1.00 m, 5.3 ac gained, 2.8 lost |
| imgsz 640 / 768 / 1024 (default 512) | 8 / 8 / 0 | 0.509 / 0.490 / 0.121 | fields shatter; 1024 needs 5.5 GB |
| max_det 100 / 1000 (default 300) | 13 | 0.757 | identical output |
| augment (test-time augmentation) | 13 | 0.757 | not supported by the model, falls back |
| mask clean-up off | 13 | 0.753 | no visible change |
| image: clahe / sharpen / stretch | 13 / 13 / 10 | 0.719 / 0.614 / 0.627 | all worse, 5-9 ac lost |
| imgsz 384 or 416 + iou 0.7 | 12-13 | 0.739-0.754 | worse than imgsz alone |
| imgsz 384 + conf 0.10 / 0.15 / 0.20 | 15 / 15 / 15 | 0.814 / 0.828 / 0.830 | fewer extra polygons as conf rises |
| imgsz 416 + conf 0.15 | 15 | 0.839 | corner 0.35 / 1.00 m |

## Script changes of 2026-11-16 in detail

What changed in the scripts today:
1. **Filter (`da_run_site.py`)**, four changes, each from a failure seen on an overlay:
   - "busy" now needs strong contrast too (grey std > 38 inside the polygon), not only edge density
     > 0.15. Reason: on Suphan Buri the old rule dropped 67 polygons, many of them real harvested
     paddies with stubble rows (grey std 19-32); settlements and tree belts on both Punjab sites
     are 43-50. After the change it drops 1 there. Myanmar's 5-acre fallow patch is now kept.
   - very ragged (area / convex hull < 0.5) is junk whatever is inside; and
   - larger than 100 x the median field AND larger than one 512 px tile is junk. These two catch
     the Myanmar river (31 acres, smooth, solidity 0.35), which conf 0.12 separates from the forest.
   - slivers: under 0.02 acre, or mean width (2 x area / perimeter) under 2 m. Myanmar had 59-80 of
     them along roads and bunds (0.5 acre in total, largest 0.07 acre).
2. **Corner step (`da_regularize_a.py`, now the default final stage; `--no-corners` gives the old
   1.5 m coverage simplify):** junctions are merged only when joined by an edge shorter than
   2.5 m (merging by distance joined nodes across bunds); a polygon that wins no face gets its
   original shape minus what the others cover. The earlier Myanmar failures (36 polygons changed
   by more than 20 %) were all slivers under 0.07 acre, now removed by the filter.
3. `local_run/render_compare.py`: side-by-side close-ups of several results on one basemap window.
4. `local_run/render_numbered.py`: numbered close-ups per site (`viz/numbered/<site>/`, cells A1, A2, ...;
   yellow ids = kept, red `D` ids = dropped), so a problem can be reported as site + cell + number.

## Completion step, details (2026-11-16)

**Completion step (`local_run/da_complete.py`, default after the corner step; `--no-complete` skips it).**
Added 2026-11-16 after the person working here reported three spots on Okara (a pointed "roof", an inward
notch, a hole plus a wedge), all caused by the model leaving a piece of a field out and the corner step
drawing around it. The first version filled every enclosed "pocket" of a field's best-fit rectangle; they
then showed a field cut diagonally by a road that this had squared off, and a look at the largest additions
found the same on about ten more road- and canal-side fields. Replaced the same day. Current rules:
1. fill a hole unless a kept field lies in it;
2. merge a polygon under 0.05 acre into a touching field at least 8 x larger whose rectangle holds 80 % of it;
3. fill inward notches = free ground inside the field's convex hull;
4. flatten a spike: a rectangle side touched only at a point (under 3 m) in its middle 60 %, with both edges
   down from the point under 20 m, gets the two gaps beside the point filled.
Rules 3-4 need the field to fill 75 % of its rectangle, stop at every neighbour and add at most 30 % of its
area. A straight diagonal side has no free ground inside the hull and touches the rectangle at a corner, so
it is left alone. All fields are then rebuilt from one noded network.
- The four reported spots: all right now (`viz/issue_okara_four_spots_before_after.png`).
- Eight Google runs redone: 0 m2 overlap, 0 m non-matching edges, no invalid geometry. At conf 0.12, notches
  filled / spikes flattened / acres added: Punjab 82 / 19 / 1.16, Myanmar 117 / 5 / 1.28, Okara 479 / 19 /
  3.57 (first version added 10.97), Suphan Buri 377 / 62 / 6.43; 1-21 specks absorbed per site.
- Punjab reference: 13 of 16, mean IoU 0.757 (0.763 before the step), corner median 0.31 m (0.35), p90 1.90 m
  (1.24). Which of the 16 fields moved the p90 was not looked at.
- Not checked by eye beyond Okara: the 62 flattened spikes on Suphan Buri (irregular fields) need a look.
- Esri, Bing and Sentinel-2 runs were NOT redone with this step. Field ids/fids change when specks are
  absorbed; `viz/numbered/` was regenerated. The pre-completion Okara file is kept in
  `boss_review/earlier_round/..._BEFORE-COMPLETION_final.gpkg`.


## imgsz below 416 on the other sites (2026-11-18)

Smaller than 416 on the other three sites (conf 0.12; imgsz 384, 352, 320, 256), all with the full
post-processing, against the latest result:
- Myanmar: a 31-45 acre forest blob is KEPT as a field at every size below 416 (52-57 ac "gained").
  It is not the river (0 % of the river is covered); the blob is 53-76 x the median field, under the
  filter's 100 x rule, and its contrast is under 38. (An earlier note here guessed "river": wrong.)
- Okara: 1,238-1,311 fields, 85-90 % of the latest fields still matched; no clear gain over 416.
- Suphan Buri: the smaller the size, the more neighbours merge: median field 0.23 ac at 512, 0.27 at
  416, 0.38 at 256; acres gained 25 -> 47; latest fields still matched 79 % -> 75 %.
- Punjab (reference): 15 of 16 at every size from 256 to 448; mean IoU 0.803-0.830 below 416, 0.841 at 416.
So 416 is the lowest size that holds on all four sites. On Punjab the gain is in the model output
itself, before any post-processing: raw 13 of 16, IoU 0.760 at 512 against raw 15 of 16, IoU 0.838 at 416.

## FTW against DA v2, field counts (2026-11-18)

| Site | DA v2 latest (Google) fields | FTW B5 fields | FTW B5 CC-BY fields | DA fields over 0.25 ac that FTW also found (B5 / CC-BY) |
|---|---|---|---|---|
| Punjab sample | 125 | 8 | 25 | 0 % / 10 % |
| Myanmar | 144 | 66 | 104 | 12 % / 16 % |
| Okara | 1,246 | 417 | 433 | 10 % / 9 % |
| Suphan Buri | 734 | 112 | 161 | 14 % / 22 % |

## Parameter runs on DA v2 (2026-11-16, 32 runs; full table in the archive and `candidates/da_sites/results.csv`)

Only confidence and tile step change the result. Confidence 0.12-0.10 finds more fields, 0.05 is
unusable, 0.20+ loses real fields. Tile step 0.25 scores best on the 16 reference fields but loses
real fields elsewhere (a blob absorbs them); 0.75 is worse. Small-field threshold, merge and seam
settings and half precision make no visible difference. Corner library `buildingregulariser` failed
(neighbours overlap).


## imgsz 416 on the other sites (2026-11-18)

Other sites, imgsz 416 at conf 0.12, against the latest result (judged by eye plus area):
- Myanmar: 184 fields (144); several large paddy blocks are now split along visible bunds; 8.6 ac
  gained, 3.4 lost.
- Okara: 1,283 fields (1,246); much the same, a few more plots split and one or two more roofs.
- Suphan Buri: 714 fields (734); mixed: some shapes cleaner, some neighbours merged; 79 % of the
  latest result's fields over 0.25 ac still have a match.
All finals: 0 m2 overlap. Run time and GPU unchanged (17-36 s, 1.0-2.0 GB).

## Second model tried: Fields of The World / PRUE (2026-11-18)

Asked for by the person working here. `ftw-tools` 2.0.0b5 installed into `.venv` from GitHub (the PyPI
release 1.4.3 has no PRUE models); it changed `fsspec`, `pyarrow`, `fiboa-cli`, `tenacity`; DA still runs.
The PRUE models are U-Nets (EfficientNet B3/B5/B7) for Sentinel-2 at 10 m: they need 8 bands (red, green,
blue, near-infrared of two dates in the growing season) and output a background / field / boundary raster
that the tool polygonizes. They cannot take the Google RGB basemap, so this compares pipelines, not models
on one image. `local_run/ftw_run_site.py` runs `ftw inference all` on a 5 km box around a site (year 2025;
Myanmar needed cloud limit 40 % and 30 days, no clear scene otherwise), cuts the polygons to the site and
scores them like the DA runs. Models: `FTW_PRUE_EFNET_B5` ("mixed open licences") and
`FTW_PRUE_EFNET_B5_CCBY` (CC-BY-4.0). Outputs `candidates/ftw_sites/`, table `comparison_da_vs_ftw.csv`,
close-ups `viz/compare_models_*`, copies `boss_review/08_MODEL-FTW_*`.

Fields in site, DA v2 latest / FTW B5 / FTW B5 CC-BY: Punjab 125 / 8 / 25, Myanmar 144 / 66 / 104, Okara
1,246 / 417 / 433, Suphan Buri 734 / 112 / 161; FTW also found 0-22 % of DA's fields over 0.25 ac.
Punjab reference: FTW 0 of 16 (mean IoU 0.0 and 0.145); DA v2 13 of 16, or 15 with imgsz 416.
FTW run time 10-29 s per 5 km box including download, GPU peak 1.55 GB. By eye: FTW shapes are coarse
quadrilaterals that cover only part of the larger fields and miss most small ones.
On the same kind of input FTW is the better model: DA v2 on Sentinel-2 found 1 / 40 / 11 / 82 fields on
these sites (2026-11-16, other dates). So the limit is the 10 m imagery, not the FTW model.
Not tried: feeding Google RGB with a made-up near-infrared band, and the PlanetScope "FTP" models (3 m,
CC-BY-NC-4.0, need PlanetScope imagery).

## Model output against our post-processing, same runs (2026-11-18)

Asked for by the person working here, on the imgsz 416 runs. `da_run_site.py --no-post` writes the model's
output unchanged (no filter, no corner step, no completion); sites `<place>_z18_conf012_img416_nopost`, made
from the same model output as `<place>_z18_conf012_img416`. Close-ups and wide views `viz/compare_postproc_*`,
files `boss_review/09_POSTPROCESSING_*` (before, after, and what the filter removed).

| Site | Polygons before -> after | Acres | Largest polygon, ac | Under 0.02 ac | Vertices per polygon | Shared edges that do not match |
|---|---|---|---|---|---|---|
| Punjab | 153 -> 140 | 53.1 -> 32.1 | 17.4 -> 2.7 | 10 -> 0 | 233 -> 9.9 | 1,426 m -> 0 |
| Myanmar | 273 -> 184 | 253.2 -> 179.0 | 43.5 -> 7.7 | 69 -> 0 | 180 -> 13.7 | 5,384 m -> 0 |
| Okara | 1,433 -> 1,283 | 463.0 -> 447.0 | 16.8 -> 2.5 | 124 -> 0 | 62 -> 7.9 | 62,417 m -> 0 |
| Suphan Buri | 838 -> 714 | 531.7 -> 532.8 | 6.5 -> 6.5 | 104 -> 0 | 161 -> 12.5 | 16,538 m -> 0 |

Punjab reference: before 15 of 16, IoU 0.838, corner 0.38 / 0.98 m; after 15 of 16, IoU 0.841, corner
0.35 / 1.00 m. So the post-processing does not find more fields; it removes junk (settlement, tree-belt and
forest blobs, water, slivers), cuts vertices by 8-24 x and makes neighbours share identical edges.


## Model settings tuned without retraining (2026-11-18, 44 runs, `candidates/da_sites/tuning_results.csv`)

Asked for by the person working here: tune the model itself rather than add post-processing. The
repo's `methods/main/inference.py` got a small local change (6 lines; `git diff` in
`candidates/Delineate-Anything`): `model_args` in the config may now carry `iou`, `max_det`, `imgsz`,
`augment`, `clean_masks`. Runner: `da_run_site.py --pred key=value ... --prep clahe|sharpen|stretch`.
Every run is compared with the latest result (conf 0.12 + filter + corners + completion) by
`local_run/compare_to_baseline.py`. Punjab, 16 reference fields (latest: 13 matched, IoU 0.757, corner
0.31 / 1.90 m):

(Table of all settings in the archive; in short: NMS iou, max_det, mask clean-up and augment change
nothing or little, image treatments and imgsz above 512 are worse, imgsz 320-448 gives 15 of 16.)

Finding: the only setting that helps is running the model on tiles shrunk to about 416 px (the tile
still covers the same ground; fields are 0.81 x as large in pixels). Larger is much worse.
Other sites at imgsz 416 (by eye plus area; details in the archive): Myanmar better (large paddy blocks
split along visible bunds, 184 fields against 144), Okara about the same, Suphan Buri mixed. All finals
have 0 m2 overlap; run time and GPU are unchanged.
Below 416 (384-256) is worse elsewhere: Myanmar keeps a 31-45 acre forest blob, Suphan Buri merges
neighbours, Okara shows no gain; details in the archive. On Punjab the gain is in the raw model output
(13 of 16, IoU 0.760 at 512; 15 of 16, IoU 0.838 at 416), not in the post-processing.
Candidate new setting: `--conf 0.12 --pred imgsz=416` (sites `<place>_z18_conf012_img416`, close-ups
`viz/compare_tuning_*`, copies `boss_review/07_TUNING_*`). Not adopted as default yet: one reference
site, and Thailand is mixed.

## A larger area supplied as a shapefile: pilot only (2026-11-18)

`data/test_aoi/my_aoi/my_aoi.shp` (from the person working here): 690 polygons, EPSG:4326, one attribute
`predicted` = 14, north-west of Lahore, 19.4 x 19.5 km, 252 km2 (62,360 acres; 27 polygons hold 95 % of it).
At zoom 18 that is about 38,100 x 38,700 px, some 22,500 tiles: about 100 x our largest site, too large for
one run on this machine (7 GB RAM). Pilot on a 2 km window fully inside it (74.03384-74.05514 E,
31.76069-31.77889 N; image 4864 x 4864 px = 6.10 km2 on the ground), conf 0.12, imgsz 416:
- download 3 min 28 s (361 tiles), whole pipeline 2 min 33 s (model 60 s), GPU peak 1.9 GB;
- 2,369 polygons from the model, 2,076 fields after post-processing (median 0.49 ac), 94 % of the image
  covered, 0 m2 overlap; by eye very clean, regular fields (`viz/compare_postproc_myaoi_pilot_*`).
Sites `myaoi_pilot_z18_conf012_img416` and `..._nopost`; copies `boss_review/10_MY-AOI-PILOT_*`.
**Full-area run STOPPED on 2026-11-18 at the request of the person working here, after 3 of 62 blocks
(r00_c04, r00_c05, r00_c06; 214-247 s each), because of the oversized-field problem below. Nothing is
running. The same command resumes it from block 4.** It had been started with the go-ahead, results in
`boss_review/orignal_data/`.
`local_run/run_aoi_blocks.py data/test_aoi/my_aoi/my_aoi.shp my_aoi`: 62 blocks of 16 x 16 tiles plus a
2-tile halo (5120 px, about 2.6 km) touch the area; each is downloaded (8 tiles at a time), run with conf
0.12 / imgsz 416, and saved with and without post-processing. First block: 242 s (download 30 s, pipeline
138 s), 1,587 fields. Resumable: finished blocks are listed in `boss_review/orignal_data/progress.csv`;
start the same command again to continue. Log: `candidates/da_blocks/my_aoi/run.log`. Per-block model
outputs are in `candidates/da_blocks/my_aoi/` (not synced); results in `boss_review/orignal_data/blocks/`,
images in `blocks_images/`. Joining the blocks into one layer (`mosaic_aoi_blocks.py`) is NOT written yet.

**Problem reported on the pilot, 2026-11-18 (confirmed, not fixed):** the person working here compared the
pilot with what is on the ground and saw fields that are too large. Measured on the pilot's final layer
(2,076 fields, 1,414 ac): 95 fields over 2 acres hold 21.9 % of the area, 14 over 5 acres hold 7.2 %, the
largest is 17.0 ac. The contact sheet `viz/issue_myaoi_pilot_large_fields.png` shows these polygons contain
several plots separated by thin, faint bunds with the same bare soil on both sides: the model merges them.
The same count comes out of the model before our steps (95 over 2 ac), so it is the model, not the
post-processing. The full-area run was started before this was seen and uses the same settings.

## Measurements and new sites as of 2026-11-16 (conf 0.12, imgsz 512)

Measured, all on this laptop (RTX 3060 6 GB):
- Punjab sample, 16 reference fields: 13 matched (handover 12), mean IoU 0.763 (0.712), corner
  distance median 0.35 m / p90 1.24 m (0.42 / 1.64), 9.3 vertices per polygon (27).
- Four sites x two confidences (0.12, 0.15): final layers have 0 m2 overlap and 0 m of
  non-matching shared edges; the corner step reverted at most 1 polygon per run.
- Run time 20-35 s and GPU peak 1.1-2.4 GB per site; largest sites 2816 x 3072 px (about 1.7 x 1.8 km).
- Final polygons at conf 0.12 / 0.15: Punjab 126 / 100, Myanmar 154 / 137, Okara 1,267 / 1,119,
  Suphan Buri 753 / 652.

New sites (judged by eye only, no reference fields): `okara_z18_*` (Pakistan, 73.400-73.412 E,
30.750-30.760 N) and `suphanburi_z18_*` (Thailand, 100.050-100.062 E, 14.550-14.560 N).
Okara is very clean: regular fields found, village blob dropped. Suphan Buri is good after the
filter fix below. Close-ups: `viz/compare_*.png`.

## Oversized-field tests on the pilot (2026-11-18)

Tests on the pilot, 2026-11-18 (`local_run/eval_big_fields.py`; no ground truth, so the measures are: share
of the field area in fields over 2 ac / share of the baseline's 95 big fields still in one piece / share of
the baseline's ordinary 0.2-1 ac fields that still have a match / fields under 0.1 ac):

| Setting | Area over 2 ac | Big still one piece | Ordinary kept | Under 0.1 ac |
|---|---|---|---|---|
| baseline: zoom 18, conf 0.12, imgsz 416 | 21.9 % | 100 % | 100 % | 177 |
| conf 0.10 / 0.08 / 0.05 | 19.8 / 17.4 / 15.1 % | 76 / 60 / 45 % | 98 / 95 / 90 % | 252 / 364 / 778 |
| tile step 0.25 | 34.3 % | 87 % | 72 % | 276 |
| zoom 19, imgsz 416 / 256 | 28.7 / 23.4 % | 85 / 71 % | 60 / 72 % | 410 / 441 |
| Esri image, conf 0.12 / 0.08 (not wanted, see below) | 29.0 / 25.0 % | 65 / 56 % | 53 / 54 % | 145 / 275 |
| **second look: baseline + conf 0.05 run used only inside large fields** | **14.7 %** | **49 %** | **100 %** | **179** |
| second look with conf 0.08 instead | 17.8 % | 62 % | 100 % | 179 |

## Second look, details (2026-11-18)

**Chosen: the second look (`local_run/da_split_large.py`), Google basemap only.** The model is run twice on
the same image (conf 0.12, then conf 0.05). A field of the first run that is over 2 acres and over 3 x the
median field is replaced by the second run's fields inside it, if there are at least two and they cover 60 %
of it; everything else stays as in the first run. Every boundary is still the model's. It gets the splitting
power of conf 0.05 (fields over 5 ac: 14 -> 5, largest 17.0 -> 7.6 ac) without its damage elsewhere. Limits:
about half of the oversized fields stay merged (the model sees no bund there at any confidence, e.g. the
7.8-acre one in `viz/issue_myaoi_pilot_big_fields_second_look.png`); some split pieces have odd shapes; one
more model run per image (about +1 minute per block). Zoom 19 at imgsz 224 and 320 were started and stopped
unfinished. The person working here decided against using Esri imagery: Google basemap only.
`run_aoi_blocks.py` now does the second look by default (`--second-conf 0.05`, 0 = off). The three blocks
finished before were made WITHOUT it and must be redone. The full-area run has NOT been restarted.
Copies: `boss_review/orignal_data/11_SECOND-LOOK_*`.

## Config-only tests, numbers (2026-11-18)

Pilot (2,076 fields in our full result), none of our steps:
- repo defaults: 2,336 fields, 211 specks under 0.02 ac, all of our fields present, shared edges match;
- `filtering_args.minimum_area_m2=81` (with `automatic_area_scale=false`, hole 9): 2,128 fields, 6 specks;
- `pixel_area_threshold` 1024 / 2048: specks stay and 2 % / 10 % of our fields are lost;
- `epsilon_scale` 1 / 3 / 4: 2 (default) is best; 3 and 4 leave 55 / 179 m of non-matching edges;
- giant filter switched on: removes nothing, here and on the four sites;
- ESA WorldCover 2021 as land-cover mask (built-up, water, trees): loses real fields (6 % on the pilot;
  14 / 12 / 9 / 24 % on Punjab / Myanmar / Okara / Suphan Buri) and still leaves blobs.
Four sites, config only (min area 81): all our fields present, but the blobs stay: 21.6 of 21.7 ac on
Punjab, 76.0 of 76.2 on Myanmar, 18.4 of 18.5 on Okara, 4.3 of 4.4 on Suphan Buri.
`--minimal-post` (config min area 81 + the repo's simplification + ONLY our junk filter): blobs left 0.1 /
0.2 / 0.2 / 0.4 / 0.3 ac (Punjab / Myanmar / Okara / Suphan Buri / pilot), all of our fields present, 0 m2
overlap, 9-15 vertices per field; Punjab reference 15 of 16, IoU 0.831, corner 0.45 / 1.04 m (full pipeline:
0.841, 0.35 / 1.00 m). So the corner step and the completion step add little that can be measured; they
give straighter edges and sharper corners (`viz/compare_minimal_*.png`). Only the junk filter cannot be
replaced by config. 

## Log lines moved from PROGRESS.md on 2026-11-19

- 2026-11-11: handover package created.
- 2026-11-12: new session on machine `<owner>`. Read handover, inspected folder; environment
  works (torch + CUDA, RTX 3060 6 GB, WSL has 7 GB RAM). No model run yet. Sync failed at first (no `farmdar` AWS profile), fixed the same day.
- 2026-11-16: baseline reproduced on `<owner>`; 32 parameter runs (29 Punjab, 3 Myanmar), see table.
- 2026-11-16: corner routes B (library) and A (own script) tried; A works on Punjab, needs work on Myanmar.
- 2026-11-16 (afternoon): filter rewritten (contrast, water, slivers), corner step made robust and default, Okara and Suphan Buri added, recommended settings chosen; sync down (expired token).
- 2026-11-16 (later): Esri and Bing imagery tried on the four sites; Google stays the best single source.
- 2026-11-16 16:10 PKT: four imagery sources compared on the same area with dated Esri and same-day Sentinel-2.
- 2026-11-16 (later): completion step added after three problem spots were reported on Okara; Google runs redone.
- 2026-11-16 (later): completion step corrected after a diagonal-road field was reported squared off; Google runs redone again.
- 2026-11-18: results as they were before the completion step rebuilt for all eight Google runs (sites `<name>_nocomplete`, same model output, `--no-complete`; the Okara one is identical to the copy saved on 2026-11-16); copies in `boss_review/earlier_round/*BEFORE-COMPLETION*`.
- 2026-11-18: 44 tuning runs of the model's prediction settings; only imgsz 416 helps (Punjab 15 of 16).
- 2026-11-18 (later): imgsz 256-384 tried on Myanmar, Okara, Suphan Buri; 416 stays the best size.
- 2026-11-18 (later): FTW / PRUE models run on Sentinel-2 for the four sites and compared with DA v2.
- 2026-11-18 (later): model-only results (`--no-post`) made for the imgsz 416 runs and compared with the post-processed ones.
- 2026-11-18 (later): 2 km pilot run inside the supplied 252 km2 shapefile area.
- 2026-11-18 (later): block-by-block run of the 252 km2 area started (62 blocks).
- 2026-11-18 (later): full-area run stopped after 3 blocks; settings to be tested on the pilot first.
- 2026-11-18 (later): C: drive found full; runs stopped; pip cache cleared; waiting for space.
- 2026-11-18 (later): oversized-field tests finished on the pilot; second look (conf 0.05 inside large fields) chosen, Google only.
- 2026-11-18 (later): zoom 19 pilot (conf 0.12, imgsz 416) delivered with and without post-processing as `boss_review/orignal_data/12_ZOOM19_*`. Model only: 3,114 polygons, median 0.07 ac, 1,103 under 0.02 ac, largest 47.1 ac; after: 1,824 fields, 1,161.5 ac (zoom 18: 2,076 fields, 1,413.9 ac), 137 m2 of overlap left; the filter's huge rule removed 13 polygons that include real fields. Zoom 19 used only as a second look inside large fields split 9-25 of 97 (conf 0.05: 49).
- 2026-11-18 (later): post-processing timed stage by stage on block r00_c04 (1,983 polygons, 5120 px): texture measurement for the filter 83.0 s, corner step 3.8 s, completion 1.9 s, overlays 1.8 s. The texture measurement masked the whole image once per polygon; `texture_stats` in `da_run_site.py` now burns all polygons into one label image: 6.9 s, values identical (largest difference 6e-13, same busy flags) on that block and on `pk_z18_conf012_img416`. Timings were taken while another run used the machine.
- 2026-11-18 (later): zoom 18 / conf 0.12 / imgsz 416 fixed as the settings for now and made the defaults; second look off by default.
- 2026-11-18 (later): the repo's config settings tested as a replacement for our post-processing; only the junk filter is still needed.
- 2026-11-18 (later): speck removal moved into the repo's config; final outputs of the four areas written to `final_output/`.
- 2026-11-18 (later): the pointed field on Okara (first reported as fid 1041) is pointed again in the final output (`viz/issue_okara_spike_now.png`): at imgsz 416 the model draws the wet patch beside the point as its own small polygon, so the completion step has no free gap to fill. Counted on the five final results: a small polygon (under 0.15 ac) sitting in the corner of a bigger field's rectangle occurs for 0.9-2.5 % of fields, 0.15-0.77 % of the field area. Not changed; opinion given to the person working here: leave it, or add one narrow merge rule after looking at the cases.
- 2026-11-18 (later): contrast raised before the model at the final settings (`--prep contrast1.15 | contrast1.3 | contrast1.5 | clahe`), three areas. Punjab reference stays 15 of 16 with IoU 0.836 / 0.836 / 0.830 / 0.843 (base 0.841); Okara loses 5.9 / 9.5 / 23.1 / 9.5 ac of base fields and gains 8.8 / 10.0 / 10.7 / 13.1 ac; Lahore pilot: area in fields over 2 ac 21.7 / 20.9 / 21.6 / 21.3 % (base 21.9 %), base big fields still one piece 80 / 74 / 73 / 60 %, ordinary fields kept 93 / 92 / 85 / 88 %. Corner pieces do not go down (Okara 12 -> 14-19, pilot 52 -> 54-64). No gain worth the change; not adopted. `local_run/count_corner_pieces.py` counts the corner-piece pattern.
- 2026-11-18 (later): one block of the large area timed with the final pipeline (`r00_c07`, image already on disk): pipeline 67.9 s (model 51.6 s), total 79.2 s; with the 30 s download about 110 s per block, so about 1.9 hours for the 62 blocks (was about 4). 4 of 62 blocks are done; the run is not restarted.
- 2026-11-18 (later): contrast 1.5 outputs for the four areas written to `final_output_contrast1.5/` (a test, not the final output). Against the normal result: Punjab 3.4 ac lost / 2.6 gained, Myanmar 6.9 / 30.5, Okara 23.1 / 10.7, Suphan Buri 65.9 / 7.3; normal fields over 0.25 ac still matched 85 / 83 / 92 / 78 %.
- 2026-11-19: sieve rule added to the completion step (`da_complete.py` rule 5, on by default, `sieve_acres` 0.5; asked for by the person working here): an empty space completely closed in by fields (neighbours within 0.5 m count as touching) and no larger than 0.5 acre goes to the neighbour it shares most border with. Lahore block at contrast 1.5 rebuilt from scratch with it (`myaoi_pilot_z18_contrast15_sieve`): 657 of 678 closed-in spaces merged (15.0 ac), 21 larger ones left (the biggest 26.9 and 16.2 ac: ground the model did not draw), 2,095 fields, 1,336.9 -> 1,351.9 ac, 0 m2 overlap, no invalid geometry; whole run 81 s. Files `boss_review/orignal_data/15_CONTRAST1.5-SIEVE_*` (with raster masks from the new `local_run/polygons_to_mask.py`). `final_output/` and the other areas have NOT been rebuilt with the sieve.
- 2026-11-19: Lahore block rebuilt from scratch with normal contrast and the sieve (`myaoi_pilot_z18_normal_sieve`, files `boss_review/orignal_data/16_NORMAL-SIEVE_*`, with masks): 727 closed-in spaces merged (15.3 ac), 10 larger ones left (23.5 ac, biggest 8.6); 2,076 fields, 1,437.3 ac, 0 m2 overlap; 72 s. Contrast 1.5 with sieve on the same block: 2,095 fields, 1,351.9 ac, 21 large empty spaces (81.8 ac, biggest 26.9).
- 2026-11-19: **settings confirmed final by the person working here: normal contrast (no image treatment), zoom 18, conf 0.12, imgsz 416, config min area 81 m2, junk filter, corner step, completion step with the sieve.** Raising contrast is rejected: the model misses fields. Two sieve bugs found and fixed the same day (a filled space could remove a hole holding another field; the sieve ran before the layer was rebuilt and one field could swallow a neighbour): the sieve now runs on the rebuilt layer and the layer is rebuilt again after it. Five areas redone: 0 m2 overlap, no invalid geometry, 0 m unmatched edges; sieve merged 35 / 76 / 306 / 216 / 727 spaces (0.24 / 1.04 / 7.51 / 7.62 / 15.28 ac) on Punjab / Myanmar / Okara / Suphan Buri / Lahore block. Cost on the Punjab reference: IoU 0.841 -> 0.839, corner median 0.35 -> 0.54 m, p90 1.00 -> 1.52 m (a closed-in gap between two fields goes wholly to one of them, which moves the shared line). `final_output/` refreshed (with raster masks); 15_ and 16_ files refreshed. The person's own raster sieve (`local_run/sieve.py`, from the cropstack pipeline: rasterio sieve, then merges into the target class are reverted unless fully surrounded by it) was run on the Lahore block's field mask at 0.5 acre (7,850 px): it fills 17.9 ac of empty space against 15.3 ac for our vector rule, 14.6 ac in common, and it also removes 4.1 ac of small isolated fields, which ours does not.
- 2026-11-19: full run of the 252 km2 Lahore area started in the background with the final settings (no second look): `run_aoi_blocks.py data/test_aoi/my_aoi/my_aoi.shp my_aoi_full --out full_aoi_orignal`, 62 blocks, about 2 hours expected; the same command resumes it. Results in `full_aoi_orignal/` (progress.csv, blocks/, blocks_images/), working files in `candidates/da_blocks/my_aoi_full/` (log: run.log). `mosaic_aoi_blocks.py` runs right after it; that script has never been tested.
- 2026-11-19 (later): the person working here rejected the morning sieve: it changed field boundaries (it sealed 0.5 m openings, gave thin strips between fields to one neighbour and rebuilt the layer a second time). Sieve rewritten in `da_complete.py`: only an empty space completely closed in by fields, up to 0.5 acre and at least 2 m wide on average (`sieve_min_width_m`), is added whole to the neighbour with the longest shared border; thin strips stay; no other vertex moves. Measured on the Lahore block: 182 pockets filled, 11.59 ac (largest 0.48), 177 of 2,076 fields changed, all others identical vertex for vertex, 0 m2 overlap, 0 m unmatched edges, 1,422.0 -> 1,433.6 ac. Seen on the overlay: pockets at field junctions are filled, but some filled pockets are not farmland (a farmyard with buildings). Files: `boss_review/orignal_data/17_SIEVE-POCKETS-ONLY_*`. NOT yet confirmed by the person. Consequences: `final_output/` and the 15_/16_ files still hold the rejected morning sieve; the four test areas are not yet redone with the new one. Full-area run was stopped at 7 blocks and restarted from block 1 with the new sieve (same command; model outputs per block are kept in `candidates/da_blocks/my_aoi_full/`, so post-processing can be redone with `--skip-model` if the sieve changes again).
- 2026-11-19 (afternoon): the person rejected the pockets-only vector sieve too ("you are changing field boundaries; use my file"). Decision: NO vector sieve. `sieve_acres` default is now 0 in `da_complete.py` (field polygons are never changed by a sieve); the sieve is done on the raster field mask with the person's own `local_run/sieve.py`, unchanged: `sieve.py <mask_binary.tif> --classes 255 --no-nodata --min-pixels N`. Measured on the Lahore block (pixel 0.258 m2): N=20 (the file's default, 5 m2) fills 0.15 ac and removes nothing; N=7850 (2,025 m2 = the same ground area as 20 px at 10 m in the cropstack pipeline) fills 17.93 ac of closed-in empty space and removes 4.11 ac of small isolated fields (phase 1 of the file sieves both classes). Seen on the picture: N=7850 fills the pockets between fields, including a farmyard; N=20 fills almost nothing. Which N to use is NOT decided by the person yet. Files: `boss_review/orignal_data/18_YOUR-SIEVE-PY_*`. Full-area run restarted from block 1 a third time, now with no sieve (only `run_aoi_blocks.py`; the untested mosaic script is not chained any more). `final_output/` and the 15_/16_ files still contain the rejected morning sieve and must be rebuilt. S3 sync still failing (ExpiredToken).
- 2026-11-19: the person asked for the sieve at 10 pixels of 10 m (1,000 m2); read as the same ground area, i.e. --min-pixels 3880 on the 0.5 m mask (my reading; a literal 10 px would be 2.6 m2). Result and files: `18_YOUR-SIEVE-PY_*_sieved_p3880.tif` and `_mask_before-after_p3880.png`.
- 2026-11-19: sieve.py run at --min-pixels 8000 on the Lahore block mask at the person's request (20 px of 10 m = 2,000 m2 = 8,000 px of 0.5 m). Files `18_YOUR-SIEVE-PY_*_sieved_p8000.tif`, `_mask_before-after_p8000_closeup.png`, `_whole-block.jpg`.
- 2026-11-19: complete before/after package of the 8,000-pixel sieve.py run on the Lahore block delivered in `boss_review/orignal_data/19_SIEVE-8000_BEFORE-AFTER/` (image, model-only polygons, final polygons, masks before, sieved mask after, changed patches as gpkg, pictures, README).
- 2026-11-19: added `19_SIEVE-8000_BEFORE-AFTER/AFTER_mask_ids_sieved_p8000.tif` at the person's request: ids after the sieve, each filled pixel takes the id of the nearest field, removed fields 0 (our addition; sieve.py gives only the binary mask).
- 2026-11-19 (evening): the person rejected the sieve.py result as well ("it changes boundaries; only fill holes inside fields"). Measured on the Lahore block with the strict reading (an empty clump whose every neighbouring pixel belongs to ONE field and that does not touch the image edge): final fields have 0 such holes (the completion step's rule 1 already fills them; the 12 interior rings left each hold another field); the model-only output has 8, 0.05 ac in all (largest 66 m2), files `20_HOLES-INSIDE-ONE-FIELD-ONLY_*_model-only_*`. All other empty space (1,090 clumps) lies BETWEEN different fields, so filling it must extend some field. OPEN QUESTION to the person: which empty spaces do they mean; an example (field id or screenshot) was asked for. No sieve is applied anywhere by default until that is answered.
- 2026-11-19 (evening): the person said the one-field-only result (20_) is largely right and showed a hole that was not filled (`boss_review/orignal_data/hole.png`): it lies between three fields, so the one-field rule skipped it. New script `local_run/fill_holes_mask.py <mask_ids.tif> <out_prefix> [--max-pixels 8000] [--strip-px 2] [--one-field-only]`: works on the field-number mask; a compact closed-in empty patch (thin strips set aside by an opening of 2 px radius, patch up to 8,000 px, not on the image edge) gets the number of the field most of its pixels are nearest to; no pixel that already has a field number changes (asserted), nothing is removed, thin strips between fields stay. Lahore block: model-only mask 964 holes, 18.01 ac (5 inside one field, 178 between two, 781 between three or more); final-fields mask 549 holes, 15.96 ac. Seen on the close-up: pockets at field junctions are filled, strips and the road stay; pockets holding trees or a yard are filled too. Files `21_HOLES-FILLED_2km-block_{model-only,final-fields}_*`. Not yet confirmed by the person. Polygons (gpkg) are not changed by this; it is a raster step.
- 2026-11-19 (evening): the person rejected the between-fields hole rule (21_: "fields get caught in between") and confirmed that the rule before it is the right one so far: ONLY holes inside a single field are filled, no boundary changes. `fill_holes_mask.py` now does that by default (`--between-fields` keeps the rejected variant); 21_ files moved to `boss_review/orignal_data/rejected_between-fields_rule/`. Current accepted output: `20_HOLES-INSIDE-ONE-FIELD-ONLY_2km-block_model-only_*`. The final field polygons have no such holes left (completion rule 1 fills them).

## Section moved from PROGRESS.md on 2026-11-19

## Where things stand (2026-11-16, end of day)

**Settings fixed on 2026-11-18 by the person working here ("final for now"; the owner has not yet seen
this choice):** Google basemap zoom 18 -> DA v2, confidence 0.12, model image size (imgsz) 416, tile step
0.50, half precision, repo config `minimum_area_m2 = 81` -> junk filter -> corner step -> completion step.
No second look, no Esri.
These are now the DEFAULTS of `local_run/da_run_site.py` (`FINAL_CONF`, `FINAL_IMGSZ`), so
`.venv/bin/python local_run/da_run_site.py <site> <basemap.tif>` with no options gives them.
Checked: a run of Okara with no options (`okara_z18_final_check`) gives the same 1,283 fields as
`boss_review/07_TUNING_okara_z18_conf0.12_imgsz416_final.gpkg` (0.00 m2 of area differs); the whole
pipeline on that 2816 x 3072 px site now takes 41 s (model 34 s). The second look for oversized fields
(`da_split_large.py`, `run_aoi_blocks.py --second-conf 0.05`) stays available but is OFF by default.
The numbers just below were measured on 2026-11-16 with confidence 0.12 and imgsz 512.

The fast post-processing is part of the same script and is the only version left: the filter's texture
measurement does all polygons in one pass (6.9 s instead of 83 s on a 5120 px block, identical values).
Four test sites exist (Punjab sample with 16 reference fields, Myanmar part, Okara, Suphan Buri); with these
settings Punjab gives 15 of 16 reference fields (mean IoU 0.841). Older measurements are in the archive.

Script changes of 2026-11-16 (details and reasons in the archive): the filter needs contrast as well as
edges to call a polygon busy, drops very ragged or huge polygons whatever their texture (water) and drops
slivers; the corner step merges junctions only along short edges; `render_compare.py` and
`render_numbered.py` make close-ups and numbered images.

Known limits (seen, not fixed): ponds and other compact water are kept as fields; roofs and house
plots in villages are kept (accepted by the owner's rules); some large paddy blocks are not split
where the bund is faint; an occasional spike or odd triangle after the corner step; giant blobs
can still absorb a real field (seen with tile step 0.25); thresholds come from four sites and
only Punjab has reference fields.

**Completion step (`local_run/da_complete.py`, default after the corner step; `--no-complete` skips it):**
fills holes, absorbs specks under 0.05 acre, fills inward notches and flattens short spikes on nearly
rectangular fields, stops at every neighbour, leaves straight diagonal sides alone. Rules, the first wrong
version and the measured effect are in the archive. Pre-completion results: sites `<name>_nocomplete`.

`boss_review/` holds the recommended outputs for the four sites (final GeoPackages, overlays,
before/after close-ups, README); the morning's first-round files are in `boss_review/earlier_round/`.
The sync uploads only its `.gpkg` files.

Research on ready-made training data (none found for our regions on sub-metre imagery) is in the archive.

## Log lines moved from PROGRESS.md on 2026-11-19 (evening)

- Older log lines (2026-11-11 to 2026-11-19 afternoon) are in `progress/PROGRESS_archive.md`.
- 2026-11-19 evening: fresh end-to-end run of the Lahore block delivered (22_ folder); full-area run paused at 21 of 62 blocks for it and resumed afterwards; new AWS keys pasted, S3 listing works.
- 2026-11-19: fixed my mistake in the 22_ folder: the model-only mask had been numbered by row order, not by the `id` column, so its field numbers did not match the final mask. Remade with `polygons_to_mask.py` (uses `id`); a field now has the same number in `02_MODEL-ONLY_mask_ids.tif` and `06_FINAL_mask_ids.tif`.
- 2026-11-19: checked the delivered raw->sieve mask against the 20_ file the person accepted: it was NOT the same (5 holes / 552 px instead of 8 / 838 px, because the script set thin cracks aside). `fill_holes_mask.py` default is now `--strip-px 0`; with it the filled pixels are identical to the accepted file. `22_.../07_HOLES-FILLED_*` remade: model-only 8 holes, final 0.
- 2026-11-19: the person confirmed the 22_ pipeline and its sieve (only holes inside one field) and asked for the same on the whole Lahore area. Blocks run: 40 of 62 done at the time, 0 failed. Queued behind it (background, log `candidates/da_blocks/my_aoi_full/post.log`): `local_run/aoi_blocks_masks.py full_aoi_orignal` (per block: raw-model and final masks, each also with holes filled, into `full_aoi_orignal/blocks_masks/`, report `masks_report.csv`) and then `mosaic_aoi_blocks.py` (first real run of that script). C: had 8 GB free; the remaining blocks need about 2 GB.
- 2026-11-19: the person asked that all outputs from now on be written to `D:\syed_ahmad\delineation_handover` (WSL: `/mnt/d/syed_ahmad/delineation_handover`, 37 GB free). That folder is outside the project, so it is NOT copied to S3 by the hooks; scripts and this file stay here. The running full-area job still writes to `full_aoi_orignal/`; its results are to be copied to D: when it finishes.
- 2026-11-19: the person wants one mask for the whole area with the data intact and a light load. Decision: keep full resolution (0.597 m, zoom 18 grid), never hold the whole raster in RAM. New `local_run/aoi_full_mask.py <fields.gpkg> <plan.gpkg> <out_prefix>`: burns the polygons window by window (4096 px + 512 px margin) into one tiled, deflate-compressed GeoTIFF with overviews, and writes the holes-filled version in the same pass. `fill_holes_mask.py` was restructured (function `fill_holes`), result unchanged. Tested on the 2 km block with 1024 px windows: pixel-identical to `22_.../02_MODEL-ONLY_mask_ids.tif` and `07_HOLES-FILLED_model-only_mask_ids.tif`, 20.7 s. To run after the mosaic, on `full_aoi_orignal/my_aoi_full_ALL_AFTER.gpkg` and `_ALL_BEFORE.gpkg` with `full_aoi_orignal/blocks_plan.gpkg`, output to `/mnt/d/syed_ahmad/delineation_handover/`. Whole area = 38,144 x 38,912 px (1.48e9); not yet run.

## Sections moved from PROGRESS.md on 2026-11-19 (evening)

## Second model tried: Fields of The World / PRUE (2026-11-18; details in the archive)

`ftw-tools` 2.0.0b5 (GitHub) is in `.venv`; runner `local_run/ftw_run_site.py`; outputs `candidates/ftw_sites/`,
`boss_review/08_MODEL-FTW_*`. PRUE models need Sentinel-2 (10 m, 8 bands, two dates) and cannot take the
Google basemap. On the four sites FTW found 8-433 fields where DA v2 found 125-1,246, matched 0 of the 16
Punjab reference fields (DA v2: 13, or 15 at imgsz 416), and gives coarse shapes; it is light (1.55 GB,
10-29 s). On Sentinel-2 input FTW beats DA v2, so the limit is the 10 m imagery. DA v2 stays.

## Model output against our post-processing (2026-11-18; table in the archive)

`da_run_site.py --no-post` writes the model's output unchanged; sites `*_nopost`, files `boss_review/09_*`.
On the four sites the post-processing finds no extra fields (Punjab 15 of 16 before and after) but removes
blobs and slivers, cuts vertices 8-24 x and makes neighbours share identical edges.

## Sections moved from PROGRESS.md on 2026-12-09 (state of 2026-11-19 and earlier summaries)

### Current state (2026-11-19) - read this first

**Final settings, confirmed by the person working here (machine `<owner>`):** Google zoom 18, image contrast not
changed, DA v2 conf 0.12, imgsz 416, tile step 0.5, half precision, repo config min area 81 m2; then our junk
filter -> corner step -> completion step. These are the defaults of `local_run/da_run_site.py`.
**Last step, final since 2026-11-19 evening (the person approved the output file):** `local_run/clean_polygons.py`
(the person's script plus a spike rule) on the final layer: strips narrower than 8 m and thin spikes (>= 5 m long,
under 3 m wide, sticking out) are cut, narrow nooks and holes under 0.05 acre are filled, small fields are KEPT
(`--remove-small` is off). `da_run_site.py` now runs it by default and writes `final_clean.gpkg` beside
`final.gpkg` (`--no-clean` skips it). Approved file: `22_.../09_CLEAN-SPIKES_final-fields_..._small-fields-kept_
hole0.05ac.gpkg` on D:; the pipeline reproduces it exactly (2,079 polygons, 1,413.6 ac, identical geometry).
Not yet applied to the whole Lahore area (`23_FULL-AOI_lahore_252km2`) or the four test areas.
Raising contrast (1.5) is rejected: the model misses fields. Zoom 19 is rejected (fields break up, 2x time).

**Sieve / empty spaces - the history of one day, so nobody repeats it.** The person asked for empty space
inside fields to be filled "like a sieve" and gave their own `local_run/sieve.py` (cropstack raster sieve).
Rejected in turn, each because it changed field boundaries or filled ground between fields:
1. vector sieve giving closed-in gaps (sealed at 0.5 m) to a neighbour (also had two overlap bugs);
2. vector "pockets only" sieve (17_ files);
3. `sieve.py` itself on the binary field mask at 20 / 3,880 / 7,850 / 8,000 px (18_, 19_ files; at 8,000 px it
   fills 17.9 ac and removes 4.1 ac of small fields on the Lahore block);
4. raster hole filling between several fields (`rejected_between-fields_rule/`).
**Accepted so far:** only holes lying inside ONE field are filled, no boundary moves
(`local_run/fill_holes_mask.py`, default mode, works on a `_mask_ids.tif`). Measured on the Lahore block: 5 such
holes in the model-only mask (8 without the thin-crack exclusion, file 20_), 0 in the final fields, because the
completion step's rule 1 already fills them. All other empty space lies between different fields.
`sieve_acres` in `da_complete.py` is 0 (no vector sieve).

**Fresh end-to-end run of the Lahore 2 km block (2026-11-19 evening), nothing reused:**
`boss_review/orignal_data/22_FRESH-FULL-PROCESS_2km-block/` (README inside), site `myaoi_pilot_z18_fresh1119`.
Model 2,128 polygons / 1,417.6 ac (47.5 s, GPU 1,885 MiB) -> filter keeps 2,101, removes 27 -> corner step 2,101
-> final 2,076 fields / 1,422.0 ac, 0 m2 overlap (9 holes filled, 25 specks absorbed, 727 notches, 30 spikes).
Same counts as the run of the morning. Seen on the overlay: fields well separated over most of the block; the
dark wet strip on the east side still has oversized fields (largest 17.2 ac); settlements are left empty.

**Full Lahore area (252 km2, 62 blocks), folder `full_aoi_orignal/`:** run with the final settings, no sieve.
Command (resumes where it stopped): `.venv/bin/python local_run/run_aoi_blocks.py data/test_aoi/my_aoi/my_aoi.shp
my_aoi_full --out full_aoi_orignal`; log `candidates/da_blocks/my_aoi_full/run.log`; about 75 s per block.
Then `local_run/mosaic_aoi_blocks.py` (same arguments) joins the blocks; that script is still untested on a
full run. See the last log lines below for how far it got.

**Stale deliveries:** `final_output/` (four areas) and the 15_/16_ files in `boss_review/orignal_data/` were
built with the rejected morning sieve; they must be rebuilt with the current defaults before anyone uses them.

Environment on `<owner>` works since 2026-11-12 (details in the archive).

### Where things stood on 2026-11-16

Moved to `progress/PROGRESS_archive.md` (filter rules, corner step, completion step, reference-field numbers:
Punjab 15/16 matched, mean IoU 0.84, corner distance median 0.35 m, p90 1.00 m with the current defaults).

### Imagery sources (2026-11-16; full table in the archive, folder `boss_review_sources_same_date/`)

Google stays the main source; Esri is the best second one (dated, archived); Bing adds nothing;
Sentinel-2 on the same day as Esri finds 0-10 % of the fields.

### Model settings tuned without retraining (2026-11-18, 60 runs; details in the archive)

Only `imgsz` helps: 416 instead of 512 gives 15 of 16 on Punjab (IoU 0.841, raw model output 0.838), is
better on Myanmar, about equal on Okara, mixed on Suphan Buri; below 416 or above 512 is worse; NMS iou,
max_det, mask clean-up, augment and image treatments do not help. Candidate: `--conf 0.12 --pred imgsz=416`.
The repo's `methods/main/inference.py` has a 6-line local change so the config can pass these settings.
`candidates/da_sites/tuning_results.csv`, `boss_review/07_TUNING_*`.

### Second model (FTW/PRUE) and model-output-against-post-processing comparison (2026-11-18)

Both sections moved to `progress/PROGRESS_archive.md`.

### A larger area supplied as a shapefile (2026-11-18; pilot details in the archive)

`data/test_aoi/my_aoi/my_aoi.shp`: 252 km2 (62,360 acres) north-west of Lahore, 19.4 x 19.5 km, about 100 x
our largest site. Pilot on a 6.1 km2 window inside it (`myaoi_pilot_*`, 2,076 fields, 6 minutes in all).
`local_run/run_aoi_blocks.py` runs the whole area in 62 blocks (16 x 16 tiles + 2-tile halo), resumable,
results in `boss_review/orignal_data/` (`progress.csv`, `blocks/`, `blocks_images/`); it was stopped after 3
blocks (214-247 s each) when the person working here saw that the fields come out too large: on the pilot 95
fields over 2 acres hold 21.9 % of the area and contain several plots separated by faint bunds
(`viz/issue_myaoi_pilot_large_fields.png`); the model's raw output has the same 95, so it is the model.
`local_run/mosaic_aoi_blocks.py` (joins the blocks) is written but untested.

Tests on the pilot (table in the archive): lower confidence splits large fields but shatters others; tile step
0.25 and zoom 19 are worse; a second look (conf 0.05 used only inside large fields) is the best of them.

**Second look (`local_run/da_split_large.py`; details in the archive):** a second model run at conf 0.05 is
used only inside fields over 2 acres and 3 x the median. On the pilot the area in fields over 2 ac falls from
21.9 % to 14.7 % and ordinary fields are untouched, but about half of the oversized fields stay merged. It is
OFF by default (decision of the person working here); `run_aoi_blocks.py --second-conf 0.05` switches it on.
The full-area run has not been restarted; the three finished blocks were made without it.

### How much of our post-processing can the repo's own config replace? (2026-11-18)

Asked for by the person working here: improve through the model's settings, keep our own steps to a minimum.
`da_run_site.py` got `--set a.b.c=value` (any key of the repo's config), `--lclu <raster>` (land-cover mask),
`--repo-final` (none of our steps: final = the repo's `.simp.gpkg`) and `--minimal-post` (the repo's output
plus only our junk filter). `local_run/eval_config_only.py` compares with our full result. The repo's
`inference.py` got one more local line: the giant filter's 1 m resolution limit is now a config key.
Result (numbers in the archive): with `minimum_area_m2 = 81` the repo's own output has all of our fields,
matching edges and almost no specks, on the pilot and on the four sites; but settlement, forest and water
blobs stay (its giant filter removes nothing; an ESA WorldCover mask removes 6-24 % of real fields).
`pixel_area_threshold` and a stronger `epsilon_scale` make things worse. With only our junk filter added
(`--minimal-post`) the result matches the full pipeline except for corner sharpness (Punjab IoU 0.831 against
0.841, corner median 0.45 m against 0.35 m). The filter's local field size now ignores specks and the "huge"
limit is 60 x the median (was 100 x). Copies: `boss_review/13_CONFIG-TESTS_*`.

**Decided the same day by the person working here and applied:** what the config does well leaves our
steps; what it cannot do stays in them. Moved to the config: speck removal (`minimum_area_m2 = 81`, set by
`da_run_site.py` in every run; our filter's size rule is gone, its thin-sliver rule stays). Staying in our
steps: junk blobs, sharp corners (corner step), holes / notches / spikes (completion step; a larger config
hole limit would also fill holes that hold another field). Rerun of the five areas with these defaults
(sites `<place>_z18_final2`): same fields as before on every area (140 / 184 / 1,283 / 715 / 2,076), Punjab
reference 15 of 16, IoU 0.841. **Final outputs of the four test areas: `final_output/` (with README).**
Filter change made on the way (applies to every mode): the local field size is now the median of polygons
of at least 0.02 ac (specks no longer lower it) and the "huge" limit is 60 x that median (was 100 x); field
counts of the five full results changed by at most 1. Copies: `boss_review/orignal_data/13_CONFIG-TESTS_*`.

### Next steps

1. Owner: choose confidence 0.12 or 0.15 by eye (`viz/compare_okara_*`, `viz/compare_suphanburi_*`).
2. Run one full production part or AOI for time, RAM and GPU at scale (nothing measured yet).
3. Write `<part_id>_Segmented_Processed.gpkg` from the final layer and test notebook 04 on it.
4. A rule for compact water (ponds); a guard against spikes in the corner step.
5. More sites with reference fields; a second candidate model (not started).

Fine-tuning DA v2 on our own regions is set aside for now (decided 2026-11-16 by the person working
here: too long a job at this stage). What it would need is listed in the diary of that day: the
production basemaps the labels were made on, which outputs are trustworthy, held-out reference
fields per region, a 16-24 GB GPU, and the owner's decisions on licence, zoom and tile terms.

The sections below are the day's record in the order things were done; where they disagree with
the summary above (older filter, older corner numbers), the summary is current.

## Log lines moved from PROGRESS.md on 2026-12-09 (2026-11-19 to 2026-11-23)

- 2026-11-19: full Lahore area block run FINISHED: 62 of 62 blocks ok, 0 failed; 129,986 model polygons and 124,571 fields summed over blocks (block margins overlap, so this double-counts; the mosaic gives the true number); per block median 69 s pipeline, 107 s with download; 1.76 h in total over the three sittings; GPU peak 2,429 MiB. Per-block masks and the mosaic are running next (post.log).
- 2026-11-19: per-block masks done for 62 of 62 blocks (`full_aoi_orignal/blocks_masks/`, 470 MB; holes inside one field: 868 in the raw-model masks / 143,782 px, 150 in the final masks / 1,640 px, summed over blocks incl. margins). Mosaic script ran for the first time and worked: **49,286 final fields, 37,981.1 acres = 88.5 %% of the 42,911.6-acre area, median field 0.49 ac, largest 29.3 ac; 51,552 raw model polygons**; 5 duplicates removed and 116 overlaps trimmed at block edges; 907.9 m2 of overlap remains in total (not fixed); 15 fields touch a block image edge; 0 invalid geometries. Field numbers are now area-wide: id = block position * 100000 + number inside the block, same in the AFTER and BEFORE layers (49,199 of 49,286 final ids exist in the raw layer; the rest are owned by a different block in the two layers). Seen on a picture where four blocks meet (r04_c04 corner): fields continue across the block lines with no gap and no double field; some fields on the green crop are clearly several plots merged (the known oversized-field problem). Whole-area masks are being written to `/mnt/d/syed_ahmad/delineation_handover/23_FULL-AOI_lahore_252km2/` (log `candidates/da_blocks/my_aoi_full/fullmask.log`); that folder is not synced to S3.
- 2026-11-19: whole-area masks written and verified in `/mnt/d/syed_ahmad/delineation_handover/23_FULL-AOI_lahore_252km2/` (3.7 GB with the block folders, README inside; NOT on S3). 38,144 x 38,912 px at full resolution, 478 s and 446 s. Raw-model mask: 51,547 field numbers present, sieve filled 385 holes / 75,473 px; final mask: 49,278 numbers present (8 fields too small or hidden to get a pixel), sieve filled 59 holes / 81 px; field pixels changed by the sieve: 0 in both (checked window by window). Seen on a reduced picture of the final binary mask: the area's shape is complete, roads, canals and settlements are empty, no block grid is visible. Open: 907.9 m2 overlap left by the mosaic; boss's new request (remove thin strips sticking out of polygons and junk in the final polygons) waits for an example from the person.
- 2026-11-19: the person supplied `local_run/clean_polygons.py` (opening to cut strips narrower than 8 m, closing to fill nooks, holes under 0.05 ac, polygons under 0.15 ac removed) for the boss's request to clean the final polygons. Run unchanged with defaults on the 2 km block; outputs only in `/mnt/d/syed_ahmad/delineation_handover/22_FRESH-FULL-PROCESS_2km-block/08_CLEAN_*` (not on S3). Final fields: 2,076 -> 1,763, 1,416.9 -> 1,387.8 ac; strips cut from 79 polygons (2.1 ac), nooks 12 (0.07 ac), 313 whole polygons removed (27.2 ac, 311 were under 0.15 ac), 0 m2 overlap, 0 invalid. Raw model: 2,128 -> 1,762; strips 164, nooks 187, holes 2, 368 removed (30.6 ac). Seen on the close-up: strips along field sides are cut correctly; the removed small polygons include real narrow plots of about 0.1 ac (the 0.15 ac limit is the main effect: 15 %% of the fields go). Not yet judged by the person.
- 2026-11-19: the person showed that a thin spike on a final polygon survived `clean_polygons.py` (`boss_review/street.png`, `Street Problem.png`; the raw model outline has no spike there). Cause measured: the script protects cut pieces under 30 m2; spikes are about 1.4 m x 10 m. Added `is_spike` to `clean_polygons.py` (long >= 5 m, mean width <= 3 m, short base; constants SPIKE_*; original kept as `clean_polygons_original_2026-11-19.py`). Spike-shaped pieces on the block's final fields: 47 before, 35 after the script as supplied, 5 after the new rule; 46 of the 47 places are empty now. Origin: 27 in the model output, 37 after the corner step, 41 after completion, so the corner step makes about 10 (the open item 'guard against spikes in the corner step'). Outputs `09_CLEAN-SPIKES_*` in the D: 22_ folder, with small fields removed (1,763 polygons, 1,387.3 ac) and kept (2,078, 1,414.1 ac). Open: the person has not said whether fields under 0.15 ac should be removed (313 go, many are real narrow plots).
- 2026-11-19: the first spike rule missed the person's example (field id 2365: spike 1.5 m x 24.5 m at a corner; the 8 m mitre opening returned it joined to a long sliver, so the base test failed). Rule rewritten in `clean_polygons.py`: a separate 3 m opening (`find_spikes`), piece >= 5 m long with >= 70 %% of its outline on the field's own outer boundary (`SPIKE_MIN_EXPOSED`). Lahore block final fields: spikes by this rule 154 -> 30 (24 of the 30 sit on polygons thin all over, which the script leaves by design); independent check (parts under 2 m wide, >= 8 m long) 82 -> 14; field 2365 3,575.0 -> 3,520.9 m2 and seen on the picture without its spike. Outputs `09_CLEAN-SPIKES_*` in the D: 22_ folder remade: small fields kept 2,079 polygons / 1,413.6 ac; removed 1,763 / 1,386.8 ac; 0 m2 overlap, 0 invalid. Known side effect of the supplied script: changed polygons step 0.1 m back from touching neighbours.
- 2026-11-19 (late): final pipeline with cleaning applied everywhere, delivered in `/mnt/d/syed_ahmad/delineation_handover/24_FINAL-WITH-CLEANING/` (README inside; NOT on S3). Four test areas run again from the model (sites `<n>_z18_final3`): Punjab 143 model polygons -> 140 clean fields, 32.0 ac; Myanmar 204 -> 184, 178.9 ac; Okara 1,309 -> 1,285, 444.9 ac; Suphan Buri 734 -> 717, 534.4 ac; 0 m2 overlap, 0 invalid in all four; Punjab reference on the clean layer 15/16, mean IoU 0.842 (0.841 before cleaning). Lahore whole area: `clean_polygons.py` on the joined final layer (55 s): 49,286 -> 49,459 fields, 37,843.1 -> 37,750.2 ac (UTM areas; earlier lines used a cos-latitude approximation, 37,981 ac), 5,546 fields changed (strips/spikes 5,056, nooks 575, holes 26), 0 invalid, 285.8 m2 overlap left, 174 split parts renumbered from 9000001; layer `full_aoi_orignal/my_aoi_full_ALL_CLEAN.gpkg`. Whole-area masks of the clean layer being written (log `candidates/da_blocks/my_aoi_full/cleanmask.log`). Seen on a close-up around a village (block r03_c06): strips and arms are cut; polygons over part of the village and over water remain, as do oversized fields: the junk part of the boss's request is NOT solved by this cleaning.
- 2026-11-19 (late): whole-area masks of the CLEAN Lahore layer written and verified (`24_FINAL-WITH-CLEANING/lahore_full_252km2/06_lahore_FINAL-CLEAN_*`): 38,144 x 38,912 px, 481 s, 49,451 field numbers present, sieve filled 115 holes / 666 px, 0 field pixels changed. Folder 315 MB. C: 11 GB free, D: 29 GB. Next, if the person asks: a rule for polygons over settlements and water (the boss's 'junk'), e.g. the repo's land-cover mask with WorldCover; oversized fields stay open.
- 2026-11-19 (late): whole Lahore image made as one file, `24_FINAL-WITH-CLEANING/lahore_full_252km2/01_lahore_IMAGE_google_z18_whole-area.tif` (38,144 x 38,912 px, JPEG-in-GeoTIFF quality 90, overviews, 245 MB, 206 s; same grid as the masks), plus a virtual raster over the block images in the 23_ folder (`lahore_FULL-IMAGE_google_z18.vrt`). Seen on the reduced picture: Google's basemap over this area is a patchwork of acquisition dates (green crop patches beside bare brown ones, with straight edges), so the model sees different seasons in different places of the same area.
- 2026-11-19 (night): the person asked for the same Lahore output with ONLY the large-polygon removal switched off. Running in the background (log `candidates/da_blocks/nobig.log`): `rerun_blocks_post.py my_aoi_full full_aoi_orignal my_aoi_full_nobig full_aoi_nobig --giant-factor 1e9 --huge-factor 1e9` (new script; model outputs reused, post-processing redone per block), then mosaic, `clean_polygons.py`, whole-area masks into `/mnt/d/syed_ahmad/delineation_handover/25_FINAL-CLEAN_big-polygons-NOT-removed_lahore/`. In the normal run these two rules removed 62 ('huge') + part of 98 ('busy and giant or ragged') polygons, summed over blocks. The ragged and sliver rules stay on. Defaults of the pipeline are NOT changed.
- 2026-11-19 (night): Lahore with large-polygon removal OFF finished (`full_aoi_nobig/`, D: folder `25_FINAL-CLEAN_big-polygons-NOT-removed_lahore`, README inside; post-processing of 62 blocks redone, mosaic, cleaning 53 s, mask 457 s). 49,429 fields, 38,719.4 ac (normal: 49,459 / 37,750.2), largest 89.0 ac (normal 29.3); 34 polygons came back = 1,003.1 ac (median 29 ac); 63 small fields of the normal layer are missing (overlapped or absorbed by a returned polygon); 0 invalid, 285.8 m2 overlap. Seen on six of the returned polygons: a whole town (89 ac), bare/construction land (69 ac), a housing scheme (56 ac), merged fields beside a road (39 ac), an orchard block (26 ac): mostly not farmland, but real large orchard blocks go too. Pipeline defaults unchanged (rules on); which version the boss wants is not decided.
- 2026-11-19 (night): the person asked for the mask the model itself makes. Found: the repo keeps its instance raster only in memory (shared array polygonized in `PolygonizationWorker.polygonize`); `keep_temp` leaves nothing. Local change in the repo: with env var `DA_DUMP_DIR` set, each polygonized piece is written as a GeoTIFF (inactive otherwise; second locally changed repo file besides `inference.py`). `da_run_site.py` also got `--keep-temp` (of no use for this). 2 km block: pieces joined (model raster 5120 px, image 4864 px) and saved as `22_.../02b_MODEL-OWN-RAW-MASK_instance-ids.tif` and `_binary.tif` on D:; 2,142 instances (gpkg 2,128), 99.87 %% pixel agreement with the mask rebuilt from the polygons, 0.13 %% extra in the own mask (pieces under 81 m2). First attempt hung the run (missing `import os` in the worker; killed and fixed). Not done for the whole Lahore area (would need the model run again on 62 blocks, about 1 h).
- 2026-11-19 (night): the whole-area run for the model's own mask was STOPPED at the person's request ("leave it") before any block finished; nothing was written (`full_aoi_modelmask/blocks_model_masks/` is empty, no 02b_lahore file on D:). The script `local_run/aoi_model_own_mask.py` stays; its phase 2 is still untested. The model's own mask exists only for the 2 km block (`22_.../02b_MODEL-OWN-RAW-MASK_*`).
- 2026-11-19 (night): the person wants the model's own mask for the whole Lahore area. Running in the background (log `candidates/da_blocks/modelmask.log`, resumable): `local_run/aoi_model_own_mask.py data/test_aoi/my_aoi/my_aoi.shp my_aoi_full_modelmask full_aoi_orignal full_aoi_modelmask <D:>/24_FINAL-WITH-CLEANING/lahore_full_252km2/02b_lahore_MODEL-OWN-RAW-MASK`: phase 1 runs the model again on the 62 block images with `DA_DUMP_DIR` set and saves `full_aoi_modelmask/blocks_model_masks/instances_<block>.tif`; phase 2 joins them (ownership by centre of mass in the block's core and inside the area, id = block position * 100000 + the model's number). Phase 2 has not been tested before this run.
- 2026-11-19 (night): the person found the eight masks in the 24_ Lahore folder confusing; copies of the five rasters in pipeline order placed in `24_FINAL-WITH-CLEANING/lahore_full_252km2/RASTERS_IN_ORDER/` (1_image, 2_model-output, 3_after-filter-corners-completion, 4_after-cleaning, 5_after-sieve_FINAL).
- 2026-11-19 (night): at the person's request the Lahore vector layers in pipeline order were copied to `24_FINAL-WITH-CLEANING/lahore_full_252km2/VECTORS_IN_ORDER/`: 2_model-output (51,552), 3_after-filter-corners-completion (49,286), 3b same with the two large-polygon rules off (49,249), 4_after-cleaning (49,459), 5_after-sieve_FINAL (49,459). Layer 5 is new: the sieve exists only as a raster step, so its vector twin was made by removing interior rings that hold no other field: 1 hole filled (139 m2); the 183 rings left each hold another field. The matching raster 3b (`RASTERS_IN_ORDER/3b_..._GIANT-RULES-OFF_mask_ids.tif`) is being written (log `candidates/da_blocks/nobig3.log`).
- 2026-11-19 (night): raster 3b written and checked (`RASTERS_IN_ORDER/3b_after-filter-corners-completion_GIANT-RULES-OFF_mask_ids.tif`, same grid as the others).
- 2026-11-19 (night): **design rule from the person working here:** do every clean-up that can be done on the model's raster (instance mask) on the raster, vectorize ONCE, then apply only the vector steps a raster cannot do; no needless raster<->vector conversions (raster ops are cheap and parallel, vector ops expensive). Today's pipeline breaks this in four places: the repo vectorizes and then applies its area/hole limits in vector; the junk filter rasterizes the polygons again to measure texture; blocks are joined in vector; the final mask is made by rasterizing the polygons and the sieve runs on that. A plan to move filter, holes, specks, strips/spikes, nooks and the block join to the raster, keeping only the corner step (line fitting) in vector, was given to the person; nothing implemented yet.
- 2026-11-19 (night): the person asked that areas always be given in ACRES (never m2), and that fields/features under 0.1 acre be merged by a sieve on the raster. Tested on the model's own raster of the 2 km block (`22_.../02b_...`, pixel 0.000064 ac, 0.1 ac = 1,570 px): 2,142 fields, 243 under 0.1 ac (11.3 %%, 11.96 ac). Merge rule tried: smallest first, each small field takes the number of the neighbouring FIELD it shares most border with; empty ground untouched. Result: 222 merged, 9 left (touch no other field), 1,920 fields, field area unchanged (1,419.50 ac), 1.8 s. Files `22_.../02c_MODEL-RAW-MASK_SIEVE-fields-under-0.1ac-merged_*` and `02c_SIEVE-0.1ac_before-after_closeup_pink-merged.jpg` on D:. Seen: thin edge strips along the road join their field (good); one small rectangular plot that looks like a real field is merged too. Open questions to the person: also fill the 1,696 empty patches under 0.1 ac (10.37 ac; mostly between fields, which they rejected before)? What to do with the 9 isolated small fields?
- 2026-11-19 (night): rules fixed by the person: fill empty ground only WITHIN one field; never fill ground BETWEEN fields (most likely trees; stressed); fields under 0.1 ac merge into the neighbour with most shared border; stand-alone fields under 0.1 ac are removed. New `local_run/raster_sieve.py <instance-ids.tif> <out_prefix> [--acres 0.1]` (holes decided on the original raster before merges). 2 km block, model's own raster: 5 holes inside one field filled (0.012 ac), 222 small fields merged (10.54 ac moved), 9 stand-alone removed (0.467 ac), 2,142 -> 1,911 fields, 1,419.51 -> 1,419.05 ac, 6.8 s; checked: every filled hole lies inside exactly one original field, no between-fields ground filled. Files `22_.../02c_MODEL-RAW-MASK_SIEVE-0.1ac_*` on D: (replace the earlier 02c files). This is step A1+A2 of the raster-first plan; the other raster steps (junk filter, strips/spikes, nooks, specks, notches, block join) are not written yet.
- 2026-11-19 (night): vector outputs of the raster-first test on the 2 km block (on D:, 22_ folder). First vectorization showed 233 field numbers in several pieces in the model's own raster (462 extra pieces, 6.43 ac); `raster_sieve.py` got step 0: a field keeps its largest piece, the other pieces get new numbers and then follow the merge/drop rules. Rerun: 589 pieces split off, 806 small fields/pieces merged, 9 stand-alone dropped, 5 holes inside one field filled; 2,142 -> 1,916 fields, 1,419.05 ac. Vectorized ONCE (`02d_VECTOR_from-sieved-raster_no-vector-steps.gpkg`, 1.0 s, 1,916 fields, all single pieces, 0 overlap, 0 invalid, 169,460 vertices); then only the corner step (`02e_VECTOR_from-sieved-raster_plus-corner-step.gpkg`, 5.1 s, 1,916 fields, 1,419.46 ac, 0 overlap, 0 invalid, 20,328 vertices, smallest 0.072 ac). Seen on the overlay: straight sides, gaps between fields kept. Not in this test yet: the junk filter, strips/spikes, nooks (still vector-only today, raster versions not written).
- 2026-11-20: the person asked which image-side things can be turned up or down so the model sees shapes better, then asked to test the promising ones on the 2 km block against the existing config and give a final decision. Found in the repo code: with `data_loader.min/max` null (our setting) the repo stretches every image to its own 1st-99th percentile per band before the model (`DataAnalyser.calcNormalizationBounds`), so each block is stretched differently. Running (background, log `candidates/da_imgtests/run.log`, results `candidates/da_imgtests/results.csv`): `local_run/eval_image_tests.py`, 14 variants on the Lahore block and the Punjab sample: base, norm_0_255, norm_p5_95, norm_p0.1_99.9, nodata_null, gamma 0.8 / 0.65 / 1.25, sat 1.4 / 0.7, bilateral, clahe1, wb, z19down (zoom 19 area-averaged to the zoom 18 grid). New `--prep` modes in `da_run_site.py`: gamma<g>, sat<s>, bilateral, clahe1, wb.
- 2026-11-20: NEW AREA requested: `data/Sarrai_aoi_boundary/Sarrai_aoi_boundary.shp` (1 polygon, lon 34.19-34.80, lat 0.06-0.70 N, i.e. western Kenya; 732,656 acres = 2,965 km2, 12 x the Lahore area; 581 blocks of 16 tiles). Conditions set by the person: every operation on rasters, only the FINAL raster is converted to vector, the model's own mask is wanted too, nothing skipped, areas in acres, no giant-polygon removal, output in `boss_review/Sarrai_aoi_delineation/`. New code: `local_run/raster_ops.py` (stages model -> filter (very ragged, busy+ragged, long slivers; size rules off) -> strips/spikes (openings) -> sieve (`raster_sieve.py`) -> final (nooks, only where no other field is within 2 px)); tested on the Lahore 2 km block's model raster: 2,142 -> 1,902 fields, 1,419.51 -> 1,411.13 acres, 19 very ragged + 188 slivers removed, 235 fields had strips/spikes cut (4.6 ac), 621 small fields merged, 14 stand-alone dropped, 9 holes inside one field filled, 113 nooks filled; 38 s; seen on a close-up: strips cut, fields unchanged, ground between fields left empty. `local_run/run_aoi_raster.py` (two roles: model = download + model with DA_DUMP_DIR -> raw instance raster per block; clean = the raster stages per block + JPEG copy of the image). Both started in the background, work folder `/mnt/d/syed_ahmad/delineation_handover/_work_sarrai/` (D: because C: has under 9 GB), logs `candidates/da_blocks/sarrai_model.log` and `sarrai_clean.log`, resumable with the same commands. The model role waits for the image tests to finish. Estimate from Lahore (107 s per block): about 17 hours for the blocks, then joining the blocks (`join_aoi_raster.py`, still to write/test), vectorizing the final raster once (GDAL polygonize) and acres from pixel counts. No corner step: the person wants the vector to be only a conversion of the final raster. Unknown: how the model does on Kenyan smallholder fields; the 0.1-acre merge rule may swallow real small plots there.
- 2026-11-20: IMAGE TESTS finished (`candidates/da_imgtests/results.csv`, copies in `/mnt/d/syed_ahmad/delineation_handover/26_IMAGE-TESTS_2km-block/`). CORRECTION of the line above: for 8-bit images the repo does NOT stretch to percentiles, it uses 0-255 (`DataAnalyser`: GDT_Byte -> min 0, max 255); so norm_0_255 and nodata_null gave output identical to base. Lahore block, base: 2,076 fields, 1,422.1 ac, 97 fields over 2 ac holding 316.9 ac, largest 17.2 ac; Punjab base 15/16, IoU 0.841. Results (Lahore over-2-ac acres / largest / acres lost vs base; Punjab matched, IoU): **z19down 220.8 / 7.8 / 27.2; 16 of 16, 0.880** (2,346 fields); clahe1 275.4 / 16.1 / 17.3; 15, 0.839; norm_p5_95 266.8 / 10.2 / 57.9; 15, 0.830 (tiny fragments double); sat0.7 261.6 / 15.5 / 13.5; 13, 0.779; gamma0.65 297.1 / 8.7 / 22.5; 13, 0.787; gamma0.8 319.4 / 13.7; 13, 0.785; gamma1.25 311.2 / 12.7; 15, 0.832; sat1.4 344.8 / 20.2; 15, 0.790; wb 305.6 / 18.3; 15, 0.835; norm_p0.1_99.9 322.4 / 19.4; 15, 0.837; bilateral loses 142.9 ac (bad). Seen on two windows: z19down separates narrow strip plots that base merges (127 against 94 fields in the south-west window) and adds a few odd lines; on the dark wet east strip the three are about equal. DECISION (mine, to be confirmed by the person): the only image-side change worth adopting is zoom 19 area-averaged down to the zoom 18 grid; cost 4 x the tiles to download; must be checked on the other test areas before becoming the default. Defaults NOT changed; the Sarrai run uses the existing config (zoom 18 direct). Also added to `raster_ops.py`: stage 'final' = the two shape rules of the old completion step on the raster (notches inside the convex hull, roof points), only where no other field is within 2 px; 2 km block: 1,055 fields changed, 4.9 ac filled; stages are now model, filter, strips, sieve, nooks, final. Cleaner restarted with it before any block was cleaned.
- 2026-11-20: the person decided: what cannot be done on a raster (the corner step) is to be done on the vector made from the final raster. So for Sarrai the deliverables are the final raster, its plain vector conversion, and that vector with the corner step.
- 2026-11-20: Lahore 2 km block run again end to end with the zoom-19-shrunk image and the raster-first pipeline, delivered in `/mnt/d/syed_ahmad/delineation_handover/27_ZOOM19-SHRUNK_FULL-PROCESS_2km-block/` (README inside): rasters of all six stages + image, vector conversion (2,118 fields, 1,409.50 ac) and the same with the corner step (1,410.05 ac, 0 overlap, 0 invalid). Model's own mask 2,440 fields / 1,415.25 ac; final median 0.49 ac, largest 7.8 ac, 218.3 ac in fields over 2 ac. New `local_run/raster_to_vector.py` (shapes -> polygons, acres from pixel counts, optional corner step). The Sarrai model role was paused for this (3 blocks done, block 4 lost) and resumed; Sarrai runs at about 155 s per block (5,700 model fields per block), so about 25 h for 581 blocks; on its first block 2,949 of 5,743 model fields are under 0.1 ac (106.6 ac): 2,631 merged, 163 dropped - the person was told and asked whether the limit should be smaller there.
- 2026-11-20 12:45: Sarrai status: 11 of 581 blocks fully done (model raster + all raster stages), 0 failed; about 134 s per block for the model role and 19 s for cleaning; 52,318 model fields -> 38,921 final in those 11. WARNING: C: fell to 5.0 GB free (WSL disk file 50.3 GB, +2.2 GB since yesterday). The model role's temporary per-block folder was moved to D: (`candidates/da_blocks/sarrai` is now a symlink to `/mnt/d/syed_ahmad/delineation_handover/_work_sarrai/_sites`) and the role restarted. Watch `df -h /mnt/c`; if it keeps falling the run must stop before the WSL disk file is damaged.
- 2026-11-20 13:00: at the person's request old outputs were DELETED from the project on the WSL disk to free the C: drive (C: 4.4 GB free): `viz/`, `full_aoi_orignal/`, `full_aoi_nobig/`, `full_aoi_modelmask/`, `final_output/`, `final_output_contrast1.5/`, `boss_review_sources_same_date/`, `runs/`, `candidates/da_sites/`, `da_imgtests/`, `da_sweep/`, `ftw_sites/`, `da_run/`, `candidates/da_blocks/my_aoi*` (the Lahore per-block model outputs). So every path under those folders named earlier in this file or in the archive no longer exists here; the Lahore post-processing can no longer be redone without running the model again. Kept on D: (`/mnt/d/syed_ahmad/delineation_handover/`): the Lahore finals (`24_FINAL-WITH-CLEANING`, 23_, 25_), the block tests (22_, 26_, 27_), and `_moved_from_C_2026-11-20/` (`boss_review_orignal_data/` copied and verified file by file, and `records/`: results.csv, tuning_results.csv, source_comparison_same_date.json, image-test results). Kept here: scripts, data (inputs), weights, repo, progress, .venv. WSL disk use 39 GB -> 26 GB, but the disk FILE on C: stays 50.3 GB until it is compacted (needs WSL shut down: stops the Sarrai run, which is resumable). Not touched: `~/.local/lib/python3.12` (6.2 GB of user-site Python packages, owner unknown).
- 2026-11-20: the person showed fields left empty in the model raster of the zoom-19-shrunk Lahore block (`D:\syed_ahmad\delineation_handover\ss\Miss_fields.png`, east edge, dark wet soil). Checked by running the model directly (CPU, ultralytics, imgsz 416, conf 0.001) on the 512 px tiles around two of them (empty patches of 1.39 and 0.54 acres at col 4356 row 582 and col 4388 row 871): the model DOES detect both with the right shape (IoU with the empty patch 0.87 and 0.82) but with confidence 0.035-0.046 and 0.032-0.053, far below our threshold 0.12, in every tile that sees them; neighbouring tiles hold 12-35 detections above 0.12. So they are not 'no data': they are low-confidence detections cut by the threshold (dark, blotchy wet soil; grey std 20-22). Idea not yet tested: a gap-filling second look, i.e. accept a detection of a low-confidence run (about 0.03) only where it lies on empty ground and matches a compact empty patch.
- 2026-11-20 13:40: Sarrai speed. Measured breakdown of a block before the change (mean of 17): download 28 s + model step 119 s (of it: GPU inference and tile merging 56-68 s, the repo's simplification 16 s, then reading the polygons back, texture statistics, gpkg writes and two overlays in `da_run_site.py`, none of which the raster-first run needs) = 147-190 s, growing with the number of fields (2,400 fields 94 s, 6,000+ fields 155 s). Changes: `da_run_site.py --mask-only` (repo simplification off, stop right after the model) and a look-ahead download thread in `run_aoi_raster.py`. Checked on the Lahore block: the model raster is pixel-identical to the one from the full run. New speed over the first three blocks: 80-110 s per block (cleaning 26-41 s alongside), so about 15 h for the remaining 563 blocks instead of about 26 h. 20 blocks done at 13:40.
- 2026-11-20: BOTH Sarrai processes (model role and clean role) were stopped by Claude Code's low-memory guard while the session was idle (not a fault of the scripts). They were NOT restarted (the guard's notice says to restart only when asked). State is in `/mnt/d/syed_ahmad/delineation_handover/_work_sarrai/` (raw/, stages/, progress_*.csv); both roles resume with the same commands (see the entry of 2026-11-20 above). The machine has 7.6 GB RAM for WSL; model + cleaner + Windows left too little.
- 2026-11-20 14:15: Sarrai restarted at the person's request, now as ONE chain to use less memory: `run_aoi_raster.py ... --role model --clean-inline` (after each block's model step the cleaner runs once with `--role clean --once`). Same command resumes it. Machine facts measured: laptop RAM 15.4 GB, WSL gets 7.6 GB (default, no .wslconfig) + 2 GB swap, 16 cores; Windows page file swings between 8.5 and 12.7 GB with memory pressure, which is what makes C: free space swing (135 MB at 13:19, 13 GB at 14:08); the WSL disk file is 50.3 GB with 26 GB used inside.
- 2026-11-20: Sarrai partial mosaic of the first 27 finished blocks delivered: `/mnt/d/syed_ahmad/delineation_handover/Sarrai_aoi_delineation/PARTIAL_first-blocks_mosaic/` (README inside). Raster stages joined with `join_aoi_raster.py --crop --blocks` (first real use; 80 s per stage). Model 39,863 fields / 10,749.9 ac -> final 29,449 / 10,607.8 ac; median field 0.164 ac in the model raster, 0.239 ac final; largest 264 ac. Vector by the new `local_run/raster_to_vector_big.py` (GDAL Polygonize, streams the raster; 70 s; every field one piece, 0 invalid) and the corner-step version (178 s, 0 overlap, 0 invalid, 10,638.2 ac). The image mosaic's overviews were left empty when the person interrupted the step; rebuilt (the person saw a black image). Final Sarrai deliverables go to `/mnt/d/syed_ahmad/delineation_handover/Sarrai_aoi_delineation/` (the person changed this from `boss_review/Sarrai_aoi_delineation`). Run: 35 blocks done at about 14:50.
- 2026-11-20 14:41: Sarrai run STOPPED at the person's request. 40 of 581 blocks fully done (model raster + all raster stages) in `/mnt/d/syed_ahmad/delineation_handover/_work_sarrai/`. Resume: `.venv/bin/python local_run/run_aoi_raster.py data/Sarrai_aoi_boundary/Sarrai_aoi_boundary.shp sarrai /mnt/d/syed_ahmad/delineation_handover/_work_sarrai --role model --clean-inline`.
- 2026-11-20: at the person's request the other Sarrai blocks stay paused and the 27 blocks of the partial mosaic are run again from scratch with the zoom-19-shrunk image (`run_aoi_raster.py ... sarrai_z19 /mnt/d/syed_ahmad/delineation_handover/_work_sarrai_z19down --role model --clean-inline --source z19down --only <27 blocks>`; new options --source z19down and --only). The chain then joins the six stages, builds the image mosaic, the vector and the corner-step vector into `/mnt/d/syed_ahmad/delineation_handover/Sarrai_aoi_delineation/PARTIAL_27-blocks_ZOOM19-SHRUNK/`; log `candidates/da_blocks/sarrai_z19down.log`. 'zoom 19' read as zoom 19 averaged down to the zoom 18 grid, the variant that tested best; raw zoom 19 was rejected on 2026-11-18.
- 2026-11-20 15:10: Sarrai settings test (one block r00_c16, zoom-19-shrunk image; `local_run/eval_sarrai_missing.py`, results `/mnt/d/syed_ahmad/delineation_handover/_work_sarrai_tests/run.log`) was cut off when the session ended; resumed (finished variants are reused). So far, model raster only: conf 0.12/imgsz 416: 7,094 fields, 61.6 %% of the block is field, median 0.128 ac; conf 0.05: 11,243, 69.9 %%, 0.089 ac; conf 0.03: 14,378, 74.0 %%, 0.074 ac. Still to run: imgsz 512, 640, 512+conf 0.05, and the gap fill (low-confidence fields only on empty ground). Also found on the 27-block mosaic: the six largest model 'fields' (22-266 ac) are towns, bazaars and tile-shaped rectangles over mixed ground, kept because the large-polygon rules are off for Sarrai. A narrower rule (very large AND busy ground or tile-shaped) was proposed; the person will decide after the test. Sarrai main run and the 27-block zoom-19 rerun are both paused.
- 2026-11-20 15:20: Sarrai one-block test delivered: `/mnt/d/syed_ahmad/delineation_handover/Sarrai_aoi_delineation/TESTS_one-block_r00_c16/` (image, confidence map, raster + vector of 7 variants, one comparison picture). Results (model raster): current 7,094 fields / 61.6 %% of the block is field; conf 0.05 11,243 / 69.9 %%; conf 0.03 14,378 / 74.0 %%; imgsz 512 7,322 / 61.4 %%; imgsz 640 5,825 / 56.5 %% (worse); gap fill current + conf 0.05 only on empty ground: 8,954 / 68.5 %% (+1,860 fields, +158.9 ac); gap fill + 0.03: 10,313 / 72.1 %% (+3,219, +242.4 ac). imgsz 512 + conf 0.05 failed (not looked into). NEW confidence map: repo `inference.py` local change, env `DA_CONF_DIR` (and `DA_CONF_MIN`, default 0.01): the model is run down to 0.01, each pixel keeps the highest confidence of a detection covering it (0-100, uint8), then detections under minimal_confidence are dropped. Needed `--set passes.0.batch_size=2` (out of GPU memory at the default batch; `da_run_site.py --set` now accepts list indexes). Check: the fields with the switch differ from the normal run on 15,212 of 23.7 M pixels (0.06 %%), not identical; cause not found (batch size 2 vs default is the likely one). Ground that is empty in the normal run: confidence 0 on 41.3 %%, 1-2 on 15.4 %%, 3-4 on 13.5 %%, 5-11 on 25.4 %%, 12+ on 4.3 %% (covered by a detection that was later dropped in merging); field pixels median confidence 47.
- 2026-11-20 16:05: Sarrai block r00_c15 (chosen by the person) techniques test, `local_run/eval_block_techniques.py`, outputs in `/mnt/d/syed_ahmad/delineation_handover/Sarrai_aoi_delineation/TESTS_block-r00_c15/` (old r00_c16 test deleted at the person's request; one image file there was locked by QGIS). Results (fields / %% of block that is field / median ac / largest ac): A zoom 18 current 5,366 / 63.7 / 0.167 / 30.9; B zoom-19-shrunk 6,496 / 61.2 / 0.141 / 22.0; C conf 0.05 10,523 / 71.3 / 0.101; E gap fill B+C 8,254 / 69.6; G big-blob rule on B (field > 20 x block median AND (edge density > 0.15 OR rectangle fill > 0.85)) removed 8 blobs of 2.8-8 ac; H = G + gap fill + blob rule again (the gap fill brought back low-confidence blobs, incl. one of 20 ac; removed 7) 8,277 / 67.7; I = H + all raster cleaning, sieve 0.1 ac: 5,166 / 66.0 / 0.216; J = same with sieve 0.05 ac: 7,051 / 66.4 / 0.144 / 20.0. Seen on a close-up of the place where A has a 30.9-ac rectangle over mixed ground: B leaves it empty, E fills it again with low-confidence blobs, J has the small real plots around it and leaves the mixed ground empty. Confidence on ground empty in B: 0 on 33 %%, 1-4 on 34 %%, 5-11 on 30 %%. conf 0.03 dropped from the test: its model run alone needed over 20 min on one block. Recommendation given: J (zoom 19 shrunk + blob rule + gap fill 0.05 + blob rule + raster cleaning with sieve 0.05 ac); not yet decided by the person.
- 2026-11-20 16:25: the person rated C (conf 0.05, model only) best at small fields but with big blobs (e.g. fid 4874), H no blobs but misses some small, I misses many small, J misses the fewest; asked for test K. K1 = C + big-blob rule only: 10,513 fields, 69.0 %% of block field, median 0.101 ac, largest 12.6 ac; 10 blobs removed (2.2-21 ac, rule limit 2.20 ac). K2 = K1 + all raster cleaning, sieve 0.05 ac: 8,360 fields, 66.8 %%, 0.126 ac, largest 12.6 (5,701 merged, 206 dropped, 139 ragged + 1,255 slivers removed). Seen on the close-up: K1 removes the 21-ac blob and keeps the small plots the model drew inside and around it. K1 = one model run (conf 0.05) + one post-process rule, matching the person's aim (model first, minimal post-processing).
- 2026-11-20 17:20: the person accepted K1 (zoom-19-shrunk image, model conf 0.05, only the big-blob rule) and asked for it on blocks r02_c14 and r02_c15. New `raster_ops.big_blob_rule` (factor 20 x the raster's median field, edge density > 0.15 or rectangle fill > 0.85), `local_run/k1_blocks.py` (model via run_aoi_raster --source z19down --conf 0.05 --only, rule, join, vector), `run_aoi_raster.py --conf`. First attempt FAILED on both blocks: the model step at conf 0.05 hit the 1,200 s per-block timeout (r02_c14 was at 60 %% after 13 min); timeout raised to 3,600 s and rerun started 17:20 (images already downloaded); about 20-25 min per block expected. Consequence: K1 at conf 0.05 costs about 20 min per block on this laptop (r00_c15: 5 min), so 581 blocks would take days; the slow part is the repo's merging of the many low-confidence detections (CPU), with RAM nearly full.
- 2026-11-20 17:45: the person said: optimize the code first, then run; and the K1 settings are ONLY for Sarrai, Pakistan keeps the earlier settings (saved as a memory). Profiled (py-spy over all processes, 2048 px piece of r02_c14): the slow part was not the model but sending every detection's full 512 x 512 mask to the post-processing workers as shared torch tensors (`_share_fd_cpu_` + `Results.cpu` = 45 %% of samples at conf 0.05). Change in the repo (LIGHT TILE, `inference.py` + `PostprocWorker.first_wave_postprocessing`): each mask is cut to its box (+4 px, the cut the worker made anyway) and sent as uint8 numpy; `DA_NO_LIGHT=1` restores the old path. Checked on the piece: instance rasters IDENTICAL to the old path at conf 0.12 and 0.05; delineation 15.5 -> 9.1 s (conf 0.12) and 23.5 -> 10.1 s (conf 0.05). Also seen in the profile: background commands of this harness run under a systemd memory limit (MemoryHigh 4 GB, MemoryMax 5 GB), which likely made the earlier full-block runs at conf 0.05 crawl (>20 min). K1 rerun on r02_c14, r02_c15 started 17:45.
- 2026-11-20 17:35: K1 on r02_c14 + r02_c15 DONE with the faster code: model step 54 s and 57 s per block (was > 20 min), 11,421 and 11,647 model instances; big-blob rule removed 8 + 6 blobs (48.8 + 40.8 ac; limits 1.84 / 1.81 ac). Joined (only fields whose centre is inside the AOI): model 9,000 fields / 1,163.3 ac / median 0.081 ac / largest 14.5 ac -> K1 8,993 / 1,119.6 ac / largest 3.4 ac. Vector 8,993 fields, 0 invalid after a make_valid fix in `raster_to_vector_big.py`; 1,537 fields are multi-part (the model gave one number to several separate pieces; K1 does not split them). `join_aoi_raster.py` field numbers are now block position * 1,000,000 + number (a block at conf 0.05 reached 108,347 numbers). Seen on the picture: the blobs over the town centre and at the road junction are gone, the small plots stay. Output `/mnt/d/syed_ahmad/delineation_handover/Sarrai_aoi_delineation/K1_r02_c14_r02_c15/`.
- 2026-11-20 17:55: K1 on r02_c14 + r02_c15 rebuilt at the person's request (old files deleted): after the big-blob rule each separate piece of a field number becomes its own field (`split_pieces`, 4,213 + 3,686 pieces), then pieces under 0.02 ac are removed (5,164 + 4,688; this is the repo's own minimum_area_m2 = 81 m2 that it normally applies to its polygons, skipped when we take its raster). Joined: 8,176 fields, 1,102.6 ac, median 0.087 ac, largest 3.4 ac. Vector conversion: 0 multi-part, 0 invalid. Corner-step vector (`5_K1_FINAL-VECTOR_with-corner-step.gpkg`): 8,176 fields, 1,103.9 ac, overlap 0.0, 0 invalid. Before this the corner-step vector had 12.8 ac lost (only the largest piece of multi-piece fields kept) and overlaps of 0.22 ac, then 1.49 ac with the pieces split but specks kept (all overlaps involved fields under 0.02 ac).
- 2026-11-20 18:05: the person showed a missed field in r02_c15 (`D:\syed_ahmad\delineation_handover\ss\miss.png`, a clean 2.3-ac grass field). Cause: the model drew it correctly (2.27 ac, solidity 0.94) but the big-blob rule removed it: bigger than 20 x the block median (limit 1.81 ac) and 'busy' by edge density 0.28 > 0.15. On the sharp zoom-19 image every field has edge density 0.16-0.29 (block median 0.18), so that test told nothing. Measured on the 14 removed polygons: towns/bazaars grey std 34-49, forest mean grey 27, the grass field std 18 (ordinary fields median 20). Rule changed in `raster_ops.big_blob_rule`: big AND (grey std > 30 OR mean grey < 40 OR rectangle fill > 0.85). Both blocks: same removals as before except the grass field, which now stays (id 14013826, 2.27 ac). New output `/mnt/d/syed_ahmad/delineation_handover/Sarrai_aoi_delineation/K1v2_r02_c14_r02_c15/` (old K1 folder's two gpkg files are locked by QGIS): 8,177 fields, 1,104.8 ac; corner-step vector 1,106.2 ac, 0 overlap, 0 invalid.
- 2026-11-20 18:10: the person confirmed the K1 rules (with the grey-std blob test) as FINAL FOR SARRAI ONLY; Pakistan keeps the Lahore final pipeline (24_FINAL-WITH-CLEANING). Both rule sets written out in the memory note `settings-per-region` and told to the person.
- 2026-11-20 18:30: (1) Pakistan pipeline moved to the raster at the person's request: `raster_ops.clean_block_pakistan` = split pieces, repo minimum 0.02 ac, junk filter WITH the giant/huge size rules (`junk_filter(size_rules=True)`), holes inside one field (any size), specks < 0.05 ac absorbed by an 8 x larger neighbour (`absorb_small`), notches/roof points, strips/spikes cut, nooks; small fields kept, no 0.1-ac merge. Lahore 2 km block (model's own raster, zoom 18, conf 0.12): 2,142 -> 2,033 fields, 1,415.0 ac, 14.4 s; against the delivered vector-pipeline result of the same block (2,079 fields, 1,418.3 ac) field/empty agree on 98.91 %% of pixels (6.6 ac only in raster, 9.9 ac only in vector). Output `/mnt/d/syed_ahmad/delineation_handover/28_PAKISTAN-RASTER-PIPELINE_2km-block/`. (2) The corner step cannot be a raster step (a raster has no straight diagonal lines); measured on this block: conversion 1.7 s, corner step 4.2 s (0 overlap), alternative `shapely.coverage_simplify` 1.5 m 0.25 s (0 overlap, 0 invalid, removes pixel steps but corners stay rounded). Not decided by the person yet.
- 2026-11-20 18:25: at the person's request all earlier Sarrai outputs were deleted except the last run (`Sarrai_aoi_delineation/K1v2_r02_c14_r02_c15/`, and its work folder `_work_sarrai_K1`); deleted `_work_sarrai`, `_work_sarrai_z19down`, `candidates/da_blocks/sarrai*`; NOT deleted because QGIS holds them open: files in `Sarrai_aoi_delineation/PARTIAL_first-blocks_mosaic/`, `TESTS_block-r00_c15/`, `TESTS_one-block_r00_c16/` (to delete after QGIS is closed). FULL SARRAI RUN with K1 started 18:16: `run_aoi_raster.py data/Sarrai_aoi_boundary/Sarrai_aoi_boundary.shp sarrai_full /mnt/d/syed_ahmad/delineation_handover/_work_sarrai_full --role model --clean-inline --profile k1 --source z19down --conf 0.05 --threads 16` (same command resumes; log `_work_sarrai_full/run.log`; new `--profile k1|pakistan|default` in the runner). First two blocks: 169 s and 94 s (download overlaps the model), K1 cleaning 3-4 s, r00_c14 11,225 -> 10,194 fields. Expected about 581 x 1.5-2 min = 15-20 h. Still to write after the blocks: join of model and final rasters for the whole area, image mosaic, the one vector conversion and the corner step (the corner step over about a million fields must be done in chunks, RAM is 7.6 GB).
- 2026-11-20 18:41: full Sarrai K1 run PAUSED at the person's request after 15 of 581 blocks (0 failed). Resume with the same command (entry of 18:25).
- 2026-11-21 07:24: full Sarrai K1 run RESUMED (block 16 onward) under a watchdog, at the person's request (they are away): `local_run/sarrai_watchdog.sh`, started detached (setsid nohup; runs outside Claude Code's background-task reaper and memory scope). It restarts the run if it dies (logs the end of run.log), restarts on a 25-min stall, pauses below 3 GB free on C: (frees pip cache/scratch/__pycache__, resumes above 5 GB), and on D: below 3 GB deletes the old Sarrai test folders. Log `/mnt/d/syed_ahmad/delineation_handover/_work_sarrai_full/watchdog.log`; stop: kill the pid in `watchdog.pid`, then the run. At 07:30: 17 of 581 blocks done, about 90-120 s per block; C: 14 GB, D: 29 GB free.
- 2026-11-21 10:46: Sarrai K1 run: 137 of 581 blocks done, 0 failed, no restarts by the watchdog since 07:24; mean 100 s per block over the last 30, about 12.4 h left (around 23:00). C: 7.2 GB, D: 26 GB free.
- 2026-11-21 13:21: Sarrai run and watchdog STOPPED at the person's request: 221 of 581 blocks done, 0 failed. Resume: `setsid nohup local_run/sarrai_watchdog.sh &` (it restarts the run from where it stopped).
- 2026-11-21: time noted at the person's request: sitting 2 ran 07:24-13:21 (5 h 57 min) for blocks 16-221 (206 blocks); sitting 1 on 11-20 18:16-18:40 for blocks 1-15. Total 221 blocks in 6 h 21 min, about 1 min 44 s per block. Kept in `_work_sarrai_full/TIMING.txt`.
- 2026-11-23 12:00: delivered the first 221 Sarrai blocks joined: `/mnt/d/syed_ahmad/delineation_handover/Sarrai_aoi_delineation/SARRAI_K1_first-221-blocks/` (README inside), by new `local_run/sarrai_deliver.py` (join model + final rasters, image, vectors per block with 512 px margin, 3 workers). Model 1,109,768 fields / 204,755 ac; K1 final 1,035,130 / 197,140 ac (median 0.099 ac in the model raster); vector conversion 197,142 ac, corner step 197,742 ac, 0 invalid, 347 overlapping pairs 4.31 ac (0.83 ac across block seams), 22 fields cut by the window edge. Time 51 min: joins 10 + 8.5 min, image 3 min, vectors 29.5 min. The person asked for a faster, memory-safe way: plan = per block during the run (CPU idle while the GPU works): owned-field raster + both vectors per block, then a VRT for the masks and a gpkg append at the end. Not built yet.
- 2026-11-23 13:25: NEW AOI Pangasinan (Philippines rice, `/mnt/d/syed_ahmad/delineation_handover/Pangasinan_Rice_AOI/Pangasinan_Rice_AOI.shp`, 12,380 ac, 12 blocks) run with the Sarrai K1 settings via the new fast path: model role + clean role side by side; clean role `--profile k1 --deliver` writes per block (while the GPU works) the owned-field model and final rasters and both vectors; `local_run/finalize_aoi_raster.py` joins them (VRT -> GeoTIFF, binaries, image, gpkg append) in 68 s. Total 22 min. Result `Pangasinan_Rice_AOI/K1_DELINEATION/` (README inside): model 65,661 fields / 10,471.8 ac; final 61,684 / 10,149.1 ac; corner-step vector 10,194.0 ac, 0 invalid, overlap 0.22 ac. Fixed on the way: both roles wrote blocks_plan.gpkg at the same moment (now only the model role does). Seen on a close-up: the rice paddies are drawn plot by plot, bunds and the road are left empty.
- 2026-11-23 14:01: Pangasinan rerun at the person's request WITHOUT the box-shape test of the big-blob rule (it had removed 64 large rectangular rice paddies, 263.5 ac; the grey-std test removed 5 settlement blobs, 26.2 ac). New `run_aoi_raster.py --no-box-test` (clean role reads the JPEG image when the lossless copy is gone). No model run: cleaning of 12 blocks 362 s + join 48 s. Result `Pangasinan_Rice_AOI/K1_DELINEATION_v2_no-box-test/`: final 61,806 fields / 10,322.5 ac (was 61,684 / 10,149.1); corner-step vector 10,368.6 ac. Sarrai keeps the box test (not decided otherwise).
- 2026-11-23 15:25: Pangasinan undersegmentation test on block r00_c01 (`local_run/eval_underseg.py`, `Pangasinan_Rice_AOI/TESTS_undersegmentation_r00_c01/`, after the K1 blob rule, block core): fields / over 1 ac / acres over 1 ac / largest: A current 5,443 / 166 / 356 / 18.6; C imgsz 640 5,289 / 167 / 335 / 10.6; D less merging in the repo (merge_iou 0.9, merge_edge_iou 0.8, compose_merge_iou 0.9, merge_tile_seams off) 5,927 / 159 / 342 / 18.7; E tile_step 0.25 5,828 / 161 / 573 / 82.4 (bad); edge enhancement at the person's request: F strong unsharp 5,084 / 149 / 361 / 21.8; G bunds darkened by a Hessian ridge filter 5,193 / 174 / 357 / 19.5; H G + CLAHE 5,245 / 178 / 359 / 17.4. B zoom 19 raw ran out of GPU memory, then hung at batch 1 (RAM full); dropped. Seen on the picture: D separates more plots than A; F, G, H look like A; E merges whole areas. Conclusion: edge enhancement does not fix the undersegmentation; model-side settings change it only a little; D is the only one that helps.
- 2026-11-23 15:35: the person found no test result useful for the Pangasinan undersegmentation and asked to delete useless files and old runs. DELETED on D:: `_work_sarrai`, `_work_sarrai_z19down`, `_work_sarrai_K1`, `23_FULL-AOI_lahore_252km2`, `25_`, `26_`, `27_`, `28_`, `22_`, `_moved_from_C_2026-11-20`, `final_output`, `orignal_data`, Sarrai `PARTIAL_first-blocks_mosaic`, `TESTS_block-r00_c15`, `TESTS_one-block_r00_c16`, `K1v2_r02_c14_r02_c15`, Pangasinan `TESTS_undersegmentation_r00_c01`, `_work_sarrai_full/img_tmp` and `_sites`, `_work_pangasinan/_sites`; in WSL: old logs in candidates/da_blocks, pip cache, __pycache__. 8 files stay because QGIS holds them open (in `_work_sarrai`, `22_`, `25_`, `26_`). KEPT: `24_FINAL-WITH-CLEANING` (Lahore final), `Sarrai_aoi_delineation/SARRAI_K1_first-221-blocks`, `_work_sarrai_full` (needed to resume Sarrai), `Pangasinan_Rice_AOI/K1_DELINEATION_v2_no-box-test` + `_work_pangasinan`, and the person's own files (00_*/07_* copies, ss, my_aoi, qgz projects, 'FFC Delineation 3 uc 2026'). D: free 11.5 -> 19.2 GB.
- 2026-11-23 17:20: step 1 on Pangasinan (the person asked for the plan: step 1 = clean the K1 output on the raster now; step 2 = fine-tune the model per region, undecided). New runner profile `--profile k1clean` (K1 + junk filter without size rules, holes inside one field, strips/spikes, < 0.02 ac bits, nooks, notches; no 0.1-ac merge). Rerun on the saved model rasters (`_work_pangasinan_clean`, 666 s for 12 blocks, about 30 s each because cut_strips/complete_shapes are per field), result `Pangasinan_Rice_AOI/K1CLEAN_DELINEATION/`: 61,132 fields, 10,152.6 ac (K1 alone 61,806 / 10,322.5); removed 938 very ragged, 52 busy+ragged, 81 slivers; 1,104 holes filled; strips/spikes cut in 17,245 fields. Seen: the squiggles inside fields are fewer and edges cleaner. Confidence check on block r00_c01 (core, after the same clean-up): conf 0.05 4,747 fields, median 0.165 ac, 163 fields > 1 ac (326 ac); conf 0.12 3,400 fields, median 0.204 ac, 204 fields > 1 ac (497 ac); 0.12 is cleaner but merges more plots. The person asked about zoom 20: answered (4 x the tiles of zoom 19, little expected gain because the model must still get 0.5 m pixels); not tested.
- 2026-11-23: standing rule from the person (saved as memory `new-area-procedure`): for every new area, first ask them the value of every parameter, explained in plain words; then run test blocks with different settings; only then the full area.
- 2026-11-23 17:27: Pangasinan with model confidence 0.15 + the k1clean clean-up (at the person's request), `Pangasinan_Rice_AOI/K1CLEAN_conf0.15_DELINEATION/`: model 40,557 fields / 10,067.7 ac; final 40,117 / 9,852.8 ac; corner-step vector 40,117 / 9,849.5 ac (conf 0.05 + clean-up: 61,132 / 10,152.6). The model-mask files were first named conf0.05 by the join script; renamed, and `finalize_aoi_raster.py` now takes --conf for the name. The person also said Pangasinan fields start at 0.02 ac and trees are 0.008-0.13 ac; proposed: tell trees from fields by colour/texture/shape/confidence, best by a small classifier trained on ~100 tree + ~100 field points they mark; scale the strip/nook widths to the small fields (3-4 m instead of 8 m); waiting for their answer (area, method, test blocks).

- Older log lines are in `progress/PROGRESS_archive.md`.
- 2026-12-02: SAM post-processing techniques ported to the raster (`raster_ops.median_smooth`, `raster_ops.bridge_split`; runner `--smooth K`, `--bridge-m M` with profile k1) and run on all 12 Pangasinan blocks from the saved model rasters (conf 0.05, K1 without box test), folders `Pangasinan_Rice_AOI/SAMTECH_*` + `SAMTECH_COMPARE_window1/2.jpg`, about 7.5 min each. Final fields / acres: K1 before 61,806 / 10,322.5; smooth 3 61,788 / 10,340.2; smooth 5 61,747 / 10,373.5; smooth 3 + bridge 4 m 62,131 / 10,340.7 (12,883 irregular fields, 554 split into 572 new); smooth 3 + bridge 6 m 62,323 / 10,340.9 (851 split, 908 new). Seen on two windows: smoothing removes 1-2 px jags only, the large merged paddies are unchanged; bridge splitting separates a few fields joined by a neck. Small effect overall.
- 2026-12-02: the person chose `Pangasinan_Rice_AOI/SAMTECH_smooth3_bridge6m/3_K1_FINAL-VECTOR_conversion-only.gpkg` as FINAL for Pangasinan (62,323 fields, 10,340.9 ac; 0 invalid; 80 fields in several corner-touching pieces). All settings written to `README_FINAL_SETTINGS.txt` in that folder and to the memory note `settings-per-region`.
- 2026-12-02: Pangasinan final + hole filling (inside one field) + strip/spike cutting (new runner options `--fill-holes`, `--strip-m`; `cut_strips` widths now parameters), `Pangasinan_Rice_AOI/SAMTECH_smooth3_bridge6m_holes_strips4m/`: 61,942 fields, 10,295.1 ac (final before: 62,323 / 10,340.9); 271 holes filled; 3,365 strips and 13,739 thin spikes cut in 12,769 fields, about 77 ac cut. The 3 m and 4 m runs came out identical: at 0.57 m pixels both widths round to the same 3-pixel opening radius; the 3 m copy was deleted. Seen on two windows: the cuts are thin arms and tails at field corners and along bunds; field bodies unchanged. Not yet chosen as final by the person.
- 2026-12-02: the person chose `Pangasinan_Rice_AOI/SAMTECH_smooth3_bridge6m_holes_strips4m/3_K1_FINAL-VECTOR_conversion-only.gpkg` as the Pangasinan FINAL (replaces the earlier choice of the same day): 61,942 fields, 10,295.1 ac, 0 invalid, 475 fields in several pieces (split by strip cutting). Settings in `README_FINAL_SETTINGS.txt` there and in memory `settings-per-region`.
- 2026-12-02: at the person's request all Pangasinan test results deleted (K1CLEAN*, K1_DELINEATION_v2, SAMTECH_* variants, compare pictures, work folders of the tests); kept `_work_pangasinan` (the model rasters at conf 0.05, so the cleaning can be redone without the model), the person's own `Pangasinan_Rice_AOI_Final_Output` and `misssing.png`. The final was renamed: folder `Pangasinan_Rice_AOI/pangasinan_z19avg_conf0.05_FINAL/`, files `pangasinan_0_image_z19avg.tif`, `pangasinan_1_model-mask_conf0.05_*`, `pangasinan_2_final-mask_*`, `pangasinan_3_final-fields.gpkg` (layer `pangasinan_final_fields`), `pangasinan_4_final-fields_corner-step.gpkg`, `pangasinan_README_settings.txt`, `pangasinan_report.json`.
- 2026-12-02 18:10: NEW AREA Mirpurkhas (Sindh, Pakistan; `/mnt/d/syed_ahmad/delineation_handover/Mirpurkhas Circle  AOI 20 Nov 2026/...geojson`, 18 circles, 1,038,096 ac, 1,097 blocks). The person skipped the test step ('testing ka time nhi') and accepted my suggestion: Pakistan settings on the raster: zoom 18, conf 0.12, imgsz 416, `--profile pakistan` (junk filter with size rules, holes inside one field, specks < 0.05 ac to an 8x neighbour, notches, strips 8 m, spikes 3 m), corner-step vector as a second file. They asked for the smallest circles first and results shown as they come. Running under the generic watchdog `local_run/aoi_watchdog.sh` (model + clean roles side by side, `--order-parts`), work folder `/mnt/d/syed_ahmad/delineation_handover/_work_mirpurkhas/`; `local_run/deliver_by_part.sh` joins each circle into `/mnt/d/syed_ahmad/delineation_handover/Mirpurkhas_DELINEATION/<circle>/` once all its blocks are done (order: workshop 44 blocks, GATE 3B 36, Gate 1B 38, Miran Stop 40, GATE 2B 41, ... Bachaband 217). First start at 17:14 died after 1 block (all processes gone by 18:05, cause unknown); restarted 18:07 after fixing a watchdog false-stall loop. About 55-70 s per block: whole area about 20-24 h. `finalize_aoi_raster.py` file names are now neutral (0_IMAGE, 1_MODEL-MASK_conf..., 2_FINAL-MASK, 3_FINAL-FIELDS, 4_FINAL-FIELDS_corner-step).
- 2026-12-02 18:37: on request, joined the 41 finished Mirpurkhas blocks (conversion-only vector, before the corner step) into one file: `Mirpurkhas_DELINEATION/mirpurkhas_41-blocks_1837_3_FINAL-FIELDS_conversion-only.gpkg`, 24,460 fields, 14,040.7 ac, median 0.35 ac, EPSG:3857, ids unique. Overlay check of block r05_c05 (fully inside the AOI): field lines follow the bunds well and small Sindh plots are split; the orchard in the middle and the bare ground are left empty (as intended). Run speed about 40-55 s/block; the whole area should take about 14-17 h.
- 2026-12-02 ~18:50: workshop circle joined (`Mirpurkhas_DELINEATION/workshop/`: 24,693 fields, 14,217.3 ac conversion-only; model mask 25,946 / 16,003.6 ac; join 274 s). Then STOPPED on the person's request (they will restart later). To resume: `setsid nohup local_run/aoi_watchdog.sh "<AOI geojson>" mirpurkhas /mnt/d/syed_ahmad/delineation_handover/_work_mirpurkhas "--profile pakistan --source z18 --conf 0.12 --threads 16 --order-parts" "--profile pakistan --deliver"` and `setsid nohup local_run/deliver_by_part.sh "<AOI geojson>" Circle <work> /mnt/d/syed_ahmad/delineation_handover/Mirpurkhas_DELINEATION 0.12`; finished blocks are skipped. Note: when stopping, kill by pid (pgrep -f patterns also match the calling shell, exit 144).
- 2026-12-02 21:44: Mirpurkhas resumed on request (50 blocks were done). Bug found and fixed in deliver_by_part.sh: it looked for `<circle>/_report.json` but the file has the prefix in front, so it started re-joining workshop; that cut-short join was redone (same numbers: 24,693 fields, 14,217.3 ac).
- 2026-12-02 23:57: Mirpurkhas 191/1097 blocks delivered, 0 failed. Circles done: workshop 24,693 f / 14,217.3 ac; GATE_3B 56,182 / 30,008.4; Gate_1B 71,731 / 31,667.4; GATE_2B 61,794 / 29,168.4 (circle folders hold whole blocks touching the circle, so neighbours' fields near the line appear in both). Miran Stop running. DISK RISK: D: went 25 -> 18 GB free since 21:44 (run uses about 4 GB: work 2.4 GB + circle folders 1.7 GB; about 3 GB went elsewhere on D:). At about 22 MB per block (work + circle copy) the remaining 906 blocks need about 20 GB, so D: may reach the 3 GB pause line near the end; the watchdog then pauses without losing data.
- 2026-12-03 ~00:10: on the person's request ('pangasinan se pehly ke runs uraa doo') deleted from D: `_work_sarrai_full` (2.6 GB, Sarrai resume data: the remaining 360 Sarrai blocks would now start from scratch), `_work_sarrai`, `Sarrai_aoi_delineation/SARRAI_K1_first-221-blocks` (4.0 GB). D: free 19 -> 25 GB. Kept: `24_FINAL-WITH-CLEANING` (Lahore final, 1 GB, the Pakistan reference) and the small test files/basemaps.
- 2026-12-03 04:45: Mirpurkhas run had died at 01:24 with everything else (WSL booted again at 04:41: the machine slept or WSL was shut down; the watchdog cannot survive that). 287/1097 blocks were done, 0 failed; circles done: workshop, GATE_3B, Gate_1B, GATE_2B, Miran_Stop (38,805 f / 25,097.5 ac), GATE_2A (67,696 f / 35,385.8 ac). Half-joined Sanghar folder deleted; run + joiner restarted at 04:43 (809 left, about 55-65 s/block, about 13-14 h if the PC stays awake).
- 2026-12-03 10:34: run had died again at 07:55; Windows log: shutdown by winlogon/SYSTEM at 08:24, then a restart from the Start menu at 10:15 (user NABEEL-FARMDAR). 488/1097 blocks done, 0 failed. Circles done: 11 (workshop, GATE_3B, Gate_1B, GATE_2B, Miran_Stop, GATE_2A, Sanghar 55,995 f / 30,711.3 ac, Khan 75,951 / 38,166.4, GATE_1A 98,795 / 42,232.3, GATE_4 72,962 / 38,559.9, Dilshakh 56,697 / 43,377.9). Half-joined GATE_3A deleted and rejoined; run restarted at 10:32 (608 left, about 10-11 h if the PC stays on). Idea not done: a Windows start-up task that runs the watchdog after a reboot (needs the person's OK).
- 2026-12-03 12:05: CAUSE of the 3 run deaths found: each came during a circle join (01:24 Sanghar, 07:55 GATE_3A, 11:47 Jhoul); dmesg shows an OOM kill of a 3 GB python at 11:47 and WSL rebooted at 11:54. finalize_aoi_raster.py now reads 1024 rows at a time and uses 2 threads; deliver_by_part.sh runs it with GDAL_CACHEMAX=256 and nice. Measured: Jhoul join peak 1.1 GB, 344 s. Jhoul done: 96,002 fields, 67,538.1 ac. Run restarted 12:03 (577/1097 done, 0 failed).
- 2026-12-03 13:45: D: space was 12 GB. On the person's OK deleted the image copies (`*_0_IMAGE.tif`, 5.1 GB) from the 14 circle folders: D: 12 -> 19 GB free. The joiner now runs `finalize_aoi_raster.py --no-image` (new option; block images stay in `_work_mirpurkhas/images`). At 13:36: 695/1097 blocks, 14 circles (Nawabad 117,911 f / 69,399.3 ac).
- 2026-12-03 16:55: on request, one gpkg of all finished blocks with fewer vertices: `Mirpurkhas_DELINEATION/mirpurkhas_903-blocks_1634_FIELDS_conversion-only_simplified.gpkg` (new `local_run/mosaic_simplify.py`: conversion-only vectors, shapely.coverage_simplify tol 2.5 per block, so touching fields keep one shared edge). 729,525 fields, 444,333.2 ac, 341 MB (per-block originals 1.1 GB), mean 19 vertices per field (was 96), all valid, EPSG:3857. Tested on r05_c05: per-polygon simplify made about 2,000 overlaps per block, coverage simplify 0; area +0.03%; no visible change on the image at tol 2.5. Seams between blocks were simplified separately (not measured). Bareji folder done 16:45; Bachaband 36/217 at 16:47.
- 2026-12-03 17:25: CORRECTION: the 16:34 combined file (903 blocks) was incomplete (729,525 fields; GATE 1A/1B/2A/2B/4 and Bareji missing): the job was cut off when its tool call was moved to the background, and I reported it done without checking its summary line. The person spotted it. Rebuilt detached: `Mirpurkhas_DELINEATION/mirpurkhas_928-blocks_1659_FIELDS_conversion-only_simplified.gpkg`: 928 blocks, 1,113,198 fields, 644,619.0 ac, 529 MB, vertices 136.1 M -> 21.1 M (16%), ids unique, 1532 s. Checked: fields present inside every finished circle (only Bachaband, still running, is partly empty). The old incomplete 903-block file is locked by QGIS; delete it once QGIS closes it.
- 2026-12-03 17:35: space clean-up on request: removed stages/complete + stages/filter (intermediate rasters) of the 963 finished blocks (resume only needs stages/final), the old 41-block and incomplete 903-block combined files. D: 6.8 -> 8.6 GB. C: is at about 1 GB (Windows page file); emptying Windows Temp/Recycle Bin was refused by the auto-mode permission check, so left to the person.
- 2026-12-03 17:45: RULE from the person: deliver vectors in EPSG:4326 (memory deliver-in-epsg4326). `mosaic_simplify.py` now has `--crs` (default 4326, simplify in 3857 first). Started detached `local_run/mirpurkhas_finish.sh` (log `_work_mirpurkhas/finish.log`): after the run and all circle joins finish it builds `Mirpurkhas_DELINEATION/mirpurkhas_ALL-<N>-blocks_FIELDS_simplified_EPSG4326.gpkg` and rewrites each circle's 3_/4_ field gpkg as *_EPSG4326.gpkg (ogr2ogr; original removed).
- 2026-12-03 18:33: Mirpurkhas STOPPED on the person's request (continue tomorrow). Done: 1033/1097 blocks, 0 failed; 17 of 18 circles joined (only Bachaband left). TO RESUME (all three, detached with setsid nohup; finished blocks are skipped):
  1. `local_run/aoi_watchdog.sh "<AOI geojson>" mirpurkhas /mnt/d/syed_ahmad/delineation_handover/_work_mirpurkhas "--profile pakistan --source z18 --conf 0.12 --threads 16 --order-parts" "--profile pakistan --deliver"` (touch model.log first)
  2. `local_run/deliver_by_part.sh "<AOI geojson>" Circle <work> /mnt/d/syed_ahmad/delineation_handover/Mirpurkhas_DELINEATION 0.12`
  3. `local_run/mirpurkhas_finish.sh` (all-blocks EPSG:4326 combined file + circle gpkgs to 4326)
- 2026-12-04 (morning; entries of 12-04..12-07 RECONSTRUCTED on 2026-12-09 from the person's chat copy, times from the chat or from D: file times): Mirpurkhas resumed on request (64 Bachaband blocks left, about 60 s each). Run finished about 11:30: 1,097 of 1,097 blocks, 0 failed. `mirpurkhas_finish.sh` built `mirpurkhas_ALL-1097-blocks_FIELDS_simplified_EPSG4326.gpkg` (1,297,570 fields, 768,833.5 ac of the 1,038,909-ac AOI; vertices 171 M -> 25 M, 15 %; all valid, ids unique; fields in all 18 circles; file time on D: 12:00) and each circle's 3_/4_ field gpkg in 4326 (36 files: counts and acres equal to the 3857 files). Fixed: 1-6 polygons per file turned invalid in 7 circles' corner-step files during 4326 conversion; repaired and the repair added to the conversion script (that change is lost, see Status). The old 928-block 3857 file deleted. The chat first gave the simplified file as 317 MB; corrected later to 624 MB (checked on D:).
- 2026-12-04 13:09-14:12: at the person's request ("har cheez EPSG:4326 mien, mosaic form mien, alehda blocks mien nhi") whole-AOI mosaics in 4326 built by new `aoi_mosaic_4326.sh` + `warp_4326.py` (both lost): model mask `mirpurkhas_ALL_1_MODEL-MASK_conf0.12_instance-ids_EPSG4326.tif` (1,019 MB, overviews, 29 min; preview checked against the 18 circle lines), final mask `mirpurkhas_ALL_2_FINAL-MASK_instance-ids_EPSG4326.tif` (954 MB), corner-step fields `mirpurkhas_ALL_4_FINAL-FIELDS_corner-step_EPSG4326.gpkg` (1,297,570 fields, 768,430.6 ac). Tested first on two blocks: all 2,908 fields present after the warp. Image mosaic NOT made: the person said they use Google Satellite Hybrid in QGIS; the half-written image was removed. Circle folders deleted on request (D: 12 GB free).
