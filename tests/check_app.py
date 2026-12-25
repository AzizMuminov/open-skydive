"""The agent as the Mac app runs it (link.py), without the app, a microphone or a model: the real main loop, told over a pipe what
the app tells it, in a room that is played ten times as fast. The faults these cases stand for were all there once.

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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.environ.update(AGENT_LOG="0", SKYDIVE_SOUNDS="off", SKYDIVE_POINTER="off")
import numpy as np  # noqa: E402

BAD: list = []


def same(name: str, got, want) -> None:
    print(f"  {'ok  ' if got == want else 'BAD '} {name}" + ("" if got == want else f": {got}, not {want}"), file=sys.__stdout__, flush=True)
    if got != want:
        BAD.append(name)


class Sound:
    """A stand-in for sounddevice: a microphone in a quiet room, which hears what `says` plays."""
    there = gives = True
    late = 0.0  # s: until the first sound comes
    room, play, streams, lock = 0.001, [], [], threading.Lock()

    class InputStream:
        def __init__(self, callback=None, **k):
            if not Sound.there:
                raise OSError("Error querying device -1")
            self.callback, self.open = callback, False
            Sound.streams.append(self)

        def start(self):
            self.open = True
            threading.Thread(target=self.run, daemon=True).start()

        def run(self):
            time.sleep(Sound.late)
            while self.open:
                if Sound.there and Sound.gives:
                    with Sound.lock:
                        loud = Sound.play.pop(0) if Sound.play else Sound.room
                    self.callback(np.full((800, 1), loud, np.float32), None, None, None)
                time.sleep(0.005)

        def abort(self):
            self.open = False
        close = abort

    _terminate = _initialize = staticmethod(lambda: None)


sys.modules["sounddevice"] = Sound
import agent  # noqa: E402
import check_goals as cg  # noqa: E402
import check_outcome  # noqa: E402
import decide  # noqa: E402
import link  # noqa: E402
import mac_actions  # noqa: E402
import voice  # noqa: E402

TIDY, NOTES, RISKY = cg.TIDY, "open notes", "empty the trash"
heard, lengths = [""], []  # what Whisper makes of what is said, and how long that was
voice.transcribe = lambda audio: (lengths.append(len(audio) / voice.RATE), heard[0])[1]
voice.set_vocabulary = lambda words: None
voice.warm_up = lambda: None
voice.DEAD_S, voice.FIRST_S = 0.2, 0.5
agent.Brain.warm_early = lambda self: None  # (the made-up model has no connection)
link.END_S = 1e6  # (it would end this test)


def says(words: str, secs: float = 0.6, loud: float = 0.3) -> None:
    heard[0] = words
    with Sound.lock:
        Sound.play[:] = [loud] * round(secs / voice.BLOCK_S)


def hands(b) -> mac_actions.Hands:
    """The real hands, for a made-up Mac: each job of a goal is a move."""
    h = b.mac.HANDS = mac_actions.Hands()
    h.given_up = lambda: b.leaving or b._stop.is_set()
    return h


class App:
    """What the Mac app does: it writes lines, and reads what comes back."""

    def __init__(self, brain, listen: bool = True):
        r, w = os.pipe()
        self.into, sys.stdin = os.fdopen(w, "w", buffering=1), os.fdopen(r)
        self.brain, self.told, self.left, self.error = brain, [], threading.Event(), None
        link.open_up(self)

        def work() -> None:
            try:
                agent.voice_loop(brain, None, True, listen)
            except BaseException as e:
                self.error = e
            self.left.set()
        threading.Thread(target=work, daemon=True).start()
        self.until(lambda: self.state in ("listening", "deaf", "off"))

    def write(self, line: str) -> None:
        self.told.append(json.loads(line.removeprefix(link.MARK)))

    def flush(self) -> None:
        pass

    def send(self, **what) -> None:
        self.into.write(json.dumps(what) + "\n")

    def all(self, kind: str) -> list:
        return [t[kind] for t in self.told if kind in t]

    @property
    def state(self) -> str:
        return (self.all("state") or [""])[-1]

    def until(self, test, secs: float = 3.0) -> bool:
        end = time.time() + secs
        while not test() and time.time() < end:
            time.sleep(0.002)
        return bool(test())

    def rests(self, secs: float = 3.0) -> bool:
        """Until it has nothing left to do."""
        time.sleep(0.1)
        return self.until(lambda: not self.brain.busy, secs) and self.until(lambda: self.state != "working")

    def quit(self) -> None:
        self.into.close()
        self.left.wait(4)
        for s in Sound.streams:
            s.abort()
        Sound.there, Sound.gives, Sound.late = True, True, 0.0
        Sound.play.clear()


def end(**more):
    return cg.goals.Turn(**{**cg.DONE, "keep": [], **more})


def typing() -> None:
    """Somebody who only types."""
    b = cg.brain({TIDY: cg.GOAL, NOTES: {}, "a nice day": {"has_command": 0.05}}, cg.job(cg.SHOTS, **cg.FIRST), end())
    app = App(b, listen=False)
    same("the microphone stays off, and macOS isn't asked for it", (app.state, len(Sound.streams)), ("off", 0))
    app.send(say=TIDY)
    app.until(lambda: b.goal is None and b.did == [cg.SHOTS])
    app.rests()
    app.send(say=NOTES)
    same("what is typed after a goal is done, at once", (app.until(lambda: NOTES in b.did, 0.5), app.state), (True, "off"))
    app.send(say="a nice day")
    app.until(lambda: "in that" in app.all("tells")[-1], 1.0)
    same("typed words that ask for nothing: it says so", app.all("tells")[-1], "I don't see what to do in that. Say what you want done.")
    app.quit()
    same("the app quits: the loop ends", (app.left.is_set(), app.error), (True, None))


def shown() -> None:
    """The state that the app shows is what is under way, whatever began it."""
    def run(words: str, says_: dict, *turns, spoken: bool = False, works=lambda c: True, stop: bool = False):
        during, first = [], []

        def job(c: str):
            time.sleep(0.05)
            (during if first else []).append(app.state)
            return works(c)
        b = cg.brain({TIDY: cg.GOAL, words: says_}, *turns, works=job)
        app = App(b)
        app.send(say=TIDY)
        if stop:
            app.until(lambda: b.did)
            app.send(stop=True)
        app.rests()
        first.append(app.state)
        says(words) if spoken else app.send(say=words)
        app.until(lambda: b.goal is None)
        app.rests()
        app.quit()
        return first[0], set(during), app.state

    def asks():
        return cg.goals.Turn("ask", question="May the invoices go to the Trash?", last="first")
    trash = "put the installers in the Trash"
    for spoken in (False, True):
        how = "spoken" if spoken else "typed"
        same(f"a goal's question, and the answer {how}", run("yes they can", {"goal_reply": "answer"}, asks(), cg.job(cg.SHOTS), end(), spoken=spoken),
             ("waiting", {"working"}, "listening"))
        same(f"stopped, then \"go on\" {how}", run("go on", {"goal_reply": "go on"}, cg.job(cg.SHOTS, **cg.FIRST), cg.job(cg.BILLS), cg.job(cg.SHOTS + "!"), end(),
                                                   spoken=spoken, stop=True), ("listening", {"working"}, "listening"))
    same("a step that waits for a yes, and a no", run("no leave them", {"reply": "no"}, cg.job(trash, **cg.FIRST), cg.job(cg.SHOTS), end(),
                                                      works=lambda c: "yes?" if c == trash else True), ("waiting", {"working"}, "listening"))
    b = cg.brain({})
    app = App(b)
    Sound.play[:] = [0.3] * 3
    app.until(lambda: app.state == "hearing", 1.0)
    app.until(lambda: app.state == "listening", 1.0)
    same("a cough: it listens again", app.all("state"), ["loading", "opening", "listening", "hearing", "listening"])
    app.quit()


def old_yes() -> None:
    """A yes that never came."""
    agent.CONFIRM_S, was = 0.3, agent.CONFIRM_S
    b = cg.brain({RISKY: {}, TIDY: cg.GOAL, "yes": {"reply": "yes"}}, cg.job(cg.SHOTS, **cg.FIRST), cg.job(cg.BILLS), end(), works=lambda c: "yes?" if c == RISKY else True)
    app = App(b)
    app.send(say=RISKY)
    same("it waits for a yes, and no longer than that counts", (app.until(lambda: app.state == "waiting"), app.until(lambda: app.state == "listening", 1.0)), (True, True))
    app.send(say=TIDY)
    app.until(lambda: b.goal is None and cg.BILLS in b.did)
    same("a goal after it doesn't ask for that step again", b.did, [RISKY, cg.SHOTS, cg.BILLS])
    app.quit()
    agent.CONFIRM_S = was


def microphone() -> None:
    lengths.clear()
    b = cg.brain({NOTES: {}, "delete the project": {}})
    app = App(b)
    says("delete the project", 3.0)
    app.until(lambda: app.state == "hearing")
    time.sleep(0.05)
    app.send(listen=False)
    off = app.until(lambda: app.state == "off")
    same("switched off: macOS shows it as off", (off, any(s.open for s in Sound.streams)), (True, False))
    Sound.play.clear()
    app.send(listen=True)
    app.until(lambda: app.state == "listening")
    time.sleep(0.3)
    same("what was being said then is forgotten", (b.did, lengths), ([], []))
    app.send(listen=False)
    app.until(lambda: app.state == "off")
    app.send(listen=True)
    app.until(lambda: app.state == "listening")
    says(NOTES)
    same("as it says that it listens, it does", app.until(lambda: b.did == [NOTES], 1.0), True)
    app.send(listen=False)
    app.until(lambda: app.state == "off")
    says("the news on television", 0.7, 0.08)
    app.send(listen=True)
    app.until(lambda: app.state == "listening")
    time.sleep(0.2)
    says(NOTES, 0.6, 0.08)
    same("talk as it goes on isn't taken for the noise of the room", app.until(lambda: b.did == [NOTES] * 2, 1.0), True)

    Sound.there = False
    same("unplugged: it says so", (app.until(lambda: app.state == "deaf"), app.all("tells")[-1]), (True, "I can't hear you: there is no microphone."))
    app.send(say=NOTES)
    app.until(lambda: len(b.did) == 3)
    time.sleep(0.5)
    same("and only once, while typed words still come in", (len(b.did), len(app.all("tells"))), (3, 1))
    Sound.there = True
    same("back again: it listens by itself", (app.until(lambda: app.state == "listening"), app.all("tells")[-1]), (True, "I can hear you again."))
    app.quit()
    b, Sound.late, n = cg.brain({NOTES: {}}), 0.35, len(Sound.streams)
    app = App(b)
    app.until(lambda: app.state == "listening")
    says(NOTES)
    same("a microphone that takes its time is waited for", (app.until(lambda: b.did == [NOTES]), len(Sound.streams) - n), (True, 1))
    app.quit()
    for what in ("there", "gives"):
        setattr(Sound, what, False)
        b = cg.brain({NOTES: {}})
        app = App(b)
        app.send(say=NOTES)
        same(f"no microphone from the start ({what}): one can type", (app.state, app.until(lambda: b.did == [NOTES])), ("deaf", True))
        app.quit()


def both() -> None:
    """Typed while somebody speaks."""
    lengths.clear()
    b = cg.brain({NOTES: {}, "a whole sentence": {}})
    app = App(b)
    says("a whole sentence", 3.0)
    app.until(lambda: app.state == "hearing")
    time.sleep(0.05)
    app.send(say=NOTES)
    app.until(lambda: len(b.did) == 2)
    same("typed while one speaks: both are done, and the sentence stays whole", (b.did, lengths[-1] > 3.0), ([NOTES, "a whole sentence"], True))
    app.quit()


def trouble() -> None:
    """An error ends what was said, not the agent."""
    b = cg.brain({NOTES: {}, "talk in the room": {"has_command": 0.05}})
    real, there = b.jev.ask, []

    def ask(*a, **k):
        if not there:
            raise decide.DecisionError("Could not reach openrouter.ai.")
        return real(*a, **k)
    b.jev.ask = ask
    app = App(b)
    for _ in range(3):
        says("talk in the room")
        time.sleep(0.5)
    n = len(app.all("tells"))
    app.send(say=NOTES)
    app.until(lambda: len(app.all("tells")) > n)
    same("offline: talk brings it up once, typed words each time", (n, app.all("tells")), (1, ["I can't do that now: Could not reach openrouter.ai."] * 2))
    there.append(1)
    app.send(say=NOTES)
    same("and it goes on once the network is back", (app.until(lambda: b.did == [NOTES]), app.left.is_set()), (True, False))
    look, b.look = b.look, lambda fresh=False: (_ for _ in ()).throw(PermissionError("no picture"))
    app.send(say=NOTES)
    app.until(lambda: "no picture" in app.all("tells")[-1])
    b.look = look
    app.send(say=NOTES)
    same("a look that fails is no end either", app.until(lambda: len(b.did) == 2), True)
    keep, b.keep_log = b.keep_log, lambda on: (_ for _ in ()).throw(OSError("the disk is full"))
    app.send(log=True)
    app.send(say=NOTES)
    same("a line that can't be done: the next one is", (app.until(lambda: len(b.did) == 3), app.all("trouble")[-1]), (True, "the disk is full"))
    app.quit()

    def fails(c: str) -> bool:
        if c == cg.SHOTS and not failed:
            failed.append(1)
            raise PermissionError("no picture")
        return "yes?" if c == RISKY else True
    failed: list = []
    b = cg.brain({TIDY: cg.GOAL, RISKY: {}, "yes": {"reply": "yes"}}, cg.job(cg.SHOTS, **cg.FIRST), cg.job(cg.BILLS), end(), works=fails)
    app = App(b, listen=False)
    app.send(say=TIDY)
    app.until(lambda: failed and not b.busy)
    app.send(say=RISKY)
    app.until(lambda: app.state == "waiting")
    app.send(say="yes")
    app.rests()
    time.sleep(0.2)
    same("an error in a goal: a yes to something else doesn't take it up again", b.did, [cg.SHOTS, RISKY, "(moved them)"])
    app.quit()


def stopping() -> None:
    def goal(before: float, act) -> tuple:
        b = cg.brain({TIDY: cg.GOAL}, *[cg.job(f"job {i}", **cg.FIRST) for i in range(40)], works=lambda c: time.sleep(0.05) or True)
        real = b.jev.ask

        def ask(state, questions, images=None):
            time.sleep(0.3 if "finished" in questions else 0)  # the first request about what was said
            return real(state, questions, images)
        b.jev.ask = ask
        app = App(b, listen=False)
        app.send(say=TIDY)
        time.sleep(before)
        act(app)
        app.rests()
        time.sleep(0.2)
        n = len(b.did)
        app.into.closed or app.quit()
        return n
    same("stop, before it has begun: nothing is done", goal(0.15, lambda app: app.send(stop=True)), 0)
    same("the app quits before it has begun: nothing is done", goal(0.15, lambda app: app.quit()), 0)
    same("stop, in the middle: it was at the second or third", goal(0.42, lambda app: app.send(stop=True)) < 5, True)
    b = cg.brain({TIDY: cg.GOAL}, *[cg.job(f"job {i}", **cg.FIRST) for i in range(40)])
    look, b.look = b.look, lambda fresh=False: (time.sleep(0.3), look(fresh))[1]
    app = App(b, listen=False)
    app.send(say=TIDY)
    time.sleep(0.1)
    app.send(stop=True)
    time.sleep(0.6)
    same("stop, while it still looks at the screen for it: nothing is done", (b.did, "Stopping." in app.all("tells")), ([], True))
    app.quit()

    b = cg.brain({TIDY: cg.GOAL, "stop": {"meant": "stop"}, NOTES: {}}, cg.job(cg.SHOTS, **cg.FIRST), end(), works=lambda c: at.append(b._stop.is_set()) or True)
    at, real = [], b.jev.ask
    b.jev.ask = lambda s, q, i=None: (time.sleep(2.2 if "meant" in q else 0), real(s, q, i))[1]
    b.ears = lambda over: b.overhear("stop", True)
    b.hear(TIDY, b.look(), final=True)
    time.sleep(0.4)
    b.hear(NOTES, b.look(), final=True)
    same("a stop that was understood too late doesn't end the next command", (b.did, at, "Stopping." in b.mac.said), ([cg.SHOTS, NOTES], [False, False], False))

    class Slow(check_outcome.Mac):
        def click(self, *a, **k):
            self.brain.halt()  # stop is pressed during the first click
            return super().click(*a, **k)
    mac = Slow(0)
    b = mac.brain = check_outcome.unsure(mac, 0.05)
    b._stop, b.busy, b.shown = threading.Event(), True, []
    b.tell = lambda text, secs=6.0: b.shown.append(text)
    slept, agent.time.sleep = agent.time.sleep, lambda s: None
    ok = b.run("open it")
    agent.time.sleep = slept
    same("stop, during a plain command: the move under way is the last", (mac.clicks, ok, b.shown), (1, False, ["Stopping.", "Stopped."]))
    b.busy, b._stop, b.shown = False, threading.Event(), []
    b.halt()
    same("stop, while it does nothing: nothing happens", (b._stop.is_set(), b.shown), (False, []))


def meanwhile() -> None:
    """Typed while it works on a goal."""
    second, all_of_it = "find a hotel in Miami", [cg.job(f"job {i}", **cg.FIRST) for i in range(9)]
    b = cg.brain({TIDY: cg.GOAL, second: {**cg.GOAL, "meant": "nothing"}, "not the letters": {"meant": "more"}}, cg.job(cg.SHOTS, **cg.FIRST), cg.job(cg.BILLS), end(),
                 cg.job("open a hotel site", **cg.FIRST), end(), works=lambda c: time.sleep(0.2) or True)
    app = App(b)
    app.send(say=TIDY)
    app.until(lambda: b.did)
    app.send(say="not the letters")
    app.until(lambda: b.goal and b.goal.heard)
    same("what is said about the goal reaches it", b.goal.heard, ["not the letters"])
    app.send(say=second)
    app.until(lambda: "open a hotel site" in b.did)
    app.rests()
    same("another goal comes next, and it says so", (b.did, "I'll do that next." in app.all("tells")), ([cg.SHOTS, cg.BILLS, "open a hotel site"], True))
    app.quit()

    def goal(says_: dict, *turns, wait: float = 0.2):
        b = cg.brain({TIDY: cg.GOAL, **says_}, *turns or all_of_it, works=lambda c: time.sleep(wait) or True)
        return b, App(b, listen=False)
    b, app = goal({NOTES: {}}, wait=0.3)
    app.send(say=TIDY)
    app.until(lambda: b.did)
    app.send(stop=True)
    app.send(say=NOTES)
    app.until(lambda: NOTES in b.did)
    same("typed right after a stop: that is done next", b.did, ["job 0", NOTES])
    app.quit()
    b, app = goal({second: {**cg.GOAL, "meant": "nothing"}})
    app.send(say=TIDY)
    app.until(lambda: b.did)
    app.send(say=second)
    app.until(lambda: "I'll do that next." in app.all("tells"))
    app.send(stop=True)
    app.rests()
    time.sleep(0.3)
    same("typed before a stop: that isn't done any more", (len(b.did) < 4, b.goal.said, app.state), (True, TIDY, "off"))
    app.quit()
    b, app = goal({"not the letters": {"meant": "more"}}, wait=0.05)
    app.into.write(json.dumps({"say": TIDY}) + "\n" + json.dumps({"say": "not the letters"}) + "\n")
    app.until(lambda: "OK." in app.all("tells"), 1.0)
    same("typed in one go: the second line reaches the goal of the first", ("OK." in app.all("tells"), "not the letters" in b.did), (True, False))
    app.send(stop=True)
    app.rests()
    app.quit()

    late = threading.Event()

    def last():
        late.set()
        time.sleep(0.4)  # the answer is on its way
        return end()
    b, app = goal({"and the bills, too": {"meant": "more"}}, cg.job(cg.SHOTS, **cg.FIRST), last, cg.job(cg.BILLS), end(), wait=0.0)
    app.send(say=TIDY)
    late.wait(2)
    app.send(say="and the bills, too")
    app.until(lambda: b.goal is None)
    same("said while the last answer is on its way: it is done, too", b.did, [cg.SHOTS, cg.BILLS])
    app.quit()

    b, app = goal({"and the bills, too": {**cg.GOAL, "meant": "more"}}, cg.job(cg.SHOTS, **cg.FIRST), end(), cg.job(cg.BILLS, **cg.FIRST), end(), wait=0.0)
    ask, b.jev.ask = b.jev.ask, lambda s, q, i=None: (time.sleep(0.5 if "meant" in q else 0), ask(s, q, i))[1]
    real, said = b.finish, []

    def finish(*a) -> None:
        if not said:  # typed now, it is understood only once the goal is over
            said.append(app.send(say="and the bills, too"))
            time.sleep(0.2)
            real(*a)
            time.sleep(0.5)
        else:
            real(*a)
    b.finish = finish
    app.send(say=TIDY)
    app.until(lambda: cg.BILLS in b.did)
    same("said just as the goal ends: it comes next", (b.did, "OK." in app.all("tells")), ([cg.SHOTS, cg.BILLS], False))
    app.quit()

    b, n = cg.brain({TIDY: cg.GOAL, "stop": {"meant": "stop"}}, *all_of_it, works=lambda c: time.sleep(0.1) or True), []
    real = b.overhear

    def trips(*a) -> bool:
        n.append(1)
        if len(n) == 1:
            raise ValueError("a fault")
        return real(*a)
    b.overhear = trips
    app = App(b)
    app.send(say=TIDY)
    app.until(lambda: b.did)
    with contextlib.redirect_stderr(io.StringIO()):
        app.send(say="stop")
        app.send(say="stop")
        app.until(lambda: len(n) == 2)
        app.rests()
    same("a fault with one line typed in a goal: the next one is heard", (len(n), len(b.did) < 5), (2, True))
    app.quit()


def still() -> None:
    """While the app's menu or field is open, its hands are still."""
    def goal(says_: dict):
        moves: list = []

        def job(c: str) -> bool:
            time.sleep(0.03)
            try:
                h.move()
            except mac_actions.Halted:
                return False
            moves.append(c)
            return True
        b = cg.brain({TIDY: cg.GOAL, **says_}, *[cg.job(f"job {i}", **cg.FIRST) for i in range(60)], works=job)
        h = hands(b)
        app = App(b, listen=False)
        app.send(say=TIDY)
        app.until(lambda: moves)
        app.send(hold=True)
        app.until(lambda: app.all("held"))
        return b, app, h, moves
    b, app, h, moves = goal({"not the letters": {"meant": "more"}})
    n = len(moves)
    time.sleep(0.3)
    same("held: nothing moves", len(moves) - n, 0)
    real, b.jev.ask = b.jev.ask, lambda s, q, i=None: (time.sleep(0.3 if "meant" in q else 0), real(s, q, i))[1]
    app.send(say="not the letters", hold=False)
    time.sleep(0.15)
    waits = len(moves) - n
    same("until the words typed there are understood", (waits, app.until(lambda: len(moves) > n)), (0, True))
    app.send(hold=True)  # the field once more,
    app.until(lambda: len(app.all("held")) == 3)
    app.send(say="not the letters", hold=False)
    app.send(hold=True)  # and at once the menu
    app.until(lambda: len(app.all("held")) == 5)
    n = len(moves)
    time.sleep(0.6)
    same("words that are understood don't let go for the menu", len(moves) - n, 0)
    app.send(stop=True)
    app.send(hold=False)
    app.rests()
    same("stop, while it waits: that move isn't made any more", (len(moves) - n, app.all("tells")[-1]), (0, "Stopped. Say “go on” to go on."))
    app.quit()
    for how, act in (("\"quit\" typed", lambda app: app.send(say="quit", hold=False)), ("the app quits", lambda app: app.into.close())):
        b, app, h, moves = goal({})
        n = len(moves)
        act(app)
        same(f"{how} while its hands are still: it ends at once, without another move", (app.left.wait(1.5), len(moves) - n), (True, 0))
        app.into.closed or app.quit()
    b = cg.brain({TIDY: cg.GOAL}, *[cg.job(f"job {i}", **cg.FIRST) for i in range(9)], works=lambda c: (app.send(say="quit"), time.sleep(0.2), 1 / 0))
    app = App(b, listen=False)
    app.send(say=TIDY)
    same("quit, and then the job ends in an error: it ends all the same", (app.left.wait(2.0), app.error, b.did), (True, None, ["job 0"]))
    app.quit()
    h, went = mac_actions.Hands(), []
    h.move()
    h.hold("app", True)
    t = threading.Thread(target=lambda: went.append(h.free()), daemon=True)
    t.start()
    t.join(0.1)
    waits = not went
    h.hold("app", False)
    t.join(1.0)
    same("a look waits, too", (waits, went, time.monotonic() - h.moved >= mac_actions.LANDS_S), (True, [True], True))
    h.hold("app", True)
    h.hold("app", False, 0.3)
    h.hold("app", True)  # opened again before the keyboard was back
    began = time.monotonic()
    t = threading.Thread(target=lambda: (h.free(), went.append(time.monotonic() - began)), daemon=True)
    t.start()
    t.join(0.4)
    waits = len(went) == 1
    h.hold("app", False, 0.1)
    t.join(1.0)
    same("free only once the last one has let go, and a moment after that", (waits, 0.48 < went[-1] < 0.7), (True, True))


def keyboard() -> None:
    """A shortcut goes to its keys on the keyboard layout that is chosen."""
    b = cg.brain({})
    b.mac.layout = mac_actions.layout
    app = App(b, listen=False)

    def press(keys: str):
        try:
            return [code for code, _ in mac_actions.parse_keys(keys)]
        except ValueError:
            return "no such key"
    mine = "cmd+a cmd+q cmd+shift+4 return"
    american = press(mine)
    app.send(keys={"a": 12, "q": 0, "z": 13, "w": 6, "m": 41, "'": 21, "-": 24, "é": 19})
    app.until(lambda: mac_actions.KEYCODES["a"] == 12)
    same("a French keyboard: A and Q have changed places, the numbers haven't", press(mine), [12, 0, 21, 36])
    app.send(keys={"q": 33, "a": 3})
    app.until(lambda: mac_actions.KEYCODES["q"] == 33)
    same("where a sign's place has a letter, the sign isn't pressed", (press("cmd+["), press("cmd+q")), ("no such key", [33]))
    app.send(keys={})
    app.until(lambda: mac_actions.KEYCODES["q"] == 12)
    same("and back", (press(mine), press("cmd+[")), (american, [33]))
    app.quit()


def told() -> None:
    """What the terminal says, the app says on the screen."""
    def run(words: str, opens: int = 1, **more) -> list:
        b = cg.brain({words: {}})
        mac = check_outcome.Mac(opens)
        inner = check_outcome.Brain(mac, **more)
        inner.running = inner.lesson = inner.goal = None
        inner.show = lambda text, secs: None

        def real(command, shot=None, first=None, **k):
            ok = agent.Brain.run(inner, command)
            b.pending = inner.pending
            return ok
        b.run = real
        app = App(b, listen=False)
        slept, agent.time.sleep = agent.time.sleep, lambda s: None
        app.send(say=words)
        app.until(lambda: app.all("tells"))
        agent.time.sleep = slept
        app.quit()
        return app.all("tells")
    same("the question before a step that can't be taken back", run("delete the report", risky=0.9), ["delete the report? Next: click Open (button). Yes or no?"])
    same("a click that never works", run("open the report", 0), ["That didn't work."])
    why = agent.Brain.why_not
    same("why not", [why(["click it: failed: it is gone."]), why(["stopped: the person said so"]), why(["press a key: stopped: which key?"]), why(["click Send: waiting for yes: click Send"])],
         ["That didn't work: it is gone.", "Stopped.", "I stopped: which key?", ""])


def line() -> None:
    """The line itself."""
    app = App(cg.brain({NOTES: {}}), listen=False)
    for bad in ("no json", "[1]", '{"say": "  "}', '{"say": 7}', '{"listen": "yes"}', '{"hold": 1}'):
        app.into.write(bad + "\n")
    app.send(say=NOTES)
    same("what makes no sense is left out", (app.until(lambda: app.brain.did == [NOTES]), app.state), (True, "off"))
    slow = threading.Event()
    voice.transcribe, was = lambda audio: (slow.set(), time.sleep(0.2), "words")[-1], voice.transcribe
    app.quit()
    app = App(cg.brain({"words": {}}))
    says("words")
    slow.wait(2)
    app.quit()
    voice.transcribe = was
    same("the app quits while Whisper is at work: a clean end, and nothing is done", (app.left.is_set(), app.error, app.brain.did), (True, None, []))
    b = cg.brain({}, end())
    b.jev = decide.Jev("old")
    out_there, was = b.jev.clone(), decide.api_key
    decide.api_key = lambda url: "new"
    app = App(b, listen=False)
    app.send(key=True)
    same("another key: all its clients have it, also one that is asking", (app.until(lambda: getattr(b.planner, "key", "") == "new"), out_there.key, b.jev.key), (True, "new", "new"))
    decide.api_key = was
    app.quit()
    r, w = os.pipe()
    keep, nowhere = os.dup(2), os.open(os.devnull, os.O_WRONLY)
    os.dup2(w, 2)
    link.open_up()
    os.dup2(nowhere, 2)  # as sounddevice does while PortAudio starts
    link.out(said="what's «this»?")
    os.dup2(keep, 2)
    same("nothing is lost while PortAudio starts", os.read(r, 999).decode(), link.MARK + json.dumps({"said": "what's «this»?"}) + "\n")
    link._to = None
    link.out(state="working")
    v = subprocess.run([sys.executable, os.path.join(ROOT, "agent.py"), "--version"], capture_output=True, text=True).stdout.strip()
    same("the version is the one in VERSION", v, "Open Skydive " + open(os.path.join(ROOT, "VERSION")).read().strip())


def main() -> int:
    checks = (typing, shown, old_yes, microphone, both, trouble, stopping, meanwhile, still, keyboard, told, line)
    for check in [c for c in checks if not sys.argv[1:] or c.__name__ in sys.argv[1:]]:
        with contextlib.redirect_stdout(io.StringIO()):
            check()
    if BAD:
        print(f"{len(BAD)} wrong: " + "; ".join(BAD))
        return 1
    print("The agent does what the app tells it, tells it what is under way, and ends with it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
