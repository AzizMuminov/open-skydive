"""Offline test run: each scenario starts on a rendered Mac screen (tests/screens/), its speech
goes through the real agent and the real Jev decision model, and a pretend Mac takes the
actions, so nothing moves on your screen. Each action is checked against the scenario's
expected steps the moment it happens, and the pretend screen changes as the scenario says.

    .venv/bin/python tests/run.py                  # every scenario
    .venv/bin/python tests/run.py web text-copy2   # groups or scenario ids (prefixes)
    .venv/bin/python tests/run.py --failed         # the ones that failed in the last run
    .venv/bin/python tests/run.py -j 8 --repeat 3  # 8 at a time, each one 3 times
    .venv/bin/python tests/run.py --check          # only check the scenarios themselves

Writes tests/out/<time>/report.txt and report.json, and for each scenario the agent's log
(screenshots with its marks, Jev's answers) in tests/out/<time>/<scenario>/.

Expansion and contraction are measured per scenario (report.json): `acts` actions taken,
`requests` Jev requests, `best` the fewest actions any accepted way needs (optional steps left
out, summed over the turns), `extra` = acts - best when it passed, `over_budget` = requests over
the scenario's max_req (None without one), and `fail_slot`: where a failure went wrong, the slot
of the first expected step it didn't do (window, thing, act, text, submit: its mark, else a
guess), "extra" for an action when nothing more was expected, "confirm" for waiting, or not, for
a spoken yes. The summary gives these per group (actions and requests averaged over the runs
that didn't hit an error) and, with --repeat, the scenarios that failed at least once.

App hotkeys are counted too: `keys` (report.json, each scenario's line, and per group in the
summary, averaged like actions) is how many key presses a scenario made outside UNIVERSAL_KEYS,
the keys that mean the same in every app (copy, cut, paste, undo, redo, select all; Return,
Escape, Tab, Space, Delete, the arrows, Page Up/Down, Home, End and the text moves; Spotlight,
the app used before, screenshots, Mission Control, the app's windows, show desktop, Force Quit,
lock screen, emoji). Menu commands, typing (a character key is typing), clicks and media keys
don't count. `hotkeys` lists them.

Window tabs (a browser's, Finder's, Terminal's) work as on the real Mac: a click on a tab shows
it, so do the next and previous tab keys and the Window menu's Show Next/Previous Tab, and
Command-1 to 9 in a browser or Terminal; in Finder Command-1 to 4 change the view (as icons,
list, columns, gallery: the screen <name>_list shows <name> as a list) and leave the tab alone.
A tab shows what it showed when it was left. A file dragged onto a Finder tab moves into that
tab's folder (the screen <that tab's screen>_<file> shows it there), and Finder's Undo puts back
what the last move or trash took away.
"""

from __future__ import annotations

import argparse
import builtins
import dataclasses
import io
import json
import os
import re
import shutil
import sys
import threading
import time
import traceback
import urllib.parse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]

import CoreText  # noqa: E402
import Foundation  # noqa: E402

import agent  # noqa: E402
import decide  # noqa: E402
import mac_actions as mac  # noqa: E402
from scenarios import (CASES, DIALOGS, FIELD, HELD_OUT, INSTALLED, RUNNING, SCREEN_INFO,  # noqa: E402
                       DRAWN_SELECTED, STATES, Case, Step, menu_list)
from screens import FILES  # noqa: E402

FILE_NAMES = {fid: name for files in FILES.values() for name, _, fid in files}
from steplog import StepLog  # noqa: E402

SCREENS = os.path.join(HERE, "screens")
OUT = os.path.join(HERE, "out")
PAD = 0.004       # a click this close outside a thing's edge still counts
WEB_TOP = 0.15    # Chrome hides web pages from Accessibility: drop its elements below the toolbar
KEEP = 3          # test runs kept in tests/out
APP_SCREEN = {"Notes": "notes", "Safari": "safari_wiki", "Google Chrome": "chrome_wiki",
              "Calculator": "calc", "TextEdit": "textedit", "Mail": "mail",
              "System Settings": "settings", "Finder": "finder"}
MOD_ORDER = ["ctrl", "alt", "shift", "cmd"]
KEY_ALIAS = {"command": "cmd", "control": "ctrl", "option": "alt", "opt": "alt",
             "enter": "return", "esc": "escape", "backspace": "delete"}
TEXT_ROLES = {"text field", "search field", "text area"}
SELECTED = (0.70, 0.84, 1.0)  # macOS text selection blue, multiplied over the picture
DEFAULT_BROWSER = "Safari"    # the test Mac's default browser: web pages open there from other apps
BROWSER_ALIAS = {"chrome": "Google Chrome", "edge": "Microsoft Edge", "brave": "Brave Browser"}
NEXT_TAB, PREV_TAB = "ctrl+tab", "ctrl+shift+tab"
TAB_STEP = {NEXT_TAB: 1, "shift+cmd+]": 1, PREV_TAB: -1, "shift+cmd+[": -1}  # next, previous tab
CHROME_STEP = {"alt+cmd+right": 1, "alt+cmd+left": -1}
TAB_APPS = set(mac.BROWSERS) | {"Finder", "Terminal"}  # apps with window tabs
NUMBERED_TABS = set(mac.BROWSERS) | {"Terminal"}  # Command-1 to 9 pick a tab (Finder: the view)
VIEWS = {"cmd+1": "icons", "cmd+2": "list", "cmd+3": "columns", "cmd+4": "gallery"}  # Finder
SLOTS = ("window", "thing", "act", "text", "submit")
FAIL_SLOTS = SLOTS + ("extra", "confirm")  # the order failures are listed in
Quartz = mac.Quartz


def pixel(img, W: int, H: int, fx: float, fy: float) -> tuple:
    """The colour of one point of a picture, as (r, g, b) from 0 to 1."""
    buf = bytearray(4)
    ctx = Quartz.CGBitmapContextCreate(buf, 1, 1, 8, 4, Quartz.CGColorSpaceCreateDeviceRGB(),
                                       Quartz.kCGImageAlphaPremultipliedLast)
    Quartz.CGContextDrawImage(ctx, Quartz.CGRectMake(-fx * W, -(1 - fy) * H, W, H), img)
    return tuple(v / 255 for v in buf[:3])


def write_in(ctx, W: int, H: int, box, text: str, center: bool, background: tuple,
             color: tuple = (0.11, 0.11, 0.12)) -> None:
    """Fill a field with its own colour and write `text` in it, as if typed."""
    l, t, r, b = box
    h = (b - t) * H
    inset = 0.12 * h
    left = l * W - (0 if center else 0.003 * W)  # old text can start right at the edge
    Quartz.CGContextSetBlendMode(ctx, Quartz.kCGBlendModeNormal)
    Quartz.CGContextSetRGBFillColor(ctx, *background, 1.0)
    Quartz.CGContextFillRect(ctx, Quartz.CGRectMake(left + inset, (1 - b) * H + inset,
                                                    r * W - left - 2 * inset, h - 2 * inset))
    size = min(0.62 * h, max(0.42 * h, 26.0 * W / 2880))  # at least 13 pt, as macOS writes
    font = CoreText.CTFontCreateWithName("Helvetica", size, None)
    attrs = {CoreText.kCTFontAttributeName: font,
             CoreText.kCTForegroundColorAttributeName: Quartz.CGColorCreateGenericRGB(*color, 1)}
    line = CoreText.CTLineCreateWithAttributedString(
        Foundation.NSAttributedString.alloc().initWithString_attributes_(text, attrs))
    width = CoreText.CTLineGetTypographicBounds(line, None, None, None)[0]
    x = (l + r) / 2 * W - width / 2 if center else l * W + 0.2 * h
    Quartz.CGContextSetTextPosition(ctx, x, (1 - b) * H + 0.5 * h - 0.32 * size)
    CoreText.CTLineDraw(line, ctx)


def result_titles(query: str) -> list[str]:
    """Titles for the made-up results of any search."""
    q = query[:1].upper() + query[1:]
    return [f"{q} – Guide and tips", f"{q}: questions and answers", f"Results for {query}"]


def paint(base: mac.Shot, marks: list) -> mac.Shot:
    """The screenshot with selections highlighted ("select"), moved files gone ("erase") and
    text typed into fields ("text:..." left-aligned, "center:..." centred)."""
    W, H = base.full_size()
    ctx = Quartz.CGBitmapContextCreate(None, W, H, 8, 0, Quartz.CGColorSpaceCreateDeviceRGB(),
                                       Quartz.kCGImageAlphaPremultipliedLast)
    Quartz.CGContextDrawImage(ctx, Quartz.CGRectMake(0, 0, W, H), base.full)
    for (l, t, r, b), kind in marks:
        rect = Quartz.CGRectMake(l * W, (1 - b) * H, (r - l) * W, (b - t) * H)  # CG: origin bottom-left
        if kind.startswith(("text:", "center:", "link:")):
            how, text = kind.split(":", 1)
            write_in(ctx, W, H, (l, t, r, b), text, how == "center",
                     pixel(base.full, W, H, r - 0.03 * (r - l), (t + b) / 2),
                     (0.10, 0.05, 0.67) if how == "link" else (0.11, 0.11, 0.12))
            continue
        if kind == "select":
            Quartz.CGContextSetBlendMode(ctx, Quartz.kCGBlendModeMultiply)
            Quartz.CGContextSetRGBFillColor(ctx, *SELECTED, 1.0)
        else:
            Quartz.CGContextSetBlendMode(ctx, Quartz.kCGBlendModeNormal)
            Quartz.CGContextSetRGBFillColor(ctx, 1.0, 1.0, 1.0, 1.0)
        Quartz.CGContextFillRect(ctx, rect)
    img = Quartz.CGBitmapContextCreateImage(ctx)
    b64, w, h = mac._jpeg(img, max(base.width, base.height))
    return dataclasses.replace(base, full=img, jpeg_b64=b64, width=w, height=h)


class Mismatch(BaseException):
    """An action the scenario doesn't allow. BaseException, so the agent can't catch it.
    `slot`: the slot of the expected step it didn't match ("extra": nothing more was expected)."""

    def __init__(self, message: str, slot: str = "extra"):
        super().__init__(message)
        self.slot = slot


class ScenarioError(BaseException):
    """A mistake in the scenario itself, such as a step naming something not on the screen."""


# ---------------------------------------------------------------- comparing

def norm_keys(combo: str) -> str:
    *mods, key = [KEY_ALIAS.get(p, p) for p in combo.lower().split("+")]
    return "+".join(sorted(set(mods), key=lambda m: MOD_ORDER.index(m) if m in MOD_ORDER else 9)
                    + [key])


# Keys that mean the same in every app, so they may stay keys: editing; plain keys and text moves
# (fn+ the same physical keys on a laptop); system-wide keys with nothing on screen to click.
# Every other key combination is an app hotkey: a mouse action on what is on screen, or the app's
# own menu command, does the same in a way that is right for that app.
UNIVERSAL_KEYS = {norm_keys(k) for k in """
    cmd+c cmd+x cmd+v cmd+z shift+cmd+z cmd+a
    return escape tab shift+tab space delete forwarddelete fn+delete up down left right
    pageup pagedown home end fn+up fn+down fn+left fn+right
    cmd+up cmd+down cmd+left cmd+right alt+left alt+right alt+delete
    shift+up shift+down shift+left shift+right
    shift+cmd+up shift+cmd+down shift+cmd+left shift+cmd+right shift+alt+left shift+alt+right
    cmd+space cmd+tab shift+cmd+3 shift+cmd+4 shift+cmd+5 ctrl+up ctrl+down f11
    alt+cmd+escape ctrl+cmd+q ctrl+cmd+space""".split()}


def app_hotkey(combo: str) -> bool:
    """A key press that is an app hotkey: not a universal key, and not a character typed (a
    letter, digit or sign with no modifier but Shift)."""
    keys = norm_keys(combo)
    *mods, key = keys.split("+")
    return keys not in UNIVERSAL_KEYS and not (len(key) == 1 and set(mods) <= {"shift"})


def tab_keys(app: str) -> set:
    """The keys that show another tab in `app`."""
    if app not in TAB_APPS:
        return set()
    keys = set(TAB_STEP) | (set(CHROME_STEP) if app == "Google Chrome" else set())
    return keys | ({f"cmd+{n}" for n in range(1, 10)} if app in NUMBERED_TABS else set())


def norm_text(s: str) -> str:
    s = s.lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"\s+", " ", s).strip(" \"'.,!?;:")
    return s if re.search(r"[a-z]", s) else s.replace(" ", "")  # sums: spaces don't matter


def norm_app(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def norm_menu(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("…", "...").lower()).strip()


def search_query(url: str) -> str | None:
    u = urllib.parse.urlsplit(url)
    if u.netloc.endswith("google.com") and u.path == "/search":
        return norm_text(" ".join(urllib.parse.parse_qs(u.query).get("q", [""])))
    return None


def inside(box, p, pad: float = PAD) -> bool:
    return p is not None and box[0] - pad <= p[0] <= box[2] + pad and box[1] - pad <= p[1] <= box[3] + pad


def browser_name(name: str) -> str:
    """A browser's full name: "chrome" -> "Google Chrome", "safari" -> "Safari"."""
    n = norm_app(name)
    full = next((b for b in sorted(mac.BROWSERS) if norm_app(b) == n), None)
    return full or BROWSER_ALIAS.get(n, name.strip())


def in_browser(step: Step, a: "Action") -> bool:
    """A url or search step that names a browser takes only a page opened in that browser."""
    want = getattr(step, "browser", None)
    return not want or norm_app(browser_name(want)) == norm_app(a.via)


@dataclasses.dataclass
class Action:
    kind: str            # app url folder click double right triple drag type keys menu sys scroll
    name: str = ""       # app, url, folder, text, keys, menu path, media key or direction
    point: tuple | None = None
    end: tuple | None = None
    times: int = 1
    keys: str = ""       # a menu command's shortcut
    hit: str = ""        # what is under the point (for the report)
    browser: str = ""    # url: the browser the agent asked for ("": none)
    via: str = ""        # url: the browser it opened in (asked, else the one in front, else Safari)

    def __repr__(self) -> str:
        bits = [repr(self.name)] if self.name else []
        if self.via:
            bits.append(f"in {self.via}")
        if self.point:
            bits.append(f"at {self.hit or '(%.3f, %.3f)' % self.point}")
        if self.end:
            bits.append(f"to {self.end[2] if len(self.end) > 2 else '(%.3f, %.3f)' % self.end[:2]}")
        if self.times > 1:
            bits.append(f"x{self.times}")
        return f"{self.kind}({' '.join(bits)})"


def expand(steps: list) -> list[list[tuple[Step, str | None]]]:
    """Every sequence of steps the scenario accepts: (step, screen after it). The steps of an
    Any(...) marked with a slot get its mark unless they have their own."""
    seqs: list[list] = [[]]
    for s in steps:
        if s.kind == "any":
            mark = getattr(s, "slot", None)
            options = []
            for alt in s.alts:
                for sub in expand(alt):
                    if mark:
                        sub = [(x if getattr(x, "slot", None) else dataclasses.replace(x, slot=mark), to)
                               for x, to in sub]
                    if sub and s.to:
                        sub = sub[:-1] + [(sub[-1][0], s.to)]
                    options.append(sub)
        else:
            options = [[(s, s.to)]]
        if s.optional:
            options = options + [[]]
        seqs = [a + b for a in seqs for b in options]
    return seqs


def fewest(steps: list) -> int:
    """The fewest actions any accepted way of doing a turn's steps takes."""
    return min(len(seq) for seq in expand(steps))


def step_keys(step: Step, app: str) -> str:
    """The keys a keys step presses, or a menu step's shortcut in `app` ("" if none)."""
    if step.kind == "keys":
        return norm_keys(step.a)
    if step.kind == "menu":
        return next((norm_keys(k) for p, k in menu_list(app) if k and norm_menu(p) == norm_menu(step.a)), "")
    return ""


def slot_at(seq: list, i: int, app: str) -> str:
    """The slot step i of an accepted sequence serves: its mark, else a guess. `app` is the app
    in front when it is due."""
    step = seq[i][0]
    if getattr(step, "slot", None):
        return step.slot
    before = seq[i - 1][0] if i > 0 else None
    after = seq[i + 1][0] if i + 1 < len(seq) else None
    keys = step_keys(step, app)
    if step.kind == "app" or (step.kind == "click" and str(step.a).startswith("tab-")) \
            or keys in tab_keys(app):
        return "window"  # getting to the app or tab
    if step.kind in ("click", "double", "select") \
            or (keys in ("cmd+l", "cmd+f") and after is not None and after.kind == "type"):
        return "thing"   # picking the item, text or field
    if step.kind == "type":
        return "text"
    if keys == "return" and before is not None and before.kind == "type":
        return "submit"
    return "act"


class Expect:
    """The steps one turn may take, matched one action at a time."""

    def __init__(self, steps: list):
        self.cands = expand(steps)
        self.n = 0

    def take(self, a: Action, fake: "FakeMac") -> tuple[Step, str | None]:
        i = self.n
        ok = [c for c in self.cands if len(c) > i and matches(c[i][0], a, fake)]
        if not ok:
            wanted = list(dict.fromkeys(repr(c[i][0]) for c in self.cands if len(c) > i))
            raise Mismatch(f"did {a}; expected " + (" or ".join(wanted) if wanted else "nothing more"),
                           self.slot(fake))
        self.cands = ok
        self.n += 1
        return ok[0][i]

    def complete(self) -> bool:
        return any(len(c) == self.n for c in self.cands)

    def missing(self) -> list[str]:
        return list(dict.fromkeys(repr(c[self.n][0]) for c in self.cands if len(c) > self.n))

    def slot(self, fake: "FakeMac") -> str:
        """The slot of the first expected step not done yet (of the first way still open, as
        written); "extra" if nothing more was expected."""
        left = [c for c in self.cands if len(c) > self.n]
        return slot_at(left[0], self.n, fake.app) if left else "extra"


def matches(step: Step, a: Action, fake: "FakeMac") -> bool:
    k = step.kind
    if k == "app":
        return a.kind == "app" and norm_app(a.name) == norm_app(step.a)
    if k == "url":
        return (a.kind == "url" and search_query(a.name) is None and step.a.lower() in a.name.lower()
                and in_browser(step, a))
    if k == "search":
        return a.kind == "url" and search_query(a.name) == norm_text(step.a) and in_browser(step, a)
    if k == "folder":
        return a.kind == "folder" and a.name == step.a
    if k in ("click", "double", "right"):
        return a.kind == k and inside(fake.box(step.a), a.point)
    if k == "drag":
        return a.kind == "drag" and inside(fake.box(step.a), a.point) and inside(fake.box(step.b), a.end)
    if k == "move":
        return a.kind == "move" and inside(fake.box(step.a), a.point)
    if k == "nudge":  # a short move that way from where the gold pointer was
        dx, dy = a.point[0] - fake.mouse[0], a.point[1] - fake.mouse[1]
        along, across = {"left": (-dx, dy), "right": (dx, dy), "up": (-dy, dx), "down": (dy, dx)}[step.a]
        return a.kind == "move" and 0.005 < along < 0.25 and abs(across) < 0.005
    if k == "select":
        return selects(step, a, fake)
    if k == "type":
        return a.kind == "type" and norm_text(a.name) == norm_text(step.a)
    if k == "keys":
        want = norm_keys(step.a)
        return (a.kind == "keys" and a.name == want) or (a.kind == "menu" and a.keys == want)
    if k == "menu":
        if a.kind == "menu":
            return norm_menu(a.name) == norm_menu(step.a)
        return a.kind == "keys" and a.name == fake.menu_keys(step.a)
    if k == "sys":
        return a.kind == "sys" and a.name == step.a and (a.times == step.b if step.b > 1 else a.times <= 2)
    if k == "scroll":
        return a.kind == "scroll" and a.name == step.a and (step.b is None or inside(fake.box(step.b), a.point))
    return False


def selects(step: Step, a: Action, fake: "FakeMac") -> bool:
    """A drag from the first character of `first` to the last of `last` (a triple-click in a
    one-paragraph selection also counts)."""
    first, last = fake.box(step.a), fake.box(step.b or step.a)
    if a.kind == "triple":
        return step.b in (None, step.a) and inside(first, a.point)
    if a.kind != "drag":
        return False
    p, q = sorted([a.point, a.end[:2]], key=lambda x: (round(x[1], 3), x[0]))
    l0, l1 = (fake.lines_in(first) or [None])[0], (fake.lines_in(last) or [None])[-1]
    if l0 is None or l1 is None:
        return inside(first, p) and inside(last, q)
    return (abs(p[1] - l0.center[1]) <= 0.75 * (l0.bottom - l0.top) and first[0] - 0.03 <= p[0] <= l0.left + 0.006
            and abs(q[1] - l1.center[1]) <= 0.75 * (l1.bottom - l1.top) and l1.right - 0.006 <= q[0] <= last[2] + 0.03)


# ---------------------------------------------------------------- the pretend Mac

@dataclasses.dataclass
class Screen:
    name: str
    shot: mac.Shot
    lines: list           # text read from the picture (macOS text recognition, as for real)
    elements: list        # what Accessibility shows (mac.Element)
    boxes: dict           # id or "role:label" -> (left, top, right, bottom), every marked thing
    tabs: tuple = ()      # a browser's tabs (tab-* ids), left to right
    front: str | None = None  # the tab in front


def load_screen(name: str) -> Screen:
    shot = mac.load_shot(os.path.join(SCREENS, name + ".png"))
    lines = mac.read_text(shot.full)
    with open(os.path.join(SCREENS, name + ".json")) as f:
        data = json.load(f)["elements"]
    tabs = sorted((e for e in data if str(e.get("id") or "").startswith("tab-")), key=lambda e: e["box"][0])
    front = next((e["id"] for e in tabs if e.get("state") == "in front"), None)
    elements, boxes = [], {}
    for e in data:
        box = tuple(max(0.0, min(1.0, v)) for v in e["box"])
        if e.get("id"):
            boxes[e["id"]] = box
        if not e.get("role"):
            continue  # marked only to check clicks against
        boxes.setdefault(f"{e['role']}:{e['label']}", box)
        if name.startswith("chrome") and box[1] > WEB_TOP:
            continue
        if box[2] - box[0] > 0.001 and box[3] - box[1] > 0.001:
            elements.append(mac.Element(e["role"], e["label"] or "", *box,
                                        state=e.get("state") or STATES.get(e.get("id") or "", "")))
    return Screen(name, shot, lines, elements, boxes, tuple(e["id"] for e in tabs), front)


class FakeMac:
    """Stands in for mac_actions: same functions, but actions are checked, not done."""

    def __init__(self, screens: dict[str, Screen], case: Case):
        self.screens = screens
        self.mouse = (0.5, 0.5)  # the agent's gold pointer, as fractions of the screen
        self.tab_pages: dict = {}  # (app, its tabs, tab in front) -> the screen it last showed
        self.tab_marks: dict = {}  # (app, its tabs, tab) -> (screen, marks, labels) when it was left
        self.undo: list = []       # Finder: what the screen was before each move or trash
        self.screen = ""
        self.go(case.screen)
        self.app = case.app or self.app
        self.focus = case.focus or self.focus
        self.actions: list[Action] = []
        self.expect: Expect | None = None
        self.lock = threading.Lock()

    def go(self, screen: str) -> None:
        old, new = self.screens.get(self.screen), self.screens.get(screen)
        if old and old.front:  # back on that tab later, it shows this page again
            self.tab_pages[(SCREEN_INFO[old.name][0], old.tabs, old.front)] = old.name
        switch = bool(old and new and old.front and new.front and old.tabs == new.tabs
                      and old.front != new.front and SCREEN_INFO[old.name][0] == SCREEN_INFO[screen][0])
        if switch:  # another tab of the same window: this one keeps what it shows
            self.tab_marks[(SCREEN_INFO[old.name][0], old.tabs, old.front)] = (old.name, self.marks, self.labels)
        self.screen = screen
        self.app, self.focus = SCREEN_INFO[screen]
        self.marks: list = []     # (box, "select" | "erase") painted on this screen
        self.painted: dict = {}   # id(picture) -> (picture, text lines on it)
        self.labels: dict = {}    # box -> the label of an element written in by the test
        saved = self.tab_marks.get((self.app, new.tabs, new.front)) if switch else None
        if saved and saved[0] == screen:  # the tab as it was left
            self.marks, self.labels = list(saved[1]), dict(saved[2])

    def box(self, target: str) -> tuple:
        boxes = self.screens[self.screen].boxes
        if target not in boxes:
            raise ScenarioError(f"{target!r} is not on the {self.screen} screen")
        return boxes[target]

    def lines_in(self, box) -> list:
        return sorted((t for t in self.screens[self.screen].lines if inside(box, t.center, 0)),
                      key=lambda t: (t.top, t.left))

    def menu_keys(self, path: str) -> str:
        want = norm_menu(path)
        return next((norm_keys(k) for p, k in menu_list(self.app) if norm_menu(p) == want and k), "")

    def _hit(self, p) -> str:
        s = self.screens[self.screen]
        under = [(n, b) for n, b in s.boxes.items() if inside(b, p, 0)]
        if not under:
            return "(%.3f, %.3f)" % p
        n, b = min(under, key=lambda x: (x[1][2] - x[1][0]) * (x[1][3] - x[1][1]))
        return n

    def _act(self, a: Action) -> None:
        with self.lock:
            if a.point:
                a.hit = self._hit(a.point)
            if a.end:
                a.end = (*a.end, self._hit(a.end))
            self.actions.append(a)
            if self.expect is None:
                raise Mismatch(f"did {a} with nothing expected")
            step, to = self.expect.take(a, self)
            if a.point:
                self.mouse = tuple(a.end[:2]) if a.end else tuple(a.point)
            self._after(step, to, a)

    def _after(self, step: Step, to: str | None, a: Action) -> None:
        """Change the pretend screen, app and keyboard focus the way the real Mac would."""
        moved = bool(to)
        if to:
            self.go(to)
        elif a.kind == "app":
            if a.name in APP_SCREEN:
                self.go(APP_SCREEN[a.name])
            else:
                self.app, self.focus = a.name, "unknown"
        elif a.kind == "url" and search_query(a.name):  # a search: its results, loaded
            query = search_query(a.name)
            page = "chrome_search" if a.via == "Google Chrome" else "safari_search"
            self.go(page)
            self.app = a.via  # the browser it opened in is in front
            B = self.screens[page].boxes
            self.marks += [(B["address"], "center:" + query), (B["g-search"], "text:" + query),
                           (B["tab-flavour"], "center:" + f"{query} - Google Search")]
            for rid, title in zip(("r1", "r2", "r3"), result_titles(query)):
                self.marks.append((B[rid], "link:" + title))
                self.labels[B[rid]] = title
        elif a.kind == "url":  # another page: shown loading, with its address
            blank = "chrome_blank" if a.via == "Google Chrome" else "safari_blank"
            self.go(blank)
            self.app = a.via
            host = re.sub(r"^(https?://)?(www\.)?", "", a.name).split("/")[0]
            self.marks.append((self.screens[blank].boxes["address"], "center:" + host))
        elif a.kind == "click":
            page = self._tab_page(self._tab_at(a.point)) or self._view_page(a)
            under = [e for e in self.screens[self.screen].elements if inside((e.left, e.top, e.right, e.bottom), a.point, 0)]
            if page:  # a tab: that tab in front; a view button: the folder in that view
                self.go(page)
                moved = True
            elif under:
                e = min(under, key=lambda e: (e.right - e.left) * (e.bottom - e.top))
                if e.role in TEXT_ROLES:
                    self.focus = FIELD.format(e.label or e.role)
        elif a.kind in ("keys", "menu"):
            keys = a.name if a.kind == "keys" else a.keys
            page = self._tab_page(self._tab_for(keys)) or self._view_page(a)
            if page:  # another tab (next, previous, Command-number); in Finder, another view
                self.go(page)
                moved = True
            elif self.app == "Finder" and keys == "cmd+z" and self.undo:  # Undo: the last move or trash
                self._undo()
                moved = True
            elif keys == "cmd+l" and self.app in mac.BROWSERS:
                self.focus = FIELD.format("Address and Search")
            elif keys == "cmd+f":
                self.focus = FIELD.format("Find")
            elif self.app == "Finder" and (keys == "return" or a.name == "File > Rename"):
                self.focus = FIELD.format("file name")
        if step.focus:
            self.focus = step.focus
        if not moved:
            self._show(a)

    def _tab_at(self, p) -> str | None:
        """The window tab at a point on the screen (a browser's, Finder's, Terminal's)."""
        s = self.screens[self.screen]
        if p is None or self.app not in TAB_APPS:
            return None
        return next((t for t in s.tabs if inside(s.boxes[t], p, 0)), None)

    def _tab_for(self, keys: str) -> str | None:
        """The tab keys go to in the app in front: Command-n the n-th from the left where
        Command-number picks tabs (in a browser Command-9 the last), the next and previous tab
        keys the next and previous one, round the end."""
        s = self.screens[self.screen]
        if not s.tabs or keys not in tab_keys(self.app):
            return None
        m = re.fullmatch(r"cmd\+([1-9])", keys)
        if m:
            n = int(m.group(1))
            if n == 9 and self.app in mac.BROWSERS:
                return s.tabs[-1]
            return s.tabs[n - 1] if n <= len(s.tabs) else None
        step = {**TAB_STEP, **CHROME_STEP}[keys]
        return s.tabs[(s.tabs.index(s.front) + step) % len(s.tabs)] if s.front in s.tabs else None

    def _view_page(self, a: Action) -> str | None:
        """Finder: the screen showing this folder in the view asked for (Command-1 to 4, the View
        menu's as Icons/List/Columns/Gallery, the toolbar's view buttons): <screen>_list shows
        <screen> as a list. None: no screen shows it, or it shows already."""
        if self.app != "Finder":
            return None
        boxes = self.screens[self.screen].boxes
        if a.kind == "click":
            view = next((v for v in ("icons", "list") if f"view-{v}" in boxes and inside(boxes[f"view-{v}"], a.point, 0)), None)
        else:
            m = re.fullmatch(r"view > as (icons|list|columns|gallery)", norm_menu(a.name)) if a.kind == "menu" else None
            view = m.group(1) if m else VIEWS.get(a.name if a.kind == "keys" else a.keys)
        if not view:
            return None
        base = re.sub(r"_(list|columns|gallery)$", "", self.screen)
        page = base if view == "icons" else f"{base}_{view}"
        return page if page in self.screens and page != self.screen else None

    def _move_in(self, fid: str, tab: str) -> None:
        """A file dragged onto a Finder tab is in that tab's folder now: back where it was if it
        came from there, else the screen <that tab's screen>_<file> shows it there."""
        s = self.screens[self.screen]
        key = (self.app, s.tabs, tab)
        saved = self.tab_marks.get(key)
        if saved:
            box = self.screens[saved[0]].boxes.get(fid)
            if box is not None and (box, "erase") in saved[1]:
                self.tab_marks[key] = (saved[0], [m for m in saved[1] if m != (box, "erase")], saved[2])
                return
        page = self._tab_page(tab)
        if page and f"{page}_{fid[2:]}" in self.screens:
            self.tab_pages[key] = f"{page}_{fid[2:]}"
            self.tab_marks.pop(key, None)

    def _keep(self) -> None:
        """Finder, before a move or trash: what Undo goes back to."""
        self.undo.append((self.screen, list(self.marks), dict(self.tab_pages),
                          {k: (v[0], list(v[1]), dict(v[2])) for k, v in self.tab_marks.items()}))

    def _undo(self) -> None:
        """Finder's Undo: the last move or trash undone, also when it was done in another tab
        of this window (that tab shows the file again, this one what it showed before)."""
        screen, marks, tab_pages, tab_marks = self.undo.pop()
        s, here = self.screens[screen], self.screens[self.screen]
        if screen != self.screen and s.front and here.front and s.tabs == here.tabs:
            page = (tab_pages.get((self.app, here.tabs, here.front)) or self._usual_page(here.front)
                    if here.front != s.front else screen)
            if page and page != self.screen:
                self.go(page)
            self.tab_pages, self.tab_marks = tab_pages, tab_marks
            if here.front != s.front:
                self.tab_marks[(self.app, s.tabs, s.front)] = (screen, marks, {})
                self.tab_pages[(self.app, s.tabs, s.front)] = screen
            else:
                self.marks = marks
            return
        self.tab_pages, self.tab_marks = tab_pages, tab_marks
        if screen == self.screen:
            self.marks = marks

    def _tab_page(self, tab: str | None) -> str | None:
        """The screen that shows `tab` in front, with the same tabs open as now: the page it
        last showed here, else the app's usual screen for it. None: no screen shows it, or it
        is in front already."""
        s = self.screens[self.screen]
        if not tab or tab == s.front:
            return None
        return self.tab_pages.get((SCREEN_INFO[self.screen][0], s.tabs, tab)) or self._usual_page(tab)

    def _usual_page(self, tab: str) -> str | None:
        """The app's usual screen for `tab` in front, with the same tabs open as now."""
        s, app = self.screens[self.screen], SCREEN_INFO[self.screen][0]
        names = [n for n, x in self.screens.items()
                 if SCREEN_INFO.get(n, ("",))[0] == app and x.tabs == s.tabs and x.front == tab]
        return min(names, key=lambda n: (n != APP_SCREEN.get(app), len(n), n)) if names else None

    def _show(self, a: Action) -> None:
        """What the real screen would now show: selected text or files, files moved away."""
        boxes = self.screens[self.screen].boxes
        files = {k: b for k, b in boxes.items() if k.startswith("f-") and b not in self._gone()}

        def file_at(p):
            return next((k for k, b in files.items() if inside(b, p, 0)), None)

        def select(new):
            self.marks = [m for m in self.marks if m[1] != "select"] + [(b, "select") for b in new]

        if a.kind == "drag" and self.app == "Finder" and file_at(a.point):
            fid, tab = file_at(a.point), self._tab_at(a.end[:2])
            if tab != self.screens[self.screen].front or not tab:  # (onto its own tab: it stays)
                self._keep()
                self.marks.append((files[fid], "erase"))  # moved into the folder
                if tab:
                    self._move_in(fid, tab)
        elif a.kind == "drag":
            p, q = sorted([a.point, a.end[:2]], key=lambda x: (x[1], x[0]))
            lo, hi = min(p[0], q[0]) - 0.01, max(p[0], q[0]) + 0.01
            rows = [t for t in self._lines() if t.bottom >= p[1] - 0.002 and t.top <= q[1] + 0.002
                    and t.right >= lo and t.left <= hi]
            new = []
            for i, t in enumerate(rows):
                left = max(t.left, p[0]) if i == 0 else t.left
                right = min(t.right, q[0]) if i == len(rows) - 1 else t.right
                if right > left:
                    new.append((left, t.top, right, t.bottom))
            select(new)
        elif a.kind == "triple":
            select([(t.left, t.top, t.right, t.bottom) for t in self._lines() if inside((t.left, t.top, t.right, t.bottom), a.point, 0.003)][:1])
        elif a.kind == "click" and self.app == "Finder" and file_at(a.point):
            select([files[file_at(a.point)]])
        elif "address" in boxes and self.app in mac.BROWSERS and (
                (a.kind == "keys" and a.name == "cmd+l")
                or (a.kind == "click" and inside(boxes["address"], a.point, 0))):
            select([boxes["address"]])  # the browser selects the whole address
        elif self.app == "Finder" and ((a.kind == "keys" and a.name == "cmd+delete") or (
                a.kind == "menu" and a.name.endswith("Move to Trash"))):  # selected files go
            sel = [b for b, kind in self.marks if kind == "select"] or [
                boxes[i] for i in DRAWN_SELECTED.get(self.screen, []) if i in boxes]
            self._keep()
            self.marks += [(b, "erase") for b in sel if b in files.values()]
        elif a.kind == "type" and self._field_box():
            self.marks.append((self._field_box(), "text:" + a.name))
        elif a.kind == "type" and self._area_line():  # a document: a new line of text
            self.marks.append((self._area_line(), "text:" + a.name))
        elif a.kind == "keys" and a.name == "cmd+a":
            if self.app == "Finder":
                select(list(files.values()))
            else:
                areas = [(e.left, e.top, e.right, e.bottom) for e in self.screens[self.screen].elements
                         if e.role == "text area"]
                if areas:
                    area = max(areas, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
                    select([(t.left, t.top, t.right, t.bottom) for t in self._lines()
                            if inside(area, t.center, 0)])

    def _field_box(self):
        """Where the text field with the keyboard focus is, if it is one on this screen."""
        m = re.fullmatch(re.escape(FIELD).replace(r"\{\}", "(.*)"), self.focus or "")
        if not m:
            return None
        return next(((e.left, e.top, e.right, e.bottom) for e in self.screens[self.screen].elements
                     if e.role in TEXT_ROLES - {"text area"} and m.group(1) in (e.label, e.role)),
                    None)

    def _area_line(self):
        """In a document or note body with the keyboard focus, the line where typed words show:
        a new line under what is written there."""
        if not re.fullmatch(re.escape(FIELD).replace(r"\{\}", "(.*)"), self.focus or ""):
            return None
        areas = [(e.left, e.top, e.right, e.bottom) for e in self.screens[self.screen].elements
                 if e.role == "text area"]
        if not areas:
            return None
        l, t, r, b = max(areas, key=lambda x: (x[2] - x[0]) * (x[3] - x[1]))
        written = [(x.left, x.top, x.right, x.bottom) for x in self._lines() if inside((l, t, r, b), x.center, 0)]
        written += [box for box, kind in self.marks if kind.startswith("text:") and inside((l, t, r, b), box[:2], 0)]
        h = sorted(x[3] - x[1] for x in written)[len(written) // 2] if written else 0.02
        x0 = min(x[0] for x in written) if written else l + 0.015
        y = max(x[3] for x in written) + 0.3 * h if written else t + 0.02
        return (x0 - 0.003, y, r - 0.01, y + 1.8 * h) if y + 1.8 * h < b else None

    def _gone(self) -> list:
        return [b for b, kind in self.marks if kind == "erase"]

    def _lines(self) -> list:
        gone = self._gone()
        return [t for t in self.screens[self.screen].lines if not any(inside(b, t.center, 0) for b in gone)]

    # perception: the rendered screen, as the agent would see it
    def screenshot(self, max_px: int = 1024) -> mac.Shot:
        base = self.screens[self.screen].shot
        if self.marks:
            base = paint(base, self.marks)
            self.painted[id(base.full)] = base.full  # read for real: what was painted shows
        return dataclasses.replace(base, lines=[], elements=[], menus=[], app="", focus="")

    def read_text(self, img) -> list:
        if id(img) in self.painted:
            return mac.read_text(img)
        return next((list(s.lines) for s in self.screens.values() if s.shot.full is img), [])

    def ui_elements(self, budget: float = 0.15, limit: int = 150) -> list:
        gone = self._gone()
        out = []
        for e in self.screens[self.screen].elements:
            b = (e.left, e.top, e.right, e.bottom)
            if b not in gone:
                out.append(dataclasses.replace(e, label=self.labels[b]) if b in self.labels else e)
        return out[:limit]

    def menu_items(self, max_age: float = 15.0) -> list:
        return [mac.MenuItem(p, k) for p, k in menu_list(self.app)]

    def frontmost_app(self) -> str:
        return self.app

    def focused_field(self) -> str:
        return self.focus

    def app_context(self) -> dict:
        """What the real app would say through Accessibility: the selected text or files (as
        drawn, or as the test's own steps selected them) and the dialog in front."""
        s = self.screens[self.screen]
        sel = [b for b, kind in self.marks if kind == "select"]
        if not sel:
            sel = [s.boxes[i] for i in DRAWN_SELECTED.get(self.screen, []) if i in s.boxes]
        out: dict = {}
        if self.app == "Finder":
            names = [FILE_NAMES[i] for i, b in s.boxes.items()
                     if i in FILE_NAMES and b in sel and b not in self._gone()]
            if names:
                out["selected_items"] = names
        elif sel:
            hit = lambda b, t: b[0] < t.right and t.left < b[2] and b[1] < t.bottom and t.top < b[3]
            text = " ".join(t.text for t in self._lines() if any(hit(b, t) for b in sel))
            if text.strip():
                out["selected_text"] = mac._clip(text)
        if self.screen in DIALOGS:
            out["dialog"] = mac.dialog_text(*DIALOGS[self.screen])
        return out

    def installed_apps(self, limit: int = 250) -> list[str]:
        return INSTALLED[:limit]

    def running_apps(self) -> list[str]:
        return list(RUNNING)

    # actions: checked against the scenario
    def open_app(self, name: str) -> str:
        self._act(Action("app", name))
        return f"{name} is open and in front."

    def open_url(self, url: str, browser: str | None = None) -> str:
        """In the browser asked for, else the one in front, else the default (Safari); the answer
        says it as mac_actions.open_url does."""
        front = self.app in mac.BROWSERS
        via = browser_name(browser) if browser else (self.app if front else DEFAULT_BROWSER)
        self._act(Action("url", url, browser=browser or "", via=via))
        return f"Opened {url} in {via if browser or front else 'the default browser'}."

    def open_folder(self, name: str) -> str:
        self._act(Action("folder", name))
        return f"Opened {name} in Finder."

    def click(self, shot, fx: float, fy: float, button: str = "left", count: int = 1) -> str:
        kind = "right" if button == "right" else {1: "click", 2: "double"}.get(count, "triple")
        self._act(Action(kind, point=(fx, fy)))
        return f"{kind.title()}ed at ({fx:.3f}, {fy:.3f})."

    def move_mouse(self, shot, fx: float, fy: float) -> str:
        self._act(Action("move", point=(fx, fy)))
        return f"Moved the mouse to ({fx:.3f}, {fy:.3f})."

    def pointer(self, shot) -> tuple:
        return self.mouse

    def drag(self, shot, start, end, slow: bool = False) -> str:
        self._act(Action("drag", point=tuple(start), end=tuple(end)))
        return "Dragged."

    def scroll(self, shot, fx: float, fy: float, direction: str = "down", lines: int = 8) -> str:
        self._act(Action("scroll", direction, point=(fx, fy), times=lines))
        return f"Scrolled {direction} {lines} lines."

    def type_text(self, text: str) -> str:
        self._act(Action("type", text))
        return f"Typed {text!r} into {self.app}."

    def press_keys(self, keys: str) -> str:
        mac.parse_keys(keys)  # unknown keys fail as they would for real
        for combo in keys.split():
            self._act(Action("keys", norm_keys(combo)))
        return f"Pressed {keys} in {self.app}."

    def system_key(self, name: str, times: int = 1) -> str:
        self._act(Action("sys", name, times=times))
        return f"Pressed {name}."

    def press_menu(self, item: mac.MenuItem) -> str:
        self._act(Action("menu", item.path, keys=norm_keys(item.keys) if item.keys else ""))
        return f"Chose {item.path}."


# ---------------------------------------------------------------- running a scenario

_local = threading.local()


def _print(*args, **kw):
    """The agent's printing, kept with the scenario that runs in this thread."""
    buf = getattr(_local, "out", None)
    if buf is None:
        return builtins.print(*args, **kw)
    kw.pop("file", None)
    builtins.print(*args, file=buf, **kw)


agent.print = _print


class TimedJev(decide.Jev):
    """Jev, keeping each request's time and size; one retry if the network hiccups."""

    def __init__(self, key: str):
        super().__init__(key)
        self.calls: list[dict] = []

    def ask(self, state, questions, images=None):
        for attempt in range(3):
            try:
                answers = super().ask(state, questions, images)
                break
            except decide.DecisionError as e:
                if attempt == 2 or not re.search(r"Rate limited|Could not reach|50\d", str(e)):
                    raise
                time.sleep(2 + 3 * attempt)
        self.calls.append({"ms": round(self.last_ms), "questions": len(questions),
                           "options": sum(len(q.get("criteria") or {}) for q in questions.values()
                                          if q.get("type") == "choice"),
                           "chars": len(json.dumps(questions)) + len(json.dumps(state, default=str)),
                           "images": len(images or {})})
        return answers


def speak(brain: agent.Brain, said) -> None:
    """Give the agent what was said the way voice_loop does: the words so far at each pause,
    then at the end of speech. After it acts the microphone is cut, so later pauses only
    hear words said after that."""
    pauses = said if isinstance(said, list) else [said]
    used, acted = 0, False
    for text in pauses:
        words = text.split()[used:]
        if not words:
            continue
        acted = brain.hear(" ".join(words), brain.look())
        if acted:
            used = len(text.split())
    if not acted:
        rest = " ".join(pauses[-1].split()[used:])
        if rest:
            brain.hear(rest, brain.look(), final=True)


class NoLog:
    dir = None

    def save(self, *a, **k) -> None:
        pass

    def flush(self) -> None:
        pass


def run_case(case: Case, screens: dict, folder: str | None, key: str) -> dict:
    """One scenario, start to end; `folder` gets the agent's log (None: no log)."""
    fake = FakeMac(screens, case)
    jev = TimedJev(key)
    _local.out = io.StringIO()
    log = StepLog(folder) if folder else NoLog()
    brain = agent.Brain(jev, log, env=fake)
    verdict, why, slot, t0 = "pass", "", None, time.time()
    turn_actions: list[list[str]] = []
    blocked = False
    try:
        for said, steps, blocked in case.turns:
            fake.expect = Expect(steps)
            start = len(fake.actions)
            try:
                speak(brain, said)
            finally:
                turn_actions.append([repr(a) for a in fake.actions[start:]])
            if not fake.expect.complete():
                verdict, why = "fail", "did not do " + " or ".join(fake.expect.missing())
                if blocked is False and brain.pending is not None:  # it stopped for a yes instead
                    why, slot = why + f"; waited for a yes before: {brain.pending.desc}", "confirm"
                else:
                    slot = fake.expect.slot(fake)
            elif blocked is True and brain.pending is None:
                verdict, why, slot = "fail", "did not wait for a yes before a risky step", "confirm"
            elif blocked is False and brain.pending is not None:
                verdict, why, slot = "fail", f"waited for a yes before: {brain.pending.desc}", "confirm"
            if verdict != "pass":
                break
    except Mismatch as e:  # acting where it had to wait for a yes is not waiting
        verdict, why, slot = "fail", str(e), "confirm" if e.slot == "extra" and blocked is True else e.slot
    except ScenarioError as e:
        verdict, why = "error", f"scenario: {e}"
    except decide.DecisionError as e:
        verdict, why = "error", f"Jev: {e}"
    except Exception:  # hide anything that looks like the key before it goes into a report
        verdict, why = "error", re.sub(r"Bearer\s+\S+|sk-or-[\w-]+", "<hidden>",
                                       traceback.format_exc(limit=6))
    finally:
        log.flush()
        brain.pool.shutdown(wait=False)
        brain.workers.shutdown(wait=False)
        transcript = _local.out.getvalue()
        _local.out = None
    acts, best = len(fake.actions), sum(fewest(steps) for _, steps, _ in case.turns)
    max_req = getattr(case, "max_req", None)
    hotkeys = [a.name for a in fake.actions if a.kind == "keys" and app_hotkey(a.name)]
    return {"id": case.id, "group": case.group, "screen": case.screen, "said": case.said,
            "expected": [repr(s) for s in case.steps], "blocked": case.blocked,
            "verdict": verdict, "why": why, "actions": turn_actions,
            "acts": acts, "requests": len(jev.calls), "keys": len(hotkeys), "hotkeys": hotkeys,
            "best": best,
            "extra": acts - best if verdict == "pass" else None, "max_req": max_req,
            "over_budget": len(jev.calls) > max_req if max_req is not None else None,
            "fail_slot": slot if verdict == "fail" else None,
            "seconds": round(time.time() - t0, 2), "calls": jev.calls, "transcript": transcript}


def check(cases: list[Case], screens: dict) -> list[str]:
    """Mistakes in the scenarios: unknown screens, steps naming things not on their screen."""
    problems = []
    for case in cases:
        if case.screen not in screens:
            problems.append(f"{case.id}: no screen {case.screen!r}")
            continue
        starts = {case.screen}  # a turn starts where the one before may have left the screen
        for said, steps, _ in case.turns:
            ends = set()
            for seq, start in ((q, st) for st in sorted(starts) for q in expand(steps)):
                screen = start
                for step, to in seq:
                    names = [step.a] if step.kind in ("click", "double", "right", "select") else []
                    names += [step.b] if step.kind in ("drag", "select", "scroll") and step.b else []
                    names += [step.a] if step.kind == "drag" else []
                    for n in names:
                        if n not in screens[screen].boxes:
                            problems.append(f"{case.id}: {n!r} is not on the {screen} screen")
                    if to and to not in screens:
                        problems.append(f"{case.id}: no screen {to!r}")
                    if getattr(step, "browser", None) and browser_name(step.browser) not in mac.BROWSERS:
                        problems.append(f"{case.id}: {step.browser!r} is not a browser")
                    if getattr(step, "slot", None) not in (None, *SLOTS):
                        problems.append(f"{case.id}: no slot {step.slot!r}")
                    screen = to if to in screens else (APP_SCREEN.get(step.a, screen) if step.kind == "app" else screen)
                ends.add(screen)
            starts = ends or starts
    return sorted(set(problems))


# ---------------------------------------------------------------- reporting

def pick(args) -> list[Case]:
    cases = HELD_OUT if args.held_out else CASES
    if args.failed:
        runs = sorted(d for d in os.listdir(OUT) if os.path.exists(os.path.join(OUT, d, "report.json"))) \
            if os.path.isdir(OUT) else []
        if not runs:
            raise SystemExit("No earlier run to take failures from.")
        with open(os.path.join(OUT, runs[-1], "report.json")) as f:
            bad = {r["id"] for r in json.load(f)["results"] if r["verdict"] != "pass"}
        cases = [c for c in cases if c.id in bad]
    if args.only:
        cases = [c for c in cases if any(c.id == p or c.id.startswith(p.rstrip("-") + "-") or c.id.startswith(p)
                                         for p in args.only)]
    return cases


def stats(rs: list[dict]) -> str:
    """Passed/runs; actions, Jev requests and app hotkeys per run (runs without an error); extra
    actions per passing run; runs over their request budget, of those with one; failures by slot."""
    ok = [r for r in rs if r["verdict"] == "pass"]
    ran = [r for r in rs if r["verdict"] != "error"]
    budgeted = [r for r in ran if r.get("over_budget") is not None]
    slots = Counter(r.get("fail_slot") or "?" for r in rs if r["verdict"] == "fail")
    slots["error"] = sum(r["verdict"] == "error" for r in rs)

    def mean(xs: list, digits: int = 1) -> str:
        return f"{sum(xs) / len(xs):.{digits}f}" if xs else "-"

    failed = ", ".join(f"{s} {slots[s]}" for s in (*FAIL_SLOTS, "?", "error") if slots[s]) or "-"
    budget = f"{sum(r['over_budget'] for r in budgeted)}/{len(budgeted)} over budget" if budgeted \
        else "no budget"
    return (f"{len(ok):>3}/{len(rs):<3}  {mean([r['acts'] for r in ran]):>4} act  "
            f"{mean([r['requests'] for r in ran]):>4} req  {mean([r.get('keys', 0) for r in ran]):>4} keys  "
            f"{mean([r['extra'] for r in ok], 2):>5} extra  "
            f"{budget}  failed at: {failed}")


def summary(results: list[dict], took: float, repeat: int = 1) -> str:
    groups = defaultdict(list)
    for r in results:
        groups[r["group"]].append(r)
    out = [f"  {g:<8} {stats(rs)}" for g, rs in groups.items()] + [f"  {'all':<8} {stats(results)}"]
    passed = sum(r["verdict"] == "pass" for r in results)
    errors = sum(r["verdict"] == "error" for r in results)
    calls = [c for r in results for c in r["calls"]]
    lines = [f"PASSED {passed}/{len(results)} ({100 * passed / max(1, len(results)):.0f}%)"
             + (f", {errors} errors" if errors else "") + f" in {took:.0f}s", *out]
    if calls:
        def med(xs):
            return sorted(xs)[len(xs) // 2] if xs else 0

        def p90(xs):
            return sorted(xs)[int(len(xs) * 0.9)] if xs else 0

        pic = [c["ms"] for c in calls if c["images"]]
        txt = [c["ms"] for c in calls if not c["images"]]
        per = [sum(c["ms"] for c in r["calls"]) for r in results if r["calls"]]
        lines.append(f"Jev: {len(calls)} requests, {len(pic)} with a screenshot. Without one: "
                     f"median {med(txt)} ms, 90th percentile {p90(txt)} ms. With one: median "
                     f"{med(pic)} ms, 90th percentile {p90(pic)} ms. All of a scenario's requests "
                     f"together: median {med(per)} ms, 90th percentile {p90(per)} ms. Median "
                     f"request {med([c['chars'] for c in calls]):,} characters, "
                     f"{med([c['options'] for c in calls])} choice options")
    pressed = Counter(k for r in results for k in r.get("hotkeys", []))
    lines.append("App hotkeys pressed: " + (", ".join(f"{k} {n}" for k, n in pressed.most_common(16))
                                            + (", ..." if len(pressed) > 16 else "") if pressed else "none"))
    if repeat > 1:  # each scenario that failed at least once: passes/runs
        shaky = []
        for g, rs in groups.items():
            runs = defaultdict(list)
            for r in rs:
                runs[r["id"]].append(r["verdict"] == "pass")
            bits = [f"{i} {sum(v)}/{len(v)}" for i, v in runs.items() if not all(v)]
            if bits:
                shaky.append(f"  {g:<8} " + ", ".join(bits))
        if shaky:
            lines += ["Failed at least once (passes/runs):", *shaky]
    bad = [r for r in results if r["verdict"] != "pass"]
    if bad:
        lines.append("\nNot passed:")
        for r in bad:
            said = r["said"] if isinstance(r["said"], str) else " / ".join(r["said"])
            how = f"fail at {r['fail_slot']}" if r.get("fail_slot") else r["verdict"]
            lines.append(f"  {r['id']:<20} [{r['screen']}] «{said}»")
            lines.append(f"      {how}: {r['why'].strip().splitlines()[-1] if r['why'] else ''}")
            lines.append(f"      did: {' | '.join('; '.join(t) or '-' for t in r['actions']) or 'nothing'}")
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(description="Run the agent's test scenarios offline.")
    p.add_argument("only", nargs="*", help="groups or scenario ids (or their beginnings)")
    p.add_argument("-j", "--jobs", type=int, default=6, help="scenarios at a time (default 6)")
    p.add_argument("--repeat", type=int, default=1, help="run each scenario this many times")
    p.add_argument("--failed", action="store_true", help="only what failed in the last run")
    p.add_argument("--check", action="store_true", help="only check the scenarios, no Jev")
    p.add_argument("--no-log", action="store_true", help="don't save screenshots and answers")
    p.add_argument("--held-out", action="store_true",
                   help="the held-out scenarios (never tuned on) instead of the main ones")
    args = p.parse_args()

    cases = pick(args)
    if not cases:
        raise SystemExit("No scenarios match.")
    names = sorted(SCREEN_INFO)
    missing = [n for n in names if not os.path.exists(os.path.join(SCREENS, n + ".png"))]
    if missing:
        raise SystemExit(f"{len(missing)} of {len(names)} test screens aren't rendered yet. "
                         "Render them first:\n  .venv/bin/python tests/render.py")
    t0 = time.time()
    with ThreadPoolExecutor(8) as pool:
        screens = dict(zip(names, pool.map(load_screen, names)))
    print(f"{len(screens)} screens loaded in {time.time() - t0:.1f}s; {len(cases)} scenarios")
    problems = check(cases, screens)
    if problems or args.check:
        print("\n".join(problems) or "Scenarios look fine.")
        if problems:
            raise SystemExit(1)
        return

    try:
        key = decide.api_key()
    except decide.DecisionError as e:
        raise SystemExit(str(e))
    if not key and decide.on_openrouter(decide.URL):
        raise SystemExit("No OpenRouter key in the Keychain or OPENROUTER_API_KEY.")
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
    out_dir = os.path.join(OUT, stamp)
    os.makedirs(out_dir, exist_ok=True)
    for old in sorted(d for d in os.listdir(OUT) if os.path.isdir(os.path.join(OUT, d)))[:-KEEP]:
        shutil.rmtree(os.path.join(OUT, old), ignore_errors=True)

    todo = [(c, k) for k in range(args.repeat) for c in cases]
    results, t0 = [], time.time()
    with ThreadPoolExecutor(args.jobs) as pool:
        futures = {pool.submit(run_case, c, screens, None if args.no_log else os.path.join(
            out_dir, c.id + (f"-{k + 1}" if args.repeat > 1 else "")), key): (c, k) for c, k in todo}
        for f in as_completed(futures):
            r = f.result()
            results.append(r)
            mark = {"pass": "ok  ", "fail": "FAIL", "error": "ERR "}[r["verdict"]]
            print(f"{mark} {r['id']:<22} {r['seconds']:>5.1f}s  {len(r['calls'])} req {r['acts']} act "
                  f"{r['keys']} keys" + (f" ({' '.join(r['hotkeys'])})" if r["hotkeys"] else "")
                  + (f"  {r['why'].strip().splitlines()[-1][:110]}" if r["verdict"] != "pass" else ""),
                  flush=True)
    order = {c.id: i for i, c in enumerate(CASES + HELD_OUT)}
    results.sort(key=lambda r: order.get(r["id"], 0))
    text = summary(results, time.time() - t0, args.repeat)
    print("\n" + text)
    with open(os.path.join(out_dir, "report.txt"), "w") as f:
        f.write(text + "\n")
    with open(os.path.join(out_dir, "report.json"), "w") as f:
        json.dump({"model": decide.MODEL, "results": results}, f, indent=1, ensure_ascii=False, default=str)
    print(f"\nReport and logs: tests/out/{stamp}/")


# pyobjc looks names up on first use, which can fail when threads do it at once
mac.resolve_names(__name__)
for _name in ("CTFontCreateWithName", "kCTFontAttributeName", "kCTForegroundColorAttributeName",
              "CTLineCreateWithAttributedString", "CTLineGetTypographicBounds", "CTLineDraw"):
    getattr(CoreText, _name)


if __name__ == "__main__":
    main()
