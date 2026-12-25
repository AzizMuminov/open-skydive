"""The line between the agent and the Mac app (link.py), without the app, a microphone or a model.

Typed words must go the way that spoken ones go; the microphone can be switched off and on, and comes back by itself
after it was gone; "stop" ends what is under way, and only that; and when the app goes, the agent does, too.

    .venv/bin/python tests/check_app.py
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
import numpy as np  # noqa: E402

BAD: list = []


def same(name: str, got, want) -> None:
    print(f"  {'ok  ' if got == want else 'BAD '} {name}" + ("" if got == want else f": {got}, not {want}"))
    if got != want:
        BAD.append(name)


class Sound:
    """A stand-in for sounddevice: streams that give a block only when told to."""
    streams: list = []
    started = 0
    missing = False

    class InputStream:
        def __init__(self, callback=None, **k):
            if Sound.missing:
                raise OSError("no input device")
            self.callback, self.open = callback, True
            Sound.streams.append(self)

        def start(self):
            if getattr(Sound, "room", True):  # the first half second, for a microphone that is on from the start
                for _ in range(10):
                    self.gives(0.001)

        def gives(self, loud: float) -> None:
            self.callback(np.full((800, 1), loud, np.float32), None, None, None)

        def stop(self):
            self.open = False
        close = abort = stop

    @staticmethod
    def _terminate():
        Sound.started += 1

    @staticmethod
    def _initialize():
        pass


sys.modules["sounddevice"] = Sound
import agent  # noqa: E402
import check_outcome  # noqa: E402
import link  # noqa: E402
import voice  # noqa: E402

voice.transcribe = lambda audio: "spoken words"


def take(mic, n: int, secs: float = 3.0) -> list:
    """The next n things that are heard."""
    got: list = []

    def work() -> None:
        for e in mic.events(threading.Event()):
            got.append(e)
            if len(got) >= n:
                return
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(secs)
    return got


def typed() -> None:
    mic = voice.Mic(None, listen=False)
    same("started with the microphone off, macOS isn't asked for it", (mic.on, len(Sound.streams)), (False, 0))
    mic.say("open notes")
    mic.say("close it")
    same("typed words come at once, each as it was written", take(mic, 2), [("typed", "open notes"), ("typed", "close it")])
    mic.end()
    same("and then nothing more", take(mic, 1, 1.0), [])

    mic = voice.Mic()
    s = Sound.streams[-1]
    for loud in [0.3] * 10 + [0.0] * 4:
        s.gives(loud)
    mic.say("typed meanwhile")
    kinds = [k for k, _ in take(mic, 3)]
    same("typed while speaking: both are heard", sorted(set(kinds)), ["early", "start", "typed"])
    mic.listen(False)


def switched() -> None:
    mic = voice.Mic()
    first = Sound.streams[-1]
    mic.listen(False)
    same("off: the stream is closed, so macOS shows no microphone in use", (mic.on, first.open, mic.stream), (False, False, None))
    Sound.room = False
    mic.listen(True)
    mic.listen(True)
    now = Sound.streams[-1]
    same("on again: one new stream", (mic.on, now is first, now.open), (True, False, True))
    for loud in [0.02] * 10 + [0.03] * 8 + [0.3] * 8 + [0.0] * 4:  # a louder room than before
        now.gives(loud)
    got = take(mic, 2)
    same("the room is measured anew: its noise is no speech", ([k for k, _ in got], round(mic.threshold, 3)), (["start", "early"], 0.06))

    voice.DEAD_S, Sound.missing = 0.05, True
    n = len(Sound.streams)
    got = []
    t = threading.Thread(target=lambda: got.extend(take(mic, 1, 3.0)), daemon=True)
    t.start()
    time.sleep(0.4)
    same("it is gone, and there is no other one: it goes on trying", (len(Sound.streams) == n, Sound.started > 1), (True, True))
    Sound.missing = False
    time.sleep(0.3)
    same("one is there again: it listens by itself", (len(Sound.streams) > n, Sound.streams[-1].open), (True, True))
    mic.say("hello")
    t.join(3.0)
    same("and went on working", got, [("typed", "hello")])
    mic.listen(False)
    voice.DEAD_S, Sound.room = 2.0, True


class Mic:
    on, words, ended = True, None, False

    def __init__(self):
        self.words = []

    def say(self, words):
        self.words.append(words)

    def listen(self, on):
        if on == "broken":
            raise OSError
        self.on = on

    def end(self):
        self.ended = True


def line() -> None:
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        link.out(state="working")
    same("without the app nothing goes out", err.getvalue(), "")
    link.open_up()
    halted, mic = [], Mic()
    brain = SimpleNamespace(busy=False, leaving=False, halt=lambda: halted.append(1))
    said = ['{"say": "open notes"}\n', "no json\n", "[1]\n", '{"say": "  "}\n', '{"listen": false}\n', '{"listen": "yes"}\n', '{"stop": true}\n', '{"say": 7}\n']
    with contextlib.redirect_stderr(err):
        link.follow(brain, mic, said).join(2.0)
        link.out(said="what's «this»?")
    same("what the app says is done, and what makes no sense isn't", (mic.words, mic.on, len(halted)), (["open notes"], False, 2))
    same("the app has gone: the agent ends", (brain.leaving, mic.ended), (True, True))
    out = [json.loads(x[1:]) for x in err.getvalue().split("\n") if x.startswith(link.MARK)]
    same("each line out is marked", out, [{"state": "off"}, {"said": "what's «this»?"}])
    mic = Mic()
    mic.listen = lambda on: (_ for _ in ()).throw(OSError("busy"))
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        link.follow(brain, mic, ['{"listen": true}\n', '{"say": "go on"}\n']).join(2.0)
    same("a microphone that can't be used is told, and typed words still work", (
        "can't be used" in err.getvalue(), mic.words), (True, ["go on"]))


def stopping() -> None:
    class Slow(check_outcome.Mac):
        def click(self, *a, **k):
            self.brain.halt()  # stop is pressed during the first click
            return super().click(*a, **k)
    agent.time = SimpleNamespace(time=time.time, sleep=lambda s: None)
    mac = Slow(0)
    b = mac.brain = check_outcome.unsure(mac, 0.05)
    b._stop, b.busy, b.shown = threading.Event(), True, []
    b.tell = lambda text, secs=6.0: b.shown.append(text)
    with contextlib.redirect_stdout(io.StringIO()):
        ok = b.run("open it")
    same("stop, during a plain command: the move under way is the last", (mac.clicks, ok, b.shown), (1, False, ["Stopping."]))
    b.busy, b.shown = False, []
    b._stop.clear()
    b.halt()
    same("stop, while it does nothing: the next command isn't stopped by it", (b._stop.is_set(), b.shown), (False, []))


def main() -> int:
    for check in (typed, switched, line, stopping):
        check()
    v = subprocess.run([sys.executable, os.path.join(ROOT, "agent.py"), "--version"], capture_output=True, text=True).stdout.strip()
    same("the version is the one in VERSION", v, "Open Skydive " + open(os.path.join(ROOT, "VERSION")).read().strip())
    if BAD:
        print(f"{len(BAD)} wrong: " + "; ".join(BAD))
        return 1
    print("The app and the agent: typed words, the microphone, stop, and the end.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
