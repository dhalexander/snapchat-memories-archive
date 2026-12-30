#!/usr/bin/env python3
"""Prepare modern Snapchat Memories-only ZIP exports locally. Never modifies the ZIPs."""
import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from zoneinfo import ZoneInfo

MATCH = re.compile(r"^(.+)-main\.(jpg|jpeg|mp4|mov)$",re.I)
OVERLAY = re.compile(r"^(.+)-overlay\.png$",re.I)

def metadata_coordinates(record):
    try:
        fields = re.findall(r"[-+]?\d+(?:\.\d+)?",str(record.get("Location","")))
        if len(fields)!=2:return None
        lat,lon=map(float,fields)
        return (lat,lon) if -90<=lat<=90 and -180<=lon<=180 and (lat,lon)!=(0,0) else None
    except (ValueError,TypeError):return None

def load_parts(zips):
    main, overlays={},{}
    records=[]
    for z in zips:
        for item in z.infolist():
            path=PurePosixPath(item.filename)
            if item.is_dir() or ".." in path.parts or any(part.startswith(".") for part in path.parts):continue
            if path.name=="memories_history.json":
                try:
                    content=json.loads(z.read(item))
                    rows=content.get("Saved Media",[]) if isinstance(content,dict) else content
                    if isinstance(rows,list):records.extend(r for r in rows if isinstance(r,dict))
                except (ValueError,UnicodeError):pass
            if path.parent.name!="memories":continue
            match= MATCH.fullmatch(path.name) or OVERLAY.fullmatch(path.name)
            if not match:continue
            table=main if MATCH.fullmatch(path.name) else overlays
            key=path.name if table is main else match.group(1)
            if key in table:
                old=table[key][1]
                if (old.CRC,old.file_size)!=(item.CRC,item.file_size):
                    raise ValueError(f"Conflicting ZIP entries for {path.name}; resolve before preparing.")
                continue
            table[key]=(z,item)
    return main,overlays,records

def extract_to(z,item,target):
    with z.open(item) as source,target.open("wb") as output:shutil.copyfileobj(source,output,1024*1024)

def choose_metadata(item,kind,index,tz):
    stamp=datetime(*item.date_time,tzinfo=tz).astimezone(timezone.utc) if tz else datetime(*item.date_time).astimezone(timezone.utc)
    matches=[r for offset in range(-2,3) for r in index.get((int(stamp.timestamp())+offset,kind),[])]
    times={r["Date"] for r in matches}
    coords={metadata_coordinates(r) for r in matches}
    status="matched" if len(matches)==1 else "ambiguous" if matches else "unmatched"
    if len(times)==1:
        stamp=datetime.strptime(next(iter(times)),"%Y-%m-%d %H:%M:%S UTC").replace(tzinfo=timezone.utc)
    gps=next(iter(coords)) if len(coords)==1 else None
    return stamp,gps,status

def combine(base,overlay,target):
    if base.suffix.lower() in (".jpg",".jpeg"):
        from PIL import Image,ImageOps
        with Image.open(base) as src,Image.open(overlay) as sticker:
            image=ImageOps.exif_transpose(src).convert("RGBA")
            layer=sticker.convert("RGBA").resize(image.size,Image.Resampling.LANCZOS)
            result=Image.alpha_composite(image,layer).convert("RGB")
            result.save(target,quality=95)
    else:
        subprocess.run(["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-y","-i",str(base),"-i",str(overlay),
            "-filter_complex","[0:v]split[a][b];[1:v][a]scale=rw:rh[c];[b][c]overlay=0:0,pad=ceil(iw/2)*2:ceil(ih/2)*2[v]",
            "-map","[v]","-map","0:a?","-map_metadata","0","-c:v","libx264","-crf","18","-preset","fast",
            "-pix_fmt","yuv420p","-c:a","copy","-movflags","+faststart",str(target)],check=True,capture_output=True)

def row_for(target,kind,stamp,gps):
    date=stamp.strftime("%Y:%m:%d %H:%M:%S");row={"SourceFile":str(target.resolve())}
    if kind=="Image":
        row.update({"EXIF:DateTimeOriginal":date,"EXIF:CreateDate":date,"EXIF:OffsetTimeOriginal":"+00:00",
            "EXIF:OffsetTimeDigitized":"+00:00","GPSLatitude":abs(gps[0]) if gps else "",
            "GPSLatitudeRef":("N" if gps[0]>=0 else "S") if gps else "",
            "GPSLongitude":abs(gps[1]) if gps else "","GPSLongitudeRef":("E" if gps[1]>=0 else "W") if gps else ""})
    else:
        row.update({"QuickTime:CreateDate":date+"+00:00","QuickTime:ModifyDate":date+"+00:00",
             "Keys:CreationDate":date+"+00:00","Keys:GPSCoordinates":f"{gps[0]:+012.8f}{gps[1]:+013.8f}/" if gps else ""})
    return row

def apply_metadata(rows,kind,work,destination):
    if not rows:return
    csv_path=work/(kind+".csv")
    with csv_path.open("w",newline="",encoding="utf-8") as out:
        writer=csv.DictWriter(out,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    cmd=["exiftool","-overwrite_original","-P","-i","HIDDEN","-csv="+str(csv_path)]
    if kind=="Image":cmd+=["-ext","jpg","-ext","jpeg"]
    else:cmd+=["-api","QuickTimeUTC=1","-ext","mp4","-ext","mov"]
    subprocess.run(cmd+[str(destination)],check=True)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip_folder",type=Path,help="Folder containing all Snapchat export ZIPs")
    parser.add_argument("output",type=Path,help="New or empty final_memories folder")
    parser.add_argument("--zip-timezone",help="IANA zone for ZIP timestamps (default: computer's local zone)")
    parser.add_argument("--no-overlays",action="store_true",help="Keep exported main files without re-encoding overlays")
    args=parser.parse_args()
    destination=args.output.resolve()
    if not args.zip_folder.is_dir():raise SystemExit("ZIP folder does not exist.")
    parts=sorted(p for p in args.zip_folder.iterdir() if p.is_file() and not p.name.startswith(".") and p.suffix.lower()==".zip")
    if not parts:raise SystemExit("No ZIP files found.")
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise SystemExit("Output must be a new or empty folder; existing media is never overwritten.")
    if not shutil.which("exiftool"):raise SystemExit("Install ExifTool first.")
    if not args.no_overlays:
        if not shutil.which("ffmpeg"):raise SystemExit("Install FFmpeg first.")
        try:import PIL
        except ImportError:raise SystemExit("Install Pillow first (pip install -r requirements.txt).")
    tz=ZoneInfo(args.zip_timezone) if args.zip_timezone else None
    zips=[]
    try:
        for p in parts:zips.append(zipfile.ZipFile(p))
        mains,overlays,records=load_parts(zips)
        if not mains:raise SystemExit("No embedded main media found. This tool expects modern ZIP exports containing memories/*-main.jpg or .mp4. Older link-only exports need to be downloaded first.")
        index=defaultdict(list);seen=set()
        for r in records:
            try:
                identity=(r["Date"],r["Media Type"],str(r.get("Location")),str(r.get("Download Link")),str(r.get("Media Download Url")))
                if identity in seen:continue
                seen.add(identity)
                dt=datetime.strptime(r["Date"],"%Y-%m-%d %H:%M:%S UTC").replace(tzinfo=timezone.utc)
                index[(int(dt.timestamp()),r["Media Type"])].append(r)
            except (KeyError,ValueError,TypeError):pass
        print(f"Found {len(mains):,} media files and {len(overlays):,} overlays in {len(parts)} ZIPs.",flush=True)
        destination.mkdir(parents=True,exist_ok=True)
        stats=Counter();errors=[];rows={"Image":[],"Video":[]};used=set()
        with tempfile.TemporaryDirectory(prefix=".prepare-",dir=destination.parent) as temp:
            work=Path(temp)
            for n,(name,(z,item)) in enumerate(sorted(mains.items()),1):
                stem= MATCH.fullmatch(name).group(1);target=destination/name;base=work/name
                kind="Image" if target.suffix.lower() in (".jpg",".jpeg") else "Video"
                extract_to(z,item,base)
                if stem in overlays and not args.no_overlays:
                    oz,oi=overlays[stem];layer=work/"overlay.png";extract_to(oz,oi,layer)
                    used.add(stem)
                    try:combine(base,layer,target);stats["overlays_combined"]+=1
                    except Exception as exc:
                        shutil.copy2(base,target);stats["overlay_errors"]+=1;errors.append({"name":name,"error":str(exc)[:400]})
                    finally:layer.unlink(missing_ok=True)
                else:shutil.copy2(base,target);stats["copied_without_overlay"]+=1
                stamp,gps,status=choose_metadata(item,kind,index,tz)
                stats[status]+=1
                if gps:stats["gps_records"]+=1
                os.utime(target,(stamp.timestamp(),stamp.timestamp()))
                rows[kind].append(row_for(target,kind,stamp,gps))
                base.unlink()
                if n%250==0:print(f"Prepared {n:,}/{len(mains):,}",flush=True)
            apply_metadata(rows["Image"],"Image",work,destination)
            apply_metadata(rows["Video"],"Video",work,destination)
        report={"media":len(mains),"metadata_records":len(records),"overlays":len(overlays),"unmatched_overlays":len(set(overlays)-{MATCH.fullmatch(n).group(1) for n in mains}),"results":dict(stats),"overlay_errors":errors}
        (destination/"preparation_report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
        print(json.dumps({k:v for k,v in report.items() if k!="overlay_errors"},indent=2))
        print("Review preparation_report.json, verify counts, and keep the original ZIPs.")
    finally:
        for z in zips:z.close()

if __name__=="__main__":main()
