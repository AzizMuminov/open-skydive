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
  release only, and lets go of it after.

Events are made but never sent: the sending call is swapped for one that keeps them here, and
the check stops before anything if that swap didn't take. No decision model, nothing on the
screen, no gold arrow.

    .venv/bin/python tests/check_modifiers.py
"""
import os
import sys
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
    m._went = lambda *a, **k: 0.0  # no gold arrow
    if m.Quartz.CGEventPost is not keep or m.Quartz.CGEventPostToPid is not refuse:
        sys.exit("The swap of the sending call didn't take: stopped before sending anything.")


SHOT = SimpleNamespace(to_screen=lambda fx, fy: (fx * 1470, fy * 956), bounds=(0, 0, 1470, 956))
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


def main() -> int:
    swap()
    bad = 0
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
