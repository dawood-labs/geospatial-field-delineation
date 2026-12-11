#!/bin/bash
# While a run_aoi_raster.py run goes on, join each AOI feature (e.g. a Mirpurkhas circle) as soon as all its blocks
# are cleaned and delivered, smallest feature first, into <out>/<feature>/ (2026-12-02). Skips features already done.
# Usage: deliver_by_part.sh <area_file> <name_column> <work_dir> <out_dir> <conf>
cd ~/syed_ahmad/Field_Delineation/field_delineation_handover || exit 1
AREA="$1"; COL="$2"; W="$3"; OUT="$4"; CONF="$5"; L="$W/deliver_by_part.log"
[ -s "$W/_parts.txt" ] || .venv/bin/python -W ignore - "$AREA" "$COL" "$W" > "$W/_parts.txt" 2>> "$L" <<'EOF'
import sys, geopandas as gpd
area, col, W = sys.argv[1:4]; g = gpd.read_file(area).to_crs(3857); p = gpd.read_file(W + "/blocks_plan.gpkg").to_crs(3857)
g["_a"] = g.area; g = g.sort_values("_a")
for r in g.itertuples(): print(str(getattr(r, col)).strip().replace(" ", "_") + "\t" + ",".join(p[p.intersects(r.geometry)].block))
EOF
echo "$(date '+%m-%d %H:%M') started, $(wc -l < "$W/_parts.txt") features" >> "$L"
while true; do
  left=0
  while IFS=$'\t' read -r name blocks; do
    ls "$OUT/$name/"*_report.json > /dev/null 2>&1 && continue   # report is written with the prefix in front
    left=$((left + 1)); missing=0
    for b in ${blocks//,/ }; do [ -f "$W/deliver/vector_corner/$b.gpkg" ] || { missing=1; break; }; done
    if [ $missing -eq 0 ]; then
      echo "$(date '+%m-%d %H:%M') joining $name" >> "$L"
      GDAL_CACHEMAX=256 GDAL_NUM_THREADS=2 nice -n 10 .venv/bin/python -W ignore local_run/finalize_aoi_raster.py "$W" "$OUT/$name" --blocks "$blocks" --conf "$CONF" --prefix "mirpurkhas_${name}_" --no-image >> "$L" 2>&1
      echo "$(date '+%m-%d %H:%M') done $name" >> "$L"
    fi
  done < "$W/_parts.txt"
  [ $left -eq 0 ] && { echo "$(date '+%m-%d %H:%M') all features done" >> "$L"; break; }
  sleep 120
done
