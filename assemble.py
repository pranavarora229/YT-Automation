#!/usr/bin/env python3
"""Step 3 — cut a 1080x1920 60fps Short (16.0s by spec) from stock clips + library audio.

Beats (per spec):
  0.0–4.0   Hook              slow-mo 1.33x
  4.0–7.5   Tease / contrast  slow-mo 1.33x
  7.5–12.0  Throttle shift    1.0x   (engine SFX hits here)
  12.0–16.0 Climax / CTA      1.0x   rollout
  Extra beats (5th, 6th…) extend the video past 16s: each runs at 1.0x for
  --extra-len seconds (or its own ":d=<sec>"), slowed with ":s=<factor>"
  (s=2 plays half speed — tames sped-up/hyperlapse footage).

Usage:
  python3 assemble.py --title "Sunset Drift Night" \\
      --beats 35078240@2 39371053@4 35078242@0 39371053@18 \\
      --text "WHEN THE SUN GOES DOWN|THE STREETS WAKE UP|FULL SEND|FOLLOW FOR DAILY HEAT"

  --beats   4+ entries "<clip_id>@<start seconds>[:z=<zoom>][:x=<pan>][:d=<sec>][:s=<slow>][:smooth=1]"
            start is optional ("35078240"). Clips are looked up in $WORK_DIR/candidates/*/.
            Framing (for landscape clips):
              default   fill the 9:16 frame, center crop
              x=0..1    where to crop horizontally (0 = left edge, 1 = right edge)
              z=<n>     scale to n x frame width instead; anything that doesn't fill
                        the frame is padded black. z=1 shows the full width (a wide
                        side profile), z=1.6 is a closer crop. Best on dark/night clips.
            smooth=1  motion-interpolate to 60fps (for slowed low-fps clips; slower render)
  --music / --sfx   library ids (sfx: comma list allowed); default = least-used.
  --look night   "day for night" color look (dark, cool) for daytime clips
  --no-slowmo    every beat at real speed (the spec slows the first two beats 1.33x)
  --engine  single       one engine hit at the throttle cut (spec default; move it with --sfx-at)
            interlaced   engine hits on every cut, music ducks under each one

Output: $REVIEW_DIR/<Title_With_Underscores>.mp4
        $WORK_DIR/renders/<name>_review.jpg  (1 frame per 2s, for checking grade/text/cuts)
        $WORK_DIR/renders/<name>.json        (exact plan used, to re-render)
"""
import argparse
import array
import json
import math
import random
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import config

W, H, FPS, TOTAL = 1080, 1920, 60, 16.0  # TOTAL = spec length with the 4 base beats
# (start, end, slow-mo factor) — factor 1.33 = plays 1.33x slower
BEATS = [(0.0, 4.0, 1.33), (4.0, 7.5, 1.33), (7.5, 12.0, 1.0), (12.0, 16.0, 1.0)]
GRADE = "eq=contrast=1.14:brightness=-0.03:saturation=1.12,unsharp=3:3:0.6:3:3:0.6,setsar=1"
# --look night: "day for night" — pulls highlights/sky down, cools the image,
# keeps some red so cars still pop. Runs before the spec grade above.
LOOKS = {
    "night": ("curves=all='0/0 0.35/0.2 0.7/0.44 1/0.6',"
              "colorbalance=rs=-0.1:gs=-0.03:bs=0.14:rm=-0.04:bm=0.1:rh=-0.06:bh=0.06,"
              "eq=saturation=0.85,vignette=PI/5"),
}
FONT_SIZE, TEXT_Y, LINE_GAP = 58, 250, 74
MAX_CHARS = 28  # ~33px per caps char at size 58 -> fits inside 1080 with margin
SFX_LEAD = 0.25  # engine starts just before the throttle cut so the cut lands on it
MUSIC_VOL, SFX_VOL = 0.85, 1.0
TARGET_LUFS = -11  # every video lands at the same punchy loudness (video 1 was -10)
# --engine interlaced: (start, length, volume) of each engine hit, one per cut.
# The throttle hit (3rd) is the loudest and longest.
HITS = [(0.0, 3.8, 0.75), (4.0 - SFX_LEAD, 3.6, 0.8), (7.5 - SFX_LEAD, 4.6, 1.0), (12.0 - SFX_LEAD, 4.25, 0.85)]
EXTRA_HIT_VOL = 0.95  # hit on each extra beat's cut


def timeline(extras, no_slowmo=False, base_d=None):
    """(start, end, slow) per beat: the 4 spec beats, then the extras [(length, slow)].
    no_slowmo plays the spec beats at real speed too. base_d optionally overrides the
    length of each spec beat (":d=" on beats 1-4, e.g. to land a match cut)."""
    beats, t = [], 0.0
    for i, (a, b, slow) in enumerate(BEATS):
        d = (base_d or [None] * 4)[i] or (b - a)
        beats.append((round(t, 3), round(t + d, 3), 1.0 if no_slowmo else slow))
        t += d
    for d, slow in extras:
        beats.append((beats[-1][1], round(beats[-1][1] + d, 3), slow))
    return beats


def hit_plan(tl):
    """Engine hits for --engine interlaced: the base 4 plus one per extra beat."""
    hits = []
    for i, ((start, end, _), (_, length, vol)) in enumerate(zip(tl, HITS)):
        base_len = BEATS[i][1] - BEATS[i][0]
        lead = 0.0 if i == 0 else SFX_LEAD
        hits.append((start - lead, round(length - base_len + (end - start), 3), vol))
    for start, end, _ in tl[len(BEATS):]:
        hits.append((start - SFX_LEAD, min(4.5, end - start + SFX_LEAD), EXTRA_HIT_VOL))
    return hits

FFMPEG = config.get("FFMPEG_PATH")
FFPROBE = config.get("FFPROBE_PATH")
WORK = Path(config.get("WORK_DIR"))


def probe_duration(path):
    out = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return float(out.stdout.strip())


def find_clip(clip_id):
    hits = list((WORK / "candidates").glob(f"*/{clip_id}.mp4"))
    if not hits:
        sys.exit(f"Clip {clip_id} not found under {WORK / 'candidates'} — run pexels_fetch.py first")
    return hits[0]


def loudest_window(path, length=TOTAL):
    """Start time of the most energetic `length`s of a track, so we skip quiet intros."""
    raw = subprocess.run([FFMPEG, "-v", "error", "-i", str(path), "-ac", "1", "-ar", "8000",
                          "-f", "s16le", "-"], capture_output=True).stdout
    pcm = array.array("h", raw)
    per_sec = [sum(abs(x) for x in pcm[i:i + 8000]) for i in range(0, len(pcm), 8000)]
    n = max(1, int(length))
    if len(per_sec) <= n:
        return 0.0
    # Only look in the first 2/3 so the bed doesn't land on an outro
    limit = max(1, int(len(per_sec) * 2 / 3) - n + 1) if length >= 8 else len(per_sec) - n + 1
    sums = [sum(per_sec[s:s + n]) for s in range(limit)]
    return float(sums.index(max(sums)))


def pick_sound(library, kind, wanted):
    pool = [s for s in library["sounds"] if s["kind"] == kind]
    if wanted:
        match = [s for s in pool if s["id"] == int(wanted)]
        if not match:
            sys.exit(f"{kind} id {wanted} not in library")
        return match[0]
    if not pool:
        sys.exit(f"No {kind} in library — run freesound_fetch.py first")
    fewest = min(len(s["used_in"]) for s in pool)
    return random.choice([s for s in pool if len(s["used_in"]) == fewest])


def pick_sounds(library, kind, wanted, count):
    """`count` distinct sounds: the ids in `wanted` (comma list) first, then least-used."""
    chosen = [pick_sound(library, kind, w) for w in (wanted.split(",") if wanted else [])]
    pool = sorted((s for s in library["sounds"] if s["kind"] == kind and s not in chosen),
                  key=lambda s: (len(s["used_in"]), random.random()))
    chosen += pool[:max(0, count - len(chosen))]
    if not chosen:
        sys.exit(f"No {kind} in library — run freesound_fetch.py first")
    return chosen[:count] if len(chosen) >= count else chosen


def framing(b):
    """Filter chain that turns any input into a 1080x1920 frame (see --beats help)."""
    x = b.get("x", 0.5)
    if b.get("z") is None:
        return (f"scale={W}:{H}:force_original_aspect_ratio=increase,"
                f"crop={W}:{H}:(iw-{W})*{x}:(ih-{H})/2")
    zw = int(W * b["z"]) // 2 * 2
    return (f"scale={zw}:-2,"
            f"crop='min(iw,{W})':'min(ih,{H})':'(iw-min(iw,{W}))*{x}':'(ih-min(ih,{H}))/2',"
            f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black")


def retime(b):
    """To 60fps: duplicate frames (default), or motion-interpolate with smooth=1."""
    if b.get("smooth"):
        return f"minterpolate=fps={FPS}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1"
    return f"fps={FPS}"


def wrap_balanced(text):
    """Wrap to as few lines as fit MAX_CHARS, then even out line lengths
    (so we get "THEY SAID IT / WAS JUST A CAR", not "...JUST / A CAR").
    A backslash forces a line break: "NOT JUST A CAR.\\WHERE IT STARTED"."""
    if "\\" in text:
        return [ln for part in text.split("\\") for ln in wrap_balanced(part.strip())]
    n = len(textwrap.wrap(text, MAX_CHARS))
    for width in range(-(-len(text) // max(n, 1)), MAX_CHARS + 1):
        lines = textwrap.wrap(text, width)
        if len(lines) <= n:
            return lines
    return textwrap.wrap(text, MAX_CHARS)


def clean_text(s):
    # No emojis/non-ASCII: they render as missing-glyph boxes in drawtext
    return re.sub(r"[^\x20-\x7E]", "", s).strip().upper()


def caption_spans(tl, texts):
    """(start, end, text) per caption. An empty caption ("") keeps the previous
    caption on screen through that beat instead of showing new text."""
    spans = []
    for (start, end, _), text in zip(tl, texts):
        if not text and spans:
            spans[-1] = (spans[-1][0], end, spans[-1][2])
        elif text:
            spans.append((start, end, text))
    return spans


def build_filter(beats, texts, text_dir, sfx_at, engine_mode, sfx_list, tl, look=None, sfx_vol=SFX_VOL):
    total = tl[-1][1]
    parts, labels = [], []
    for i, (b, (start, end, slow)) in enumerate(zip(beats, tl)):
        dur = end - start
        parts.append(
            f"[{i}:v]setpts=PTS-STARTPTS,{framing(b)},setsar=1,"
            f"setpts={slow}*PTS,{retime(b)},trim=duration={dur},setpts=PTS-STARTPTS[v{i}]")
        labels.append(f"[v{i}]")
    look_chain = f"{LOOKS[look]}," if look else ""
    parts.append(f"{''.join(labels)}concat=n={len(beats)}:v=1:a=0,{look_chain}{GRADE}[graded]")

    # Text goes on after the grade so the white stays pure white.
    # One drawtext per line so every line is individually centered.
    font = config.get("FONT_PATH").replace("'", r"\'")
    draws = []
    for i, (start, end, text) in enumerate(caption_spans(tl, texts)):
        for j, line in enumerate(wrap_balanced(text)):
            f = text_dir / f"beat{i}_line{j}.txt"
            f.write_text(line)
            draws.append(
                f"drawtext=fontfile='{font}':textfile='{f}':expansion=none:"
                f"fontsize={FONT_SIZE}:fontcolor=white:borderw=5:bordercolor=black:"
                f"x=(w-text_w)/2:y={TEXT_Y + j * LINE_GAP}:enable='between(t,{start},{end})'")
    parts.append(f"[graded]{','.join(draws) or 'null'}[vout]")

    n = len(beats)
    delay_ms = int(sfx_at * 1000)
    parts.append(f"[{n}:a]aresample=48000,atrim=0:{total},asetpts=PTS-STARTPTS,volume={MUSIC_VOL}[music]")
    # Spec pitch-shift is asetrate=48000*0.88 — resample to 48k first so the
    # 0.88 factor is exact even though library files are 44.1k.
    pitch = "aresample=48000,asetrate=48000*0.88,aresample=48000"
    if engine_mode == "single":
        parts.append(
            f"[{n + 1}:a]{pitch},"
            f"atrim=0:{total - sfx_at},asetpts=PTS-STARTPTS,"
            f"adelay={delay_ms}|{delay_ms},volume={sfx_vol}[engine]")
        bed = "[music]"
    else:
        # One hit per cut, cycling through the chosen SFX; each starts at the
        # loudest part of its file. The music ducks (sidechain) whenever the
        # engine is loud, so the two trade places instead of fighting.
        hit_labels = []
        hits = hit_plan(tl)
        for k, (at, length, vol) in enumerate(hits):
            src = sfx_list[k % len(sfx_list)]
            ms = int(at * 1000)
            parts.append(
                f"[{n + 1 + k}:a]{pitch},atrim={src['offset']}:{src['offset'] + length},"
                f"asetpts=PTS-STARTPTS,afade=t=in:d=0.06,afade=t=out:st={length - 0.5}:d=0.5,"
                f"adelay={ms}|{ms},volume={vol}[hit{k}]")
            hit_labels.append(f"[hit{k}]")
        parts.append(f"{''.join(hit_labels)}amix=inputs={len(hits)}:duration=longest:normalize=0,"
                     f"asplit=2[engine][key]")
        parts.append("[music][key]sidechaincompress=threshold=0.04:ratio=6:attack=15:release=280[ducked]")
        bed = "[ducked]"
    parts.append(
        f"{bed}[engine]amix=inputs=2:duration=longest:normalize=0,"
        f"loudnorm=I={TARGET_LUFS}:TP=-1:LRA=11,aresample=48000,"
        f"atrim=0:{total},afade=t=out:st={total - 1}:d=1[aout]")
    return ";\n".join(parts)


def review_sheet(video, dest, total):
    # 1 frame per 2s, tiled in 2 rows (16s -> 4x2)
    cols = math.ceil(math.ceil(total / 2) / 2)
    subprocess.run([FFMPEG, "-y", "-v", "error", "-i", str(video),
                    "-vf", f"fps=0.5,scale=270:-2,tile={cols}x2:padding=6",
                    "-frames:v", "1", "-q:v", "3", str(dest)], check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--title", required=True, help='e.g. "Nissan GT-R Night Run"')
    ap.add_argument("--beats", nargs="+", required=True, metavar="ID@START[:z=..][:x=..][:d=..]")
    ap.add_argument("--extra-len", type=float, default=4.0,
                    help="seconds for each beat after the 4th (default 4); extends past 16s")
    ap.add_argument("--text", required=True,
                    help='one caption per beat, separated by "|"; leave one empty ("A||C") to hold the previous caption; "\\" = line break')
    ap.add_argument("--music", help="music library id (default: random least-used)")
    ap.add_argument("--music-start", type=float, help="seconds into the track (default: loudest part)")
    ap.add_argument("--sfx", help="sfx library id(s), comma-separated (default: least-used)")
    ap.add_argument("--engine", choices=["single", "interlaced"], default="single")
    ap.add_argument("--sfx-at", type=float,
                    help="single mode: when the engine hit starts (default: just before the throttle cut)")
    ap.add_argument("--sfx-vol", type=float, default=SFX_VOL, help="single mode: engine volume (default 1.0)")
    ap.add_argument("--look", choices=sorted(LOOKS), help="extra color look before the spec grade")
    ap.add_argument("--no-slowmo", action="store_true",
                    help="play the hook/tease beats at real speed instead of the spec's 1.33x slow-mo")
    args = ap.parse_args()

    if len(args.beats) < len(BEATS):
        sys.exit(f"--beats needs at least {len(BEATS)} clips")
    specs = []
    for spec in args.beats:
        head, *opts = spec.split(":")
        specs.append((head, {k: float(v) for k, v in (o.split("=") for o in opts)}))
    tl = timeline([(o.pop("d", args.extra_len), o.pop("s", 1.0)) for _, o in specs[len(BEATS):]],
                  args.no_slowmo, [o.pop("d", None) for _, o in specs[:len(BEATS)]])
    total = tl[-1][1]
    texts = [clean_text(t) for t in args.text.split("|")]
    if len(texts) != len(tl):
        sys.exit(f'--text needs {len(tl)} captions (one per beat) separated by "|"')

    # Resolve clips and make sure each has enough footage from its start point
    beats = []
    for (head, frame), (start, end, slow) in zip(specs, tl):
        cid, _, st = head.partition("@")
        path = find_clip(cid)
        need = (end - start) / slow + 0.2
        avail = probe_duration(path)
        if avail < need:
            sys.exit(f"beat {len(beats) + 1}: clip {cid} is {avail:.1f}s but this beat needs {need:.1f}s "
                     f"— pick a longer clip or slow the beat down")
        st = float(st) if st else max(0.0, (avail - need) / 2)
        if st + need > avail:
            st = max(0.0, avail - need)
            print(f"  beat {len(beats) + 1}: clip {cid} too short from that start, using {st:.1f}s")
        beats.append({"id": cid, "path": str(path), "start": round(st, 2), "take": round(need, 2), **frame})

    lib_path = WORK / "audio" / "library.json"
    library = json.loads(lib_path.read_text())
    music = pick_sound(library, "music", args.music)
    sfx_list = pick_sounds(library, "sfx", args.sfx, 1 if args.engine == "single" else len(hit_plan(tl)))
    music_path = WORK / "audio" / music["file"]
    if args.engine == "interlaced":
        for k, src in enumerate(sfx_list):
            src["offset"] = loudest_window(WORK / "audio" / src["file"], length=4)
    music_start = args.music_start if args.music_start is not None else loudest_window(music_path, total)
    sfx_at = args.sfx_at if args.sfx_at is not None else tl[2][0] - SFX_LEAD

    name = re.sub(r"[^A-Za-z0-9]+", "_", args.title).strip("_")
    render_dir = WORK / "renders"
    text_dir = render_dir / f"{name}_text"
    text_dir.mkdir(parents=True, exist_ok=True)
    out = render_dir / f"{name}.mp4"
    script = render_dir / f"{name}_filter.txt"
    script.write_text(build_filter(beats, texts, text_dir, sfx_at, args.engine, sfx_list, tl, args.look, args.sfx_vol))

    cmd = [FFMPEG, "-y", "-v", "error", "-stats"]
    for b in beats:  # input-level seeks, per spec
        cmd += ["-ss", str(b["start"]), "-t", str(b["take"]), "-i", b["path"]]
    cmd += ["-ss", str(music_start), "-t", str(total + 1), "-i", str(music_path)]
    n_hits = len(hit_plan(tl))
    hits = [sfx_list[0]] if args.engine == "single" else [sfx_list[k % len(sfx_list)] for k in range(n_hits)]
    for src in hits:  # one input per hit (the same file may appear twice)
        cmd += ["-i", str(WORK / "audio" / src["file"])]
    cmd += ["-filter_complex_script", str(script), "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-profile:v", "high",
            "-pix_fmt", "yuv420p", "-r", str(FPS),
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-t", str(total), "-movflags", "+faststart", str(out)]

    print(f"Music: {music['name']} (from {music_start:.0f}s)")
    print(f"Engine ({args.engine}): " + ", ".join(x["name"] for x in sfx_list))
    print("Rendering…")
    if subprocess.run(cmd).returncode != 0:
        sys.exit(f"ffmpeg failed — filter graph is in {script}")

    # Verify the hard rules before handing it over
    info = json.loads(subprocess.run(
        [FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height,r_frame_rate:format=duration", "-of", "json", str(out)],
        capture_output=True, text=True).stdout)
    st, dur = info["streams"][0], float(info["format"]["duration"])
    print(f"Check: {st['width']}x{st['height']} @ {st['r_frame_rate']} fps, {dur:.2f}s")
    if (st["width"], st["height"]) != (W, H) or st["r_frame_rate"] != f"{FPS}/1" or abs(dur - total) > 0.05:
        print(f"  WARNING: output doesn't match 1080x1920 / 60fps / {total}s")
    if total != TOTAL:
        print(f"  Note: extended to {total}s (spec default is {TOTAL}s)")

    review_dir = Path(config.get("REVIEW_DIR"))
    review_dir.mkdir(parents=True, exist_ok=True)
    final = review_dir / f"{name}.mp4"
    shutil.copy2(out, final)
    sheet = render_dir / f"{name}_review.jpg"
    review_sheet(final, sheet, total)

    for s in (music, *sfx_list):
        s.pop("offset", None)
        if name not in s["used_in"]:
            s["used_in"].append(name)
    lib_path.write_text(json.dumps(library, indent=2))
    (render_dir / f"{name}.json").write_text(json.dumps({
        "title": args.title, "beats": beats, "texts": texts, "length": total,
        "music": {"id": music["id"], "start": music_start}, "engine": args.engine, "look": args.look,
        "no_slowmo": args.no_slowmo,
        "sfx": [x["id"] for x in sfx_list],
    }, indent=2))

    print(f"\nDone: {final}\nReview sheet: {sheet}")
    import quality_gate  # rejects soft/low-bitrate/fill renders before they reach Review
    if not quality_gate.enforce(final):
        sys.exit(2)


if __name__ == "__main__":
    main()
