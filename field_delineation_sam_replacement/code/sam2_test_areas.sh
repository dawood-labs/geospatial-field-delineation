#!/bin/bash
# The SAM 2.1 tiny best setting (zoom 19, crop layer 1, pred-iou 0.60, stability 0.85, 32 points) on the four test
# areas, as asked by the person on 2026-12-07. That run stopped after Punjab and Myanmar (Okara started 13:53 and never
# finished, Suphan Buri never ran) when the machine was reinstalled. Rewritten 2026-12-09 and run the same day into a NEW folder
# (...SAM2.1_tiny_z19_crop1_iou0.60_stab0.85_run2026-12-09), all four sites again with this script. Zoom 19 basemaps of Okara / Myanmar / Suphan Buri are fetched on the grid of their
# zoom 18 basemaps if missing. Log: <out>/run.log, errors <out>/errors.log (same layout as the 2026-12-07 folder).
# Sites: SITES="punjab okara" to run only some (default all four, in this order).
# Usage: sam2_test_areas.sh [out_dir]   (default D:\syed_ahmad\delineation_handover\SAM2.1_tiny_z19_crop1_iou0.60_stab0.85)
set -u
cd "$(dirname "$0")/.." || exit 1
OUT="${1:-/mnt/d/syed_ahmad/delineation_handover/SAM2.1_tiny_z19_crop1_iou0.60_stab0.85}"; mkdir -p "$OUT"
PY=".venv/bin/python -W ignore"
z19() {   # z19 <z18 basemap> <z19 out>: bounds of the z18 basemap, fetched at zoom 19
  [ -f "$2" ] && return
  read -r W S E N < <($PY -c "import rasterio,sys; from rasterio.warp import transform_bounds as t; d=rasterio.open(sys.argv[1]); print(*t(d.crs,'EPSG:4326',*d.bounds))" "$1")
  $PY local_run/fetch_basemap.py "$W" "$S" "$E" "$N" "$2" --zoom 19 --pad 0
}
declare -A Z18=([punjab]=data/sample_pk/basemap_z18.tif [myanmar]=data/mapco_part/basemap_z18.tif [okara]=data/okara/basemap_z18.tif [suphanburi]=data/suphanburi/basemap_z18.tif)
declare -A Z19=([punjab]=data/sample_pk/basemap_z19.tif [myanmar]=data/mapco_part/basemap_z19.tif [okara]=data/okara/basemap_z19.tif [suphanburi]=data/suphanburi/basemap_z19.tif)
# OOM guard (2026-12-09, the person's request): one site at a time; while a site runs, if MemAvailable falls below
# FD_MIN_FREE_MB (default 800) the run is stopped (SIGTERM, then SIGKILL) and logged as "STOPPED low memory".
guard() {   # guard <pid> <site>
  local pid=$1 low=${FD_MIN_FREE_MB:-800} peak=0
  while kill -0 "$pid" 2>/dev/null; do
    local avail; avail=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
    local used; used=$(( $(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo) - avail )); [ "$used" -gt "$peak" ] && peak=$used
    if [ "$avail" -lt "$low" ]; then
      echo "$(date +%H:%M) STOPPED $2: low memory (${avail} MB available)" >> "$OUT/run.log"
      pkill -TERM -P "$pid"; kill -TERM "$pid"; sleep 10; pkill -KILL -P "$pid"; kill -KILL "$pid" 2>/dev/null; break
    fi
    sleep 2
  done
  echo "$(date +%H:%M) $2: peak RAM used on the machine ${peak} MB" >> "$OUT/run.log"
}
SITES="${SITES:-punjab myanmar okara suphanburi}"
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
for site in $SITES; do
  ls "$OUT/${site}_SAM2.1-tiny_fields"*.gpkg >/dev/null 2>&1 && { echo "$(date +%H:%M) skip $site (done)" >> "$OUT/run.log"; continue; }
  z19 "${Z18[$site]}" "${Z19[$site]}" 2>>"$OUT/errors.log"
  echo "$(date +%H:%M) start $site" >> "$OUT/run.log"
  ( nice -n 10 $PY local_run/sam2_run_site.py "$site" "${Z19[$site]}" --out-dir "$OUT" 2>>"$OUT/errors.log" | tail -1 >> "$OUT/run.log" ) &
  guard $! "$site"; wait
  sync; sleep 5                        # let the memory settle before the next site
done
echo "$(date +%H:%M) finished" >> "$OUT/run.log"
