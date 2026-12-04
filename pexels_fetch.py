#!/usr/bin/env python3
"""Step 1 — pull candidate car b-roll from Pexels and download it for review.

Usage:
  python3 pexels_fetch.py "nissan gtr night"
  python3 pexels_fetch.py "porsche 911" --count 8 --min-duration 6
  python3 pexels_fetch.py "supercar tunnel" --orientation any
  python3 pexels_fetch.py --ids 29498796 29498800 --folder hypercar-night   # exact clips
  python3 pexels_fetch.py --pixabay-ids 184878 --folder night-thrill        # Pixabay clips
      (saved as pb<id>.mp4 — use "pb184878" in assemble.py --beats)

Output: $WORK_DIR/candidates/<search-slug>/
  <pexels_id>.mp4        the clip (best 1080p+ file, preferring 60fps)
  <pexels_id>_sheet.jpg  4-frame contact sheet for a quick visual check
  manifest.json          metadata for each clip (credit, size, fps, source url)
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import requests

import config

API = "https://api.pexels.com/videos/search"
UA = "FastLaneFeeds/1.0"
# Pexels page slugs describe the clip ("a-man-driving-a-red-car"); use them to
# skip obvious people/vlogger shots. The contact sheets are the real check.
PEOPLE_WORDS = re.compile(
    r"\b(man|men|woman|women|person|people|girl|boy|guy|couple|driver|selfie|"
    r"portrait|model|family|child|kid|hand|hands|vlog\w*)\b")


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def search(query, orientation, per_page):
    params = {"query": query, "per_page": per_page, "size": "large"}
    if orientation != "any":
        params["orientation"] = orientation
    r = requests.get(API, params=params, timeout=30,
                     headers={"Authorization": config.get("PEXELS_API_KEY"), "User-Agent": UA})
    if r.status_code != 200:
        sys.exit(f"Pexels API error {r.status_code}: {r.text[:200]}")
    return r.json()["videos"]


def get_video(video_id):
    r = requests.get(f"https://api.pexels.com/videos/videos/{video_id}", timeout=30,
                     headers={"Authorization": config.get("PEXELS_API_KEY"), "User-Agent": UA})
    if r.status_code != 200:
        sys.exit(f"Pexels API error {r.status_code} for video {video_id}: {r.text[:200]}")
    return r.json()


def pick_file(video):
    """Smallest mp4 that still covers the 1080x1920 frame, preferring >=50fps.
    Landscape clips get cropped to vertical, so they need >=1920 rows (4K) to stay sharp."""
    files = [f for f in video["video_files"]
             if f.get("file_type") == "video/mp4" and f.get("width") and f.get("height")]
    if not files:
        return None
    need = 1920 if video.get("width", 0) > video.get("height", 0) else 1080
    hd = [f for f in files if min(f["width"], f["height"]) >= need]
    if not hd:
        return max(files, key=lambda f: f["width"] * f["height"])
    return min(hd, key=lambda f: ((f.get("fps") or 0) < 50, f["width"] * f["height"]))


def download(url, dest):
    tmp = dest.with_suffix(".part")
    with requests.get(url, headers={"User-Agent": UA}, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(tmp, "wb") as out:
            for chunk in r.iter_content(1 << 20):
                out.write(chunk)
    tmp.rename(dest)


def fetch_pixabay(ids, out_dir):
    """Pixabay videos (Pixabay Content License: free commercial use, no attribution)."""
    manifest = []
    for vid in ids:
        r = requests.get("https://pixabay.com/api/videos/", timeout=30,
                         params={"key": config.get("PIXABAY_API_KEY"), "id": vid})
        hits = r.json().get("hits", []) if r.ok else []
        if not hits:
            print(f"  Pixabay video {vid} not found")
            continue
        h = hits[0]
        f = h["videos"].get("large") or h["videos"]["medium"]
        clip = out_dir / f"pb{vid}.mp4"
        if not clip.exists():
            print(f"  downloading pb{vid}  {f['width']}x{f['height']}  {h['duration']}s")
            download(f["url"], clip)
        sheet = out_dir / f"pb{vid}_sheet.jpg"
        has_sheet = sheet.exists() or contact_sheet(clip, h["duration"], sheet)
        manifest.append({"id": f"pb{vid}", "file": clip.name, "sheet": sheet.name if has_sheet else None,
                         "duration": h["duration"], "width": f["width"], "height": f["height"],
                         "source": "pixabay", "pixabay_url": h["pageURL"], "credit": h["user"]})
    (out_dir / "manifest_pixabay.json").write_text(json.dumps({"clips": manifest}, indent=2))
    print(f"\n{len(manifest)} Pixabay clips saved to {out_dir}")


def contact_sheet(clip, duration, dest):
    ffmpeg = config.get("FFMPEG_PATH", required=False)
    if not ffmpeg or not Path(ffmpeg).exists():
        return False
    rate = 4 / max(duration, 1)
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-i", str(clip),
           "-vf", f"fps={rate:.4f},scale=320:-2,tile=4x1:padding=4",
           "-frames:v", "1", "-q:v", "3", str(dest)]
    return subprocess.run(cmd).returncode == 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("query", nargs="?", help='search term, e.g. "nissan gtr night"')
    ap.add_argument("--ids", nargs="+", type=int, help="download these exact Pexels video ids instead of searching")
    ap.add_argument("--pixabay-ids", nargs="+", type=int,
                    help="download these Pixabay video ids (free license, like Pexels)")
    ap.add_argument("--folder", help="candidates subfolder name (default: from the query)")
    ap.add_argument("--count", type=int, default=5, help="clips to download (default 5)")
    ap.add_argument("--min-duration", type=int, default=5, help="skip clips shorter than this (s)")
    ap.add_argument("--orientation", choices=["portrait", "landscape", "any"], default="portrait")
    ap.add_argument("--allow-people", action="store_true", help="don't filter people-ish clips")
    args = ap.parse_args()
    if not args.query and not args.ids and not args.pixabay_ids:
        ap.error("give a search term, --ids or --pixabay-ids")

    name = args.folder or slugify(args.query or "picked")
    out_dir = Path(config.get("WORK_DIR")) / "candidates" / name
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.pixabay_ids:
        fetch_pixabay(args.pixabay_ids, out_dir)
        return

    if args.ids:
        videos = [get_video(i) for i in args.ids]
        args.count = len(videos)
        args.min_duration = 0
        args.allow_people = True  # hand-picked: trust the choice
    else:
        videos = search(args.query, args.orientation, per_page=40)
        print(f"Pexels returned {len(videos)} results for {args.query!r}")

    manifest = []
    for v in videos:
        if len(manifest) >= args.count:
            break
        page = v.get("url", "")
        if v["duration"] < args.min_duration:
            continue
        if not args.allow_people and PEOPLE_WORDS.search(page.replace("-", " ")):
            print(f"  skip {v['id']} (people in description): {page}")
            continue
        f = pick_file(v)
        if not f:
            continue
        clip = out_dir / f"{v['id']}.mp4"
        if not clip.exists():
            print(f"  downloading {v['id']}  {f['width']}x{f['height']} @{f.get('fps') or '?'}fps  {v['duration']}s")
            download(f["link"], clip)
        else:
            print(f"  have {v['id']} already")
        sheet = out_dir / f"{v['id']}_sheet.jpg"
        has_sheet = sheet.exists() or contact_sheet(clip, v["duration"], sheet)
        manifest.append({
            "id": v["id"], "file": clip.name, "sheet": sheet.name if has_sheet else None,
            "duration": v["duration"], "width": f["width"], "height": f["height"],
            "fps": f.get("fps"), "pexels_url": page,
            "credit": v["user"]["name"], "credit_url": v["user"]["url"],
        })

    (out_dir / "manifest.json").write_text(json.dumps(
        {"query": args.query, "ids": args.ids, "orientation": args.orientation, "clips": manifest}, indent=2))
    print(f"\n{len(manifest)} clips saved to {out_dir}")
    if len(manifest) < args.count:
        print("Fewer than requested — try a broader term or --orientation any.")


if __name__ == "__main__":
    main()
