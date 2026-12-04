#!/usr/bin/env python3
"""Mix real sound effects into one wav, each PEAK landing exactly on its moment.

  python3 fx_mix.py out.wav TOTAL_SECONDS "FILE@TIME:vol=0.6:from=0:dur=3:mode=peak|start:fade=0.4" ...
mode=peak (default) puts the loudest moment of the sound on TIME; mode=start starts it there (ambience beds).
Check sounds first with Earshot: /Users/mymac/Apps/earshot/venv/bin/earshot rank "what it should be" FILES
"""
import subprocess, sys, wave
import numpy as np
import config
SR = 48000
out, total = sys.argv[1], float(sys.argv[2])
mix = np.zeros((int((total + .5) * SR), 2), np.float32)
for spec in sys.argv[3:]:
    head, *o = spec.split(":")
    o = dict(k.split("=") for k in o)
    f, t = head.rsplit("@", 1)
    t = float(t)
    raw = subprocess.run([config.get("FFMPEG_PATH"), "-v", "error", "-ss", o.get("from", "0"), *(["-t", o["dur"]] if "dur" in o else []),
                          "-i", f, "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"], capture_output=True).stdout
    x = np.frombuffer(raw, np.float32).reshape(-1, 2).copy()
    x /= np.abs(x).max() + 1e-6
    n = min(len(x), int(float(o.get("fade", .3)) * SR))
    x[-n:] *= np.linspace(1, 0, n)[:, None]
    e = np.convolve((x ** 2).mean(1)[::48], np.ones(60), "same")
    pk = int(e.argmax()) * 48 if o.get("mode", "peak") == "peak" else 0
    if o.get("mode") == "start":
        n = min(len(x), int(.15 * SR)); x[:n] *= np.linspace(0, 1, n)[:, None]
    i = int(t * SR) - pk
    if i < 0:
        x, i = x[-i:], 0
    x = x[:len(mix) - i]
    mix[i:i + len(x)] += x * float(o.get("vol", .6))
    print(f"{f.split('/')[-1]:28s} peak/start at {t:.2f}s  vol {o.get('vol', .6)}")
with wave.open(out, "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
    w.writeframes((np.clip(mix, -1, 1) * 32000).astype(np.int16).tobytes())
