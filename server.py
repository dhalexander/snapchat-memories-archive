#!/usr/bin/env python3
"""Loopback-only server; all library state is stored on the attached drive."""
import argparse, json, mimetypes, re, secrets, sqlite3, threading, webbrowser
import hashlib, shutil, subprocess, zipfile, os, uuid, tempfile, math
from collections import defaultdict
from scripts.build_index import get_timestamp, load_tags
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

APP = Path(__file__).resolve().parent
ROOT = APP.parent
DATA = APP / "data"
DB = DATA / "library.sqlite3"
INDEX = DATA / "library.js"
MEDIA_ROOT = ROOT / "final_memories"
ID_RE = re.compile(r"[0-9a-f]{24}\Z")
MEDIA_EXT = {".jpg", ".jpeg", ".mp4", ".mov"}
LOCK = threading.RLock()
TOKEN = secrets.token_urlsafe(32)
JOB_LOCK = threading.RLock()
JOB = {"state":"idle"}
MAPS=APP/"maps"
COUNTRIES=MAPS/"countries.geojson"
CITIES=MAPS/"cities.geojson"

def connect():
    cx = sqlite3.connect(DB, timeout=15)
    cx.row_factory = sqlite3.Row
    return cx

def safe_path(record):
    name = record.get("name")
    folder = record.get("folder", "final_memories")
    if not isinstance(name, str) or Path(name).name != name or name.startswith("."):
        raise ValueError("Invalid file name")
    if not isinstance(folder, str) or not re.fullmatch(r"final_memories(?:_\d+)?", folder):
        raise ValueError("Invalid media folder")
    path = ROOT / folder / name
    if path.suffix.lower() not in MEDIA_EXT or path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Invalid media path")
    return path

def load_index():
    if not INDEX.is_file():
        raise SystemExit("Media index is missing. Run scripts/build_index.py first.")
    text = INDEX.read_text(encoding="utf-8").strip()
    prefix = "window.MEMORIES_DATA = "
    if not text.startswith(prefix): raise SystemExit("Invalid media index.")
    data = json.loads(text[len(prefix):].rstrip(";"))
    if not isinstance(data, dict) or not isinstance(data.get("records"), list):
        raise SystemExit("Run scripts/build_index.py before starting the server.")
    return data["records"]

def initialize():
    DATA.mkdir(exist_ok=True)
    records = load_index()
    with LOCK, connect() as cx:
        cx.execute("""CREATE TABLE IF NOT EXISTS media (
          id TEXT PRIMARY KEY, record TEXT NOT NULL,
          deleted_at TEXT, purged_at TEXT, favorite INTEGER NOT NULL DEFAULT 0)""")
        cx.execute("CREATE TABLE IF NOT EXISTS albums (id TEXT PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE NOT NULL, created_at TEXT NOT NULL)")
        cx.execute("CREATE TABLE IF NOT EXISTS album_items (album_id TEXT NOT NULL, media_id TEXT NOT NULL, PRIMARY KEY(album_id,media_id))")
        cx.execute("CREATE TABLE IF NOT EXISTS imports (id INTEGER PRIMARY KEY, created_at TEXT, folders TEXT, added INTEGER, duplicates INTEGER, thumbnails INTEGER)")
        cx.execute("CREATE TABLE IF NOT EXISTS vision_data (media_id TEXT PRIMARY KEY, text TEXT, labels TEXT, frames INTEGER, error TEXT, updated_at TEXT)")
        cx.execute("CREATE TABLE IF NOT EXISTS location_data (media_id TEXT PRIMARY KEY, place TEXT, city TEXT, region TEXT, country TEXT, indexed_at TEXT)")
        cx.execute("CREATE TABLE IF NOT EXISTS hashes (media_id TEXT PRIMARY KEY, size INTEGER, mtime INTEGER, digest TEXT)")
        for r in records:
            ident = r.get("id", "")
            if not isinstance(ident,str) or not ID_RE.fullmatch(ident): continue
            try: safe_path(r)
            except ValueError: continue
            cx.execute("""INSERT INTO media (id,record) VALUES (?,?)
                       ON CONFLICT(id) DO UPDATE SET record=excluded.record""",
                       (ident,json.dumps(r,separators=(",",":"))))
        total = cx.execute("SELECT count(*) FROM media WHERE purged_at IS NULL").fetchone()[0]
    return total

def library():
    with LOCK, connect() as cx:
        rows = cx.execute("SELECT * FROM media WHERE purged_at IS NULL").fetchall()
        albums=albums_data(cx)
        imports=[dict(r) for r in cx.execute("SELECT * FROM imports ORDER BY id DESC LIMIT 20")]
        folders=[p.name for p in scan_folders()]
        vision={r["media_id"]:dict(r) for r in cx.execute("SELECT * FROM vision_data")}
        locations={r["media_id"]:dict(r) for r in cx.execute("SELECT * FROM location_data")}
    results=[]
    for row in rows:
        r=json.loads(row["record"])
        r["deleted_at"]=row["deleted_at"]
        r["favorite"]=bool(row["favorite"])
        if v:=vision.get(row["id"]):
            r["text"]=v["text"] or "";r["labels"]=json.loads(v["labels"] or "[]")
            r["vision_frames"]=v["frames"];r["vision_error"]=v["error"];r["vision_indexed"]=not v["error"]
        if loc:=locations.get(row["id"]):
            r["place"]=loc["place"];r["city"]=loc["city"];r["region"]=loc["region"];r["country"]=loc["country"]
            r["location_indexed"]=True
        results.append(r)
    return {"version":4,"server":True,"token":TOKEN,"records":results,"albums":albums,"imports":imports,"folders":folders,"job":job_status(),"mapsReady":COUNTRIES.is_file() and CITIES.is_file()}

def get_media(ident):
    if not ID_RE.fullmatch(ident):return None
    with LOCK, connect() as cx:
        row=cx.execute("SELECT record FROM media WHERE id=? AND purged_at IS NULL",(ident,)).fetchone()
    if not row:return None
    return safe_path(json.loads(row["record"]))

def mutate(action, ids, value=None, confirmation=None):
    if not isinstance(ids,list) or not ids or len(ids)>100000 or any(not isinstance(i,str) or not ID_RE.fullmatch(i) for i in ids):
        raise ValueError("Invalid selection")
    ids=list(dict.fromkeys(ids))
    if action not in {"delete","restore","favorite","purge"}: raise ValueError("Invalid action")
    if action=="purge" and (confirmation!="DELETE" or len(ids)!=1):
        raise ValueError("Permanent deletion requires typing DELETE and selecting one item.")
    if action=="favorite" and not isinstance(value,bool): raise ValueError("Invalid favorite state")
    stamp=datetime.now(timezone.utc).isoformat()
    changed=[]
    with LOCK, connect() as cx:
        rows=[]
        for ident in ids:
            row=cx.execute("SELECT * FROM media WHERE id=? AND purged_at IS NULL",(ident,)).fetchone()
            if not row: raise ValueError("A selected memory does not exist")
            if action=="purge" and not row["deleted_at"]: raise ValueError("Move memory to Recently Deleted first.")
            if action=="delete" and row["deleted_at"]: continue
            if action=="restore" and not row["deleted_at"]: continue
            rows.append(row)
        for row in rows:
            ident=row["id"]
            if action=="delete":
                # Soft deletion is intentionally database-only: no bytes are moved or removed.
                cx.execute("UPDATE media SET deleted_at=? WHERE id=?",(stamp,ident))
                changed.append({"id":ident,"deleted_at":stamp})
            elif action=="restore":
                cx.execute("UPDATE media SET deleted_at=NULL WHERE id=?",(ident,))
                changed.append({"id":ident,"deleted_at":None})
            elif action=="favorite":
                cx.execute("UPDATE media SET favorite=? WHERE id=?",(int(value),ident))
                changed.append({"id":ident,"favorite":value})
            else:
                # This endpoint only removes the exact indexed, already-soft-deleted media file.
                file=safe_path(json.loads(row["record"]))
                if file.exists():
                    if not file.is_file(): raise ValueError("Media path is not a regular file")
                    file.unlink()
                # Remove the generated thumbnail too. The raw ZIP backup is never touched.
                thumb=APP/"thumbnails"/(ident+".jpg")
                try:
                    if thumb.is_file() and not thumb.is_symlink():thumb.unlink()
                except OSError:
                    pass
                cx.execute("UPDATE media SET purged_at=?,favorite=0 WHERE id=?",(stamp,ident))
                cx.execute("DELETE FROM album_items WHERE media_id=?",(ident,))
                cx.execute("DELETE FROM vision_data WHERE media_id=?",(ident,))
                cx.execute("DELETE FROM location_data WHERE media_id=?",(ident,))
                changed.append({"id":ident,"purged":True})
    return changed

def scan_folders():
    return sorted(p for p in ROOT.iterdir() if p.is_dir() and not p.is_symlink()
                  and re.fullmatch(r"final_memories(?:_\d+)?",p.name))

def albums_data(cx):
    result=[]
    for a in cx.execute("SELECT * FROM albums ORDER BY name COLLATE NOCASE"):
        members=[r[0] for r in cx.execute(
            "SELECT ai.media_id FROM album_items ai JOIN media m ON m.id=ai.media_id WHERE ai.album_id=? AND m.purged_at IS NULL",(a["id"],))]
        result.append({"id":a["id"],"name":a["name"],"members":members})
    return result

def valid_ids(ids):
    if not isinstance(ids,list) or not ids or len(ids)>100000 or any(not isinstance(i,str) or not ID_RE.fullmatch(i) for i in ids):
        raise ValueError("Invalid media selection")
    return list(dict.fromkeys(ids))

def album_action(body):
    action=body.get("action"); ident=body.get("album")
    with LOCK, connect() as cx:
        if action=="album_create" or action=="album_rename":
            name=body.get("name")
            if not isinstance(name,str) or not 1<=len(name.strip())<=100:raise ValueError("Album name must be 1–100 characters")
            name=name.strip()
            if action=="album_create":
                ident=uuid.uuid4().hex
                cx.execute("INSERT INTO albums VALUES (?,?,?)",(ident,name,datetime.now(timezone.utc).isoformat()))
            else:
                if not cx.execute("SELECT 1 FROM albums WHERE id=?",(ident,)).fetchone():raise ValueError("Album not found")
                cx.execute("UPDATE albums SET name=? WHERE id=?",(name,ident))
        elif action=="album_delete":
            cx.execute("DELETE FROM album_items WHERE album_id=?",(ident,))
            cx.execute("DELETE FROM albums WHERE id=?",(ident,))
        elif action in {"album_add","album_remove"}:
            if not cx.execute("SELECT 1 FROM albums WHERE id=?",(ident,)).fetchone():raise ValueError("Album not found")
            ids=valid_ids(body.get("ids"))
            for media_id in ids:
                if action=="album_add":
                    if not cx.execute("SELECT 1 FROM media WHERE id=? AND deleted_at IS NULL AND purged_at IS NULL",(media_id,)).fetchone():
                        raise ValueError("A selected memory is not in the active library")
                    cx.execute("INSERT OR IGNORE INTO album_items VALUES (?,?)",(ident,media_id))
                else:cx.execute("DELETE FROM album_items WHERE album_id=? AND media_id=?",(ident,media_id))
        else:raise ValueError("Unknown album action")
        return {"albums":albums_data(cx),"album":ident}

def job_status():
    with JOB_LOCK:return dict(JOB)

def job_update(**changes):
    with JOB_LOCK:JOB.update(changes)

def start_job(kind, ids=None):
    with JOB_LOCK:
        if JOB.get("state")=="running":raise ValueError("An import or export is already running")
        if kind=="export":ids=valid_ids(ids)
        JOB.clear();JOB.update({"state":"running","kind":kind,"done":0,"total":0,"message":"Preparing..."})
        def run():
            try:
                result={"import":import_media,"export":lambda:export_media(ids),"vision":vision_index,"vision_test":lambda:vision_index(3),"locations":location_index}[kind]()
                job_update(state="done",result=result,message="Complete")
            except Exception as exc:job_update(state="error",message=str(exc))
        threading.Thread(target=run,daemon=True).start()
    return {"job":job_status()}

def digest_file(ident,path):
    st=path.stat()
    with LOCK,connect() as cx:
        row=cx.execute("SELECT * FROM hashes WHERE media_id=?",(ident,)).fetchone()
    if row and row["size"]==st.st_size and row["mtime"]==st.st_mtime_ns:return row["digest"]
    with path.open("rb") as f:digest=hashlib.file_digest(f,"sha256").hexdigest()
    with LOCK,connect() as cx:
        cx.execute("INSERT OR REPLACE INTO hashes VALUES (?,?,?,?)",(ident,st.st_size,st.st_mtime_ns,digest))
    return digest

def thumbnail(file,ident):
    directory=APP/"thumbnails";directory.mkdir(exist_ok=True)
    dest=directory/(ident+".jpg")
    if dest.is_file() and dest.stat().st_size:return "thumbnails/"+dest.name
    ffmpeg=shutil.which("ffmpeg")
    if not ffmpeg:return None
    temp=directory/(ident+".tmp.jpg")
    try:
        result=subprocess.run([ffmpeg,"-nostdin","-v","error","-y","-i",str(file),"-frames:v","1",
            "-vf","scale=420:420:force_original_aspect_ratio=decrease:force_divisible_by=2","-q:v","5",str(temp)],
            capture_output=True,timeout=60)
        if result.returncode==0 and temp.exists() and temp.stat().st_size:
            os.replace(temp,dest);return "thumbnails/"+dest.name
    except (OSError,subprocess.TimeoutExpired):pass
    finally:
        if temp.exists():temp.unlink()
    return None

def import_media():
    folders=scan_folders()
    with LOCK,connect() as cx:
        existing=cx.execute("SELECT id,record,purged_at FROM media").fetchall()
    known={row["id"] for row in existing}
    sizes=defaultdict(list)
    for row in existing:
        if row["purged_at"]:continue
        path=safe_path(json.loads(row["record"]))
        if path.is_file():sizes[path.stat().st_size].append((row["id"],path))
    pending=[]
    for folder in folders:
        for file in sorted(folder.iterdir()):
            if file.is_symlink() or not file.is_file() or file.name.startswith(".") or file.suffix.lower() not in MEDIA_EXT:continue
            key=file.name if folder.name=="final_memories" else folder.name+"/"+file.name
            ident=hashlib.sha256(key.encode()).hexdigest()[:24]
            if ident not in known:pending.append((folder,file,ident))
    total=len(pending);job_update(total=total,message=f"Found {total:,} new files")
    data_by_folder={}
    added=duplicates=thumbs=0
    for n,(folder,file,ident) in enumerate(pending,1):
        if folder not in data_by_folder:
            job_update(message=f"Reading metadata in {folder.name}")
            try:data_by_folder[folder]=load_tags(folder)
            except (SystemExit,ValueError,OSError):data_by_folder[folder]={}
        meta=data_by_folder[folder].get(file.name,{})
        kind="photo" if file.suffix.lower() in {".jpg",".jpeg"} else "video"
        values=(meta.get("DateTimeOriginal"),meta.get("CreateDate")) if kind=="photo" else (meta.get("CreationDate"),meta.get("CreateDate"))
        timestamp=next((t for v in values if (t:=get_timestamp(v))),None) or get_timestamp(file.name)
        timestamp=timestamp or datetime.fromtimestamp(file.stat().st_mtime,timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z")
        record={"id":ident,"name":file.name,"folder":folder.name,"date":timestamp[:10],"timestamp":timestamp,"type":kind}
        for src,dst in [("GPSLatitude","lat"),("GPSLongitude","lon")]:
            try:
                if src in meta:record[dst]=float(meta[src])
            except (TypeError,ValueError):pass
        candidates=sizes[file.stat().st_size]
        if candidates:
            d=digest_file(ident,file)
            for other,path in candidates:
                if path.is_file() and digest_file(other,path)==d:
                    record["duplicate_of"]=other;duplicates+=1;break
        record["thumb"]=thumbnail(file,ident)
        if record["thumb"]:thumbs+=1
        with LOCK,connect() as cx:
            cx.execute("INSERT OR IGNORE INTO media (id,record) VALUES (?,?)",(ident,json.dumps(record,separators=(",",":"))))
        sizes[file.stat().st_size].append((ident,file));added+=1
        job_update(done=n,message=f"Indexed {n:,} of {total:,}")
    with LOCK,connect() as cx:
        cx.execute("INSERT INTO imports (created_at,folders,added,duplicates,thumbnails) VALUES (?,?,?,?,?)",
                   (datetime.now(timezone.utc).isoformat(),json.dumps([p.name for p in folders]),added,duplicates,thumbs))
    return {"added":added,"duplicates":duplicates,"thumbnails":thumbs}

def export_media(ids):
    with LOCK,connect() as cx:
        chosen=[]
        for ident in ids:
            row=cx.execute("SELECT record FROM media WHERE id=? AND deleted_at IS NULL AND purged_at IS NULL",(ident,)).fetchone()
            if not row:raise ValueError("A selected memory is no longer in the active library")
            record=json.loads(row["record"]);path=safe_path(record)
            if not path.is_file():raise ValueError("A selected media file is missing")
            chosen.append((record,path))
    directory=APP/"exports";directory.mkdir(exist_ok=True)
    total_bytes=sum(p.stat().st_size for r,p in chosen)
    if shutil.disk_usage(directory).free<total_bytes+10_000_000:raise ValueError("Not enough free space on the drive for this export")
    stamp=datetime.now().strftime("%Y%m%d-%H%M%S")
    name=f"memories-{stamp}-{secrets.token_hex(3)}.zip"
    temp=directory/(name+".partial");dest=directory/name
    job_update(total=len(chosen),message="Creating ZIP on the drive")
    try:
        with zipfile.ZipFile(temp,"w",compression=zipfile.ZIP_STORED,strict_timestamps=False) as z:
            for i,(record,path) in enumerate(chosen,1):
                z.write(path,arcname=record.get("folder","final_memories")+"/"+path.name)
                job_update(done=i,message=f"Exported {i:,} of {len(chosen):,}")
        os.replace(temp,dest)
    finally:
        if temp.exists():temp.unlink()
    return {"filename":name,"count":len(chosen),"bytes":dest.stat().st_size}

def vision_index(limit=None):
    with LOCK,connect() as cx:
        rows=cx.execute("""SELECT m.id,m.record FROM media m LEFT JOIN vision_data v ON m.id=v.media_id
            WHERE m.deleted_at IS NULL AND m.purged_at IS NULL AND (v.media_id IS NULL OR v.error IS NOT NULL)""").fetchall()
    if limit:
        photos=[r for r in rows if json.loads(r["record"]).get("type")=="photo"]
        videos=[r for r in rows if json.loads(r["record"]).get("type")=="video"]
        rows=photos[:2]+videos[:1] if photos and videos else rows[:limit]
    if not rows:return {"indexed":0,"errors":0}
    binary=DATA/"vision_index"
    swift=APP/"scripts"/"vision_index.swift"
    if not binary.exists() or binary.stat().st_mtime<swift.stat().st_mtime:
        compiler=shutil.which("swiftc")
        if not compiler:raise ValueError("Apple Command Line Tools are required: run xcode-select --install")
        job_update(message="Compiling Apple's on-device Vision helper")
        with tempfile.TemporaryDirectory() as cache:
            cmd=[compiler,"-module-cache-path",cache,"-O",str(swift),"-o",str(binary)]
            result=subprocess.run(cmd,text=True,capture_output=True,timeout=300)
            if result.returncode:raise ValueError("Vision helper compilation failed: "+result.stderr[-1200:])
    total=len(rows);job_update(total=total,message="Analyzing photos and video frames locally")
    ok=errors=0;sample_errors=[]
    proc=subprocess.Popen([str(binary)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,bufsize=1)
    try:
        for n,row in enumerate(rows,1):
            record=json.loads(row["record"]);path=safe_path(record)
            if path.is_file():
                request={"id":row["id"],"path":str(path),"type":record["type"]}
                proc.stdin.write(json.dumps(request)+"\n");proc.stdin.flush()
                output=proc.stdout.readline()
                if not output:raise ValueError("Vision helper stopped; restart indexing to continue.")
                result=json.loads(output)
                if result.get("id")!=row["id"]:raise ValueError("Vision helper returned an unexpected result.")
            else:result={"text":"","labels":[],"frames":0,"error":"Media file missing"}
            error=result.get("error")
            with LOCK,connect() as cx:
                cx.execute("INSERT OR REPLACE INTO vision_data VALUES (?,?,?,?,?,?)",
                    (row["id"],result.get("text",""),json.dumps(result.get("labels",[])),result.get("frames",0),error,datetime.now(timezone.utc).isoformat()))
            if error:
                errors+=1
                if len(sample_errors)<3:sample_errors.append(str(error))
            else:ok+=1
            job_update(done=n,message=f"Analyzed {n:,} of {total:,} · {errors} unavailable")
            if limit is None and n>=5 and ok==0:
                raise ValueError("Vision could not analyze any of the first five files. Run the test and inspect failures before retrying.")
    finally:
        if proc.stdin:proc.stdin.close()
        try:proc.wait(timeout=5)
        except subprocess.TimeoutExpired:proc.kill();proc.wait()
    return {"indexed":ok,"errors":errors,"sampleErrors":sample_errors}

def geojson(path):
    data=json.loads(path.read_text(encoding="utf-8"))
    if data.get("type")!="FeatureCollection" or not isinstance(data.get("features"),list):raise ValueError("Invalid map data")
    return data["features"]

def point_in_ring(x,y,ring):
    hit=False
    for i in range(len(ring)):
        a,b=ring[i-1],ring[i]
        if (a[1]>y)!=(b[1]>y) and x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0]:hit=not hit
    return hit

def load_geography():
    countries=[];grid=defaultdict(list)
    for f in geojson(COUNTRIES):
        props={k.lower():v for k,v in f.get("properties",{}).items()}
        name=props.get("admin") or props.get("name") or props.get("name_long")
        if not name:continue
        geom=f.get("geometry") or {};coords=geom.get("coordinates",[])
        polys=[coords] if geom.get("type")=="Polygon" else coords if geom.get("type")=="MultiPolygon" else []
        for polygon in polys:
            if not polygon or not polygon[0]:continue
            outer=polygon[0];xs=[p[0] for p in outer];ys=[p[1] for p in outer]
            countries.append((min(xs),min(ys),max(xs),max(ys),name,polygon))
    for f in geojson(CITIES):
        geom=f.get("geometry") or {};p=geom.get("coordinates")
        if geom.get("type")!="Point" or not p or len(p)<2:continue
        props={k.lower():v for k,v in f.get("properties",{}).items()}
        name=props.get("name") or props.get("nameascii")
        if not name:continue
        lon,lat=p[:2]
        city=(lat,lon,str(name),str(props.get("adm1name") or ""),str(props.get("adm0name") or ""))
        grid[(math.floor(lat/2),math.floor(lon/2))].append(city)
    return countries,grid

def geo_label(lat,lon,countries,grid):
    country=""
    for x1,y1,x2,y2,name,poly in countries:
        if x1<=lon<=x2 and y1<=lat<=y2 and point_in_ring(lon,lat,poly[0]) and not any(point_in_ring(lon,lat,hole) for hole in poly[1:]):
            country=name;break
    best=None;bestdist=100.0
    la,lo=math.floor(lat/2),math.floor(lon/2)
    reach=min(90,max(2,math.ceil(1/max(.015,math.cos(math.radians(lat))))))
    for y in range(la-1,la+2):
        for x in range(lo-reach,lo+reach+1):
            for city in grid.get((y,((x+90)%180)-90),[]):
                clat,clon,name,region,cc=city
                # Equirectangular local distance, adequate within this coarse nearest-city radius.
                dx=((clon-lon+180)%360-180)*math.cos(math.radians((clat+lat)/2))
                dist=111.195*math.hypot(clat-lat,dx)
                if dist<bestdist:
                    bestdist=dist;best=city
    city=region=""
    if best:
        _,_,city,region,cc=best
        if not country:country=cc
        # Near-country borders, do not assign a place in a different mapped country.
        if cc and country and cc.casefold()!=country.casefold() and bestdist>10:city=region=""
    place=", ".join(dict.fromkeys(v for v in [city,region,country] if v))
    return place,city,region,country

def location_index():
    if not COUNTRIES.is_file() or not CITIES.is_file():raise ValueError("Install the public offline map files first (see Manage Library).")
    job_update(message="Loading public map data")
    countries,grid=load_geography()
    with LOCK,connect() as cx:
        rows=cx.execute("""SELECT m.id,m.record FROM media m LEFT JOIN location_data l ON m.id=l.media_id
        WHERE m.deleted_at IS NULL AND m.purged_at IS NULL AND l.media_id IS NULL""").fetchall()
    items=[]
    for row in rows:
        r=json.loads(row["record"]);lat,lon=r.get("lat"),r.get("lon")
        if isinstance(lat,(int,float)) and isinstance(lon,(int,float)) and -90<=lat<=90 and -180<=lon<=180 and (lat,lon)!=(0,0):
            items.append((row["id"],lat,lon))
    job_update(total=len(items),message="Matching GPS locations to offline country and city data")
    cache={};matched=0
    for n,(ident,lat,lon) in enumerate(items,1):
        key=(round(lat,3),round(lon,3))
        if key not in cache:cache[key]=geo_label(lat,lon,countries,grid)
        place,city,region,country=cache[key]
        with LOCK,connect() as cx:
            cx.execute("INSERT OR REPLACE INTO location_data VALUES (?,?,?,?,?,?)",
                (ident,place,city,region,country,datetime.now(timezone.utc).isoformat()))
        if place:matched+=1
        if n%25==0 or n==len(items):job_update(done=n,message=f"Located {n:,} of {len(items):,}")
    return {"indexed":len(items),"matched":matched}

class Handler(BaseHTTPRequestHandler):
    server_version="MemoriesLocal/4"
    def log_message(self, fmt, *args):
        # Avoid printing media names/private metadata.
        pass
    def valid_host(self):
        return (self.headers.get("Host")==f"127.0.0.1:{self.server.server_port}"
                and self.headers.get("Sec-Fetch-Site") not in {"cross-site","same-site"})
    def reply(self, status, data, content_type="application/json", head=False):
        if isinstance(data,str):data=data.encode()
        self.send_response(status)
        self.send_header("Content-Type",content_type)
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Cross-Origin-Resource-Policy","same-origin")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        if not head:self.wfile.write(data)
    def json_reply(self,status,data):
        self.reply(status,json.dumps(data,separators=(",",":")))
    def file(self,path,head=False):
        if not path.is_file() or path.is_symlink():
            return self.reply(404,"Not found","text/plain",head)
        mime=mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        length=path.stat().st_size
        start,end=0,length-1
        status=200
        range_header=self.headers.get("Range")
        if range_header:
            match=re.fullmatch(r"bytes=(\d*)-(\d*)",range_header)
            if not match or not any(match.groups()):
                return self.reply(416,"Invalid range","text/plain",head)
            first,last=match.groups()
            if first:
                start=int(first);end=min(int(last),length-1) if last else length-1
            else:
                start=max(0,length-int(last))
            if start>end or start>=length:
                self.send_response(416);self.send_header("Content-Range",f"bytes */{length}");self.end_headers();return
            status=206
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(max(0,end-start+1)))
        self.send_header("Accept-Ranges","bytes")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Cross-Origin-Resource-Policy","same-origin")
        self.send_header("Cache-Control","private, no-store")
        if status==206:self.send_header("Content-Range",f"bytes {start}-{end}/{length}")
        self.end_headers()
        if not head:
            try:
                with path.open("rb") as stream:
                    stream.seek(start);remain=end-start+1
                    while remain>0:
                        chunk=stream.read(min(262144,remain))
                        if not chunk:break
                        self.wfile.write(chunk);remain-=len(chunk)
            except (BrokenPipeError,ConnectionResetError):pass
    def route(self,head=False):
        if not self.valid_host():return self.reply(403,"Forbidden","text/plain",head)
        path=urlsplit(self.path).path
        if path in {"/","/index.html","/app.js","/styles.css","/map.js"}:
            name="index.html" if path=="/" else path[1:]
            # HTML and scripts are served explicitly, not the rest of the drive.
            p=APP/name
            try: return self.reply(200,p.read_bytes(),mimetypes.guess_type(name)[0] or "text/plain",head)
            except OSError: return self.reply(404,"Not found","text/plain",head)
        if path=="/maps/countries.geojson":return self.file(COUNTRIES,head)
        if path=="/maps/states.geojson":return self.file(MAPS/"states.geojson",head)
        if path=="/maps/cities.geojson":return self.file(CITIES,head)
        if path=="/api/state":return self.reply(200,json.dumps(library(),ensure_ascii=True,separators=(",",":")),head=head)
        if path=="/api/job":return self.reply(200,json.dumps(job_status()),head=head)
        if path=="/data/library.js":
            js="window.MEMORIES_DATA = "+json.dumps(library(),ensure_ascii=True,separators=(",",":"))+";\n"
            return self.reply(200,js,"application/javascript",head)
        match=re.fullmatch(r"/thumbnails/([0-9a-f]{24}\.jpg)",path)
        if match:return self.file(APP/"thumbnails"/match.group(1),head)
        match=re.fullmatch(r"/media/([0-9a-f]{24})",path)
        if match:
            file=get_media(match.group(1))
            if file:return self.file(file,head)
        return self.reply(404,"Not found","text/plain",head)
    def do_GET(self):self.route()
    def do_HEAD(self):self.route(True)
    def do_POST(self):
        if not self.valid_host() or self.headers.get("Origin")!=f"http://127.0.0.1:{self.server.server_port}" or self.headers.get("X-Memories-Token")!=TOKEN:
            return self.json_reply(403,{"error":"Request rejected"})
        if self.path!="/api/mutate":return self.json_reply(404,{"error":"Unknown endpoint"})
        if self.headers.get("Content-Type")!="application/json":return self.json_reply(415,{"error":"Expected JSON"})
        try:
            length=int(self.headers.get("Content-Length","0"))
            if length<=0 or length>4_000_000:raise ValueError("Invalid payload size")
            body=json.loads(self.rfile.read(length))
            action=body.get("action","")
            if action.startswith("album_"):result=album_action(body)
            elif action=="import_start":result=start_job("import")
            elif action=="export_start":result=start_job("export",body.get("ids"))
            elif action=="vision_start":result=start_job("vision")
            elif action=="vision_test":result=start_job("vision_test")
            elif action=="location_start":result=start_job("locations")
            else:
                if job_status().get("state")=="running" and action=="purge":raise ValueError("Wait for the current job before permanently deleting")
                result={"changes":mutate(action,body.get("ids"),body.get("value"),body.get("confirmation"))}
            self.json_reply(200,result)
        except (ValueError,TypeError,AttributeError,sqlite3.Error,OSError) as exc:
            self.json_reply(400,{"error":str(exc)})

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--open",action="store_true")
    args=parser.parse_args()
    count=initialize()
    try: server=ThreadingHTTPServer(("127.0.0.1",args.port),Handler)
    except OSError as exc: raise SystemExit(f"Can't start server: {exc}. If already running, open http://127.0.0.1:{args.port}/")
    url=f"http://127.0.0.1:{server.server_port}/"
    print(f"Memories ready: {count:,} indexed records.\n{url}\nLeave this Terminal window open while browsing. Ctrl+C stops the app.",flush=True)
    if args.open: threading.Timer(.2,lambda:webbrowser.open(url)).start()
    try:server.serve_forever()
    except KeyboardInterrupt: pass
    finally:server.server_close()
if __name__=="__main__":main()
