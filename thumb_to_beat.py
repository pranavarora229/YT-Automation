#!/usr/bin/env python3
"""Thumb-to-the-beat Short (silent unless --beat). Timing measured from youtube.com/shorts/vzaL_oG1Jrg.

usage: thumb_to_beat.py OPENER_CLIP SHOTS_DIR OUT.mp4 [--width 1080] [--beat]
With --beat it adds the original beat from thumb_beat.py and flips the thumb on that beat.
Shots are used in filename order. 17 shots = 13.7s; the drop is at 3.77s.
"""
import argparse, math, subprocess, sys, tempfile
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps

FPS = 30
DROP = 113                                  # frame of the first photo
FLIPS = [17, 32, 45, 60, 74, 89, 102]       # frames where the thumb flips
LEAD = 3                                    # flip starts this many frames before its time
SHOT = 17.5                                 # frames per photo
FONTS = ["/usr/share/fonts/opentype/inter/InterDisplay-Black.otf",
         "/System/Library/Fonts/Supplemental/Arial Black.ttf"]

ap = argparse.ArgumentParser()
ap.add_argument("opener"); ap.add_argument("shots"); ap.add_argument("out")
ap.add_argument("--width", type=int, default=1080)
ap.add_argument("--beat", action="store_true", help="add the original beat and flip the thumb on it")
a = ap.parse_args()
if a.beat:
    FLIPS = [DROP - k * SHOT for k in range(6, 0, -1)]
    LEAD = 4                                # land right on the hit
W, H = a.width, a.width * 16 // 9
S = W / 1080
font_path = next(p for p in FONTS if Path(p).exists())
font = lambda s: ImageFont.truetype(font_path, round(s * S))


def title():
    im = Image.new("RGBA", (W, H)); d = ImageDraw.Draw(im)
    for y, size, text in [(300, 74, "MOVE YOUR"), (375, 190, "THUMB"), (575, 74, "TO THE BEAT")]:
        d.text((W / 2, y * S), text, font=font(size), fill="white", anchor="ma",
               stroke_width=round(6 * S), stroke_fill=(0, 0, 0, 255))
    return im


def bez(p, n=24):
    out = []
    for i in range(n + 1):
        t = i / n; u = 1 - t
        out.append(tuple(u**3*p[0][k] + 3*u*u*t*p[1][k] + 3*u*t*t*p[2][k] + t**3*p[3][k] for k in (0, 1)))
    return out


# thumb pointing up, origin at its base, y negative is up
OUTLINE = (bez([(-120, 420), (-150, 200), (-60, 20), (-95, -160)])
           + bez([(-95, -160), (-125, -290), (-130, -420), (-75, -500)])
           + bez([(-75, -500), (-35, -555), (45, -555), (80, -490)])
           + bez([(80, -490), (125, -400), (110, -270), (105, -150)])
           + bez([(105, -150), (105, 20), (190, 200), (200, 420)]))
NAIL = bez([(-48, -385), (-62, -470), (-35, -515), (5, -515)]) + bez([(5, -515), (45, -515), (65, -465), (52, -385)]) \
       + bez([(52, -385), (25, -360), (-22, -360), (-48, -385)])
KNUCKLE = bez([(-45, -190), (-15, -175), (25, -175), (55, -192)])


def thumb(frame):
    """Eased swing between lying (left) and upright, about 5 frames per flip."""
    pos = 0.0
    for i, f in enumerate(FLIPS):
        p = min(1, max(0, (frame - f + LEAD) / 5)); p = p * p * (3 - 2 * p)
        pos += p if i % 2 == 0 else -p
    ang = math.radians(-68 + 62 * pos)
    c, s = math.cos(ang), math.sin(ang)
    px, py = 860, 1500
    tr = lambda pts: [((px + x*c - y*s) * 2 * S, (py + x*s + y*c) * 2 * S) for x, y in pts]
    im = Image.new("RGBA", (W * 2, H * 2)); d = ImageDraw.Draw(im)
    body = tr(OUTLINE)
    d.polygon(body, fill=(0, 0, 0, 110))
    for col, w in (((0, 0, 0, 255), 44), ((255, 255, 255, 255), 22)):
        for pts in (body, tr(NAIL), tr(KNUCKLE)):
            d.line(pts, fill=col, width=round(w * S), joint="curve")
    return im.resize((W, H), Image.BILINEAR)


def load_shot(path):
    """Fill 9:16 with 8% spare for the zoom, then mirror both sides for the slide."""
    im = ImageOps.fit(ImageOps.exif_transpose(Image.open(path)).convert("RGB"), (W, H), Image.LANCZOS)
    m = ImageOps.mirror(im); wide = Image.new("RGB", (W * 3, H))
    wide.paste(m, (0, 0)); wide.paste(im, (W, 0)); wide.paste(m, (W * 2, 0))
    return wide


def shot_frame(wide, p, sign, last):
    """Photo slides in, holds with a slow push, and whips out toward the next one."""
    x = lambda q: 0.38 * (-(max(0, 1 - q / .4)) ** 3 + (0 if last else max(0, (q - .6) / .4) ** 3))
    off, speed = x(p) * sign * W, abs(x(min(1, p + .03)) - x(max(0, p - .03))) * W
    z = 1 + .07 * p
    cw, ch = W / z, H / z
    x0, y0 = W + off + (W - cw) / 2, (H - ch) / 2
    im = wide.resize((W, H), Image.BILINEAR, box=(x0, y0, x0 + cw, y0 + ch))
    if speed > 12 * S:
        k = max(8, round(W / (speed * .5)))
        im = im.resize((k, H), Image.BOX).resize((W, H), Image.BICUBIC)
    return im


shots = sorted(p for p in Path(a.shots).iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"))
total = round(DROP + SHOT * len(shots))
audio = []
if a.beat:
    wav = str(Path(tempfile.mkdtemp()) / "beat.wav")
    subprocess.run([sys.executable, str(Path(__file__).with_name("thumb_beat.py")), wav, "--shots", str(len(shots))], check=True)
    audio = ["-i", wav, "-c:a", "aac", "-b:a", "256k"]
enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                        "-r", str(FPS), "-i", "-", *audio, "-c:v", "libx264", "-preset", "medium", "-crf", "16",
                        "-pix_fmt", "yuv420p", "-movflags", "+faststart", a.out], stdin=subprocess.PIPE)
dec = subprocess.Popen(["ffmpeg", "-v", "error", "-stream_loop", "-1", "-i", a.opener, "-an", "-vf",
                        f"fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}",
                        "-frames:v", str(DROP), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
text = title()
for f in range(DROP):
    im = Image.frombytes("RGB", (W, H), dec.stdout.read(W * H * 3))
    t = thumb(f); im.paste(t, (0, 0), t); im.paste(text, (0, 0), text)
    enc.stdin.write(im.tobytes())
dec.wait()
cur = -1
for f in range(DROP, total):
    i = min(len(shots) - 1, int((f - DROP) / SHOT))
    if i != cur:
        cur, wide = i, load_shot(shots[i])
    enc.stdin.write(shot_frame(wide, (f - DROP) / SHOT - i, 1 if i % 2 == 0 else -1, i == len(shots) - 1).tobytes())
enc.stdin.close()
if enc.wait():
    raise SystemExit("ffmpeg failed")
print(f"{a.out}: {len(shots)} shots, {total / FPS:.2f}s, drop at {DROP / FPS:.2f}s")
