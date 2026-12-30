#!/bin/bash
# Downloads only public Natural Earth map data, never user media or coordinates.
set -euo pipefail
cd "$(dirname "$0")/.." 
mkdir -p maps
base="https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson"
get_map() {
  local remote="$1" out="$2"
  local tmp="$out.download"
  curl --fail --location --silent --show-error "$base/$remote" -o "$tmp"
  python3 - "$tmp" <<'PY'
import sys, json
from pathlib import Path
data=json.loads(Path(sys.argv[1]).read_text())
if data.get("type")!="FeatureCollection" or not data.get("features"):
    raise SystemExit("Invalid map data; not installed.")
print(f"Validated {len(data['features']):,} map features.")
PY
  mv "$tmp" "$out"
}
get_map "ne_110m_admin_0_countries.geojson" "maps/countries.geojson"
get_map "ne_10m_populated_places_simple.geojson" "maps/cities.geojson"
echo "Offline maps installed. No media or GPS data was transmitted."
