#!/usr/bin/env python3
"""Speed-ramp engine for REAL footage (the After Effects time-remap look of umutcancelikis).

  python3 ramp.py spec.json            # renders every shot to Work/candidates/<folder>/<name>.mp4 (1080x1920, 60fps)
  python3 ramp.py spec.json --only 2   # one shot

Then cut them to music with hype_edit.py (each shot clip starts at 0, same beat counts).
Spec: {"folder":"wrx-ramps","bpm":137,"shots":[{"name":"r01","clip":"16685629","from":0,"to":5,"b":6,
  "curve":"linear|hill|s|surge:N", "x":[[srcsec,0..1],..] (car centre, follows the car), "y":0.5, "z":[start,end],
  "roll":[[u,deg],..] (u = 0..1 through the shot), "reverse":false, "gain":1.0,
  "dark":[[u,0..1],..] (1 = garage lights out, only the car's lamps glow), "thr":0.6 (how bright counts as a lamp), "amb":0.2 (how much bodywork still shows), "warm":true (rear lamps only, no plate), "hue":14 (red paint -> orange),
  "track":"file.json" (car box per 0.5s, needed for dark)}]}   Vertical clips work too.
Curves:  hill = rush in, stall, rush BACKWARD out.  surge:N = N jumps, one per beat.  s = fast-slow-fast.
"""
import argparse, json, os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter
import config
from assemble import find_clip

W, H, FPS, IFPS, SW, SH = 1080, 1920, 60, 60, 3200, 1800
FF = config.get("FFMPEG_PATH")
WORK = Path(config.get("WORK_DIR"))


def curve(kind, u):
    if kind == "hill":
        return 1 - abs(2 * u - 1) ** 2.7
    g = lambda w: .16 * w + .84 * (.5 + .5 * (2 * w - 1) ** 3)
    if kind == "s":
        return g(u)
    if kind.startswith("surge"):
        n = int(kind.split(":")[1])
        k = min(int(u * n), n - 1)
        return (k + g(u * n - k)) / n
    return u


def load(clip, a, b, smooth=True):
    """Segment as a list of small-memory YUV frames at IFPS (in-between frames are motion-interpolated)."""
    vf = f"scale=1600:900:flags=area" if SW == 1600 else f"scale={SW}:{SH}:flags=lanczos"
    if smooth:
        vf += f",minterpolate=fps={IFPS}:mi_mode=mci:mc_mode=aobmc:me=epzs:search_param=32"
    else:
        vf += f",fps={IFPS}"
    n = SW * SH * 3 // 2
    fd, tmp = tempfile.mkstemp(suffix=".yuv", prefix="ramp_")      # frames go to a temp file on disk, not into RAM,
    os.close(fd)                                                    # so many shots can render side by side
    subprocess.run([FF, "-y", "-v", "error", "-ss", f"{a:.3f}", "-t", f"{b - a + .15:.3f}", "-i", str(clip), "-vf", vf,
                    "-pix_fmt", "yuv420p", "-f", "rawvideo", tmp], check=True)
    k = os.path.getsize(tmp) // n
    return np.memmap(tmp, np.uint8, "r", shape=(k, n)), tmp


def planes(f):
    y = Image.fromarray(f[:SW * SH].reshape(SH, SW))
    q = SW * SH // 4
    return y, Image.fromarray(f[SW * SH:SW * SH + q].reshape(SH // 2, SW // 2)), Image.fromarray(f[SW * SH + q:].reshape(SH // 2, SW // 2))


def lights_out(f, lvl, box, thr, amb, warm=False):
    """Switch the room off: keep only bright lamps inside the car box, with a soft bloom and a hint of bodywork."""
    n, q = SW * SH, SW * SH // 4
    y = (f[:n].reshape(SH, SW).astype(np.float32) - 16) / 219
    u, v = (f[n + k * q:n + (k + 1) * q].reshape(SH // 2, SW // 2).astype(np.float32) - 128 for k in (0, 1))
    x0, x1, y0, y1 = box
    xx, yy = np.linspace(0, 1, SW, dtype=np.float32)[None], np.linspace(0, 1, SH, dtype=np.float32)[:, None]
    ss = lambda a: np.clip(a, 0, 1) ** 2 * (3 - 2 * np.clip(a, 0, 1))
    px, py = (x1 - x0) * .06 + .01, (y1 - y0) * .10 + .005
    m = ss((xx - x0 + px) / px) * ss((x1 + px - xx) / px) * ss((yy - y0 - (y1 - y0) * .25) / py) * ss((y1 + py - yy) / py)
    lamp = ss((y - thr) / .22) * m
    if warm:                                          # rear shots: only red/orange lamps, not the white number plate
        lamp = lamp * np.clip((np.repeat(np.repeat(v, 2, 0), 2, 1) - 8) / 14, 0, 1)
    small = Image.fromarray((np.clip(lamp, 0, 1) * 255).astype(np.uint8)).resize((SW // 8, SH // 8), Image.BOX)
    b1 = np.asarray(small.filter(ImageFilter.GaussianBlur(SH / 8 * .012)).resize((SW, SH), Image.BILINEAR), np.float32) / 255
    b2 = np.asarray(small.filter(ImageFilter.GaussianBlur(SH / 8 * .05)).resize((SW, SH), Image.BILINEAR), np.float32) / 255
    body = Image.fromarray((np.clip((v[::4, ::4] - 4) / 12, 0, 1) * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(SH * .0003))
    body = np.asarray(body.resize((SW, SH), Image.BILINEAR), np.float32) / 255     # only coloured paint keeps a hint of light, not the floor (low-res mask: fast)
    g = np.clip(lamp + b1 * 1.5 + b2 * 2.6 + amb * m * body, 0, 1)
    g = 1 + (g - 1) * lvl
    gc = g[::2, ::2]
    return np.concatenate([np.clip(16 + 219 * (y * g + b2 * .10 * lvl) + .5, 0, 255).astype(np.uint8).ravel()] +
                          [np.clip(128 + c * gc + .5, 0, 255).astype(np.uint8).ravel() for c in (u, v)])


def view(f, cx, cy, z, deg):
    s = H / SH * z                                    # source px -> output px
    th = np.radians(deg)
    need = (H * abs(np.cos(th)) + W * abs(np.sin(th))) / SH        # never show past top/bottom
    needw = (W * abs(np.cos(th)) + H * abs(np.sin(th))) / SW        # nor past the sides (vertical clips)
    s = max(s, need * 1.002, needw * 1.002)
    ch = (H * abs(np.cos(th)) + W * abs(np.sin(th))) / 2 / s / SH
    cw = (W * abs(np.cos(th)) + H * abs(np.sin(th))) / 2 / s / SW
    cy = min(max(cy, ch), 1 - ch) if ch < .5 else .5
    cx = min(max(cx, cw), 1 - cw) if cw < .5 else .5
    X, Y, c, n = cx * SW, cy * SH, np.cos(th) / s, np.sin(th) / s
    out = []
    for k, im in enumerate(planes(f)):
        d = 1 if k == 0 else 2
        w, h = W // d, H // d
        out.append(np.asarray(im.transform((w, h), Image.AFFINE, (c, -n, X / d - c * w / 2 + n * h / 2, n, c, Y / d - n * w / 2 - c * h / 2),
                                           Image.BICUBIC), np.float32))
    return out


def main():
    global SW, SH
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spec"); ap.add_argument("--only", nargs="*")
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2), help="shots rendered at the same time (default: cores - 2)")
    args = ap.parse_args()
    if args.jobs > 1:                                   # one process per shot, longest shots first
        shots = [x for x in json.loads(Path(args.spec).read_text())["shots"] if not args.only or x["name"] in args.only]
        if len(shots) > 1:
            shots.sort(key=lambda x: -(x["b"] * (1 + x["to"] - x["from"])))
            run = lambda x: subprocess.run([sys.executable, __file__, args.spec, "--jobs", "1", "--only", x["name"]]).returncode
            with ThreadPoolExecutor(args.jobs) as ex:
                bad = [x["name"] for x, rc in zip(shots, ex.map(run, shots)) if rc]
            sys.exit(f"failed: {bad}" if bad else 0)
    S = json.loads(Path(args.spec).read_text())
    out_dir = WORK / "candidates" / S["folder"]
    out_dir.mkdir(parents=True, exist_ok=True)
    for s in S["shots"]:
        if args.only and s["name"] not in args.only:
            continue
        a, b = s["from"], s["to"]
        wh = subprocess.run([config.get("FFPROBE_PATH"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                             "-of", "csv=p=0", str(find_clip(s["clip"]))], capture_output=True, text=True).stdout.strip().split(",")[:2]
        SW, SH = (3200, 1800) if int(wh[0]) > int(wh[1]) else (1440, 2560)
        F, tmp = load(find_clip(s["clip"]), a, b, s.get("smooth", True))
        dark, cache = s.get("dark"), {}
        if dark:
            tr = [r for r in json.loads(Path(s.get("track", S.get("track"))).read_text())[s["clip"]] if r[1] is not None]
        dur = s["b"] * 60 / S["bpm"] + .12            # a few spare frames for the cutter
        N, real = int(round(dur * FPS)), s["b"] * 60 / S["bpm"]
        x, z = s.get("x", [[0, .5]]), s.get("z", [1, 1])
        roll = s.get("roll", [[0, 0]])
        p = subprocess.Popen([FF, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                              "-c:v", "libx264", "-crf", "12", "-preset", "fast", "-pix_fmt", "yuv420p", str(out_dir / f"{s['name']}.mp4")],
                             stdin=subprocess.PIPE)

        def state(t):
            u = min(max(t / real, 0), 1)
            v = curve(s.get("curve", "linear"), u)
            v = 1 - v if s.get("reverse") else v
            src = a + v * (b - a)
            deg = float(np.interp(u, [q[0] for q in roll], [q[1] for q in roll]))
            return src, float(np.interp(src, [q[0] for q in x], [q[1] for q in x])), z[0] + (z[1] - z[0]) * u, deg
        for i in range(N):
            t = i / FPS
            q0, q1 = state(t), state(t + .7 / FPS)    # shutter open 70% of the frame
            n = int(min(9, max(1, round(abs(q1[0] - q0[0]) * IFPS * 1.5), abs(q1[3] - q0[3]) * 2.5, abs(q1[1] - q0[1]) * SW / 6)))
            acc = None
            for k in range(n):
                q = [m + (o - m) * k / n for m, o in zip(q0, q1)]
                fi = min(len(F) - 1, max(0, int(round((q[0] - a) * IFPS))))
                fr = F[fi]
                if dark:
                    lv = round(float(np.interp(t / real, [d[0] for d in dark], [d[1] for d in dark])), 2)
                    if lv > 0:
                        if (fi, lv) not in cache:
                            if len(cache) > 12:
                                cache.pop(next(iter(cache)))
                            box = [float(np.interp(q[0], [r[0] for r in tr], [r[j] for r in tr])) for j in (1, 2, 3, 4)]
                            cache[fi, lv] = lights_out(fr, lv, box, s.get("thr", .6), s.get("amb", .2), s.get("warm", False))
                        fr = cache[fi, lv]
                pl = view(fr, q[1], s.get("y", .5), q[2], q[3])
                acc = pl if acc is None else [m + o for m, o in zip(acc, pl)]
            g = s.get("gain", 1)
            acc = [m / n for m in acc]
            if s.get("hue"):                              # turn red paint towards orange (degrees), leaves greys and blues alone
                u, v = acc[1] - 128, acc[2] - 128
                th = np.radians(s["hue"]) * np.clip((v - 3) / 15, 0, 1)
                acc[1], acc[2] = 128 + u * np.cos(th) - v * np.sin(th), 128 + u * np.sin(th) + v * np.cos(th)
            if g != 1:
                acc[0] = 16 + 219 * np.clip((acc[0] - 16) / 219, 0, 1) ** (1 / g)   # lifts the car, keeps the sky
            p.stdin.write(b"".join(np.clip(m + .5, 0, 255).astype(np.uint8).tobytes() for m in acc))
        p.stdin.close(); p.wait()
        print(s["name"], len(F), "src frames ->", N, flush=True)
        del F, cache
        os.remove(tmp)


if __name__ == "__main__":
    main()
