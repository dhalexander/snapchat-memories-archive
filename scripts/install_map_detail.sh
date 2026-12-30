#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p maps
url="https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_admin_1_states_provinces_lines.geojson"
raw="maps/states.download"
echo "Downloading public state and province boundaries (about 20 MB)..."
curl --fail --location --silent --show-error "$url" -o "$raw"
python3 - "$raw" <<'PY'
import json,sys,math,os
from pathlib import Path
raw=Path(sys.argv[1]);data=json.loads(raw.read_text())
if data.get("type")!="FeatureCollection":raise SystemExit("Unexpected map format")
# Simplify public boundary geometry to about 0.01 degree (~1 km) for fast local navigation.
def simplify(points,eps=.009):
    if len(points)<3:return [[round(x,5),round(y,5)] for x,y,*_ in points]
    keep={0,len(points)-1};stack=[(0,len(points)-1)]
    while stack:
        a,b=stack.pop()
        x1,y1=points[a][:2];x2,y2=points[b][:2]
        dx,dy=x2-x1,y2-y1;den=dx*dx+dy*dy
        far=eps*eps;index=None
        for i in range(a+1,b):
            x,y=points[i][:2]
            t=max(0,min(1,((x-x1)*dx+(y-y1)*dy)/den)) if den else 0
            dist=(x-x1-t*dx)**2+(y-y1-t*dy)**2
            if dist>far:far=dist;index=i
        if index is not None:
            keep.add(index);stack.extend([(a,index),(index,b)])
    return [[round(points[i][0],5),round(points[i][1],5)] for i in sorted(keep)]
features=[]
for f in data.get("features",[]):
    g=f.get("geometry") or {};kind=g.get("type")
    if kind=="LineString":coords=simplify(g["coordinates"])
    elif kind=="MultiLineString":coords=[simplify(line) for line in g["coordinates"] if len(line)>1]
    else:continue
    if coords:features.append({"type":"Feature","properties":{},"geometry":{"type":kind,"coordinates":coords}})
if len(features)<100:raise SystemExit("Boundary dataset incomplete")
tmp=raw.parent/"states.tmp"
tmp.write_text(json.dumps({"type":"FeatureCollection","features":features},separators=(",",":")))
os.replace(tmp,raw.parent/"states.geojson")
raw.unlink()
print(f"Installed {len(features):,} boundary features. Only public geography was downloaded.")
PY
