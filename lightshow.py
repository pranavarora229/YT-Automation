"""Light-show Short from ONE still car photo (dk13.design trend, user rule 2026-12-03).

The photo stays still; only the car's lights change, synced to the music:
angel-eye rings (real lit pixels from the photo, switched on/off), headlight beams,
amber blinkers, fog lights, hidden police strobes (red/blue), light spilling on the floor.

    python3 lightshow.py Work/renders/e39_police_lights.json            # full render
    python3 lightshow.py SPEC --sheet                                   # contact sheet only
    python3 lightshow.py SPEC --still 4.7                               # one frame as PNG

Spec (JSON): photo, crop [x, y, w, h] in photo pixels, out [w, h], blur [[x0,y0,x1,y1]] (plates),
lamps: {group: [[x, y, r], ...]} in photo pixels, colors, music, music_start, bpm, beat_anchor,
drop, length, out file. The timeline comes from the "pattern" preset below:
  "police" (default): angel eyes from real lit pixels + red/blue strobes (e39_police_lights.json)
  "clean": colline-style headlight sync, lamps OFF in the photo, rings drawn, only headlights and
           blinkers, lights hit on the song's detected kicks/hats, title band on top (e46_clean_sync.json)
Optional: rings_mode "draw" (lamps off in the photo), beam_spill / small_spill [sx, sy, dy],
title ["line 1", "line 2"], handle (small text over the title).
"""
import argparse, json, subprocess, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
FFMPEG = "/Users/mymac/Apps/ffmpeg/ffmpeg"
FPS = 30
OVER = 1.08                      # render bigger than output so the camera can push in


# ---------- image helpers ----------
def to_lin(a): return np.power(np.clip(a, 0, 1), 2.2)
def to_srgb(a): return np.power(np.clip(a, 0, 1), 1 / 2.2)


def blur(img, sigma_x, sigma_y=None):
    """Gaussian blur of an HxW or HxWxC float array via FFT (no scipy/cv2 needed)."""
    sigma_y = sigma_x if sigma_y is None else sigma_y
    h, w = img.shape[:2]
    pad = int(3 * max(sigma_x, sigma_y)) + 1
    a = np.pad(img, ((pad, pad), (pad, pad)) + ((0, 0),) * (img.ndim - 2))
    H, W = a.shape[:2]
    fy = np.fft.fftfreq(H)[:, None]; fx = np.fft.rfftfreq(W)[None, :]
    g = np.exp(-2 * (np.pi ** 2) * ((fy * sigma_y) ** 2 + (fx * sigma_x) ** 2))
    if img.ndim == 3: g = g[..., None]
    out = np.fft.irfft2(np.fft.rfft2(a, axes=(0, 1)) * g, s=(H, W), axes=(0, 1))
    return out[pad:pad + h, pad:pad + w].astype(np.float32)


def disc(shape, cx, cy, r, soft=0.25):
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]].astype(np.float32)
    d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    return np.clip((r - d) / max(1.0, r * soft) + 0.5, 0, 1).astype(np.float32)


def ellipse(shape, cx, cy, sx, sy):
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]].astype(np.float32)
    return np.exp(-(((xx - cx) / sx) ** 2 + ((yy - cy) / sy) ** 2)).astype(np.float32)


# ---------- build the light layers ----------
class Scene:
    def __init__(self, spec):
        self.spec = spec
        cx, cy, cw, ch = spec["crop"]
        ow, oh = spec["out"]
        self.W, self.H = int(round(ow * OVER)), int(round(oh * OVER))
        self.s = self.W / cw
        im = Image.open(ROOT / spec["photo"]).convert("RGB")
        for x0, y0, x1, y1 in spec.get("blur", []):               # number plates
            box = (x0, y0, x1, y1)
            im.paste(im.crop(box).filter(ImageFilter.GaussianBlur(14)), box)
        im = im.crop((cx, cy, cx + cw, cy + ch)).resize((self.W, self.H), Image.LANCZOS)
        orig = to_lin(np.asarray(im, np.float32) / 255)
        P = lambda x, y: ((x - cx) * self.s, (y - cy) * self.s)
        R = lambda r: r * self.s
        shp = (self.H, self.W)
        L = spec["lamps"]
        col = {k: np.array(v, np.float32) for k, v in spec["colors"].items()}

        # base with every lamp off: darker scene, lit rings blacked out
        dark = spec.get("ambient_off", 0.30)
        draw_rings = spec.get("rings_mode") == "draw"
        ring_mask = np.zeros(shp, np.float32)
        for x, y, r in ([] if draw_rings else L["rings"]):
            px, py = P(x, y); ring_mask = np.maximum(ring_mask, disc(shp, px, py, R(r) * 1.45, 0.35))
        self.ring_mask = ring_mask[..., None]
        off = orig * dark
        off = off * (1 - self.ring_mask) + off * 0.06 * self.ring_mask
        self.off = off.astype(np.float32)
        self.on_amb = (orig - off).astype(np.float32)             # ambient flash lifts toward the photo
        floor = orig.mean(2, keepdims=True)                        # floor texture for light spill
        floor = floor / max(1e-4, np.percentile(floor, 90))
        self.layers = {}
        lum = orig.mean(2); self.tex = lum / max(1e-4, np.percentile(lum, 99.5))

        def glow(points, color, core, spread, gain, streak=0.0):
            g = np.zeros(shp, np.float32)
            for x, y, r in points:
                px, py = P(x, y); g += disc(shp, px, py, R(r) * core, 0.6)
            g = g * (0.35 + 0.65 * self.tex)                       # keep the real lens texture
            rr = R(points[0][2])
            lay = g * 4.0 + blur(g, rr * 0.6) * 6 + blur(g, rr * 2.5) * 10 * spread + blur(g, rr * 9) * 14 * spread
            if streak: lay += blur(g, rr * 5, rr * 0.3) * 4 * streak       # anamorphic flare
            return (lay[..., None] * color * gain).astype(np.float32)

        def spill(points, color, gain, sx, sy, dy):
            m = np.zeros(shp, np.float32)
            for x, y, r in points:
                px, py = P(x, y); m += ellipse(shp, px, py + R(dy), R(sx), R(sy))
            return (orig * m[..., None] * color * gain / np.maximum(orig.mean(2, keepdims=True), 1e-3)
                    * floor * 0.5).astype(np.float32)

        # rings: real lit pixels from the photo + a soft halo
        for side in ("L", "R"):
            pts = [p for p in L["rings"] if (p[0] < spec["center_x"]) == (side == "L")]
            m = np.zeros(shp, np.float32)
            for x, y, r in pts:
                px, py = P(x, y); m = np.maximum(m, disc(shp, px, py, R(r) * 1.45, 0.35))
            if draw_rings:                                         # lamps are off in the photo: draw the halo rings
                a = np.zeros(shp, np.float32)
                for x, y, r in pts:
                    px, py = P(x, y); a += disc(shp, px, py, R(r) * 1.08, 0.12) - disc(shp, px, py, R(r) * 0.90, 0.12)
                a = np.clip(a, 0, 1); rr = R(pts[0][2])
                lay = a * 3.0 + blur(a, rr * 0.08) * 4 + blur(a, rr * 0.5) * 3 + blur(a, rr * 2.2) * 2.5
                self.layers["ring" + side] = (lay[..., None] * col.get("ring", col["beam"])).astype(np.float32)
            else:
                real = (orig - self.off) * m[..., None]
                halo = blur(np.clip(orig * m[..., None] - 0.25, 0, None), R(pts[0][2]) * 0.8) * 2.5
                self.layers["ring" + side] = (real + halo).astype(np.float32)
            beam = glow([[x, y, r] for x, y, r in pts], col["beam"], spec.get("beam_core", 0.42), 1.0, 1.0, streak=1.0)
            bs = spec.get("beam_spill", [230, 380, 430])
            beam += spill(pts, col["beam"], 0.9, *bs)
            self.layers["beam" + side] = beam
        for g in [g for g in ("blink", "fog") if g in L]:
            for side in ("L", "R"):
                pts = [p for p in L[g] if (p[0] < spec["center_x"]) == (side == "L")]
                lay = glow(pts, col[g], 1.0, 0.8 if g == "blink" else 1.0, 0.9 if g == "blink" else 0.8)
                lay += spill(pts, col[g], 0.45 if g == "blink" else 0.6, *spec.get("small_spill", [200, 240, 330]))
                self.layers[g + side] = lay
        for c in [c for c in ("red", "blue") if "strobe_" + c in L]:
            pts = L["strobe_" + c]
            lay = glow(pts, col[c], 0.9, 1.2, 1.3, streak=0.6)
            wash_x = np.mean([p[0] for p in pts]); wash_y = np.mean([p[1] for p in pts])
            px, py = P(wash_x, wash_y)
            wash = ellipse(shp, px, py, self.W * 0.48, self.H * 0.55)[..., None]
            lay += orig * wash * col[c] * 1.6                     # coloured light over the whole garage
            self.layers[c] = lay.astype(np.float32)
        rng = np.random.default_rng(7)
        self.band = title_band(spec) if spec.get("title") else None
        self.grain = [rng.normal(0, 1, (self.H // 2, self.W // 2)).astype(np.float32) for _ in range(6)]

    def frame(self, lv, zoom=1.0, n=0):
        f = self.off + self.on_amb * lv.get("amb", 0)
        kill = 1 - lv.get("kill", 0)
        for k, lay in self.layers.items():
            v = lv.get(k, 0) * kill
            if v > 0.003: f = f + lay * v
        f = f / (1 + f * 0.35)                                     # soft highlight roll-off
        img = to_srgb(f * 1.35)
        g = np.kron(self.grain[n % 6], np.ones((2, 2), np.float32))[:self.H, :self.W]
        img = np.clip(img + g[..., None] * 0.012, 0, 1)
        im = Image.fromarray((img * 255 + 0.5).astype(np.uint8))
        ow, oh = self.spec["out"]
        bw, bh = self.W / zoom, self.H / zoom
        x0, y0 = (self.W - bw) / 2, (self.H - bh) / 2
        im = im.resize((ow, oh), Image.LANCZOS, box=(x0, y0, x0 + bw, y0 + bh))
        if self.band is not None: im.paste(self.band, (0, 0), self.band)
        return im


def title_band(spec):
    """Black band on top with the hook title (copies the colline layout, our own words)."""
    ow, oh = spec["out"]; bh = spec.get("band_h", 360); fade = 110
    band = Image.new("RGBA", (ow, bh + fade), (0, 0, 0, 255))
    alpha = np.full((bh + fade, ow), 255, np.uint8)
    alpha[bh:] = (255 * (1 - np.linspace(0, 1, fade)) ** 1.6)[:, None].astype(np.uint8)
    band.putalpha(Image.fromarray(alpha))
    d = ImageDraw.Draw(band)
    font = ImageFont.truetype(str(ROOT / "tools/Arial Rounded Bold.ttf"), spec.get("title_size", 64))
    lines = spec["title"]; lh = int(spec.get("title_size", 64) * 1.22)
    y = bh - 70 - lh * len(lines)
    if spec.get("handle"):
        f2 = ImageFont.truetype(str(ROOT / "tools/Arial Rounded Bold.ttf"), 34)
        w = d.textlength(spec["handle"], font=f2); d.text(((ow - w) / 2, y - 62), spec["handle"], font=f2, fill=(170, 170, 170, 255))
    for ln in lines:
        w = d.textlength(ln, font=font); d.text(((ow - w) / 2, y), ln, font=font, fill=tuple(spec.get("title_color", [255, 255, 255])) + (255,)); y += lh
    return band


# ---------- timeline ----------
class Track:
    def __init__(self): self.ev = {}
    def on(self, g, t0, t1, lvl=1.0, att=0.02, rel=0.06):
        self.ev.setdefault(g, []).append((t0, t1, lvl, att, rel))
    def at(self, t):
        out = {}
        for g, evs in self.ev.items():
            v = 0.0
            for t0, t1, lvl, att, rel in evs:
                if t < t0: continue
                e = min(1.0, (t - t0) / att) if att > 0 else 1.0
                if t > t1: e *= np.exp(-(t - t1) / rel) if rel > 0 else 0.0
                v = max(v, lvl * e)
            out[g] = v
        return out


def police_pattern(sp):
    b = 60 / sp["bpm"]; a = sp["beat_anchor"]; drop = sp["drop"]; T = sp["length"]
    snares = [a + k * 4 * b for k in range(-3, 6) if 0 < a + k * 4 * b < T]
    beats = lambda t0, t1, step=1.0: [x for x in (a + k * b * step for k in range(-60, 60)) if t0 <= x < t1]
    tr = Track()
    both = lambda g, t0, t1, *k, **kw: (tr.on(g + "L", t0, t1, *k, **kw), tr.on(g + "R", t0, t1, *k, **kw))
    # 1. hook: rings flicker on like an ignition, then the car "talks" with its blinkers
    for t0, t1 in ((0.30, 0.36), (0.45, 0.50), (0.58, 0.64)): both("ring", t0, t1, 0.8, 0.01, 0.03)
    both("ring", 0.78, 4.30, 1.0, 0.04, 0.05)
    for i, t in enumerate(beats(1.0, 2.6, 2)): tr.on("blink" + "LR"[i % 2], t, t + 0.30, 1.0, 0.03, 0.08)
    for i, t in enumerate(beats(2.6, 4.2, 0.5)): tr.on("blink" + "LR"[i % 2], t, t + 0.10, 1.0, 0.02, 0.05)
    both("fog", snares[0] if snares[0] > 3 else 3.67, 4.30, 1.0, 0.05, 0.05)
    # (lights die for a moment right before the drop)
    # 2. drop: everything on, ambient flash, police strobes, wig-wag beams
    sect = [(drop, sp["break"][0]), (sp["break"][1], sp["outro"])]
    for si, (s0, s1) in enumerate(sect):
        tr.on("amb", s0, s0 + 0.05, 1.0, 0.005, 0.35)
        both("ring", s0, s1, 1.0, 0.005, 0.08)
        both("fog", s0, s1 + (0.25 if si == 1 else 0), 1.0, 0.01, 0.10)
        both("beam", s0, s0 + 0.12, 1.4, 0.005, 0.25)
        step = 1.0 if si == 0 else 0.5
        for i, t in enumerate(beats(s0 + 0.15, s1, step)):
            tr.on("beam" + "LR"[i % 2], t, t + b * step * 0.55, 1.0, 0.01, 0.06)
        for i, t in enumerate(beats(s0, s1, 2)): both("blink", t, t + b * 0.9, 1.0, 0.03, 0.08)
        sub = b / (2 if si == 0 else 4)
        k = 0; t = s0
        while t < s1:
            c = "red" if k % 2 == 0 else "blue"
            tr.on(c, t, t + 0.035, 1.0, 0.0, 0.025); tr.on(c, t + sub * 0.5, t + sub * 0.5 + 0.035, 1.0, 0.0, 0.025)
            k += 1; t += sub
        for sn in snares:
            if s0 + 0.2 < sn < s1:
                both("beam", sn, sn + 0.08, 1.6, 0.005, 0.18); tr.on("amb", sn, sn + 0.03, 0.55, 0.005, 0.25)
    # 3. break: only rings and the blinkers talking, rings blink back in
    br0, br1 = sp["break"]
    both("ring", br0, br1 - 0.55, 0.55, 0.05, 0.05)
    for i, t in enumerate(beats(br0 + 0.1, br1 - 0.5)): tr.on("blink" + "LR"[i % 2], t, t + 0.18, 1.0, 0.02, 0.06)
    for t0 in (br1 - 0.45, br1 - 0.30, br1 - 0.15): both("ring", t0, t0 + 0.06, 1.0, 0.005, 0.03)
    # 4. outro: lights go out one by one, ends dark (loops back to the dark start)
    o = sp["outro"]
    both("ring", o, o + 0.55, 1.0, 0.01, 0.05)
    tr.on("blinkL", o + 0.1, o + 0.35, 1.0, 0.03, 0.08); tr.on("blinkR", o + 0.45, o + 0.70, 1.0, 0.03, 0.08)
    for t0 in (o + 0.62, o + 0.74): both("ring", t0, t0 + 0.05, 0.8, 0.005, 0.03)
    return tr


def onsets(sp):
    """Kick and hat/snare hit times in VIDEO time, found in the song itself (numpy only)."""
    music = ROOT / "Work/audio/music" / f"{sp['music']}.mp3"
    sr = 22050
    raw = subprocess.run([FFMPEG, "-v", "error", "-ss", str(sp["music_start"]), "-t", str(sp["length"]), "-i", str(music),
                          "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"], capture_output=True).stdout
    x = np.frombuffer(raw, np.float32); hop = 256; n = (len(x) - 1024) // hop
    F = np.abs(np.fft.rfft(np.stack([x[i * hop:i * hop + 1024] for i in range(n)]) * np.hanning(1024), axis=1))
    fr = np.fft.rfftfreq(1024, 1 / sr); out = {}
    for name, band, k in (("kick", fr < 150, 2.5), ("hat", (fr > 2000) & (fr < 8000), 2.5)):
        e = np.log1p(F[:, band]).sum(1); d = np.maximum(0, np.diff(e)); thr = d.mean() + k * d.std(); t = []
        for i in range(1, len(d) - 1):
            if d[i] > thr and d[i] >= d[i - 1] and d[i] >= d[i + 1] and (not t or (i + 1) * hop / sr + 512 / sr - t[-1] > 0.12):
                t.append((i + 1) * hop / sr + 512 / sr + sp.get("sync_offset", -0.01))  # window centre, not start (was ~45 ms early)
        out[name] = t
    return out


def clean_pattern(sp):
    """colline-style: car sits dark, only headlights + blinkers, every light hit lands on a sound."""
    b = 60 / sp["bpm"]; drop = sp["drop"]; T = sp["length"]; o = sp["outro"]
    hits = onsets(sp); kicks = [t for t in hits["kick"] if drop - 0.05 <= t < o]
    hats = [t for t in hits["hat"] if drop - 0.05 <= t < o and min([abs(t - k) for k in kicks] + [9]) > 0.06]
    tr = Track()
    both = lambda g, t0, t1, *k, **kw: (tr.on(g + "L", t0, t1, *k, **kw), tr.on(g + "R", t0, t1, *k, **kw))
    # 1. intro: rings flicker awake, then the car "talks" left/right on the beat, short blackout before the drop
    for t0, t1 in ((0.35, 0.40), (0.50, 0.54), (0.66, 0.71)): both("ring", t0, t1, 0.9, 0.01, 0.03)
    both("ring", 0.85, drop - 0.30, 1.0, 0.05, 0.05)
    grid = [drop - k * b for k in range(1, 40) if drop - k * b > 1.1][::-1]
    for i, t in enumerate(grid[:-1]):
        side = "LR"[i % 2]
        if t < drop - 4 * b: tr.on("blink" + side, t, t + b * 0.55, 1.0, 0.02, 0.07)
        else: tr.on("blink" + side, t, t + b * 0.25, 1.0, 0.01, 0.04); tr.on("blink" + side, t + b / 2, t + b * 0.75, 1.0, 0.01, 0.04)
    # 2. drop: headlights slam on, then every kick = headlight hit, every hat = blinker tick (alternating)
    tr.on("amb", drop, drop + 0.05, 0.35, 0.005, 0.40)
    both("ring", drop, o, 1.0, 0.005, 0.06)
    both("beam", drop, drop + 0.10, 1.5, 0.005, 0.30)
    for i, t in enumerate(kicks):
        if t < drop + 0.08: continue
        if i % 4 == 3: both("beam", t, t + 0.07, 1.4, 0.004, 0.16)
        else: tr.on("beam" + "LR"[i % 2], t, t + 0.07, 1.25, 0.004, 0.14)
    for i, t in enumerate(hats): tr.on("blink" + "LR"[i % 2], t, t + 0.05, 1.0, 0.004, 0.06)
    for k in sp.get("cuts", []):                                    # one-beat blackouts: everything off, slams back
        tr.on("kill", k, k + b * sp.get("cut_len", 1.0), 1.0, 0.0, 0.0)
    # 3. outro: hazards twice, then off one by one, ends dark so it loops
    both("ring", o, o + 0.25, 1.0, 0.0, 0.05)
    for k in range(2): both("blink", o + 0.30 + k * b, o + 0.30 + k * b + b * 0.5, 1.0, 0.02, 0.07)
    tr.on("ringL", o + 0.30 + 2 * b, o + 0.40 + 2 * b, 1.0, 0.0, 0.05)
    tr.on("ringR", o + 0.30 + 2.5 * b, o + 0.40 + 2.5 * b, 1.0, 0.0, 0.05)
    return tr


def zoom_at(t, sp):
    z = 1.0 + 0.05 * min(1.0, t / sp["length"])
    for h in [sp["drop"]] + ([sp["break"][1]] if "break" in sp else []):
        if t >= h: z += 0.025 * np.exp(-(t - h) / 0.18)
    return min(z, OVER)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec"); ap.add_argument("--sheet", action="store_true"); ap.add_argument("--still", type=float)
    a = ap.parse_args()
    sp = json.load(open(ROOT / a.spec if not Path(a.spec).is_absolute() else a.spec))
    sc = Scene(sp); tr = (clean_pattern if sp.get("pattern") == "clean" else police_pattern)(sp)
    if a.still is not None:
        sc.frame(tr.at(a.still), zoom_at(a.still, sp)).save(ROOT / "Work/renders" / f"{Path(a.spec).stem}_{a.still}.png"); return
    if a.sheet:
        ts = np.arange(0.0, sp["length"], 0.5)
        th = [sc.frame(tr.at(t), zoom_at(t, sp)).resize((216, 384)) for t in ts]
        cols = 10; rows = (len(th) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * 216, rows * 384))
        for i, im in enumerate(th): sheet.paste(im, ((i % cols) * 216, (i // cols) * 384))
        p = ROOT / "Work/renders" / f"{Path(a.spec).stem}_sheet.jpg"; sheet.save(p, quality=85); print(p); return
    music = ROOT / "Work/audio/music" / f"{sp['music']}.mp3"
    out = ROOT / sp["out_file"]; out.parent.mkdir(parents=True, exist_ok=True)
    T = sp["length"]; fade = sp.get("fade", 0.9)
    # Decode the music to a temp WAV first and check its length: reading the mp3 straight from
    # Google Drive during a long render once gave only 6.6s of a 15s track (audio cut out halfway).
    import tempfile
    wav = Path(tempfile.mkstemp(suffix=".wav")[1])
    subprocess.run([FFMPEG, "-y", "-v", "error", "-ss", str(sp["music_start"]), "-t", str(T), "-i", str(music),
                    "-af", f"volume=0.75,afade=t=out:st={T - fade}:d={fade},alimiter=limit=0.8:level=0",
                    "-ar", "48000", "-ac", "2", str(wav)], check=True)
    got = (wav.stat().st_size - 44) / (48000 * 2 * 2)
    if got < T - 0.05: sys.exit(f"music decoded to only {got:.2f}s of {T}s; try again")
    cmd = [FFMPEG, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{sp['out'][0]}x{sp['out'][1]}",
           "-r", str(FPS), "-i", "-", "-i", str(wav),
           "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k",
           "-t", str(T), "-movflags", "+faststart", str(out)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n = int(round(T * FPS))
    for i in range(n):
        t = i / FPS
        p.stdin.write(sc.frame(tr.at(t), zoom_at(t, sp), i).tobytes())
        if i % 60 == 0: print(f"{t:.1f}s", end=" ", flush=True)
    p.stdin.close(); p.wait(); wav.unlink(missing_ok=True); print("\n", out)
    import quality_gate  # rejects soft/low-bitrate/fill renders before they reach Review
    if not quality_gate.enforce(out):
        sys.exit(2)


if __name__ == "__main__":
    main()
