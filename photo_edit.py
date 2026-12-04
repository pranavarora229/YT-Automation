#!/usr/bin/env python3
"""Photo car edit: turns still photos of ONE car into a beat-synced Short.

Style of the maier_carrosserie M3 Touring reel: key-press hook, then photos with camera moves,
car parts lighting up on the beat (headlights, wheel, badge, plate) and motion-blur whip cuts.

Usage:  python3 photo_edit.py spec.json            # full render -> Review/<date>/<title>.mp4
        python3 photo_edit.py spec.json --stills   # one frame per light flash, to check the part masks

Spec (see Work/renders/m4_key_spec.json): title, folder (photo folder), music (library id), drop_at, bpm,
drop_shot (index of the shot that starts on the drop),
hook {"lines":[..],"until":beat,"y":0.3} optional caption, shots[]:
  photo, b (beats), cam [cx,cy,zoom] -> cam2, in: none|flash|left|right|up|down|zoom|pull|lens (how it enters;
  pull = blurry pull-focus, lens = the wheel opens up over the last shot, needs "lens":[cx,cy,rx,ry] of the wheel),
  grade: phone|cine|sun (teal shadows, warm light), wobble (handheld px), gain, rush (zoom-in at the end),
  lights: [[beat, part], ...]; parts[photo][name] = {"poly":[[x,y]..]} or {"ell":[cx,cy,rx,ry]},
  "kind": lamp (boosts the real lamp + glow) | fill (solid white flash)
All positions are 0..1 fractions of the photo. zoom 1 = photo just covers the 9:16 frame.
"""
import argparse, datetime, json, re, subprocess, wave
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
import config
from assemble import review_sheet

W, H, FPS, SR = 1080, 1920, 60, 48000
WORK = Path(config.get("WORK_DIR"))
FF = config.get("FFMPEG_PATH")
PAD = 0.60                      # mirrored border so whips never show an edge


def load(path, zmax):
    im = Image.open(path).convert("RGB")
    h = min(im.height, int(max(H, W * im.height / im.width) * zmax * 1.08))
    im = im.resize((round(im.width * h / im.height), h), Image.LANCZOS)
    px, py = int(im.width * PAD), int(im.height * PAD)
    return im, Image.fromarray(np.pad(np.asarray(im), ((py, py), (px, px), (0, 0)), "reflect"))


def light_layer(im, part):
    """RGB picture of the extra light this part gives off (same size as the photo, then padded)."""
    w, h = im.size
    m = Image.new("L", im.size, 0)
    d = ImageDraw.Draw(m)
    for poly in part.get("polys", [part["poly"]] if "poly" in part else []):
        d.polygon([(x * w, y * h) for x, y in poly], fill=255)
    for cx, cy, rx, ry in part.get("ells", [part["ell"]] if "ell" in part else []):
        d.ellipse([(cx - rx) * w, (cy - ry) * h, (cx + rx) * w, (cy + ry) * h], fill=255)
    m = m.filter(ImageFilter.GaussianBlur(w * 0.003))
    if part.get("kind", "lamp") == "lamp":
        a = np.asarray(im).astype(np.float32) / 255
        lum = a.max(axis=2, keepdims=True)
        core = np.clip(a * 0.8 + lum * 0.6, 0, 1.4) * lum * 1.25 * (np.asarray(m)[..., None] / 255)
    else:
        core = np.repeat(np.asarray(m)[..., None] / 255.0, 3, axis=2)
    tint = np.array(part.get("tint", [1, 1, 1]), np.float32)
    core = Image.fromarray((np.clip(core * tint, 0, 1) * 255).astype(np.uint8))
    small = core.resize((w // 8, h // 8), Image.BILINEAR)
    g1 = small.filter(ImageFilter.GaussianBlur(w / 8 * 0.018)).resize((w, h), Image.BICUBIC)
    g2 = small.filter(ImageFilter.GaussianBlur(w / 8 * 0.07)).resize((w, h), Image.BICUBIC)
    g = np.asarray(g1) * 1.1 + np.asarray(g2) * part.get("glow", 1.6)
    out = Image.fromarray(np.clip(np.asarray(core) + g, 0, 255).astype(np.uint8))
    px, py = int(w * PAD), int(h * PAD)
    return Image.fromarray(np.pad(np.asarray(out), ((py, py), (px, px), (0, 0))))


def view(pad_im, size, cx, cy, z, dx=0.0, dy=0.0, rot=0.0, clamp=True):
    """Crop the padded photo. dx,dy are in output pixels."""
    w, h = size
    s = max(W / w, H / h) * z                         # photo px -> output px
    hw, hh = W / s / 2 / w, H / s / 2 / h
    if clamp:
        cx, cy = min(max(cx, hw), 1 - hw), min(max(cy, hh), 1 - hh)
    X, Y = (cx + PAD) * w + dx / s, (cy + PAD) * h + dy / s
    c, sn = np.cos(rot) / s, np.sin(rot) / s
    return pad_im.transform((W, H), Image.AFFINE,
                            (c, -sn, X - c * W / 2 + sn * H / 2, sn, c, Y - sn * W / 2 - c * H / 2), Image.BICUBIC)


def ease(u):
    return u * u * (3 - 2 * u)


VIG = None


def grade(a, kind):
    global VIG
    if VIG is None:
        yy, xx = np.mgrid[0:H, 0:W]
        r = np.hypot((xx - W / 2) / (W * .75), (yy - H / 2) / (H * .72))
        VIG = np.clip(1.06 - 0.5 * np.clip(r - .35, 0, 1) ** 1.4, 0, 1)[..., None].astype(np.float32)
    g = a.mean(axis=2, keepdims=True)
    if kind == "phone":                                # flat, washed, cool: an ordinary phone clip
        return np.clip((g + (a - g) * 0.45) * 0.86 + 0.07, 0, 1)
    if kind == "sun":
        a = a + (1 - g) ** 2 * np.array([-.05, .005, .05], np.float32) * np.clip(g * 4, 0, 1) + g * np.array([.07, .02, -.07], np.float32)
        g = a.mean(axis=2, keepdims=True)
    a = g + (a - g) * 1.22
    a = np.clip(a, 0, 1)
    a = a * 0.62 + (a * a * (3 - 2 * a)) * 0.42
    return np.clip(a * VIG, 0, 1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spec")
    ap.add_argument("--stills", action="store_true")
    args = ap.parse_args()
    S = json.loads(Path(args.spec).read_text())
    beat = 60 / S["bpm"]
    folder = WORK / "photos" / S["folder"]
    name = re.sub(r"[^A-Za-z0-9]+", "_", S["title"]).strip("_")
    shots, t = S["shots"], 0.0
    for s in shots:
        s["t0"], s["t1"] = t, t + s["b"] * beat
        t = s["t1"]
    total = t
    cache = {}

    def prep(s):
        key = s["photo"]
        if key not in cache:
            zs = [max(q["cam"][2], q.get("cam2", q["cam"])[2]) for q in shots if q["photo"] == key]
            im, pad = load(folder / f"{key}.jpg", max(zs))
            cache[key] = (im.size, pad, {n: light_layer(im, p) for n, p in S["parts"].get(key, {}).items()})
        return cache[key]

    DIR = {"left": (1, 0), "right": (-1, 0), "up": (0, 1), "down": (0, -1)}
    TI, TO = 0.22, 0.13                               # whip settle / whip launch, seconds

    def cam_at(i, t):
        s = shots[i]
        u = (t - s["t0"]) / (s["t1"] - s["t0"])
        a, b = s["cam"], s.get("cam2", s["cam"])
        cx, cy, z = (a[k] + (b[k] - a[k]) * u for k in range(3))
        dx = dy = rot = 0.0
        kind, e = s.get("in", "none"), t - s["t0"]
        if kind in DIR and e < TI:
            k = (1 - e / TI) ** 3
            dx, dy = -DIR[kind][0] * k * W * .7, -DIR[kind][1] * k * H * .5
        if kind == "zoom" and e < TI:
            z *= 1 + 0.9 * (1 - e / TI) ** 3
        if kind == "pull" and e < .28:
            z *= 1 + 0.45 * (1 - e / .28) ** 3
        if kind == "flash" and e < TI:
            z *= 1 + 0.22 * (1 - e / TI) ** 2
        nxt = shots[i + 1].get("in", "none") if i + 1 < len(shots) else "none"
        r = s["t1"] - t
        if nxt in DIR and r < TO:
            k = (1 - r / TO) ** 3
            dx += DIR[nxt][0] * k * W * .5
            dy += DIR[nxt][1] * k * H * .28
        if nxt == "zoom" and r < TO:
            z *= 1 + 0.35 * (1 - r / TO) ** 3
        if s.get("rush") and r < s["rush"]:
            z *= 1 + 1.3 * (1 - r / s["rush"]) ** 3
        # tiny beat pulse so stills always breathe with the music
        z *= 1 + s.get("pulse", 0.018) * max(0, 1 - ((e / beat) % 1) / 0.45) ** 2
        w = s.get("wobble", 0)
        if w:
            dx += w * (np.sin(t * 2.3) + .5 * np.sin(t * 5.1 + 1)); dy += w * (np.sin(t * 1.9 + 2) + .6 * np.sin(t * 6.3))
            rot = w * 0.00045 * np.sin(t * 1.7)
            z *= 1.06
        return cx, cy, z, dx, dy, rot

    def lights_at(s, t):
        out = {}
        for bt, part, *rest in s.get("lights", []):
            e = t - (s["t0"] + bt * beat)
            hold = rest[0] if rest else 0.07
            if e >= 0:
                k = 1.0 if e < hold else np.exp(-(e - hold) / 0.10)
                if k > 0.02:
                    out[part] = max(out.get(part, 0), k)
        return out

    def frame(i, t, nolens=False):
        s = shots[i]
        size, pad, L = prep(s)
        a, b = cam_at(i, t), cam_at(i, min(t + 0.6 / FPS, s["t1"] - 1e-4))
        sc = max(W / size[0], H / size[1])
        move = max(abs(a[3] - b[3]), abs(a[4] - b[4]), abs(a[2] / b[2] - 1) * H / 2)
        n = int(min(14, max(1, move / 5)))            # motion blur: more samples when faster
        acc = np.zeros((H, W, 3), np.float32)
        for k in range(n):
            q = [x + (y - x) * k / n for x, y in zip(a, b)]
            acc += np.asarray(view(pad, size, *q), np.float32)
        acc /= 255 * n
        # pull-focus blur at the start (and just before the next pull)
        e0, r0 = t - s["t0"], s["t1"] - t
        rad = 26 * (1 - e0 / .26) ** 2 if s.get("in") == "pull" and e0 < .26 else 0
        if i + 1 < len(shots) and shots[i + 1].get("in") == "pull" and r0 < .10:
            rad = max(rad, 20 * (1 - r0 / .10) ** 2)
        if rad > .6:
            sm = Image.fromarray((np.clip(acc, 0, 1) * 255).astype(np.uint8)).resize((W // 2, H // 2), Image.BILINEAR)
            acc = np.asarray(sm.filter(ImageFilter.GaussianBlur(rad / 2)).resize((W, H), Image.BICUBIC), np.float32) / 255
        acc *= s.get("gain", 1)
        acc = grade(acc, s.get("grade", "cine"))
        for part, k in lights_at(s, t).items():
            lay = np.asarray(view(L[part], size, *a), np.float32) / 255 * k
            acc = 1 - (1 - acc) * (1 - np.clip(lay, 0, 1))
        e = t - s["t0"]
        if s.get("in") == "lens" and e < .36 and not nolens:
            cx, cy, rx, ry = s["lens"]
            f = .22 + .78 * ease(min(1, e / .24))
            g = 1 + 3.2 * max(0, (e - .24) / .12) ** 2
            base = frame(i - 1, s["t0"] - 1e-3)
            z = a[2] * f
            new = grade(np.asarray(view(pad, size, cx, cy, z, clamp=False), np.float32) / 255 * s.get("gain", 1), s.get("grade", "cine"))
            if f >= 1 and g > 1:                       # hand over to the normal framing while the hole opens
                new = acc
            ex, ey = rx * size[0] * sc * z * g, ry * size[1] * sc * z * g
            yy, xx = np.mgrid[0:H, 0:W]
            q = np.hypot((xx - W / 2) / ex, (yy - H / 2) / ey)[..., None]
            m = np.clip((1 - q) * ex / 2 + .5, 0, 1).astype(np.float32)
            ring = np.exp(-((q - 1) * ex / 7) ** 2).astype(np.float32) * (1 if g == 1 else max(0, 2 - g))
            dark = 1 - .45 * ease(min(1, e / .12))
            acc = base * dark * (1 - m) + new * m
            acc = acc + (1 - acc) * ring * .9
        if s.get("in") == "flash" and e < 0.16:
            acc += (1 - acc) * (1 - e / 0.16) ** 1.5
        return acc

    hook = None
    if S.get("hook"):
        k = S["hook"]
        hk = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        font = ImageFont.truetype(k.get("font", "/System/Library/Fonts/Supplemental/DIN Condensed Bold.ttf"), k.get("size", 92))
        ImageDraw.Draw(hk).multiline_text((W / 2, H * k.get("y", .3)), "\n".join(k["lines"]), font=font, fill="white", anchor="mm",
                                          align="center", stroke_width=6, stroke_fill="black", spacing=14)
        hk = np.asarray(hk, np.float32) / 255
        hook = (hk[..., :3], hk[..., 3:], k["until"] * beat)

    def titled(a, t):
        if hook and t < hook[2]:
            o = hook[1] * min(1, (hook[2] - t) / .12)
            a = a * (1 - o) + hook[0] * o
        return a

    renders = WORK / "renders"
    if args.stills:
        ims = []
        for i, s in enumerate(shots):
            for tt in sorted({round(s["t0"] + l[0] * beat + .02, 3) for l in s.get("lights", [])} or {s["t0"] + (s["t1"] - s["t0"]) * .5}):
                im = Image.fromarray((np.clip(titled(frame(i, tt), tt), 0, 1) * 255).astype(np.uint8)).resize((216, 384))
                ImageDraw.Draw(im).text((4, 4), f"{i} {s['photo'][-3:]} {tt:.2f}", fill="yellow")
                ims.append(im)
        sh = Image.new("RGB", (9 * 218, (-(-len(ims) // 9)) * 386))
        for k, im in enumerate(ims):
            sh.paste(im, (k % 9 * 218, k // 9 * 386))
        sh.save(renders / f"{name}_stills.jpg")
        print(renders / f"{name}_stills.jpg")
        return

    # ---------- sound effects: key chirps, whooshes, drop impact ----------
    fxa = np.zeros(int((total + 1) * SR), np.float32)
    rng = np.random.default_rng(7)

    def add(t, x):
        i = max(0, int(t * SR)); x = x[:len(fxa) - i]; fxa[i:i + len(x)] += x
    for i, s in enumerate(shots):
        for c in s.get("chirp", []):
            n = np.arange(int(.075 * SR)) / SR
            add(s["t0"] + c * beat, (.30 * np.sin(2 * np.pi * 2350 * n) + .12 * np.sin(2 * np.pi * 4700 * n)) * np.hanning(len(n)) ** .4)
        if s.get("in") in (*DIR, "zoom", "pull", "lens") or i == S["drop_shot"]:
            n = int(.42 * SR); env = np.concatenate([np.linspace(0, 1, int(n * .6)) ** 3, np.linspace(1, 0, n - int(n * .6)) ** 2])
            x = np.convolve(rng.standard_normal(n), np.hanning(24) / 12, "same") * env
            add(s["t0"] - .25, .30 * x)
        if i == S["drop_shot"]:
            n = np.arange(int(.9 * SR)) / SR
            add(s["t0"], .75 * np.sin(2 * np.pi * (44 * n + 14 * (1 - np.exp(-n * 9)))) * np.exp(-n * 4.5))
    fxw = renders / f"{name}_fx.wav"
    with wave.open(str(fxw), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.clip(fxa, -1, 1) * 32767).astype(np.int16).tobytes())

    lib_path = WORK / "audio" / "library.json"
    lib = json.loads(lib_path.read_text())
    snd = {str(x["id"]): x for x in lib["sounds"]}
    mstart = S["drop_at"] - shots[S["drop_shot"]]["t0"]
    inp = ["-ss", f"{mstart:.3f}", "-t", f"{total + .5:.3f}", "-i", str(WORK / "audio" / snd[S["music"]]["file"]), "-i", str(fxw)]
    af = [f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,volume={S.get('music_vol', .9)}[m]", "[2:a]aformat=sample_rates=48000:channel_layouts=stereo[f]"]
    lab = "[m][f]"
    for j, (sid, at, vol) in enumerate(S.get("engine", [])):
        inp += ["-i", str(WORK / "audio" / snd[sid]["file"])]
        ms = int((shots[at]["t0"] - .1) * 1000)
        af.append(f"[{3 + j}:a]aformat=sample_rates=48000:channel_layouts=stereo,atrim=0:3.6,afade=t=out:st=2.8:d=0.8,volume={vol},adelay={max(0, ms)}|{max(0, ms)}[e{j}]"); lab += f"[e{j}]"
    af.append(f"{lab}amix=inputs={lab.count('[')}:normalize=0,afade=t=out:st={total - .5:.3f}:d=0.5,loudnorm=I=-11:TP=-1:LRA=9,aformat=sample_rates=48000:channel_layouts=stereo[a]")
    out = Path(config.get("REVIEW_DIR")) / datetime.date.today().isoformat() / f"{name}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    p = subprocess.Popen([FF, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", *inp,
                          "-filter_complex", ";".join(af), "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-preset", "medium", "-crf", "17",
                          "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-t", f"{total:.3f}", str(out)], stdin=subprocess.PIPE)
    fade = S.get("loop_fade", 0)
    N = int(total * FPS)
    first = titled(frame(0, 0.0), 0.0)
    for f in range(N):
        t = f / FPS
        i = next(k for k, s in enumerate(shots) if t < s["t1"] - 1e-6 or k == len(shots) - 1)
        a = titled(frame(i, t), t)
        if fade and t > total - fade:                  # dissolve into the very first frame = seamless loop
            k = ease((t - (total - fade)) / fade)
            a = a * (1 - k) + first * k
        p.stdin.write((np.clip(a + rng.normal(0, .006, (H, W, 1)), 0, 1) * 255).astype(np.uint8).tobytes())
        if f % 120 == 0:
            print(f"  {f}/{N}", flush=True)
    p.stdin.close()
    if p.wait():
        raise SystemExit("ffmpeg failed")
    for sid in [S["music"]] + [e[0] for e in S.get("engine", [])]:
        if name not in snd[sid]["used_in"]:
            snd[sid]["used_in"].append(name)
    lib_path.write_text(json.dumps(lib, indent=2))
    review_sheet(out, renders / f"{name}_review.jpg", total)
    print(f"Done: {out}  ({total:.1f}s)")


if __name__ == "__main__":
    main()
