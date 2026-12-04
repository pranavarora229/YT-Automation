#!/usr/bin/env python3
"""AI video clips from open-source models on free Hugging Face GPUs (ZeroGPU).

Uses the official Lightricks LTX-2.3 Space (image-to-video): give it a still
frame (e.g. one pulled from a Pexels clip) and a motion prompt, get back a short
AI-animated clip. Runs on your free Hugging Face GPU minutes (HF_TOKEN in .env);
no installs, plain HTTP to the Space's Gradio API.

Usage:
  python3 hf_video.py --image frame.jpg --prompt "black supercar accelerates toward camera at night" \\
      --seconds 4 --out Work/ai/aventador.mp4
  python3 hf_video.py --frame-from Work/candidates/lambo-street/7727415.mp4@3.2 --prompt "..." --out ...

  --frame-from CLIP@SECONDS   grab the still from a clip at that time, cropped to 9:16
  --seconds                   clip length (the Space allows ~2-10s; longer uses more free GPU time)
  --size                      WIDTHxHEIGHT, default 576x1024 (vertical)

Notes: AI output is synthetic — YouTube requires the "altered or synthetic content"
disclosure on realistic AI video (upload.py --ai-content). Free accounts get a few
GPU minutes per day; when they run out the Space returns a quota error.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import requests

import config

SPACE_HOST = "https://lightricks-ltx-2-3.hf.space"
ROOT = Path(__file__).resolve().parent


def headers():
    return {"Authorization": f"Bearer {config.get('HF_TOKEN')}"}


def grab_frame(spec, out, w, h):
    clip, _, t = spec.rpartition("@")
    cmd = [config.get("FFMPEG_PATH"), "-y", "-v", "error", "-ss", t or "0", "-i", clip,
           "-frames:v", "1", "-vf",
           f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}", "-q:v", "2", str(out)]
    subprocess.run(cmd, check=True)
    return out


def upload(path):
    with open(path, "rb") as f:
        r = requests.post(f"{SPACE_HOST}/gradio_api/upload", headers=headers(),
                          files={"files": (Path(path).name, f, "image/jpeg")}, timeout=120)
    r.raise_for_status()
    return r.json()[0]


def generate(image_path, prompt, seconds, w, h, seed=None):
    remote = upload(image_path)
    data = [{"path": remote, "meta": {"_type": "gradio.FileData"}},
            prompt, float(seconds), False,
            float(seed if seed is not None else 10), seed is None, int(h), int(w)]
    r = requests.post(f"{SPACE_HOST}/gradio_api/call/generate_video", headers=headers(),
                      json={"data": data}, timeout=120)
    r.raise_for_status()
    event_id = r.json()["event_id"]
    # Server-sent events: wait for "complete" or "error"
    with requests.get(f"{SPACE_HOST}/gradio_api/call/generate_video/{event_id}",
                      headers=headers(), stream=True, timeout=900) as s:
        event = None
        for raw in s.iter_lines(decode_unicode=True):
            if not raw:
                continue
            if raw.startswith("event:"):
                event = raw.split(":", 1)[1].strip()
            elif raw.startswith("data:"):
                payload = raw.split(":", 1)[1].strip()
                if event == "error":
                    sys.exit(f"Space error: {payload}")
                if event == "complete":
                    return json.loads(payload)
    sys.exit("Space closed the stream without a result")


def find_video_url(result):
    """The result is a list; the video is a dict (or a dict wrapping one) with a url."""
    stack = list(result) if isinstance(result, list) else [result]
    while stack:
        x = stack.pop(0)
        if isinstance(x, dict):
            if x.get("url") and str(x.get("url")).split("?")[0].endswith((".mp4", ".webm", ".mov")):
                return x["url"]
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--image")
    src.add_argument("--frame-from", metavar="CLIP@SECONDS")
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--seconds", type=float, default=4)
    ap.add_argument("--size", default="576x1024")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    w, h = (int(v) for v in args.size.lower().split("x"))
    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    image = Path(args.image) if args.image else grab_frame(args.frame_from, out.with_suffix(".start.jpg"), w, h)

    t0 = time.time()
    print(f"Generating {args.seconds}s at {w}x{h} on Hugging Face (LTX-2.3)…")
    result = generate(image, args.prompt, args.seconds, w, h, args.seed)
    url = find_video_url(result)
    if not url:
        sys.exit(f"No video in result: {json.dumps(result)[:400]}")
    with requests.get(url, headers=headers(), stream=True, timeout=300) as r:
        r.raise_for_status()
        with open(out, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    out.with_suffix(".json").write_text(json.dumps(
        {"model": "Lightricks LTX-2.3 (HF Space)", "prompt": args.prompt, "seconds": args.seconds,
         "size": [w, h], "start_image": str(image), "ai_generated": True}, indent=2))
    print(f"Done in {time.time() - t0:.0f}s: {out}")


if __name__ == "__main__":
    main()
