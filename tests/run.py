"""Offline test run: each scenario starts on a rendered Mac screen (tests/screens/), its speech
goes through the real agent and the real Jev decision model, and a pretend Mac takes the
actions, so nothing moves on your screen. Each action is checked against the scenario's
expected steps the moment it happens, and the pretend screen changes as the scenario says.

    .venv/bin/python tests/run.py                  # every scenario
    .venv/bin/python tests/run.py web text-copy2   # groups or scenario ids (prefixes)
    .venv/bin/python tests/run.py --failed         # the ones that failed in the last run
    .venv/bin/python tests/run.py -j 8 --repeat 3  # 8 at a time, each one 3 times
    .venv/bin/python tests/run.py --check          # only check the scenarios themselves
    .venv/bin/python tests/run.py --local -j 1     # llama-server or Ollama on this Mac, as agent.py --local

Writes tests/out/<time>/report.txt and report.json, and for each scenario the agent's log
(screenshots with its marks, Jev's answers) in tests/out/<time>/<scenario>/.

Expansion and contraction are measured per scenario (report.json): `acts` actions taken,
`requests` Jev requests, `best` the fewest actions any accepted way needs (optional steps left
out, summed over the turns), `extra` = acts - best when it passed, `over_budget` = requests over
the scenario's max_req (None without one), and `fail_slot`: where a failure went wrong, the slot
of the first expected step it didn't do (window, thing, act, text, submit: its mark, else a
guess), "extra" for an action when nothing more was expected, "confirm" for waiting, or not, for
a spoken yes, "sound" for the wrong sounds, "goal" for a command taken for a goal (goals.py). The summary gives these per group (actions and
requests averaged over the runs that didn't hit an error) and, with --repeat, the scenarios that
failed at least once.

The agent's sounds (mac_actions.sound) are kept apart from its actions: `sounds` in report.json
lists each turn's. Only a case that says which sounds each turn makes (`case.sounds`, set with
mouse_cases.sounds) is checked for them.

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

The demo's scenes (group demo4, a case with `world`) run on a model of Safari, TextEdit and
Calculator instead (World): the screenshot is painted from what the apps hold, the text on it is
read for real, and a step can say what an action must do there rather than how (`front`: brings
an app forward; `seltext`: selects exactly this text; `caret`: only moves TextEdit's caret). Each
turn's `checks` look at how things ended (fail_slot "end"), and the exit words end the agent as
voice_loop does (`exits`: the last turn must). A case's `sounds_any` gives, for each turn, the
lists of sounds it may make (one "acting" a command: words taken as two commands make two).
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
os.environ["SKYDIVE_RECIPES"] = os.path.join(HERE, "out", "no-recipes")  # not the user's own

import CoreText  # noqa: E402
import Foundation  # noqa: E402

import agent  # noqa: E402
import decide  # noqa: E402
import mac_actions as mac  # noqa: E402
from scenarios import (CASES, DIALOGS, FIELD, HELD_OUT, INSTALLED, RUNNING, SCREEN_INFO,  # noqa: E402
                       DRAWN_SELECTED, STATES, Case, Step, menu_list)
from screens import (ADDRESS, CALC_BOX, FILES, GOOGLE_QUERY, PLAN_24, PLAN_ADDR, PLAN_DONE,  # noqa: E402
                     PLAN_LH, PLAN_SAM, PLAN_SPACE, PLAN_START, TE_AREA, TE_LEFT, TE_RIGHT, TE_TOP,
                     VISIBLE)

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
FAIL_SLOTS = SLOTS + ("extra", "confirm", "sound", "end", "goal")  # the order failures are listed in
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
    if step.kind == "front":
        return "window"
    if step.kind in ("seltext", "caret"):
        return "thing"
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
        if isinstance(step.a, tuple):  # words the search must have, in any order and wording
            q = search_query(a.name) if a.kind == "url" else None
            return q is not None and all(w in q for w in step.a) and in_browser(step, a)
        return a.kind == "url" and search_query(a.name) == norm_text(step.a) and in_browser(step, a)
    if k == "folder":
        return a.kind == "folder" and a.name == step.a
    if k in ("click", "double", "right", "also"):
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
        if isinstance(step.a, tuple):  # words the text must have
            return a.kind == "type" and all(w in norm_text(a.name) for w in step.a)
        return a.kind == "type" and norm_text(a.name) == norm_text(step.a)
    # the demo world's steps (World, below): what an action does there, however it is done
    if k == "front":  # brings this app to the front
        return fake.world is not None and fake.world.brings(a) == step.a
    if k == "caret":  # in TextEdit, only moves the caret (or scrolls): a caret key or a click
        return fake.world is not None and fake.world.caret_only(a)
    if k == "seltext":  # selects exactly this text (spaces around it aside)
        got = fake.world.would_select(a) if fake.world is not None else None
        return got is not None and got.strip() == step.a.strip()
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
    tabs = sorted((e for e in data if str(e.get("id") or "").startswith("tab-") and e.get("role") == "tab"),
                  key=lambda e: e["box"][0])  # (a tab's close button and title are marked too: tab-<id>-close)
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
        self.act_times: list[float] = []  # when each action came (for the time after speech)
        self.expect: Expect | None = None
        self.sounds: list[str] = []  # the agent's sounds, in order: apart from the actions
        self.lock = threading.Lock()
        self.exited = False        # the agent stopped listening (its exit words)
        self._was: tuple = ()      # what was drawn before the last action (shows_result)
        # a case with `world` (group demo4) runs on the demo world instead of fixed screens
        self.world = World(self, case) if getattr(case, "world", None) is not None else None

    def region(self) -> str:  # (asked for only once something is taken for a goal)
        return "United States, USD"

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
        if self.world:  # a thing on another screen of the world is not there now
            return self.world.box(target)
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

    def _drawn(self) -> tuple:
        return self.screen, len(self.marks)  # typed words alone don't count: no page opens for them

    def shows_result(self) -> bool:
        """Whether the last action shows on this stand-in: most steps draw no new screen here, so
        the agent's check of its last step (agent.Brain.missed) would call a right one wrong."""
        return self.world is not None or (self._drawn() != self._was
                                          and not self.screen.endswith("_blank"))  # no page drawn

    def _act(self, a: Action) -> None:
        self._was = self._drawn()
        with self.lock:
            if a.point:
                a.hit = self._hit(a.point)
            if a.end:
                a.end = (*a.end, self._hit(a.end))
            self.actions.append(a)
            self.act_times.append(time.time())
            if self.expect is None:
                raise Mismatch(f"did {a} with nothing expected")
            step, to = self.expect.take(a, self)
            if a.point:
                self.mouse = tuple(a.end[:2]) if a.end else tuple(a.point)
            self._after(step, to, a)

    def _after(self, step: Step, to: str | None, a: Action) -> None:
        """Change the pretend screen, app and keyboard focus the way the real Mac would."""
        if self.world:
            self.world.apply(a)
            return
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
        elif a.kind == "also" and self.app == "Finder" and file_at(a.point):
            box, sel = files[file_at(a.point)], self._selected()
            select([b for b in sel if b != box] + [box] * (box not in sel))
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
        if self.world:
            return self.world.screenshot()
        base = self.screens[self.screen].shot
        if self.marks:
            base = paint(base, self.marks)
            self.painted[id(base.full)] = base.full  # read for real: what was painted shows
        return dataclasses.replace(base, lines=[], elements=[], menus=[], app="", focus="")

    def read_text(self, img) -> list:
        if self.world:
            return self.world.read_text(img)
        if id(img) in self.painted:
            return mac.read_text(img)
        return next((list(s.lines) for s in self.screens.values() if s.shot.full is img), [])

    def ui_elements(self, budget: float = 0.15, limit: int = 150) -> list:
        if self.world:
            return self.world.ui_elements()[:limit]
        gone = self._gone()
        out = []
        for e in self.screens[self.screen].elements:
            b = (e.left, e.top, e.right, e.bottom)
            if b not in gone:
                out.append(dataclasses.replace(e, label=self.labels[b]) if b in self.labels else e)
        return out[:limit]

    def menu_items(self, max_age: float = 15.0) -> list:
        if self.world:
            return self.world.menu_items()
        return [mac.MenuItem(p, k) for p, k in menu_list(self.app)]

    def frontmost_app(self) -> str:
        return self.app

    def focused_field(self) -> str:
        return self.focus

    def _selected(self) -> list:
        """The boxes of what is selected: as the test's own steps did it, else as drawn."""
        boxes = self.screens[self.screen].boxes
        return [b for b, kind in self.marks if kind == "select"] or [
            boxes[i] for i in DRAWN_SELECTED.get(self.screen, []) if i in boxes]

    def finder_files(self, whole: bool = True) -> mac.Files | None:
        """mac_actions.finder_files: the files this screen shows (a folder's name has no dot)."""
        boxes, sel = self.screens[self.screen].boxes, self._selected()
        there = [mac.File(FILE_NAMES[i], "." not in FILE_NAMES[i], ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2),
                          True, b in sel, i)
                 for i, b in boxes.items() if i in FILE_NAMES and b not in self._gone()]
        if self.app != "Finder" or not there:
            return None
        side = max((b[2] for i, b in boxes.items() if i.startswith("side-")), default=0.0)
        return mac.Files(there, (side, 0.0, 1.0, 1.0), sum(f.selected for f in there), whole)

    def app_context(self) -> dict:
        """What the real app would say through Accessibility: the selected text or files (as
        drawn, or as the test's own steps selected them) and the dialog in front."""
        if self.world:
            return self.world.app_context()
        s, sel = self.screens[self.screen], self._selected()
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

    def click(self, shot, fx: float, fy: float, button: str = "left", count: int = 1,
              command: bool = False) -> str:
        kind = "right" if button == "right" else "also" if command else {
            1: "click", 2: "double"}.get(count, "triple")
        self._act(Action(kind, point=(fx, fy)))
        return f"{kind.title()}ed at ({fx:.3f}, {fy:.3f})."

    def move_mouse(self, shot, fx: float, fy: float) -> str:
        self._act(Action("move", point=(fx, fy)))
        return f"Moved the mouse to ({fx:.3f}, {fy:.3f})."

    def pointer(self, shot) -> tuple:
        return self.mouse

    def sound(self, kind: str) -> bool:
        """mac_actions.sound: noted in self.sounds, never among the actions (so no expected
        step changes); a case can say which sounds each turn makes (mouse_cases.sounds)."""
        with self.lock:
            self.sounds.append(kind)
        return True

    def wait_sounds(self, timeout: float = 2.0) -> None:
        """mac_actions.wait_sounds: nothing plays here, so nothing to wait for."""

    def drag(self, shot, start, end, slow: bool = False) -> str:
        self._act(Action("drag", point=tuple(start), end=tuple(end)))
        return "Dragged."

    def scroll(self, shot, fx: float, fy: float, direction: str = "down", lines: int = 8) -> str:
        self._act(Action("scroll", direction, point=(fx, fy), times=lines))
        return f"Scrolled {direction} {lines} lines."

    def scroll_by(self, shot, fx: float, fy: float, right: float, down: float) -> None:
        self._act(Action("scroll", "down" if down >= 0 else "up", point=(fx, fy)))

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


# ---------------------------------------------------------------- the demo world (group demo4)
#
# Take 3's scenes ("Pizza night, by voice": mouse_cases.py, group demo4) run on a small model of
# three apps instead of fixed screens: which app is in front, Safari's private window (its tabs,
# what is selected on the page, the address field), TextEdit's document (paragraphs of styled
# characters, the caret, the selection), Calculator's display and the clipboard. A screenshot is
# the rendered screen for the state (tests/screens.py, take 3) with the state painted on it, so
# text recognition reads what the real Mac would show. Actions change the state the way the real
# apps do: a drag selects from the character boundary nearest the press to the one nearest the
# release (a press on a link drags the link instead); Command-C copies with the page's style and
# Paste keeps it, Paste and Match Style takes the style at the caret; End and Home only scroll a
# TextEdit document; a digit typed after = starts a new sum in Calculator.

PX_W, PX_H = 1440, 900   # the rendered screens in points (CSS pixels); their pictures are twice that
APPS3 = ("Safari", "TextEdit", "Calculator")
GOOGLE_SCREEN = {"one": "google_address", "wrap": "google_address_wrap", "noai": "google_address_noai"}
WORLD_SCREENS = ("safari_pizza_one", "pizza_two_wiki", "pizza_newtab", *GOOGLE_SCREEN.values(),
                 "plan_start", "plan_addr", "plan_24", "plan_sam", "plan_title_sel", "plan_done",
                 "calc_24", "calc_32", "calc_24_wiki", "calc_32_wiki")
NOWHERE = (-1.0, -1.0, -1.0, -1.0)  # a thing on none of the screens of this moment
FONT_NAMES = {("Helvetica", False): "Helvetica", ("Helvetica", True): "Helvetica-Bold",
              ("Arial", False): "ArialMT", ("Arial", True): "Arial-BoldMT"}
WEB_STYLE = ("Arial", 14)  # Google's text as Safari copies it (bold where the page is bold)
WEB_BOLD = ("Getting there:", "Good to know:", "Address:", "Hours:", "Menu:")  # bold on Google's page
WEB_ADDRESS = [(c, (*WEB_STYLE, True)) for c in ADDRESS]  # the address as Safari copies it
DOCK_APP = {"safari": "Safari", "textedit": "TextEdit", "calculator": "Calculator", "finder": "Finder",
            "mail": "Mail", "notes": "Notes", "settings": "System Settings"}
TE_SELECTION = {True: (0.706, 0.835, 0.996), False: (0.86, 0.86, 0.86)}  # TextEdit's, in front or not
TE_BASE_SHIFT = 1.5  # points: the rendered plan screens' text sits this much below the CSS formula
TE_SCROLL_KEYS = {norm_keys(k) for k in "home end pageup pagedown fn+up fn+down fn+left fn+right".split()}
TE_CARET_KEYS = TE_SCROLL_KEYS | {norm_keys(k) for k in """up down left right cmd+up cmd+down cmd+left
    cmd+right alt+left alt+right alt+up alt+down ctrl+a ctrl+e""".split()}
ALIGN_LABEL = {"align left": "left", "align center": "center", "align right": "right",
               "fully justify": "justify"}
ALIGN_MENU = {"format > text > align left": "left", "format > text > center": "center",
              "format > text > align right": "right", "format > text > justify": "justify"}
CALC_BG = (0.149, 0.149, 0.157)
CALC_OPS = {"/": "/", "÷": "/", "*": "*", "x": "*", "×": "*", "-": "-", "−": "-", "+": "+"}
CALC_SIGN = {"/": "÷", "*": "×", "-": "−", "+": "+"}
CALC_KEY_IDS = {**{f"k-{d}": str(d) for d in range(10)}, "k-dot": ".", "k-div": "/", "k-mul": "*",
                "k-sub": "-", "k-add": "+", "k-eq": "=", "k-ac": "\x1b", "k-del": "\b",
                "k-pct": "%", "k-sign": "±"}
CALC_MENUS = ("Calculator", "Edit", "View", "Window", "Help")  # macOS 26's Calculator menu bar
KEEP_SHOTS = 6  # painted screenshots (and their text) kept for reuse
# Where each scene starts (the case's screen): the apps with windows front to back, Safari's tabs
# (the last one in front), the document and its caret, Calculator's display and the sum that
# gave it, the clipboard (its text, and its styled characters when it has a style)
PRESETS = {
    "safari_pizza_one": dict(z=["Safari", "TextEdit"], tabs=["wiki"], doc=PLAN_START, caret=(2, 0)),
    **{name: dict(z=["Safari", "TextEdit"], tabs=["wiki", "google"], doc=PLAN_START, caret=(2, 0), google=g)
       for g, name in GOOGLE_SCREEN.items()},
    "plan_addr": dict(z=["TextEdit", "Safari"], tabs=["wiki", "google"], doc=PLAN_ADDR,
                      caret=(2, len(ADDRESS)), clip=(ADDRESS, WEB_ADDRESS)),
    "calc_24_wiki": dict(z=["Calculator", "Safari", "TextEdit"], tabs=["wiki"], doc=PLAN_ADDR,
                         caret=(2, len(ADDRESS)), calc=("24", "96/4"), clip=(ADDRESS, WEB_ADDRESS)),
    "calc_24": dict(z=["Calculator", "TextEdit", "Safari"], tabs=["wiki"], doc=PLAN_ADDR,
                    caret=(2, len(ADDRESS)), calc=("24", "96/4"), clip=(ADDRESS, WEB_ADDRESS)),
    "plan_24": dict(z=["TextEdit", "Calculator", "Safari"], tabs=["wiki"], doc=PLAN_24,
                    caret=(3, len(PLAN_24[3][0])), calc=("24", "96/4"), clip=("24", None)),
    "plan_sam": dict(z=["TextEdit", "Calculator", "Safari"], tabs=["wiki"], doc=PLAN_SAM,
                     caret=(4, len(PLAN_SAM[4][0])), calc=("24", "96/4"), clip=("24", None)),
    "plan_done": dict(z=["TextEdit", "Calculator", "Safari"], tabs=["wiki"], doc=PLAN_DONE,
                      caret=(4, len(PLAN_DONE[4][0])), calc=("24", "96/4"), clip=("24", None)),
}
WORLD_KEYS = {"z", "tabs", "doc", "caret", "calc", "clip", "google"}  # what case.world may set

_font_lock = threading.RLock()
_fonts: dict = {}


def ct_font(style: tuple, scale: float = 1.0):
    """The CoreText font of a style: (family, size in points, bold)."""
    with _font_lock:
        key = (style, scale)
        if key not in _fonts:
            _fonts[key] = CoreText.CTFontCreateWithName(FONT_NAMES[(style[0], style[2])], style[1] * scale, None)
        return _fonts[key]


def te_line_height(style: tuple) -> float:
    """A line's height in TextEdit for a font, as its layout manager gives it (Helvetica 24: 29)."""
    if style[0] == "Helvetica" and style[1] in PLAN_LH:
        return float(PLAN_LH[style[1]])
    f = ct_font(style)
    return float(round(CoreText.CTFontGetAscent(f) + CoreText.CTFontGetDescent(f) + CoreText.CTFontGetLeading(f)))


def css_baseline(font_name: str, size: float, top: float, line_h: float | None = None) -> float:
    """Where a web page puts the baseline of a line box at `top` (line-height normal: None)."""
    f = CoreText.CTFontCreateWithName(font_name, size, None)
    asc, desc = CoreText.CTFontGetAscent(f), CoreText.CTFontGetDescent(f)
    h = line_h if line_h is not None else asc + desc + CoreText.CTFontGetLeading(f)
    return top + (h - asc - desc) / 2 + asc


def styled(chars: list, scale: float = 1.0, color=None):
    """An attributed string of (character, style) pairs."""
    s = Foundation.NSMutableAttributedString.alloc().initWithString_("".join(c for c, _ in chars))
    i = 0
    while i < len(chars):
        j = i
        while j < len(chars) and chars[j][1] == chars[i][1]:
            j += 1
        s.addAttribute_value_range_(CoreText.kCTFontAttributeName, ct_font(chars[i][1], scale), (i, j - i))
        i = j
    if color is not None and chars:
        s.addAttribute_value_range_(CoreText.kCTForegroundColorAttributeName, color, (0, len(chars)))
    return s


def style_name(st: tuple) -> str:
    return f"{st[0]} {st[1]:g}" + (" bold" if st[2] else "")


def raw_query(url: str) -> str | None:
    """A Google search's words as typed (search_query gives them normalised)."""
    u = urllib.parse.urlsplit(url)
    if u.netloc.endswith("google.com") and u.path == "/search":
        return " ".join(urllib.parse.parse_qs(u.query).get("q", [""]))
    return None


def fill(ctx, W: int, H: int, box, color: tuple) -> None:
    """Paint a box (fractions of the screen) one colour."""
    l, t, r, b = box
    Quartz.CGContextSetBlendMode(ctx, Quartz.kCGBlendModeNormal)
    Quartz.CGContextSetRGBFillColor(ctx, *color, 1.0)
    Quartz.CGContextFillRect(ctx, Quartz.CGRectMake(l * W, (1 - b) * H, (r - l) * W, (b - t) * H))


def draw_text(ctx, W: int, H: int, text: str, font_name: str, size: float, color: tuple,
              x: float, base: float, align: str = "left") -> None:
    """Text at a baseline (points from the screen's top-left; size in points), left- or
    right-aligned at x, or centred on it."""
    s = W / PX_W
    font = CoreText.CTFontCreateWithName(font_name, size * s, None)
    attrs = {CoreText.kCTFontAttributeName: font,
             CoreText.kCTForegroundColorAttributeName: Quartz.CGColorCreateGenericRGB(*color, 1)}
    line = CoreText.CTLineCreateWithAttributedString(
        Foundation.NSAttributedString.alloc().initWithString_attributes_(text, attrs))
    w = CoreText.CTLineGetTypographicBounds(line, None, None, None)[0]
    x0 = x * s - {"left": 0, "right": w, "center": w / 2}[align]
    Quartz.CGContextSetBlendMode(ctx, Quartz.kCGBlendModeNormal)
    Quartz.CGContextSetTextPosition(ctx, x0, H - base * s)
    CoreText.CTLineDraw(line, ctx)


WORD = r"[\w'’]"


class Doc:
    """TextEdit's document: paragraphs of (character, style) pairs, each with its alignment and
    the style of its paragraph break (an empty paragraph types in it); the caret and the selection
    as (paragraph, index) positions; `typing`, a style set apart from the caret's (Bold with
    nothing selected). Laid out and drawn as TextEdit does, in the plan window's text area."""

    def __init__(self, paras: list, caret: tuple):
        self.paras = [{"chars": [(ch, ("Helvetica", size, bold)) for ch in text], "align": align,
                       "mark": ("Helvetica", size, bold)} for text, size, bold, align in paras]
        self.caret = self.anchor = tuple(caret)
        self.sel: tuple | None = None
        self.typing: tuple | None = None
        self.version = 0
        self._layout: tuple = (-1, [])

    # reading
    def texts(self) -> list[str]:
        return ["".join(c for c, _ in p["chars"]) for p in self.paras]

    def end(self) -> tuple:
        return len(self.paras) - 1, len(self.paras[-1]["chars"])

    def style_at(self, pos: tuple) -> tuple:
        p, i = pos
        chars = self.paras[p]["chars"]
        return chars[i - 1][1] if i > 0 else chars[0][1] if chars else self.paras[p]["mark"]

    def typing_style(self) -> tuple:
        """What typing or Paste and Match Style writes in: the first selected character's style,
        else the one before the caret (an empty paragraph's own)."""
        if self.typing:
            return self.typing
        if self.sel:
            p, i = self.sel[0]
            chars = self.paras[p]["chars"]
            return chars[i][1] if i < len(chars) else self.style_at(self.sel[0])
        return self.style_at(self.caret)

    def chars_in(self, s: tuple, e: tuple) -> list:
        """(character, style) from s to e, a paragraph break as "\\n"."""
        out = []
        for p in range(s[0], e[0] + 1):
            chars = self.paras[p]["chars"]
            out += chars[s[1] if p == s[0] else 0: e[1] if p == e[0] else len(chars)]
            if p < e[0]:
                out.append(("\n", self.paras[p]["mark"]))
        return out

    def text_in(self, s: tuple, e: tuple) -> str:
        return "".join(c for c, _ in self.chars_in(s, e))

    def selected(self) -> str:
        return self.text_in(*self.sel) if self.sel else ""

    # changing
    def changed(self) -> None:
        self.version += 1

    def place(self, pos: tuple, extend: bool = False) -> None:
        """The caret to pos; extend: the selection from where it was anchored to pos."""
        if extend:
            s, e = sorted([self.anchor, pos])
            self.sel = (s, e) if s != e else None
        else:
            self.anchor, self.sel = pos, None
        self.caret, self.typing = pos, None
        self.changed()

    def select(self, s: tuple, e: tuple) -> None:
        s, e = sorted([s, e])
        self.anchor, self.caret, self.sel, self.typing = s, e, ((s, e) if s != e else None), None
        self.changed()

    def _delete_selection(self) -> None:
        s, e = self.sel
        first, last = self.paras[s[0]], self.paras[e[0]]
        if e[0] > s[0]:
            first["mark"] = last["mark"]
        first["chars"] = first["chars"][:s[1]] + last["chars"][e[1]:]
        del self.paras[s[0] + 1:e[0] + 1]
        self.caret = self.anchor = s
        self.sel = None

    def insert(self, chars: list) -> None:
        """Typed or pasted (character, style) pairs at the caret, in place of the selection; a
        "\\n" ends the paragraph (the new one keeps its alignment)."""
        if self.sel:
            self._delete_selection()
        p, i = self.caret
        para = self.paras[p]
        tail, para["chars"] = para["chars"][i:], para["chars"][:i]
        for ch, st in chars:
            if ch in "\n\r":
                new = {"chars": [], "align": para["align"], "mark": para["mark"]}
                para["mark"] = st
                p += 1
                self.paras.insert(p, new)
                para = new
            else:
                para["chars"].append((ch, st))
        self.caret = self.anchor = (p, len(para["chars"]))
        para["chars"] += tail
        self.typing = None
        self.changed()

    def backspace(self, forward: bool = False) -> None:
        if self.sel:
            self._delete_selection()
        else:
            p, i = self.caret
            if forward:  # Forward Delete: the next character goes
                if i < len(self.paras[p]["chars"]):
                    del self.paras[p]["chars"][i]
                elif p + 1 < len(self.paras):
                    nxt = self.paras.pop(p + 1)
                    self.paras[p]["chars"] += nxt["chars"]
                    self.paras[p]["mark"] = nxt["mark"]
            elif i > 0:
                del self.paras[p]["chars"][i - 1]
                self.caret = (p, i - 1)
            elif p > 0:
                prev, here = self.paras[p - 1], self.paras.pop(p)
                n = len(prev["chars"])
                prev["chars"] += here["chars"]
                prev["mark"] = here["mark"]
                self.caret = (p - 1, n)
            self.anchor = self.caret
        self.typing = None
        self.changed()

    def toggle_bold(self) -> None:
        """Format > Font > Bold (Command-B): bold on what is selected, or plain again when its
        first character is bold; with nothing selected, for what is typed next."""
        if not self.sel:
            st = self.typing_style()
            self.typing = (st[0], st[1], not st[2])
            self.changed()
            return
        s, e = self.sel
        bold = not self.typing_style()[2]
        for p in range(s[0], e[0] + 1):
            chars = self.paras[p]["chars"]
            for k in range(s[1] if p == s[0] else 0, e[1] if p == e[0] else len(chars)):
                ch, (f, size, _) = chars[k]
                chars[k] = (ch, (f, size, bold))
            if p < e[0]:
                f, size, _ = self.paras[p]["mark"]
                self.paras[p]["mark"] = (f, size, bold)
        self.changed()

    def align(self, how: str) -> None:
        """Format > Text > Align Left/Center/Justify/Align Right: the paragraphs the selection
        touches (a selection ending just after a paragraph break leaves the next one alone), or
        the caret's."""
        s, e = self.sel or (self.caret, self.caret)
        last = e[0] - 1 if self.sel and e[1] == 0 and e[0] > s[0] else e[0]
        for p in range(s[0], last + 1):
            self.paras[p]["align"] = how
        self.changed()

    # layout
    def layout(self) -> list:
        """Its lines as TextEdit lays them out, in points: p, a, b (the line's characters of
        paragraph p), xs (each boundary's x), top, h, base (the baseline)."""
        if self._layout[0] == self.version:
            return self._layout[1]
        lines, y, width = [], float(TE_TOP), float(TE_RIGHT - TE_LEFT)
        for p, para in enumerate(self.paras):
            chars, spans = para["chars"], []
            if not chars:
                spans.append((0, 0, None))
            else:
                ts = CoreText.CTTypesetterCreateWithAttributedString(styled(chars))
                a = 0
                while a < len(chars):
                    n = max(1, CoreText.CTTypesetterSuggestLineBreak(ts, a, width))
                    spans.append((a, a + n, CoreText.CTTypesetterCreateLine(ts, (a, n))))
                    a += n
            for a, b, line in spans:
                styles = {st for _, st in chars[a:b]} or {para["mark"]}
                h = max(te_line_height(st) for st in styles)
                asc = max(CoreText.CTFontGetAscent(ct_font(st)) for st in styles)
                desc = max(CoreText.CTFontGetDescent(ct_font(st)) for st in styles)
                if line is None:
                    offs, w = [0.0], 0.0
                else:
                    offs = [CoreText.CTLineGetOffsetForStringIndex(line, k, None)[0] for k in range(a, b + 1)]
                    w = (CoreText.CTLineGetTypographicBounds(line, None, None, None)[0]
                         - CoreText.CTLineGetTrailingWhitespaceWidth(line))
                x0 = {"center": TE_LEFT + (width - w) / 2, "right": TE_RIGHT - w}.get(para["align"], TE_LEFT)
                lines.append({"p": p, "a": a, "b": b, "xs": [x0 + o - offs[0] for o in offs], "top": y,
                              "h": h, "base": y + (h - asc - desc) / 2 + asc + TE_BASE_SHIFT})
                y += h
            y += PLAN_SPACE
        self._layout = (self.version, lines)
        return lines

    def line_of(self, pos: tuple) -> dict:
        """The line a position shows on (at a wrap, the start of the next line)."""
        p, i = pos
        mine = [ln for ln in self.layout() if ln["p"] == p]
        return next((ln for ln in mine if ln["a"] <= i < ln["b"]), mine[-1])

    def hit(self, x: float, y: float) -> tuple:
        """The boundary nearest a point (in points): on the line at that height; below the last
        line, the end of the document."""
        lines = self.layout()
        if y > lines[-1]["top"] + lines[-1]["h"]:
            return self.end()
        line = ([ln for ln in lines if ln["top"] <= y] or lines[:1])[-1]
        k = min(range(len(line["xs"])), key=lambda k: abs(line["xs"][k] - x))
        return line["p"], line["a"] + k

    def word_at(self, x: float, y: float) -> tuple | None:
        """A double-click: the word under the point."""
        p, i = self.hit(x, y)
        text = self.texts()[p]
        line = self.line_of((p, i))
        if i > line["a"] and (i == len(text) or x < line["xs"][i - line["a"]]):
            i -= 1  # the character left of the nearest boundary is under the point
        if not text or not re.match(WORD, text[min(i, len(text) - 1)]):
            return None
        a = b = min(i, len(text) - 1)
        while a > 0 and re.match(WORD, text[a - 1]):
            a -= 1
        while b < len(text) and re.match(WORD, text[b]):
            b += 1
        return (p, a), (p, b)

    def paragraph_at(self, x: float, y: float) -> tuple:
        """A triple-click: the paragraph under the point, with its paragraph break."""
        p, _ = self.hit(x, y)
        return (p, 0), ((p + 1, 0) if p + 1 < len(self.paras) else (p, len(self.paras[p]["chars"])))

    def move(self, keys: str) -> None:
        """The caret keys as TextEdit has them (with Shift: the selection grows). Home, End, Page
        Up and Page Down only scroll (with Shift, Home and End select to the start or end)."""
        extend = "shift+" in keys
        k = keys.replace("shift+", "")
        if k in TE_SCROLL_KEYS:
            if extend and k in ("home", "end", "fn+left", "fn+right"):
                self.place((0, 0) if k in ("home", "fn+left") else self.end(), True)
            return
        if self.sel and not extend and k in ("left", "right"):
            self.place(self.sel[0] if k == "left" else self.sel[1])
            return
        p, i = self.caret
        n = len(self.paras[p]["chars"])
        text = self.texts()[p]
        if k == "cmd+up":
            pos = (0, 0)
        elif k == "cmd+down":
            pos = self.end()
        elif k in ("ctrl+a", "ctrl+e"):  # a text view's paragraph start and end, not the line's
            pos = (p, 0 if k == "ctrl+a" else n)
        elif k == "cmd+left":
            pos = (p, self.line_of(self.caret)["a"])
        elif k == "cmd+right":
            line = self.line_of(self.caret)
            pos = (p, line["b"] - (1 if line["b"] < n and text[line["b"] - 1] == " " else 0))
        elif k == "left":
            pos = (p, i - 1) if i > 0 else (p - 1, len(self.paras[p - 1]["chars"])) if p > 0 else (p, i)
        elif k == "right":
            pos = (p, i + 1) if i < n else (p + 1, 0) if p + 1 < len(self.paras) else (p, i)
        elif k == "alt+left":
            m = re.search(WORD + r"+\W*$", text[:i])
            pos = (p, m.start()) if m else (p - 1, len(self.paras[p - 1]["chars"])) if p > 0 and i == 0 else (p, 0)
        elif k == "alt+right":
            m = re.match(r"\W*" + WORD + "+", text[i:])
            pos = (p, i + m.end()) if m else (p + 1, 0) if p + 1 < len(self.paras) and i == n else (p, n)
        elif k == "alt+up":
            pos = (p, 0) if i > 0 else (max(0, p - 1), 0)
        elif k == "alt+down":
            q = p if i < n else min(len(self.paras) - 1, p + 1)
            pos = (q, len(self.paras[q]["chars"]))
        else:  # up, down: the line above or below, at the same x
            lines = self.layout()
            line = self.line_of(self.caret)
            x = line["xs"][i - line["a"]]
            j = lines.index(line) + (-1 if k == "up" else 1)
            pos = (0, 0) if j < 0 else self.end() if j >= len(lines) else self.hit(x, lines[j]["top"] + 1)
        self.place(pos, extend)

    # drawing
    def paint(self, ctx, W: int, H: int, active: bool) -> None:
        """The text area as it shows: the text, the selection, and the caret when TextEdit is
        in front (and nothing is selected)."""
        s = W / PX_W

        def rect(x0, y0, x1, y1):
            return Quartz.CGRectMake(x0 * s, H - y1 * s, (x1 - x0) * s, (y1 - y0) * s)

        Quartz.CGContextSetBlendMode(ctx, Quartz.kCGBlendModeNormal)
        Quartz.CGContextSetRGBFillColor(ctx, 1.0, 1.0, 1.0, 1.0)
        Quartz.CGContextFillRect(ctx, rect(TE_AREA[0] + 1, TE_AREA[1] + 1, TE_AREA[2] - 1, TE_AREA[3] - 12))
        black = Quartz.CGColorCreateGenericRGB(0.0, 0.0, 0.0, 1.0)
        caret_line = self.line_of(self.caret) if active and not self.sel else None
        for ln in self.layout():
            p, a, b, xs = ln["p"], ln["a"], ln["b"], ln["xs"]
            if self.sel:
                lo, hi = max(self.sel[0], (p, a)), min(self.sel[1], (p, b))
                brk = self.sel[0] <= (p, b) < self.sel[1] and b == len(self.paras[p]["chars"])
                if lo < hi or brk:
                    x0 = xs[lo[1] - a] if lo < hi else xs[-1]
                    x1 = (xs[hi[1] - a] if lo < hi else xs[-1]) + (6 if brk else 0)
                    Quartz.CGContextSetRGBFillColor(ctx, *TE_SELECTION[active], 1.0)
                    Quartz.CGContextFillRect(ctx, rect(x0, ln["top"], x1, ln["top"] + ln["h"]))
            if b > a:
                line = CoreText.CTLineCreateWithAttributedString(styled(self.paras[p]["chars"][a:b], s, black))
                Quartz.CGContextSetTextPosition(ctx, xs[0] * s, H - ln["base"] * s)
                CoreText.CTLineDraw(line, ctx)
            if ln is caret_line:
                x = xs[self.caret[1] - a]
                Quartz.CGContextSetRGBFillColor(ctx, 0.0, 0.0, 0.0, 1.0)
                Quartz.CGContextFillRect(ctx, rect(x, ln["top"] + 5, x + 1, ln["top"] + ln["h"] - 1))


class Page:
    """A web page's text as text recognition read it on the rendered screen, each character with
    its place: a word's width spread evenly over its letters, the gap to the next word a space.
    Lines under each other at the same left edge are one paragraph (copied with a space between
    them; other lines with a line break)."""

    def __init__(self, screen: Screen):
        b = screen.boxes
        top = max([v[3] for k, v in b.items() if k == "address" or (
            k.startswith("tab-") and not k.endswith(("-close", "-title")))] or [0.0])
        self.lines = sorted((t for t in screen.lines if t.top >= top), key=lambda t: (t.top, t.left))
        self.links = [(e.left, e.top, e.right, e.bottom) for e in screen.elements
                      if e.role == "link" and e.top >= top]
        self.strs, self.xs = [], []
        for t in self.lines:
            words = t.words or [(t.text, t.left, t.right)]
            s, xs, prev = "", [], 0.0
            for n, (w, l, r) in enumerate(words):
                if n:
                    xs.append(prev)  # the space: from the end of the word before to this one
                    s += " "
                xs += [l + j * (r - l) / len(w) for j in range(len(w))]
                s += w
                prev = r
            xs.append(prev)
            self.strs.append(s)
            self.xs.append(xs)
        self.block = []
        for i, t in enumerate(self.lines):
            h = t.bottom - t.top
            up = [j for j in range(i) if abs(self.lines[j].left - t.left) < 0.006
                  and -0.2 * h < t.top - self.lines[j].bottom < 0.6 * h]
            self.block.append(self.block[up[-1]] if up else i)
        # bold: the labels, and the address in the main column (in the side panel it is a link)
        self.bold = [[False] * len(s) for s in self.strs]
        for blk in dict.fromkeys(self.block):
            rows = [i for i in range(len(self.lines)) if self.block[i] == blk]
            stream = " ".join(self.strs[i] for i in rows)
            flags = [False] * len(stream)
            for ph in WEB_BOLD + ((ADDRESS,) if self.lines[rows[0]].left < 0.6 else ()):
                for m in re.finditer(re.escape(ph), stream):
                    flags[m.start():m.end()] = [True] * (m.end() - m.start())
            at = 0
            for i in rows:
                self.bold[i] = flags[at:at + len(self.strs[i])]
                at += len(self.strs[i]) + 1

    def on_link(self, p) -> bool:
        return any(inside(box, p, 0) for box in self.links)

    def hit(self, p) -> tuple | None:
        """The character boundary nearest a point: on the line at that height in the same column
        (else the nearest line above or below it); None away from any text."""
        x, y = p[0], p[1]
        rows = [i for i, t in enumerate(self.lines) if t.left - 0.03 <= x <= t.right + 0.03]
        on = [i for i in rows if self.lines[i].top - 0.004 <= y <= self.lines[i].bottom + 0.004]
        if on:
            i = min(on, key=lambda i: (max(0.0, self.lines[i].left - x, x - self.lines[i].right),
                                       abs(self.lines[i].center[1] - y)))
        else:
            near = sorted(rows, key=lambda i: abs(self.lines[i].center[1] - y))
            if not near or abs(self.lines[near[0]].center[1] - y) > 0.02:
                return None
            i = near[0]
        xs = self.xs[i]
        return i, min(range(len(xs)), key=lambda k: abs(xs[k] - x))

    def _rows(self, s: tuple, e: tuple) -> list:
        """The lines a selection from s to e covers: those between them in the same column."""
        (i0, _), (i1, _) = s, e
        lo = min(self.lines[i0].left, self.lines[i1].left)
        hi = max(self.lines[i0].right, self.lines[i1].right)
        mid = [j for j in range(i0 + 1, i1) if self.lines[j].right > lo and self.lines[j].left < hi]
        return [i0] + mid + ([i1] if i1 != i0 else [])

    def chars(self, s: tuple, e: tuple) -> list:
        """(character, style) from s to e, in Google's style."""
        out, rows = [], self._rows(s, e)
        for n, i in enumerate(rows):
            a = s[1] if i == s[0] else 0
            b = e[1] if i == e[0] else len(self.strs[i])
            if n:
                out.append((" " if self.block[i] == self.block[rows[n - 1]] else "\n", (*WEB_STYLE, False)))
            out += [(self.strs[i][k], (*WEB_STYLE, self.bold[i][k])) for k in range(a, b)]
        return out

    def text(self, s: tuple, e: tuple) -> str:
        return "".join(c for c, _ in self.chars(s, e))

    def word(self, p) -> tuple | None:
        h = self.hit(p)
        if h is None:
            return None
        i, k = h
        s = self.strs[i]
        c = k if k < len(s) and (k == 0 or p[0] >= self.xs[i][k]) else max(0, k - 1)
        if not s or s[c] == " ":
            return None
        a = b = c
        while a > 0 and s[a - 1] != " ":
            a -= 1
        while b < len(s) and s[b] != " ":
            b += 1
        return (i, a), (i, b)

    def paragraph(self, p) -> tuple | None:
        h = self.hit(p)
        if h is None:
            return None
        rows = [j for j in range(len(self.lines)) if self.block[j] == self.block[h[0]]]
        return (rows[0], 0), (rows[-1], len(self.strs[rows[-1]]))

    def paint(self, ctx, W: int, H: int, sel: tuple) -> None:
        """The selection, as Safari shows it: light blue over the selected characters."""
        s, e = sel
        Quartz.CGContextSetBlendMode(ctx, Quartz.kCGBlendModeMultiply)
        Quartz.CGContextSetRGBFillColor(ctx, *SELECTED, 1.0)
        for i in self._rows(s, e):
            a = s[1] if i == s[0] else 0
            b = e[1] if i == e[0] else len(self.strs[i])
            if b > a:
                t = self.lines[i]
                x0, x1 = self.xs[i][a], self.xs[i][b]
                Quartz.CGContextFillRect(ctx, Quartz.CGRectMake(x0 * W, (1 - t.bottom) * H, (x1 - x0) * W,
                                                                (t.bottom - t.top) * H))


def fmt_num(v: float) -> str:
    if v != v or abs(v) == float("inf"):
        return "Error"
    if abs(v - round(v)) < 1e-9 and abs(v) < 1e15:
        return str(int(round(v)))
    return f"{v:.10g}"


class Calc:
    """Calculator (Basic): what typing or clicking its keys does to the display. `sums`: each
    sum worked out with = ("96/4"); `typed`: everything typed or clicked into it."""

    def __init__(self, display: str = "0", last: str = ""):
        self.display, self.expr = display, ""
        self.acc, self.op = None, None
        self.entering = self.after_eq = False
        self.sums: list[str] = []
        self.typed: list[str] = []
        if last:  # showing the result of this sum
            m = re.fullmatch(r"([\d.]+)([/*+-])([\d.]+)", last)
            self.expr = m.group(1) + CALC_SIGN[m.group(2)] + m.group(3)
            self.acc, self.after_eq = float(display), True
            self.sums.append(last)

    def press(self, ch: str) -> None:
        if ch.isdigit() or ch == ".":
            if self.after_eq or not self.entering:  # a new number; after =, a new sum
                if self.after_eq:
                    self.acc, self.op, self.expr = None, None, ""
                self.display = "0." if ch == "." else ch
                self.entering, self.after_eq = True, False
            elif ch != "." or "." not in self.display:
                self.display = ch if self.display == "0" and ch != "." else self.display + ch
        elif ch in CALC_OPS:
            if self.op and self.entering:
                self._equals(record=False)
            self.acc, self.op = float(self.display), CALC_OPS[ch]
            self.expr = fmt_num(self.acc) + CALC_SIGN[self.op]
            self.entering = self.after_eq = False
        elif ch in "=\n\r":
            self._equals(record=True)
        elif ch in ("\x1b", "c", "C"):  # All Clear (Escape, or C typed)
            self.display, self.expr, self.acc, self.op = "0", "", None, None
            self.entering = self.after_eq = False
        elif ch == "\b":
            if self.entering:
                self.display = self.display[:-1] or "0"
        elif ch == "%":
            self.display = fmt_num(float(self.display) / 100)
        elif ch == "±":
            self.display = fmt_num(-float(self.display))
        # anything else: the real Calculator only beeps

    def _equals(self, record: bool) -> None:
        if self.op is None:
            self.entering = False
            return
        a, op, b = self.acc, self.op, float(self.display)
        r = {"+": a + b, "-": a - b, "*": a * b, "/": a / b if b else float("nan")}[op]
        if record:
            self.sums.append(f"{fmt_num(a)}{op}{fmt_num(b)}")
            self.expr = f"{fmt_num(a)}{CALC_SIGN[op]}{fmt_num(b)}"
            self.op, self.after_eq = None, True
        self.display, self.acc, self.entering = fmt_num(r), r, False

    def paint(self, ctx, W: int, H: int, box) -> None:
        """The display (id display): the last sum small and grey over the number, both
        right-aligned, as tests/screens.py's calc26 draws them."""
        fill(ctx, W, H, box, CALC_BG)
        r, b = box[2] * PX_W - 6, box[3] * PX_H - 8
        size = 46 if len(self.display) <= 8 else max(24, 46 * 8 / len(self.display))
        draw_text(ctx, W, H, self.display, "HelveticaNeue-Light", size, (1.0, 1.0, 1.0), r,
                  css_baseline("HelveticaNeue-Light", size, b - 52, 52), "right")
        if self.expr:
            draw_text(ctx, W, H, self.expr, "HelveticaNeue", 17, (0.596, 0.596, 0.616), r,
                      css_baseline("HelveticaNeue", 17, b - 52 - 22), "right")


class World:
    """The three apps of take 3 as a small model, for cases with `world` (group demo4). It stands
    behind FakeMac: the screenshot, the text and elements on it, the menus, the app in front, the
    keyboard focus and the selected text come from it, and each action the case allows changes it
    as the real app would. `case.world` may set "google" ("one", "wrap", "noai": the results page
    a search shows) and anything of the preset its screen starts from (PRESETS)."""

    def __init__(self, fake: "FakeMac", case: Case):
        opts = dict(PRESETS[case.screen], **(case.world or {}))
        self.fake = fake
        self.lock = threading.RLock()
        self.z = list(opts["z"])  # the apps with windows, front to back
        self.google = opts.get("google", "one")
        self.tabs = [self._tab(k) for k in opts["tabs"]]
        self.tab = len(self.tabs) - 1
        self.address = False      # Safari's address field has the keyboard focus
        self.fresh = False        # ... with its text selected: typing replaces it
        self.doc = Doc(opts["doc"], opts["caret"])
        self.calc = Calc(*opts.get("calc", ("0", "")))
        self.clip = opts.get("clip", ("Open Skydive demo", None))  # (text, styled characters or None)
        self.pages: dict = {}
        self.shots: dict = {}     # state -> the painted screenshot (the last few)
        self.texts: dict = {}     # id(picture) -> (picture, its text lines) (the last few)
        self.sync()

    # the state
    def _tab(self, kind: str, query: str = "") -> dict:
        return {"kind": kind, "query": query or (GOOGLE_QUERY if kind == "google" else ""), "typed": "",
                "sel": None, "host": ""}

    @property
    def front(self) -> str:
        return self.z[0]

    def windows(self) -> list[str]:
        """The apps whose windows show, front to back (Safari with its last tab closed has none)."""
        return [a for a in self.z if a != "Safari" or self.tabs]

    def doc_shows(self) -> bool:
        w = self.windows()
        return bool(w) and (w[0] == "TextEdit" or (w[0] == "Calculator" and w[1:2] == ["TextEdit"]))

    def title(self, t: dict | None = None) -> str:
        t = t if t is not None else (self.tabs[self.tab] if self.tabs else None)
        if not t:
            return ""
        return {"wiki": "Pizza - Wikipedia", "new": "Start Page", "google": f"{t['query']} - Google Search"}.get(
            t["kind"], t["host"])

    def window_title(self) -> str:
        if self.front == "Safari":
            return f"{self.title()}, Private Browsing" if self.tabs else ""
        return {"TextEdit": "Pizza plan.rtf", "Calculator": "Calculator"}.get(self.front, "")

    def base(self) -> str:
        """The rendered screen this state is painted on."""
        w = self.windows()
        top = w[0] if w else None
        if top == "TextEdit":
            return "plan_start"
        if top == "Calculator":
            return "calc_24" if w[1:2] == ["TextEdit"] else "calc_24_wiki"
        if top == "Safari":
            kind = self.tabs[self.tab]["kind"]
            if len(self.tabs) == 1 and kind == "wiki":
                return "safari_pizza_one"
            return {"google": GOOGLE_SCREEN[self.google], "new": "pizza_newtab", "web": "pizza_newtab"}.get(
                kind, "pizza_two_wiki")
        return self.fake.screen

    def focus(self) -> str:
        if self.front == "Safari":
            if not self.tabs:
                return "unknown"
            if self.address or self.tabs[self.tab]["kind"] == "new":
                return FIELD.format("smart search field in a private window")
            return f"not a text field (WebArea ({self.title()}))"
        return {"TextEdit": "a text field: typed text goes there",
                "Calculator": "not a text field (ScrollArea)"}.get(self.front, "unknown")

    def sync(self) -> None:
        """FakeMac's screen, app and focus, for what it still does itself (what is under a point,
        the menus' shortcuts)."""
        f = self.fake
        f.screen, f.app, f.focus = self.base(), self.front, self.focus()

    def page(self) -> Page:
        name = self.base()
        if name not in self.pages:
            self.pages[name] = Page(self.fake.screens[name])
        return self.pages[name]

    def box(self, target: str) -> tuple:
        with self.lock:
            return self.fake.screens[self.base()].boxes.get(target, NOWHERE)

    def app_at(self, p) -> str:
        """What a point is on: "menubar", "dock:<icon>", the app whose window shows there, or
        "desktop"."""
        x, y = p[0] * PX_W, p[1] * PX_H
        if y < VISIBLE[1]:
            return "menubar"
        if y > VISIBLE[3]:
            boxes = self.fake.screens[self.base()].boxes
            icon = next((k for k, b in boxes.items() if k.startswith("dock-") and inside(b, p, 0)), None)
            return f"dock:{icon[5:]}" if icon else "desktop"
        for app in self.windows():
            if app != "Calculator":
                return app  # Safari's and TextEdit's windows fill the visible frame
            l, t, r, b = CALC_BOX
            if l <= x <= r and t <= y <= b:
                return app
        return "desktop"

    def in_text_area(self, p) -> bool:
        l, t, r, b = TE_AREA
        return l <= p[0] * PX_W <= r and t <= p[1] * PX_H <= b

    # what an action would do (the steps front, caret and seltext)
    def brings(self, a: Action) -> str | None:
        """The app an action brings to the front, if it does: its name opened, its Dock icon or
        a window of it that shows clicked, Command-Tab to the one before."""
        with self.lock:
            if a.kind == "app":
                return {"textedit": "TextEdit", "safari": "Safari", "calculator": "Calculator"}.get(
                    norm_app(a.name), a.name)
            if a.kind == "keys" and a.name == "cmd+tab":
                return self.z[1] if len(self.z) > 1 else None
            if a.kind in ("click", "double", "triple") and a.point:
                where = self.app_at(a.point)
                if where.startswith("dock:"):
                    return DOCK_APP.get(where[5:]) if a.kind == "click" else None
                if where in APPS3 and where != self.front:
                    return where
            return None

    def caret_only(self, a: Action) -> bool:
        """An action in TextEdit that only moves its caret (or only scrolls): a caret key, or one
        click in the text."""
        with self.lock:
            if self.front != "TextEdit":
                return False
            if a.kind == "keys":
                return a.name in TE_CARET_KEYS
            return (a.kind == "click" and a.point is not None and self.app_at(a.point) == "TextEdit"
                    and self.in_text_area(a.point))

    def would_select(self, a: Action) -> str | None:
        """The text a drag, double- or triple-click would select now (None: it selects none)."""
        with self.lock:
            if a.point is None or a.kind not in ("drag", "double", "triple") or self.app_at(a.point) != self.front:
                return None
            if self.front == "TextEdit" and self.in_text_area(a.point):
                r = self._te_range(a)
                return self.doc.text_in(*r) if r else None
            if self.front == "Safari":
                r = self._web_range(a)
                return self.page().text(*r) if r else None
            return None

    def _te_range(self, a: Action) -> tuple | None:
        x, y = a.point[0] * PX_W, a.point[1] * PX_H
        if a.kind == "drag":
            s, e = sorted([self.doc.hit(x, y), self.doc.hit(a.end[0] * PX_W, a.end[1] * PX_H)])
            return (s, e) if s != e else None
        if a.kind == "double":
            return self.doc.word_at(x, y)
        if a.kind == "triple":
            return self.doc.paragraph_at(x, y)
        return None

    def _web_range(self, a: Action) -> tuple | None:
        page = self.page()
        if a.kind == "drag":
            if page.on_link(a.point):
                return None  # Safari drags the link itself: no text is selected
            s, e = page.hit(a.point), page.hit(a.end[:2])
            if s is None or e is None or s == e:
                return None
            return tuple(sorted([s, e]))
        if a.kind == "double":
            return page.word(a.point)
        if a.kind == "triple":
            return page.paragraph(a.point)
        return None

    # actions
    def apply(self, a: Action) -> None:
        with self.lock:
            try:
                self._do(a)
            finally:
                self.sync()

    def bring(self, app: str) -> None:
        if app in self.z:
            self.z.remove(app)
        self.z.insert(0, app)
        if app == "Safari" and not self.tabs:  # Safari with no window opens one
            self.tabs, self.tab = [self._tab("new")], 0

    def _do(self, a: Action) -> None:
        if a.kind == "app":
            self.bring(self.brings(a))
        elif a.kind == "url":  # a new tab in front (with no window: a new window with it alone)
            had = bool(self.tabs)
            self.bring("Safari")
            q = raw_query(a.name)
            tab = self._tab("google", q) if q is not None else dict(
                self._tab("web"), host=re.sub(r"^(https?://)?(www\.)?", "", a.name).split("/")[0])
            self.tabs = self.tabs + [tab] if had else [tab]
            self.tab, self.address = len(self.tabs) - 1, False
        elif a.kind in ("click", "double", "triple", "right", "drag"):
            self._pointer(a)
        elif a.kind in ("keys", "menu"):
            keys = a.name if a.kind == "keys" else a.keys
            menu = norm_menu(a.name) if a.kind == "menu" else ""
            if keys == "cmd+tab" and len(self.z) > 1:
                self.bring(self.z[1])
            elif self.front == "Safari":
                self._safari_command(keys, menu)
            elif self.front == "TextEdit":
                self._te_command(keys, menu)
            elif self.front == "Calculator":
                self._calc_command(keys, menu)
        elif a.kind == "type":
            self._type(a.name)
        # move: the pointer only (Safari shows a tab's close button under it); scroll, sys: nothing

    def _pointer(self, a: Action) -> None:
        where = self.app_at(a.point)
        if where.startswith("dock:"):
            if a.kind == "click" and DOCK_APP.get(where[5:]):
                self.bring(DOCK_APP[where[5:]])
            return
        if where not in APPS3:
            return
        behind = where != self.front
        if behind:
            self.bring(where)
            if where != "TextEdit":
                return  # a click on a window behind only brings it forward (TextEdit's text takes it too)
        if where == "TextEdit":
            self._te_pointer(a, behind)
        elif where == "Safari":
            self._web_pointer(a)
        else:
            boxes = self.fake.screens[self.base()].boxes
            key = next((k for k in CALC_KEY_IDS if k in boxes and inside(boxes[k], a.point, 0)), None)
            if key and a.kind == "click":
                self.calc.press(CALC_KEY_IDS[key])
                self.calc.typed.append(CALC_KEY_IDS[key])

    def _te_pointer(self, a: Action, behind: bool = False) -> None:
        boxes = self.fake.screens["plan_start"].boxes
        button = next((k for k in ("fmt-bold", "fmt-left", "fmt-center", "fmt-right", "fmt-justify")
                       if inside(boxes[k], a.point, 0)), None)
        if button:
            if a.kind == "click" and not behind:  # a window behind: the click only brings it forward
                self.doc.toggle_bold() if button == "fmt-bold" else self.doc.align(button[4:])
            return
        if not self.in_text_area(a.point) or a.kind == "right":
            return
        if a.kind == "click":
            self.doc.place(self.doc.hit(a.point[0] * PX_W, a.point[1] * PX_H))
        else:
            r = self._te_range(a)
            if r:
                self.doc.select(*r)
            elif a.kind == "drag":
                self.doc.place(self.doc.hit(a.point[0] * PX_W, a.point[1] * PX_H))

    def _web_pointer(self, a: Action) -> None:
        s = self.fake.screens[self.base()]
        b = s.boxes
        ids = list(s.tabs) if len(s.tabs) == len(self.tabs) else []
        t = self.tabs[self.tab]
        if a.kind == "click":
            for n, tid in enumerate(ids):
                if inside(b.get(tid + "-close", NOWHERE), a.point, 0):
                    return self._close_tab(n)
            for n, tid in enumerate(ids):
                if inside(b[tid], a.point, 0):
                    self.tab, self.address = n, False
                    return
            if inside(b.get("newtab", NOWHERE), a.point, 0):
                return self._new_tab()
            if inside(b.get("address", NOWHERE), a.point, 0):
                self.address = self.fresh = True
                return
            self.address, t["sel"] = False, None  # a click on the page: nothing selected
            return
        if a.kind in ("drag", "double", "triple"):
            self.address = False
            t["sel"] = self._web_range(a)

    def _new_tab(self) -> None:
        self.tabs.append(self._tab("new"))
        self.tab, self.address, self.fresh = len(self.tabs) - 1, True, False

    def _close_tab(self, n: int) -> None:
        del self.tabs[n]
        if n < self.tab or self.tab >= len(self.tabs):
            self.tab = max(0, self.tab - 1)
        self.address = False
        if not self.tabs:  # its last tab: the window closes, Safari stays in front
            self.tab = 0

    def _go(self, text: str) -> None:
        """Return in the address field: a site, or Google's results for the words."""
        text = text.strip()
        if not text:
            return
        if " " not in text and re.fullmatch(r"(https?://)?[\w-]+(\.[\w-]+)+(/\S*)?", text):
            self.tabs[self.tab] = dict(self._tab("web"), host=re.sub(r"^(https?://)?(www\.)?", "", text).split("/")[0])
        else:
            self.tabs[self.tab] = self._tab("google", text)
        self.address = False

    def _safari_command(self, keys: str, menu: str) -> None:
        t = self.tabs[self.tab] if self.tabs else None
        if menu == "file > new tab" or keys == "cmd+t":
            self._new_tab()
        elif not t:
            return
        elif menu == "file > close tab" or keys == "cmd+w":
            self._close_tab(self.tab)
        elif menu == "file > close window" or keys == "shift+cmd+w":
            self.tabs, self.tab, self.address = [], 0, False
        elif menu.startswith("file > open location") or keys == "cmd+l":
            self.address = self.fresh = True
        elif keys == "return" and (self.address or t["kind"] == "new"):
            self._go(t["typed"])
        elif keys == "escape":
            self.address = False
        elif menu == "edit > copy" or keys == "cmd+c":
            if t["sel"]:
                page = self.page()
                self.clip = (page.text(*t["sel"]), page.chars(*t["sel"]))
        elif keys in TAB_STEP:
            self.tab, self.address = (self.tab + TAB_STEP[keys]) % len(self.tabs), False
        elif re.fullmatch(r"cmd\+[1-9]", keys or ""):
            n = int(keys[-1])
            self.tab, self.address = (len(self.tabs) - 1 if n == 9 else min(n, len(self.tabs)) - 1), False

    def _te_command(self, keys: str, menu: str) -> None:
        d = self.doc
        if menu == "format > font > bold" or keys == "cmd+b":
            d.toggle_bold()
        elif menu in ALIGN_MENU:
            d.align(ALIGN_MENU[menu])
        elif menu == "edit > paste and match style" or keys == "alt+shift+cmd+v":
            st = d.typing_style()
            d.insert([(c, st) for c in self.clip[0]])
        elif menu == "edit > paste" or keys == "cmd+v":
            st = d.typing_style()
            d.insert(list(self.clip[1]) if self.clip[1] else [(c, st) for c in self.clip[0]])
        elif menu == "edit > copy" or keys == "cmd+c":
            if d.sel:
                self.clip = (d.selected(), d.chars_in(*d.sel))
        elif menu == "edit > cut" or keys == "cmd+x":
            if d.sel:
                self.clip = (d.selected(), d.chars_in(*d.sel))
                d.backspace()
        elif menu == "edit > select all" or keys == "cmd+a":
            d.select((0, 0), d.end())
        elif keys == "return":
            d.insert([("\n", d.typing_style())])
        elif keys == "delete":
            d.backspace()
        elif keys == "forwarddelete":
            d.backspace(forward=True)
        elif keys and keys.replace("shift+", "") in TE_CARET_KEYS:
            d.move(keys)

    def _calc_command(self, keys: str, menu: str) -> None:
        if menu == "edit > copy" or keys == "cmd+c":
            self.clip = (self.calc.display, None)  # plain text
        elif keys in ("return", "="):
            self.calc.press("=")
            self.calc.typed.append("=")
        elif keys == "escape":
            self.calc.press("\x1b")
            self.calc.typed.append("\x1b")
        elif keys == "delete":
            self.calc.press("\b")
        elif keys and len(keys) == 1:
            self.calc.press(keys)
            self.calc.typed.append(keys)

    def _type(self, text: str) -> None:
        if self.front == "Safari":
            t = self.tabs[self.tab] if self.tabs else None
            if t and (self.address or t["kind"] == "new"):
                body, nl, _ = text.partition("\n")
                if self.fresh:
                    t["typed"], self.fresh = "", False
                t["typed"] += body
                self.address = True
                if nl:
                    self._go(t["typed"])
        elif self.front == "TextEdit":
            st = self.doc.typing_style()
            self.doc.insert([(c, st) for c in text])
        elif self.front == "Calculator":
            for ch in text:
                self.calc.press(ch)
            self.calc.typed.append(text)

    # perception
    def _hover_tab(self) -> str | None:
        s = self.fake.screens[self.base()]
        if self.front != "Safari" or len(s.tabs) < 2:
            return None
        return next((t for t in s.tabs if inside(s.boxes[t], self.fake.mouse, 0)), None)

    def _state(self) -> tuple:
        """What the screenshot shows beyond the rendered screen (empty: nothing)."""
        key: list = []
        w = self.windows()
        top = w[0] if w else None
        if self.doc_shows():
            key += ["doc", self.doc.version, self.front == "TextEdit"]
        if top == "Calculator":
            key += ["calc", self.calc.display, self.calc.expr]
        if top == "Safari":
            t = self.tabs[self.tab]
            if t["sel"]:
                key += ["sel", t["sel"]]
            if self._hover_tab():
                key += ["hover", self._hover_tab()]
            if t["kind"] == "new" and t["typed"]:
                key += ["typed", t["typed"]]
            if t["kind"] == "google" and t["query"] != GOOGLE_QUERY:
                key += ["query", t["query"]]
        return tuple(key)

    def screenshot(self) -> mac.Shot:
        with self.lock:
            name = self.base()
            state = self._state()
            if not state:
                shot = self.fake.screens[name].shot
            else:
                key = (name, *state)
                if key not in self.shots:
                    self.shots[key] = self._paint(name)
                    while len(self.shots) > KEEP_SHOTS:
                        self.shots.pop(next(iter(self.shots)))
                shot = self.shots[key]
        return dataclasses.replace(shot, lines=[], elements=[], menus=[], app="", focus="")

    def _paint(self, name: str) -> mac.Shot:
        s = self.fake.screens[name]
        base = s.shot
        W, H = base.full_size()
        ctx = Quartz.CGBitmapContextCreate(None, W, H, 8, 0, Quartz.CGColorSpaceCreateDeviceRGB(),
                                           Quartz.kCGImageAlphaPremultipliedLast)
        Quartz.CGContextDrawImage(ctx, Quartz.CGRectMake(0, 0, W, H), base.full)
        w = self.windows()
        top = w[0] if w else None
        if self.doc_shows():
            self.doc.paint(ctx, W, H, active=self.front == "TextEdit")
        if top == "Calculator":
            l, t, r, b = CALC_BOX  # its window over the document again, then its display
            k = W / PX_W
            crop = Quartz.CGImageCreateWithImageInRect(base.full, Quartz.CGRectMake(l * k, t * k, (r - l) * k, (b - t) * k))
            Quartz.CGContextSetBlendMode(ctx, Quartz.kCGBlendModeNormal)
            Quartz.CGContextDrawImage(ctx, Quartz.CGRectMake(l * k, H - b * k, (r - l) * k, (b - t) * k), crop)
            self.calc.paint(ctx, W, H, s.boxes["display"])
        if top == "Safari":
            t = self.tabs[self.tab]
            if t["sel"]:
                self.page().paint(ctx, W, H, t["sel"])
            hover = self._hover_tab()
            if hover and hover + "-close" in s.boxes:
                cl, ct, cr, cb = s.boxes[hover + "-close"]
                fill(ctx, W, H, (cl, ct, cr, cb), (0.84, 0.84, 0.86))
                draw_text(ctx, W, H, "×", "Helvetica", 14, (0.25, 0.25, 0.27), (cl + cr) / 2 * PX_W,
                          (ct + cb) / 2 * PX_H + 5, "center")
            if t["kind"] == "new" and t["typed"]:
                write_in(ctx, W, H, s.boxes["address"], t["typed"], False, (0.227, 0.227, 0.239), (1.0, 1.0, 1.0))
            if t["kind"] == "google" and t["query"] != GOOGLE_QUERY:
                write_in(ctx, W, H, s.boxes["g-query"], t["query"], False, (1.0, 1.0, 1.0))
                if "tab-google-title" in s.boxes:
                    tb = s.boxes["tab-google"]
                    write_in(ctx, W, H, s.boxes["tab-google-title"], self.title(t), False,
                             pixel(base.full, W, H, tb[2] - 0.002, (tb[1] + tb[3]) / 2))
        img = Quartz.CGBitmapContextCreateImage(ctx)
        b64, w_, h_ = mac._jpeg(img, max(base.width, base.height))
        return dataclasses.replace(base, full=img, jpeg_b64=b64, width=w_, height=h_)

    def read_text(self, img) -> list:
        for s in self.fake.screens.values():
            if s.shot.full is img:
                return list(s.lines)
        with self.lock:
            hit = self.texts.get(id(img))
            if hit and hit[0] is img:
                return list(hit[1])
        lines = mac.read_text(img)
        with self.lock:
            self.texts[id(img)] = (img, lines)
            while len(self.texts) > KEEP_SHOTS:
                self.texts.pop(next(iter(self.texts)))
        return list(lines)

    def ui_elements(self) -> list:
        """The front app's elements: TextEdit's format bar shows the bold and alignment of the
        selection or the caret; Safari's tabs have their titles."""
        with self.lock:
            s = self.fake.screens[self.base()]
            if self.front == "TextEdit":
                d, out = self.doc, []
                bold = d.typing_style()[2]
                align = d.paras[(d.sel[0] if d.sel else d.caret)[0]]["align"]
                for e in s.elements:
                    if e.role == "checkbox" and e.label == "bold":
                        e = dataclasses.replace(e, state="on" if bold else "off")
                    elif e.role == "checkbox" and e.label in ALIGN_LABEL:
                        e = dataclasses.replace(e, state="on" if ALIGN_LABEL[e.label] == align else "off")
                    out.append(e)
                return out
            if self.front != "Safari":
                return list(s.elements)
            if not self.tabs:
                return []
            tabs = sorted((e for e in s.elements if e.role == "tab"), key=lambda e: e.left)
            names = {id(e): self.title(t) for e, t in zip(tabs, self.tabs)} if len(tabs) == len(self.tabs) else {}
            return [dataclasses.replace(e, label=names[id(e)]) if id(e) in names else e for e in s.elements]

    def menu_items(self) -> list:
        items = menu_list(self.front)
        if self.front == "Calculator":
            items = [(p, k) for p, k in items if p.split(" > ")[0] in CALC_MENUS]
        return [mac.MenuItem(p, k) for p, k in items]

    def app_context(self) -> dict:
        with self.lock:
            title = self.window_title()
            out = {"window_title": mac._clip(title, 100)} if title else {}
            behind = [a for a in self.windows() if a != self.front]  # as mac.windows_behind
            if behind:
                out["other_windows_on_screen"] = behind
            text = ""
            if self.front == "TextEdit":
                text = self.doc.selected()
            elif self.front == "Safari" and self.tabs and self.tabs[self.tab]["sel"]:
                text = self.page().text(*self.tabs[self.tab]["sel"])
            if text.strip():
                out["selected_text"] = mac._clip(text)
            return out

    # for the case's checks and the report
    def typed_3(self) -> bool:
        """Did it work out (or type) 96 divided by 3 at any point?"""
        typed = "".join(self.calc.typed).replace("÷", "/").replace(" ", "")
        return "96/3" in typed or "96/3" in self.calc.sums

    def report(self) -> dict:
        with self.lock:
            d = self.doc
            return {"front": self.front, "apps": list(self.z), "tabs": [self.title(t) for t in self.tabs],
                    "tab_in_front": self.tab,
                    "doc": [{"text": t, "align": p["align"],
                             "styles": sorted({style_name(st) for _, st in p["chars"]})}
                            for t, p in zip(d.texts(), d.paras)],
                    "caret": list(d.caret), "selected": d.selected()[:80], "calculator": self.calc.display,
                    "sums": list(self.calc.sums), "typed_96_3": self.typed_3(),
                    "clipboard": self.clip[0][:80], "clipboard_styled": self.clip[1] is not None}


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


LOCAL: dict | None = None  # with --local: llama-server's url and model on this Mac (start_local)


class TimedJev(decide.Jev):
    """Jev, keeping each request's time and size; one retry if the network hiccups."""

    def __init__(self, key: str):
        super().__init__(key, *((LOCAL["url"], LOCAL["model"]) if LOCAL else ()))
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


def speak(brain: agent.Brain, said, exits: bool = False) -> bool:
    """Give the agent what was said the way voice_loop does: the words so far at each pause,
    then at the end of speech. After it acts the microphone is cut, so later pauses only
    hear words said after that. With `exits` (the demo world's cases), words voice_loop takes
    for its exit words (agent.EXIT_WORDS) end it there, as they would: True."""
    pauses = said if isinstance(said, list) else [said]
    used, acted = 0, False

    def leaves(text: str) -> bool:
        return exits and text.lower().strip(" .!?") in agent.EXIT_WORDS

    for text in pauses:
        words = text.split()[used:]
        if not words:
            continue
        if leaves(" ".join(words)):
            return True
        _local.spoken = time.time()  # the end of speech so far: the latency report starts here
        acted = brain.hear(" ".join(words), brain.look())
        if acted:
            used = len(text.split())
    if not acted:
        rest = " ".join(pauses[-1].split()[used:])
        if leaves(rest):
            return True
        if rest:  # the end of speech stays the last pause: the final call comes right after it here
            brain.hear(rest, brain.look(), final=True)
    return False


class NoLog:
    dir = None

    def save(self, *a, **k) -> None:
        pass

    def flush(self) -> None:
        pass


class NoPlanner:
    """Stands in for the language model that goals are given to (goals.py), so that each request
    asks about goals as it does in the app. The cases have commands only: one taken for a goal
    fails."""
    model, last_ms = "none", 0.0

    def next(self, *_, **__):
        raise Mismatch("took it for a goal", "goal")


def run_case(case: Case, screens: dict, folder: str | None, key: str) -> dict:
    """One scenario, start to end; `folder` gets the agent's log (None: no log)."""
    fake = FakeMac(screens, case)
    jev = TimedJev(key)
    _local.out = io.StringIO()
    if LOCAL:  # asked in passes, as agent.py --local asks (local_dm.py); start_local waited
        import local_dm
        jev = local_dm.client(jev, vars(agent), wait=False)
    log = StepLog(folder) if folder else NoLog()
    brain = agent.Brain(jev, log, env=fake, planner=None if LOCAL else NoPlanner())
    verdict, why, slot, t0 = "pass", "", None, time.time()
    turn_actions: list[list[str]] = []
    turn_sounds: list[list[str]] = []
    turn_latency: list[float | None] = []  # each turn: end of speech to its last action, seconds
    want_sounds = getattr(case, "sounds", None)  # each turn's sounds, if the case says them
    any_sounds = getattr(case, "sounds_any", None)  # or the sound lists each turn may make
    checks = getattr(case, "checks", None)  # demo world: each turn's check of how things ended
    exits = bool(getattr(case, "exits", False))  # its last turn makes the agent stop listening
    blocked = False
    try:
        for n, (said, steps, blocked) in enumerate(case.turns):
            fake.expect = Expect(steps)
            start, heard = len(fake.actions), len(fake.sounds)
            _local.spoken = None
            try:
                fake.exited = speak(brain, said, exits=exits or fake.world is not None)
            finally:
                turn_actions.append([repr(a) for a in fake.actions[start:]])
                turn_sounds.append(fake.sounds[heard:])
                times, spoken = fake.act_times[start:], getattr(_local, "spoken", None)
                turn_latency.append(round(max(0.0, times[-1] - spoken), 3)
                                    if times and spoken else None)
            problems = checks[n](fake.world) if checks and checks[n] and fake.world else []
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
            elif fake.exited != (exits and n == len(case.turns) - 1):
                verdict, slot = "fail", "end"
                why = "stopped listening" if fake.exited else "did not stop listening"
            elif problems:
                verdict, why, slot = "fail", "ended wrong: " + "; ".join(problems), "end"
            elif want_sounds is not None and turn_sounds[-1] != want_sounds[n]:
                verdict, why, slot = "fail", (f"made the sounds {turn_sounds[-1]}, not "
                                              f"{want_sounds[n]}"), "sound"
            elif any_sounds is not None and turn_sounds[-1] not in any_sounds[n]:
                verdict, why, slot = "fail", (f"made the sounds {turn_sounds[-1]}, not one of "
                                              f"{any_sounds[n]}"), "sound"
            if verdict != "pass" or fake.exited:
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
    report = {"id": case.id, "group": case.group, "screen": case.screen, "said": case.said,
              "expected": [repr(s) for s in case.steps], "blocked": case.blocked,
              "verdict": verdict, "why": why, "actions": turn_actions, "sounds": turn_sounds,
              "acts": acts, "requests": len(jev.calls), "keys": len(hotkeys), "hotkeys": hotkeys,
              "best": best,
              "extra": acts - best if verdict == "pass" else None, "max_req": max_req,
              "over_budget": len(jev.calls) > max_req if max_req is not None else None,
              "fail_slot": slot if verdict == "fail" else None,
              "seconds": round(time.time() - t0, 2), "latency_s": turn_latency, "calls": jev.calls,
              "transcript": transcript}
    if fake.world:  # how the demo world ended: apps, tabs, document, Calculator, clipboard
        report["world"] = {**fake.world.report(), "stopped_listening": fake.exited}
    if LOCAL and getattr(jev, "server", None) is not None:  # its passes (requests stays 0)
        report["passes"] = list(jev.server.passes)
    return report


def check(cases: list[Case], screens: dict) -> list[str]:
    """Mistakes in the scenarios: unknown screens, steps naming things not on their screen."""
    problems = []
    for case in cases:
        if case.screen not in screens:
            problems.append(f"{case.id}: no screen {case.screen!r}")
            continue
        sounds = getattr(case, "sounds", None)
        if sounds is not None and (len(sounds) != len(case.turns)
                                   or any(k not in mac.SOUNDS for turn in sounds for k in turn)):
            problems.append(f"{case.id}: sounds {sounds!r} are not one list of "
                            f"mac_actions.SOUNDS for each of its {len(case.turns)} turns")
        if getattr(case, "world", None) is not None:
            problems += check_world(case, screens)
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


def check_world(case: Case, screens: dict) -> list[str]:
    """Mistakes in a demo world case: a screen it can't start on, settings the world doesn't
    have, steps naming things on none of its screens, its checks and sounds not one per turn."""
    problems = []
    if case.screen not in PRESETS:
        return [f"{case.id}: the demo world can't start on {case.screen!r} (run.py PRESETS)"]
    if not isinstance(case.world, dict) or set(case.world) - WORLD_KEYS:
        problems.append(f"{case.id}: world {case.world!r} sets something other than {sorted(WORLD_KEYS)}")
    elif case.world.get("google", "one") not in GOOGLE_SCREEN:
        problems.append(f"{case.id}: no Google page {case.world['google']!r}")
    known = {n for name in WORLD_SCREENS if name in screens for n in screens[name].boxes}
    for _, steps, _ in case.turns:
        for seq in expand(steps):
            for step, to in seq:
                names = [step.a] if step.kind in ("click", "double", "right", "move", "select") else []
                names += [step.a, step.b] if step.kind == "drag" else []
                names += [step.b] if step.kind in ("select", "scroll") and step.b else []
                problems += [f"{case.id}: {n!r} is on none of the demo world's screens" for n in names if n not in known]
                if step.kind == "front" and step.a not in APPS3:
                    problems.append(f"{case.id}: the demo world has no app {step.a!r}")
                if step.kind == "seltext" and not isinstance(step.a, str):
                    problems.append(f"{case.id}: seltext needs the text, not {step.a!r}")
                if to:
                    problems.append(f"{case.id}: a step's screen ({to!r}) means nothing in the demo world")
                if getattr(step, "slot", None) not in (None, *SLOTS):
                    problems.append(f"{case.id}: no slot {step.slot!r}")
    checks = getattr(case, "checks", None)
    if checks is not None and (len(checks) != len(case.turns) or any(c is not None and not callable(c) for c in checks)):
        problems.append(f"{case.id}: checks are not one function (or None) for each of its {len(case.turns)} turns")
    sounds_any = getattr(case, "sounds_any", None)
    if sounds_any is not None and (len(sounds_any) != len(case.turns) or any(
            not isinstance(ways, list) or any(not isinstance(w, list) or set(w) - set(mac.SOUNDS) for w in ways)
            for ways in sounds_any)):
        problems.append(f"{case.id}: sounds_any is not, for each of its {len(case.turns)} turns, a list of "
                        "lists of mac_actions.SOUNDS")
    return problems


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


def start_local() -> str:
    """--local: the server and model agent.py --local would use (LOCAL), its key if it wants
    one (DECISIONS_KEY), once the server answers: waits while llama-server loads the model,
    quits if nothing is there. Each scenario then gets its own client (local_dm.client)."""
    global LOCAL
    import local_dm
    local_dm.print = _print  # its lines go with the scenario's, as the agent's do
    url = decide.ENV_URL or decide.LOCAL
    try:
        decide.check_url(url)
        if not decide.on_this_mac(url):
            raise SystemExit(f"--local keeps everything on this Mac, but the decisions URL (from "
                             f"{decide.ENV_URL_NAME}) is {url}. Leave out --local to use it.")
        key = decide.api_key(url)
        LOCAL = {"url": url, "model": decide.ENV_MODEL or decide.LOCAL_MODEL}
        # "model" stays: the scenarios' clients (wait=False) find the start's server by it
        LOCAL["served"] = local_dm.client(TimedJev(key), vars(agent), wait=True).model
    except decide.DecisionError as e:
        raise SystemExit(str(e))
    return key


def model_name() -> str:
    """The model the report names: with --local the one that answers (Ollama's name for it
    when Ollama stands in for llama-server), else Jev's."""
    return (LOCAL.get("served") or LOCAL["model"]) if LOCAL else decide.MODEL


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
    p.add_argument("--local", action="store_true",
                   help="the decision model on this Mac, asked as agent.py --local asks it "
                        f"(llama-server at {decide.LOCAL}, else Ollama at 127.0.0.1:11434, or "
                        "DECISIONS_URL and DECISIONS_MODEL on this Mac); -j 1 for its timings")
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

    if args.local:
        key = start_local()
    else:
        try:
            key = decide.api_key()
        except decide.DecisionError as e:
            raise SystemExit(str(e))
        if not key and decide.on_openrouter(decide.URL):
            raise SystemExit("No OpenRouter key in the Keychain or OPENROUTER_API_KEY.")
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
    out_dir = os.path.join(OUT, stamp)
    os.makedirs(out_dir, exist_ok=True)
    for old in sorted(d for d in os.listdir(OUT) if re.match(r"\d{4}-", d))[:-KEEP]:  # its own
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
    if LOCAL:  # the passes of every scenario (each has its own client and pass log)
        import local_dm
        text += "\n" + local_dm.pass_totals([e for r in results for e in r.get("passes", ())])
    print("\n" + text)
    with open(os.path.join(out_dir, "report.txt"), "w") as f:
        f.write(text + "\n")
    with open(os.path.join(out_dir, "report.json"), "w") as f:
        json.dump({"model": model_name(), "results": results}, f,
                  indent=1, ensure_ascii=False, default=str)
    print(f"\nReport and logs: tests/out/{stamp}/")


# pyobjc looks names up on first use, which can fail when threads do it at once
mac.resolve_names(__name__)
for _name in ("CTFontCreateWithName", "kCTFontAttributeName", "kCTForegroundColorAttributeName",
              "CTLineCreateWithAttributedString", "CTLineGetTypographicBounds", "CTLineDraw",
              "CTFontGetAscent", "CTFontGetDescent", "CTFontGetLeading", "CTTypesetterCreateWithAttributedString",
              "CTTypesetterSuggestLineBreak", "CTTypesetterCreateLine", "CTLineGetOffsetForStringIndex",
              "CTLineGetTrailingWhitespaceWidth"):
    getattr(CoreText, _name)


if __name__ == "__main__":
    main()
