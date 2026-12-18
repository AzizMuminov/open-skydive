"""The voice path, timed, without a microphone or your screen: when speech events come, and
how soon after you stop talking the agent has decided, with the early request (voice.EARLY_S:
Whisper and Jev's first request start after 0.2 s of quiet, acting still waits for the 0.5 s
pause) and as before (everything at the pause).

Speech comes from `say -o` (written to a file, never played) and from the recordings in
docs/demo/voice, as 16 kHz WAV files that voice.Mic plays in real time. The agent runs on
tests/run.py's stand-in Mac with a rendered test screen, so nothing on your screen moves; its
decision model is a stand-in that answers after 430 ms (Jev's median), or Jev itself (--jev).

    .venv/bin/python tests/check_voice.py                # rules, events, decisions (stand-in)
    .venv/bin/python tests/check_voice.py --jev -n 3     # decisions with Jev, 3 rounds
    .venv/bin/python tests/check_voice.py --only events  # or rules, decisions

"rules" checks the early request with the stand-in: its answers are used only for the same
request, a failed, stale or stalled one doesn't hold up the pause, a server that may answer one
request at a time gets one at a time, it never acts, a risky step still waits for a yes heard
at the pause, and an exit word is never sent; that audio that ends right after the words is
still heard; and that Whisper's prompt names the apps running ("TextEdit", not "Text Edit"),
and not all the apps installed ("What's 8 plus 5", not "WhatsApp, 8 plus 5").
"""

from __future__ import annotations

import argparse
import io
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, HERE]

import numpy as np  # noqa: E402

import run  # noqa: E402  (the stand-in Mac; it also keeps the agent's printing per thread)
import agent  # noqa: E402
import decide  # noqa: E402
import voice  # noqa: E402  (loads the speech model)
from scenarios import CASES, RUNNING, SCREEN_INFO  # noqa: E402

DEMO = os.path.join(ROOT, "docs", "demo", "voice")
WORK = os.path.join(tempfile.gettempdir(), "open-skydive-check-voice")  # the clips, remade each run
LEAD_S, TAIL_S = 1.0, 2.0  # silence before the speech (its first 0.5 s is room noise) and after
JEV_MS = 430               # the stand-in answers after this long: Jev's median for this request
CASE = {c.id: c for c in CASES}
CONFIGS = {  # name: (EARLY_S, PAUSE_S)
    # as before this change: no early request, and the pause came after 0.55 s of quiet (0.05 s
    # added up ten times stayed just under 0.5)
    "before": (0.55, 0.55),
    "now": (0.2, 0.5),
}


@dataclass
class Clip:
    name: str
    parts: list        # "say:words", "demo:name" (docs/demo/voice/name.m4a), or seconds of quiet
    case: str          # the scenario it is said in (its screen, and the steps expected)
    stand_in: bool     # the stand-in decision model knows what to answer
    wav: str = ""
    samples: np.ndarray = field(default=None, repr=False)
    tail: float = TAIL_S  # seconds of quiet after the words

    @property
    def words(self) -> str:
        return " ".join(f"({p} s)" if isinstance(p, float) else repr(p[4:]) if p[:4] == "say:"
                        else f"(recording {p[5:]})" for p in self.parts)


CLIPS = [
    Clip("open-safari", ["say:Open Safari"], "sp-open", True),
    Clip("uh", ["say:Open the", 0.8, "say:downloads folder"], "sp-uh", True),  # half a phrase
    Clip("quick", ["say:Open the", 0.3, "say:downloads folder"], "sp-uh", True),  # early, no pause
    Clip("sp-calc", ["demo:sp-calc"], "sp-calc", False),
    Clip("web-search", ["demo:web-search"], "web-search", False),
    Clip("finder-drag", ["demo:finder-drag"], "finder-drag", False),
]


# ---------------------------------------------------------------- audio

def convert(src: str, dst: str) -> None:
    """Any audio file to 16 kHz mono 16-bit WAV (afconvert comes with macOS; else ffmpeg)."""
    if shutil.which("afconvert"):
        cmd = ["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", src, dst]
    else:
        cmd = ["ffmpeg", "-loglevel", "error", "-y", "-i", src, "-ar", "16000", "-ac", "1",
               "-c:a", "pcm_s16le", dst]
    subprocess.run(cmd, check=True)


def read_wav(path: str) -> np.ndarray:
    f, channels, _, size, head = voice._open_audio(path)
    with f:
        data = head + (f.read(size) if size else f.read())
    data = data[:len(data) - len(data) % (2 * channels)]
    x = np.frombuffer(data, "<i2").astype(np.float32) / 32768
    return x.reshape(-1, channels).mean(axis=1) if channels > 1 else x


def part(p, n: int) -> np.ndarray:
    if isinstance(p, float):
        return np.zeros(int(p * voice.RATE), np.float32)
    kind, what = p.split(":", 1)
    wav = os.path.join(WORK, f"part{n}.wav")
    if kind == "say":  # to a file only: nothing is played
        aiff = os.path.join(WORK, f"part{n}.aiff")
        subprocess.run(["say", "-o", aiff, what], check=True)
        convert(aiff, wav)
    else:
        convert(os.path.join(DEMO, what + ".m4a"), wav)
    return read_wav(wav)


def make_clips(clips: list[Clip]) -> None:
    os.makedirs(WORK, exist_ok=True)
    n = 0
    for clip in clips:
        pieces = []
        for p in clip.parts:
            n += 1
            pieces.append(part(p, n))
        x = np.concatenate([np.zeros(int(LEAD_S * voice.RATE), np.float32), *pieces,
                            np.zeros(int(clip.tail * voice.RATE), np.float32)])
        clip.samples, clip.wav = x, os.path.join(WORK, clip.name + ".wav")
        with wave.open(clip.wav, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(voice.RATE)
            w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def speech_ends(x: np.ndarray, threshold: float) -> list[float]:
    """Where speech stops, in seconds of audio: the end of each 50 ms block louder than the
    speech threshold that a quiet one follows (as voice.Mic counts its quiet from)."""
    n = len(x) // voice.BLOCK
    loud = [voice._rms(x[k * voice.BLOCK:(k + 1) * voice.BLOCK]) > threshold for k in range(n)]
    return [(k + 1) * voice.BLOCK_S for k in range(n) if loud[k] and (k + 1 == n or not loud[k + 1])]


def since_speech(t: float, mic, ends: list[float]) -> float:
    """Seconds from the end of the speech before wall-clock time `t` to `t`."""
    a = t - mic.t0
    return a - max((e for e in ends if e <= a), default=0.0)


MICS: list = []  # the microphones voice_loop made, to know when their audio started


class Mic(voice.Mic):
    def __init__(self, source=None):
        assert source is not None, "no microphone here"
        super().__init__(source)
        MICS.append(self)


voice.Mic = Mic


# ---------------------------------------------------------------- stand-ins

class Log:
    dir = None

    def __init__(self):
        self.records: list[tuple[float, dict]] = []

    def save(self, record: dict, shot=None, marks=None) -> None:
        self.records.append((time.time(), record))

    def flush(self) -> None:
        pass


class TimedMac(run.FakeMac):
    """The stand-in Mac, noting when each action came."""

    def __init__(self, screens, case):
        super().__init__(screens, case)
        self.times: list[float] = []

    def _act(self, a) -> None:
        self.times.append(time.time())
        super()._act(a)


def noul(p: float) -> dict:
    return {"type": "noul", "noul": p}


def pick(probs: dict) -> dict:
    best = max(probs, key=probs.get)
    return {"type": "choice", "choice": best, "confidence": probs[best], "probabilities": probs}


class Conn:
    """An open connection, for the stand-in."""
    sock = True

    def close(self) -> None:
        self.sock = None


class StandIn(decide.Jev):
    """A decision model that answers after JEV_MS (or `slow[words]` seconds), as Jev would
    for the few things the clips say. Never connects anywhere."""

    def __init__(self):
        super().__init__("", url="http://localhost:9/v1/decisions", model="stand-in")
        self.sees = True  # asked what Jev is asked
        self.parallel = True  # answers requests side by side, as Jev on OpenRouter does
        self.calls: list[dict] = []  # shared with its clones
        self.slow: dict[str, float] = {}
        self.fail_early = False
        self.early_s: float | None = None  # an early request takes this long (stalled)

    def connect(self) -> None:
        self.conn = self.conn or Conn()

    def ask(self, state, questions, images=None) -> dict:
        t, said = time.time(), state["what_the_user_said"]
        early = threading.current_thread().name == "early-request"
        time.sleep(self.early_s if early and self.early_s is not None
                   else self.slow.get(said, JEV_MS / 1000))
        self.calls.append({"said": said, "early": early, "start": t, "end": time.time()})
        self.last_ms = (time.time() - t) * 1000
        if early and self.fail_early:
            raise decide.DecisionError("The stand-in failed on purpose.")
        return {k: v for k, v in answers(said).items() if k in questions}


def answers(said: str) -> dict:
    s = said.lower().strip(" .,!?")
    done = {"finished": noul(0.95), "has_command": noul(0.95), "risky": noul(0.02),
            "last_step": noul(0.95), "steps_needed": pick({"1": 0.95}),
            "get_to": pick({"getting_there_is_all": 0.95})}
    if "downloads folder" in s:
        return {**done, "action": pick({"open_folder": 0.95}), "folder": pick({"Downloads": 0.95})}
    if "safari" in s:
        return {**done, "action": pick({"open_app": 0.95}), "app": pick({"Safari": 0.95})}
    if s in ("yes", "go ahead"):
        return {"finished": noul(0.95), "has_command": noul(0.9), "confirms": noul(0.95)}
    if s.endswith(" the") or s == "open":  # cut off
        return {"finished": noul(0.05), "has_command": noul(0.9)}
    return {"finished": noul(0.95), "has_command": noul(0.05)}  # not a command


# ---------------------------------------------------------------- rules

def check_rules(screens: dict) -> list[str]:
    """The early request with the stand-in decision model, without audio but for the last three
    checks. Returns what went wrong."""
    wrong: list[str] = []

    def brain(case: str = "sp-uh"):
        fake = TimedMac(screens, CASE[case])
        fake.expect = run.Expect(CASE[case].steps)
        jev, log = StandIn(), Log()
        return agent.Brain(jev, log, env=fake), fake, jev, log

    def listened(log: Log) -> list[dict]:
        return [r for _, r in log.records if r.get("kind") == "listen"]

    def check(ok: bool, what: str) -> None:
        print(f"  {'ok  ' if ok else 'FAIL'} {what}")
        if not ok:
            wrong.append(what)

    said = "Open the downloads folder"
    b, fake, jev, log = brain()
    shot = b.look()
    b.hear_early(said, shot)
    check(not fake.actions and b.pending is None, "the early request does nothing but ask")
    t = time.time()
    acted = b.hear(said, shot)
    took = time.time() - t
    r = listened(log)[0]
    check(acted and len(fake.actions) == 1 and len(jev.calls) == 1 and jev.calls[0]["early"]
          and r.get("early") == "used",
          f"same request: the early answer is used, one request in all (hear() took {took * 1000:.0f} ms"
          f", waited {r.get('early_wait_ms')} ms)")

    b, fake, jev, log = brain()
    shot = b.look()
    b.hear_early("Open the", shot)
    acted = b.hear("Open the", shot)
    check(not acted and not fake.actions and listened(log)[0]["decision"] == "wait",
          "half a phrase: asked early, and at the pause nothing is done")

    b, fake, jev, log = brain()
    shot = b.look()
    b.hear_early(said, shot)
    early = b._early
    fake.mouse = (0.2, 0.3)  # the pointer moved before the pause: not the same request
    b.hear(said, shot)
    wait([early.answer], timeout=2)  # sent first, but it may end after hear()'s own request
    r = listened(log)[0]
    check(len(jev.calls) == 2 and r.get("early") == "not used: the request changed"
          and len(fake.actions) == 1, "changed request: asked again, the early answer dropped")

    b, fake, jev, log = brain()
    jev.early_s = 10.0  # its connection stalled
    shot = b.look()
    b.hear_early(said, shot)
    t = time.time()
    b.hear(said, shot)
    took = time.time() - t
    r = listened(log)[0]
    check(str(r.get("early", "")).startswith("no answer") and len(fake.actions) == 1
          and took < agent.EARLY_MAX_S + JEV_MS / 1000 + 0.3,
          f"an early request that hangs holds up the pause {agent.EARLY_MAX_S:g} s, then it is "
          f"asked again (hear() took {took * 1000:.0f} ms)")

    b, fake, jev, log = brain()
    jev.parallel = False  # a server that may answer one request at a time (Ollaya on this Mac)
    jev.slow = {"Open the": 1.0}
    shot = b.look()
    b.hear_early("Open the", shot)
    b.hear_early("Open the downloads", shot)  # then speech went on, twice
    b.hear_early(said, shot)
    out = b._early_asks
    b.hear(said, shot)
    deadline = time.time() + 2
    while len(jev.calls) < 2 and time.time() < deadline:  # "Open the" ends after hear()
        time.sleep(0.01)
    check(out == 1 and len(jev.calls) == 2 and sum(c["early"] for c in jev.calls) == 1
          and len(fake.actions) == 1,
          "a server that may answer one request at a time gets one early request at a time")

    b, fake, jev, log = brain()

    def idle() -> set[Conn]:  # the idle clients' connections, once those connecting are done
        deadline = time.time() + 2
        while (b._early_out or len(b._early_jevs) < agent.EARLY_CLIENTS) \
                and time.time() < deadline:
            time.sleep(0.01)
        return {j.conn for j, *_ in b._early_jevs}

    def age(asked: bool) -> None:  # as if connected (or last used) EARLY_FRESH_S + 1 s ago
        b._early_jevs = [(j, s - agent.EARLY_FRESH_S - 1, asked) for j, s, _ in b._early_jevs]

    b.warm_early()
    first = idle()
    b.warm_early()
    kept = idle() == first
    age(False)
    b.warm_early()
    again = idle()
    age(True)
    b.warm_early()
    check(len(first) == agent.EARLY_CLIENTS and kept and not again & first and idle() == again,
          f"warmed clients connect again {agent.EARLY_FRESH_S:g} s after connecting if they "
          f"have carried no request (else after {agent.EARLY_IDLE_S:g} s idle)")

    b, fake, jev, log = brain()
    jev.fail_early = True
    shot = b.look()
    b.hear_early(said, shot)
    b.hear(said, shot)
    r = listened(log)[0]
    check(str(r.get("early", "")).startswith("failed") and len(fake.actions) == 1,
          "early request failed: asked again at the pause, and done")

    b, fake, jev, log = brain()
    jev.slow = {"Open the": 3.0}
    shot = b.look()
    b.hear_early("Open the", shot)  # then speech went on before the pause
    b.hear_early(said, shot)
    t = time.time()
    b.hear(said, shot)
    took = time.time() - t
    check(took < JEV_MS / 1000 + 0.3 and len(fake.actions) == 1,
          f"a stale early request still out (3 s) doesn't hold up the pause (hear() took "
          f"{took * 1000:.0f} ms)")

    b, fake, jev, log = brain()
    shot = b.look()
    b.hear(said, shot)  # acts: the next words may continue it
    b.hear_early("thanks", shot)
    time.sleep(0.35)  # the pause comes later: 'seconds_ago' must not differ
    b.hear("thanks", shot)
    r = listened(log)[-1]
    check(r.get("early") == "used" and "previous_command" in r["state"],
          "right after a command (its time in the request): the early answer is used")

    b, fake, jev, log = brain()
    did = []
    b.pending = agent.Pending("empty the trash", "empty the Trash",
                              lambda: did.append(1) or "Emptied the Trash.", time.time(),
                              finishes=True)
    shot = b.look()
    b.hear_early("yes", shot)
    time.sleep(JEV_MS / 1000 + 0.1)  # its answer is in
    check(not did and b.pending is not None, "a 'yes' heard early doesn't do the risky step")
    b.hear("yes", shot)
    check(did == [1] and b.pending is None and listened(log)[0].get("early") == "used",
          "the 'yes' at the pause does it (with the early answer)")

    clip = Clip("quit", ["say:Stop listening"], "sp-uh", True)  # ('quit' alone is too short)
    make_clips([clip])
    b, fake, jev, log = brain()
    voice.EARLY_S, voice.PAUSE_S = CONFIGS["now"]
    out = run._local.out = io.StringIO()
    try:
        agent.voice_loop(b, clip.wav)
    finally:
        run._local.out = None
    check(not jev.calls and "The voice input ended" not in out.getvalue(),
          "an exit word ('stop listening') is not sent early, and ends the voice loop")

    clip = Clip("cut-off", ["say:Open Safari"], "sp-open", True, tail=0.0)  # no quiet after it
    make_clips([clip])
    b, fake, jev, log = brain("sp-open")
    out = run._local.out = io.StringIO()
    try:
        agent.voice_loop(b, clip.wav)
    finally:
        run._local.out = None
    check(len(fake.times) == 1 and "The voice input ended" in out.getvalue(),
          "audio that ends right after the words: they are done, then the voice loop ends")

    clip = Clip("textedit", ["say:Switch to TextEdit"], "sp-open", True)
    calc = next(c for c in CLIPS if c.name == "sp-calc")
    make_clips([clip, calc])
    b, fake, jev, log = brain("sp-open")
    out = run._local.out = io.StringIO()
    try:
        agent.voice_loop(b, clip.wav)  # names the test Mac's likely apps to Whisper
    finally:
        run._local.out = None
    heard = [r["said"] for r in listened(log)] or [""]
    prompt = voice._prompt
    blocks = [calc.samples[i:i + voice.BLOCK] for i in range(0, len(calc.samples), voice.BLOCK)]
    calc_heard = [t for kind, t in voice.Mic(iter(blocks)).events() if kind == "pause"] or [""]
    check(all("TextEdit" in h for h in heard) and all(a in prompt for a in RUNNING)
          and voice.prompt_tokens(prompt) <= voice.prompt_room()[1] and "8" in calc_heard[-1]
          and "WhatsApp" not in calc_heard[-1],
          f"Whisper's prompt names the running apps, not the others: 'Switch to TextEdit' heard "
          f"as {heard[-1]!r}, 'Open Calculator. What's 8 plus 5?' as {calc_heard[-1]!r}")
    return wrong


# ---------------------------------------------------------------- events

def show_events(clips: list[Clip]) -> None:
    print("\nSpeech events, seconds after the end of speech (the end of the last 50 ms louder "
          "than the speech threshold):")
    for clip in clips:
        print(f"{clip.name}: {clip.words}")
        for name, (early_s, pause_s) in CONFIGS.items():
            voice.EARLY_S, voice.PAUSE_S = early_s, pause_s
            mic = Mic(clip.wav)
            ends = speech_ends(clip.samples, mic.threshold)
            shown, last = [], None
            for kind, text in mic.events():
                if kind == "start":
                    continue
                said = f" {text!r}" if text != last else ""
                last = text
                shown.append(f"{kind} +{since_speech(time.time(), mic, ends):.2f}{said}")
            print(f"  {name:7s} " + "   ".join(shown))


# ---------------------------------------------------------------- decisions

def run_clip(clip: Clip, config: str, jev, screens: dict) -> dict:
    """The clip through agent.voice_loop on the stand-in Mac: for each pause it acted on or
    not, what was said and decided, and when, after the end of speech."""
    voice.EARLY_S, voice.PAUSE_S = CONFIGS[config]
    case = CASE[clip.case]
    fake = TimedMac(screens, case)
    fake.expect = run.Expect(case.steps)
    log = Log()
    b = agent.Brain(jev, log, env=fake)
    heard = []
    hear = b.hear

    def timed_hear(said, shot, final=False):
        heard.append((time.time(), len(log.records), len(fake.times)))
        return hear(said, shot, final)

    b.hear = timed_hear
    verdict = "pass"
    run._local.out = io.StringIO()
    try:
        agent.voice_loop(b, clip.wav)
        if not fake.expect.complete():
            verdict = "did not do " + " or ".join(fake.expect.missing())
    except run.Mismatch as e:
        verdict = f"wrong: {e}"
    finally:
        run._local.out = None
        b.pool.shutdown(wait=False)
        b.workers.shutdown(wait=False)
    mic = MICS[-1]
    ends = speech_ends(clip.samples, mic.threshold)
    pauses = []
    for k, (t, n_records, n_actions) in enumerate(heard):
        later = heard[k + 1][0] if k + 1 < len(heard) else float("inf")
        record = next(((s, r) for s, r in log.records[n_records:] if r.get("kind") == "listen"),
                      None)
        if not record:
            continue
        at, r = record
        end = t - since_speech(t, mic, ends)
        acts = [x for x in fake.times[n_actions:] if x < later]
        pauses.append({"said": r["said"], "decision": r.get("decision", "?"),
                       "early": r.get("early", ""), "wait_ms": r.get("early_wait_ms"),
                       "decided": at - end, "acted": acts[0] - end if acts else None})
    return {"clip": clip.name, "config": config, "verdict": verdict, "pauses": pauses}


def show_decisions(clips: list[Clip], rounds: int, real: bool, screens: dict) -> list[str]:
    who = "Jev" if real else f"the stand-in decision model ({JEV_MS} ms)"
    print(f"\nFrom the end of speech to the decision (hear() has Jev's answers) and the first "
          f"action, with {who}, {rounds} round(s):")
    if real:
        try:
            key = decide.api_key()
        except decide.DecisionError as e:
            raise SystemExit(str(e))

    def model():
        if not real:
            return StandIn()
        jev = run.TimedJev(key)
        jev.connect()  # as warm as the early request's clients, to compare fairly
        return jev

    results, wrong = [], []
    for k in range(rounds):
        for clip in clips:
            for config in (CONFIGS if k % 2 == 0 else reversed(list(CONFIGS))):
                res = run_clip(clip, config, model(), screens)
                results.append(res)
                steps = "; ".join(
                    f"{p['said']!r}: {p['decision']} +{p['decided']:.2f}s"
                    + (f", acted +{p['acted']:.2f}s" if p["acted"] is not None else "")
                    + (f" [early {p['early']}"
                       + (f", waited {p['wait_ms']} ms]" if p["wait_ms"] is not None else "]")
                       if p["early"] else "")
                    for p in res["pauses"])
                print(f"  {clip.name:12s} {config:7s} {res['verdict']:5s} {steps}")
                if res["verdict"] != "pass":
                    wrong.append(f"{clip.name} ({config}): {res['verdict']}")
    print("\nMedian from the end of speech to the decision that acts (and to its first action):")
    for clip in clips:
        row = []
        for config in CONFIGS:
            acted = [p for r in results if r["clip"] == clip.name and r["config"] == config
                     for p in r["pauses"][-1:] if p["acted"] is not None]  # the one that acted last
            if acted:
                row.append(f"{config} {statistics.median(p['decided'] for p in acted):.2f}s "
                           f"({statistics.median(p['acted'] for p in acted):.2f}s)")
        print(f"  {clip.name:12s} " + "   ".join(row))
    return wrong


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--jev", action="store_true",
                   help="decide with Jev itself (uses the OpenRouter key; a few requests a clip)")
    p.add_argument("-n", "--rounds", type=int, default=2, help="rounds of the decisions")
    p.add_argument("--only", choices=["rules", "events", "decisions"])
    p.add_argument("clips", nargs="*", help="clip names (default: all)")
    args = p.parse_args()
    clips = [c for c in CLIPS if not args.clips or c.name in args.clips]
    print(f"Loading the test screens; clips in {WORK}")
    names = sorted(SCREEN_INFO)
    with ThreadPoolExecutor(8) as pool:
        screens = dict(zip(names, pool.map(run.load_screen, names)))
    voice.warm_up()
    wrong = []
    if args.only in (None, "rules"):
        print("\nThe early request's rules:")
        wrong += check_rules(screens)
    if args.only in (None, "events", "decisions"):
        make_clips(clips)
    if args.only in (None, "events"):
        show_events(clips)
    if args.only in (None, "decisions"):
        wrong += show_decisions([c for c in clips if args.jev or c.stand_in], args.rounds,
                                args.jev, screens)
    if wrong:
        print("\nWrong:\n  " + "\n  ".join(wrong))
        raise SystemExit(1)
    print("\nAll as expected.")


if __name__ == "__main__":
    main()
