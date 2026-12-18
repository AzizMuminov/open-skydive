#!/usr/bin/env python3
"""Make Open Skydive's own sound: sounds/swoosh.wav, played when a command starts acting.

A soft swoosh made from scratch, with no recording in it: noise through a band-pass filter
whose middle rises from 500 Hz to 3 kHz, swelling in over 0.12 s and fading out by 0.4 s,
while it drifts from a little left of the middle to a little right. Its loudest 50 ms sit
4 dB under the loudest 50 ms of macOS's Tink, the sound it replaces (-18.2 dB, measured on
18 Dec 2026): a swoosh lasts longer than a tick, so it is set softer to sound no louder. The
same seed makes the same file. Nothing is played.

    .venv/bin/python tools/make_sounds.py              # writes sounds/swoosh.wav
    .venv/bin/python tools/make_sounds.py --out x.wav  # somewhere else
"""
from __future__ import annotations

import argparse
import math
import os
import sys
import wave

import numpy as np

RATE = 44_100
LENGTH_S = 0.42           # the file's length; silent from FADE_END_S
SEED = 7
SWEEP_HZ = (500.0, 3000.0)  # the band's middle at the start and at the end (an even rise)
Q = 0.8                   # each of the two band-pass stages
SWELL_S = 0.12            # rises to full loudness over this long
FADE_END_S = 0.40         # then fades out, silent from here
FADE_POWER = 2.2          # how the fade falls: more is a quicker fall after the swell
PAN = (-0.35, 0.35)       # from a little left to a little right (-1 is left, 1 right)
LOUDEST_50MS_DB = -22.2   # Tink's loudest 50 ms is -18.2 dB: 4 dB softer
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "sounds", "swoosh.wav")


def band_pass(x: np.ndarray, centres: np.ndarray, q: float, rate: int = RATE) -> np.ndarray:
    """x through a band-pass filter (0 dB at its middle; R. Bristow-Johnson's biquad) whose
    middle moves: centres[i] Hz at sample i."""
    y = np.zeros_like(x)
    x1 = x2 = y1 = y2 = 0.0
    for i in range(len(x)):
        w = 2 * math.pi * centres[i] / rate
        alpha = math.sin(w) / (2 * q)
        a0 = 1 + alpha
        b0 = alpha / a0  # b1 is 0, b2 is -b0
        a1, a2 = -2 * math.cos(w) / a0, (1 - alpha) / a0
        out = b0 * (x[i] - x2) - a1 * y1 - a2 * y2
        x2, x1 = x1, x[i]
        y2, y1 = y1, out
        y[i] = out
    return y


def loudest_50ms_db(x: np.ndarray, rate: int = RATE) -> float:
    """The level of the loudest 50 ms, in dB of full scale (the channels averaged)."""
    m = x.mean(axis=1) if x.ndim == 2 else x
    n = int(rate * 0.05)
    e = np.convolve(m ** 2, np.ones(n) / n, mode="valid")
    return 10 * math.log10(float(e.max()) + 1e-20)


def swoosh(rate: int = RATE, seed: int = SEED) -> np.ndarray:
    """The swoosh, as (samples, 2) floats in -1..1."""
    n = int(round(LENGTH_S * rate))
    t = np.arange(n) / rate
    noise = np.random.default_rng(seed).standard_normal(n)
    lo, hi = SWEEP_HZ
    centres = lo * (hi / lo) ** (t / LENGTH_S)
    band = band_pass(band_pass(noise, centres, Q, rate), centres, Q, rate)
    swell = np.sin(0.5 * math.pi * np.clip(t / SWELL_S, 0, 1)) ** 2
    fade = np.clip((FADE_END_S - t) / (FADE_END_S - SWELL_S), 0, 1) ** FADE_POWER
    mono = band * swell * np.where(t < SWELL_S, 1.0, fade)
    pan = PAN[0] + (PAN[1] - PAN[0]) * t / LENGTH_S  # equal-power panning
    angle = (pan + 1) * math.pi / 4
    x = np.stack([mono * np.cos(angle), mono * np.sin(angle)], axis=1)
    x *= 10 ** ((LOUDEST_50MS_DB - loudest_50ms_db(x, rate)) / 20)
    if np.abs(x).max() > 0.9:  # (it isn't: the swoosh peaks near -10 dBFS)
        raise SystemExit("the swoosh would clip: lower LOUDEST_50MS_DB")
    return x


def write_wav(path: str, x: np.ndarray, rate: int = RATE) -> None:
    """16-bit stereo WAV."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    pcm = np.round(np.clip(x, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


def main() -> int:
    p = argparse.ArgumentParser(description="Make sounds/swoosh.wav, the sound a command makes "
                                            "when it starts acting. Nothing is played.")
    p.add_argument("--out", default=OUT, help=f"where to write it (default: {OUT})")
    args = p.parse_args()
    x = swoosh()
    write_wav(args.out, x)
    print(f"wrote {args.out}: {len(x) / RATE:.2f} s, peak "
          f"{20 * math.log10(float(np.abs(x).max())):.1f} dBFS, loudest 50 ms "
          f"{loudest_50ms_db(x):.1f} dB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
