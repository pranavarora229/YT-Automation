#!/usr/bin/env python3
"""Stack clip contact sheets into labeled comparison images, for picking beats.

Usage:
  python3 compare_sheets.py 28585500 36110193 ...        # specific Pexels ids
  python3 compare_sheets.py --folder supercar-night      # every clip in a candidates folder

Output: $WORK_DIR/compare_<n>.jpg (8 clips per image), paths printed.
"""
import argparse
import subprocess
import sys
from pathlib import Path

import config

PER_IMAGE = 8


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--folder", action="append", default=[], help="candidates subfolder (repeatable)")
    args = ap.parse_args()

    work = Path(config.get("WORK_DIR"))
    ids = list(args.ids)
    for f in args.folder:
        ids += [p.stem.removesuffix("_sheet") for p in sorted((work / "candidates" / f).glob("*_sheet.jpg"))]
    ids = list(dict.fromkeys(ids))  # dedupe, keep order
    sheets = []
    for i in ids:
        hits = list((work / "candidates").glob(f"*/{i}_sheet.jpg"))
        if hits:
            sheets.append((i, hits[0]))
        else:
            print(f"  no sheet for {i}")
    if not sheets:
        sys.exit("Nothing to compare")

    font = "/System/Library/Fonts/Supplemental/Arial Bold.ttf".replace(" ", r"\ ")
    for n, start in enumerate(range(0, len(sheets), PER_IMAGE), 1):
        chunk = sheets[start:start + PER_IMAGE]
        cmd = [config.get("FFMPEG_PATH"), "-y", "-v", "error"]
        for _, p in chunk:
            cmd += ["-i", str(p)]
        fg = "".join(
            f"[{k}:v]scale=1292:-2,drawtext=fontfile={font}:text='{cid}':fontsize=44:"
            f"fontcolor=yellow:borderw=3:x=10:y=10[s{k}];" for k, (cid, _) in enumerate(chunk))
        fg += "".join(f"[s{k}]" for k in range(len(chunk)))
        fg += f"vstack=inputs={len(chunk)},scale=1000:-2" if len(chunk) > 1 else "null"
        out = work / f"compare_{n}.jpg"
        subprocess.run(cmd + ["-filter_complex", fg, str(out)], check=True)
        print(out)


if __name__ == "__main__":
    main()
