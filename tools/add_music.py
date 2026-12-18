#!/usr/bin/env python3
"""Mix background music under the spoken commands of Open Skydive's demo video.

    .venv/bin/python tools/add_music.py IN.mp4 MUSIC.wav OUT.mp4 [--voice VOICE.wav]
        [--bed-db -6] [--duck-db 12] [--duck-low-db 3] [--codec auto] [--kbps K]
        [--max-bytes 8000000] [--stems DIR]

For record_demo's videos, make the music for the video first, then mix it with the lossless
voice:
    .venv/bin/python tools/make_music.py music.wav --timings out/demo/timings.json
    .venv/bin/python tools/add_music.py out/demo.mp4 music.wav demo_music.mp4 \
        --voice video/voice.wav

The picture is copied untouched (-c:v copy: the same frames, color tags and timing, every
frame even when the video does not start at 0). The voice is kept exactly as it is, in the
middle: IN.mp4's own sound, placed by its own start time, or --voice, the same voice before
it was encoded (record_demo's video/voice.wav: it starts with the video), so that it goes
through AAC once only. The music goes under it:
  - between speech it sits --bed-db below the voice's loudness (EBU R128 integrated
    loudness of both, the voice as it plays on two speakers);
  - while the voice speaks it ducks by band (a 4th-order Linkwitz-Riley crossover at
    250 Hz): above, where the words are, a further --duck-db; below, only --duck-low-db, so
    the kick and the bass keep the groove going under every command. Both follow the
    voice's own envelope (10 ms frames): down over 150 ms ahead of each stretch of speech, so
    they are all the way down when a word starts, back up over 700 ms after it; pauses
    shorter than 0.6 s stay ducked, so it does not pump between words;
  - speech is the 10 ms frames over a gate 32 dB under the voice's loudness, raised to
    10 dB over its noise floor (the quietest tenth of its frames) when that is higher, so a
    noisy microphone does not count as speech all the time; sounds shorter than 30 ms do
    not count; it warns when over 60% of the video counts as speech;
  - music made for the video (within 0.1 s of its length) plays from the first frame to the
    last, with 20 ms and 250 ms edges (when the picture starts after the sound, the music
    starts with the picture); other music fades in over 1.5 s and out over 2.5 s;
  - a soft limiter keeps the mix at or under -1 dBTP: it acts only where the sum would go
    over, so a voice that is under the ceiling by itself is never touched;
  - AAC once, 48 kHz stereo, +faststart: Apple's AudioToolbox encoder (aac_at) at 96 kb/s
    when this ffmpeg has it, else ffmpeg's own at 128 kb/s (the same quality in the voice's
    band); if the file comes out over --max-bytes (8,000,000 by default: record_demo's
    limit), the sound is encoded again at the bit rate that fits, down to 48 kb/s.
Music more than 1 s shorter than the video is looped with a 2 s crossfade, and it says so:
better make it for the video with tools/make_music.py --timings (or --seconds); music up to
1 s short ends where it ends, its fade-out ending with it. Longer music is cut at the video's
end, under the fade-out.

mix_arrays(voice, music) does the mixing alone, on arrays, for a caller that encodes the
video itself (record_demo's final encode could use it; it does not yet); pcm16() makes its
result 16-bit.

--stems DIR also writes what went into the mix (voice.wav, music.wav as mixed, mix.wav, all
32-bit float) and mix.json (levels, gains, the stretches of speech) for checking.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import struct
import subprocess
import sys

import numpy as np
from scipy import signal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_music import fall, limiter, lufs, rise, true_peak_db  # noqa: E402

FFMPEG = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
FFPROBE = shutil.which("ffprobe") or "/opt/homebrew/bin/ffprobe"
SR = 48_000
FRAME = SR // 100          # the voice's envelope: 10 ms frames
ATTACK, RELEASE = 0.150, 0.700
GAP_HOLD = 0.6             # pauses shorter than this stay ducked
MIN_SOUND = 0.03           # voice sounds shorter than this do not duck the music
GATE_DB = 32.0             # speech: 10 ms frames within this of the voice's loudness...
FLOOR_DB = 10.0            # ...and this far over its noise floor
SPEECH_WARN = 0.6          # warn when more of the video than this counts as speech
CROSSOVER = 250.0          # Hz: below it the music ducks only --duck-low-db
FADE_IN, FADE_OUT = 1.5, 2.5    # music that is cut or looped
EDGE_IN, EDGE_OUT = 0.02, 0.25  # music made for the video: within FIT of its length
FIT = 0.1
PAD_MAX = 1.0              # music up to this much short ends early instead of looping
XFADE = 2.0                # crossfade when looping music that is too short
CEILING_DBTP = -1.0
MAX_BYTES = 8_000_000      # record_demo's MP4_LIMIT
MIN_KBPS = 48
KBPS = {"aac_at": 96, "aac": 128}  # the default bit rate of each encoder
NEEDS_FILTERS = ("aresample",)  # the voice's placement and every -ar/-ac conversion
NEEDS_ENCODERS = ("aac",)       # aac_at is used when it is there


class MixError(Exception):
    pass


def check_ffmpeg() -> list[str]:
    """Checks ffmpeg and ffprobe; returns the AAC encoders it has, the better first."""
    for exe in (FFMPEG, FFPROBE):
        if not os.path.exists(exe):
            raise MixError(f"{os.path.basename(exe)} not found (brew install ffmpeg)")
    filters = subprocess.run([FFMPEG, "-hide_banner", "-filters"], capture_output=True,
                             text=True, timeout=60).stdout.split()
    encoders = subprocess.run([FFMPEG, "-hide_banner", "-encoders"], capture_output=True,
                              text=True, timeout=60).stdout.split()
    missing = [f for f in NEEDS_FILTERS if f not in filters]
    missing += [e for e in NEEDS_ENCODERS if e not in encoders]
    if missing:
        raise MixError("this ffmpeg lacks " + ", ".join(missing))
    return [e for e in ("aac_at", "aac") if e in encoders]


def probe(path: str) -> dict:
    r = subprocess.run([FFPROBE, "-v", "error", "-show_entries",
                        "format=duration,size,start_time:stream=index,codec_type,codec_name,"
                        "width,height,channels,sample_rate,start_time,duration,color_space,"
                        "color_primaries,color_transfer,color_range,bit_rate,nb_frames",
                        "-of", "json", path], capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise MixError(f"ffprobe could not read {path}: {r.stderr.strip()[-300:]}")
    return json.loads(r.stdout)


def decode(path: str, channels: int, place: bool = False) -> np.ndarray:
    """The first audio stream as float32 (n, channels) at 48 kHz. With place, it is placed on
    the file's timeline: silence before it when it starts after 0, gaps filled."""
    af = ["-af", f"aresample={SR}:async=1:first_pts=0"] if place else []
    r = subprocess.run([FFMPEG, "-v", "error", "-nostdin", "-i", path, "-map", "0:a:0",
                        "-vn", "-sn", "-dn", *af, "-ar", str(SR), "-ac", str(channels),
                        "-f", "f32le", "-c:a", "pcm_f32le", "-"], capture_output=True,
                       timeout=600)
    if r.returncode:
        raise MixError(f"ffmpeg could not decode {path}: "
                       f"{r.stderr.decode(errors='replace').strip()[-300:]}")
    return np.frombuffer(r.stdout, "<f4").reshape(-1, channels)


def fit_length(music: np.ndarray, n: int) -> tuple[np.ndarray, int]:
    """Cut to n samples; pad with silence when up to PAD_MAX s short (looping for less would
    cross-fade the piece's ending into its opening); else loop with an equal-power
    crossfade. Returns it and the loops."""
    if len(music) >= n:
        return music[:n], 0
    if n - len(music) <= PAD_MAX * SR:
        return np.pad(music, ((0, n - len(music)), (0, 0))), 0
    xf = min(int(XFADE * SR), len(music) // 4)
    if xf < 1:
        raise MixError("the music is too short to loop")
    u = (np.arange(xf) + 0.5) / xf
    fin, fout = np.sin(0.5 * np.pi * u)[:, None], np.cos(0.5 * np.pi * u)[:, None]
    out, loops = music.astype(np.float64), 0
    while len(out) < n:
        out = np.concatenate((out[:-xf], out[-xf:] * fout + music[:xf] * fin, music[xf:]))
        loops += 1
    return out[:n], loops


def runs(mask: np.ndarray) -> list[tuple[int, int]]:
    d = np.diff(np.concatenate(([0], mask.astype(np.int8), [0])))
    return list(zip(np.flatnonzero(d == 1).tolist(), np.flatnonzero(d == -1).tolist()))


def speech(voice: np.ndarray, loud: float) -> tuple[list[tuple[int, int]], float, float]:
    """The stretches (in 10 ms frames) where the voice speaks: frames over the gate (GATE_DB
    under its loudness, or FLOOR_DB over its noise floor if that is higher), sounds shorter
    than MIN_SOUND dropped, pauses shorter than GAP_HOLD bridged. Returns them, the gate and
    the noise floor (dBFS: the 10th percentile of the frames that are not digital silence)."""
    nfr = -(-len(voice) // FRAME)
    p = np.zeros(nfr * FRAME)
    v = np.asarray(voice, dtype=np.float64)
    p[: len(v)] = (v ** 2).mean(axis=1) if v.ndim == 2 else v ** 2
    level = 10 * np.log10(p.reshape(nfr, FRAME).mean(axis=1) + 1e-20)
    live = level[level > -150]
    floor = float(np.percentile(live, 10)) if len(live) else -150.0
    thr = max(loud - GATE_DB, floor + FLOOR_DB, -70.0)
    found = [r for r in runs(level > thr) if r[1] - r[0] >= MIN_SOUND * 100]
    merged: list[list[int]] = []
    for a, b in found:
        if merged and a - merged[-1][1] < GAP_HOLD * 100:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged], thr, floor


def duck_db(stretches: list[tuple[int, int]], nfr: int, depth: float) -> np.ndarray:
    """dB to take off the music, per 10 ms frame: down `depth` in ATTACK, starting ATTACK
    before each stretch of speech; back up over RELEASE after it."""
    att = int(round(ATTACK * 100))
    target = np.zeros(nfr)
    for a, b in stretches:
        target[max(0, a - att):b] = depth
    down, up = depth / max(att, 1), depth / max(1, int(round(RELEASE * 100)))
    out = np.empty(nfr)
    cur = 0.0
    for i, t in enumerate(target.tolist()):
        cur = min(t, cur + down) if t > cur else max(t, cur - up)
        out[i] = cur
    return np.convolve(np.pad(out, 1, mode="edge"), np.ones(3) / 3, mode="valid")  # round


def crossover(x: np.ndarray, fc: float = CROSSOVER) -> tuple[np.ndarray, np.ndarray]:
    """A 4th-order Linkwitz-Riley crossover (two 2nd-order Butterworths in series a side):
    the two bands are in phase and add up to the whole, flat."""
    lo = np.vstack([signal.butter(2, fc, "low", fs=SR, output="sos")] * 2)
    hi = np.vstack([signal.butter(2, fc, "high", fs=SR, output="sos")] * 2)
    return signal.sosfilt(lo, x, axis=0), signal.sosfilt(hi, x, axis=0)


def mix_arrays(voice: np.ndarray, music: np.ndarray, bed_db: float = -6.0,
               duck: float = 12.0, duck_low: float = 3.0,
               parts: dict | None = None) -> tuple[np.ndarray, dict]:
    """The mix alone. voice: float, (n,) or (n, 1) or (n, 2), at 48 kHz, already on the
    video's timeline, n samples long (the video's length); music: float (m, 2) at 48 kHz.
    Returns the mix (n, 2) float64, at most CEILING_DBTP, and a report. With a dict for
    `parts`, also puts the voice and the music as mixed in it."""
    v = np.asarray(voice, dtype=np.float64)
    if v.ndim == 1:
        v = v[:, None]
    if v.shape[1] == 1:
        v = np.repeat(v, 2, axis=1)  # the same samples on both speakers
    n = len(v)
    v_lufs = lufs(v)
    if not math.isfinite(v_lufs):
        raise MixError("the voice is silent: there is nothing to set the music by")
    m, loops = fit_length(np.asarray(music, dtype=np.float64), n)
    m_lufs = lufs(m)
    if not math.isfinite(m_lufs):
        raise MixError("the music is silent")
    made = abs(len(music) - n) <= FIT * SR
    bed = v_lufs + bed_db - m_lufs  # dB on the music, between speech

    stretches, thr, floor = speech(v, lufs(v.mean(axis=1)))
    nfr = -(-n // FRAME)
    t_fr = (np.arange(nfr) + 0.5) * FRAME
    fin, fout = (EDGE_IN, EDGE_OUT) if made else (FADE_IN, FADE_OUT)
    mend = len(music) if len(music) < n and not loops else n  # where the music stops
    edge = np.ones(n)
    na, nb = min(mend, int(fin * SR)), min(mend, int(fout * SR))
    edge[:na] *= rise(na)
    edge[mend - nb:mend] *= fall(nb)
    lo, hi = crossover(m)
    bedded = np.zeros((n, 2))
    for band, depth in ((lo, duck_low), (hi, duck)):
        g = 10.0 ** ((bed - np.interp(np.arange(n), t_fr, duck_db(stretches, nfr, depth)))
                     / 20.0) * edge
        bedded += band * g[:, None]
    del lo, hi
    out, took = limiter(v + bedded, CEILING_DBTP)
    speaking = sum(b - a for a, b in stretches) / 100.0
    report = dict(
        samples=n, seconds=round(n / SR, 6),
        voice_lufs=round(v_lufs, 2), voice_true_peak_dbtp=round(true_peak_db(v), 2),
        voice_floor_dbfs=round(floor, 1), voice_gate_dbfs=round(thr, 1),
        speech=[[round(a / 100, 2), round(b / 100, 2)] for a, b in stretches],
        speech_seconds=round(speaking, 2), speech_share=round(speaking * SR / n, 3),
        music_seconds=round(len(music) / SR, 3), music_loops=loops, music_made_for_it=made,
        music_lufs=round(m_lufs, 2), music_gain_db=round(bed, 2), fades_s=[fin, fout],
        bed_db=bed_db, duck_db=duck, duck_low_db=duck_low, crossover_hz=CROSSOVER,
        limiter_db=round(took, 2), mix_lufs=round(lufs(out), 2),
        mix_true_peak_dbtp=round(true_peak_db(out), 2), warnings=[])
    if report["speech_share"] > SPEECH_WARN:
        report["warnings"].append(
            f"{100 * report['speech_share']:.0f}% of the video counts as speech (gate "
            f"{thr:.1f} dBFS, noise floor {floor:.1f} dBFS): the music stays ducked most of "
            f"the time; is the voice track noisy?")
    if parts is not None:
        parts["voice"], parts["music"] = v, bedded
    return out, report


def pcm16(x: np.ndarray, seed: int = 0) -> np.ndarray:
    """Float to 16-bit with TPDF dither: what the encoder gets."""
    r = np.random.default_rng(seed)
    d = r.random(x.shape) - r.random(x.shape)
    return np.clip(np.round(x * 32767.0 + d), -32768, 32767).astype("<i2")


def encode(in_mp4: str, pcm: np.ndarray, out_mp4: str, end: float, codec: str, kbps: int,
           max_bytes: int = MAX_BYTES) -> tuple[int, list[str]]:
    """IN.mp4's picture, copied, with pcm (16-bit (n, 2)) as its sound, AAC; again at a lower
    bit rate if the file is over max_bytes (0: no limit). Returns the bit rate used and
    warnings."""
    part = out_mp4 + ".part.mp4"
    data = np.ascontiguousarray(pcm, dtype="<i2").tobytes()
    warnings: list[str] = []
    while True:
        cmd = [FFMPEG, "-v", "error", "-nostdin", "-y", "-i", in_mp4,
               "-f", "s16le", "-ar", str(SR), "-ac", "2", "-i", "pipe:0",
               "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
               "-c:a", codec, "-b:a", f"{kbps}k", "-ar", str(SR), "-ac", "2",
               "-map_metadata", "0", "-movflags", "+faststart", "-t", f"{end:.6f}", part]
        r = subprocess.run(cmd, input=data, capture_output=True, timeout=1800)
        if r.returncode:
            if os.path.exists(part):
                os.remove(part)
            raise MixError("ffmpeg failed: " + r.stderr.decode(errors="replace").strip()[-600:])
        size = os.path.getsize(part)
        if not max_bytes or size <= max_bytes:
            break
        a = [s for s in probe(part)["streams"] if s["codec_type"] == "audio"]
        audio = int(a[0]["bit_rate"]) * end / 8 if a and a[0].get("bit_rate") else \
            kbps * 1000 * end / 8
        fit = int((max_bytes - (size - audio)) * 8 / end / 1000 * 0.97) // 8 * 8
        if fit >= kbps:
            fit = kbps - 8
        if fit < MIN_KBPS:
            warnings.append(f"the file is {size:,} bytes, over {max_bytes:,}, and the sound "
                            f"cannot go under {MIN_KBPS} kb/s: the picture is too big")
            break
        warnings.append(f"{size:,} bytes at {kbps} kb/s is over {max_bytes:,}: the sound "
                        f"again at {fit} kb/s")
        kbps = fit
    os.replace(part, out_mp4)
    return kbps, warnings


def mix(in_mp4: str, music_wav: str, out_mp4: str, bed_db: float = -6.0,
        duck: float = 12.0, duck_low: float = 3.0, codec: str = "auto",
        kbps: int | None = None, max_bytes: int = MAX_BYTES, voice_wav: str | None = None,
        stems: str | None = None) -> dict:
    have = check_ffmpeg()
    if codec == "auto":
        codec = have[0]
    elif codec not in have:
        raise MixError(f"this ffmpeg has no {codec} encoder")
    kbps = kbps or KBPS[codec]
    info = probe(in_mp4)
    vs = [s for s in info["streams"] if s["codec_type"] == "video"]
    aus = [s for s in info["streams"] if s["codec_type"] == "audio"]
    if not vs:
        raise MixError(f"{in_mp4} has no video")
    if not aus and not voice_wav:
        raise MixError(f"{in_mp4} has no sound: there is no voice to set the music by "
                       f"(or give it with --voice)")
    start = float(vs[0].get("start_time") or 0.0)
    dur = float(vs[0].get("duration") or info["format"]["duration"])
    end = start + dur  # the video's last moment on the file's timeline
    n = int(round(end * SR))

    if voice_wav:
        voice = decode(voice_wav, 1)  # it starts with the video, by record_demo's making
        src = voice_wav
    else:
        ch = 1 if int(aus[0].get("channels", 1)) == 1 else 2
        voice = decode(in_mp4, ch, place=True)
        src = in_mp4
    voice = np.pad(voice, ((0, max(0, n - len(voice))), (0, 0)))[:n]
    music_in = decode(music_wav, 2)
    lead = n - int(round(dur * SR))  # the sound before the first frame
    if lead > FIT * SR and abs(len(music_in) - (n - lead)) <= FIT * SR:
        music_in = np.pad(music_in, ((lead, 0), (0, 0)))  # made for the picture: with it
    parts: dict = {}
    try:
        out, report = mix_arrays(voice, music_in, bed_db, duck, duck_low, parts)
    except MixError as e:
        raise MixError(f"{src if 'voice' in str(e) else music_wav}: {e}") from None
    pcm = pcm16(out)
    used, warns = encode(in_mp4, pcm, out_mp4, end, codec, kbps, max_bytes)
    report["warnings"] += warns
    res = probe(out_mp4)
    report.update(video_start=start, video_seconds=dur, video_end=end, voice_from=src,
                  codec=codec, kbps=used, max_bytes=max_bytes,
                  mix_true_peak_dbtp=round(true_peak_db(pcm / 32768.0), 2),
                  out=dict(bytes=os.path.getsize(out_mp4), streams=res["streams"],
                           duration=float(res["format"]["duration"])))
    if stems:
        os.makedirs(stems, exist_ok=True)
        write_wav_f32(os.path.join(stems, "voice.wav"), parts["voice"])
        write_wav_f32(os.path.join(stems, "music.wav"), parts["music"])
        write_wav_f32(os.path.join(stems, "mix.wav"), out)
        with open(os.path.join(stems, "mix.json"), "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=1)
            fh.write("\n")
    return report


def write_wav_f32(path: str, x: np.ndarray) -> None:
    data = np.ascontiguousarray(x, dtype="<f4")
    ch = data.shape[1]
    with open(path, "wb") as fh:
        fh.write(b"RIFF" + struct.pack("<I", 36 + data.nbytes) + b"WAVE")
        fh.write(b"fmt " + struct.pack("<IHHIIHH", 16, 3, ch, SR, SR * ch * 4, ch * 4, 32))
        fh.write(b"data" + struct.pack("<I", data.nbytes) + data.tobytes())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inp", metavar="IN.mp4", help="the video; its sound is the voice")
    ap.add_argument("music", metavar="MUSIC.wav", help="the music (tools/make_music.py)")
    ap.add_argument("out", metavar="OUT.mp4")
    ap.add_argument("--voice", metavar="VOICE.wav",
                    help="the voice before encoding, starting with the video (record_demo's "
                         "video/voice.wav), instead of IN.mp4's sound")
    ap.add_argument("--bed-db", type=float, default=-6.0,
                    help="the music's loudness between speech, against the voice's "
                         "(default -6)")
    ap.add_argument("--duck-db", type=float, default=12.0,
                    help=f"how much further the music above {CROSSOVER:g} Hz goes down while "
                         f"the voice speaks (default 12)")
    ap.add_argument("--duck-low-db", type=float, default=3.0,
                    help=f"the same for the music below {CROSSOVER:g} Hz: the kick and the "
                         f"bass (default 3)")
    ap.add_argument("--codec", choices=("auto", "aac_at", "aac"), default="auto",
                    help="AAC encoder: auto is aac_at (Apple's) when ffmpeg has it, else aac")
    ap.add_argument("--kbps", type=int,
                    help="AAC bit rate (default 96 for aac_at, 128 for aac)")
    ap.add_argument("--max-bytes", type=int, default=MAX_BYTES,
                    help=f"lower the sound's bit rate until the file fits (default "
                         f"{MAX_BYTES}: record_demo's limit; 0: no limit)")
    ap.add_argument("--stems", metavar="DIR", help="also write the mix's parts and numbers")
    a = ap.parse_args(argv)
    if a.bed_db > 0 or a.duck_db < 0 or a.duck_low_db < 0:
        ap.error("--bed-db must be 0 or less, --duck-db and --duck-low-db 0 or more")
    if a.kbps is not None and not MIN_KBPS <= a.kbps <= 512:
        ap.error(f"--kbps must be from {MIN_KBPS} to 512")
    if a.max_bytes < 0:
        ap.error("--max-bytes must be 0 or more")
    ins = [os.path.abspath(p) for p in (a.inp, a.music, a.voice) if p]
    if os.path.abspath(a.out) in ins:
        ap.error("OUT.mp4 must be a new file")
    try:
        r = mix(a.inp, a.music, a.out, a.bed_db, a.duck_db, a.duck_low_db, a.codec, a.kbps,
                a.max_bytes, a.voice, a.stems)
    except MixError as e:
        print(f"add_music: {e}", file=sys.stderr)
        return 1
    if r["music_loops"]:
        print(f"note: the music is {r['music_seconds']:.1f} s and the video "
              f"{r['seconds']:.1f} s, so it was looped {r['music_loops']}x with a "
              f"{XFADE:g} s crossfade; better: tools/make_music.py --seconds "
              f"{r['seconds']:.3f}")
    elif not r["music_made_for_it"] and r["music_seconds"] < r["seconds"]:
        print(f"note: the music is {r['music_seconds']:.1f} s and the video "
              f"{r['seconds']:.1f} s, so it ends {r['seconds'] - r['music_seconds']:.1f} s "
              f"early")
    for w in r["warnings"]:
        print(f"warning: {w}")
    print(f"voice  {r['voice_lufs']:.1f} LUFS (on two speakers), true peak "
          f"{r['voice_true_peak_dbtp']:.1f} dBTP; speaking {r['speech_seconds']:.1f} s in "
          f"{len(r['speech'])} stretches (gate {r['voice_gate_dbfs']:.1f} dBFS)")
    print(f"music  {r['music_seconds']:.1f} s at {r['music_lufs']:.1f} LUFS, "
          f"{r['music_gain_db']:+.1f} dB: {-a.bed_db:g} dB under the voice between speech; "
          f"while it speaks {a.duck_db - a.bed_db:g} dB under it above {CROSSOVER:g} Hz, "
          f"{a.duck_low_db - a.bed_db:g} dB below; limiter took off {r['limiter_db']:.1f} dB "
          f"at most")
    o = r["out"]
    print(f"wrote {a.out}: {o['duration']:.3f} s, {o['bytes']:,} bytes, {r['codec']} at "
          f"{r['kbps']} kb/s; mix {r['mix_lufs']:.1f} LUFS, true peak "
          f"{r['mix_true_peak_dbtp']:.1f} dBTP (before AAC)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
