"""Make the demo video, GIF and one-step picture for the README from an offline test run.

Everything shown comes from the test run: the rendered test screens (tests/screens), the
agent's actions replayed on the pretend Mac of tests/run.py, and Jev's answers and times from
the run's step logs. The spoken commands are short clips made with a text-to-speech model on
OpenRouter and checked with the app's own Whisper; the app itself never speaks. Nothing comes
from your screen or from logs/.

    .venv/bin/python tools/make_demo.py --run tests/out/<time> \\
        --scenarios sp-calc,web-search,finder-drag,mouse-scroll-here,text-copy2,sp-three

    --voice     make missing clips with OpenRouter (the key is found as the app finds it)
    --out DIR   where to write (default docs/): demo.mp4, demo.gif, one-step.png, and the
                clips in demo/voice/ (<scenario>.m4a; <scenario>-2.m4a for a second turn)

demo/voice/heard.json keeps what Whisper heard in each clip and how long it took on this Mac
(the fastest of five runs, all five kept); delete it to measure again. Needs ffmpeg.
"""

from __future__ import annotations

import argparse
import array
import ast
import glob
import http.client
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave

import AppKit
import CoreText
import Foundation
import Quartz

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(os.path.dirname(HERE), "docs")
FFMPEG = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"

W, SCREEN_H, BAND = 1280, 800, 136  # the video: the screen, and a band under it
H = SCREEN_H + BAND
K = W / 1440                        # pixels to a screen point (test screens are 1440x900)
FPS, GIF_FPS, GIF_W = 30, 12, 900
RATE = 44100                        # audio samples a second
LEAD, HOLD, FADE = 0.4, 1.5, 0.15   # before each command; on its last screen; screen change
PAUSE_S = 0.5                       # voice.PAUSE_S: quiet this long, and it acts
BLOCK_S, LOUD = 0.05, 0.01          # voice.py: 50 ms blocks, speech above this RMS (its floor)
WAIT_S, WEB_WAIT_S = 0.15, 1.0      # the agent's wait before it looks again (Brain.run)
KEY_S = 0.25                        # on screen for an action without the pointer
DRAG_S = 0.45                       # and for a drag
CAP_S = 2.5                         # a longer request or wait is shown shortened, and says so
TTS_MODEL, TTS_VOICE = "elevenlabs/eleven-v4-turbo", "sarah"
CORNER = "Rendered test screens · real Jev decisions · not a screen recording"
POINTER_KINDS = {"click", "double", "triple", "right", "move", "drag", "scroll"}

INK, EDGE, TEXT, DIM, GOLD, CYAN = "#0e1116", "#262b33", "#f3f4f6", "#8b94a1", "#ffd23f", "#22d3ee"
BAR = {  # the timeline under the screen: colour and legend of each part
    "pause": ("#4b5563", "pause"), "whisper": ("#7c3aed", "Whisper"),
    "jev": ("#2563eb", "Jev"), "look": ("#0891b2", "Jev + screenshot"),
    "act": ("#f5b301", "action"), "wait": ("#374151", "wait"),
}
KEYS = {"cmd": "⌘", "shift": "⇧", "alt": "⌥", "ctrl": "⌃", "return": "↩", "delete": "⌫",
        "forwarddelete": "⌦", "tab": "⇥", "escape": "esc", "space": "space", "left": "←",
        "right": "→", "up": "↑", "down": "↓"}
SRGB = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
FONTS: dict = {}
SCALED: dict = {}
overlay = None  # the app's overlay.py: the gold pointer's shape and timing


# ---------------------------------------------------------------- the test run

def read_json(path: str):
    with open(path) as f:
        return json.load(f)


def load_harness(run: str):
    """tests/run.py of the copy of the app that made the run (its pretend Mac and scenarios)."""
    global overlay
    repo = os.path.dirname(os.path.dirname(os.path.dirname(run)))
    path = os.path.join(repo, "tests", "run.py")
    if not os.path.exists(os.path.join(run, "report.json")) or not os.path.exists(path):
        raise SystemExit(f"{run} is not a test run (tests/out/<time>) of a copy of the app")
    os.environ["SKYDIVE_POINTER"] = "off"  # the pretend Mac never shows the real gold pointer
    os.environ["AGENT_LOG"] = "0"
    os.environ.setdefault("HF_HUB_OFFLINE", "1")  # Whisper: the model the app already has
    spec = importlib.util.spec_from_file_location("skydive_test_run", path)
    harness = sys.modules[spec.name] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(harness)  # puts the app and its tests/ on sys.path
    import overlay as pointer
    overlay = pointer
    return repo, harness


class Screens(dict):
    """Test screens, read when first needed (reading the text on one takes a moment)."""

    def __init__(self, harness):
        super().__init__()
        self.harness = harness

    def __missing__(self, name):
        self[name] = screen = self.harness.load_screen(name)
        return screen


def acts(r: dict) -> bool:
    """A step record whose action was carried out."""
    result = r.get("result") or ""
    return r["kind"] == "step" and result != "done" and not result.startswith(
        ("failed", "stopped", "waiting", "repeat"))


def parse_action(s: str) -> tuple[str, str, int]:
    """kind, name, times of an action as the test report writes it: "type('8+5=')",
    "drag(at f-report to side-downloads)", "scroll('down' at side-downloads x3)"."""
    kind, rest = re.fullmatch(r"(\w+)\((.*)\)", s, re.S).groups()
    name = ""
    quoted = re.match(r"""('(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")""", rest)
    if quoted:
        name, rest = ast.literal_eval(quoted.group(1)), rest[quoted.end():]
    times = re.search(r"\bx(\d+)$", rest)
    return kind, name, int(times.group(1)) if times else 1


def do(fake, harness, kind: str, name: str, times: int, marks: dict) -> None:
    """One logged action on the pretend Mac, at the point the agent used."""
    p = tuple(marks.get("point") or fake.mouse)
    if kind in ("click", "double", "triple", "right"):
        fake.click(None, *p, "right" if kind == "right" else "left",
                   {"double": 2, "triple": 3}.get(kind, 1))
    elif kind == "move":
        fake.move_mouse(None, *p)
    elif kind == "drag":
        fake.drag(None, *(tuple(q) for q in marks["drag"]))
    elif kind == "scroll":
        fake.scroll(None, *p, name, times)
    elif kind in ("app", "url", "folder", "type", "keys"):
        {"app": fake.open_app, "url": fake.open_url, "folder": fake.open_folder,
         "type": fake.type_text, "keys": fake.press_keys}[kind](name)
    elif kind == "menu":
        fake.press_menu(harness.mac.MenuItem(name, fake.menu_keys(name)))
    elif kind == "sys":
        fake.system_key(name, times)
    else:
        raise SystemExit(f"can't replay {kind}({name!r})")


def gather(harness, run: str, report: dict, sid: str) -> dict:
    """One scenario of the run: its turns, each with Jev's records and the actions replayed on
    the pretend Mac, with the screen before and after each. `sid` is a scenario id, or id-2
    for its second run in a run made with --repeat."""
    cases = {c.id: c for c in [*harness.CASES, *harness.HELD_OUT]}
    cid, k = sid, 1
    m = re.fullmatch(r"(.+)-(\d+)", sid)
    if sid not in cases and m and m.group(1) in cases:
        cid, k = m.group(1), int(m.group(2))
    if cid not in cases:
        raise SystemExit(f"no scenario {sid!r}")
    case = cases[cid]
    folder = next((f for f in (os.path.join(run, f"{cid}-{k}"), os.path.join(run, cid))
                   if os.path.isdir(f)), None)
    if not folder:
        raise SystemExit(f"{sid}: not in this test run")
    recs = [dict(read_json(p), file=os.path.basename(p))
            for p in sorted(glob.glob(os.path.join(folder, "*.json")))]
    runs = [r for r in report["results"] if r["id"] == cid]
    first = next((r["ms"] for r in recs if r["kind"] == "listen"), None)
    entry = next((e for e in [runs[k - 1] if len(runs) >= k else None, *runs]
                  if e and e["calls"] and abs(e["calls"][0]["ms"] - first) <= 2), None)
    if not entry or entry["verdict"] != "pass":
        raise SystemExit(f"{sid}: only a run that passed makes the demo")

    turns: list[dict] = []
    for r in recs:  # a turn: what was heard at its pauses, then the steps
        if r["kind"] == "listen" and (not turns or turns[-1]["steps"]):
            turns.append({"listen": [], "steps": []})
        turns[-1]["listen" if r["kind"] == "listen" else "steps"].append(r)
    if len(turns) != len(case.turns) or len(entry["actions"]) != len(case.turns):
        raise SystemExit(f"{sid}: the log doesn't line up with the scenario's turns")
    looked = [r for t in turns for r in t["steps"] if r.get("looked")]
    looks = [c["ms"] for c in entry["calls"] if c.get("images")]
    for r, ms in zip(looked, looks if len(looks) == len(looked) else []):
        r["look_ms"] = ms  # the request that took the screenshot, on its own

    fake = harness.FakeMac(Screens(harness), case)
    shot = fake.screenshot().full
    for t, (said, steps, _), logged in zip(turns, case.turns, entry["actions"]):
        t["said"] = said[-1] if isinstance(said, list) else said
        t["start"], t["mouse"], t["acts"] = shot, fake.mouse, []
        fake.expect = harness.Expect(steps)
        records, actions = [r for r in t["steps"] if acts(r)], [parse_action(a) for a in logged]
        if len(records) > len(actions) or (actions and not records):
            raise SystemExit(f"{sid}: the log doesn't line up with the test report")
        pairs = list(zip(records, actions)) + [(records[-1], a) for a in actions[len(records):]]
        for r, (kind, name, times) in pairs:
            marks, mouse, screen = r.get("marks") or {}, fake.mouse, fake.screen
            try:
                do(fake, harness, kind, name, times, marks)
            except (harness.Mismatch, harness.ScenarioError) as e:
                raise SystemExit(f"{sid}: replaying {kind}({name!r}) went wrong: {e}")
            after = fake.screenshot().full
            t["acts"].append({"kind": kind, "name": name, "times": times, "rec": r,
                              "marks": marks, "before": shot, "after": after, "from": mouse,
                              "screen": screen})
            shot = after
        if not fake.expect.complete():
            raise SystemExit(f"{sid}: the replay left out {fake.expect.missing()}")
    passed = sum(r["verdict"] == "pass" for r in runs)
    return {"id": cid, "case": case, "turns": turns, "folder": folder,
            "passed": f"{passed} of {len(runs)}"}


# ---------------------------------------------------------------- the spoken commands

NUMBERS = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine "
                                           "ten".split())}


def norm(s: str) -> str:
    """Words to compare what was said with what Whisper heard: no case, no punctuation."""
    s = re.sub(r"\bdot\s+pdf\b", ".pdf", s.lower().replace("’", "'"))
    return " ".join(NUMBERS.get(w.strip(".'"), w.strip(".'"))
                    for w in re.sub(r"[^\w.' ]+", " ", s).split())


def hide(s: str) -> str:
    return re.sub(r"Bearer\s+\S+|sk-or-[\w-]+", "<hidden>", s)


def ffmpeg(*args: str) -> bytes:
    return subprocess.run([FFMPEG, "-v", "error", "-y", *args], capture_output=True,
                          check=True).stdout


def decode(path: str, rate: int = RATE, fmt: str = "s16le") -> bytes:
    return ffmpeg("-i", path, "-ac", "1", "-ar", str(rate), "-f", fmt, "-")


def speak(todo: list, folder: str, model: str, voice: str) -> None:
    """Make the clips with OpenRouter's speech endpoint, as small mono AAC."""
    import decide
    key = decide.api_key()
    if not key:
        raise SystemExit("No OpenRouter key: store it as the README says, or set "
                         "OPENROUTER_API_KEY.")
    for name, said in todo:
        body = json.dumps({"model": model, "input": said, "voice": voice,
                           "response_format": "mp3"}).encode()
        conn = http.client.HTTPSConnection("openrouter.ai", timeout=90)
        try:
            conn.request("POST", "/api/v1/audio/speech", body,
                         {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
            r = conn.getresponse()
            data = r.read()
        except OSError as e:
            raise SystemExit(f"OpenRouter speech: {hide(str(e))}")
        finally:
            conn.close()
        if r.status != 200:
            raise SystemExit(f"OpenRouter speech for {name}: HTTP {r.status} "
                             f"{hide(data[:300].decode(errors='replace'))}")
        with tempfile.NamedTemporaryFile(suffix=".mp3") as f:
            f.write(data)
            f.flush()
            ffmpeg("-i", f.name, "-map_metadata", "-1", "-ac", "1", "-ar", str(RATE),
                   "-c:a", "aac", "-b:a", "48k", "-movflags", "+faststart",
                   os.path.join(folder, name + ".m4a"))
        print(f"  made {name}.m4a ({model}, {voice})")


def listen(todo: list, folder: str) -> dict:
    """What the app's own Whisper hears in each clip, with the app names as hints as in
    agent.py, and how long it takes once warm: the fastest of five runs, as other work on
    the Mac only ever slows it."""
    import voice
    from scenarios import INSTALLED, RUNNING
    apps = sorted(list(dict.fromkeys(["Finder", *RUNNING, *INSTALLED]))[:254], key=str.lower)
    voice.set_vocabulary(apps)
    try:
        voice.warm_up()
    except Exception as e:  # noqa: BLE001
        raise SystemExit(f"Whisper isn't ready ({e}); run the app once with --voice")
    heard = {}
    for name, said in todo:
        audio = voice.np.frombuffer(decode(os.path.join(folder, name + ".m4a"), 16000, "f32le"),
                                    voice.np.float32)
        times = []
        for _ in range(5):
            t0 = time.perf_counter()
            text = voice.transcribe(audio)
            times.append(time.perf_counter() - t0)
        heard[name] = {"said": said, "heard": text, "whisper_ms": round(min(times) * 1000),
                       "whisper_runs_ms": [round(t * 1000) for t in times],
                       "same_words": norm(text) == norm(said),
                       "whisper": voice.WHISPER_MODEL.rsplit("/", 1)[-1]}
        print(f"  {name}: Whisper heard {text!r} in {heard[name]['whisper_ms']} ms")
    return heard


class Clip:
    def __init__(self, path: str, info: dict):
        self.path, self.said, self.heard = path, info["said"], info["heard"]
        self.voice, self.whisper = info.get("voice", "?"), info.get("whisper", "whisper")
        self.whisper_s = info["whisper_ms"] / 1000
        self.same = info.get("same_words", norm(self.heard) == norm(self.said))
        self.samples = array.array("h")
        self.samples.frombytes(decode(path))
        self.seconds = len(self.samples) / RATE
        # the end of speech as the app finds it: the end of the last loud 50 ms block at
        # Whisper's 16 kHz (voice.py; a clean clip has no room noise, so the floor applies).
        # The quiet after it in the file is part of the app's pause.
        mono = array.array("f")
        mono.frombytes(decode(path, 16000, "f32le"))
        b = round(16000 * BLOCK_S)
        loud = [i for i in range(0, len(mono) - b + 1, b)
                if math.sqrt(sum(v * v for v in mono[i:i + b]) / b) > LOUD]
        self.speech_s = min((loud[-1] + b) / 16000, self.seconds) if loud else self.seconds
        n = RATE // FPS
        rms = [math.sqrt(sum(v * v for v in self.samples[i:i + n]) / n)
               for i in range(0, len(self.samples), n)]
        top = max(rms) or 1.0
        self.levels = [v / top for v in rms]


def clip_name(cid: str, i: int) -> str:
    return cid if i == 0 else f"{cid}-{i + 1}"


def clips(data: dict, folder: str, args) -> dict:
    """The clip of each turn, made if missing (--voice) and checked with Whisper."""
    os.makedirs(folder, exist_ok=True)
    wanted = list(dict.fromkeys((clip_name(d["id"], i), t["said"]) for d in data.values()
                                for i, t in enumerate(d["turns"])))
    missing = [(n, s) for n, s in wanted if not os.path.exists(os.path.join(folder, n + ".m4a"))]
    if missing and not args.voice:
        raise SystemExit(f"No clip for {', '.join(n for n, _ in missing)} in {folder}: "
                         "--voice makes them with OpenRouter")
    if missing:
        speak(missing, folder, args.tts_model, args.tts_voice)
    path = os.path.join(folder, "heard.json")
    heard = read_json(path) if os.path.exists(path) else {}
    check = [(n, s) for n, s in wanted if (n, s) in missing or heard.get(n, {}).get("said") != s]
    if check:
        for n, info in listen(check, folder).items():
            made = (n, info["said"]) in missing
            heard[n] = {**info, "voice": f"{args.tts_model}, voice {args.tts_voice}" if made else
                        heard.get(n, {}).get("voice", f"{TTS_MODEL}, voice {TTS_VOICE}")}
        with open(path, "w") as f:
            json.dump(heard, f, indent=1, ensure_ascii=False)
            f.write("\n")
    return {n: Clip(os.path.join(folder, n + ".m4a"), heard[n]) for n, _ in wanted}


# ---------------------------------------------------------------- drawing

def rgb(hexstr: str, alpha: float = 1.0):
    r, g, b = (int(hexstr[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return Quartz.CGColorCreateSRGB(r, g, b, alpha)


def ease(t: float) -> float:
    return 1 - (1 - t) ** 3


def scaled(img, w: int = W, h: int = SCREEN_H):
    """A screen at the size it is shown (made once)."""
    key = (id(img), w, h)
    if key not in SCALED:
        ctx = Quartz.CGBitmapContextCreate(None, w, h, 8, 0, SRGB,
                                           Quartz.kCGImageAlphaPremultipliedLast)
        Quartz.CGContextSetInterpolationQuality(ctx, Quartz.kCGInterpolationHigh)
        Quartz.CGContextDrawImage(ctx, Quartz.CGRectMake(0, 0, w, h), img)
        SCALED[key] = (img, Quartz.CGBitmapContextCreateImage(ctx))
    return SCALED[key][1]


def crop(img, box, w: int = W, h: int = SCREEN_H):
    """Part of a shown screen; box is (left, top, right, bottom) as fractions."""
    key = ("crop", id(img), tuple(box), w, h)
    if key not in SCALED:
        l, t, r, b = box
        SCALED[key] = (img, Quartz.CGImageCreateWithImageInRect(
            scaled(img, w, h), Quartz.CGRectMake(l * w, t * h, (r - l) * w, (b - t) * h)))
    return SCALED[key][1]


class Canvas:
    """A picture to draw on, y going down as on screen; `buf` holds its RGBA bytes."""

    def __init__(self, w: int, h: int, small: float = 1.0):
        self.w, self.h, self.small = w, h, small  # small: how much bigger the small print is
        self.buf = bytearray(w * h * 4)
        self.ctx = Quartz.CGBitmapContextCreate(self.buf, w, h, 8, w * 4, SRGB,
                                                Quartz.kCGImageAlphaPremultipliedLast)
        Quartz.CGContextSetInterpolationQuality(self.ctx, Quartz.kCGInterpolationHigh)

    def rect(self, x, y, w, h, fill=None, alpha=1.0, radius=0.0, stroke=None, width=1.0,
             dash=None):
        c, radius = self.ctx, max(0.0, min(radius, w / 2, h / 2))
        r = Quartz.CGRectMake(x, self.h - y - h, w, h)
        path = Quartz.CGPathCreateWithRoundedRect(r, radius, radius, None) if radius else \
            Quartz.CGPathCreateWithRect(r, None)
        if fill:
            Quartz.CGContextAddPath(c, path)
            Quartz.CGContextSetFillColorWithColor(c, rgb(fill, alpha))
            Quartz.CGContextFillPath(c)
        if stroke:
            Quartz.CGContextSaveGState(c)
            if dash:
                Quartz.CGContextSetLineDash(c, 0, dash, len(dash))
            Quartz.CGContextAddPath(c, path)
            Quartz.CGContextSetStrokeColorWithColor(c, rgb(stroke, alpha))
            Quartz.CGContextSetLineWidth(c, width)
            Quartz.CGContextStrokePath(c)
            Quartz.CGContextRestoreGState(c)

    def lines(self, points, color, width, alpha=1.0, dash=None, closed=False):
        c = self.ctx
        Quartz.CGContextSaveGState(c)
        if dash:
            Quartz.CGContextSetLineDash(c, 0, dash, len(dash))
        Quartz.CGContextSetLineCap(c, Quartz.kCGLineCapRound)
        Quartz.CGContextSetLineJoin(c, Quartz.kCGLineJoinRound)
        for i, (x, y) in enumerate(points):
            (Quartz.CGContextMoveToPoint if i == 0 else Quartz.CGContextAddLineToPoint)(
                c, x, self.h - y)
        if closed:
            Quartz.CGContextClosePath(c)
        Quartz.CGContextSetStrokeColorWithColor(c, rgb(color, alpha))
        Quartz.CGContextSetLineWidth(c, width)
        Quartz.CGContextStrokePath(c)
        Quartz.CGContextRestoreGState(c)

    def image(self, img, x, y, w, h, alpha=1.0, blend=None):
        c = self.ctx
        Quartz.CGContextSaveGState(c)
        Quartz.CGContextSetAlpha(c, alpha)
        if blend is not None:
            Quartz.CGContextSetBlendMode(c, blend)
        Quartz.CGContextDrawImage(c, Quartz.CGRectMake(x, self.h - y - h, w, h), img)
        Quartz.CGContextRestoreGState(c)

    def _line(self, s, size, color, weight, mono, alpha, kern):
        key = (size, weight, mono)
        if key not in FONTS:
            wt = getattr(AppKit, f"NSFontWeight{weight.title()}")
            make = AppKit.NSFont.monospacedDigitSystemFontOfSize_weight_ if mono else \
                AppKit.NSFont.systemFontOfSize_weight_
            FONTS[key] = make(size, wt)
        attrs = {CoreText.kCTFontAttributeName: FONTS[key],
                 CoreText.kCTForegroundColorAttributeName: rgb(color, alpha)}
        if kern:
            attrs[CoreText.kCTKernAttributeName] = kern
        return CoreText.CTLineCreateWithAttributedString(
            Foundation.NSAttributedString.alloc().initWithString_attributes_(s, attrs))

    def width(self, s, size, weight="regular", mono=False, kern=0.0) -> float:
        return CoreText.CTLineGetTypographicBounds(
            self._line(s, size, TEXT, weight, mono, 1.0, kern), None, None, None)[0]

    def text(self, s, x, y, size, color=TEXT, weight="regular", mono=False, align="left",
             alpha=1.0, max_w=None, kern=0.0, middle=False, shrink=True) -> float:
        """Write `s` with the top of its line at y (or its middle, with middle=True); it
        shrinks a little, then is cut short with …, to fit in max_w. Returns its width."""
        line = self._line(s, size, color, weight, mono, alpha, kern)
        w, asc, desc, _ = CoreText.CTLineGetTypographicBounds(line, None, None, None)
        while shrink and max_w and w > max_w and size > 15:
            size -= 1
            line = self._line(s, size, color, weight, mono, alpha, kern)
            w, asc, desc, _ = CoreText.CTLineGetTypographicBounds(line, None, None, None)
        if max_w and w > max_w:
            line = CoreText.CTLineCreateTruncatedLine(
                line, max_w, CoreText.kCTLineTruncationEnd,
                self._line("…", size, color, weight, mono, alpha, kern))
            w = CoreText.CTLineGetTypographicBounds(line, None, None, None)[0]
        x -= {"left": 0, "center": w / 2, "right": w}[align]
        base = y + (asc - desc) / 2 if middle else y + asc
        Quartz.CGContextSetTextPosition(self.ctx, x, self.h - base)
        CoreText.CTLineDraw(line, self.ctx)
        return w

    def arrow(self, x, y, k):
        """The gold pointer of overlay.py, its tip at x, y; k pixels to a screen point."""
        c, s = self.ctx, overlay.SCALE * k
        path = Quartz.CGPathCreateMutable()
        for i, (ax, ay) in enumerate(overlay.ARROW):
            (Quartz.CGPathMoveToPoint if i == 0 else Quartz.CGPathAddLineToPoint)(
                path, None, x + ax * s, self.h - (y + ay * s))
        Quartz.CGPathCloseSubpath(path)
        Quartz.CGContextSaveGState(c)
        Quartz.CGContextSetShadowWithColor(c, Quartz.CGSizeMake(0, 0), 14 * k,
                                           rgb("#ffb300", 0.85))
        Quartz.CGContextAddPath(c, path)
        Quartz.CGContextSetFillColorWithColor(c, rgb("#ffc21a"))
        Quartz.CGContextFillPath(c)
        Quartz.CGContextRestoreGState(c)
        Quartz.CGContextSaveGState(c)  # lighter at the tip: NSGradient at 70° in a flipped view
        Quartz.CGContextAddPath(c, path)
        Quartz.CGContextClip(c)
        box = Quartz.CGPathGetBoundingBox(path)
        cx, cy = Quartz.CGRectGetMidX(box), Quartz.CGRectGetMidY(box)
        dx, dy = math.cos(math.radians(70)), -math.sin(math.radians(70))
        half = (box.size.width * abs(dx) + box.size.height * abs(dy)) / 2
        gold = Quartz.CGGradientCreateWithColors(
            SRGB, [rgb("#fff3b0"), rgb("#ffd23f"), rgb("#e8a200")], [0.0, 0.45, 1.0])
        Quartz.CGContextDrawLinearGradient(c, gold, (cx - dx * half, cy - dy * half),
                                           (cx + dx * half, cy + dy * half), 0)
        Quartz.CGContextRestoreGState(c)
        Quartz.CGContextAddPath(c, path)
        Quartz.CGContextSetLineJoin(c, Quartz.kCGLineJoinRound)
        Quartz.CGContextSetLineWidth(c, 2.6 * k)
        Quartz.CGContextSetStrokeColorWithColor(c, rgb("#4a3000"))
        Quartz.CGContextStrokePath(c)

    def ripple(self, x, y, t, k, right=False):
        """overlay.py's ring for a click, t from 0 to 1."""
        r = (7 + 30 * ease(t)) * k
        c = self.ctx
        Quartz.CGContextAddEllipseInRect(c, Quartz.CGRectMake(x - r, self.h - y - r, 2 * r, 2 * r))
        Quartz.CGContextSetLineWidth(c, (4.0 * (1 - t) + 1) * k)
        Quartz.CGContextSetStrokeColorWithColor(
            c, rgb("#ff8a3d", 0.9 * (1 - t)) if right else rgb("#ffcc33", 0.95 * (1 - t)))
        Quartz.CGContextStrokePath(c)

    def pill(self, x, y, parts, size, center=False, edge=GOLD, max_w=None):
        """A dark rounded label of (text, colour, weight) parts; x, y its top-left, or its top
        middle with center=True. The first part is cut short to fit in max_w."""
        pad, gap, h = 0.75 * size, 0.6 * size, 1.9 * size
        widths = [self.width(s, size, wt) for s, _, wt in parts]
        over = sum(widths) + gap * (len(parts) - 1) + 2 * pad - min(max_w or self.w, self.w - 20)
        if over > 0:
            widths[0] = max(widths[0] - over, 40)
        w = sum(widths) + gap * (len(parts) - 1) + 2 * pad
        x = min(max(x - (w / 2 if center else 0), 10), self.w - 10 - w)
        self.rect(x, y, w, h, INK, 0.9, h / 2, edge, 1.5)
        for (s, color, weight), wd in zip(parts, widths):
            self.text(s, x + pad, y + h / 2, size, color, weight, middle=True, max_w=wd + 0.5,
                      shrink=False)
            x += wd + gap
        return w

    def corner(self, y=None, size=12):
        self.text(CORNER, self.w - 24, self.h - 30 if y is None else y, size * self.small,
                  "#aeb6c1", align="right")

    def png(self, path: str) -> None:
        img = Quartz.CGBitmapContextCreateImage(self.ctx)
        dest = Quartz.CGImageDestinationCreateWithURL(Foundation.NSURL.fileURLWithPath_(path),
                                                      "public.png", 1, None)
        Quartz.CGImageDestinationAddImage(dest, img, None)
        Quartz.CGImageDestinationFinalize(dest)


def keycap(combo: str) -> str:
    """cmd+c as ⌘C."""
    return " ".join("".join(KEYS.get(k, k.upper() if len(k) == 1 else k) for k in c.split("+"))
                    for c in combo.split())


def far(p, q) -> bool:
    return math.dist((p[0] * 1440, p[1] * 900), (q[0] * 1440, q[1] * 900)) > 2


def app_waits(kind: str, name: str, times: int, action: str) -> float:
    """The waits mac_actions.py builds into an action (its time.sleep calls), in seconds: the
    least it takes on a real Mac. Opening also waits for the app to come to the front."""
    if kind in ("click", "double", "triple", "right"):
        return 0.05 + 0.08 * {"double": 2, "triple": 3}.get(kind, 1)
    if kind == "drag":  # agent.py drags files slowly (slow=True) and selects text quickly
        return 0.05 + 0.25 + 30 * 0.02 + 0.3 if action == "drag" else 0.05 + 12 * 0.012
    if kind == "type":
        return 0.006 * len(name)
    if kind == "keys":
        return 0.056 * len(name.split())
    if kind == "sys":
        return 0.06 * max(1, min(times, 16))
    if kind == "app":  # calculate opens Calculator, then waits 0.5 s more before typing
        return 0.4 + (0.5 if action == "calculate" else 0.0)
    return {"url": 0.6, "folder": 0.3}.get(kind, 0.0)  # move, scroll and menu: no waits


# ---------------------------------------------------------------- the scenes

class TurnScene:
    """One spoken command: the clip with what Whisper heard, then each request and action of
    the agent in the time it took (Jev's times from the run's log)."""

    def __init__(self, num: int, of: int, turn: dict, clip: Clip, first: bool = True):
        self.num, self.of, self.clip, self.said = num, of, clip, turn["said"]
        self.first = first  # a later command of the same test goes on from the same screen
        self.items: list[dict] = []
        self.shots = [(0.0, turn["start"])]  # (from when, screen)
        self.moves, self.ripples, self.ghosts, self.boxes = [], [], [], []
        self.pills, self.keys, self.scrolls, self.looks = [], [], [], []
        self.mouse0 = self.mouse = tuple(turn["mouse"])
        self.t_clip = LEAD
        self.t = self.t_eos = LEAD + clip.speech_s  # the voice ends; the app's pause starts
        self.add("pause", PAUSE_S, "pause")
        self.add("whisper", clip.whisper_s, "Whisper")
        self.t_heard = self.t
        heard = turn["listen"][-1]
        self.add("jev", heard["ms"] / 1000, "Jev")
        # with one command, the first step uses the answers given at the pause
        reuse = len(heard.get("commands") or []) <= 1 and heard.get("decision") == "act"
        last = None
        for i, r in enumerate(turn["steps"]):
            if r["step"] > 1:
                self.add("wait", WEB_WAIT_S if last in ("go_to_website", "web_search") else WAIT_S,
                         "wait")
            label = "done" if r.get("result") == "done" else "Jev"
            if reuse and i == 0:
                if r.get("looked"):
                    self.add("look", (r["ms"] - heard["ms"]) / 1000, label, r)
            elif r.get("looked") and r.get("look_ms") is not None:
                self.add("jev", (r["ms"] - r["look_ms"]) / 1000, label)
                self.add("look", r["look_ms"] / 1000, label, r)
            else:
                self.add("look" if r.get("looked") else "jev", r["ms"] / 1000, label, r)
            for a in turn["acts"]:
                if a["rec"] is r:
                    self.act(a)
            last = r.get("action")
        self.t_done = self.t
        self.duration = self.t + HOLD
        for b in self.boxes:
            b[1] = b[1] or b[0] + 0.8
        for p, q in zip(self.pills, self.pills[1:]):  # each label stays until the next one
            p[1] = q[0]
        if self.pills:
            self.pills[-1][1] = self.duration
        self.cut = [i for i in self.items if i["cut"]]

    def add(self, kind, secs, label, rec=None):
        shown = min(secs, CAP_S)
        self.items.append({"kind": kind, "t0": self.t, "t1": self.t + shown, "secs": secs,
                           "label": label, "cut": shown < secs})
        if kind == "look":
            self.looks.append((self.t, self.t + shown))
            box = ((rec or {}).get("marks") or {}).get("box")
            if box:
                target = ((rec.get("answers") or {}).get("target") or {}).get("choice")
                self.boxes.append([self.t + shown, None, box, target])
        self.t += shown

    def act(self, a):
        kind, r, m = a["kind"], a["rec"], a["marks"]
        t0, p0 = self.t, self.mouse
        waits = app_waits(kind, a["name"], a.get("times", 1), r.get("action") or "")
        switch, dur = t0, max(KEY_S, waits)
        if kind == "drag":
            s, e = (tuple(q) for q in m["drag"])
            g = overlay.GLIDE_S if far(p0, s) else 0.0
            self.moves += [(t0, t0 + g, p0, s), (t0 + g, t0 + g + DRAG_S, s, e)]
            self.ripples.append((t0 + g, False))
            # the gold pointer gets there first; a file drag lets go after the app's waits
            dur = max(g + DRAG_S, waits)
            if m.get("target"):  # what is dragged stays with the pointer until the drop
                self.ghosts.append((t0 + g, t0 + dur, a["before"], m["target"], s))
            switch, self.mouse = t0 + dur, e
        elif kind in POINTER_KINDS:
            q = tuple(m.get("point") or p0)
            g = overlay.GLIDE_S if far(p0, q) else 0.0
            if g:
                self.moves.append((t0, t0 + g, p0, q))
            if kind == "scroll":
                self.scrolls.append((t0 + g, t0 + g + 0.6, q, a["name"]))
                dur = g + 0.3
            elif kind == "move":
                dur = max(g, 0.1)
            else:  # the agent clicks as the pointer arrives; overlay.py rings once a click
                n = {"double": 2, "triple": 3}.get(kind, 1)
                self.ripples += [(t0 + g + 0.12 * i, kind == "right") for i in range(n)]
                dur = g + 0.13 * n
            dur = max(dur, waits)
            switch, self.mouse = t0 + g + 0.04, q
        elif kind == "keys":
            self.keys.append((t0, t0 + 0.9, keycap(a["name"])))
        self.shots.append((switch, a["after"]))
        file_drag = kind == "drag" and r.get("action") == "drag"
        for b in self.boxes:  # a dragged file's box goes with it at the drop
            b[1] = b[1] or (switch if file_drag else t0 + dur + 0.5)
        did = re.split(r":\s", r.get("did") or r.get("action") or kind)[0]
        self.pills.append([t0, None, did, f"Jev {r['ms']} ms"])
        self.add("act", dur, r.get("action") or kind)

    def pointer_at(self, t):
        p = self.mouse0
        for t0, t1, a, b in self.moves:
            if t < t0:
                break
            f = 1.0 if t >= t1 else ease((t - t0) / (t1 - t0))
            p = (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
        return p

    def draw(self, cv: Canvas, t: float) -> None:
        cv.rect(0, 0, W, H, INK)
        prev, cur, start = None, self.shots[0][1], 0.0
        for when, img in self.shots[1:]:
            if when <= t:
                prev, cur, start = cur, img, when
        if prev is not None and t - start < FADE:
            cv.image(scaled(prev), 0, 0, W, SCREEN_H)
            cv.image(scaled(cur), 0, 0, W, SCREEN_H, (t - start) / FADE)
        else:
            cv.image(scaled(cur), 0, 0, W, SCREEN_H)
        if self.first and t < 0.25:
            cv.rect(0, 0, W, SCREEN_H, INK, 1 - t / 0.25)
        for t0, t1 in self.looks:  # the screenshot is with Jev
            if t0 <= t < t1:
                cv.rect(3, 3, W - 6, SCREEN_H - 6, None, 0.5 + 0.4 * math.sin((t - t0) * 9) ** 2,
                        stroke=CYAN, width=6)
        for t0, t1, box, target in self.boxes:  # where Jev said the target is
            if t0 <= t < t1:
                x, y = box["left"] * W, box["top"] * SCREEN_H
                w, h = (box["right"] - box["left"]) * W, (box["bottom"] - box["top"]) * SCREEN_H
                cv.rect(x, y, w, h, None, stroke=CYAN, width=2.5, dash=(8, 5))
                if target:
                    size = 14 * cv.small
                    cv.pill(x, max(y - 1.9 * size - 7, 6), [(f"Jev: {target}", TEXT, "medium")],
                            size, edge=CYAN, max_w=460)
        for t0, t1, img, box, s in self.ghosts:  # what is dragged moves with the pointer
            if t0 <= t < t1:
                p = self.pointer_at(t)
                cv.image(crop(img, box), (box[0] - s[0] + p[0]) * W,
                         (box[1] - s[1] + p[1]) * SCREEN_H, (box[2] - box[0]) * W,
                         (box[3] - box[1]) * SCREEN_H, 0.8, Quartz.kCGBlendModeMultiply)
        px, py = self.pointer_at(t)
        x, y = px * W, py * SCREEN_H
        for t0, right in self.ripples:
            if t0 <= t < t0 + overlay.RIPPLE_S:
                cv.ripple(x, y, (t - t0) / overlay.RIPPLE_S, K, right)
        for t0, t1, q, direction in self.scrolls:
            if t0 <= t < t1:
                self.chevrons(cv, q[0] * W, q[1] * SCREEN_H, (t - t0) / (t1 - t0), direction)
        cv.arrow(x, y, K)
        size = 17 * cv.small
        for t0, t1, did, ms in self.pills:  # what the agent did, under the screen's middle
            if t0 <= t < t1:
                cv.pill(W / 2, SCREEN_H - 30 - 1.9 * size,
                        [(did, TEXT, "medium"), (ms, GOLD, "semibold")], size, center=True,
                        max_w=W - 80)
        for t0, t1, cap in self.keys:
            if t0 <= t < t1:
                w = max(140, cv.width(cap, 44, "semibold") + 60)
                cv.rect(W / 2 - w / 2, SCREEN_H - 176, w, 92, INK, 0.88, 18, "#4b5563", 2)
                cv.text(cap, W / 2, SCREEN_H - 130, 44, TEXT, "semibold", align="center",
                        middle=True)
        self.band(cv, t)

    def chevrons(self, cv, x, y, f, direction):
        """Three marks moving the way it scrolls, beside the pointer, fading out."""
        d = {"down": (0, 1), "up": (0, -1), "left": (-1, 0), "right": (1, 0)}.get(direction, (0, 1))
        n = (-d[1], d[0])
        for i in range(3):
            c = (x + 62 + d[0] * (18 * i + 26 * f), y + 6 + d[1] * (18 * i + 26 * f))
            tip = (c[0] + 8 * d[0], c[1] + 8 * d[1])
            wings = [(c[0] - 8 * d[0] + s * 14 * n[0], c[1] - 8 * d[1] + s * 14 * n[1])
                     for s in (1, -1)]
            fade = (1 - f) * (1 - 0.2 * i)
            cv.lines([wings[0], tip, wings[1]], "#4a3000", 9, 0.8 * fade)
            cv.lines([wings[0], tip, wings[1]], GOLD, 5, fade)

    def band(self, cv: Canvas, t: float) -> None:
        s, y0 = cv.small, SCREEN_H
        cv.rect(0, y0, W, 1, EDGE)
        cv.text(f"{self.num}/{self.of}", 24, y0 + 30, 15 * s, DIM, "semibold", middle=True)
        speaking = self.t_clip <= t < self.t_eos
        level = self.clip.levels[min(int((t - self.t_clip) * FPS), len(self.clip.levels) - 1)] \
            if speaking else 0.0
        for i, f in enumerate((0.55, 0.85, 1.0, 0.75, 0.9, 0.6)):
            h = 4 + 24 * level * f * (0.7 + 0.3 * math.sin(t * 19 + i * 1.7) ** 2)
            cv.rect(66 + i * 7, y0 + 32 - h / 2, 4, h, GOLD if speaking else "#3a414c", radius=2)
        heard = t >= self.t_heard  # Whisper writes it down only after the pause
        tag = ("WHISPER HEARD" + ("" if self.clip.same else f" (THE TEST GAVE JEV: {self.said})")
               if heard else "SAID")
        cv.text(tag, 122, y0 + 7, 11 * s, GOLD, "semibold", kern=1.2, max_w=W - 480)
        cv.text(f"“{self.clip.heard if heard else self.said}”", 122, y0 + 24, 25, TEXT, "medium",
                max_w=W - 122 - 320)
        done = t >= self.t_done
        secs = min(max(t - self.t_eos, 0.0), self.t_done - self.t_eos)
        cv.text("END OF SPEECH → DONE", W - 24, y0 + 7, 11 * s, DIM, "semibold", align="right",
                kern=1.2)
        cv.text(f"{secs:.2f} s", W - 24, y0 + 24, 25, GOLD if done else TEXT if t >= self.t_eos
                else DIM, "semibold", mono=True, align="right")
        self.bar(cv, t, y0 + 66, 28)
        legend_w = self.legend(cv, 24, y0 + 108, 12 * s, draw=False)
        if 24 + legend_w + 30 + cv.width(CORNER, 12 * s) < W - 24:
            self.legend(cv, 24, y0 + 108, 12 * s)
        cv.corner(y0 + 108)

    def bar(self, cv: Canvas, t: float, y: float, h: float) -> None:
        """Where the time went after the end of speech, filling up as it goes."""
        x0, span = 24, self.t_done - self.t_eos
        scale = min(420.0, (W - 48) / span)
        size = 12 * cv.small
        for it in self.items:
            a, b = x0 + (it["t0"] - self.t_eos) * scale, x0 + (it["t1"] - self.t_eos) * scale
            w = max(b - a - 2, 1.5)
            color = BAR[it["kind"]][0]
            cv.rect(a, y, w, h, color, 0.3, 4)
            if t > it["t0"]:
                cv.rect(a, y, min(w, (t - it["t0"]) * scale), h, color, 1.0, 4)
            ms = f"{round(it['secs'] * 1000)}" + ("…" if it["cut"] else "")
            ink = "#1a1300" if it["kind"] == "act" else TEXT
            for label in ((it["label"] if it["kind"] == "act" else f"{it['label']} {ms}"),
                          (it["label"] if it["kind"] == "act" else ms)):
                if cv.width(label, size, "semibold") < w - 8:
                    cv.text(label, a + w / 2, y + h / 2, size, ink, "semibold", align="center",
                            middle=True, alpha=1.0 if t > it["t0"] else 0.55)
                    break
        if self.t_eos <= t <= self.t_done:
            x = x0 + (t - self.t_eos) * scale
            cv.rect(x - 1, y - 4, 2, h + 8, TEXT)

    def legend(self, cv, x, y, size, draw=True) -> float:
        start = x
        for kind in ("pause", "whisper", "jev", "look", "act", "wait"):
            color, name = BAR[kind]
            if draw:
                cv.rect(x, y + size * 0.12, size * 0.85, size * 0.85, color, radius=2)
            x += size * 0.85 + 5
            x += (cv.text(name, x, y, size, DIM) if draw else cv.width(name, size)) + 13
        note = "times in ms" + (", … shortened" if self.cut else "")
        x += cv.text(note, x, y, size, DIM) if draw else cv.width(note, size)
        return x - start


class TitleScene:
    duration = 3.6

    def __init__(self, voice: str, whisper: str, model: str):
        self.lines = [f"Voice of this demo: {voice}, made with OpenRouter. Open Skydive never "
                      "speaks.",
                      f"Ears: {whisper} on this Mac. Decisions and their times: Jev ({model}), "
                      "from a test run.",
                      "Screens: rendered test screens, replayed offline. Not a recording of a "
                      "real screen."]

    def draw(self, cv: Canvas, t: float) -> None:
        cv.rect(0, 0, W, H, INK)
        f = min(1.0, t / 0.5)
        cv.ripple(196, 330, (t % 1.2) / 1.2, 2.4)
        cv.arrow(196, 330, 2.4)
        cv.text("Open Skydive", 330, 300, 76, TEXT, "bold", alpha=f)
        cv.text("Control your Mac by voice. A decision model picks every step.", 334, 400, 29,
                "#d1d5db", alpha=f)
        for i, s in enumerate(self.lines):
            cv.text(s, 334, 486 + 36 * i, 19, DIM, alpha=f, max_w=W - 360)
        cv.corner()


class EndScene:
    duration = 7.0

    def __init__(self, rows: list, notes: list):
        self.rows, self.notes = rows, notes

    def draw(self, cv: Canvas, t: float) -> None:
        cv.rect(0, 0, W, H, INK)
        cv.text("What each command took", 64, 86, 40, TEXT, "bold")
        cols = [("You said", 64, "left"), ("Jev requests", 840, "right"),
                ("Jev time", 980, "right"), ("End of speech → done", 1216, "right")]
        y = 176
        for name, x, align in cols:
            cv.text(name.upper(), x, y, 12, DIM, "semibold", align=align, kern=1.1)
        cv.rect(64, y + 26, W - 128, 1, EDGE)
        for i, (said, n, jev, done, sub) in enumerate(self.rows):
            ry = y + 44 + 50 * i
            show = min(1.0, max(0.0, (t - 0.15 * i) / 0.3))
            cv.text(f"“{said}”", 64, ry, 21, TEXT, "medium", alpha=show, max_w=600)
            cv.text(str(n), 840, ry, 21, TEXT, mono=True, align="right", alpha=show)
            cv.text(f"{jev} ms", 980, ry, 21, TEXT, mono=True, align="right", alpha=show)
            cv.text(f"{done:.2f} s", 1216, ry, 21, GOLD, "semibold", mono=True, align="right",
                    alpha=show)
            cv.text(sub, 64, ry + 27, 13, DIM, alpha=show)
        y += 44 + 50 * len(self.rows) + 56
        cv.rect(64, y - 26, W - 128, 1, EDGE)
        for i, s in enumerate(self.notes):
            cv.text(s, 64, y + 30 * i, 17, DIM, max_w=W - 128)
        cv.corner()


# ---------------------------------------------------------------- one step, as a picture

FIRST = ["has_command", "finished", "action", "steps_needed", "last_step", "risky"]
SECOND = ["target", "target_box", "target_visible", "drop_target", "action", "last_step", "risky",
          "steps_needed"]


def answer(a: dict) -> tuple[str, float | None]:
    """An answer as words, and how sure Jev was of it."""
    kind = a.get("type")
    if kind == "noul":
        return ("yes", a["noul"]) if a["noul"] >= 0.5 else ("no", 1 - a["noul"])
    if kind == "choice":
        return str(a.get("choice")), (a.get("probabilities") or {}).get(a.get("choice"),
                                                                       a.get("confidence"))
    if kind == "box":
        b = a.get("box") or {}
        return (f"x {b.get('left', 0):.2f}–{b.get('right', 0):.2f}, "
                f"y {b.get('top', 0):.2f}–{b.get('bottom', 0):.2f}"), a.get("confidence")
    if kind == "score":
        return f"{a.get('score', 0):.2f}", None
    return "?", None


def one_step(harness, data: dict, run: str, path: str) -> bool:
    """The screen with the gold pointer on the target, and the questions and Jev's answers of
    the requests that chose it, with their times."""
    found = next(((t, a) for t in data["turns"] for a in t["acts"]
                  if a["rec"].get("looked") and a["kind"] in POINTER_KINDS), None)
    if not found:
        return False
    turn, a = found
    r, heard, m = a["rec"], turn["listen"][-1], a["marks"]
    seen = {k for k, v in r["answers"].items() if k in harness.agent.LOOK_QUESTIONS
            or heard["answers"].get(k) != v}
    if r is turn["steps"][0] and len(heard.get("commands") or []) <= 1:
        first, first_ms = heard["answers"], heard["ms"]
        second_ms = r["ms"] - heard["ms"]
    else:
        first = {k: v for k, v in r["answers"].items() if k not in seen}
        second_ms = r.get("look_ms") or 0
        first_ms = r["ms"] - second_ms
    second = {k: v for k, v in r["answers"].items() if k in seen}

    cv = Canvas(1400, 760)
    cv.rect(0, 0, 1400, 760, INK)
    cv.text("ONE STEP FROM THE OFFLINE TESTS", 24, 26, 12, GOLD, "semibold", kern=1.2)
    cv.text(f"“{turn['said']}”", 24, 46, 28, TEXT, "medium", max_w=1350)
    sx, sy, sw, sh = 24, 104, 880, 550
    k = sw / 1440
    Quartz.CGContextSaveGState(cv.ctx)
    Quartz.CGContextAddPath(cv.ctx, Quartz.CGPathCreateWithRoundedRect(
        Quartz.CGRectMake(sx, 760 - sy - sh, sw, sh), 10, 10, None))
    Quartz.CGContextClip(cv.ctx)
    cv.image(scaled(a["before"], sw, sh), sx, sy, sw, sh)
    Quartz.CGContextRestoreGState(cv.ctx)
    cv.rect(sx, sy, sw, sh, None, stroke=EDGE, width=1, radius=10)
    box = m.get("box")
    if box:
        x, y = sx + box["left"] * sw, sy + box["top"] * sh
        cv.rect(x, y, (box["right"] - box["left"]) * sw, (box["bottom"] - box["top"]) * sh, None,
                stroke=CYAN, width=2.5, dash=(8, 5))
        cv.pill(x, y - 32, [("target_box", CYAN, "semibold")], 13, edge=CYAN)
    start = tuple((m.get("drag") or [m.get("point")])[0])
    px, py = sx + start[0] * sw, sy + start[1] * sh
    if m.get("drag"):
        end = m["drag"][1]
        ex, ey = sx + end[0] * sw, sy + end[1] * sh
        cv.lines([(px, py), (ex, ey)], GOLD, 3, 0.9, dash=(2, 9))
        cv.rect(ex - 9, ey - 9, 18, 18, None, stroke=GOLD, width=3, radius=9)
        drop = (r["answers"].get("drop_target") or {}).get("choice")
        if drop:
            cv.pill(ex - 20, ey + 16, [(f"drop_target: {drop}", TEXT, "medium")], 13)
    cv.ripple(px, py, 0.35, k * 1.3)
    cv.arrow(px, py, k * 1.3)
    cv.text(f"Rendered test screen ({a['screen']}.png) and Jev's answers from the log of "
            f"{os.path.basename(run)}/{os.path.basename(data['folder'])}. Not a screen recording.",
            sx, sy + sh + 14, 13, DIM, max_w=sw)

    x0, x1, y = 936, 1376, 104
    for title, answers, ms, order in (("Request 1 · no screenshot", first, first_ms, FIRST),
                                      ("Request 2 · with the screenshot", second, second_ms,
                                       SECOND)):
        cv.text(title, x0, y, 18, TEXT, "semibold")
        cv.text(f"{ms} ms", x1, y, 18, GOLD, "semibold", mono=True, align="right")
        y += 34
        keys = [q for q in order if q in answers]
        keys += [q for q, v in answers.items() if q not in keys and v.get("type") == "choice"
                 and v.get("choice") not in (None, "none")]
        keys = keys[:8]
        for q in keys:
            text, p = answer(answers[q])
            cv.text(q, x0, y, 14, "#c3cad5", mono=True)
            cv.text(text, x0 + 150, y - 1, 15, TEXT, "semibold", max_w=190)
            if p is not None:
                cv.rect(x1 - 92, y + 5, 50, 6, EDGE, radius=3)
                cv.rect(x1 - 92, y + 5, max(2.0, 50 * p), 6, GOLD, radius=3)
                cv.text(f"{p:.2f}", x1, y, 13, DIM, mono=True, align="right")
            y += 26
        rest = [q for q in answers if q not in keys]
        if rest:
            cv.text(f"+ {len(rest)} more: {', '.join(rest)}", x0, y + 2, 12, DIM, max_w=x1 - x0)
            y += 24
        y += 22
    did = re.split(r":\s", r.get("did") or r.get("action"))[0]
    cv.text(f"→ {did}", x0, y, 16, GOLD, "semibold", max_w=x1 - x0)
    cv.text(f"{r['ms']} ms for the step, both requests. The bars: how sure Jev was.", x0,
            y + 26, 13, DIM, max_w=x1 - x0)
    cv.corner()
    cv.png(path)
    if os.path.getsize(path) > 600_000:  # fewer colours
        with tempfile.TemporaryDirectory() as tmp:
            pal = os.path.join(tmp, "p.png")
            ffmpeg("-i", path, "-vf", "palettegen=max_colors=256", pal)
            ffmpeg("-i", path, "-i", pal, "-lavfi", "paletteuse=dither=none",
                   os.path.join(tmp, "q.png"))
            shutil.copyfile(os.path.join(tmp, "q.png"), path)
    return True


# ---------------------------------------------------------------- making the files

def frames(scenes: list, fps: int):
    for scene in scenes:
        for i in range(round(scene.duration * fps)):
            yield scene, i / fps


def render(scenes: list, fps: int, cmd: list, small: float = 1.0) -> None:
    """Draw every frame and hand it to ffmpeg."""
    cv = Canvas(W, H, small)
    p = subprocess.Popen([FFMPEG, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba",
                          "-s", f"{W}x{H}", "-r", str(fps), "-i", "-", *cmd],
                         stdin=subprocess.PIPE)
    try:
        for scene, t in frames(scenes, fps):
            scene.draw(cv, t)
            p.stdin.write(cv.buf)
        p.stdin.close()
    except BrokenPipeError:
        pass  # ffmpeg stopped: it said why
    if p.wait():
        raise SystemExit("ffmpeg failed")


def soundtrack(scenes: list, path: str) -> float:
    """The clips at the moments they are spoken in the video, as one WAV."""
    starts, n = [], 0
    for scene in scenes:
        starts.append(n / FPS)
        n += round(scene.duration * FPS)
    audio = array.array("h", bytes(2 * round(n / FPS * RATE)))
    for start, scene in zip(starts, scenes):
        if isinstance(scene, TurnScene):
            at, samples = round((start + scene.t_clip) * RATE), scene.clip.samples
            audio[at:at + len(samples)] = samples[:len(audio) - at]
    with wave.open(path, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(audio.tobytes())
    return n / FPS


def main() -> None:
    p = argparse.ArgumentParser(description="Make docs/demo.mp4, demo.gif and one-step.png "
                                            "from an offline test run.")
    p.add_argument("--run", required=True, help="a test run folder: tests/out/<time>")
    p.add_argument("--scenarios", required=True,
                   help="scenario ids in the video's order, comma-separated (id-2: its 2nd run)")
    p.add_argument("--out", default=DOCS, help="where to write (default: docs/)")
    p.add_argument("--voice", action="store_true",
                   help="make missing clips with OpenRouter's text to speech")
    p.add_argument("--gif", help="scenarios for the GIF (default: the first three)")
    p.add_argument("--one-step", help="scenario for one-step.png (default: the first that "
                                      "looks at the screen to use the pointer)")
    p.add_argument("--tts-model", default=TTS_MODEL)
    p.add_argument("--tts-voice", default=TTS_VOICE)
    args = p.parse_args()
    run, out = os.path.abspath(args.run), os.path.abspath(args.out)
    _, harness = load_harness(run)
    report = read_json(os.path.join(run, "report.json"))
    ids = [s.strip() for s in args.scenarios.split(",") if s.strip()]
    gif_ids = [s.strip() for s in (args.gif or ",".join(ids[:3])).split(",") if s.strip()]
    print("Replaying the test run on the pretend Mac...")
    data = {sid: gather(harness, run, report, sid) for sid in dict.fromkeys(ids + gif_ids)}
    voices = clips(data, os.path.join(out, "demo", "voice"), args)

    def turn_scenes(chosen):
        return [TurnScene(n, len(chosen), t, voices[clip_name(data[sid]["id"], i)], i == 0)
                for n, sid in enumerate(chosen, 1) for i, t in enumerate(data[sid]["turns"])]

    turns = turn_scenes(ids)
    rows, first = [], set()
    for scene, (sid, i) in zip(turns, [(s, i) for s in ids for i in range(len(data[s]["turns"]))]):
        jev = [it for it in scene.items if it["kind"] in ("jev", "look")]
        sub = ("the same test, next command" if sid in first else
               f"passed {data[sid]['passed']} test runs")
        rows.append((scene.said, len(jev), round(sum(it["secs"] for it in jev) * 1000),
                     scene.t_done - scene.t_eos, sub))
        first.add(sid)
        print(f"  {sid}: “{scene.clip.heard}” → {len(jev)} Jev "
              f"request{'s' * (len(jev) != 1)}, {scene.t_done - scene.t_eos:.2f} s from the end "
              "of speech")
    cut = any(s.cut for s in turns)
    used = [s.clip for s in turns]
    whisper = " and ".join(dict.fromkeys(c.whisper for c in used))
    same = all(c.same for c in used)
    notes = [f"Jev's answers and times: the step logs of test run {os.path.basename(run)} "
             f"({report.get('model', 'Jev')} on OpenRouter).",
             f"Whisper ({whisper})"
             + (" heard every clip word for word as the test's command; its" if same else "")
             + " time: the fastest of five runs on this Mac.",
             f"End of speech: where the voice in the clip ends. The app then waits for {PAUSE_S} s "
             "of quiet before Whisper writes it down.",
             f"Action times are not measured: the gold pointer's own timing, or {KEY_S} s without "
             "it, and never less than the waits in the app's code (a file drag: "
             f"{app_waits('drag', '', 1, 'drag'):.1f} s).",
             "A real Mac also takes time to make screenshots and open apps; the test screens "
             "change at once." + (f" Parts over {CAP_S} s are shown shortened." if cut else
                                  " Nothing is cut short or sped up.")]
    scenes = [TitleScene(" and ".join(dict.fromkeys(c.voice for c in used)), whisper,
                         report.get("model", "Jev")),
              *turns, EndScene(rows, notes)]
    os.makedirs(out, exist_ok=True)
    mp4, gif, png = (os.path.join(out, n) for n in ("demo.mp4", "demo.gif", "one-step.png"))
    with tempfile.TemporaryDirectory() as tmp:
        print("Drawing the video...")
        wav = os.path.join(tmp, "voice.wav")
        seconds = soundtrack(scenes, wav)
        render(scenes, FPS, ["-i", wav, "-map", "0:v", "-map", "1:a",
                             "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
                             "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709",
                             "-c:v", "libx264", "-preset", "slow", "-tune", "animation",
                             "-crf", "21", "-c:a", "aac", "-b:a", "64k",
                             "-movflags", "+faststart", "-shortest", mp4])
        print("Drawing the GIF...")
        mid, pal = os.path.join(tmp, "gif.mkv"), os.path.join(tmp, "palette.png")
        render(turn_scenes(gif_ids), GIF_FPS,
               ["-vf", f"scale={GIF_W}:-2:flags=lanczos", "-c:v", "ffv1", mid], small=1.35)
        ffmpeg("-i", mid, "-vf", "palettegen=max_colors=256:stats_mode=diff", pal)
        ffmpeg("-i", mid, "-i", pal, "-lavfi",
               "paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle", "-loop", "0", gif)
    step = args.one_step or next((sid for sid in ids if any(
        a["rec"].get("looked") and a["kind"] in POINTER_KINDS
        for t in data[sid]["turns"] for a in t["acts"])), None)
    if step and step not in data:
        data[step] = gather(harness, run, report, step)
    made = bool(step) and one_step(harness, data[step], run, png)
    print(f"\n{mp4}: {seconds:.1f} s, {os.path.getsize(mp4) / 1e6:.1f} MB")
    print(f"{gif}: {os.path.getsize(gif) / 1e6:.1f} MB")
    print(f"{png}: {os.path.getsize(png) / 1e3:.0f} KB" if made else
          "one-step.png: no step that looked at the screen to use the pointer")


if __name__ == "__main__":
    main()
