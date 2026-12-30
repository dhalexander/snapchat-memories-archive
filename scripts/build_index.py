#!/usr/bin/env python3
"""Read-only media index and thumbnail generator for the local gallery."""
import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
DATE_RE = re.compile(r"(\d{4})[:-](\d{2})[:-](\d{2})(?:[ T](\d{2}):(\d{2}):(\d{2}))?")
MEDIA = {".jpg":"photo", ".jpeg":"photo", ".mp4":"video", ".mov":"video"}

def get_timestamp(value):
    m = DATE_RE.match(str(value or ""))
    if not m:
        return None
    parts = m.groups()
    try:
        # EXIF dates in this archive were written as UTC. QuickTime Keys also carry UTC.
        dt = datetime(*(int(x) if x else 0 for x in parts), tzinfo=timezone.utc)
        return dt.isoformat(timespec="seconds").replace("+00:00","Z")
    except ValueError:
        return None

def load_tags(source):
    exe = shutil.which("exiftool")
    if not exe:
        raise SystemExit("ExifTool not found. Install it with brew install exiftool.")
    cmd=[exe,"-json","-n","-i","HIDDEN","-api","QuickTimeUTC=0",
         "-ext","jpg","-ext","jpeg","-ext","mp4","-ext","mov",
         "-DateTimeOriginal","-CreationDate","-CreateDate","-GPSLatitude","-GPSLongitude",
         str(source)]
    result=subprocess.run(cmd,capture_output=True,text=True)
    if not result.stdout.strip():
        raise SystemExit(result.stderr or "ExifTool did not return metadata.")
    return {Path(row["SourceFile"]).name:row for row in json.loads(result.stdout) if "SourceFile" in row}

def make_thumb(item):
    file, record, dest = item
    if dest.is_file() and dest.stat().st_size>0:
        return record["id"], True
    temp = dest.with_suffix(".tmp.jpg")
    try:
        if record["type"]=="photo":
            from PIL import Image, ImageOps
            with Image.open(file) as img:
                image=ImageOps.exif_transpose(img)
                image.thumbnail((420,420),Image.Resampling.LANCZOS)
                image.convert("RGB").save(temp,"JPEG",quality=83,optimize=True)
        else:
            exe=shutil.which("ffmpeg")
            if not exe: return record["id"],False
            result=subprocess.run([exe,"-nostdin","-v","error","-y","-threads","1","-i",str(file),
                "-frames:v","1","-vf","scale=420:420:force_original_aspect_ratio=decrease:force_divisible_by=2",
                "-q:v","5",str(temp)],capture_output=True,timeout=40)
            if result.returncode: return record["id"],False
        if not temp.exists() or temp.stat().st_size==0: return record["id"],False
        os.replace(temp,dest)
        return record["id"],True
    except Exception:
        return record["id"],False
    finally:
        if temp.exists(): temp.unlink()

def write_index(records):
    data_dir=APP/"data"
    data_dir.mkdir(exist_ok=True)
    temp=data_dir/"library.tmp"
    data={"version":1,"created":datetime.now(timezone.utc).isoformat(),"records":records}
    temp.write_text("window.MEMORIES_DATA = "+json.dumps(data,ensure_ascii=True,separators=(",",":"))+";\n",encoding="utf8")
    os.replace(temp,data_dir/"library.js")

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--index-only",action="store_true",help="Create the searchable index without thumbnails.")
    parser.add_argument("--workers",type=int,default=4,help="Parallel thumbnail jobs.")
    args=parser.parse_args()
    source=APP.parent/"final_memories"
    if not source.is_dir(): raise SystemExit(f"Media folder not found: {source}")
    files=sorted(f for f in source.iterdir() if f.is_file() and not f.name.startswith(".") and f.suffix.lower() in MEDIA)
    if not files: raise SystemExit("No media found.")
    print(f"Reading metadata for {len(files):,} media files...",flush=True)
    tags=load_tags(source)
    records=[]
    thumbdir=APP/"thumbnails"
    thumbdir.mkdir(exist_ok=True)
    tasks=[]
    for f in files:
        meta=tags.get(f.name,{})
        kind=MEDIA[f.suffix.lower()]
        values=(meta.get("DateTimeOriginal"),meta.get("CreateDate")) if kind=="photo" else (meta.get("CreationDate"),meta.get("CreateDate"))
        timestamp=next((t for v in values if (t:=get_timestamp(v))),None)
        timestamp=timestamp or get_timestamp(f.name) or datetime.fromtimestamp(f.stat().st_mtime,timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z")
        ident=hashlib.sha256(f.name.encode()).hexdigest()[:24]
        dest=thumbdir/(ident+".jpg")
        r={"id":ident,"name":f.name,"date":timestamp[:10],"timestamp":timestamp,"type":kind,
           "thumb":f"thumbnails/{dest.name}" if dest.is_file() and dest.stat().st_size else None}
        for src,dst in [("GPSLatitude","lat"),("GPSLongitude","lon")]:
            try:
                if src in meta:r[dst]=float(meta[src])
            except (TypeError,ValueError):pass
        records.append(r);tasks.append((f,r,dest))
    write_index(records)
    print(f"Index ready: {len(records):,} memories. You can already open index.html.",flush=True)
    if args.index_only:return
    try:import PIL
    except ImportError:raise SystemExit("Pillow required for thumbnails. Install with python -m pip install pillow.")
    if not shutil.which("ffmpeg"):print("FFmpeg unavailable; video thumbnails will be skipped.")
    print("Generating cached thumbnails. Existing thumbnails are reused.",flush=True)
    done=ok=0
    by_id={r["id"]:r for r in records}
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1,min(8,args.workers))) as pool:
        for ident,success in pool.map(make_thumb,tasks):
            done+=1
            if success:
                by_id[ident]["thumb"]=f"thumbnails/{ident}.jpg";ok+=1
            if done%250==0:
                print(f"Thumbnails: {done:,}/{len(tasks):,}",flush=True)
                write_index(records)
    write_index(records)
    print(f"Done. {ok:,} thumbnails; {len(tasks)-ok:,} unavailable. Originals untouched.",flush=True)

if __name__=="__main__":main()
