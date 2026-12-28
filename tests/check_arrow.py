"""The gold arrow is where the agent's hands are, without your screen.

The arrow is drawn by a small program of its own (overlay.py), and the hands (mac_actions.py) tell it
where they go and by when. It once took its time for each place, one after the other: a drawing's
corners were clicked every 0.06 s, it was up to 1.9 s behind, and parts of a model were there before
it had gone around them. So:

- at every press it is there: at a click, a double-click, each of a drawing's sixteen corners, a
  drag's start (also when it stands there already), at whatever moment of a frame it happens, and
  after a moment in which the Mac was too busy to move it;
- in a drag it goes along with what is dragged, two frames behind at most;
- a ring for each click and for a drag's start, none in a drawing;
- it comes to rest, and its timer stops;
- while the hands are to be still, it doesn't go ahead of them;
- what it says stands on the screen, beside what is drawn or the window it is told, not on it.

The real code of both runs here with a made-up clock, and made-up windows and timers. Nothing is
sent to an app and nothing is drawn.

    .venv/bin/python tests/check_arrow.py
"""
import itertools
import json
import math
import os
import sys
import threading
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mac_actions as m  # noqa: E402
import overlay  # noqa: E402

Q, KIT = m.Quartz, overlay.AppKit
W, H, FRAME = 1470, 956, 1 / 60
SHOT = SimpleNamespace(to_screen=lambda fx, fy: (fx * W, fy * H), bounds=(0, 0, W, H), drawn=())
PAW = [(0.648, 0.688), (0.662, 0.666), (0.688, 0.678), (0.694, 0.706), (0.686, 0.734), (0.686, 0.756), (0.695, 0.776), (0.690, 0.802),
       (0.688, 0.832), (0.665, 0.832), (0.666, 0.819), (0.676, 0.808), (0.678, 0.785), (0.670, 0.767), (0.653, 0.746), (0.645, 0.721)]
DOWN = (Q.kCGEventLeftMouseDown, Q.kCGEventRightMouseDown)


class Window:
    """A window that isn't shown: it only knows where it is."""
    def __init__(self) -> None:
        self.at, self.size = (0.0, 0.0), (0.0, 0.0)

    def initWithContentRect_styleMask_backing_defer_(self, rect, *_style) -> "Window":
        self.at, self.size = rect
        return self

    def setFrameOrigin_(self, at) -> None:
        self.at = at

    def frame(self) -> SimpleNamespace:
        return SimpleNamespace(size=SimpleNamespace(width=self.size[0], height=self.size[1]))

    def box(self) -> tuple:
        """left, top, right, bottom, from the top-left of the screen."""
        return self.at[0], H - self.at[1] - self.size[1], self.at[0] + self.size[0], H - self.at[1]

    def __getattr__(self, _name):
        return lambda *_a: None


class Kit:
    """AppKit, with such windows, and a screen of a known size."""
    NSWindow = SimpleNamespace(alloc=Window)
    NSScreen = SimpleNamespace(screens=lambda: [SimpleNamespace(frame=lambda: SimpleNamespace(size=SimpleNamespace(width=W, height=H)))])

    def __getattr__(self, name):
        return getattr(KIT, name)


class Rings(list):
    """The rings that are being drawn, and how many there were in all."""
    shown = 0

    def __iadd__(self, more) -> "Rings":
        Rings.shown += len(more)
        return super().__iadd__(more)


class Desk:
    """The hands and the arrow, and the time that goes by."""

    def __init__(self, start: float) -> None:
        self.now, self.timers, self.busy = start, [], (0.0, 0.0)
        self.presses, self.drags = [], []  # (how far the arrow is from each)
        a = self.arrow = overlay.Pointer.alloc().init()
        overlay.AppKit, overlay.front, overlay.time = Kit(), lambda: 7, SimpleNamespace(time=lambda: self.now)
        overlay.AppHelper = SimpleNamespace(callLater=lambda *_a: None)
        overlay.Foundation = SimpleNamespace(NSTimer=SimpleNamespace(
            scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_=lambda secs, *_a: self.timer(secs)))
        m.time = SimpleNamespace(time=lambda: self.now, monotonic=lambda: self.now, sleep=self.sleep)
        m.GOLD.send, m.GOLD.at, Q.CGEventPost = lambda msg: a.command(json.loads(json.dumps(msg))), (700.0, 500.0), self.post
        a.setup()
        a.pos, a.view = m.GOLD.at, SimpleNamespace(ripples=Rings(), setNeedsDisplay_=lambda _yes: None)
        a._place()

    def timer(self, secs: float) -> SimpleNamespace:
        t = SimpleNamespace(at=self.now + secs, on=True)
        t.invalidate = lambda: setattr(t, "on", False)
        self.timers.append(t)
        return t

    def sleep(self, secs: float, over: float = 0.002) -> None:
        """(A sleep takes a little longer than asked.)"""
        end = self.now + secs + over
        while (due := [t for t in self.timers if t.on and t.at <= end]):
            t = min(due, key=lambda t: t.at)
            self.now, t.at = t.at, t.at + FRAME
            if not self.busy[0] <= self.now < self.busy[1]:
                self.arrow.tick_(None)
                self.arrow.view.ripples = Rings(r for r in self.arrow.view.ripples if self.now - r[0] < overlay.RIPPLE_S)
        self.now = end

    def post(self, _tap, ev) -> None:
        left, top, *_ = self.arrow.window.box()
        kind, to = Q.CGEventGetType(ev), Q.CGEventGetLocation(ev)
        far = math.dist((to.x, to.y), self.arrow.pos), math.dist(self.arrow.pos, (left + overlay.TIP, top + overlay.TIP))
        if kind in DOWN and not self.busy[0] <= self.now < self.busy[1] + FRAME:
            self.presses.append(max(far))
        elif kind == Q.kCGEventLeftMouseDragged:
            self.drags.append(max(far))


STEPS = [  # name, what is done, presses, rings, when the Mac is too busy to move the arrow (seconds into it)
    ("a click", lambda: m.click(SHOT, 0.1, 0.1), 1, 1, None),
    ("a click where it stands", lambda: m.click(SHOT, 0.1, 0.1), 1, 1, None),
    ("a drag from where it stands", lambda: m.drag(SHOT, (0.1, 0.1), (0.5, 0.4), slow=True), 1, 1, None),
    ("a drawing right after that", lambda: m.dots(SHOT, PAW, "right", "ctrl"), 16, 0, None),
    ("a click right after the drawing", lambda: m.click(SHOT, 0.4, 0.2), 1, 1, None),
    ("text selected elsewhere", lambda: m.drag(SHOT, (0.1, 0.8), (0.3, 0.8)), 1, 1, None),
    ("a move, and a click before it is over", lambda: (m.move_mouse(SHOT, 0.7, 0.7), m.click(SHOT, 0.2, 0.3)), 1, 1, None),
    ("a drawing on a busy Mac", lambda: m.dots(SHOT, PAW), 16, 0, (0.4, 0.7)),
    ("a double-click right after that", lambda: m.click(SHOT, 0.9, 0.9, count=2), 2, 2, None)]
LONG = ("I found three flights, and the cheapest one leaves on Saturday at nine in the morning, with one stop, and comes back on "
        "the next Sunday late in the evening. The other two are listed in the note, with their prices, times and airlines.")
SAID = [  # name, what is told to the arrow before, where it stands, what it says, what the text mustn't lie on
    ("a job's name while a leg is drawn", [{"draw": [948, 637, 1021, 795]}], (948, 689), "Draw the hind leg from the side in Blender", (948, 637, 1021, 795)),
    ("the next one, beside all that was drawn", [{"draw": [855, 632, 1011, 713]}, {"draw": [796, 581, 857, 636]}], (799, 629),
     "Draw the front leg from the side in Blender", (796, 581, 1011, 713)),
    ("one that is too wide for the right side", [{"draw": [755, 545, 1060, 800]}], (803, 608), "End the drawing and show the whole model in Blender",
     (755, 545, 1060, 800)),
    ("long last words beside a note on the right", [{"off": [760, 44, 1440, 841]}], (248, 300), LONG, (760, 44, 1440, 841)),
    ("last words of an arrow that is at the screen's edge", [{"off": [640, 60, 1360, 880]}], (1412, 130), LONG[:111], (640, 60, 1360, 880)),
    ("a window that fills the screen", [{"off": [0, 33, 1470, 956]}], (20, 766), LONG, None)]


def said(line: str, ok: bool) -> int:
    print(f"  {'ok  ' if ok else 'BAD '} {line}")
    return not ok


def apart(a: tuple, b: tuple) -> bool:
    return a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3]


def main() -> int:
    m._need_ax, passed = lambda: None, itertools.count()
    m._counted = lambda _kind: next(passed)  # (each key gets through)
    os.environ.pop("SKYDIVE_POINTER", None)
    seen, rests = {name: [] for name, *_ in STEPS}, []
    for i in range(24):  # it begins at any moment of a frame
        desk = Desk(1000.0 + i / 24 * FRAME)
        for name, do, _presses, _rings, busy in STEPS:
            desk.presses, desk.drags, Rings.shown = [], [], 0
            desk.busy = (desk.now + busy[0], desk.now + busy[1]) if busy else (0.0, 0.0)
            do()
            seen[name].append((desk.presses, desk.drags, Rings.shown))
        desk.sleep(1.0)
        rests.append(desk.arrow.timer is None and not any(t.on for t in desk.timers))
    bad = 0
    for name, _do, presses, rings, busy in STEPS:
        off, along = max(max(p) for p, _, _ in seen[name]), max(max(d, default=0.0) for _, d, _ in seen[name])
        bad += said(f"{name}: at most {off:.1f} points from a press" + (f", {along:.0f} from what it drags" if along else ""),
                    off < 3 and along < 60 and all((busy or len(p) == presses) and r == rings for p, _, r in seen[name]))
    bad += said("then it rests, and its timer stops", all(rests))
    for name, before, at, text, off in SAID:
        desk = Desk(1000.0)
        desk.arrow.pos = at
        for msg in (*before, {"say": text}):
            desk.arrow.command(msg)
        box = desk.arrow.bubble.window.box()
        bad += said(f"{name}: its words stand at {box[0]:.0f}, {box[1]:.0f}",
                    (off is None or apart(box, off)) and box[0] >= 0 and box[1] >= 0 and box[2] <= W and box[3] <= H)
    bad += waits()
    if bad:
        print(f"{bad} wrong")
        return 1
    print("The arrow is where the hands are, and its words lie on nothing that matters.")
    return 0


def waits() -> int:
    """The hands are to be still, as the person has the app's menu open: the arrow waits with them, and shows no click."""
    told, m.time, m.HANDS = [], time, m.Hands()
    m.GOLD.send, Q.CGEventPost = told.append, lambda *_a: told.append("press")
    m.HANDS.hold("the menu", True)
    at_work = threading.Thread(target=lambda: m.click(SHOT, 0.3, 0.3), daemon=True)
    at_work.start()
    time.sleep(0.15)
    early = list(told)
    m.HANDS.hold("the menu", False)
    at_work.join(3)
    return said("while the hands are to be still, it stays where it is", not early and "press" in told)


if __name__ == "__main__":
    sys.exit(main())
