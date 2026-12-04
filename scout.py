#!/usr/bin/env python3
"""Preview Pexels clips without downloading them — for checking an idea's footage.

Each clip becomes one row: its id, length, resolution, creator and ~10 thumbnail
frames from across the clip (Pexels' own `video_pictures`).

Usage:
  python3 scout.py sparks --query "night drift competition" --query "drift sparks"
  python3 scout.py sunset --creator "Videas" --query "drifting at sunset"
  python3 scout.py beetle --ids 15821915 15821944 15821918

  --creator   keep only clips by this Pexels user (exact name)
  --min-dur   skip clips shorter than this (default 4s)
  --max       rows per image (default 18; more rows -> more images)
  --limit     at most this many clips in total, in search order (default 36)

Output: $WORK_DIR/scout/<name>_1.jpg, _2.jpg ... (paths printed)
"""
import argparse
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

import config

API = "https://api.pexels.com/videos"
FONT = "/System/Library/Fonts/Supplemental/Arial Bold.ttf".replace(" ", r"\ ")


def pexels(path, **params):
    r = requests.get(f"{API}/{path}", params=params, timeout=30,
                     headers={"Authorization": config.get("PEXELS_API_KEY")})
    r.raise_for_status()
    return r.json()


def collect(args):
    found = {}
    for vid in args.ids or []:
        v = pexels(f"videos/{vid}")
        found[v["id"]] = v
    for q in args.query or []:
        for orient in ("landscape", "portrait"):
            for page in (1, 2):
                for v in pexels("search", query=q, orientation=orient, per_page=40, page=page)["videos"]:
                    if args.creator and v["user"]["name"] != args.creator:
                        continue
                    if v["duration"] < args.min_dur:
                        continue
                    found.setdefault(v["id"], v)
    return list(found.values())


def fetch_thumbs(v, tmp):
    files = []
    for k, p in enumerate(v["video_pictures"][:10]):
        f = tmp / f"{v['id']}_{k}.jpg"
        if not f.exists():
            f.write_bytes(requests.get(p["picture"], timeout=30).content)
        files.append(f)
    return files


def row_image(v, tmp, ffmpeg):
    files = fetch_thumbs(v, tmp)
    label = f"{v['id']}  {v['duration']}s  {v['width']}x{v['height']}  {v['user']['name'][:24]}"
    label = label.replace(":", " ").replace("'", "")
    out = tmp / f"row_{v['id']}.jpg"
    cmd = [ffmpeg, "-y", "-v", "error"]
    for f in files:
        cmd += ["-i", str(f)]
    fg = "".join(f"[{k}:v]scale=200:112:force_original_aspect_ratio=increase,crop=200:112[s{k}];"
                 for k in range(len(files)))
    fg += "".join(f"[s{k}]" for k in range(len(files)))
    fg += (f"hstack=inputs={len(files)}," if len(files) > 1 else "null,")
    fg += f"pad=2000:112,drawtext=fontfile={FONT}:text='{label}':fontsize=18:fontcolor=yellow:borderw=2:x=4:y=4"
    subprocess.run(cmd + ["-filter_complex", fg, str(out)], check=True)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name", help="short name for the output images")
    ap.add_argument("--query", action="append")
    ap.add_argument("--ids", nargs="+", type=int)
    ap.add_argument("--creator")
    ap.add_argument("--min-dur", type=int, default=4)
    ap.add_argument("--max", type=int, default=18)
    ap.add_argument("--limit", type=int, default=36)
    args = ap.parse_args()
    if not args.query and not args.ids:
        ap.error("give --query and/or --ids")

    ffmpeg = config.get("FFMPEG_PATH")
    out_dir = Path(config.get("WORK_DIR")) / "scout"
    tmp = out_dir / "_thumbs"
    tmp.mkdir(parents=True, exist_ok=True)

    videos = collect(args)[:args.limit]
    if not videos:
        sys.exit("No clips found")
    print(f"{len(videos)} clips")
    # Thumbnails are the slow part — fetch them in parallel, then build rows
    with ThreadPoolExecutor(12) as pool:
        rows = list(pool.map(lambda v: row_image(v, tmp, ffmpeg), videos))
    for n, start in enumerate(range(0, len(rows), args.max), 1):
        chunk = rows[start:start + args.max]
        cmd = [ffmpeg, "-y", "-v", "error"]
        for r in chunk:
            cmd += ["-i", str(r)]
        fg = "".join(f"[{k}:v]" for k in range(len(chunk)))
        fg += f"vstack=inputs={len(chunk)}" if len(chunk) > 1 else "null"
        dest = out_dir / f"{args.name}_{n}.jpg"
        subprocess.run(cmd + ["-filter_complex", fg, str(dest)], check=True)
        print(dest)


if __name__ == "__main__":
    main()
