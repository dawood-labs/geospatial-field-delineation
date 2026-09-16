# geospatial-field-delineation

Get **field boundaries** — the outline of every agricultural parcel — for any area of interest, as a
GeoPackage you can open in QGIS.

This tool does **not** train a model and does **not** download satellite imagery. It reads boundaries that
have already been produced for the whole world by the open **Fields of The World (FTW)** project, keeps the
ones inside your area, cleans them, measures them, and writes the result to disk.

A run over a few hundred thousand acres takes a couple of minutes and needs no account, no API key and no
cloud credentials.

---

## 1. What you get

For an area called `my_aoi`, country `KE`, year `2025`:

| File | What it is |
|---|---|
| `ftw_KE_2025_my_aoi.gpkg` | The field polygons. Open this in QGIS. |
| `ftw_KE_2025_my_aoi.parquet` | The same polygons for Python (`geopandas.read_parquet`), much faster to load. |
| `ftw_KE_2025_my_aoi_fieldmask.tif` | A raster: 1 = inside a field, 0 = not a field, 255 = outside the AOI. |
| `ftw_KE_2025_my_aoi_stats.json` | The numbers that tell you whether the result is usable (see §6). |
| `ftw_KE_2025_my_aoi_manifest.json` | Exactly what was run: config, versions, timings, output paths. |

Columns in the polygon layer:

| Column | Meaning |
|---|---|
| `field_id` | Row number, 1…N, assigned by this tool. |
| `ftw_id` | The field's id in the FTW dataset. |
| `ftw_year` | Year of the imagery the boundary came from. |
| `ftw_area_m2` | Area as published by FTW, in square metres. |
| `confidence` | FTW's own confidence, 0–100. Higher is better. |
| `area_acres` | Area measured **after clipping**, in the AOI's own UTM zone. Trust this one. |
| `compactness` | 1.0 = a circle, near 0 = a long thin sliver. Useful for spotting junk shapes. |
| `admin1` | Province / state code from FTW. |
| `aoi_name` | Which AOI this field belongs to. |
| `geometry` | The polygon, in EPSG:4326 (longitude / latitude). |

---

## 2. Install

Python 3.10 or newer.

```bash
git clone git@github.com:dawood-labs/geospatial-field-delineation.git
cd geospatial-field-delineation
python -m venv .venv && source .venv/bin/activate      # optional but recommended
pip install -r requirements.txt
```

Check that everything is in place:

```bash
python -c "import ftw_tier0; ftw_tier0.check_environment()"
```

---

## 3. Quickstart

**Step 1 — put your area in a file.** Any polygon file QGIS can write: GeoPackage, Shapefile or GeoJSON. It
must have a CRS and it must contain polygons, not points or lines. One polygon is enough; several are fine,
they get merged into one outline.

**Step 2 — copy the example config and edit it.**

```bash
cp config.example.json my_config.json
```

Change at least these four values:

```json
"aoi_path": "data/my_aoi.gpkg",
"country_code": "KE",
"year": 2025,
"out_dir": "outputs/my_aoi_2025"
```

`country_code` is the 2-letter ISO code of the country your AOI is in (KE = Kenya, PK = Pakistan,
BR = Brazil …). FTW stores its data per country, so this tells the tool which file to read.

**Step 3 — try a small run first, then the real one.**

```bash
python run_ftw.py my_config.json --dry-run     # a few thousand fields, into outputs/.../_dryrun/
python run_ftw.py my_config.json               # the full area
```

The dry run costs a few seconds and shows whether the country, year and area are right before you wait for
the full download.

From Python instead of the command line:

```python
import json, ftw_tier0 as ftw
results = ftw.run_pipeline(json.load(open("my_config.json")))
print(ftw.summarize(results))
```

---

## 4. Config reference

Every key, with its default. Unknown keys are rejected with a "did you mean…" hint, so a typo fails
immediately instead of being ignored.

### `input`

| Key | Default | Meaning |
|---|---|---|
| `aoi_path` | — (required) | Path to your polygon file. |
| `aoi_layer` | `null` | Layer name; needed only for a GeoPackage with several layers. |
| `aoi_name_field` | `null` | A column name. If set, each distinct value becomes a **separate AOI** with its own output files. Use it to process districts one by one instead of one huge area. |
| `country_code` | — (required) | 2-letter ISO country code. |
| `year` | — (required) | Which FTW year to take, e.g. `2025`. If that year has no data in your area, the error lists the years that do. |

### `query`

| Key | Default | Meaning |
|---|---|---|
| `bbox_buffer_deg` | `0.01` | Widens the search box by about a kilometre so fields on the edge are not missed. |
| `partition_uri` | `null` | Advanced: read a specific FTW file instead of the country partition. |
| `dry_run` | `false` | Fetch at most `dry_run_rows` fields, write to `_dryrun/`, cache nothing. |
| `dry_run_rows` | `5000` | How many fields a dry run fetches. |

### `refine`

| Key | Default | Meaning |
|---|---|---|
| `clip_mode` | `"clip"` | `clip` = cut fields at the AOI edge; `within` = keep only fields fully inside; `intersects` = keep whole fields that touch the AOI. |
| `min_acres` | `0.25` | Drop fields smaller than this. Raise it if you only want real parcels; lower it where fields are tiny. |
| `max_acres` | `null` | Drop fields larger than this, e.g. one huge wrongly merged shape. |
| `confidence_min` | `null` | Keep only fields with FTW confidence ≥ this (0–100). |
| `keep_null_confidence` | `true` | Keep fields whose confidence is missing. |
| `explode_multipart` | `true` | Split multi-part shapes into separate rows, so one row = one parcel. |

### `output`

| Key | Default | Meaning |
|---|---|---|
| `out_dir` | — (required) | Where files are written. |
| `formats` | `["gpkg","parquet"]` | Which vector formats to write. |
| `write_mask` | `true` | Also write the field / no-field raster. |
| `mask_res_m` | `10` | Raster pixel size in metres. |
| `max_mask_pixels` | `150000000` | Safety cap; a bigger AOI needs a coarser `mask_res_m`. |
| `overwrite` | `false` | Redo AOIs whose output already exists. Without it, finished AOIs are skipped. |

### `runtime`

| Key | Default | Meaning |
|---|---|---|
| `memory_limit` | `"8GB"` | Memory DuckDB may use. Keep it below about 80 % of the machine's RAM. |
| `threads` | `null` | DuckDB threads; `null` lets DuckDB decide. |
| `cache_dir` | `null` | Where fetched fields are cached; `null` means `<out_dir>/_cache`. |
| `force_refetch` | `false` | Ignore the cache and download again. |

---

## 5. How it works

```
your AOI file
   │  read, repair invalid shapes, merge into one outline (EPSG:4326)
   ▼
FTW country partition on Source Cooperative (public S3, no credentials)
   │  DuckDB reads only the rows whose bounding box overlaps yours, for the year you asked for
   ▼
candidates (cached on disk, so a re-run costs nothing)
   │  refine: confidence filter → clip to the AOI → measure acres and compactness → size filter
   ▼
diagnose: rasterise the fields to see how much of the AOI they really cover
   │
   ▼
write: GeoPackage, Parquet, mask raster, stats, manifest
```

Two details worth knowing:

- **Only the needed rows are downloaded.** The query filters on each field's stored bounding box and on the
  year, so a small AOI reads a small slice of a large country file.
- **Areas are measured in metres, never in degrees.** The tool picks the UTM zone of your AOI and measures
  there, so the acres are right.

---

## 6. Reading `stats.json`

| Field | What it tells you |
|---|---|
| `n_fields` | How many fields were kept. |
| `aoi_acres` / `total_acres` | Size of your AOI, and the total field area inside it. |
| `coverage_pct` | Share of the AOI covered by fields. Low is normal where there is forest, water or town. |
| `acres_median`, `acres_p10`, `acres_p90` | Typical field size. Compare with what you know about the area: a median far below reality means FTW has split real parcels. |
| `pct_under_1_acre` | Share of very small fields. |
| `compactness_median` | Shape quality; well below about 0.3 means many sliver shapes. |
| `redundant_area_pct` | How much field area overlaps other fields. A few tenths of a percent is normal; several percent means duplicates. |
| `confidence_median`, `confidence_null_pct` | FTW's confidence in this area. |
| `years`, `admin1` | Which years and provinces the fields came from. |

**Sanity check before using the result:** open the GeoPackage in QGIS over a satellite basemap and zoom into
a few places. These boundaries are predictions, not a land registry: expect merged neighbours, missed small
plots and slightly rounded corners.

---

## 7. Using the fields afterwards

The usual next step is to attach information to each field ("zonal statistics"): take a raster you already
have — a crop map, NDVI, a classification — and, for every field polygon, summarise the pixels inside it:
the most common class, the mean value, the share of pixels above a threshold.

`geopandas` plus `rasterio.features.rasterize` is enough: rasterise `field_id` onto the raster's grid, then
group the pixel values by that id. Keep a count of how many pixels each field actually had and ignore fields
with too few — a 0.4-acre field holds only about 16 pixels at 10 m.

---

## 8. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `Zero rows for year=…` | Wrong year or wrong country for this AOI. The message lists the years available in your box; pick one of those. |
| `CONFIG ERROR: unknown key …` | A typo in the config; the message suggests the closest valid key. |
| `AOI has no CRS` | The polygon file has no coordinate system. Assign one in QGIS (usually EPSG:4326) and save again. |
| The run is killed, or the machine freezes | `memory_limit` is too high for the machine, or the AOI is huge. Lower it, or split the AOI with `aoi_name_field`. |
| Fetch is slow | It downloads over the internet; the first run for an area is the slow one, and the result is cached. Use `--dry-run` while you are still deciding. |
| A second run does nothing | Outputs already exist. That is deliberate — pass `--overwrite`. |
| Fields look cut off at the AOI edge | That is `clip_mode: "clip"`. Use `"intersects"` to keep whole fields that cross the boundary. |
| `Parser Error` mentioning `np.float64` | An old copy of this tool with a numpy 2 bounding box. Pull the latest version, where the values are cast to plain floats. |

---

## 9. Repository layout

```
ftw_tier0.py           the library: AOI loading, fetch, refine, diagnose, write
run_ftw.py             command-line entry point (reads a config file)
config.example.json    a config to copy and edit
ftw_tier0_v1.ipynb     the notebook the library was extracted from
requirements.txt       Python dependencies
```

`ftw_tier0.py` is organised in the order the pipeline runs, and each section starts with a `CELL n` banner.
The entry point is `run_pipeline(cfg)`.

---

## 10. Glossary

- **AOI** — area of interest: the outline of the region you want fields for.
- **CRS / EPSG code** — the coordinate system. EPSG:4326 is longitude/latitude in degrees; a UTM zone
  (EPSG:326xx / 327xx) is in metres and is what you measure areas in.
- **Bounding box (bbox)** — the smallest rectangle around a shape, used to pre-filter data quickly.
- **GeoPackage (.gpkg)** — a single-file vector format that opens directly in QGIS.
- **(Geo)Parquet (.parquet)** — a compressed columnar file; the fast way to read data back into Python.
- **Raster mask** — an image where each pixel says yes or no; here, whether the pixel is inside a field.
- **Acre** — 4,046.86 m². One hectare is 2.471 acres. At 10 m pixels, one acre is about 40 pixels.

---

## 11. Data source and license

Field boundaries come from **Fields of The World (FTW)**, published openly on Source Cooperative
(`s3://ftw/global-data/predictions/vectors/alpha`) and read anonymously, without an AWS account. Follow
FTW's own license and attribution terms when publishing results derived from their data.

The code in this repository is MIT licensed; see `LICENSE`.
