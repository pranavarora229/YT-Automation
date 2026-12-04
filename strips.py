#!/usr/bin/env python3
"""Timed frame strips of downloaded clips — for choosing start times and framing.

Each clip becomes one row: a frame every ~1.5s, stamped with its time, with a
10-column yellow grid (each column = 0.1 of the width, for assemble.py's x=).

Usage:
  python3 strips.py golden-hour 26081805 35078243        # clips in a candidates folder
  python3 strips.py golden-hour --all
  python3 strips.py --video Review/X.mp4   # check a finished render (1 frame/s)

Output: $WORK_DIR/scout/strips_<name>.jpg (path printed)
"""
import argparse
import subprocess
import sys
from pathlib import Path

import config

FONT = "/System/Library/Fonts/Supplemental/Arial Bold.ttf".replace(" ", r"\ ")
FFMPEG = config.get("FFMPEG_PATH")
FFPROBE = config.get("FFPROBE_PATH")


def probe(path):
    out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,r_frame_rate:format=duration", "-of",
                          "default=nw=1:nk=1", str(path)], capture_output=True, text=True).stdout.split()
    w, h, rate, dur = out[0], out[1], out[2], float(out[3])
    return dur, f"{w}x{h} {rate}"


def row(path, tmp, per_sec=None, grid=True):
    dur, info = probe(path)
    n = max(6, min(18, int(dur / 1.5))) if per_sec is None else max(1, int(dur * per_sec))
    stamp = (f"drawtext=fontfile={FONT}:text='%{{eif\\:t\\:d}}s':fontsize=20:"
             f"fontcolor=red:borderw=2:x=3:y=3")
    vf = f"fps={n}/{dur:.3f},scale=-2:200,"
    if grid:
        vf += "drawgrid=w=iw/10:h=0:t=1:c=yellow@0.4,"
    vf += (f"{stamp},tile={n}x1:padding=3,"
           f"drawtext=fontfile={FONT}:text='{path.stem} {info.replace(':', ' ')}':fontsize=22:"
           f"fontcolor=yellow:borderw=2:x=4:y=h-28,scale=2000:-2")
    out = tmp / f"row_{path.stem}.jpg"
    subprocess.run([FFMPEG, "-y", "-v", "error", "-i", str(path), "-vf", vf, "-frames:v", "1", str(out)],
                   check=True)
    return out


def stack(rows, dest):
    cmd = [FFMPEG, "-y", "-v", "error"]
    for r in rows:
        cmd += ["-i", str(r)]
    fg = "".join(f"[{k}:v]pad=2000:ih[p{k}];" for k in range(len(rows)))
    fg += "".join(f"[p{k}]" for k in range(len(rows)))
    fg += f"vstack=inputs={len(rows)}" if len(rows) > 1 else "null"
    subprocess.run(cmd + ["-filter_complex", fg, str(dest)], check=True)
    print(dest)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", nargs="?")
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--video", help="a finished render: 1 frame per second, no grid")
    args = ap.parse_args()

    work = Path(config.get("WORK_DIR"))
    tmp = work / "scout" / "_strips"
    tmp.mkdir(parents=True, exist_ok=True)

    if args.video:
        v = Path(args.video).expanduser()
        dur, _ = probe(v)
        cmd = [FFMPEG, "-y", "-v", "error", "-i", str(v), "-vf",
               f"fps=1,scale=160:-2,tile={int(dur + 0.99) // 2 + (int(dur + 0.99) % 2)}x2:padding=4",
               "-frames:v", "1", str(work / "scout" / f"check_{v.stem}.jpg")]
        subprocess.run(cmd, check=True)
        print(work / "scout" / f"check_{v.stem}.jpg")
        return

    if not args.folder:
        ap.error("give a candidates folder (or --video)")
    folder = work / "candidates" / args.folder
    clips = sorted(folder.glob("*.mp4")) if args.all else [folder / f"{i}.mp4" for i in args.ids]
    clips = [c for c in clips if c.exists()]
    if not clips:
        sys.exit(f"No clips found in {folder}")
    stack([row(c, tmp) for c in clips], work / "scout" / f"strips_{args.folder}.jpg")


if __name__ == "__main__":
    main()
