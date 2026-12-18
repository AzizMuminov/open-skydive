#!/usr/bin/env python3
"""Make original background music for Open Skydive's demo video, from scratch, in code.

    .venv/bin/python tools/make_music.py OUT.wav [--seconds 110] [--bpm 116] [--seed 1]
                     [--intro-bars 1] [--hit-at T] [--avoid SPEECH.json]
    .venv/bin/python tools/make_music.py OUT.wav --timings out/demo/timings.json

Nothing here is sampled, looped or borrowed: every note is written below and every sound is
synthesized by this script, so the music is ours to publish with the video. The same
arguments make the same file, bit for bit.

The piece, an upbeat, warm bed for a voice (D major, 4/4, 116 BPM by default):
  harmony  one chord a bar, | Dadd9 | A/C# | Bm7 | G6 | (I V6 vi IV, the bass walking down
           D C# B G), twice to an 8-bar phrase whose last bar turns around: G, then A; the
           second and later lifted phrases go | Bm7 | G6 | Dadd9 | A | (vi IV I V) instead
  parts    pads: three detuned band-limited saws a note, voiced open over two octaves (D3 A3
           F#4 E5 for D), through a moving 4-pole low-pass, dipping a little with the kick;
           a harp in long notes over the same chords: a nylon string plucked by a finger,
           made of stretched harmonic partials that each die away at their own rate (the
           fundamental's T60 6 s at D3, 4 s at D4, 2.5 s at A5), every note left to ring, each
           string tuned a little off (within 3 cents), panned by pitch, a generous send into
           the hall; a sub bass with enough 2nd-4th harmonics to be heard on a laptop; a kick
           with a 150 Hz knock; a clap; hats; a shaker; a small FM bell for the hook; a hall
  form     a 1-bar intro (--intro-bars 0-2) that starts on a kick, a soft crash and a strummed
           harp chord with the pads already playing at -6 dB; then 8-bar phrases, calm and
           lifted in turn:
             calm    no kick for 4 bars, then kick on 1 and 3; a 16th shaker; offbeat hats;
                     the harp strums each bar's chord upwards on its downbeat (3-5 notes, about
                     30 ms apart: one chord, not a run) and, every other bar, adds one soft
                     high note on beat 3
             lifted  four on the floor, a clap on 2 and 4, 16th hats, brighter pads an octave
                     wider, the harp a little higher, a strum on the first bar of each 4 and a
                     3-note broken chord in the others (beats 1, 2-and and 4: never closer
                     than a beat), no higher than B4 while the hook plays; the hook: a 2-bar bell
                     motif in bars 1-2 (call) and 5-6 (answer)
           a lift into every phrase (a swell of its first chord, a riser, a crash; a clap roll
           into lifted ones); a 4-bar breakdown before the last phrase when bars are left over
           (a soft low harp strum every two bars), and never two lifted phrases in a row; a
           short cadence (Bm7 Em7 Asus4 A, the harp's 4th falling to the 3rd); and a real
           ending: a last Dadd9, hit with a kick, a crash, a bell and a full harp spread (7
           notes, low to high, about 75 ms apart), its tail dying away exactly at --seconds
  picture  --hit-at T nudges the tempo (by at most half a bar over the whole piece: under 3%
           at 116 BPM when T is 35 s or more) so that the last chord lands exactly at T, the
           video's payoff, and lets its tail be as short as 1.2 s; --avoid keeps the hook and
           the harp's high notes (D5 and up) out of the speech; --timings takes the length,
           the payoff (the last scene's 'done') and the speech from record_demo's timings.json
  room     no melody under the speech when it is known (--avoid); nothing below 35 Hz; clean
           low mids (pads high-passed at 180 Hz and dipped 2.5 dB at 500 Hz, where the harp
           sings; the harp high-passed at 160 Hz; a -2 dB dip at 300 Hz in the master; a short
           low reverb); the harp stays between D3 and G5, mostly under the voice's 1-4 kHz,
           and quieter than music2's arpeggio was; a harp note that would clash by a semitone
           with the next chord is damped when that chord comes
  master   gentle bus compression, -18 LUFS integrated, true peak at most -1.5 dBTP;
           48 kHz stereo 16-bit WAV, 8 s to 5 min
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import wave

import numpy as np
from scipy import ndimage, signal

SR = 48_000
TARGET_LUFS = -18.0
CEILING_DBTP = -2.0  # the limiter's ceiling: room for the 16-bit rounding under the limit below
MAX_DBTP = -1.5
MIN_SECONDS, MAX_SECONDS = 8.0, 300.0  # memory: about 0.25 GB + 7 MB a second
DEFAULT_BPM = 116.0
F32 = np.float32

# K-weighting at 48 kHz (ITU-R BS.1770-4): a high shelf, then the RLB high-pass
K_SHELF = ([1.53512485958697, -2.69169618940638, 1.19839281085285],
           [1.0, -1.69065929318241, 0.73248077421585])
K_HIGHPASS = ([1.0, -2.0, 1.0], [1.0, -1.99004745483398, 0.99007225036621])

# ------------------------------------------------------------------ the score

# name: (sub bass note, pad voicing, the harp's strum), MIDI note numbers (60 = C4).
# The pads are voiced open, two octaves wide: the lowest voice climbs D3 E3 F#3 G3 against the
# bass walking down D C# B G, the top stays on E5 (D5 over Bm7). The harp's strum goes low to
# high, its lowest note climbing with the pads': the first calm bar of every four strums all
# five, the others three or four from the second note up, so the harp centres near E4.
# The chord's pitch classes are those of all three.
CHORDS = {
    "D": (38, (50, 57, 66, 76), (50, 57, 66, 69, 76)),        # Dadd9: D3 A3 F#4 E5 over D2
    "A/C#": (37, (52, 59, 69, 76), (52, 57, 61, 64, 71)),     # Asus2: E3 B3 A4 E5 over C#2
    "Bm7": (35, (54, 59, 69, 74), (54, 59, 62, 69, 74)),      # F#3 B3 A4 D5 over B1
    "G": (31, (55, 59, 67, 76), (55, 59, 62, 64, 71)),        # G6: G3 B3 G4 E5 over G1
    "Asus4": (33, (57, 62, 69, 76), (57, 62, 64, 69, 71)),    # A3 D4 A4 E5
    "A": (33, (57, 61, 69, 76), (57, 61, 64, 69, 71)),        # A3 C#4 A4 E5
    "Em7": (40, (52, 59, 67, 74), (52, 59, 62, 67, 74)),      # E3 B3 G4 D5 over E2
    "Dend": (38, (50, 57, 62, 66, 69, 76), (50, 57, 64, 66, 69, 74, 78)),  # the last chord;
}                                                     # its harp spread: D3 A3 E4 F#4 A4 D5 F#5
LOOP = ("D", "A/C#", "Bm7", "G")
LOOP2 = ("Bm7", "G", "D", "A")               # the second and later lifted phrases
TURN = (("G", 0, 2), ("A", 2, 4))            # the 8th bar of a phrase: beats 1-2, 3-4
CADENCE = (("Asus4", 0, 2), ("A", 2, 4))     # the bar before the last chord; the 1-bar intro
# the harp in lifted bars, 4 notes low to high: under the hook (up to B4) and open (up to E5);
# a strum plays all 4, a broken chord the 1st, 3rd and 4th on beats 1, 2-and and 4
HARP_LIFT = {
    "D": ((57, 62, 66, 69), (62, 66, 69, 76)),        # A3 D4 F#4 A4 | D4 F#4 A4 E5
    "A/C#": ((57, 61, 64, 69), (57, 64, 69, 73)),     # A3 C#4 E4 A4 | A3 E4 A4 C#5
    "Bm7": ((59, 62, 66, 69), (59, 66, 69, 74)),      # B3 D4 F#4 A4 | B3 F#4 A4 D5
    "G": ((59, 62, 67, 71), (62, 67, 71, 76)),        # B3 D4 G4 B4 | D4 G4 B4 E5
    "Asus4": ((57, 62, 64, 69), (57, 64, 69, 74)),    # A3 D4 E4 A4 | A3 E4 A4 D5
    "A": ((57, 61, 64, 69), (57, 64, 69, 73)),        # A3 C#4 E4 A4 | A3 E4 A4 C#5
    "Em7": ((59, 64, 67, 71), (59, 64, 67, 74)),      # B3 E4 G4 B4 | B3 E4 G4 D5
}
BROKEN = ((0, 0, 0.6), (6, 2, 0.51), (12, 3, 0.53))  # (16th step, note of the 4, velocity)
# calm bars, every other one: a soft note on beat 3 above the strum, the chord's 3rd or its 9th
# (0 where the chord has none)
HARP_EXTRA = {"D": (78, 76), "A/C#": (73, 71), "Bm7": (74, 0), "G": (71, 0), "Asus4": (0, 71),
              "A": (73, 71), "Em7": (79, 0)}
HARP_GAP = 0.5      # s: notes outside a strum never come closer than this
# a strum's notes, low to high: (usually, at least, at most) this far apart (s); the last
# chord's spread is slower, its notes heard one by one
HARP_STRUM, HARP_SPREAD = (0.03, 0.02, 0.045), (0.075, 0.06, 0.09)
HARP_HIGH = 74      # D5: --avoid keeps the harp's notes from here up out of the speech
# the hook, 2 bars: (16th step, MIDI note, velocity); its last note, on the next bar's
# downbeat, is chosen for that bar's chord: the call ends open, the answer closes
MOTIF = ((0, 78, 1.0), (3, 81, .72), (6, 76, .85), (10, 78, .7), (12, 74, .78), (16, 0, .92))
MOTIF_LAST = {"call": {"A/C#": 76, "A": 76, "Asus4": 76, "G": 76},
              "answer": {"A/C#": 81, "A": 81, "Asus4": 81, "G": 74}}
SHAKER = (0.55, 0.32, 0.85, 0.4)             # 16th accents by position in the beat
# sub bass rhythms: (start, length) in 16ths
BASS_HALF = ((0, 7), (8, 7))
BASS_TRESILLO = ((0, 5), (6, 5), (12, 3))
BASS_WHOLE = ((0, 15),)
# how much of each part goes into the hall
SEND = {"pads": 0.35, "harp": 0.7, "bell": 0.55, "swell": 0.8, "air": 0.25, "clap": 0.25}
# each part's loudness before the master (LUFS); the master then sets the whole to -18. The
# harp sits 4.5 dB under music2's arpeggio (-21), so the beat, the bass and the bell are set
# 2.2 dB lower than music2's to stay where they were in the master; the pads, the swells and
# the hall take the harp's place
STEM_LUFS = {"pads": -23.5, "bass": -25.2, "kick": -25.2, "harp": -25.5, "bell": -26.7,
             "verb": -26.0, "swell": -28.0, "clap": -31.7, "hats": -36.2, "shaker": -37.2,
             "air": -35.0}
# the pads' low-pass (Hz): the intro opens from CUT_INTRO, calm and lifted phrases, the
# breakdown opens from CUT_BREAK to CUT_LIFT, the last chord's tail closes to CUT_END
CUT_INTRO, CUT_CALM, CUT_LIFT, CUT_BREAK, CUT_END = 800.0, 1100.0, 3500.0, 700.0, 600.0
PAD_ATTACK, PAD_RELEASE, PAD_HIGHPASS = 0.28, 0.35, 180.0
# how loud the pads and the harp play in each kind of bar (lifted phrases: 1); a harp note
# keeps the level of the bar it is plucked in
LEVEL = {"intro": 0.8, "low": 0.72, "high": 1.0, "break": 0.75}
# the harp's string: the fundamental's T60 (s) by MIDI note (between them, log-linear), where
# the finger plucks it (from one end, 0-1), its stiffness (f_k = k f0 sqrt(1 + B k^2)), the
# rise of a pluck (s), its thump (dB under the note's peak), a damped note's fade (s), and
# the high-pass on the whole part (Hz)
HARP_T60 = ((38, 7.5), (50, 6.0), (62, 4.0), (81, 2.5), (96, 1.7))
HARP_PLUCK, HARP_STIFF = 0.38, 4e-5
HARP_RISE, HARP_THUMP_DB, HARP_DAMP, HARP_HIGHPASS = 0.0045, -30.0, 0.15, 160.0
TAIL_MIN = 3.6      # the last chord rings at least this long (s)...
TAIL_MIN_HIT = 1.2  # ...or this, when it is placed with --hit-at


def hz(m: float) -> float:
    return 440.0 * 2.0 ** ((m - 69) / 12.0)


def plan(seconds: float, bpm: float, intro_bars: int = 1,
         hit_at: float | None = None) -> dict:
    """The form: bars with their section, chords and energy, and when the last chord falls.

    Without hit_at the last chord falls on the last downbeat at least TAIL_MIN (or 1.25 bars)
    before the end. With it, the tempo moves to the nearest whole number of bars before
    hit_at, so the last chord falls exactly there. Either way its tail ends exactly at
    `seconds`. The bars before it: the intro, whole 8-bar phrases (calm and lifted in turn,
    the last one lifted), a 4-bar breakdown before the last phrase when 4 or more bars are
    left over or when two lifted phrases would meet, and a 1-3 bar cadence."""
    if hit_at is not None:
        nf = max(intro_bars + 1, int(round(hit_at * bpm / 240.0)))
        bpm = 240.0 * nf / hit_at
        if not 60.0 <= bpm <= 180.0:
            raise ValueError(f"--hit-at {hit_at:g} s needs {bpm:.1f} BPM, outside 60-180")
        if seconds - hit_at < TAIL_MIN_HIT - 1e-9:
            raise ValueError(f"--hit-at must be at least {TAIL_MIN_HIT:g} s before the end "
                             f"({seconds - TAIL_MIN_HIT:.2f} s or earlier)")
        beat = 60.0 / bpm
        bar = 4.0 * beat
        final = float(hit_at)
    else:
        beat = 60.0 / bpm
        bar = 4.0 * beat
        tail_min = max(TAIL_MIN, 1.25 * bar)
        nf = int((seconds - tail_min) // bar)
        if nf < intro_bars + 1:
            need = (intro_bars + 1) * bar + tail_min
            raise ValueError(f"{seconds:g} s is too short at {bpm:g} BPM: make it at least "
                             f"{math.ceil(need * 10 - 1e-9) / 10:.1f} s")
        final = nf * bar
    body = nf - intro_bars
    phrases, rem = divmod(body, 8)
    # sections: (kind, bars, variation); nothing reads the variation since the harp replaced
    # music2's arpeggio (it chose the arpeggio's pattern), so the plan keeps its old shape
    secs: list[tuple[str, int, int]] = [("intro", intro_bars, 0)] if intro_bars else []
    if phrases == 0:                       # a short piece: one lifted half-phrase
        if rem >= 4:
            secs.append(("high", 4, 0))
        ext = rem - 4 if rem >= 4 else rem
    elif phrases == 1:                     # a calm half-phrase leads into the lifted one
        secs += [("low", 4, 0)] if rem >= 4 else []
        secs.append(("high", 8, 0))
        ext = rem - 4 if rem >= 4 else rem
    else:
        kinds = ["low" if i % 2 == 0 else "high" for i in range(phrases)]
        kinds[-1] = "high"  # the last phrase is the fullest
        body_secs = [(k, 8, (i // 2) % 2) for i, k in enumerate(kinds)]
        if rem >= 4:
            body_secs.insert(len(body_secs) - 1, ("break", 4, 0))
            ext = rem - 4
        else:
            ext = rem
            if kinds[-2] == "high":  # two lifted phrases would meet: 4 of its bars break
                k, _, v = body_secs[-2]
                body_secs[-2] = (k, 4, v)
                body_secs.insert(len(body_secs) - 1, ("break", 4, 0))
        secs += body_secs
    if ext:
        secs.append(("ext", ext, 0))
    bars, b, first_low, lifted = [], 0, True, 0
    for si, (kind, length, _) in enumerate(secs):
        prev = secs[si - 1][0] if si else ""
        energy = kind if kind != "ext" else (prev if prev in ("low", "high") else "high")
        first = kind == "low" and first_low
        first_low = first_low and not first
        lifted += kind == "high"
        loop = LOOP2 if kind == "high" and lifted >= 2 else LOOP
        lift_in = kind in ("low", "high") or (kind == "ext" and prev == "break")
        for j in range(length):
            if kind == "intro":
                ch = list(CADENCE) if j == length - 1 else [("G", 0, 4)]
            elif kind == "ext":
                pre = {1: (), 2: ("Em7",), 3: ("Bm7", "Em7")}[length]
                ch = [(pre[j], 0, 4)] if j < length - 1 else list(CADENCE)
            elif j == length - 1:
                ch = list(TURN)
            else:
                ch = [(loop[j % 4], 0, 4)]
            bars.append(dict(i=b, t=b * bar, kind=kind, energy=energy, j=j, n=length,
                             first=first, lift=lift_in and j == 0, chords=ch, sec=si))
            b += 1
    return dict(bpm=bpm, beat=beat, bar=bar, bars=bars, final=final, nbars=nf,
                sections=secs, intro_bars=intro_bars, hit_at=hit_at)


def score(p: dict, rng: np.random.Generator, avoid=()) -> dict:
    """Every note and hit: times in seconds, velocities 0-1. `avoid`: (start, end) seconds of
    speech; the hook, the harp's high notes (HARP_HIGH and up) and the last bell do not play
    over them. A harp note is (time, MIDI note, velocity, when it is damped or None)."""
    beat, bar, tf = p["beat"], p["bar"], p["final"]
    s16 = beat / 4.0
    bars = p["bars"]
    lifts = [b["t"] for b in bars if b["lift"] and b["i"] > 0] + [tf]
    out: dict = dict(chords=[], kick=[], hats=[], bass=[], harp=[], lifts=[], clap=[],
                     shaker=[], bell=[], crash=[], hook=[])

    def jitter(sd: float = 0.003) -> float:
        return float(np.clip(rng.normal(0.0, sd), -2 * sd, 2 * sd))

    def human(v: float, sd: float = 0.05) -> float:
        return v * float(np.clip(1.0 + rng.normal(0.0, sd), 0.85, 1.15))

    def swing(st: int) -> float:
        return 0.1 * s16 if st % 2 else 0.0

    def clear(a: float, z: float) -> bool:
        return not any(s - 0.25 < z and e + 0.15 > a for s, e in avoid)

    # the hook and the harp draw their human feel from their own streams, so --avoid changes
    # nothing else and the drums' feel does not hang on the harp's notes
    hrng = np.random.default_rng(int(rng.integers(1 << 32)))
    prng = np.random.default_rng(int(rng.integers(1 << 32)))

    timeline = [(b["t"] + c0 * beat, b["t"] + c1 * beat, name)
                for b in bars for name, c0, c1 in b["chords"]]

    def chord_at(t: float) -> str:
        for a, z, c in timeline:
            if a - 1e-6 <= t < z - 1e-6:
                return c
        return timeline[-1][2] if t < tf - 1e-6 else "Dend"

    # the hook: bars 1-2 (call) and 5-6 (answer) of each lifted phrase, or two bars later if
    # speech is there; not at all where it would meet speech
    hook_bars: set[int] = set()
    for b in bars:
        if b["kind"] != "high" or b["j"]:
            continue
        slots = (("call", (0, 2)), ("answer", (4, 6))) if b["n"] >= 8 else (("call", (0, 2)),)
        for which, tries in slots:
            for jj in tries:
                if jj + 1 >= b["n"]:
                    continue
                t0 = bars[b["i"] + jj]["t"]
                notes = [(t0 + st * s16 + swing(st), m, v) for st, m, v in MOTIF]
                if clear(notes[0][0] - 0.05, notes[-1][0] + 0.6):
                    last = MOTIF_LAST[which].get(chord_at(notes[-1][0]),
                                                 76 if which == "call" else 74)
                    for t, m, v in notes:
                        out["bell"].append((t + float(np.clip(hrng.normal(0, .002), -.004, .004)),
                                            m or last,
                                            v * float(np.clip(1 + hrng.normal(0, .04), .9, 1.1))))
                    out["hook"].append((round(t0, 3), which))
                    hook_bars.update((b["i"] + jj, b["i"] + jj + 1))
                    break

    for b in bars:
        t0, kind, energy, j, n = b["t"], b["kind"], b["energy"], b["j"], b["n"]
        nb = bars[b["i"] + 1] if b["i"] + 1 < len(bars) else None
        fill = any(abs(t0 + bar - x) < 1e-6 for x in lifts)
        into_high = nb is not None and nb["lift"] and nb["energy"] == "high"
        chords = [(t0 + c0 * beat, t0 + c1 * beat, name) for name, c0, c1 in b["chords"]]
        out["chords"] += [(a, z, c, energy) for a, z, c in chords]

        # kick: none in a calm phrase's first 4 bars (a pickup into the 5th), none in the
        # breakdown
        steps: list[int] = []
        if kind == "low" and j < 4:
            steps = [14] if j == 3 else []
        elif energy == "low":
            steps = [0, 8] + ([14] if j % 4 == 3 else [])
        elif energy == "high" and kind != "intro":
            steps = [0, 4, 8, 12] + ([14] if fill else [])
        for st in steps:
            out["kick"].append((t0 + st * s16, 1.0 if st == 0 else (0.7 if st == 14 else 0.9)))
        # clap: 2 and 4 in lifted bars; a roll into a lifted phrase
        claps: list[tuple[int, float]] = []
        if energy == "high" and kind != "intro":
            claps = [(4, 0.85), (12, 0.95)]
        if into_high and kind == "break":
            claps = [(0, .22), (4, .27), (8, .32), (10, .37), (12, .45), (13, .52), (14, .62),
                     (15, .72)]
        elif into_high and energy == "low":
            claps = [(12, .3), (13, .4), (14, .5), (15, .62)]
        for st, v in claps:
            out["clap"].append((t0 + st * s16 + swing(st) + jitter(0.002), human(v, 0.06)))
        # shaker: 16ths in calm bars, softer in the breakdown
        if energy in ("low", "break") and kind != "intro":
            g = 0.75 if energy == "break" else 1.0
            for st in range(16):
                out["shaker"].append((t0 + st * s16 + swing(st) + jitter(0.002),
                                      human(SHAKER[st % 4] * g, 0.1)))
        # hats: step -> (velocity, open)
        hats: dict[int, tuple[float, bool]] = {}
        if kind == "intro" and j == n - 1:
            hats = {2: (.3, False), 6: (.4, False), 10: (.5, False), 12: (.35, False),
                    13: (.45, False), 14: (.6, False), 15: (.7, False)}
        elif energy in ("low", "high") and kind != "intro":
            for st in (2, 6, 10, 14):
                hats[st] = (0.85 if energy == "high" else 0.78,
                            energy == "high" and st == 14 and j % 2 == 1)
            if energy == "high":
                for st in range(1, 16, 2):
                    hats[st] = (0.26, False)
        if fill and energy in ("low", "high", "break"):
            for st in range(8, 16):
                v = (0.2 if energy == "break" else 0.35) + 0.5 * (st - 8) / 7
                if v > hats.get(st, (0.0, False))[0]:
                    hats[st] = (v, False)
        for st, (v, opened) in sorted(hats.items()):
            out["hats"].append((t0 + st * s16 + swing(st) + jitter(0.002), human(v, 0.08),
                                opened))
        # sub bass
        pat: tuple = ()
        if kind == "intro":
            pat = BASS_HALF
        elif energy == "low":
            pat = BASS_HALF if b["first"] else BASS_TRESILLO
        elif energy == "high":
            pat = BASS_TRESILLO
        elif energy == "break":
            pat = BASS_WHOLE
        for st, ln in pat:
            t = t0 + st * s16
            v = 0.55 if pat is BASS_WHOLE else (0.75 if kind == "intro" else
                                                (0.95 if st == 0 else 0.85))
            out["bass"].append((t, ln * s16, CHORDS[chord_at(t)][0], v))
    # the lifts: into every phrase (and the last chord), a swell, a riser and a crash
    for x in lifts:
        nxt = next((b for b in bars if abs(b["t"] - x) < 1e-6), None)
        strength = 0.85 if nxt is None else (1.0 if nxt["energy"] == "high" else 0.75)
        first = chord_at(x + 1e-3) if nxt is not None else "Dend"
        out["lifts"].append((x, strength, first))
    # the opening: a kick and a soft crash on the first frame
    if not any(t < 1e-6 for t, _ in out["kick"]):
        out["kick"].append((0.0, 1.0))
    out["crash"].append((0.0, 0.45))
    # the last chord: a kick and a bell, D6 over A5 (the harp's spread is below)
    out["kick"].append((tf, 1.0))
    if clear(tf - 0.05, tf + 0.8):
        out["bell"] += [(tf + 0.02, 81, 0.6), (tf + 0.05, 86, 0.8)]
    out["kick"].sort()

    # the harp: long notes over the same chords. A bar gives events: strums (a chord plucked
    # low to high, the first note on its beat, the others HARP_STRUM apart, so that it sounds
    # as one chord, not a run) and single notes; a strum on a downbeat is an anchor that
    # always plays
    pcs = {c: {m % 12 for m in (v[0], *v[1], *v[2])} for c, v in CHORDS.items()}
    under = hook_bars | {i + 1 for i in hook_bars}  # the hook's bars, and the one it ends on
    events: list[tuple[bool, list]] = []

    def pluck_v(v: float) -> float:
        return v * float(np.clip(1.0 + prng.normal(0.0, 0.06), 0.88, 1.12))

    def strum(t: float, notes, v: float, anchor: bool = True, spacing=HARP_STRUM,
              fade: float = 0.05) -> None:
        gap, lo, hi = spacing
        ev = []
        for k, m in enumerate(notes):
            if k:
                t += float(np.clip(gap * (1.0 + prng.normal(0.0, 0.1)), lo, hi))
            ev.append((t, m, pluck_v(v * (1.0 - fade * k))))
        events.append((anchor, ev))

    def single(t: float, m: int, v: float) -> None:
        events.append((False, [(t + float(np.clip(prng.normal(0.0, 0.0025), -0.005, 0.005)),
                                m, pluck_v(v))]))

    for b in bars:
        t0, energy, j = b["t"], b["energy"], b["j"]
        c1 = b["chords"][0][0]
        c2 = b["chords"][1][0] if len(b["chords"]) > 1 else None
        if energy == "break":                      # sparse: a soft low strum every two bars
            if j % 2 == 0 and c2 is None:
                strum(t0, CHORDS[c1][2][:3], 0.36)
        elif energy in ("low", "intro"):           # a strum a bar; every other bar, a high note
            v0 = 0.36 if energy == "low" else 0.24  # (the intro's bars play louder: LEVEL)
            if c2 is None:
                notes = CHORDS[c1][2]
                strum(t0, notes[:5] if j % 4 == 0 else notes[1:4 if j % 2 else 5], v0)
                if j % 2:
                    third, ninth = HARP_EXTRA[c1]
                    single(t0 + 2 * beat, (third, ninth)[(j // 4) % 2] or third or ninth,
                           0.75 * v0)
            elif c1 == "Asus4":                     # the cadence: its 4th falls to the 3rd
                notes = CHORDS[c1][2][:4]
                strum(t0, notes, v0)
                single(t0 + 2 * beat, max(m for m in notes if m % 12 == 2) - 1, 0.83 * v0)
            else:                                   # G, then A: a strum for each
                strum(t0, CHORDS[c1][2][1:4], v0)
                strum(t0 + 2 * beat, CHORDS[c2][2][1:4], 0.9 * v0, anchor=False)
        else:                                       # lifted: higher, a little more motion
            v1 = HARP_LIFT[c1][0 if b["i"] in under else 1]
            if c2 is None and j % 4 == 0:
                strum(t0, v1, 0.4)
            elif c2 is None:
                for st, k, v in BROKEN:
                    single(t0 + st * s16, v1[k], v)
            elif c1 == "Asus4":
                strum(t0, v1, 0.4)
                single(t0 + 2 * beat, max(m for m in v1 if m % 12 == 2) - 1, 0.51)
            else:
                v2 = HARP_LIFT[c2][0 if b["i"] in under else 1]
                for t, m, v in ((t0, v1[0], 0.6), (t0 + 2 * beat, v2[2], 0.51),
                                (t0 + 3 * beat, v2[3], 0.53)):
                    single(t, m, v)
    strum(tf, CHORDS["Dend"][2], 0.47, spacing=HARP_SPREAD, fade=0.03)  # on the hit

    # long notes only: whatever is not an anchor keeps HARP_GAP from the notes around it
    events.sort(key=lambda e: e[1][0][0])
    anchors = [ev[0][0] for a, ev in events if a]
    last, kept = -math.inf, []
    for anchor, ev in events:
        nxt = next((s for s in anchors if s > ev[0][0] + 1e-9), math.inf)
        if anchor or (ev[0][0] - last >= HARP_GAP and nxt - ev[-1][0] >= HARP_GAP):
            kept += ev
            last = ev[-1][0]
    # the voice's room; and a note that would clash by a semitone with a later chord is
    # damped when that chord comes, as a harpist would
    changes, prev = [], ""
    for a, _, c in timeline + [(tf, tf, "Dend")]:
        if c != prev:
            changes.append((a, c))
            prev = c
    for t, m, v in kept:
        if m >= HARP_HIGH and not clear(t - 0.05, t + 0.6):
            continue
        end = next((a for a, c in changes if a > t + 0.05 and m % 12 not in pcs[c]
                    and any((m - q) % 12 in (1, 11) for q in pcs[c])), None)
        out["harp"].append((t, m, v, end))
    return out


# ------------------------------------------------------------------ sound sources

_TABLE_N = 4096
_tables: dict[int, np.ndarray] = {}
_harps: dict[tuple, np.ndarray] = {}
_bells: dict[tuple, np.ndarray] = {}


def saw_table(nh: int) -> np.ndarray:
    """One cycle of a band-limited sawtooth: harmonics 1..nh only, so nothing can alias, with a
    Lanczos taper against ringing; one extra sample closes the cycle for interpolation."""
    tab = _tables.get(nh)
    if tab is None:
        ph = np.arange(_TABLE_N) / _TABLE_N
        tab = np.zeros(_TABLE_N)
        for k in range(1, nh + 1):
            tab += np.sinc(k / (nh + 1)) / k * np.sin(2 * np.pi * k * ph)
        tab = np.append(tab, tab[0])
        _tables[nh] = tab
    return tab


def osc(tab: np.ndarray, freq, phase0: float, n: int | None = None) -> np.ndarray:
    """Reads a one-cycle table at the given frequency (Hz, a number or one a sample)."""
    if np.ndim(freq) == 0:
        pos = ((phase0 + float(freq) * np.arange(n) / SR) % 1.0) * _TABLE_N
    else:
        pos = ((phase0 + np.cumsum(freq) / SR) % 1.0) * _TABLE_N
    i = np.minimum(pos.astype(np.int64), _TABLE_N - 1)
    fr = pos - i
    return tab[i] + fr * (tab[i + 1] - tab[i])


def pad_voices(m: int, n: int, rng: np.random.Generator) -> np.ndarray:
    """One pad note, n samples, stereo: three saws detuned -9, 0 and +8 cents, each drifting
    slowly by a few cents, spread left, centre and right. Harmonics stop below 13 kHz."""
    f0 = hz(m)
    tab = saw_table(max(1, int(13000 / (f0 * 1.03))))
    t = np.arange(n) / SR
    out = np.zeros((n, 2))
    for cents, pos in ((-9.0, -0.8), (0.0, 0.0), (8.0, 0.8)):
        drift = rng.uniform(1.5, 3.5) * np.sin(2 * np.pi * rng.uniform(0.11, 0.29) * t
                                               + rng.uniform(0, 2 * np.pi))
        x = osc(tab, f0 * 2.0 ** ((cents + drift) / 1200.0), rng.random())
        th = (pos + 1.0) * math.pi / 4.0
        out[:, 0] += math.cos(th) * x
        out[:, 1] += math.sin(th) * x
    return out / 3.0


def harp_t60(m: float) -> float:
    """How long (s) a harp string's fundamental rings, to -60 dB (HARP_T60)."""
    return math.exp(float(np.interp(m, [a for a, _ in HARP_T60],
                                    [math.log(b) for _, b in HARP_T60])))


def harp_note(m: int, vel: float, cents: float = 0.0) -> np.ndarray:
    """A harp string plucked by a finger, mono, ringing out: harmonic partials stretched a
    little (HARP_STIFF), shaped by where the finger plucks (HARP_PLUCK: |sin(pi k p)| over
    k^0.53-0.65, softened above 2.4-3.6 kHz) and by the soundboard (+1 dB around 250 Hz,
    +2.5 dB near 1 kHz, falling 12 dB an octave above 4 kHz), nothing above 7 kHz. The
    fundamental rings for harp_t60(m), the upper partials die sooner (by k^0.8, and by
    (f/1.8 kHz)^2 more above that), so a note starts bright and settles to a round tone; a
    4.5 ms rise and a soft low thump of the finger (under 400 Hz, HARP_THUMP_DB under the
    note's peak). Harder notes are a touch brighter. `cents` tunes the string a little off."""
    bright = round(min(max(vel, 0.0), 1.0) * 10) / 10
    key = (m, bright, cents)
    x = _harps.get(key)
    if x is None:
        f0 = hz(m) * 2.0 ** (cents / 1200.0)
        t60 = harp_t60(m)
        n = int((1.25 * t60 + 0.1) * SR)
        t = np.arange(n) / SR
        x = np.zeros(n)
        soft, tilt = 1200.0 + 2400.0 * bright, 0.75 - 0.25 * bright
        for k in range(1, 25):
            fk = k * f0 * math.sqrt(1.0 + HARP_STIFF * k * k)
            if fk > 7000.0:
                break
            body = (1.0 * math.exp(-0.5 * (math.log2(fk / 250.0) / 0.8) ** 2)
                    + 2.5 * math.exp(-0.5 * (math.log2(fk / 1000.0) / 0.45) ** 2)
                    - 12.0 * max(0.0, math.log2(fk / 4000.0)))
            a = (abs(math.sin(math.pi * k * HARP_PLUCK)) / k ** tilt
                 * math.exp(-0.5 * (fk / soft) ** 2) * 10.0 ** (body / 20.0))
            tk = t60 if k == 1 else t60 / k ** 0.8 / (1.0 + (fk / 1800.0) ** 2)
            nk = min(n, int(1.4 * tk * SR))  # -84 dB by then
            x[:nk] += a * np.sin(2 * np.pi * fk * t[:nk]) * np.exp(-6.908 * t[:nk] / tk)
        na = int(HARP_RISE * SR)
        x[:na] *= rise(na)
        nt = int(0.05 * SR)
        th = signal.sosfilt(butter(2, 400, "low"),
                            np.random.default_rng(5000 + m).standard_normal(nt + 512))[512:]
        tt = np.arange(nt) / SR
        th *= (1.0 - np.exp(-tt / 0.0008)) * np.exp(-tt / 0.008)
        x[:nt] += th * (10.0 ** (HARP_THUMP_DB / 20.0) * np.abs(x).max() / np.abs(th).max())
        nf = int(0.1 * SR)
        x[-nf:] *= fall(nf)
        _harps[key] = x = x.astype(F32)
    return vel * x


def bell(m: int, vel: float) -> np.ndarray:
    """A small bell for the hook, mono: FM at 1:3.5 (partials at 2.5x and 4.5x the note: a
    bright 'ting' that fades within about 0.2 s) over a clear tone that rings about 2 s, and
    a soft octave. Harder notes ting brighter."""
    bright = round(min(max(vel, 0.0), 1.0) * 10) / 10
    key = (m, bright)
    x = _bells.get(key)
    if x is None:
        f0 = hz(m)
        n = int(2.4 * SR)
        t = np.arange(n) / SR
        index = 0.15 + 1.4 * bright * np.exp(-t / 0.09)
        x = np.sin(2 * np.pi * f0 * t + index * np.sin(2 * np.pi * 3.5 * f0 * t))
        x *= np.exp(-t / 0.8)
        x += 0.18 * np.sin(4 * np.pi * f0 * t) * np.exp(-t / 0.35)
        na = int(0.0015 * SR)
        x[:na] *= rise(na)
        nr = int(0.3 * SR)
        x[-nr:] *= fall(nr)
        _bells[key] = x = x.astype(F32)
    return vel * x


def bass_note(m: int, n_hold: int, vel: float, decay: float = 0.35,
              sustain: float = 0.78) -> np.ndarray:
    """A round sub with a 2nd, 3rd and 4th harmonic (0.5, 0.3, 0.15), so a laptop's small
    speakers, which play little under 150 Hz, still give the bass line."""
    nr = int(0.07 * SR)
    n = n_hold + nr
    t = np.arange(n) / SR
    ph = 2 * np.pi * hz(m) * t
    x = np.sin(ph) + 0.5 * np.sin(2 * ph) + 0.3 * np.sin(3 * ph) + 0.15 * np.sin(4 * ph)
    env = sustain + (1.0 - sustain) * np.exp(-t / decay)
    na = int(0.006 * SR)
    env[:na] *= rise(na)
    env[n_hold:] *= fall(nr)
    return vel * x * env / 1.5


def kick_sample(rng: np.random.Generator) -> np.ndarray:
    """A kick: a sine falling from 150 to 55 Hz, a 150 Hz knock (40 ms) and a soft tick
    (0.8-4 kHz, 2.5 ms) that a laptop can play, a little warmth."""
    n = int(0.5 * SR)
    t = np.arange(n) / SR
    f = 55.0 + 95.0 * np.exp(-t / 0.032)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.24) * (1 - np.exp(-t / 0.0012))
    knock = np.sin(2 * np.pi * 150.0 * t) * np.exp(-t / 0.04) * (1 - np.exp(-t / 0.001))
    tick = signal.sosfilt(butter(2, (800, 4000), "band"), rng.standard_normal(n)) \
        * np.exp(-t / 0.0025)
    x = np.tanh(1.5 * (body + 0.5 * knock + 0.25 * tick)) / np.tanh(1.5)
    x[-int(0.06 * SR):] *= fall(int(0.06 * SR))
    return x


def clap_sample(rng: np.random.Generator) -> np.ndarray:
    """A soft clap: three bursts of noise 8 ms apart, then a 60 ms tail; 1.2-6 kHz."""
    n = int(0.35 * SR)
    t = np.arange(n) / SR
    x = signal.sosfilt(butter(2, (1200, 6000), "band"), rng.standard_normal(n + 512))[512:]
    env = np.zeros(n)
    for k, g in enumerate((0.7, 0.85, 1.0)):
        s = int(round(k * 0.008 * SR))
        tt = t[: n - s]
        env[s:] += g * np.exp(-tt / 0.0028) * (1 - np.exp(-tt / 0.0002))
    s = int(round(0.016 * SR))
    env[s:] += 0.75 * np.exp(-t[: n - s] / 0.06)
    y = x * env
    y[-int(0.03 * SR):] *= fall(int(0.03 * SR))
    return y / np.abs(y).max()


def shaker_sample(rng: np.random.Generator) -> np.ndarray:
    """A shaker: 5-9 kHz noise, 5 ms in, 25 ms out."""
    n = int(0.15 * SR)
    t = np.arange(n) / SR
    x = signal.sosfilt(butter(2, (5000, 9000), "band"), rng.standard_normal(n + 512))[512:]
    y = x * (1 - np.exp(-t / 0.005)) * np.exp(-t / 0.025)
    y[-int(0.02 * SR):] *= fall(int(0.02 * SR))
    return y / np.abs(y).max()


def noise_hit(rng: np.random.Generator, seconds: float, decay: float, lo: float, hi: float,
              stereo: bool = False) -> np.ndarray:
    """Filtered noise with a fast attack and an exponential decay: hats and crashes."""
    n = int(round(seconds * SR))
    t = np.arange(n) / SR
    hp, lp = butter(4, lo, "high"), butter(2, hi, "low")
    x = np.stack([signal.sosfilt(lp, signal.sosfilt(hp, rng.standard_normal(n)))
                  for _ in range(2 if stereo else 1)], axis=1)
    env = np.exp(-t / decay) * (1 - np.exp(-t / 0.0004))
    env[-int(0.02 * SR):] *= fall(int(0.02 * SR))
    return x * env[:, None] if stereo else x[:, 0] * env


def crash_sample(rng: np.random.Generator, seconds: float = 3.0) -> np.ndarray:
    """A soft crash, stereo: noise in two bands (4-8 kHz ringing longer than 8-14 kHz) and,
    under it, the metal of six band-limited square waves at inharmonic pitches, as drum
    machines make cymbals."""
    n = int(round(seconds * SR))
    t = np.arange(n) / SR
    x = noise_hit(rng, seconds, 1.1, 4000, 8000, stereo=True)
    x += 0.7 * noise_hit(rng, seconds, 0.55, 8000, 14000, stereo=True)
    metal = np.zeros(n)
    for f in (205.3, 304.4, 369.6, 522.7, 540.0, 800.0):
        tab = saw_table(max(1, int(20000 / f)))
        ph = rng.random()
        metal += osc(tab, f, ph, n) - osc(tab, f, ph + 0.5, n)  # a square: two saws
    metal = signal.sosfilt(butter(4, 5000, "high"), metal)
    metal *= np.exp(-t / 0.9) * (1 - np.exp(-t / 0.0005))
    metal *= 0.3 * np.abs(x).max() / max(np.abs(metal).max(), 1e-9)
    d = int(0.0007 * SR)  # a touch of width
    x[:, 0] += metal
    x[d:, 1] += metal[: n - d]
    x[-int(0.05 * SR):] *= fall(int(0.05 * SR))[:, None]
    return x


def reverb_ir(rng: np.random.Generator, seconds: float = 2.4) -> np.ndarray:
    """A synthetic hall: early reflections, then decaying noise, darker as it dies away
    (low 1.3 s, middle 1.5 s, top 0.9 s to -60 dB), 16 ms pre-delay; stereo, decorrelated."""
    n = int(seconds * SR)
    t = np.arange(n) / SR
    bands = ((butter(2, 500, "low"), 1.3), (butter(2, (500, 3500), "band"), 1.5),
             (butter(2, 3500, "high"), 0.9))
    pre = int(0.016 * SR)
    ir = np.zeros((n, 2))
    for ch in range(2):
        w = rng.standard_normal(n)
        d = sum(signal.sosfilt(sos, w) * 10.0 ** (-3.0 * t / rt) for sos, rt in bands)
        d *= 1 - np.exp(-t / 0.02)
        for ms, g in ((7, .9), (13, .7), (19, .6), (27, .5), (37, .4), (49, .3)):
            d[int((ms + rng.uniform(-1.5, 1.5)) * SR / 1000)] += g * rng.choice((-1.0, 1.0))
        d[-int(0.1 * SR):] *= fall(int(0.1 * SR))
        ir[pre:, ch] = d[: n - pre]
        ir[:, ch] /= math.sqrt(float((ir[:, ch] ** 2).sum()))
    return ir


# ------------------------------------------------------------------ processing helpers

def butter(order: int, fc, btype: str) -> np.ndarray:
    return signal.butter(order, fc, btype, fs=SR, output="sos")


def rise(n: int) -> np.ndarray:
    return 0.5 - 0.5 * np.cos(np.pi * np.arange(n) / max(n, 1))


def fall(n: int) -> np.ndarray:
    return 0.5 + 0.5 * np.cos(np.pi * (np.arange(n) + 1) / max(n, 1))


def place(buf: np.ndarray, start: int, x: np.ndarray, gain: float = 1.0) -> None:
    """Adds x into buf from sample `start` on, cut to fit; mono x goes to both channels."""
    a, b = max(start, 0), min(start + len(x), len(buf))
    if b > a:
        seg = x[a - start:b - start]
        buf[a:b] += gain * (seg[:, None] if buf.ndim == 2 and seg.ndim == 1 else seg)


def pan(x: np.ndarray, p: float) -> np.ndarray:
    """Mono to stereo, constant power: p from -1 (left) to 1 (right)."""
    th = (p + 1.0) * math.pi / 4.0
    return np.stack((x * math.cos(th), x * math.sin(th)), axis=1)


def rbj(kind: str, fc: float, q: float, gain_db: float = 0.0) -> tuple:
    """Biquad coefficients (Robert Bristow-Johnson's cookbook): low-pass or peaking."""
    w = 2 * math.pi * fc / SR
    cw, al = math.cos(w), math.sin(w) / (2 * q)
    if kind == "low":
        b = [(1 - cw) / 2, 1 - cw, (1 - cw) / 2]
        a = [1 + al, -2 * cw, 1 - al]
    else:
        A = 10.0 ** (gain_db / 40.0)
        b = [1 + al * A, -2 * cw, 1 - al * A]
        a = [1 + al / A, -2 * cw, 1 - al / A]
    return np.array(b) / a[0], np.array(a) / a[0]


def moving_lowpass(x: np.ndarray, cutoff: np.ndarray, qs=(0.55, 1.35),
                   block: int = 128) -> np.ndarray:
    """A low-pass whose cutoff follows `cutoff` (Hz, one value a sample): cascaded 2-pole
    sections (4-pole with the default qs, a little resonance), new coefficients every 128
    samples (2.7 ms), the filter state carried across."""
    y = np.asarray(x, dtype=np.float64)
    mono = y.ndim == 1
    if mono:
        y = y[:, None]
    n = len(y)
    fcs = np.clip(cutoff[np.minimum(np.arange(0, n, block) + block // 2, n - 1)], 30, 0.45 * SR)
    for q in qs:
        out = np.empty_like(y)
        zi = np.zeros((2, y.shape[1]))
        for k, s in enumerate(range(0, n, block)):
            b, a = rbj("low", float(fcs[k]), q)
            out[s:s + block], zi = signal.lfilter(b, a, y[s:s + block], axis=0, zi=zi)
        y = out
    return y[:, 0] if mono else y


def ping_pong(x: np.ndarray, d: int, n: int, gain: float, fb: float, lp: float,
              taps: int = 6) -> np.ndarray:
    """A ping-pong delay of mono x: echoes every d samples, left and right in turn, each
    `fb` quieter and a little darker (1-pole low-pass at `lp`), high-passed at 300 Hz."""
    echo = np.zeros((n, 2), F32)
    y = signal.sosfilt(butter(1, 300, "high"), x)
    lpf = butter(1, lp, "low")
    for k in range(taps):
        y = signal.sosfilt(lpf, y)
        sh = (k + 1) * d
        if sh >= n:
            break
        echo[sh:, k % 2] += gain * fb ** k * y[: n - sh]
    return echo


def lufs(x: np.ndarray) -> float:
    """Integrated loudness (ITU-R BS.1770-4, EBU R128) of 48 kHz audio, mono or multichannel:
    K-weighting, 400 ms blocks every 100 ms, the -70 LUFS and relative -10 LU gates."""
    x = np.asarray(x, dtype=np.float64)
    if x.ndim == 1:
        x = x[:, None]
    y = signal.lfilter(*K_HIGHPASS, signal.lfilter(*K_SHELF, x, axis=0), axis=0)
    p = (y * y).sum(axis=1)
    hop, win = SR // 10, SR * 4 // 10
    if len(p) < win:
        return -math.inf
    c = np.concatenate(([0.0], np.cumsum(p)))
    starts = np.arange(0, len(p) - win + 1, hop)
    z = (c[starts + win] - c[starts]) / win
    with np.errstate(divide="ignore"):
        lk = -0.691 + 10 * np.log10(z)
    z1 = z[lk > -70]
    if not len(z1):
        return -math.inf
    rel = -0.691 + 10 * math.log10(z1.mean()) - 10
    return -0.691 + 10 * math.log10(z[(lk > -70) & (lk > rel)].mean())


def peak_envelope(x: np.ndarray, chunk: int = 5 * SR) -> np.ndarray:
    """Per sample, the highest true (4x oversampled) peak over the channels around it."""
    x = np.asarray(x, dtype=np.float64)
    if x.ndim == 1:
        x = x[:, None]
    n, pad = len(x), 64
    env = np.empty(n)
    for s in range(0, n, chunk):
        e = min(n, s + chunk)
        a, b = max(0, s - pad), min(n, e + pad)
        up = np.abs(signal.resample_poly(x[a:b], 4, 1, axis=0))
        up = up[(s - a) * 4:(e - a) * 4].reshape(e - s, 4, -1).max(axis=(1, 2))
        env[s:e] = np.maximum(up, np.abs(x[s:e]).max(axis=1))
    return env


def true_peak_db(x: np.ndarray) -> float:
    pk = float(peak_envelope(x).max())
    return 20 * math.log10(pk) if pk > 0 else -math.inf


def limiter(x: np.ndarray, ceiling_db: float, look: float = 0.003,
            hold: float = 0.04) -> tuple[np.ndarray, float]:
    """A look-ahead peak limiter on the true-peak envelope: the gain never lets a peak past
    the ceiling; it starts down 3 ms early, holds 40 ms and comes back over 3 ms.
    Returns the audio and the most it took off (dB)."""
    need = np.minimum(1.0, 10.0 ** (ceiling_db / 20.0) / np.maximum(peak_envelope(x), 1e-12))
    if need.min() >= 1.0:
        return x, 0.0
    L, H = max(1, int(look * SR)), int(hold * SR)
    size = L + H + 1  # m[k] = min(need[k-H .. k+L])
    m = ndimage.minimum_filter1d(need, size=size, origin=H - size // 2, mode="nearest")
    c = np.concatenate((np.full(L + 1, m[0]), m)).cumsum()
    g = (c[L + 1:] - c[:-L - 1]) / (L + 1)  # mean of m[n-L .. n], never above need[n]
    g = np.minimum(g, need)  # guards against rounding in the running sum
    return (x * (g[:, None] if x.ndim == 2 else g)).astype(x.dtype), \
        float(-20 * math.log10(g.min()))


def compress(x: np.ndarray, ratio: float = 2.0, knee: float = 6.0, attack: float = 0.012,
             release: float = 0.18, pct: float = 80.0) -> tuple[np.ndarray, float]:
    """Gentle bus compression: RMS detector (25 ms), threshold at the 80th percentile of the
    level, 2:1, soft knee; 1 ms control rate. Returns the audio and the most it took off."""
    hop = SR // 1000
    p = (np.asarray(x, dtype=np.float64) ** 2).mean(axis=1)
    nfr = len(p) // hop
    e = ndimage.uniform_filter1d(p[: nfr * hop].reshape(nfr, hop).mean(axis=1), 25,
                                 mode="nearest")
    lv = 10 * np.log10(e + 1e-12)
    thr = np.percentile(lv[lv > lv.max() - 50], pct)
    over = lv - thr
    slope = 1.0 - 1.0 / ratio
    want = np.where(over <= -knee / 2, 0.0,
                    np.where(over >= knee / 2, slope * over,
                             slope * (over + knee / 2) ** 2 / (2 * knee)))
    ca, cr = math.exp(-1 / (attack * 1000)), math.exp(-1 / (release * 1000))
    gr = np.empty(nfr)
    cur = 0.0
    for i, w in enumerate(want.tolist()):
        cur = w + (ca if w > cur else cr) * (cur - w)
        gr[i] = cur
    g = np.interp(np.arange(len(x)), (np.arange(nfr) + 0.5) * hop, 10 ** (-gr / 20))
    return (x * g[:, None]).astype(x.dtype), float(gr.max())


# ------------------------------------------------------------------ the parts

def sidechain(kicks: list, n: int) -> np.ndarray:
    """0-1: how much each kick is sounding (4 ms attack, 160 ms decay); for ducking."""
    imp = np.zeros(n)
    for t, v in kicks:
        k = int(round(t * SR))
        if 0 <= k < n:
            imp[k] += v
    tt = np.arange(int(0.8 * SR)) / SR
    shape = (1 - np.exp(-tt / 0.004)) * np.exp(-tt / 0.16)
    return np.minimum(signal.oaconvolve(imp, shape)[:n], 1.0).astype(F32)


def pad_cutoff(p: dict, seconds: float, chord_starts: list, n: int) -> np.ndarray:
    """The pads' filter (Hz, per sample): opening through the intro, lower in calm phrases
    than in lifted ones, down and opening again through the breakdown, closing over the last
    chord's tail; gliding 0.4 s between sections, a slow drift, and a breath that opens it a
    little at every chord."""
    bar, tf = p["bar"], p["final"]
    intro = max(1, p["intro_bars"]) * bar
    tc = np.arange(int(seconds * 100) + 2) / 100.0
    base = np.empty(len(tc))
    starts = np.array([b["t"] for b in p["bars"]])
    for i, t in enumerate(tc):
        if t >= tf:
            u = min(1.0, (t - tf) / max(seconds - tf, 1e-3))
            base[i] = CUT_LIFT * (CUT_END / CUT_LIFT) ** u
            continue
        b = p["bars"][int(np.searchsorted(starts, t, side="right")) - 1]
        if b["kind"] == "intro":
            base[i] = CUT_INTRO * (CUT_CALM / CUT_INTRO) ** min(1.0, t / intro)
        elif b["kind"] == "break":
            u = (b["j"] * bar + t - b["t"]) / (4 * bar)
            base[i] = CUT_BREAK * (CUT_LIFT / CUT_BREAK) ** u
        else:
            base[i] = CUT_LIFT if b["energy"] == "high" else CUT_CALM
    oct_ = ndimage.uniform_filter1d(np.log2(base), 40, mode="nearest")
    oct_ += 0.15 * np.sin(2 * np.pi * 0.065 * tc)
    for c in chord_starts:
        m = tc >= c
        oct_[m] += 0.3 * np.exp(-(tc[m] - c) / 0.5)
    return np.interp(np.arange(n) / SR, tc, 2.0 ** oct_)


def section_level(p: dict, seconds: float, n: int) -> np.ndarray:
    """Per sample, how loud the pads play (LEVEL by kind of bar), gliding 0.4 s from one
    section to the next; the last chord plays at 1."""
    tc = np.arange(int(seconds * 100) + 2) / 100.0
    starts = np.array([b["t"] for b in p["bars"]])
    idx = np.searchsorted(starts, tc, side="right") - 1
    lv = np.array([LEVEL[p["bars"][i]["energy"]] for i in idx])
    lv[tc >= p["final"]] = 1.0
    lv = ndimage.uniform_filter1d(lv, 40, mode="nearest")
    return np.interp(np.arange(n) / SR, tc, lv).astype(F32)


def render(seconds: float, bpm: float, seed: int, intro_bars: int = 1,
           hit_at: float | None = None, avoid=(), keep_stems: bool = False
           ) -> tuple[np.ndarray, dict]:
    n = int(round(seconds * SR))
    p = plan(seconds, bpm, intro_bars, hit_at)
    beat, bar, tf = p["beat"], p["bar"], p["final"]

    def rng(k: int) -> np.random.Generator:
        return np.random.default_rng([seed, k])

    sc = score(p, rng(1), avoid)
    duck = sidechain(sc["kick"], n)
    level = section_level(p, seconds, n)
    mix = np.zeros((n, 2), F32)
    send = np.zeros(n, F32)  # into the hall
    gains: dict[str, float] = {}
    kept: dict[str, np.ndarray] = {}

    def add(name: str, x: np.ndarray) -> None:
        """Brings a part to its loudness (STEM_LUFS), into the mix and into the hall."""
        lv = lufs(x)
        gains[name] = STEM_LUFS[name] - lv if math.isfinite(lv) else 0.0
        x = (x * 10.0 ** (gains[name] / 20.0)).astype(F32)
        mix[:] += x
        if name in SEND:
            send[:] += SEND[name] * x.mean(axis=1)
        if keep_stems:
            kept[name] = x

    # pads: chords tied when the same chord repeats at the same energy; lifted bars add the
    # top voice an octave up; the last one rings to the end
    chords: list[list] = []
    for a, z, c, energy in sc["chords"]:
        wide = energy == "high"
        if chords and chords[-1][2] == c and chords[-1][3] == wide \
                and abs(chords[-1][1] - a) < 1e-6:
            chords[-1][1] = z
        else:
            chords.append([a, z, c, wide])
    chords.append([tf, seconds, "Dend", True])
    pads = np.zeros((n, 2), F32)
    r = rng(2)
    nr = int(PAD_RELEASE * SR)
    for a, z, c, wide in chords:
        s0, s1 = int(round(a * SR)), int(round(z * SR))
        if c == "Dend":
            nn = n - s0
            t = np.arange(nn) / SR
            tau = max(0.3, (nn / SR - 0.7) / math.log(100))  # -40 dB at the very end
            env = np.where(t < 0.7, 1.0, np.exp(-(t - 0.7) / tau))
            env[: int(0.05 * SR)] *= rise(int(0.05 * SR))
        else:
            nn = s1 - s0 + nr
            env = np.ones(nn)
            na = min(int(PAD_ATTACK * SR), s1 - s0)
            env[:na] = rise(na)
            env[s1 - s0:] *= np.cos(0.5 * np.pi * (np.arange(nr) + 1) / nr)
        voicing = [(m, 1.0) for m in CHORDS[c][1]]
        if wide:
            voicing.append((CHORDS[c][1][-1] + 12, 0.45))
        for m, g in voicing:
            place(pads, s0, (pad_voices(m, nn, r) * (g * env)[:, None]).astype(F32))
    pads = moving_lowpass(pads, pad_cutoff(p, seconds, [c[0] for c in chords[1:]], n))
    pads = signal.sosfilt(butter(2, PAD_HIGHPASS, "high"), pads, axis=0)
    pads = signal.lfilter(*rbj("peak", 500, 0.8, -2.5), pads, axis=0).astype(F32)  # room: harp
    if p["intro_bars"]:
        intro = int(round(p["intro_bars"] * bar * SR))
        pads[:intro] *= (0.5 + 0.5 * rise(intro))[:, None]  # from -6 dB up through the intro
    add("pads", pads * (level * (1.0 - 0.3 * duck))[:, None])  # -3 dB on each kick
    del pads

    # the swells into each lift: the next chord rising from nothing, its filter opening
    swell = np.zeros((n, 2), F32)
    air = np.zeros((n, 2), F32)
    r = rng(3)
    crash = crash_sample(r).astype(F32)
    for x, strength, first in sc["lifts"]:
        s1 = int(round(x * SR))
        nn = min(int(bar * SR), s1)
        if nn < SR // 4:
            continue
        u = np.arange(nn) / nn
        env = u ** 2.5
        env[-int(0.012 * SR):] *= fall(int(0.012 * SR))
        sw = sum(pad_voices(m, nn, r) for m in CHORDS[first][1][:4]) * env[:, None]
        sw = moving_lowpass(sw, 350.0 * (2600.0 / 350.0) ** u, qs=(0.7,))
        place(swell, s1 - nn, (strength * sw).astype(F32))
        rz = noise_hit(r, nn / SR, 1e9, 5000, 11000, stereo=True) * (u ** 2.2 * 0.35)[:, None]
        rz[-int(0.015 * SR):] *= fall(int(0.015 * SR))[:, None]
        place(air, s1 - nn, (strength * rz).astype(F32))
        place(air, s1, crash, 0.8 if x >= tf else strength)
    for x, strength in sc["crash"]:
        place(air, int(round(x * SR)), crash, strength)
    add("swell", swell)
    add("air", air)
    del swell, air

    # the harp: every note rings until it dies away or is damped; each string a little out
    # of tune (within 3 cents), panned by pitch (low left, high right), at the level of the
    # bar it is plucked in; no delay, a generous send into the hall (SEND)
    tune = rng(9).uniform(-3.0, 3.0, 128)
    starts = np.array([b["t"] for b in p["bars"]])
    harp = np.zeros((n, 2), F32)
    nd = int(HARP_DAMP * SR)
    last = None
    for t, m, v, end in sorted(sc["harp"], key=lambda e: (e[1], e[0])):
        if m != last:  # string by string: only one string's sounds are kept at a time
            _harps.clear()
            last = m
        x = harp_note(m, v, float(tune[m]))
        if end is not None:
            x = x[: max(nd, int(round((end - t) * SR)) + nd)].copy()
            x[-nd:] *= fall(nd)
        i = int(np.searchsorted(starts, t + 0.01, side="right")) - 1
        g = 1.0 if t >= tf - 1e-6 else LEVEL[p["bars"][max(i, 0)]["energy"]]
        place(harp, int(round(t * SR)), pan(x, float(np.clip((m - 66) * 0.35 / 15, -.35, .35))),
              g)
    _harps.clear()
    add("harp", signal.sosfilt(butter(2, HARP_HIGHPASS, "high"), harp, axis=0).astype(F32))
    del harp

    # the hook's bell: its own, longer echoes
    d = int(round(0.75 * beat * SR))
    bells = np.zeros(n, F32)
    for t, m, v in sc["bell"]:
        place(bells, int(round(t * SR)), bell(m, v))
    bells = signal.sosfilt(butter(2, 12000, "low"),
                           signal.sosfilt(butter(2, 350, "high"), bells)).astype(F32)
    add("bell", pan(bells, 0.0).astype(F32) + ping_pong(bells, d, n, 0.3, 0.5, 5000))
    del bells

    # sub bass
    bass = np.zeros(n)
    for t, ln, m, v in sc["bass"]:
        place(bass, int(round(t * SR)), bass_note(m, int(ln * SR), v))
    s0 = int(round(tf * SR))
    place(bass, s0, bass_note(CHORDS["Dend"][0], max(1, n - s0 - int(0.07 * SR)), 1.0,
                              decay=1.2, sustain=0.0))
    bass = signal.sosfilt(butter(2, 420, "low"), bass) * (1.0 - 0.4 * duck)
    add("bass", pan(bass, 0.0).astype(F32))
    del bass

    # drums
    kick = np.zeros(n)
    k1 = kick_sample(rng(4))
    for t, v in sc["kick"]:
        place(kick, int(round(t * SR)), k1, v)
    add("kick", pan(kick, 0.0).astype(F32))
    del kick
    r = rng(5)
    closed = [noise_hit(r, 0.2, 0.022, 6500, 13000) for _ in range(6)]
    opened = [noise_hit(r, 0.6, 0.11, 6500, 13000) for _ in range(3)]
    hats = np.zeros((n, 2), F32)
    for i, (t, v, op) in enumerate(sc["hats"]):
        h = opened[i % 3] if op else closed[int(r.integers(6))]
        place(hats, int(round(t * SR)), pan(h, -0.3 if v < 0.4 else 0.3), v)  # ghosts left
    add("hats", hats)
    r = rng(8)
    claps = [clap_sample(r) for _ in range(4)]
    clap = np.zeros((n, 2), F32)
    for i, (t, v) in enumerate(sc["clap"]):
        place(clap, int(round(t * SR)), pan(claps[i % 4], (-0.08, 0.08)[i % 2]), v)
    add("clap", clap)
    shakes = [shaker_sample(r) for _ in range(6)]
    shaker = np.zeros((n, 2), F32)
    for i, (t, v) in enumerate(sc["shaker"]):
        place(shaker, int(round(t * SR)), pan(shakes[int(r.integers(6))], -0.4), v)
    add("shaker", shaker)
    del hats, clap, shaker

    # the hall: pads, harp, bell, swells, clap and crashes (SEND)
    ir = reverb_ir(rng(6))
    verb = np.stack([signal.oaconvolve(send, ir[:, ch])[:n] for ch in range(2)],
                    axis=1).astype(F32)
    del send
    verb = signal.sosfilt(butter(2, 8000, "low"), signal.sosfilt(butter(2, 350, "high"),
                                                                     verb, axis=0), axis=0)
    add("verb", verb * (1.0 - 0.2 * duck)[:, None])
    del verb
    info = dict(plan=p, score=sc, stem_gain_db=gains, bpm=p["bpm"], hook=sc["hook"])
    if keep_stems:
        info["stems"] = kept
    return master(mix, seconds, tf, info, rng(7)), info


def master(mix: np.ndarray, seconds: float, tf: float, info: dict,
           rng: np.random.Generator) -> np.ndarray:
    """EQ, glue, loudness, limiting, the ends, dither: 16-bit integers (n, 2)."""
    n = len(mix)
    mix = signal.sosfilt(butter(4, 35, "high"), mix, axis=0)  # nothing below 35 Hz
    mix = signal.lfilter(*rbj("peak", 300, 1.0, -2.0), mix, axis=0)  # less box in the low mids
    mix, info["compressor_max_db"] = compress(mix)
    edge = np.ones(n)
    na = int(0.002 * SR)  # the first hit starts on the first sample: a 2 ms fade only
    edge[:na] = rise(na)
    nr = int(min(1.5, 0.4 * (seconds - tf)) * SR)
    edge[n - nr:] *= fall(nr)  # the tail reaches exactly zero on the last sample
    mix *= edge[:, None]
    info["limiter_max_db"] = 0.0
    for _ in range(4):
        mix *= 10.0 ** ((TARGET_LUFS - lufs(mix)) / 20.0)
        mix, took = limiter(mix, CEILING_DBTP)
        info["limiter_max_db"] = max(info["limiter_max_db"], took)
        if abs(lufs(mix) - TARGET_LUFS) < 0.05:
            break
    tpdf = (rng.random(mix.shape) - rng.random(mix.shape)) * edge[:, None]
    pcm = np.clip(np.round(mix * 32767.0 + tpdf), -32768, 32767).astype(np.int16)
    for _ in range(3):  # the rounding must not push a peak over the limit
        tp = true_peak_db(pcm / 32768.0)
        if tp <= MAX_DBTP:
            break
        pcm = np.round(pcm * 10.0 ** ((MAX_DBTP - 0.1 - tp) / 20.0)).astype(np.int16)
    info["lufs"] = lufs(pcm / 32768.0)
    info["true_peak_dbtp"] = true_peak_db(pcm / 32768.0)
    return pcm


def write_wav(path: str, pcm: np.ndarray) -> None:
    tmp = path + ".part"
    with wave.open(tmp, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.astype("<i2").tobytes())
    os.replace(tmp, path)


def load_avoid(path: str) -> list[tuple[float, float]]:
    """Stretches of speech, (start, end) in seconds, from record_demo's timings.json (each
    scene's clip_start to its speech_end), add_music's mix.json ("speech"), or a plain JSON
    list of [start, end] pairs."""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if isinstance(data, dict) and "scenes" in data:
        pairs = [(s.get("clip_start"), s.get("speech_end") or s.get("clip_end"))
                 for s in data["scenes"]]
    elif isinstance(data, dict) and "speech" in data:
        pairs = data["speech"]
    else:
        pairs = data
    out = []
    for pr in pairs:
        a, b = (float(v) for v in pr)
        if b > a:
            out.append((a, b))
    return sorted(out)


def load_timings(path: str) -> dict:
    """The video's length, its payoff (the last scene's 'done') and its speech, from
    record_demo's timings.json."""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    done = [float(s["done"]) for s in data.get("scenes", []) if s.get("done") is not None]
    return dict(seconds=float(data["video"]["seconds"]), hit_at=done[-1] if done else None,
                avoid=load_avoid(path))


def describe(info: dict, seconds: float, bpm_asked: float) -> str:
    p = info["plan"]
    bar = p["bar"]
    names = {"intro": "intro", "low": "phrase, calm", "high": "phrase, lifted",
             "break": "breakdown", "ext": "cadence"}
    tempo = f"{p['bpm']:.2f} BPM"
    if abs(p["bpm"] - bpm_asked) > 1e-6:
        tempo += (f" ({bpm_asked:g} asked, {100 * (p['bpm'] / bpm_asked - 1):+.1f}% so the "
                  f"last chord lands at {p['final']:.3f} s)")
    lines = [f"D major, {tempo}, 4/4, a bar is {bar:.3f} s; {p['nbars']} bars, then the "
             f"last chord"]
    b = 0
    for kind, length, _ in p["sections"]:
        chords = []
        for x in p["bars"][b:b + length]:
            chords.append(" ".join(c for c, _, _ in x["chords"]))
        lines.append(f"  bars {b + 1:>2}-{b + length:<2} {b * bar:6.1f}-{(b + length) * bar:6.1f} s"
                     f"  {names[kind]:<15} | " + " | ".join(chords) + " |")
        b += length
    lines.append(f"  bar  {b + 1:>2}    {p['final']:6.1f}-{seconds:6.1f} s  last chord      "
                 f"| Dadd9 | (its tail: {seconds - p['final']:.1f} s)")
    hook = ", ".join(f"{w} at {t:.1f} s" for t, w in info["hook"]) or "none"
    lines.append(f"the hook: {hook}")
    lines.append(f"loudness {info['lufs']:.1f} LUFS, true peak {info['true_peak_dbtp']:.1f} dBTP"
                 f" (compressor up to {info['compressor_max_db']:.1f} dB, limiter up to "
                 f"{info['limiter_max_db']:.1f} dB)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", help="the WAV file to write (48 kHz stereo 16-bit)")
    ap.add_argument("--seconds", type=float,
                    help="length; the last chord's tail ends exactly here (default 110, or "
                         "the video's length with --timings)")
    ap.add_argument("--bpm", type=float, default=DEFAULT_BPM,
                    help=f"tempo, 60-180 (default {DEFAULT_BPM:g}); --hit-at nudges it")
    ap.add_argument("--seed", type=int, default=1,
                    help="for the noise, the drift and the human feel (default 1)")
    ap.add_argument("--intro-bars", type=int, default=1, choices=(0, 1, 2),
                    help="bars before the first phrase (default 1)")
    ap.add_argument("--hit-at", type=float, metavar="T",
                    help="land the last chord exactly at T seconds (at least 1.2 s before "
                         "the end), moving the tempo a little")
    ap.add_argument("--avoid", metavar="SPEECH.json",
                    help="keep the hook, the harp's high notes (D5 and up) and the last bell "
                         "out of these stretches of speech: timings.json, add_music's mix.json "
                         "or a list of [start, end] pairs")
    ap.add_argument("--timings", metavar="TIMINGS.json",
                    help="record_demo's timings.json: sets --seconds (the video's length), "
                         "--hit-at (the last scene's 'done') and --avoid (the speech) unless "
                         "they are given")
    a = ap.parse_args(argv)
    avoid: list[tuple[float, float]] = []
    try:
        if a.timings:
            tm = load_timings(a.timings)
            if a.seconds is None:
                a.seconds = tm["seconds"]
            if a.hit_at is None and tm["hit_at"] is not None:
                a.hit_at = min(tm["hit_at"], a.seconds - TAIL_MIN_HIT)
            if not a.avoid:
                avoid = tm["avoid"]
        if a.avoid:
            avoid = load_avoid(a.avoid)
    except (OSError, ValueError, KeyError, TypeError) as e:
        ap.error(f"could not read the timings or the speech: {e}")
    if a.seconds is None:
        a.seconds = 110.0
    if not MIN_SECONDS <= a.seconds <= MAX_SECONDS:
        ap.error(f"--seconds must be from {MIN_SECONDS:g} to {MAX_SECONDS:g}")
    if not 60 <= a.bpm <= 180:
        ap.error("--bpm must be from 60 to 180")
    if a.seed < 0:
        ap.error("--seed must be 0 or more")
    if a.hit_at is not None and not 0 < a.hit_at <= a.seconds - TAIL_MIN_HIT:
        ap.error(f"--hit-at must be from 0 to {a.seconds - TAIL_MIN_HIT:.2f} s "
                 f"(at least {TAIL_MIN_HIT:g} s before the end)")
    try:
        pcm, info = render(a.seconds, a.bpm, a.seed, a.intro_bars, a.hit_at, avoid)
    except ValueError as e:
        ap.error(str(e))
    write_wav(a.out, pcm)
    print(describe(info, a.seconds, a.bpm))
    print(f"wrote {a.out}: {len(pcm) / SR:.3f} s, {len(pcm)} samples a channel")
    return 0


if __name__ == "__main__":
    sys.exit(main())
