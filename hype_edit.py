#!/usr/bin/env python3
"""Beat-synced "car edit" style Short (the style of the big Instagram car edits).

Different from assemble.py (4 story beats + captions): here every cut lands on a
music beat, shots are short close crops, and cuts get punch-in / shake / spin /
flash hits. A moody color grade, little or no text, engine hits on the drop.

Usage:
  python3 hype_edit.py --title "370Z Night Run" --music 788628 --music-start 9 \\
      --shots "5701767@1:b=6:speed=0.6:z=1.0" "5701767@6:b=2:z=1.8:x=0.4:fx=flash+punch+shake" \\
              "aiaway@0:b=12:fx=punch" --grade moody
  python3 hype_edit.py --music 788628 --analyze --music-start 9   # print tempo, beats, drop

Shot spec  CLIP@START[:key=value...]  (clips are looked up like assemble.py, in Work/candidates/*/)
  b=N        shot length in music beats (default 2)
  speed=S    playback speed (0.5 = half-speed slow-mo, 1.5 = faster)
  z=Z        zoom: 1 fills the 9:16 frame, 1.8 is a much closer crop (needs 4K for sharpness)
  x=X, y=Y   where to crop (0..1; 0.5 = center)
  fx=a+b     cut effects at the start of the shot: punch (zoom-in hit), shake, spin, flash;
             upside = whole shot upside down; lightsoff = red lamps look switched off
  gain=G     brighten just this shot (1.5 = 50% brighter)
             (note: with fx=upside or flip=1 the x crop is measured on the MIRRORED frame: use 1-x)
  smooth=1   make in-between frames (for slow-mo of 24/30fps clips)
  flip=1     mirror the shot (handy to make two shots of one clip feel different)

Output: $REVIEW_DIR/<Title>.mp4 and $WORK_DIR/renders/<name>.json
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

import config
from assemble import find_clip, pick_sound, pick_sounds, clean_text, review_sheet

W, H, FPS = 1080, 1920, 60
TARGET_LUFS = -11
FFMPEG = config.get("FFMPEG_PATH")
FFPROBE = config.get("FFPROBE_PATH")
WORK = Path(config.get("WORK_DIR"))
GRADES = {
    # crushed blacks, teal shadows, warm highlights, muted greens, vignette
    "moody": ("eq=contrast=1.22:brightness=-0.05:saturation=0.82:gamma=0.92,"
              "colorbalance=rs=-0.07:gs=-0.02:bs=0.08:rh=0.05:bh=-0.04,"
              "hue=s=1:H=0,vignette=PI/4.5,unsharp=5:5:0.5"),
    "night": ("curves=all='0/0 0.35/0.18 0.7/0.42 1/0.62',"
              "colorbalance=rs=-0.1:gs=-0.03:bs=0.14:rm=-0.04:bm=0.1:rh=-0.06:bh=0.06,"
              "eq=saturation=0.85:contrast=1.1,vignette=PI/4,unsharp=5:5:0.5"),
    "golden": ("eq=contrast=1.15:saturation=1.1:brightness=-0.02,"
               "colorbalance=rs=-0.05:bs=0.06:rh=0.1:gh=0.03:bh=-0.08,vignette=PI/5,unsharp=5:5:0.5"),
    # villain look: black & white built from the blue channel, only true reds keep colour and glow
    "redeye": ("format=gbrp,split[ra][rb];[ra]colorchannelmixer=rr=0:rb=1:gg=0:gb=1:bb=1[rg];"
               "[rb]colorchannelmixer=rr=2:rg=-2:rb=1:gr=0:gg=0:gb=1:br=0:bg=0:bb=1[rr];"
               "[rg][rr]blend=all_mode=lighten,"
               "curves=all='0/0 0.12/0.05 0.5/0.42 1/0.92',split[ga][gb];[gb]gblur=sigma=28[gc];"
               "[ga][gc]blend=all_mode=screen:all_opacity=0.55,vignette=PI/4.2,unsharp=5:5:0.6,format=yuv420p"),
    # cold storm: steel-blue shadows, dimmed sky, deep blacks, reds kept strong
    "storm": ("curves=all='0/0 0.1/0.1 0.25/0.29 0.5/0.56 0.85/0.8 1/0.9',colorbalance=rs=-0.05:bs=0.07:rm=-0.03:bm=0.04:rh=-0.04:bh=0.03,"
              "eq=contrast=1.08:saturation=1.2,vignette=PI/5.5,unsharp=5:5:0.4"),
    "none": "null",
}


def probe(path):
    out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height:format=duration", "-of", "default=nw=1:nk=1", str(path)],
                         capture_output=True, text=True).stdout.split()
    return int(out[0]), int(out[1]), float(out[2])


def decode_audio(path, start, length, sr=22050):
    raw = subprocess.run([FFMPEG, "-v", "error", "-ss", str(start), "-t", str(length), "-i", str(path),
                          "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.float32), sr


def analyze(path, start, length=40.0):
    """Tempo, beat times and the drop (biggest loudness jump), relative to `start`."""
    x, sr = decode_audio(path, start, length)
    hop, n_fft = 512, 2048
    n = max(0, (len(x) - n_fft) // hop)
    win = np.hanning(n_fft).astype(np.float32)
    frames = np.lib.stride_tricks.as_strided(x, (n, n_fft), (x.strides[0] * hop, x.strides[0]))
    spec = np.log1p(np.abs(np.fft.rfft(frames * win, axis=1)))
    flux = np.maximum(0, np.diff(spec, axis=0)).sum(axis=1)
    flux = (flux - flux.mean()) / (flux.std() + 1e-9)
    fps = sr / hop
    ac = np.correlate(flux, flux, "full")[len(flux) - 1:]
    lo, hi = int(fps * 60 / 180), int(fps * 60 / 85)       # 85-180 bpm
    period = lo + int(np.argmax(ac[lo:hi]))
    offsets = [flux[o::period].sum() for o in range(period)]
    phase = int(np.argmax(offsets))
    beats = np.arange(phase, len(flux), period) / fps
    # drop = biggest jump in 0.5s loudness
    seg = int(sr * 0.5)
    rms = np.array([np.sqrt(np.mean(x[i:i + seg] ** 2) + 1e-12) for i in range(0, len(x) - seg, seg)])
    db = 20 * np.log10(rms)
    jump = np.diff(db)
    drop = (int(np.argmax(jump)) + 1) * 0.5 if len(jump) else 0.0
    return 60 * fps / period, beats, drop


def fit_bpm(path, drop_at, bpm, length=16.0):
    """Sharpen a rough tempo: the beat grid that starts exactly on the drop and best fits the hits."""
    x, sr = decode_audio(path, drop_at, length)
    hop, n_fft = 128, 1024
    n = (len(x) - n_fft) // hop
    frames = np.stack([x[i * hop:i * hop + n_fft] for i in range(n)]) * np.hanning(n_fft)
    flux = np.maximum(0, np.diff(np.log1p(np.abs(np.fft.rfft(frames, axis=1))), axis=0)).sum(axis=1)
    flux = np.convolve(flux, np.hanning(9), "same")
    fps = sr / hop

    def score(b):
        idx = (np.arange(1, int(length * b / 60) - 1) * 60 / b * fps).astype(int)
        return flux[idx[idx < len(flux)]].mean()
    return float(max(np.arange(round(bpm) - 5, round(bpm) + 6)  # produced beats use whole-number tempos
                     , key=score))


def shot_filter(i, s, dur, src_w, src_h):
    """Video chain for one shot: retime, cover-scale with margin, cut effects, crop to 9:16."""
    fx = set(filter(None, s.get("fx", "").split("+")))
    z = float(s.get("z", 1.0))
    margin = 1.10 if fx & {"shake", "spin"} else 1.04
    k = max(W / src_w, H / src_h) * z * margin
    sw, sh = int(src_w * k) // 2 * 2, int(src_h * k) // 2 * 2
    speed = float(s.get("speed", 1.0))
    x, y = float(s.get("x", 0.5)), float(s.get("y", 0.5))
    chain = [f"setpts=(PTS-STARTPTS)/{speed}"]
    if s.get("smooth"):    # real in-between frames for slow-mo of 24fps clips (no stutter)
        chain.append(f"minterpolate=fps={FPS}:mi_mode=mci:mc_mode=aobmc:vsbmc=1")
    if "lightsoff" in fx:  # red/orange lamps go dark (picture rebuilt from the blue channel)
        chain.append("format=gbrp,colorchannelmixer=rr=0:rb=1:gg=0:gb=1:bb=1,format=yuv420p")
    if s.get("gain"):      # brighten/darken just this shot
        chain.append(f"format=gbrp,colorlevels=rimax={1/float(s['gain']):.3f}:gimax={1/float(s['gain']):.3f}:"
                     f"bimax={1/float(s['gain']):.3f},format=yuv420p")
    chain += [f"fps={FPS}", f"scale={sw}:{sh}:flags=lanczos"]
    if s.get("flip"):
        chain.append("hflip")
    if "upside" in fx:     # whole shot upside down (camera-roll look from top car edits)
        chain.append("hflip,vflip")
    if "spin" in fx:       # quick roll that settles
        sign = -1 if i % 2 else 1
        chain.append(f"rotate=a='{sign}*0.14*pow(max(0,1-t/0.3),2)':c=black:ow=iw:oh=ih")
    # fixed-size window (frame + margin) around the framing point, then zoompan does
    # punch-in + shake inside it at a constant output size (no frame-size changes)
    cw, ch = int(W * margin) // 2 * 2, int(H * margin) // 2 * 2
    chain.append(f"crop={cw}:{ch}:{int((sw - cw) * x)}:{int((sh - ch) * y)}")
    T = f"(on/{FPS})"
    zoom = f"{margin}*(1+0.22*pow(max(0,1-{T}/0.22),2))" if "punch" in fx else f"{margin}"
    sx = f"28*sin({T}*83)*max(0,1-{T}/0.35)" if "shake" in fx else "0"
    sy = f"18*cos({T}*71)*max(0,1-{T}/0.35)" if "shake" in fx else "0"
    chain.append(f"zoompan=z='{zoom}':x='max(0,min(iw-iw/zoom,(iw-iw/zoom)/2+{sx}))'"
                 f":y='max(0,min(ih-ih/zoom,(ih-ih/zoom)/2+{sy}))':d=1:s={W}x{H}:fps={FPS}")
    if "flash" in fx:
        chain.append("fade=t=in:st=0:d=0.14:color=white")
    chain += [f"trim=duration={dur:.4f}", "setpts=PTS-STARTPTS", "setsar=1", "format=yuv420p"]
    return ",".join(chain)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--title")
    ap.add_argument("--shots", nargs="+")
    ap.add_argument("--music", required=True, help="library music id")
    ap.add_argument("--music-start", type=float, default=0.0)
    ap.add_argument("--analyze", action="store_true", help="print tempo/beats/drop and exit")
    ap.add_argument("--grade", default="moody", choices=sorted(GRADES))
    ap.add_argument("--hook", help="optional one-line text over the first shot only")
    ap.add_argument("--sfx", help="engine sfx ids for the drop + final shot (comma list)")
    ap.add_argument("--sfx-vol", type=float, default=0.9)
    ap.add_argument("--music-vol", type=float, default=0.9)
    ap.add_argument("--fade-out", type=float, default=1.2)
    ap.add_argument("--muffle-intro", action="store_true",
                    help="music sounds muffled (through-a-wall) until the first cut, then hits full: a built-in drop")
    ap.add_argument("--drop-at", type=float,
                    help="exact second in the track where the drop hits; the FIRST CUT is locked to it "
                         "(sets --music-start by itself)")
    ap.add_argument("--fx-track", help="ready-made sound-effects wav mixed over the music (see fx_mix.py); use with --sfx none")
    ap.add_argument("--bpm", type=float, help="force the tempo instead of detecting it")
    args = ap.parse_args()

    lib_path = WORK / "audio" / "library.json"
    library = json.loads(lib_path.read_text())
    music = pick_sound(library, "music", args.music)
    music_path = WORK / "audio" / music["file"]
    bpm, beats, drop = analyze(music_path, args.music_start)
    if args.analyze:
        print(f"tempo ~{bpm:.1f} bpm, beat every {60 / bpm:.3f}s")
        print("beats:", " ".join(f"{b:.2f}" for b in beats[:40]))
        print(f"drop at ~{drop:.1f}s after --music-start")
        return
    if not (args.title and args.shots):
        ap.error("--title and --shots are needed to render")

    # cut times from the beat grid
    shots, t_beat = [], 0
    for spec in args.shots:
        head, *opts = spec.split(":")
        s = dict(o.split("=", 1) for o in opts)
        cid, _, st = head.partition("@")
        s["id"], s["start"] = cid, float(st or 0)
        s["b"] = int(s.get("b", 2))
        s["path"] = str(find_clip(cid))
        shots.append(s)
    first = beats[0] if len(beats) else 0.0
    if args.drop_at is not None:
        bpm = args.bpm or fit_bpm(music_path, args.drop_at, analyze(music_path, args.drop_at, 20)[0])
        first = 0.0
        args.music_start = round(args.drop_at - shots[0]["b"] * 60 / bpm, 3)
        if args.music_start < 0:
            ap.error("first shot is longer than the music before --drop-at")
        drop = args.drop_at - args.music_start
    elif args.bpm:
        bpm = args.bpm
    period = 60 / bpm
    times, n = [0.0], 0
    for s in shots:
        n += s["b"]
        times.append(first + n * period)
    times[-1] = max(times[-1], times[-2] + 0.5)
    total = times[-1]

    inputs, parts, labels, meta = [], [], [], []
    for i, s in enumerate(shots):
        dur = times[i + 1] - times[i]
        sw, sh, avail = probe(s["path"])
        need = dur * float(s.get("speed", 1.0)) + 0.15
        st = s["start"]
        if st + need > avail:
            st = max(0.0, avail - need)
            print(f"  shot {i + 1}: {s['id']} too short from {s['start']}s, using {st:.2f}s")
        inputs += ["-ss", f"{st:.3f}", "-t", f"{need:.3f}", "-i", s["path"]]
        parts.append(f"[{i}:v]{shot_filter(i, s, dur, sw, sh)}[v{i}]")
        labels.append(f"[v{i}]")
        meta.append({**{k: v for k, v in s.items() if k != "path"}, "path": s["path"],
                     "from": round(st, 2), "len": round(dur, 3), "at": round(times[i], 3)})

    vchain = f"{''.join(labels)}concat=n={len(shots)}:v=1:a=0,{GRADES[args.grade]}"
    if args.hook:
        font = config.get("FONT_PATH")
        txt = clean_text(args.hook).replace("'", "").replace(":", "\\:")
        vchain += (f",drawtext=fontfile='{font}':text='{txt}':fontsize=64:fontcolor=white:"
                   f"borderw=4:bordercolor=black@0.8:x=(w-tw)/2:y=h*0.16:"
                   f"enable='lt(t,{times[1]:.3f})'")
    vchain += f",trim=duration={total:.3f},setpts=PTS-STARTPTS[vout]"
    parts.append(vchain)

    # audio: music from music-start; engine hits on the first big cut after the drop and on the last shot
    mi = len(shots)
    inputs += ["-ss", f"{args.music_start}", "-t", f"{total + 0.5:.3f}", "-i", str(music_path)]
    drop_cut = min(times[1:-1] or [0], key=lambda t: abs(t - drop)) if len(times) > 2 else 0
    hit_times = sorted({round(drop_cut, 3), round(times[-2], 3)})
    sfx = ([] if args.sfx == "none" else pick_sounds(library, "sfx", args.sfx, len(hit_times)))
    muffle = ""
    if args.muffle_intro:
        t1 = times[1]
        muffle = (f",lowpass=f=320:enable='lt(t,{t1:.3f})',lowpass=f=320:enable='lt(t,{t1:.3f})'"
                  f",volume=0.55:enable='lt(t,{t1:.3f})'")
        drop_cut = t1
        hit_times = sorted({round(t1, 3), round(times[-2], 3)})
        sfx = ([] if args.sfx == "none" else pick_sounds(library, "sfx", args.sfx, len(hit_times)))
    amix = [f"[{mi}:a]aformat=sample_rates=48000:channel_layouts=stereo,volume={args.music_vol}{muffle},atrim=0:{total:.3f}[m]"]
    alabels = ["[m]"]
    for j, (ht, sd) in enumerate(zip(hit_times, sfx)):
        k = mi + 1 + j
        inputs += ["-i", str(WORK / "audio" / sd["file"])]
        length = min(4.0, total - ht)
        dl = int(max(0, ht - 0.12) * 1000)
        amix.append(f"[{k}:a]aformat=sample_rates=48000:channel_layouts=stereo,atrim=0:{length:.3f},asetpts=PTS-STARTPTS,afade=t=in:d=0.05,"
                    f"afade=t=out:st={max(0.1, length - 0.6):.3f}:d=0.6,volume={args.sfx_vol},"
                    f"adelay={dl}|{dl}[s{j}]")
        alabels.append(f"[s{j}]")
    if args.fx_track:
        inputs += ["-i", args.fx_track]
        amix.append(f"[{mi + 1 + len(sfx)}:a]aformat=sample_rates=48000:channel_layouts=stereo,atrim=0:{total:.3f}[fxt]")
        alabels.append("[fxt]")
    amix.append(f"{''.join(alabels)}amix=inputs={len(alabels)}:normalize=0,"
                f"afade=t=out:st={total - args.fade_out:.3f}:d={args.fade_out},"
                f"loudnorm=I={TARGET_LUFS}:TP=-1.0:LRA=9,aformat=sample_rates=48000:channel_layouts=stereo[aout]")
    parts += amix

    name = re.sub(r"[^A-Za-z0-9]+", "_", args.title).strip("_")
    review = Path(config.get("REVIEW_DIR"))
    review.mkdir(parents=True, exist_ok=True)
    out = review / f"{name}.mp4"
    renders = WORK / "renders"
    renders.mkdir(parents=True, exist_ok=True)
    fg = renders / f"{name}_filter.txt"
    fg.write_text(";\n".join(parts))
    cmd = [FFMPEG, "-y", "-v", "error", *inputs, "-filter_complex_script", str(fg),
           "-map", "[vout]", "-map", "[aout]", "-r", str(FPS), "-c:v", "libx264", "-preset", "medium",
           "-crf", "17", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
           "-t", f"{total:.3f}", str(out)]
    print(f"Rendering {len(shots)} shots, {total:.1f}s, {bpm:.0f} bpm, drop at {drop:.1f}s…")
    subprocess.run(cmd, check=True)

    for s in library["sounds"]:
        if s["id"] in [music["id"]] + [x["id"] for x in sfx] and name not in s["used_in"]:
            s["used_in"].append(name)
    lib_path.write_text(json.dumps(library, indent=2))
    (renders / f"{name}.json").write_text(json.dumps(
        {"title": args.title, "style": "hype_edit", "grade": args.grade, "bpm": round(bpm, 1),
         "music": music["id"], "music_start": args.music_start, "sfx": [x["id"] for x in sfx],
         "hook": args.hook, "shots": meta, "total": round(total, 2)}, indent=2))
    review_sheet(out, renders / f"{name}_review.jpg", total)
    print(f"Done: {out}\nReview sheet: {renders / f'{name}_review.jpg'}")
    import quality_gate  # rejects soft/low-bitrate/fill renders before they reach Review
    if not quality_gate.enforce(out):
        sys.exit(2)


if __name__ == "__main__":
    main()
