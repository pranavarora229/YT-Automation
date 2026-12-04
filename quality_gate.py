#!/usr/bin/env python3
"""Quality gate: reject soft or low-quality renders before they reach Review/.

Checks (thresholds live in quality_gate.json, next to this file):
  1. Video bitrate (Mbps). The deleted T.50 render was ~3.7 Mbps; good ones 6.5-10+.
  2. Softness: fine-detail ratio (Laplacian energy at full res vs quarter res), which
     does not depend on how dark the shot is. Black frames are skipped.
  3. Fill: share of frames whose top and bottom bands are black bars or flat blur
     while the middle has a real picture (horizontal clip padded into 9:16).

Usage:
  python3 quality_gate.py FILE.mp4 [FILE2.mp4 ...]      # report, exit 1 if any fail
  python3 quality_gate.py --move-rejects FILE.mp4       # also move failures to Work/rejected/<date>/
  python3 quality_gate.py --json FILE.mp4               # print raw metrics as JSON

From another script:  import quality_gate; quality_gate.enforce(path)
  -> returns True if it passed; on a fail moves the file out of Review and returns False.
Set QUALITY_GATE=off in the environment to skip enforce() (for a one-off you have checked by eye).
"""
import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "quality_gate.json"

DEFAULTS = {
    # Bitrate: deleted T.50 = 3.65 Mbps; lowest approved render (Just Listen) = 5.03.
    "min_video_mbps": 4.5,
    # Softness = fine-detail ratio (Laplacian energy at full res / at quarter res), median over
    # non-black frames. Approved renders 0.059-0.10+; a 4x-upscaled clip 0.025. Lower = softer.
    "min_detail_ratio": 0.04,
    "warn_detail_ratio": 0.06,
    # Fill = a frame whose top/bottom bands are black bars or flat blur while the middle has a
    # real picture (horizontal clip padded into 9:16). Fail if more than this share of frames.
    "max_fill_frame_share": 0.25,
    "fill_band_fraction": 0.18,
    "fill_band_flat_laplacian": 2.0,
    "fill_mid_min_laplacian": 8.0,
    "fill_mid_min_luma": 25.0,
    "fill_black_band_luma": 12.0,
    "fill_black_band_std": 2.0,
    "black_frame_luma": 12.0,
    "sample_frames": 12,
    "rejects_dir": "Work/rejected",
}


def load_config():
    cfg = dict(DEFAULTS)
    if CONFIG.exists():
        cfg.update({k: v for k, v in json.loads(CONFIG.read_text()).items() if not k.startswith("_")})
    return cfg


def _tool(name):
    try:
        import config  # project config (reads .env)
        p = config.get(f"{name.upper()}_PATH", required=False)
        if p:
            return p
    except Exception:
        pass
    return shutil.which(name) or name


FFMPEG, FFPROBE = _tool("ffmpeg"), _tool("ffprobe")


def probe(path):
    out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,bit_rate,avg_frame_rate:format=duration,bit_rate",
                          "-of", "json", str(path)], capture_output=True, text=True, check=True).stdout
    d = json.loads(out)
    st, fm = d["streams"][0], d["format"]
    dur = float(fm.get("duration") or 0)
    vbr = st.get("bit_rate")
    if vbr in (None, "N/A"):
        # no per-stream rate: total minus ~192k audio
        vbr = max(float(fm.get("bit_rate") or 0) - 192_000, 0)
    return {"width": int(st["width"]), "height": int(st["height"]), "duration": dur,
            "video_mbps": round(float(vbr) / 1e6, 2), "fps": st.get("avg_frame_rate")}


def frames(path, w, h, dur, n):
    """Yield n gray frames (float32 HxW), evenly spaced, skipping the first/last 3%."""
    for i in range(n):
        t = dur * (0.03 + 0.94 * (i + 0.5) / n)
        raw = subprocess.run([FFMPEG, "-v", "error", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1",
                              "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
        if len(raw) == w * h:
            yield np.frombuffer(raw, np.uint8).reshape(h, w).astype(np.float32)


def lap_var(a):
    lap = a[1:-1, :-2] + a[1:-1, 2:] + a[:-2, 1:-1] + a[2:, 1:-1] - 4 * a[1:-1, 1:-1]
    return float(lap.var())


def half(a):
    h, w = a.shape
    return a[:h // 2 * 2, :w // 2 * 2].reshape(h // 2, 2, w // 2, 2).mean((1, 3))


def measure(path, cfg=None):
    cfg = cfg or load_config()
    info = probe(path)
    w, h = info["width"], info["height"]
    band = int(h * cfg["fill_band_fraction"])
    detail, fill_flags, n = [], [], 0
    for f in frames(path, w, h, info["duration"], int(cfg["sample_frames"])):
        n += 1
        if f.mean() < cfg["black_frame_luma"]:
            continue  # intentionally dark frames (blackouts, light flickers) are not judged
        detail.append(lap_var(f) / max(lap_var(half(half(f))), 1e-6))
        mid = f[band:-band]
        if lap_var(mid) < cfg["fill_mid_min_laplacian"] or mid.mean() < cfg["fill_mid_min_luma"]:
            fill_flags.append(False)
            continue
        is_fill = []
        for b in (f[:band], f[-band:]):
            black = b.mean() < cfg["fill_black_band_luma"] and b.std() < cfg["fill_black_band_std"]
            flat = lap_var(half(half(b))) < cfg["fill_band_flat_laplacian"] and b.std() >= cfg["fill_black_band_std"]
            is_fill.append(black or flat)
        fill_flags.append(all(is_fill))
    info["frames_checked"] = n
    info["frames_judged"] = len(detail)
    info["detail_ratio"] = round(float(np.median(detail)), 3) if detail else 0.0
    info["fill_frame_share"] = round(sum(fill_flags) / len(fill_flags), 2) if fill_flags else 0.0
    return info


def judge(m, cfg):
    """Returns (fail_reasons, warnings)."""
    reasons, warns = [], []
    if m["frames_checked"] == 0:
        reasons.append("could not read any frames")
    if m["video_mbps"] < cfg["min_video_mbps"]:
        reasons.append(f"bitrate {m['video_mbps']} Mbps < {cfg['min_video_mbps']}")
    if m["frames_judged"]:
        if m["detail_ratio"] < cfg["min_detail_ratio"]:
            reasons.append(f"soft: detail {m['detail_ratio']} < {cfg['min_detail_ratio']}")
        elif m["detail_ratio"] < cfg["warn_detail_ratio"]:
            warns.append(f"on the soft side: detail {m['detail_ratio']} (warn below {cfg['warn_detail_ratio']})")
    if m["fill_frame_share"] > cfg["max_fill_frame_share"]:
        reasons.append(f"blurred/black fill in {int(m['fill_frame_share'] * 100)}% of frames "
                       f"(max {int(cfg['max_fill_frame_share'] * 100)}%)")
    return reasons, warns


def reject(path, reasons, cfg):
    dest = ROOT / cfg["rejects_dir"] / datetime.date.today().isoformat()
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / Path(path).name
    shutil.move(str(path), target)
    (dest / f"{Path(path).stem}_REJECTED.txt").write_text("\n".join(reasons) + "\n")
    return target


def enforce(path):
    """Gate one render. True = passed. On a fail the file is moved to Work/rejected/<date>/."""
    if os.environ.get("QUALITY_GATE", "").lower() == "off":
        print("Quality gate: SKIPPED (QUALITY_GATE=off)")
        return True
    cfg = load_config()
    m = measure(path, cfg)
    reasons, warns = judge(m, cfg)
    summary = f"{m['video_mbps']} Mbps, detail {m['detail_ratio']}, fill {int(m['fill_frame_share'] * 100)}%"
    if not reasons:
        print(f"Quality gate: PASS ({summary})" + "".join(f"\n  ! {x}" for x in warns))
        return True
    moved = reject(path, reasons, cfg)
    print(f"Quality gate: REJECTED ({summary})\n  - " + "\n  - ".join(reasons) + f"\n  moved to {moved}")
    return False


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="+")
    ap.add_argument("--move-rejects", action="store_true", help="move failing files to Work/rejected/<date>/")
    ap.add_argument("--json", action="store_true", help="print metrics as JSON")
    a = ap.parse_args()
    cfg = load_config()
    failed = 0
    for f in a.files:
        m = measure(f, cfg)
        reasons, warns = judge(m, cfg)
        if a.json:
            print(json.dumps({"file": f, **m, "pass": not reasons, "reasons": reasons, "warnings": warns}))
            continue
        status = "PASS" if not reasons else "FAIL"
        print(f"{status}  {Path(f).name}: {m['video_mbps']} Mbps, detail {m['detail_ratio']}, "
              f"fill {int(m['fill_frame_share'] * 100)}%, {m['width']}x{m['height']}")
        for r in reasons:
            print(f"      - {r}")
        for x in warns:
            print(f"      ! {x}")
        if reasons:
            failed += 1
            if a.move_rejects:
                print(f"      moved to {reject(f, reasons, cfg)}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
