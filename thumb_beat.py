#!/usr/bin/env python3
"""Original phonk-style beat for thumb_to_beat.py: one hit on every thumb flip and every photo swipe.

Everything is synthesised here (no samples), so there is nothing to license or claim.
usage: thumb_beat.py OUT.wav [--shots 17]
"""
import argparse, wave
import numpy as np

SR = 48000
BEAT = 17.5 / 30          # seconds per photo (102.9 bpm)
DROP = 113 / 30           # first photo
FLIP_TIMES = [DROP - k * BEAT for k in range(6, 0, -1)]     # thumb flips, on the same grid
NOTE = {n: 440 * 2 ** ((m - 69) / 12) for n, m in
        dict(F1=29, Ab1=32, Eb1=27, C1=24, F4=65, Ab4=68, Bb4=70, C5=72, Eb5=75, F5=77).items()}
rng = np.random.default_rng(7)
t_ = lambda d: np.arange(int(d * SR)) / SR


def band(x, lo, hi):
    f = np.fft.rfftfreq(len(x), 1 / SR); X = np.fft.rfft(x)
    X *= 1 / (1 + (lo / np.maximum(f, 1)) ** 6) / (1 + (f / hi) ** 6)
    return np.fft.irfft(X, len(x))


def kick():
    t = t_(.32); ph = 2 * np.pi * np.cumsum(47 + 170 * np.exp(-t * 38)) / SR
    x = np.tanh(2.6 * np.sin(ph)) * np.exp(-t * 9)
    x[:240] += rng.uniform(-1, 1, 240) * np.linspace(.8, 0, 240)
    return x


def bass(freq, d):
    t = t_(d); ph = 2 * np.pi * np.cumsum(freq * (1 + .5 * np.exp(-t * 45))) / SR
    env = np.minimum(1, t / .004) * np.exp(-t * 2.2) * np.minimum(1, (d - t) / .03)
    return np.tanh(4.5 * np.sin(ph) + .8 * np.sin(2 * ph)) * env


def cowbell(freq, d=.3):
    t = t_(d); sq = lambda f: np.sign(np.sin(2 * np.pi * f * t))
    return band(sq(freq) + .8 * sq(freq * 1.48), 450, 7000) * np.exp(-t * 11)


def clap():
    t = t_(.28); env = np.exp(-t * 20)
    for s in (0, .011, .022):
        env += np.where(t >= s, np.exp(-(t - s) * 260), 0)
    return band(rng.normal(0, 1, len(t)), 900, 8500) * env


def hat(d=.06):
    t = t_(d); return band(rng.normal(0, 1, len(t)), 7500, 16000) * np.exp(-t * 60)


def whoosh(d=.26):
    """Swells into the cut, then falls away fast, like the slide itself."""
    t = t_(d); p = t / d
    return band(rng.normal(0, 1, len(t)), 500, 5500) * np.where(p < .78, (p / .78) ** 2.5, ((1 - p) / .22) ** 1.5)


def riser(d):
    t = t_(d); p = t / d; n = rng.normal(0, 1, len(t))
    return (band(n, 1500, 12000) * p ** 2 * .7
            + .35 * np.sin(2 * np.pi * np.cumsum(180 * 2 ** (p * 2.5)) / SR) * p ** 2)


def crash(d=1.6):
    t = t_(d); return band(rng.normal(0, 1, len(t)), 3000, 15000) * np.exp(-t * 3)


def build(shots):
    n = int(round(round(113 + 17.5 * shots) / 30 * SR))
    L, R = np.zeros(n), np.zeros(n)

    def put(x, at, g=1.0, pan=0.0):
        i = int(round(at * SR)); x = x / np.abs(x).max() * g
        if i < 0: x, i = x[-i:], 0
        x = x[:max(0, n - i)]
        L[i:i + len(x)] += x * min(1, 1 - pan); R[i:i + len(x)] += x * min(1, 1 + pan)

    # opener: loud from frame 0, a clear snap + bell on each thumb flip
    put(crash(.9), 0, .22); put(bass(NOTE["F1"], .26), 0, .55)
    lead = ["F4", "F4", "Ab4", "F4", "Bb4", "Ab4"]
    for i, at in enumerate(FLIP_TIMES):
        put(kick(), at, .75); put(clap(), at, .5); put(bass(NOTE["F1"], BEAT * .8), at, .4)
        put(cowbell(NOTE[lead[i]]), at, .42)
        put(cowbell(NOTE["F5"], .15), at + BEAT / 2, .16, .4)
        for k in range(1, 4): put(hat(), at + k * BEAT / 4, .13, .3 * (-1) ** k)
        put(whoosh(.2), at - .15, .16, (-1) ** i * .4)
    put(riser(2 * BEAT - .06), DROP - 2 * BEAT, .38)
    for k in range(6): put(clap(), DROP - BEAT * (1 - k / 7), .16 + .05 * k)

    # drop: kick + 808 + bell on every swipe, clap on every other one
    roots = ["F1", "F1", "Ab1", "Eb1"] * 8
    top = ["F5", "Eb5", "C5", "F5", "Ab4", "Bb4", "C5", "Eb5"] * 4
    off = ["C5", "C5", "Bb4", "Eb5", "F4", "Ab4", "Bb4", "C5"] * 4
    put(crash(), DROP, .32)
    for i in range(shots):
        at = DROP + i * BEAT; last = i == shots - 1
        put(kick(), at, 1.0); put(bass(NOTE[roots[i]], BEAT * .95), at, .6)
        put(cowbell(NOTE[top[i]]), at, .5)
        if i: put(whoosh(), at - .2, .26, (-1) ** i * .5)
        if i % 2: put(clap(), at, .55)
        if not last:
            put(cowbell(NOTE[off[i]], .2), at + BEAT / 2, .28, .25)
            put(cowbell(NOTE[off[i]], .14), at + BEAT * .75, .18, -.25)
            if i % 4 == 3: put(kick(), at + BEAT * .75, .35)
            for k in range(4): put(hat(), at + k * BEAT / 4, .17 if k % 2 else .12, .3 * (-1) ** k)
    y = np.stack([L, R], 1)
    y[:int((DROP - .02) * SR)] *= .7            # leave headroom so the drop feels like one
    y = np.tanh(1.35 * y); y[-480:] *= np.linspace(1, 0, 480)[:, None]
    return y / np.abs(y).max() * .8


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("out"); ap.add_argument("--shots", type=int, default=17)
    a = ap.parse_args()
    y = build(a.shots)
    with wave.open(a.out, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((y * 32767).astype("<i2").tobytes())
    print(f"{a.out}: {len(y) / SR:.2f}s")
