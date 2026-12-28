"""Modifier keys around the agent's shortcuts, clicks and scrolls, without your screen.

A shortcut is posted as its key with the modifiers' flags on it, and macOS then kept those
modifiers held: Command stayed held for minutes after a Cmd+C, and every click after it was a
Cmd-click (Safari opened a link in a background tab, and a tab clicked didn't come to the
front). So:

- after a shortcut, each of its modifiers is let go, as a keyboard does, and the last event
  has none left (Cmd+C, Cmd+Shift+T, Ctrl+Option+Space);
- a key with no modifier (Return, typed letters) is posted as before, with nothing after it;
- a click, a triple-click, a drag, a scroll and a mouse move carry no modifier key even while
  macOS thinks Command, Shift, Control and Option are down (made up here), and keep the other
  flags (Caps Lock, for one);
- a Command-click, which adds a file to the ones selected, has Command on its press and
  release only, and lets go of it after;
- in an app that goes by the keys themselves (one that draws its windows by itself), a modifier
  goes down as a key of its own before the key or the drawing it is for, and is let go after;
- a key whose press gets lost on the way, in an app that listens to all keys, is pressed again
  (macOS counts what got through: it came up without ever going down). Not one that the other app
  has taken for itself, no shortcut of an ordinary app, and never more than once;
- so is a modifier key that is lost going down or up: a drawing with Control held never begins
  without it (its right clicks would open a menu and choose something there), and none stays down.

Events are made but never sent: the sending call is swapped for one that keeps them here, and
the check stops before anything if that swap didn't take. No decision model, nothing on the
screen, no gold arrow (check_arrow.py has that).

    .venv/bin/python tests/check_modifiers.py
"""
import os
import sys
import threading
import time
from collections import Counter
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mac_actions as m  # noqa: E402

Q = m.Quartz
SENT: list = []
CMD, SHIFT = Q.kCGEventFlagMaskCommand, Q.kCGEventFlagMaskShift
CTRL, OPT = Q.kCGEventFlagMaskControl, Q.kCGEventFlagMaskAlternate
CAPS = Q.kCGEventFlagMaskAlphaShift
MODS = CMD | SHIFT | CTRL | OPT | Q.kCGEventFlagMaskSecondaryFn
STUCK = CMD | SHIFT | CTRL | OPT | 0x08 | CAPS  # what macOS thinks is down (0x08: left Command)


def keep(tap, ev) -> None:
    SENT.append((Q.CGEventGetType(ev), Q.CGEventGetIntegerValueField(ev, Q.kCGKeyboardEventKeycode),
                 Q.CGEventGetFlags(ev)))


def refuse(*_a) -> None:
    raise RuntimeError("an event was about to go to an app")


def stuck(make):
    def made(*a):
        ev = make(*a)
        Q.CGEventSetFlags(ev, Q.CGEventGetFlags(ev) | STUCK)
        return ev
    return made


def swap() -> None:
    Q.CGEventPost, Q.CGEventPostToPid = keep, refuse
    Q.CGEventCreateMouseEvent = stuck(Q.CGEventCreateMouseEvent)
    Q.CGEventCreateScrollWheelEvent = stuck(Q.CGEventCreateScrollWheelEvent)
    Q.CGEventCreateKeyboardEvent = stuck(Q.CGEventCreateKeyboardEvent)  # keys must set their own flags
    m._need_ax = lambda: None
    m._went, m.GOLD.send = lambda *a, **k: 0.0, lambda msg: None  # no gold arrow
    if m.Quartz.CGEventPost is not keep or m.Quartz.CGEventPostToPid is not refuse:
        sys.exit("The swap of the sending call didn't take: stopped before sending anything.")


SHOT = SimpleNamespace(to_screen=lambda fx, fy: (fx * 1470, fy * 956), bounds=(0, 0, 1470, 956), drawn=())
FILES = m.Files([m.File("a", False, (0.5, 1.4), False, False, "a")], (0.2, 0.2, 0.8, 0.8))
FLAGS_CHANGED = Q.kCGEventFlagsChanged


CASES = [
    # name, what to do, check of the events sent (a reason when wrong)
    ("Cmd+C", lambda: m.press_keys("cmd+c"),
     lambda ev: None if [(c, f & MODS) for _, c, f in ev] == [(8, CMD), (8, CMD), (55, 0)]
     and ev[-1][0] == FLAGS_CHANGED else "not C down and up with Command, then Command let go"),
    ("Cmd+Shift+T", lambda: m.press_keys("cmd+shift+t"),
     lambda ev: None if [(c, f & MODS) for _, c, f in ev]
     == [(17, CMD | SHIFT), (17, CMD | SHIFT), (56, CMD), (55, 0)]
     else "not T, then Shift let go, then Command"),
    ("Ctrl+Option+Space", lambda: m.press_keys("ctrl+option+space"),
     lambda ev: None if [(c, f & MODS) for _, c, f in ev]
     == [(49, CTRL | OPT), (49, CTRL | OPT), (59, OPT), (58, 0)] else "not both let go"),
    ("Return", lambda: m.press_keys("return"),
     lambda ev: None if [(c, f & MODS) for _, c, f in ev] == [(36, 0), (36, 0)]
     else "something more than Return down and up"),
    ("typing", lambda: m.type_text("Hi"),
     lambda ev: None if len(ev) == 4 and not any(f & MODS for *_, f in ev)
     else "more than the letters, or with a modifier"),
]


def plain(ev) -> str | None:
    if not ev:
        return "nothing sent"
    if any(f & (MODS | 0x207F) for *_, f in ev):
        return "a modifier went with it"
    if not all(f & CAPS for *_, f in ev):
        return "Caps Lock was dropped"
    return None


CASES += [
    ("click", lambda: m.click(SHOT, 0.4, 0.1), plain),
    ("triple-click", lambda: m.click(SHOT, 0.4, 0.8, count=3), plain),
    ("right-click", lambda: m.click(SHOT, 0.5, 0.5, button="right"), plain),
    ("drag", lambda: m.drag(SHOT, (0.1, 0.8), (0.3, 0.8)), plain),
    ("scroll", lambda: m.scroll(SHOT, 0.5, 0.5, "down", 3), plain),
    ("mouse move", lambda: m.move_mouse(SHOT, 0.2, 0.2), plain),
    ("Command-click", lambda: m.click(SHOT, 0.4, 0.1, command=True),
     lambda ev: None if [(k, f & MODS) for k, _, f in ev]
     == [(Q.kCGEventMouseMoved, 0), (Q.kCGEventLeftMouseDown, CMD), (Q.kCGEventLeftMouseUp, CMD),
         (FLAGS_CHANGED, 0)] else "not Command on the press and the release alone"),
    ("scroll to a file", lambda: m.scroll_files(SHOT, FILES, FILES.files[0]), plain),
    ("keys and a number, for an app that goes by the keys", lambda: m.keys("ctrl+l g -1.5 return"),
     lambda ev: None if [(k, c, f & MODS) for k, c, f in ev]
     == [(FLAGS_CHANGED, 59, CTRL), (Q.kCGEventKeyDown, 37, CTRL), (Q.kCGEventKeyUp, 37, CTRL), (FLAGS_CHANGED, 59, 0),
         *((kind, code, 0) for code in (5, 27, 18, 47, 23, 36) for kind in (Q.kCGEventKeyDown, Q.kCGEventKeyUp))]
     else "not Control down, L, Control up, then G, -, 1, ., 5 and Return by their own keys"),
    ("a drawing with Control held", lambda: m.dots(SHOT, [(0.1, 0.1), (0.2, 0.1)], "right", "ctrl"),
     lambda ev: None if [(k, f & MODS) for k, _, f in ev]
     == [(Q.kCGEventMouseMoved, CTRL), (FLAGS_CHANGED, CTRL), (Q.kCGEventRightMouseDown, CTRL), (Q.kCGEventRightMouseUp, CTRL),
         (Q.kCGEventMouseMoved, CTRL), (Q.kCGEventRightMouseDown, CTRL), (Q.kCGEventRightMouseUp, CTRL), (FLAGS_CHANGED, 0)]
     else "not a right click at each point while Control is down"),
    ("a drawing without a key", lambda: m.dots(SHOT, [(0.1, 0.1), (0.2, 0.1)]), plain),
]


TYPED = "It's new \u2014 no clicking around, \"just\" say it at 7:30."
READ_BACK = [  # what stands in the field after it was typed; were letters lost on the way?
    ("all of it", TYPED, False),
    ("all of it, with the quotes and dashes of the app", "It\u2019s new - no clicking around, \u201cjust\u201d say it at 7:30.", False),
    ("a letter is missing, and the quotes are others", "It\u2019s new \u2014 no clicing around, \u201cjust\u201d say it at 7:30.", True),
    ("two pieces in the wrong order", "It's new \u2014 clicking no around, \"just\" say it at 7:30.", True),
    ("only the beginning: the field takes no more", "It's new \u2014 no clicking around, \"ju", False),
    ("something else: the field writes it in its own way", "January 2", False),
]


def apps() -> list[str]:
    """An app is found by its name without asking Spotlight, and one whose window shows needs no time to draw it."""
    ran, slept, wrong = [], [], []
    was = m.subprocess, m.time, m.frontmost_app, m.windows_behind
    m.subprocess = SimpleNamespace(run=lambda cmd, **_k: ran.append(cmd) or SimpleNamespace(returncode=0, stdout="", stderr=""))
    m.time = SimpleNamespace(time=lambda: 0.0, sleep=slept.append, monotonic=lambda: 0.0)
    m.frontmost_app = lambda: "Finder"
    try:
        for name, path in (("finder", "/System/Library/CoreServices/Finder.app"), ("TextEdit.app", "/System/Applications/TextEdit.app")):
            if m.exact_app(name) != path or ran:
                wrong.append(f"{name}: {m.exact_app(name)}, asked {ran}")
        if m.exact_app("No Such App 77") is not None or not ran or ran[0][0] != "mdfind":
            wrong.append("one that isn't in the usual folders is asked for")
        for shows in (["Safari", "Finder"], ["Safari"]):
            m.windows_behind = lambda pid, limit=8, s=shows: s
            m.open_app("Finder")
    finally:
        m.subprocess, m.time, m.frontmost_app, m.windows_behind = was
    if slept != [0.05, 0.4]:
        wrong.append(f"waited {slept}")
    return wrong


DOWN, UP = Q.kCGEventKeyDown, Q.kCGEventKeyUp
THROUGH = [  # name, what is pressed, what the app that listens keeps back (kind, how many of them came before), what goes down in front, presses sent
    ("a digit's press is lost", lambda: m.type_text("0.45", real=True), lambda k, n: (k, n) == (DOWN, 2), [29, 47, 21, 23], 5),
    ("a Return's press is lost", lambda: m.press_keys("return"), lambda k, n: (k, n) == (DOWN, 0), [36], 2),
    ("a drawing app's shortcut is lost", lambda: m.press_keys("alt+a", real=True), lambda k, n: (k, n) == (DOWN, 0), [0], 2),
    ("lost twice", lambda: m.press_keys("return"), lambda k, n: k == DOWN and n < 2, [], 2),
    ("another app takes the key", lambda: m.press_keys("return"), lambda k, n: k in (DOWN, UP), [], 1),
    ("another app completes a word with Tab", lambda: m.press_keys("tab"), lambda k, n: (k, n) == (DOWN, 0), [], 1),
    ("another app takes a shortcut's press", lambda: m.press_keys("cmd+c"), lambda k, n: k == DOWN, [], 1),
    ("the Mac takes a function key's press", lambda: m.press_keys("f11"), lambda k, n: k == DOWN, [], 1),
    ("nothing is lost", lambda: m.type_text("0.45", real=True), lambda k, n: False, [29, 47, 21, 23], 4)]


def through() -> int:
    """What gets to the app in front, with another app in between that listens to all keys."""
    bad = 0
    for name, do, keeps, want, presses in THROUGH:
        sent, counted, got = Counter(), Counter(), []

        def post(_tap, ev) -> None:
            kind = Q.CGEventGetType(ev)
            if not keeps(kind, sent[kind]):
                counted[kind] += 1
                if kind == DOWN:
                    got.append(Q.CGEventGetIntegerValueField(ev, Q.kCGKeyboardEventKeycode))
            sent[kind] += 1
        Q.CGEventPost, m._counted = post, lambda kind: counted[kind]
        do()
        ok = got == want and sent[DOWN] == presses
        bad += not ok
        print(f"  {'ok  ' if ok else 'BAD '} {name}" + ("" if ok else f": {got} went down, {sent[DOWN]} presses"))
    Q.CGEventPost = keep
    return bad


PAW = [(0.648, 0.688), (0.662, 0.666), (0.688, 0.678), (0.694, 0.706), (0.686, 0.734), (0.686, 0.756), (0.695, 0.776), (0.690, 0.802),
       (0.688, 0.832), (0.665, 0.832), (0.666, 0.819), (0.676, 0.808), (0.678, 0.785), (0.670, 0.767), (0.653, 0.746), (0.645, 0.721)]
HELD = [  # name, what is done, which events of the modifier keys are lost, how many of them are sent, clicks or keys that go down
    ("a drawing's Control goes down in vain", lambda: m.dots(SHOT, PAW, "right", "ctrl"), {0}, 3, 16),
    ("a drawing's Control comes up in vain", lambda: m.dots(SHOT, PAW, "right", "ctrl"), {1}, 3, 16),
    ("a drawing's Control gets through", lambda: m.dots(SHOT, PAW, "right", "ctrl"), set(), 2, 16),
    ("the Option of a drawing app's shortcut goes down in vain", lambda: m.press_keys("alt+a", real=True), {0}, 3, 1),
    ("Command stays down after a shortcut", lambda: m.press_keys("cmd+c"), {0}, 2, 1)]


def held() -> int:
    """The modifier keys as the app in front has them, with another app in between that loses some of what they do."""
    bad = 0
    for name, do, lost, times, presses in HELD:
        sent, counted, down, at = Counter(), Counter(), [False], []

        def post(_tap, ev) -> None:
            kind = Q.CGEventGetType(ev)
            if kind != FLAGS_CHANGED or sent[kind] not in lost:
                counted[kind] += 1
                if kind == FLAGS_CHANGED:
                    down[0] = bool(Q.CGEventGetFlags(ev) & MODS)
                elif kind in (DOWN, Q.kCGEventRightMouseDown):
                    at.append(down[0] or bool(Q.CGEventGetFlags(ev) & CMD))  # (an ordinary app goes by what the key says)
            sent[kind] += 1
        Q.CGEventPost, m._counted = post, lambda kind: counted[kind]
        do()
        ok = at == [True] * presses and not down[0] and sent[FLAGS_CHANGED] == times
        bad += not ok
        print(f"  {'ok  ' if ok else 'BAD '} {name}" + ("" if ok else f": down at {sum(at)} of {len(at)} presses, {'down' if down[0] else 'up'} at the end, sent {sent[FLAGS_CHANGED]} times"))
    Q.CGEventPost = keep
    return bad


def not_left_down() -> int:
    """The person opens the app's menu in the middle of a drawing with Control held. It goes on to its end, and Control is up
    before they get the keyboard."""
    down, sent = [False], Counter()

    def post(_tap, ev) -> None:
        kind = Q.CGEventGetType(ev)
        sent[kind] += 1
        if kind == FLAGS_CHANGED:
            down[0] = bool(Q.CGEventGetFlags(ev) & MODS)
    Q.CGEventPost, m._counted = post, lambda kind: sent[kind]
    drawing = threading.Thread(target=lambda: m.dots(SHOT, PAW, "right", "ctrl"), daemon=True)
    drawing.start()
    while sent[Q.kCGEventRightMouseDown] < 5:
        time.sleep(0.002)
    m.HANDS.hold("the menu", True)
    ok = not down[0] and sent[Q.kCGEventRightMouseDown] == len(PAW)
    m.HANDS.hold("the menu", False)
    drawing.join(3)
    Q.CGEventPost, m.HANDS = keep, m.Hands()  # (the next checks have a clock of their own)
    print(f"  {'ok  ' if ok else 'BAD '} the menu is opened in the middle of a drawing" + ("" if ok else f": {sent[Q.kCGEventRightMouseDown]} points, Control {'down' if down[0] else 'up'}"))
    return not ok


def main() -> int:
    swap()
    bad = through() + held() + not_left_down()
    m._counted = lambda kind: sum(k == kind for k, *_ in SENT)
    for why in apps():
        bad += 1
        print(f"  BAD  apps: {why}")
    for name, now, lost in READ_BACK:
        ok = m.lost_letters(TYPED, now) == lost
        bad += not ok
        print(f"  {'ok  ' if ok else 'BAD '} read back: {name}")
    for name, do, check in CASES:
        SENT.clear()
        do()
        why = check(list(SENT))
        bad += why is not None
        print(f"  {'ok  ' if why is None else 'BAD '} {name}: {len(SENT)} events"
              + (f" ({why})" if why else ""))
    if bad:
        print(f"{bad} wrong")
        return 1
    print("Shortcuts let go of their modifiers; clicks and scrolls carry none.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
