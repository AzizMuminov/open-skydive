"""Foreground Mac actions: look at the screen, open apps, click, type, press keys, scroll.

Everything happens in front of you: apps are brought to the front, the real mouse
pointer moves and clicks, and keystrokes go to the app in front.

The app you run this from (Terminal, iTerm, or Claude for its terminal panel) needs, in
System Settings > Privacy & Security:
    Screen Recording  to take screenshots
    Accessibility     to click and type
"""

from __future__ import annotations

import base64
import glob
import json
import math
import os
import plistlib
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

import ApplicationServices as AX
import Foundation
import Quartz
import Vision

from overlay import GLIDE_S, beside

# ---------------------------------------------------------------- permissions


def accessibility_ok() -> bool:
    return bool(AX.AXIsProcessTrusted())


def screen_recording_ok() -> bool:
    return bool(Quartz.CGPreflightScreenCaptureAccess())


LANDS_S = 0.15   # s: so long it may take until a click or a key has had its effect


class Halted(RuntimeError):
    """A move that waited, and wasn't made any more."""


class Hands:
    """The agent's hands, which can be told to be still. While the person has the Mac app's menu or field open, a click
    would take the keyboard away from it, and what the agent types would land in it: whoever clicks, types, opens or
    looks then, waits. A move that waits hasn't begun: if what is under way is stopped meanwhile, it isn't made."""

    def __init__(self) -> None:
        self.held: frozenset[str] = frozenset()  # for whom they are still,
        self.free_at = 0.0                       # and until when after that
        self.moved = 0.0                         # when the last click or key went out
        self.given_up = lambda: False            # whether what is under way was stopped (agent.Brain)
        self._change = threading.Condition()

    def hold(self, who: str, still: bool, back: float = 0.0) -> None:
        """For `who`, from when this returns until it is taken back. They are free when nobody holds them, and `back` s
        after that."""
        with self._change:
            self.held = self.held | {who} if still else self.held - {who}
            if not still:
                self.free_at = max(self.free_at, time.monotonic() + back)
            self._change.notify_all()
        while still and (left := self.moved + LANDS_S - time.monotonic()) > 0:  # (a drag that has begun goes on to its end)
            time.sleep(left)

    def wake(self) -> None:
        """Something was stopped: whoever waits looks whether it was that."""
        with self._change:
            self._change.notify_all()

    def free(self) -> bool:
        """Waits until they are. False: what is under way was stopped meanwhile."""
        if not self.held and time.monotonic() >= self.free_at:
            return True
        with self._change:
            while (self.held or time.monotonic() < self.free_at) and not self.given_up():
                self._change.wait(None if self.held else max(0.0, self.free_at - time.monotonic()))
            return not self.given_up()

    def move(self, goes_on: bool = False) -> None:
        """Before each move, and each part of one (goes_on: it has begun)."""
        if not goes_on and not self.free():
            raise Halted("it was stopped")
        self.moved = time.monotonic()


HANDS = Hands()


def _need_ax() -> None:
    if not accessibility_ok():
        raise PermissionError("Accessibility permission is missing, so clicks and keys are "
                              "blocked (System Settings > Privacy & Security > Accessibility).")


# ---------------------------------------------------------------- apps

APP_DIRS = ["/Applications", "/System/Applications", "/System/Applications/Utilities",
            "/Applications/Utilities", os.path.expanduser("~/Applications")]


def _run(*cmd: str) -> str:
    return subprocess.run(cmd, capture_output=True, text=True).stdout.strip()


def find_app_paths(query: str) -> list[str]:
    """Installed apps whose name contains `query`, shortest names first."""
    q = "".join(ch for ch in query if ch not in '"*\\')
    paths = _run("mdfind", f'kMDItemContentType == "com.apple.application-bundle" '
                           f'&& kMDItemDisplayName == "*{q}*"cd').splitlines()
    if not paths:  # Spotlight off or not indexed: scan the usual folders
        for d in APP_DIRS:
            if os.path.isdir(d):
                paths += [os.path.join(d, f) for f in os.listdir(d)
                          if f.endswith(".app") and q.lower() in f.lower()]
    return sorted(set(paths), key=lambda p: (len(os.path.basename(p)), p))


def installed_apps(limit: int = 250) -> list[str]:
    """Names of apps in the usual folders, for the decision model to choose from."""
    names = set()
    for d in APP_DIRS:
        if os.path.isdir(d):
            names |= {f[:-4] for f in os.listdir(d) if f.endswith(".app")}
    return sorted(names, key=str.lower)[:limit]


def exact_app(name: str) -> str | None:
    """Path of the app called exactly `name` (any case), if installed. The usual folders are looked through first: that
    takes a millisecond, and asking Spotlight takes over half a second."""
    want = name.strip().lower().removesuffix(".app")
    for d in (*APP_DIRS, "/System/Library/CoreServices"):  # (the last one has Finder)
        try:
            found = next((f for f in os.listdir(d) if f.lower() == want + ".app"), None)
        except OSError:
            continue
        if found:
            return os.path.join(d, found)
    return next((p for p in find_app_paths(want)
                 if os.path.basename(p)[:-4].lower() == want), None)


def frontmost_app() -> str:
    out = _run("lsappinfo", "info", "-only", "name", _run("lsappinfo", "front"))
    return out.split("=", 1)[1].strip('"') if "=" in out else "?"


TYPING_ROLES = {"AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"}
AX.AXUIElementSetMessagingTimeout(AX.AXUIElementCreateSystemWide(), 0.25)  # don't hang on a busy app


def front_pid() -> int | None:
    out = _run("lsappinfo", "info", "-only", "pid", _run("lsappinfo", "front"))
    try:
        return int(out.split("=", 1)[1])
    except (IndexError, ValueError):
        return None


def front_app(known: tuple | None = None) -> tuple[str, int | None]:
    """The app in front: its name and process. known: what it was a moment ago. The list of
    windows tells within 1 ms that it still is; to ask lsappinfo takes 40 ms or more."""
    if known and known[1]:
        try:
            wins = Quartz.CGWindowListCopyWindowInfo(
                Quartz.kCGWindowListOptionOnScreenOnly
                | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID) or []
            top = next((w for w in wins if int(w.get("kCGWindowLayer", 1) or 0) == 0), None)
            if top is not None and top.get("kCGWindowOwnerPID") == known[1]:
                return known
        except (TypeError, ValueError):
            pass
    out = _run("lsappinfo", "info", "-only", "name,pid", _run("lsappinfo", "front"))
    name = re.search(r'"LSDisplayName"="(.*)"', out)
    pid = re.search(r'"pid"=(\d+)', out)
    return name.group(1) if name else "?", int(pid.group(1)) if pid else None


def running_apps() -> list[str]:
    """Names of apps running with a Dock icon."""
    import AppKit
    return sorted({str(a.localizedName()) for a in
                   AppKit.NSWorkspace.sharedWorkspace().runningApplications()
                   if a.activationPolicy() == 0 and a.localizedName()}, key=str.lower)


def focused_field() -> str:
    """What has keyboard focus in the app in front, in words, e.g. 'a text field (Search)'."""
    try:
        app = AX.AXUIElementCreateApplication(front_pid())
        err, el = AX.AXUIElementCopyAttributeValue(app, "AXFocusedUIElement", None)
        if err or el is None:
            return "unknown"

        def get(attr):
            e, v = AX.AXUIElementCopyAttributeValue(el, attr, None)
            return str(v) if not e and v else ""
        role = get("AXRole")
        label = get("AXTitle") or get("AXDescription") or get("AXPlaceholderValue")
        label = f" ({label[:60]})" if label else ""
        if role in TYPING_ROLES:
            return f"a text field{label}: typed text goes there"
        return f"not a text field ({role.removeprefix('AX') or 'unknown'}{label})"
    except Exception:
        return "unknown"


def field_now() -> tuple[str, str] | None:
    """The text field with the cursor: its name and what it holds. None if no field has it."""
    el = _get(AX.AXUIElementCreateApplication(front_pid()), "AXFocusedUIElement")
    if el is None:
        return None
    role, title, desc, hint, value = _attrs(el, ["AXRole", "AXTitle", "AXDescription",
                                                 "AXPlaceholderValue", "AXValue"])
    return (str(title or desc or hint or ""), str(value or "")) if role in TYPING_ROLES else None


def dialog_text(kind: str, buttons: list[str], default: str = "", cancel: str = "") -> str:
    """A dialog or sheet in front, in words for the decision model."""
    s = f"A {kind} is open in front" + (
        f", with the buttons {', '.join(f'«{b}»' for b in buttons)}" if buttons else "") + ". "
    s += (f"Return presses «{default}», its default button" if default else
          "None of its buttons is marked as the default, so Return may press none of them")
    return s + (f"; Escape presses «{cancel}»." if cancel else ".")


def _clip(s: str, n: int = 300) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else f"{s[:n - 70]} … {s[-60:]}"


def _dialog(el, kind: str) -> str:
    def name(b) -> str:
        if b is None:
            return ""
        title, desc = _attrs(b, ["AXTitle", "AXDescription"])
        return " ".join(str(title or desc or "").split())
    buttons: list[str] = []
    queue, visited = list(_get(el, "AXChildren") or []), 0
    while queue and len(buttons) < 8 and visited < 80:
        child, visited = queue.pop(0), visited + 1
        role = _get(child, "AXRole")
        if role == "AXButton" and name(child):
            buttons.append(name(child))
        elif role in ("AXGroup", "AXScrollArea", "AXSplitGroup", "AXLayoutArea", "AXSheet"):
            queue.extend(_get(child, "AXChildren") or [])
    return dialog_text(kind, buttons, name(_get(el, "AXDefaultButton")),
                       name(_get(el, "AXCancelButton")))


def windows_behind(pid: int | None, limit: int = 8) -> list[str]:
    """The other apps with a window on screen (pid's app aside), front to back: names only,
    never window titles. Where a tab or document the user names may be when it isn't in front:
    an app that is hidden or only has minimized windows has none on screen."""
    try:
        wins = Quartz.CGWindowListCopyWindowInfo(
            Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
            Quartz.kCGNullWindowID) or []
    except Exception:
        return []
    out: list[str] = []
    for w in wins:
        try:
            b = w.get("kCGWindowBounds") or {}
            if int(w.get("kCGWindowLayer", 1) or 0) != 0 or w.get("kCGWindowOwnerPID") == pid \
                    or float(w.get("kCGWindowAlpha", 1) or 0) == 0 \
                    or float(b.get("Width", 0)) < 100 or float(b.get("Height", 0)) < 100:
                continue  # menus, panels, overlays and tiny windows; the app in front
        except (TypeError, ValueError):
            continue
        name = str(w.get("kCGWindowOwnerName") or "")
        if name and name not in out:
            out.append(name)
    return out[:limit]


def app_context(pid: int | None = None) -> dict:
    """What the app in front says about itself that a list of names on screen can't: its
    window's title, the selected text or items, and a dialog or sheet in front with what Return
    and Escape press; and which other apps have windows on screen behind it. It goes with every
    request, so the decision model knows these without seeing the screenshot."""
    pid = pid or front_pid()
    if pid is None:
        return {}
    out: dict = {}
    behind = windows_behind(pid)
    if behind:
        out["other_windows_on_screen"] = behind
    try:
        app = AX.AXUIElementCreateApplication(pid)
        win = _get(app, "AXFocusedWindow") or _get(app, "AXMainWindow")
        if win is not None:
            title, sub, kids, pos, size = _attrs(win, ["AXTitle", "AXSubrole", "AXChildren",
                                                       "AXPosition", "AXSize"])
            if title:
                out["window_title"] = _clip(str(title), 100)
            frame = _frame(pos, size)
            if frame:
                out["window_frame"] = frame  # where an unnamed scroll goes; not sent to Jev
            sheet = next((k for k in kids or [] if _get(k, "AXRole") == "AXSheet"), None)
            if sheet is not None:
                out["dialog"] = _dialog(sheet, "sheet")
            elif str(sub or "") in ("AXDialog", "AXSystemDialog"):
                out["dialog"] = _dialog(win, "dialog")
        focus = _get(app, "AXFocusedUIElement")
        if focus is not None:
            sel = _get(focus, "AXSelectedText")
            if sel and str(sel).strip():
                out["selected_text"] = _clip(str(sel))
            else:
                rows = list(_get(focus, "AXSelectedRows") or _get(focus, "AXSelectedChildren") or [])
                # each cut like the names on screen: a row can hold a whole message preview
                names = [n[:70] for n in (" ".join((_row_label(r) or str(_get(r, "AXTitle") or "")
                                                    ).split()) for r in rows[:12]) if n]
                if names:
                    more = [f"and {len(rows) - 12} more"] if len(rows) > 12 else []
                    out["selected_items"] = names + more
    except Exception:
        pass
    return out


def open_app(name: str, timeout: float = 8.0) -> str:
    """Launch or switch to an app by name or path; waits until it is in front."""
    target = name if name.startswith("/") else (exact_app(name) or name)
    want = os.path.basename(target).removesuffix(".app").lower()
    shows = want in (x.lower() for x in windows_behind(None, 99))  # a window of it is on the screen already
    HANDS.move()
    proc = subprocess.run(["open", "-a", target], capture_output=True, text=True)
    if proc.returncode != 0:
        options = [os.path.basename(p)[:-4] for p in find_app_paths(name)[:5]]
        return f"No app called {name!r}." + (f" Close matches: {', '.join(options)}" if options else "")
    deadline = time.time() + timeout
    while time.time() < deadline:
        if frontmost_app().lower() == want:
            time.sleep(0.05 if shows else 0.4)  # let its window draw
            return f"{frontmost_app()} is open and in front."
        time.sleep(0.03)
    return f"Asked to open {name}; {frontmost_app()} is in front."


BROWSERS = {"Safari", "Google Chrome", "Firefox", "Arc", "Microsoft Edge", "Brave Browser",
            "Opera", "Vivaldi", "Orion", "Zen", "Zen Browser", "DuckDuckGo", "Chromium",
            "Safari Technology Preview", "Firefox Developer Edition", "Comet", "Dia"}


def region() -> str:
    """The country and the currency this Mac is set to, "United States, USD": which shops and prices
    are of use to the person at it."""
    here = Foundation.NSLocale.currentLocale()
    if not here.countryCode():
        return ""
    english = Foundation.NSLocale.alloc().initWithLocaleIdentifier_("en")
    return ", ".join(x for x in (english.localizedStringForCountryCode_(here.countryCode()),
                                 here.currencyCode()) if x)


def open_url(url: str, browser: str | None = None) -> str:
    """Open a web page in a new tab of `browser` (launched if need be, and brought to the
    front), else of the browser in front, else in the default browser."""
    if not browser:
        front = frontmost_app()
        browser = front if front in BROWSERS else None
    cmd = ["open", "-a", browser, url] if browser else ["open", url]
    HANDS.move()
    proc = subprocess.run(cmd, capture_output=True, text=True)
    time.sleep(0.6)
    if proc.returncode:
        return f"Failed: {proc.stderr.strip()}"
    return f"Opened {url} in {browser or 'the default browser'}."


FOLDERS = {"Desktop": "~/Desktop", "Documents": "~/Documents", "Downloads": "~/Downloads",
           "Home": "~", "Applications": "/Applications", "Pictures": "~/Pictures",
           "Music": "~/Music", "Movies": "~/Movies",
           "iCloud Drive": "~/Library/Mobile Documents/com~apple~CloudDocs", "Trash": "~/.Trash"}


def open_folder(name: str) -> str:
    """Open a usual folder in a Finder window, in front."""
    path = os.path.expanduser(FOLDERS[name])
    if not os.path.exists(path):
        return f"failed: there is no {name} folder"
    HANDS.move()
    subprocess.run(["open", path], capture_output=True)
    deadline = time.time() + 4
    while time.time() < deadline and frontmost_app() != "Finder":
        time.sleep(0.1)
    time.sleep(0.3)
    return f"Opened {name} in Finder."


# ---------------------------------------------------------------- screen


@dataclass
class Shot:
    """One screenshot of the main display. Positions are fractions (0..1) from its top-left."""
    full: object                               # CGImage at full (Retina) resolution
    jpeg_b64: str                              # downscaled copy for the decision model
    width: int                                 # size of the downscaled copy
    height: int
    bounds: tuple[float, float, float, float]  # display x, y, w, h in screen points
    lines: list = field(default_factory=list)  # TextLine list, from read_text()
    elements: list = field(default_factory=list)  # Element list, from ui_elements()
    menus: list = field(default_factory=list)  # MenuItem list, from menu_items()
    app: str = ""                              # app in front when it was taken
    focus: str = ""                            # what had keyboard focus (focused_field())
    context: dict = field(default_factory=dict)  # what the app says of itself (app_context())
    window: tuple | None = None                # its front window (fractions), from app_context()
    whole: bool = False                        # the walk for `elements` ended by itself
    main: tuple | None = None                  # a web page's main part (fractions), if it has one
    things: list = field(default_factory=list)  # eyes.Thing list, for a look without a picture,
    beyond: list = field(default_factory=list)  # and of what comes into view by scrolling
    page: str = ""                             # the address of the page in front, for such a look
    job: str = ""                              # and what is to be done there
    drawn: tuple = ()                          # the parts that were read from a picture (Brain.near),
    letters: list = field(default_factory=list)  # and all the words there (eyes.alike)
    pid: int = 0                               # the process of the app in front, for such a look
    both: bool = False                         # its things are told by names and by a picture (Brain.and_seen)
    look: object = None                        # of a window that is all read from the picture: what its reader keeps (drawn.Look)
    cut: int = 70                              # letters of a name told to the decision model

    def to_screen(self, fx: float, fy: float) -> tuple[float, float]:
        x, y, w, h = self.bounds
        return x + fx * w, y + fy * h

    def full_size(self) -> tuple[int, int]:
        """Pixel size of the full-resolution screenshot."""
        return Quartz.CGImageGetWidth(self.full), Quartz.CGImageGetHeight(self.full)

    def crop(self, fx0: float, fy0: float, fx1: float, fy1: float,
             max_px: int = 1024) -> tuple[str, int, int]:
        """A region (fractions of the screen) at full resolution, as base64 JPEG."""
        W, H = Quartz.CGImageGetWidth(self.full), Quartz.CGImageGetHeight(self.full)
        rect = Quartz.CGRectMake(fx0 * W, fy0 * H, (fx1 - fx0) * W, (fy1 - fy0) * H)
        return _jpeg(Quartz.CGImageCreateWithImageInRect(self.full, rect), max_px)


# What is sent to Jev: on a busy connection the picture is nearly all of a request's time, so
# it is kept small. Jev also gets every element and line of text by name with its exact
# position, so it rarely needs to read small print from the picture itself.
SHOT_PX = 768        # longest side of the screenshot sent
SHOT_QUALITY = 0.5   # JPEG quality: about a third of the bytes of 1024 px at 0.75
MIN_SIDE = 288       # Jev takes sides of 280 px or more: a 32:9 display at 768 px is 216 high


def _jpeg(img, max_px: int, quality: float | None = None) -> tuple[str, int, int]:
    """`img` as base64 JPEG with its longest side at most `max_px`, but its shortest side no
    less than MIN_SIDE (a very wide display gets a longer side instead), and never enlarged."""
    quality = SHOT_QUALITY if quality is None else quality
    w, h = Quartz.CGImageGetWidth(img), Quartz.CGImageGetHeight(img)
    f = min(1.0, max_px / max(w, h))
    if min(w, h) * f < MIN_SIDE:
        f = min(1.0, MIN_SIDE / min(w, h))
    data = Foundation.NSMutableData.data()
    dest = Quartz.CGImageDestinationCreateWithData(data, "public.jpeg", 1, None)
    Quartz.CGImageDestinationAddImage(dest, img, {
        Quartz.kCGImageDestinationLossyCompressionQuality: quality,
        Quartz.kCGImageDestinationImageMaxPixelSize: round(max(w, h) * f),
    })
    Quartz.CGImageDestinationFinalize(dest)
    return base64.b64encode(bytes(data)).decode(), round(w * f), round(h * f)


@dataclass
class TextLine:
    """A line of text recognized on screen; edges are fractions of the screen from top-left."""
    text: str
    left: float
    top: float
    right: float
    bottom: float
    words: list = field(default_factory=list)  # (word, left, right) for each word
    sure: float = 1.0  # how legible it is: 1, 0.5 or 0.3
    state: str = ""  # that it was clicked and nothing came of it (a small step's look)

    @property
    def center(self) -> tuple[float, float]:
        return (self.left + self.right) / 2, (self.top + self.bottom) / 2


def read_text(img) -> list[TextLine]:
    """Every line of text in a screenshot, with its exact position (macOS text recognition,
    on this Mac, about 0.1 s for a full screen). Sorted top to bottom, left to right."""
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    req.setUsesLanguageCorrection_(False)
    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(img, {})
    ok, _ = handler.performRequests_error_([req], None)
    lines = []
    for o in (req.results() or []) if ok else []:
        best = o.topCandidates_(1)
        if best and best[0].string().strip():
            for line in _split_gaps(best[0], o.boundingBox()):
                line.sure = float(best[0].confidence())
                lines.append(line)
    lines.sort(key=lambda t: (round(t.top, 2), t.left))
    return lines


def _box(b) -> tuple[float, float, float, float]:
    """Vision rectangle (origin bottom-left) -> left, top, right, bottom from the top-left."""
    top = 1 - b.origin.y - b.size.height
    return b.origin.x, top, b.origin.x + b.size.width, top + b.size.height


def _split_gaps(cand, whole) -> list[TextLine]:
    """Vision sometimes reads separate things as one line ("Save Cancel", a row of tabs):
    split it where the gap between two words is wider than the text is tall."""
    text = cand.string()
    l, t, r, b = _box(whole)
    words = []
    for m in re.finditer(r"\S+", text):
        rect, _ = cand.boundingBoxForRange_error_(Foundation.NSMakeRange(m.start(), m.end() - m.start()), None)
        if rect is None:
            return [TextLine(text.strip(), l, t, r, b)]
        words.append((m.start(), m.end(), _box(rect.boundingBox())))
    out, first = [], 0
    for i in range(1, len(words) + 1):
        if i == len(words) or words[i][2][0] - words[i - 1][2][2] > (b - t) * 1.2:
            seg = words[first:i]
            out.append(TextLine(text[seg[0][0]:seg[-1][1]], seg[0][2][0], t, seg[-1][2][2], b,
                                [(text[w0:w1], wb[0], wb[2]) for w0, w1, wb in seg]))
            first = i
    return out


def screenshot(max_px: int = SHOT_PX) -> Shot:
    """Capture the main display; the copy for the model has its longest side at `max_px`."""
    HANDS.free()
    path = os.path.join(tempfile.gettempdir(), f"mac-agent-{os.getpid()}-{threading.get_ident()}.jpg")
    proc = subprocess.run(["screencapture", "-x", "-m", "-t", "jpg", path],
                          capture_output=True, text=True)
    if proc.returncode != 0 or not os.path.exists(path):
        raise PermissionError("Could not capture the screen. Screen Recording permission is "
                              "missing (System Settings > Privacy & Security > Screen Recording).")
    try:
        return load_shot(path, max_px)
    finally:
        os.remove(path)


def no_shot() -> Shot:
    """A look without a picture: what is there is told by macOS (window_nodes)."""
    b = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
    return Shot(None, "", int(b.size.width), int(b.size.height),
                (b.origin.x, b.origin.y, b.size.width, b.size.height))


def _in_memory(img):
    """The picture's pixels, decoded now and kept in memory. An image read from a file is
    decoded lazily, and macOS may drop the decoded pixels when memory is short; screenshot()
    deletes its file straight away, so decoding it again later (for text recognition) gave a
    plain grey picture. Falls back to the image as it is if its pixels cannot be copied."""
    data = Quartz.CGDataProviderCopyData(Quartz.CGImageGetDataProvider(img)) if img else None
    if not data:
        return img
    copy = Quartz.CGImageCreate(
        Quartz.CGImageGetWidth(img), Quartz.CGImageGetHeight(img),
        Quartz.CGImageGetBitsPerComponent(img), Quartz.CGImageGetBitsPerPixel(img),
        Quartz.CGImageGetBytesPerRow(img), Quartz.CGImageGetColorSpace(img),
        Quartz.CGImageGetBitmapInfo(img), Quartz.CGDataProviderCreateWithCFData(data),
        None, False, Quartz.kCGRenderingIntentDefault)
    return copy or img


def load_shot(path: str, max_px: int = SHOT_PX) -> Shot:
    src = Quartz.CGImageSourceCreateWithURL(Foundation.NSURL.fileURLWithPath_(path), None)
    full = _in_memory(Quartz.CGImageSourceCreateImageAtIndex(src, 0, None))
    b64, w, h = _jpeg(full, max_px)
    b = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
    return Shot(full, b64, w, h, (b.origin.x, b.origin.y, b.size.width, b.size.height))


# ---------------------------------------------------------------- mouse
# Positions are fractions of the screenshot (what the decision model's boxes give).


# Command, Shift, Control, Option and Fn, and which of the left or right keys is down.
_HELD = (Quartz.kCGEventFlagMaskCommand | Quartz.kCGEventFlagMaskShift
         | Quartz.kCGEventFlagMaskControl | Quartz.kCGEventFlagMaskAlternate
         | Quartz.kCGEventFlagMaskSecondaryFn | 0x207F)


def _plain(ev) -> None:
    """No modifier keys on the agent's own clicks and scrolls. An event made with no source
    takes the keys macOS thinks are down, and a shortcut once left Command looking held after
    it: every click after Cmd+C was a Cmd-click (Safari opened a link in a background tab and
    didn't switch to a tab clicked)."""
    Quartz.CGEventSetFlags(ev, Quartz.CGEventGetFlags(ev) & ~_HELD)


GOING_ON = (Quartz.kCGEventLeftMouseUp, Quartz.kCGEventRightMouseUp, Quartz.kCGEventOtherMouseUp,
            Quartz.kCGEventLeftMouseDragged)  # parts of a move that has begun


def _mouse(kind: int, x: float, y: float, button: int, clicks: int = 1, held: int = 0, goes_on: bool = False) -> None:
    HANDS.move(goes_on=goes_on or kind in GOING_ON)
    ev = Quartz.CGEventCreateMouseEvent(None, kind, (x, y), button)
    Quartz.CGEventSetIntegerValueField(ev, Quartz.kCGMouseEventClickState, clicks)
    _plain(ev)
    if held:
        Quartz.CGEventSetFlags(ev, Quartz.CGEventGetFlags(ev) | held)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)


def _point(shot: Shot, fx: float, fy: float) -> tuple[float, float]:
    if not (0 <= fx <= 1 and 0 <= fy <= 1):
        raise ValueError(f"({fx:.2f}, {fy:.2f}) is off the screen.")
    return shot.to_screen(fx, fy)


def on_top(shot: Shot, fx: float, fy: float) -> Element | None:
    """What a click there would hit, as macOS tells it: a pop-up can lie over a page's button."""
    x, y = _point(shot, fx, fy)
    err, el = AX.AXUIElementCopyElementAtPosition(AX.AXUIElementCreateSystemWide(), x, y, None)
    if err or el is None:
        return None
    role, title, desc, pos, size = _attrs(el, ["AXRole", "AXTitle", "AXDescription", "AXPosition",
                                               "AXSize"])
    box = _place(pos, size, 0)
    return Element(KINDS.get(role, str(role)), str(title or desc or ""), *box) if box else None


def moved(el, box: tuple) -> tuple[float, float] | None:
    """How far a thing has moved since a look: a list can still be sorted, or a banner push all down. (0, 0) if it is
    where it was, or doesn't tell; None if it isn't there any more."""
    AX.AXUIElementSetMessagingTimeout(el, MOVED_S)
    try:
        err, told = AX.AXUIElementCopyMultipleAttributeValues(el, ["AXPosition", "AXSize"], 0, None)
    finally:
        AX.AXUIElementSetMessagingTimeout(el, 0)
    if err == GONE:
        return None
    now = _place(*told, 0) if not err and told and len(told) == 2 else None
    if not now or any(abs((now[i + 2] - now[i]) - (box[i + 2] - box[i])) > .002 for i in (0, 1)):
        return 0.0, 0.0  # (only a part of it was in view, so it can't be compared)
    return now[0] - box[0], now[1] - box[1]


def window_box(pid: int | None) -> tuple[float, float, float, float] | None:
    """Where the front window of an app is, in fractions of the screen, by the list of windows: also of an app that tells
    nothing of itself. None: it has none, or none yet."""
    screen = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
    for w in Quartz.CGWindowListCopyWindowInfo(  # (the one on top comes first)
            Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID) or []:
        b = w.get("kCGWindowBounds") or {}
        if w.get("kCGWindowOwnerPID") == pid and int(w.get("kCGWindowLayer", 1) or 0) == 0 and b.get("Height", 0) > 100:
            box = ((b["X"] - screen.origin.x) / screen.size.width, (b["Y"] - screen.origin.y) / screen.size.height)
            return (max(0.0, box[0]), max(0.0, box[1]), min(1.0, box[0] + b["Width"] / screen.size.width),
                    min(1.0, box[1] + b["Height"] / screen.size.height))
    return None


def _stir(x: float, y: float) -> None:
    """No hand is quite still. A window that an app draws by itself goes on with what it has begun, such as opening a list or
    closing one, only when the pointer moves again."""
    for by in (1, 0):
        _mouse(Quartz.kCGEventMouseMoved, x + by, y, Quartz.kCGMouseButtonLeft)
        time.sleep(0.008)


def window_over(shot: Shot, fx: float, fy: float) -> str:
    """The app whose window lies over this place, if it isn't the one that the look was at: a call or an alarm can come
    up at any moment, also while that app is still the one in front. "" if there is none."""
    x, y = _point(shot, fx, fy)
    for w in Quartz.CGWindowListCopyWindowInfo(  # (the one on top comes first)
            Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
            Quartz.kCGNullWindowID) or []:
        b = w.get("kCGWindowBounds") or {}
        if 0 <= int(w.get("kCGWindowLayer", 0) or 0) <= PANELS and float(w.get("kCGWindowAlpha", 1) or 0) > 0 and (
                0 <= x - b.get("X", 0) < b.get("Width", 0) and 0 <= y - b.get("Y", 0) < b.get("Height", 0)):
            return "" if w.get("kCGWindowOwnerPID") == shot.pid else str(w.get("kCGWindowOwnerName") or "another app")
    return ""


def click(shot: Shot, fx: float, fy: float, button: str = "left", count: int = 1,
          command: bool = False) -> str:
    """Move the pointer there and click (count 2 = double-click, 3 = triple-click). command:
    with the Command key, which adds a file to the ones selected, or takes it out."""
    _need_ax()
    held = Quartz.kCGEventFlagMaskCommand if command else 0
    x, y = _point(shot, fx, fy)
    HANDS.move()  # (while they are to be still, the arrow shows no click either)
    wait = _went(x, y, {"click": [x, y], "n": count, "button": button})
    if button == "right":
        down, up, btn = Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp, Quartz.kCGMouseButtonRight
    else:
        down, up, btn = Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp, Quartz.kCGMouseButtonLeft
    _mouse(Quartz.kCGEventMouseMoved, x, y, btn)
    time.sleep(max(0.05, wait))  # pressed when the gold arrow gets there, not before
    if shot.drawn:
        _stir(x, y)
    try:
        for n in range(1, count + 1):
            _mouse(down, x, y, btn, n, held)
            time.sleep(0.03)
            _mouse(up, x, y, btn, n, held)
            time.sleep(0.05)
    finally:
        _let_go(held)
    if shot.drawn:
        _stir(x, y)
    what = "Right-clicked" if button == "right" else "Command-clicked" if command else {
        1: "Clicked", 2: "Double-clicked", 3: "Triple-clicked"}.get(count, "Clicked")
    return f"{what} at ({x:.0f}, {y:.0f})."


def drag(shot: Shot, start: tuple[float, float], end: tuple[float, float],
         slow: bool = False) -> str:
    """Press at `start`, move to `end`, release: selects text, or with `slow` drags files
    and other things (apps need a moment to start a drag and to see where it is dropped)."""
    _need_ax()
    x0, y0 = _point(shot, *start)
    x1, y1 = _point(shot, *end)
    moves, pause, step = (30, 0.25, 0.02) if slow else (12, 0.0, 0.012)
    HANDS.move()
    wait = _went(x0, y0, {"click": [x0, y0]})
    btn = Quartz.kCGMouseButtonLeft
    _mouse(Quartz.kCGEventMouseMoved, x0, y0, btn)
    time.sleep(max(0.05, wait))
    _mouse(Quartz.kCGEventLeftMouseDown, x0, y0, btn)
    time.sleep(pause)
    for i in range(1, moves + 1):
        x, y = x0 + (x1 - x0) * i / moves, y0 + (y1 - y0) * i / moves
        _went(x, y, secs=step)  # the arrow goes along
        _mouse(Quartz.kCGEventLeftMouseDragged, x, y, btn)
        time.sleep(step)
    time.sleep(0.3 if slow else 0)
    _mouse(Quartz.kCGEventLeftMouseUp, x1, y1, btn)
    return f"Dragged from ({x0:.0f}, {y0:.0f}) to ({x1:.0f}, {y1:.0f})."


def scroll(shot: Shot, fx: float, fy: float, direction: str = "down", lines: int = 8) -> str:
    """Scroll whatever is under that point."""
    _need_ax()
    x, y = _point(shot, fx, fy)
    HANDS.move()
    wait = _went(x, y)
    _mouse(Quartz.kCGEventMouseMoved, x, y, Quartz.kCGMouseButtonLeft)
    time.sleep(wait)  # scrolls when the gold arrow is there
    lines = max(1, min(int(lines), 60))
    dy = {"up": lines, "down": -lines}.get(direction, 0)
    dx = {"left": lines, "right": -lines}.get(direction, 0)
    ev = Quartz.CGEventCreateScrollWheelEvent(None, Quartz.kCGScrollEventUnitLine, 2, dy, dx)
    _plain(ev)  # Command or Control with a scroll zooms in some apps
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
    return f"Scrolled {direction} {lines} lines at ({x:.0f}, {y:.0f})."


def scroll_by(shot: Shot, fx: float, fy: float, right: float, down: float) -> None:
    """Scroll what is under that point by an exact way, given in fractions of the screen: what is
    that much further to the right or down comes to where the point is."""
    _need_ax()
    x, y = _point(shot, fx, fy)
    HANDS.move()
    wait = _went(x, y)
    _mouse(Quartz.kCGEventMouseMoved, x, y, Quartz.kCGMouseButtonLeft)
    time.sleep(wait)
    left = [round(right * shot.bounds[2]), round(down * shot.bounds[3])]
    while any(left):
        part = [max(-240, min(240, n)) for n in left]
        ev = Quartz.CGEventCreateScrollWheelEvent(None, Quartz.kCGScrollEventUnitPixel, 2,
                                                  -part[1], -part[0])
        _plain(ev)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
        left = [n - p for n, p in zip(left, part)]
        time.sleep(0.01)


DOT_S = 0.05         # s from one point of a drawing to the next


def dots(shot: Shot, at: list[tuple[float, float]], button: str = "left", held: str = "") -> str:
    """Draw point by point: a click at each of these places, one right after the other. The gold arrow leaves for the next one as
    soon as one is pressed, so that the line grows behind its tip. held: a key that is down meanwhile. Once it is, the drawing
    goes on to its end: nobody else may have the keyboard with that key down."""
    _need_ax()
    down, up, btn = ((Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp, Quartz.kCGMouseButtonRight) if button == "right"
                     else (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp, Quartz.kCGMouseButtonLeft))
    flags = MODIFIERS[held] if held else 0
    places = [_point(shot, *p) for p in at]
    HANDS.move()
    wait = _went(*places[0])
    GOLD.send({"draw": [end(side) for end in (min, max) for side in zip(*places)]})  # (its words make room)
    try:
        for n, (x, y) in enumerate(places):
            _mouse(Quartz.kCGEventMouseMoved, x, y, btn, held=flags, goes_on=n > 0)
            if not n:
                time.sleep(wait)
                HANDS.move()
                _hold(flags)
            time.sleep(DOT_S / 3)
            _mouse(down, x, y, btn, 1, flags, goes_on=True)
            if places[n + 1:]:
                _went(*places[n + 1], secs=DOT_S)
            time.sleep(DOT_S / 3)
            _mouse(up, x, y, btn, 1, flags)
            time.sleep(DOT_S / 3)
    finally:
        _let_go(flags)
    return f"Drew {len(at)} points."


def move_mouse(shot: Shot, fx: float, fy: float) -> str:
    """Move the pointer there without clicking: what is under it shows its hover state or
    tooltip."""
    _need_ax()
    x, y = _point(shot, fx, fy)
    HANDS.move()
    _went(x, y)
    _mouse(Quartz.kCGEventMouseMoved, x, y, Quartz.kCGMouseButtonLeft)
    if shot.drawn:
        time.sleep(0.05)
        _stir(x, y)
    return f"Moved the mouse to ({x:.0f}, {y:.0f})."


# ---------------------------------------------------------------- the agent's own pointer
# A big gold arrow (overlay.py, a small process of its own) shows the user where the agent's
# mouse goes. Screenshots leave it out, so it never covers what the agent reads there; the
# decision model is told in words where its tip is. SKYDIVE_POINTER=off leaves the arrow out;
# the real pointer still moves and clicks, and is then the agent's pointer.


def gold_on() -> bool:
    return os.environ.get("SKYDIVE_POINTER", "").strip().lower() not in ("off", "0", "no")


class _Gold:
    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.at: tuple[float, float] | None = None  # its tip, screen points from the top-left
        self.lock = threading.Lock()  # what is heard during a goal is answered on another thread

    def send(self, msg: dict) -> None:
        if gold_on():
            with self.lock:
                self._send(msg)

    def _send(self, msg: dict) -> None:
        try:
            if self.proc is None or self.proc.poll() is not None:
                here = os.path.dirname(os.path.abspath(__file__))
                # a session of its own: Ctrl-C in the terminal stops only the agent, and the
                # arrow quits as soon as the agent's pipe closes, so it can't be left on screen
                self.proc = subprocess.Popen([sys.executable, os.path.join(here, "overlay.py")],
                                             stdin=subprocess.PIPE, text=True,
                                             start_new_session=True)
            self.proc.stdin.write(json.dumps(msg) + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError):
            self.proc = None


GOLD = _Gold()


def _went(x: float, y: float, msg: dict | None = None, secs: float = GLIDE_S) -> float:
    """Send the gold arrow to (x, y) (by `msg`), to be there in `secs`. Returns how long it takes
    to get there: press only then, so the user sees move, press, release in that order. It is
    told by when, so it never falls behind the hands."""
    wait = secs if gold_on() and (GOLD.at is None or math.dist(GOLD.at, (x, y)) > 2) else 0.0
    GOLD.at = (x, y)
    GOLD.send({**(msg or {"to": [x, y]}), "by": time.time() + wait})
    return wait


def _real_pointer() -> tuple[float, float]:
    loc = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    return loc.x, loc.y


def show_pointer() -> None:
    """Show the gold arrow where the mouse pointer is now (at start, so it is ready)."""
    GOLD.at = _real_pointer()
    GOLD.send({"show": True})


def say(text: str, secs: float = 6.0) -> None:
    """Show a line of text in a bubble by the gold arrow: a question, or what was learned. Left
    out of screenshots, like the arrow."""
    GOLD.send({"say": text, "secs": secs})


def aside() -> None:
    """The gold arrow goes beside the window in front, if there is room: what it says at the end mustn't cover what it has
    just written there. Only the arrow moves, not the mouse."""
    pid = front_pid()
    app = AX.AXUIElementCreateApplication(pid) if pid and gold_on() else None
    win = app and (_get(app, "AXFocusedWindow") or _get(app, "AXMainWindow"))
    frame = _points(*_attrs(win, ["AXPosition", "AXSize"])) if win else None
    if frame:
        size = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID()).size
        at = GOLD.at or _real_pointer()
        GOLD.send({"off": list(frame)})  # (a long text may need more room than most)
        to = beside(tuple(frame), at, (size.width, size.height))
        if to != at:
            _went(*to)


def pointer(shot: Shot) -> tuple[float, float] | None:
    """Where the agent's pointer is, as fractions of `shot`: the gold arrow's tip, or with the
    arrow off (SKYDIVE_POINTER=off) the real pointer, wherever the user last moved it. None
    when it is on another display (only the main one is seen)."""
    x, y = (GOLD.at if gold_on() else None) or _real_pointer()
    bx, by, bw, bh = shot.bounds
    fx, fy = (x - bx) / bw, (y - by) / bh
    if not (-0.005 <= fx <= 1.005 and -0.005 <= fy <= 1.005):
        return None
    return min(1.0, max(0.0, fx)), min(1.0, max(0.0, fy))


# ---------------------------------------------------------------- sounds
# A short, quiet sound tells the user what the agent does without looking: "acting" when
# a command's first step starts, "waiting" when a step that can't be taken back waits for a
# spoken yes (and again when what was said next was not a yes, a no or a new command), "not
# understood" when it heard a command but did nothing for it, not sure what to do or how (also
# when it understood but could not act: a dimmed menu command, a thing it can't see).
# SKYDIVE_SOUNDS=off (or agent.py --no-sounds) leaves them out; SKYDIVE_SOUNDS=silent plays none
# but lets the agent print its "(sound: ...)" lines, for a recording that adds the sounds later.

# "acting" is the project's own soft swoosh (tools/make_sounds.py), or macOS's Tink without it
SWOOSH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sounds", "swoosh.wav")
SOUNDS = {"acting": SWOOSH if os.path.isfile(SWOOSH)               # a soft swoosh, 0.42 s
                    else "/System/Library/Sounds/Tink.aiff",       # (a light tick, 0.56 s)
          "waiting": "/System/Library/Sounds/Bottle.aiff",        # a hollow pop, 0.77 s
          "not understood": "/System/Library/Sounds/Basso.aiff"}  # a low thud, 0.77 s
SOUND_VOLUME = 0.4
REPEAT_S = 0.5  # the same sound asked for again this soon isn't played again: two commands
#                 said together start acting a moment apart, and get one swoosh, not a cut-off two


def sounds_on() -> bool:
    return os.environ.get("SKYDIVE_SOUNDS", "").strip().lower() not in ("off", "0", "no")


def sounds_silent() -> bool:
    return os.environ.get("SKYDIVE_SOUNDS", "").strip().lower() == "silent"


def _nssound(path: str):
    import AppKit
    return AppKit.NSSound.alloc().initWithContentsOfFile_byReference_(path, True)


class _Player:
    """Plays SOUNDS with AppKit's NSSound on a thread of its own, so a call never waits for the
    audio (the first play can take a moment to set up the output). A sound is loaded on the
    caller's thread the first time it is asked for, so that a missing file is known at once.
    `load` makes an NSSound from a path (a test passes a stand-in that plays nothing); `clock`
    tells the time, in seconds."""

    def __init__(self, load=_nssound, clock=time.monotonic) -> None:
        self.load, self.clock = load, clock
        self.lock = threading.Lock()
        self.loaded: dict = {}  # kind: its NSSound, or why it could not load (not tried again)
        self.queue: queue.SimpleQueue | None = None
        # a failure on the player's thread: noted at the next call, and no sound is handed over
        # after it, so that no "(sound: ...)" line names a sound that isn't heard
        self.failed: str | None = None
        self.noted = False
        self.asked: dict = {}  # kind: when it was last played
        self.out = 0           # sounds handed to the player's thread, not started yet
        self.until = 0.0       # when the sound started last ends (clock)

    def play(self, kind: str) -> bool:
        """True if the sound was handed to the player (or would have been, with
        SKYDIVE_SOUNDS=silent). Never raises."""
        try:
            if not sounds_on() or kind not in SOUNDS:
                return False
            with self.lock:
                if self.failed:
                    self.note(self.failed)
                    return False
                now = self.clock()
                if now - self.asked.get(kind, now - REPEAT_S) < REPEAT_S:
                    return False  # it is still playing
                self.asked[kind] = now
                if sounds_silent():
                    return True
                s = self.loaded.get(kind)
                if s is None:
                    try:
                        s = self.load(SOUNDS[kind])
                        if s is None:
                            raise OSError(f"can't read {SOUNDS[kind]}")
                        s.setVolume_(SOUND_VOLUME)
                    except Exception as e:
                        s = e
                    self.loaded[kind] = s
                if isinstance(s, Exception):
                    self.note(s)
                    return False
                if self.queue is None:  # (kept only once its thread has started)
                    q: queue.SimpleQueue = queue.SimpleQueue()
                    threading.Thread(target=self._run, args=(q,), name="sounds",
                                     daemon=True).start()
                    self.queue = q
                self.out += 1
            self.queue.put(s)
            return True
        except Exception as e:  # a sound must never stop a command
            self.note(e)
            return False

    def _run(self, q: queue.SimpleQueue) -> None:
        import objc  # (PyObjC, loaded already: Foundation and Quartz come with it)
        while True:
            s = q.get()
            took, failed = 0.0, None
            try:
                with objc.autorelease_pool():  # this thread has none of its own
                    s.stop()  # a sound still playing starts again (play() alone would refuse)
                    if not s.play():
                        raise RuntimeError("NSSound did not play")
                    took = float(s.duration())
            except Exception as e:  # noted at the next call, on its caller's thread
                failed = str(e) or type(e).__name__
            with self.lock:
                self.out -= 1
                self.until = max(self.until, self.clock() + took)
                self.failed = self.failed or failed

    def wait(self, timeout: float) -> None:
        """Waits until the sounds handed over have played, at most `timeout` s."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with self.lock:
                if not self.out and self.clock() >= self.until:
                    return
            time.sleep(0.02)

    def note(self, e) -> None:
        """Says once that sounds fail, on the caller's thread (so never after the agent's
        "Listening...")."""
        if not self.noted:
            self.noted = True
            print(f"    (no sounds: {str(e) or type(e).__name__})", file=sys.stderr)


_PLAYER = _Player()


def sound(kind: str) -> bool:
    """Play one of SOUNDS ("acting", "waiting", "not understood") without waiting for it, from
    any thread. False when sounds are off (SKYDIVE_SOUNDS=off), it can't play, or the same
    sound was played less than REPEAT_S ago. Never raises: a failure is noted once."""
    return _PLAYER.play(kind)


def wait_sounds(timeout: float = 2.0) -> None:
    """Waits, at most `timeout` s, until the sounds played have ended (an exit cuts one off)."""
    _PLAYER.wait(timeout)


# ---------------------------------------------------------------- keyboard

A_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def keys(row: str) -> str:
    """Press these keys one after the other in an app that goes by the keys themselves; numbers among them are typed: "g x -1.5
    return"."""
    for k in row.split():
        if A_NUMBER.fullmatch(k):
            type_text(k, real=True)
        else:
            press_keys(k, real=True)
    return f"Pressed {row}."


KEYCODES = {
    **{c: k for c, k in zip("asdfhgzxcv", [0, 1, 2, 3, 4, 5, 6, 7, 8, 9])},
    "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19,
    "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28,
    "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38,
    "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47,
    "`": 50, "return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51,
    "backspace": 51, "escape": 53, "esc": 53, "forwarddelete": 117, "home": 115,
    "end": 119, "pageup": 116, "pagedown": 121, "left": 123, "right": 124,
    "down": 125, "up": 126,
    **{f"f{n}": k for n, k in zip(range(1, 13),
                                  [122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111])},
}
MODIFIERS = {
    "cmd": Quartz.kCGEventFlagMaskCommand, "command": Quartz.kCGEventFlagMaskCommand,
    "shift": Quartz.kCGEventFlagMaskShift, "ctrl": Quartz.kCGEventFlagMaskControl,
    "control": Quartz.kCGEventFlagMaskControl, "alt": Quartz.kCGEventFlagMaskAlternate,
    "option": Quartz.kCGEventFlagMaskAlternate, "opt": Quartz.kCGEventFlagMaskAlternate,
    "fn": Quartz.kCGEventFlagMaskSecondaryFn,
}
_PLACES = dict(KEYCODES)  # on a U.S. keyboard


def layout(keys: dict) -> None:
    """Which key gives which character on the keyboard layout that is chosen now, such as {"a": 12, "q": 0, ...} on a French one: the
    app tells it. What isn't among them stays at its place, unless a letter is there now: a shortcut that can't be pressed is better
    than another one."""
    here = {c: k for c, k in keys.items() if len(c) == 1 and c in _PLACES and isinstance(k, int)}
    letters = {k for c, k in here.items() if c.isalpha()}
    now = {c: k for c, k in _PLACES.items() if len(c) > 1 or k not in letters} | here
    KEYCODES.update(now)
    for c in KEYCODES.keys() - now.keys():
        del KEYCODES[c]


def parse_keys(keys: str) -> list[tuple[int, int]]:
    """'cmd+shift+t down return' -> [(keycode, flags), ...]; raises on unknown keys."""
    out = []
    for combo in keys.lower().split():
        *mods, key = combo.split("+")
        if key not in KEYCODES or any(m not in MODIFIERS for m in mods):
            raise ValueError(f"Unknown key {combo!r}.")
        flags = 0
        for m in mods:
            flags |= MODIFIERS[m]
        out.append((KEYCODES[key], flags))
    return out


# The key behind each modifier flag (the left one), to let go of after a shortcut.
MODIFIER_KEYS = [(Quartz.kCGEventFlagMaskShift, 56), (Quartz.kCGEventFlagMaskControl, 59),
                 (Quartz.kCGEventFlagMaskAlternate, 58), (Quartz.kCGEventFlagMaskSecondaryFn, 63),
                 (Quartz.kCGEventFlagMaskCommand, 55)]


WRITES = {KEYCODES[k] for k in ("return", "delete", "forwarddelete")}  # keys that change a text, beside those with a letter


def _counted(kind: int) -> int:
    """How many events of a kind have got through to the apps so far, as macOS counts them."""
    return Quartz.CGEventSourceCounterForEventType(Quartz.kCGEventSourceStateCombinedSessionState, kind)


def _lost(downs: int, ups: int) -> bool:
    """The key just pressed came up without ever going down: an app that listens to all keys can lose one on the way (one in
    900 with such an app open). Without it, a number or a word lacks a letter, and what comes after a Return goes wrong."""
    for _ in range(5):
        if _counted(Quartz.kCGEventKeyUp) > ups:  # (asked first: what went down before that is counted by then)
            return _counted(Quartz.kCGEventKeyDown) <= downs
        if _counted(Quartz.kCGEventKeyDown) > downs:
            break
        time.sleep(0.002)
    return False  # (nor when neither is counted: then an app has taken the key for itself, or it is late)


def _key(code: int, flags: int = 0, text: str | None = None, real: bool = False) -> None:
    """A key goes down and up; once more if it got lost on the way. real: the modifiers go down as keys of their own."""
    HANDS.move()
    # (another app can take the press of a shortcut, of Tab or of Escape for itself, and let the rest through)
    ours = real or not flags and (text is not None or code in WRITES)
    try:
        if real:
            _hold(flags)
        for again in (False, True):
            downs, ups = _counted(Quartz.kCGEventKeyDown), _counted(Quartz.kCGEventKeyUp)
            for down in (True, False):
                ev = Quartz.CGEventCreateKeyboardEvent(None, code, down)
                Quartz.CGEventSetFlags(ev, flags)
                if text is not None:
                    Quartz.CGEventKeyboardSetUnicodeString(ev, len(text.encode("utf-16-le")) // 2, text)
                Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)  # goes to the app in front
                time.sleep(0.003)
            if again or not ours or not _lost(downs, ups):
                break
    finally:
        _let_go(flags)  # even when Ctrl-C lands mid-shortcut


def _hold(flags: int) -> None:
    """The keys of these modifiers go down. An app that draws its windows by itself can go by the keys alone, and not by what an event
    says of them."""
    on = 0
    for mask, code in MODIFIER_KEYS:
        if flags & mask:
            on |= mask
            _modifier(code, True, on)


def _let_go(flags: int) -> None:
    """A shortcut's key goes up with its modifiers' flags still on it, and macOS then keeps
    those modifiers held (Command stayed held for minutes after a Cmd+C): let go of each,
    one at a time, as a keyboard does."""
    for mask, code in MODIFIER_KEYS:
        if flags & mask:
            flags &= ~mask
            _modifier(code, False, flags)


def _modifier(code: int, down: bool, flags: int) -> None:
    """A modifier key goes down or up; once more if that got lost on the way, as a key can (_lost): twice down is no more than
    down. Without its Control, a drawing is right clicks: the first opens a menu, and the next ones choose something in it."""
    for _ in range(2):
        before = _counted(Quartz.kCGEventFlagsChanged)
        ev = Quartz.CGEventCreateKeyboardEvent(None, code, down)
        Quartz.CGEventSetFlags(ev, flags)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
        time.sleep(0.003)
        for _ in range(5):
            if _counted(Quartz.kCGEventFlagsChanged) > before:
                return
            time.sleep(0.002)


SHORT_TEXT = 60      # letters: more than would go into a field with a list that follows each letter
LONG_TEXT = 300      # letters: fill() types a longer text AT_ONCE letters at a time. One by one, 2,000 of
AT_ONCE = 8          # them take 15 s
SLOWLY = (0.02, 0.06)  # s between two keys, when it went wrong before
REAL_S = 0.012       # and in an app that goes by the keys themselves


def type_text(text: str, size: int = 1, pause: float = 0.0, real: bool = False) -> str:
    """Type into whatever has keyboard focus in the app in front. real: with the keys that have these letters, as far as there are
    any, for an app that goes by them."""
    _need_ax()
    if real:
        for c in text:
            key = {"\n": "return", "\t": "tab", " ": "space"}.get(c, c)
            _key(KEYCODES.get(key, 0), text=c if len(key) == 1 or c == " " else None)
            time.sleep(REAL_S)
        return f"Typed {text!r}."
    for piece in re.findall(rf"\n|\t|[^\n\t]{{1,{size}}}", text):
        if piece == "\n":
            _key(KEYCODES["return"])
        elif piece == "\t":
            _key(KEYCODES["tab"])
        else:
            _key(0, text=piece)
        time.sleep(pause)
    return f"Typed {text!r} into {frontmost_app()}."


def fill(text: str, instead: bool = False, real: bool = False) -> str:
    """Type into the field with the cursor, instead of what it holds or where the cursor is, and see that
    it stands there. A page that is busy can lose letters ("LEG IcnsEifelToer1007") or take two pieces in
    the wrong order: then again, slower. real: for an app that goes by the keys and tells nothing of its fields."""
    if real:
        if instead:
            press_keys("cmd+a", real=True)
        return type_text(text, real=True)
    size = AT_ONCE if len(text) > LONG_TEXT else 1
    if instead:
        press_keys("cmd+a")
    result = type_text(text, size)
    for pause in SLOWLY:
        if not _garbled(text):
            break
        press_keys("cmd+a")
        result = type_text(text, size if len(text) <= SHORT_TEXT else AT_ONCE, pause)
    return result


def _bare(s: str) -> str:
    return "".join(c for c in s if c.isalnum())


def lost_letters(text: str, now: str) -> bool:
    """Whether what stands there is this text, and nothing else, but with letters missing or in the wrong order. Only
    letters and numbers count: many apps write quotes, dashes and dots in a way of their own. (A field can take only
    the beginning, or write it in its own way, and the parts of a date or a code can have a field each.)"""
    want, has = _bare(text), _bare(now)
    return (want not in has and len(has) > len(want) / 2 and not want.startswith(has)
            and not Counter(has) - Counter(want))


def _garbled(text: str) -> bool:
    """Whether the field with the cursor holds the text just typed, but with letters lost on the way."""
    was, end = None, time.time() + 0.3
    while time.time() < end:
        try:
            el = _get(AX.AXUIElementCreateApplication(front_pid()), "AXFocusedUIElement")
            now = _get(el, "AXValue") if el is not None else None
        except Exception:
            return False
        if not isinstance(now, str) or _bare(text) in _bare(now):
            return False
        if now == was:
            break
        was = now
        time.sleep(0.03)
    return lost_letters(text, was or "")


def press_keys(keys: str, real: bool = False) -> str:
    """Press shortcuts in the app in front, e.g. 'cmd+t' or 'down down return'. real: see type_text."""
    _need_ax()
    for code, flags in parse_keys(keys):
        _key(code, flags, real=real)
        time.sleep(REAL_S if real else 0.05)
    return f"Pressed {keys} in {frontmost_app()}."


def copies() -> int:
    """How often something was put on the clipboard since the Mac started: macOS counts them. What
    is on it isn't read."""
    import AppKit
    return AppKit.NSPasteboard.generalPasteboard().changeCount()


# ---------------------------------------------------------------- media keys

NX_KEYS = {"volume_up": 0, "volume_down": 1, "mute": 7, "play_pause": 16,
           "next_track": 17, "previous_track": 18}


def system_key(name: str, times: int = 1) -> str:
    """Press a media key (volume, mute, play/pause, next, previous), like the keyboard's."""
    import AppKit
    _need_ax()
    HANDS.move()
    code = NX_KEYS[name]
    for _ in range(max(1, min(times, 16))):
        for state in (0xA, 0xB):  # key down, key up
            ev = AppKit.NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
                AppKit.NSEventTypeSystemDefined, (0, 0), state << 8, 0, 0, None, 8,
                (code << 16) | (state << 8), -1)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev.CGEvent())
        time.sleep(0.06)
    return f"Pressed {name.replace('_', ' ')}" + (f" {times} times." if times > 1 else ".")


# ---------------------------------------------------------------- accessibility
# Buttons, fields, tabs, menus... of the app in front, with exact positions. Read only;
# the agent still clicks them with the real pointer.


def _ok(v):
    """Missing attributes come back as an AXValue holding an error: treat them as None."""
    if v is not None and type(v).__name__ == "AXValueRef" \
            and AX.AXValueGetType(v) == AX.kAXValueAXErrorType:
        return None
    return v


def _attrs(el, names: list[str]) -> list:
    return _told(el, names)[0]


BUSY = -25204        # what macOS says when an app didn't answer in time,
GONE = -25202        # and when a thing isn't there any more


def _told(el, names: list[str], secs: float = 0.0) -> tuple[list, int]:
    """What a thing says about itself, and the error when it says nothing. secs: so long it may take
    (else the usual time, a quarter of a second)."""
    if secs:
        AX.AXUIElementSetMessagingTimeout(el, secs)
    err, vals = AX.AXUIElementCopyMultipleAttributeValues(el, names, 0, None)
    if secs:
        AX.AXUIElementSetMessagingTimeout(el, 0)
    return ([None] * len(names), err or BUSY) if err or vals is None else ([_ok(v) for v in vals], 0)


def _get(el, name: str):
    err, v = AX.AXUIElementCopyAttributeValue(el, name, None)
    return None if err else _ok(v)


def _place(pos, size, least: float = 2) -> tuple[float, float, float, float] | None:
    """Screen-point frame -> fractions of the main display (left, top, right, bottom), also of what is
    off it: 1.5 from the top is half a screen further down. least: smaller than that isn't there."""
    if pos is None or size is None:
        return None
    ok1, p = AX.AXValueGetValue(pos, AX.kAXValueCGPointType, None)
    ok2, z = AX.AXValueGetValue(size, AX.kAXValueCGSizeType, None)
    if not (ok1 and ok2) or z.width < least or z.height < least:
        return None
    b = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
    l, t = (p.x - b.origin.x) / b.size.width, (p.y - b.origin.y) / b.size.height
    return l, t, l + z.width / b.size.width, t + z.height / b.size.height


def _frame(pos, size) -> tuple[float, float, float, float] | None:
    """The part of it that is on the main display."""
    f = _place(pos, size)
    if f is None or f[2] <= 0 or f[3] <= 0 or f[0] >= 1 or f[1] >= 1:
        return None  # off this display
    return max(f[0], 0.0), max(f[1], 0.0), min(f[2], 1.0), min(f[3], 1.0)


@dataclass
class Element:
    """Something you can click or type into, read through Accessibility."""
    role: str            # button, link, tab, text field, checkbox, item, menu, ...
    label: str
    left: float          # fractions of the screen from the top-left
    top: float
    right: float
    bottom: float
    state: str = ""      # "on" / "off" for checkboxes and switches
    at: tuple | None = None  # where its name stands in it, if the window tells that (eyes.Thing.at)

    @property
    def center(self) -> tuple[float, float]:
        return (self.left + self.right) / 2, (self.top + self.bottom) / 2


ROLES = {"AXButton": "button", "AXLink": "link", "AXTextField": "text field",
         "AXSearchField": "search field", "AXTextArea": "text area", "AXComboBox": "text field",
         "AXCheckBox": "checkbox", "AXRadioButton": "option", "AXPopUpButton": "pop-up menu",
         "AXMenuButton": "menu button", "AXRow": "item", "AXCell": "item",
         "AXDisclosureTriangle": "disclosure triangle", "AXSlider": "slider",
         "AXImage": "icon", "AXMenuBarItem": "menu", "AXTab": "tab", "AXDockItem": "dock item"}
_WANT = ["AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXPlaceholderValue", "AXHelp",
         "AXValue", "AXPosition", "AXSize", "AXChildren"]
_FACTS = [*_WANT[:-1], "AXParent"]
# A window's own title-bar buttons, named for what they act on: the app calls the red one
# "close button", which doesn't say that it closes the whole window with all its tabs
_WINDOW_BUTTONS = {"AXCloseButton": "close window", "AXMinimizeButton": "minimize window",
                   "AXZoomButton": "zoom window", "AXFullScreenButton": "full screen window"}


def _row_label(el, depth: int = 0) -> str:
    """Text inside a list row or cell (Finder file names, sidebar items)."""
    out = []
    for ch in (_get(el, "AXChildren") or [])[:8]:
        role, title, value, desc = _attrs(ch, ["AXRole", "AXTitle", "AXValue", "AXDescription"])
        if role in ("AXStaticText", "AXTextField") and value:
            out.append(str(value))
        elif role in ("AXButton", "AXImage") and (title or desc):
            continue
        elif depth < 2:
            out.append(_row_label(ch, depth + 1))
        if sum(map(len, out)) > 60:
            break
    return " ".join(x for x in out if x).strip()


_AWAKE: set[int] = set()


def _wake(app, pid: int) -> None:
    """Chrome, Edge, Brave, Slack, VS Code and other Chromium or Electron apps build their
    accessibility tree only when asked to. Ask once per process; other apps ignore it."""
    if pid in _AWAKE:
        return
    _AWAKE.add(pid)
    try:
        AX.AXUIElementSetAttributeValue(app, "AXManualAccessibility", True)
    except Exception:
        pass


def ink(img, box) -> tuple[float, float, float] | None:
    """The colour of the writing in part of a picture (box as fractions of it): the pixels
    least like the background around them, averaged; (r, g, b) from 0 to 1."""
    W, H = Quartz.CGImageGetWidth(img), Quartz.CGImageGetHeight(img)
    l, t, r, b = box
    x, y = int(l * W), int(t * H)
    w, h = max(1, int((r - l) * W)), max(1, int((b - t) * H))
    part = Quartz.CGImageCreateWithImageInRect(img, Quartz.CGRectMake(x, y, w, h))
    if part is None:
        return None
    w, h = min(w, 400), min(h, 60)
    buf = bytearray(w * h * 4)
    ctx = Quartz.CGBitmapContextCreate(buf, w, h, 8, w * 4, Quartz.CGColorSpaceCreateDeviceRGB(),
                                       Quartz.kCGImageAlphaPremultipliedLast)
    if ctx is None:
        return None
    Quartz.CGContextDrawImage(ctx, Quartz.CGRectMake(0, 0, w, h), part)
    px = [(buf[i], buf[i + 1], buf[i + 2]) for i in range(0, len(buf), 4)]
    edge = px[:w] + px[-w:]
    bg = tuple(sorted(c[k] for c in edge)[len(edge) // 2] for k in range(3))
    far = sorted(px, key=lambda c: -sum(abs(c[k] - bg[k]) for k in range(3)))[:max(4, len(px) // 12)]
    if sum(abs(far[-1][k] - bg[k]) for k in range(3)) < 60:
        return None  # hardly any writing here
    return tuple(sum(c[k] for c in far) / len(far) / 255 for k in range(3))


def ink_gaps(img, box, contrast: int = 120) -> list[tuple[float, float]] | None:
    """The gaps between pieces of writing in part of a picture (box as fractions of it): each
    run of columns with no writing that has writing on both sides, as (left, right) fractions of
    the picture's width, left to right. Text recognition's word boxes can be a few points off;
    the gaps say where letters really end and begin. None if the part can't be read."""
    got = _inked(img, box, contrast)
    if got is None:
        return None
    x0, W, inked = got
    gaps, start = [], None
    for x, on in enumerate(inked):
        if not on and start is None and x and inked[x - 1]:
            start = x
        elif on and start is not None:
            gaps.append(((x0 + start) / W, (x0 + x) / W))
            start = None
    return gaps


def ink_start(img, box, contrast: int = 120) -> float | None:
    """Where the writing in part of a picture begins (box and answer as fractions of it). None if
    there is none, if it begins before the part does, or if the part can't be read."""
    got = _inked(img, box, contrast)
    if got is None or not any(got[2]) or got[2][0]:
        return None
    return (got[0] + got[2].index(True)) / got[1]


def _inked(img, box, contrast: int) -> tuple[int, int, list[bool]] | None:
    """Which columns of part of a picture have writing: (its first column, the picture's width,
    a yes or no for each)."""
    W, H = Quartz.CGImageGetWidth(img), Quartz.CGImageGetHeight(img)
    l, t, r, b = box
    x0, y0 = max(0, int(l * W)), max(0, int(t * H))
    x1, y1 = min(W, int(math.ceil(r * W))), min(H, int(math.ceil(b * H)))
    w, h = x1 - x0, y1 - y0
    if w < 3 or h < 3 or w * h > 200_000:
        return None
    part = Quartz.CGImageCreateWithImageInRect(img, Quartz.CGRectMake(x0, y0, w, h))
    if part is None:
        return None
    buf = bytearray(w * h * 4)
    ctx = Quartz.CGBitmapContextCreate(buf, w, h, 8, w * 4, Quartz.CGColorSpaceCreateDeviceRGB(),
                                       Quartz.kCGImageAlphaPremultipliedLast)
    if ctx is None:
        return None
    Quartz.CGContextDrawImage(ctx, Quartz.CGRectMake(0, 0, w, h), part)
    rim = list(range(0, w * 4, 4)) + list(range((h - 1) * w * 4, h * w * 4, 4))  # top, bottom rows
    edge = [tuple(buf[i:i + 3]) for i in rim]  # mostly background: its colour is their median
    bg = tuple(sorted(c[k] for c in edge)[len(edge) // 2] for k in range(3))
    inked = [any(abs(buf[i] - bg[0]) + abs(buf[i + 1] - bg[1]) + abs(buf[i + 2] - bg[2]) > contrast
                 for i in range(x * 4, w * h * 4, w * 4)) for x in range(w)]
    return x0, W, inked


MAIN_PART = "main part"  # the role of the element that says where a web page's own text is


KINDS = {"AXButton": "button", "AXLink": "link", "AXTextField": "text field",
         "AXTextArea": "text area", "AXSearchField": "search field", "AXComboBox": "text field",
         "AXCheckBox": "checkbox", "AXRadioButton": "option", "AXPopUpButton": "pop-up menu",
         "AXMenuButton": "menu button", "AXMenuItem": "menu item", "AXTab": "tab",
         "AXDisclosureTriangle": "disclosure triangle", "AXSlider": "slider",
         "AXIncrementor": "stepper", "AXRow": "item", "AXCell": "item", "AXImage": "picture",
         "AXHeading": "heading", "AXStaticText": "text"}
FIELDS = ("text field", "search field", "text area")


@dataclass
class Node:
    """An element of the window."""
    depth: int
    role: str
    sub: str
    name: str            # its title, description, placeholder or help
    value: str
    box: tuple | None    # left, top, right, bottom as fractions of the screen
    typed: bool = True   # a combo box that words can be typed into (else it opens a list)
    cursor: bool = False  # it has the keyboard focus
    hint: str = ""       # a field's placeholder
    far: int = 0         # it comes into view by scrolling: 1 further down, -1 further up. Its box is
    part: tuple = ()     # where it would be then, and this the part of the window that scrolls
    span: tuple = ()     # a slider that lies flat: the lowest and the highest it can be set to
    el: object = field(default=None, compare=False, repr=False)  # what macOS knows it by: it stays the
    #                                                              same when its name changes


BEYOND_S = 0.1       # s: a look may take so much longer for what comes into view by scrolling,
MOST_BEYOND = 400    # and tell so many elements of it
SHOWS = 0.002        # at least this much of the screen's width and height, or it isn't in view
MENU_ROW = 0.026     # a menu that is longer than the screen has an arrow over its first and last row
DRAWN = {"AXCheckBox", "AXRadioButton", "AXSlider"}  # many pages hide these and draw their own: any
#                                                      size counts
ANSWER_S = 0.4       # s: a thing may take so long to say what is in it. What takes longer isn't waited for
MOST_FOUND = 6       # places where a page has the words of a name,
FINDS = ["AXLinkSearchKey", "AXButtonSearchKey", "AXHeadingSearchKey", "AXCheckBoxSearchKey",  # among these kinds
         "AXControlSearchKey", "AXStaticTextSearchKey"]
MOVED_S = 0.1        # so long it may take to say where it is right before a click
PANELS = 8           # windows up to this level lie among those of the apps; menus and pointers are above it
SLOW: dict = {}      # (_look): where that was, by the page and the way to it, and when; and for so many
SLOW_FOR = 60.0      # seconds it isn't asked again, as such a question holds the page up, too
READ_S = 6.0         # s: reading a whole page or document may take this long
MOST_READ = 8000


class Nodes(list):
    """What a look has read by its names. unknown: the parts of the window that didn't tell in time what is
    in them. That isn't the same as nothing: what stands there is read from a picture (Brain.near)."""
    unknown: tuple = ()


def window_nodes(pid: int | None = None, budget: float = 0.6, most: int = 1500,
                 beyond: bool = False, letters: int = 0, named: Sequence[str] = ()) -> list[Node]:
    """The elements of the window in front, words included, in the order the app tells them. Those in
    view, and with `beyond` also those that come into view by scrolling (Node.far), as far as there is
    time. The window's own parts come first: a page that is loading answers slowly, and its browser's
    tabs are needed then, too. letters: read on from the top instead, wherever it is, until so many
    letters are read. named: where the page has these words, wherever that is on it.
    budget: a look may take so long. Mostly it takes a tenth of it. If something goes away while it
    looks, it looks again: that was no look at one and the same page."""
    pid = pid or front_pid()
    if pid is None:
        return []
    app = AX.AXUIElementCreateApplication(pid)
    _wake(app, pid)
    win = _get(app, "AXFocusedWindow") or _get(app, "AXMainWindow")
    if win is None:
        return []
    end = time.time() + (READ_S if letters else budget)
    while True:
        out, gone = _look(app, win, end, most, beyond, letters, named)
        if not gone or time.time() > end:
            return out


def _look_up(area, name: str) -> list:
    """Where a page has these words: it says so in a few milliseconds, however long it is. If they aren't there, with
    fewer of them, as a page can call it a little differently."""
    words = name.split()
    for some in [words, *(words[:n] for n in (4, 3, 2) if n < len(words)), *(words[-n:] for n in (3, 2) if n < len(words))]:
        err, found = AX.AXUIElementCopyParameterizedAttributeValue(area, "AXUIElementsForSearchPredicate", {
            "AXDirection": "AXDirectionNext", "AXImmediateDescendantsOnly": False, "AXVisibleOnly": False,
            "AXResultsLimit": MOST_FOUND, "AXSearchKey": FINDS, "AXSearchText": " ".join(some)}, None)
        if err or found:
            return [] if err else list(found)
    return []


def _look(app, win, end: float, most: int, beyond: bool, letters: int, named: Sequence[str] = ()) -> tuple[Nodes, bool]:
    """One look (window_nodes), and whether something went away meanwhile."""
    focus = _get(app, "AXFocusedUIElement")
    later: list[tuple] = []  # what isn't in view: its place in the row, whether it is down or up, it
    pages: list[tuple] = []  # a page's place in the row, and what is in it
    unknown: list[tuple] = []  # where something didn't say in time what is in it
    errors: list[int] = [0]  # the last thing's, and whether one went away
    silent: set[int] = set()

    def ask(el, names: list[str], secs: float) -> list | None:
        values, errors[0] = _told(el, names, max(0.05, secs))
        silent.add(errors[0])
        return None if errors[0] else values

    def place_of(told: list, part: tuple) -> tuple | None:
        """Its role, its place, whether that is further down or up, and whether the page hides it; None if
        there is nothing to see of it."""
        role, pos, size = str(told[0] or ""), *told[7:9]
        place, far, hidden = _place(pos, size, 0 if role in DRAWN else 2), 0, False
        if role in ("AXMenuBar", "AXColumn"):  # (a table's cells come with its rows)
            return None
        if pos is not None and role != "AXWindow":
            if place is None or place[0] >= 1 or place[2] <= 0:
                return None  # nothing to see, or beside the screen
            hidden = role in DRAWN and place[3] - place[1] < 3 * SHOWS
            if (min(place[3], part[3]) - max(place[1], part[1]) <= SHOWS * (not hidden)):
                far = 1 if place[1] + place[3] > part[1] + part[3] else -1
        return role, place, far, hidden

    def node(el, depth: int, part: tuple, told: list, at: tuple, end: float) -> Node:
        role, place, far, hidden = at
        _, sub, title, desc, hint, help_, value, pos, size = told[:9]
        if role == "AXWebArea":
            value = str((ask(el, ["AXURL"], end - time.time()) or [""])[0] or "")  # its address
        secret = str(sub or "") == "AXSecureTextField"
        return Node(depth, role, str(sub or ""), str(title or desc or hint or help_ or ""),
                    str(value) if isinstance(value, (str, int, float)) and not secret else "",
                    place if far or hidden else _shown(_frame(pos, size), part),
                    role != "AXComboBox" or _typed(el),
                    KINDS.get(role) in FIELDS and focus is not None and el == focus,
                    str(hint or ""), far, part, _span(el) if role == "AXSlider" else (), el)

    def walk(stack: list, end: float, most: int, view: bool, page: str = "", busy: bool = False
             ) -> list[Node]:
        """What is in these, and in that, and so on. view: leaves what isn't in view for later, with all
        that is inside of it. page: the address of the page it is in; without one it is the window's own
        parts, and what is in a page is left for later, too. busy: that page is still loading.
        A page that is at work on one answer gives no other meanwhile, so it ends at the first that takes
        too long: the rest of what it was to read is unknown."""
        out, read = [], 0
        while stack and len(out) < most and read < (letters or math.inf):
            if time.time() >= end:
                unknown.extend(x[4] for x in stack)
                break
            # part: what of the window shows what is inside of it. way: how it is reached. around: the box
            el, depth, part, way, around = stack.pop()  # of what it is in, as its own isn't known yet
            slow = bool(page) and time.time() - SLOW.get((page, way), 0.0) < SLOW_FOR
            told = ask(el, _FACTS if slow else _WANT, ANSWER_S)
            if told is None:
                if errors[0] == BUSY:
                    unknown.append(around)
                    if page:
                        if not busy:
                            SLOW[page, way] = time.time()
                        unknown.extend(x[4] for x in stack)
                        break
                continue
            told = [*told[:-1], ()] if slow else told
            at = place_of(told, part)
            if at is None:
                continue  # (with all that is inside of it)
            role, place, far, _ = at
            if role in ("AXRow", "AXCell") and place and (place[0] >= around[2] or place[2] <= around[0]):
                continue  # beside its table, which cuts it off, such as the next month of a calendar
            if far and view:
                later.append((len(out), far, (el, depth, part, way, around), role == "AXMenuItem"))
                continue
            out.append(node(el, depth, part, told, at, end))
            box, kids = out[-1].box, told[9]
            if slow and box:
                unknown.append(box)
            read += len(out[-1].value or out[-1].name) if role != "AXWebArea" else 0
            if box and not far and role in ("AXScrollArea", "AXWebArea"):
                part = box
            elif box and kids and role == "AXMenu":
                first, last = (_place(*_attrs(k, ["AXPosition", "AXSize"])) for k in (kids[0], kids[-1]))
                part = (box[0], box[1] + MENU_ROW * bool(first and first[1] < box[1] - SHOWS),
                        box[2], box[3] - MENU_ROW * bool(last and last[3] > box[3] + SHOWS))
            inside = [(k, depth + 1, part, (*way, n), box or around) for n, k in enumerate(kids or ())][::-1]
            if not page and role == "AXWebArea":
                pages.append((len(out), inside, out[-1].value.split("?")[0] or "a page"))
            elif depth < 60:
                stack.extend(inside)
        return out

    top = [(win, 0, (0.0, 0.0, 1.0, 1.0), (), (0.0, 0.0, 1.0, 1.0))]
    most = MOST_READ if letters else most
    out = walk(top, end, most, not letters)
    busy = any(n.role == "AXButton" and n.name.lower().startswith("stop") for n in out)
    for at, inside, page in reversed(pages):
        outside, later[:] = list(later), []
        got = walk(inside, end, most - len(out), not letters, page, busy)
        later[:] = sorted([(n + len(got) * (n >= at), *x) for n, *x in outside]
                          + [(n + at, *x) for n, *x in later], key=lambda x: x[0])
        out[at:at] = got
    asked: list[Node] = []  # what the job calls by its name
    for area in [n for n in out if n.role == "AXWebArea" and n.box] if named and not unknown else ():
        AX.AXUIElementSetMessagingTimeout(area.el, ANSWER_S)
        for el in [el for name in named if time.time() < end for el in _look_up(area.el, name)]:
            if any(el == n.el for n in (*out, *asked)):
                continue
            told = ask(el, _WANT, ANSWER_S)
            at = place_of(told, area.box) if told else None
            if at and at[2]:
                asked.append(node(el, area.depth + 1, area.box, told, at, end))
        AX.AXUIElementSetMessagingTimeout(area.el, 0)
    out = Nodes(out)
    out.unknown = tuple(dict.fromkeys(unknown))
    gone = GONE in silent
    if asked and (letters or not beyond or not later):
        out.extend(asked)
    if letters or not beyond or not later:
        return out, gone
    begun, more = time.time(), {}

    def read(rows: list[int], part: float) -> None:
        """Up to so much of the time and of the room there is."""
        for i in rows:
            end, room = begun + BEYOND_S * part, int(MOST_BEYOND * part) - sum(map(len, more.values()))
            if i not in more and room > 0 and time.time() < end:
                more[i] = walk([later[i][2]], end, room, False, "what isn't in view")
    read([i for i, x in enumerate(later) if x[3]], 1.0)  # an open menu
    down, up = ([i for i, x in enumerate(later) if x[1] == way and not x[3]] for way in (1, -1))
    # further up, from both ends: a long page below would leave no room for the search field at its top
    read([i for two in zip(up, reversed(up)) for i in two], 0.25)
    read(down + up[::-1], 1.0)
    whole, begin = [], 0
    for i, (at, *_) in enumerate(later):
        whole += out[begin:at] + more.get(i, [])
        begin = at
    whole = Nodes(whole + out[begin:])
    whole.unknown = out.unknown  # (what comes by scrolling may be known in part only)
    whole.extend(a for a in asked if not any(a.el == n.el for n in whole))
    return whole, gone


def _shown(box: tuple | None, part: tuple) -> tuple | None:
    """What of an element shows in the part of the window that it is in (a page that is scrolled
    lies under the browser's toolbar); None if nothing does."""
    if not box:
        return None
    l, t, r, b = max(box[0], part[0]), max(box[1], part[1]), min(box[2], part[2]), min(box[3], part[3])
    return (l, t, r, b) if r - l > SHOWS and b - t > SHOWS else None


def _span(el) -> tuple:
    lo, hi, way = _attrs(el, ["AXMinValue", "AXMaxValue", "AXOrientation"])
    flat = isinstance(lo, (int, float)) and isinstance(hi, (int, float)) and "Vertical" not in str(way)
    return (float(lo), float(hi)) if flat and hi > lo else ()


def _typed(el) -> bool:
    """Words can be typed into this combo box."""
    err, can = AX.AXUIElementIsAttributeSettable(el, "AXValue", None)
    return bool(can) and not err


def ui_elements(budget: float = 0.15, limit: int = 150) -> list[Element]:
    """Clickable things in the front app's window and its menu bar, with labels and frames. And a
    web page's main part (HTML's <main>), which leaves out banners, menus and what is below it."""
    pid = front_pid()
    if pid is None:
        return []
    app = AX.AXUIElementCreateApplication(pid)
    _wake(app, pid)
    out: list[Element] = []
    for item in (_get(_get(app, "AXMenuBar"), "AXChildren") or []) if _get(app, "AXMenuBar") else []:
        title, pos, size = _attrs(item, ["AXTitle", "AXPosition", "AXSize"])
        f = _frame(pos, size)
        if title and f and str(title) != "Apple":
            out.append(Element("menu", str(title), *f))
    win = _get(app, "AXFocusedWindow") or _get(app, "AXMainWindow")
    if win is None:
        return out
    t0 = time.time()
    stack = [(win, "", 0)]
    seen = 0
    visited: set = set()  # with no window, an app gives itself, and lists itself as its own child
    while stack and time.time() - t0 < budget and len(out) < limit:
        el, parent, depth = stack.pop()
        try:
            if el in visited:
                continue
            visited.add(el)
        except TypeError:
            pass
        role, sub, title, desc, placeholder, help_, value, pos, size, kids = _attrs(el, _WANT)
        seen += 1
        role = str(role or "")
        if role == "AXMenuBar" or (role == "AXApplication" and depth > 0):
            continue  # the menu bar was read above
        f = _frame(pos, size)
        if role != "AXWindow" and pos is not None and f is None:
            continue  # off screen: skip it and everything inside
        if sub == "AXLandmarkMain" and f:
            out.append(Element(MAIN_PART, "", *f))
        kind = ROLES.get(role)
        if kind == "option" and parent == "AXTabGroup":
            kind = "tab"
        if sub == "AXSwitch":
            kind = "switch"
        if sub == "AXTabButton":
            kind = "tab"
        if kind and f:
            if kind == "item":
                label = _row_label(el)
            else:
                label = str(title or desc or placeholder or help_ or "")
                if parent == "AXWindow" and str(sub or "") in _WINDOW_BUTTONS:
                    label = _WINDOW_BUTTONS[str(sub)]
                if not label and kind in ("link", "button"):
                    label = _row_label(el)
            label = " ".join(label.split())[:70]
            state = ""
            if kind in ("checkbox", "switch") and value is not None:
                state = "on" if str(value) in ("1", "True") else "off"
            elif kind == "tab" and str(value) in ("1", "True"):
                state = "in front"  # the selected tab of a tab bar
            if label or kind in ("text field", "search field", "text area"):
                out.append(Element(kind, label, *f, state=state))
            if kind in ("item", "link", "button", "tab", "icon"):
                continue  # their insides are covered by the label
        if kids and depth < 40:
            stack.extend((k, role, depth + 1) for k in reversed(list(kids)))
    return out


# ---------------------------------------------------------------- Finder's files
# For a step that takes many files at once. ui_elements reads what is in view, and stops when its
# time is up; this reads every file of the folder, also those further down than the window shows.


@dataclass
class File:
    """A file or folder that Finder lists."""
    name: str
    folder: bool
    spot: tuple[float, float]  # its icon, where to click it: fractions of the screen, outside
    #                            the window (or the screen) when it is scrolled out of view
    shown: bool                # it can be clicked there now
    selected: bool
    key: str                   # tells it from another one with the same name


@dataclass
class Files:
    """What Finder's window in front lists, or the desktop."""
    files: list[File]          # from the top
    area: tuple[float, float, float, float]  # the part of the screen that shows them
    picked: int = 0            # how many are selected, also of those not in `files`
    whole: bool = False        # all that is there was read, and it is the only list
    columns: bool = False      # the view as columns: this is the last one,
    before: Files | None = None  # and this the one left of it, if it is in view
    more: int | None = None    # as icons: how many others there are, which only a scroll brings

    def moved(self, view: Files) -> Files:
        """The whole list after a scroll, from a new look at the part of it now in view, with
        the files in it that weren't known yet."""
        now, known = {f.key: f for f in view.files}, {f.key for f in self.files}
        both = next((f for f in self.files if f.key in now), None)
        dx, dy = (b - a for a, b in zip(both.spot, now[both.key].spot)) if both else (0.0, 0.0)
        files = [now.get(f.key) or replace(f, spot=(f.spot[0] + dx, f.spot[1] + dy), shown=False)
                 for f in self.files]
        new = [f for f in view.files if f.key not in known]
        up = new and files and new[0].spot[::-1] < files[0].spot[::-1]
        files = new + files if up else files + new
        if view.more is None:
            return replace(view, whole=self.whole, files=files)
        return replace(view, whole=self.whole, files=files, picked=sum(f.selected for f in files),
                       more=max(0, len(view.files) + view.more - len(files)))


def finder_files(whole: bool = True, budget: float = 6.0) -> Files | None:
    """The files and folders in Finder's window in front, or those on the desktop when it has
    none: those in view first, and with `whole`, in a list, as many of the others as it can read in
    `budget` s (about 4 ms each). As icons, those near the view, and how many `more` there are.
    None if Finder isn't in front or lists no files."""
    end = time.time() + budget
    if frontmost_app() != "Finder":
        return None
    app = AX.AXUIElementCreateApplication(front_pid())
    top = _get(app, "AXFocusedWindow") or _get(app, "AXMainWindow") or next(
        (k for k in _get(app, "AXChildren") or [] if _get(k, "AXRole") == "AXScrollArea"), None)
    if top is None:
        return None
    desktop = _get(top, "AXRole") == "AXScrollArea"
    lists: dict[tuple, list[File]] = {}  # by the part of the window they are in: one for each
    picked: dict[tuple, int] = {}        # column in the view as columns
    more: dict[tuple, int] = {}
    all_read, columns = True, False
    x0, y0, w, h = _usable()
    stack = [(top, (x0, y0, x0 + w, y0 + h), 0)]
    while stack:
        el, area, depth = stack.pop()
        role, pos, size, name, url, chosen, kids = _attrs(el, [
            "AXRole", "AXPosition", "AXSize", "AXFilename", "AXURL", "AXSelected", "AXChildren"])
        box = _points(pos, size)
        if role in ("AXToolbar", "AXMenuBar") or depth > 14:
            continue
        if role == "AXScrollArea" and box:
            area = (max(area[0], box[0]), max(area[1], box[1]),
                    min(area[2], box[2]), min(area[3], box[3]))
            if area[0] >= area[2] or area[1] >= area[3]:
                continue  # a column scrolled out of the window
        columns |= role == "AXBrowser"
        if role == "AXList":  # as icons, it has only those near the view. (It tells the others too
            # when asked for them by their number, but then a click on them does nothing: macOS 26)
            n = AX.AXUIElementGetAttributeValueCount(el, "AXChildren", None)[1] or 0
            more[area] = more.get(area, 0) + max(0, n - len(kids or []))
        if role in ("AXOutline", "AXTable"):
            head = _get(el, "AXHeader")  # Name, Date Modified...: rows scroll away under it
            parts = [] if head is None else [head, *(_get(head, "AXChildren") or [])]
            ends = [_points(*_attrs(p, ["AXPosition", "AXSize"])) for p in parts]
            under = (area[0], max([area[1], *(e[3] for e in ends if e)]), area[2], area[3])
            files, done = _rows(el, end, whole)
            lists.setdefault(under, []).extend(files)
            picked[under] = len(_get(el, "AXSelectedRows") or [])
            all_read &= done or not files
        elif name and box:
            if desktop and not url:  # a stack: it hides the files in it
                all_read = False
            else:
                lists.setdefault(area, []).append(
                    File(str(name), _is_folder(url), ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2),
                         True, bool(chosen), str(url or name)))
        else:
            stack.extend((k, area, depth + 1) for k in reversed(list(kids or [])))
    lists = {a: fs for a, fs in lists.items() if fs}
    if not lists:
        return None
    over = _windows() if desktop else []  # they cover what is on the desktop
    bx, by, bw, bh = _display()
    out = None
    for area in sorted(lists, key=lambda a: a[0])[-2 if columns else -1:]:
        for f in lists[area]:
            x, y = f.spot
            f.shown = (area[0] <= x <= area[2] and area[1] + 4 <= y <= area[3] - 4
                       and not any(l <= x <= r and t <= y <= b for l, t, r, b in over))
            f.spot = ((x - bx) / bw, (y - by) / bh)
        out = Files(lists[area], ((area[0] - bx) / bw, (area[1] - by) / bh,
                                  (area[2] - bx) / bw, (area[3] - by) / bh),
                    picked.get(area, sum(f.selected for f in lists[area])),
                    whole and all_read and len(lists) == 1 and not columns and not more.get(area),
                    columns, out, more.get(area))
    return out


def _rows(table, end: float, whole: bool) -> tuple[list[File], bool]:
    """The files in the rows of a list (points), top to bottom, read until `end`, or only those in
    view, and whether every row was read; none for the sidebar, whose rows have no file."""
    rows = list(_get(table, "AXVisibleRows") or [])
    if whole:
        first = set(rows)
        rows += [r for r in _get(table, "AXRows") or [] if r not in first]
    out: list[File] = []
    at = None  # in which cell of a row the name is, and where in it: the same in every row
    done = whole
    for n, row in enumerate(rows):
        if (n == 12 and not out) or time.time() > end:
            done = False
            break
        pos, size, picked, cells = _attrs(row, ["AXPosition", "AXSize", "AXSelected", "AXChildren"])
        line, cells, parts = _points(pos, size), list(cells or []), {}
        for c, p in [at] if at else [(c, p) for c in range(2) for p in range(4)]:
            if c not in parts:
                parts[c] = list(_get(cells[c], "AXChildren") or []) if c < len(cells) else []
            if p >= len(parts[c]):
                continue
            name, url, pos, size = _attrs(parts[c][p], ["AXFilename", "AXURL", "AXPosition",
                                                        "AXSize"])
            box = _points(pos, size)
            if name and line and box:
                at = c, p  # (its icon is left of the name: a click there doesn't start renaming)
                out.append(File(str(name), _is_folder(url), (box[0] - 12, (line[1] + line[3]) / 2),
                                True, bool(picked), str(url or f"{name} {n}")))
                break
    return sorted(out, key=lambda f: f.spot[1]), done


def own_folder(name: str) -> set[str]:
    """What Finder calls one of the Mac's own folders in any language: "Pictures", "Bilder"...
    (Its address there is only a number.)"""
    out = {name}
    for path in glob.glob("/System/Library/CoreServices/SystemFolderLocalizations/*.lproj/*.strings"):
        try:
            with open(path, "rb") as f:
                out.add(plistlib.load(f).get(name) or name)
        except (OSError, ValueError):
            continue
    return out


def _is_folder(url) -> bool:
    """A folder's address ends with a slash. So does that of an app, or of another file that is a
    folder inside, which its ending tells."""
    path = str(url or "")
    if not path.endswith("/"):
        return False
    ext = os.path.splitext(path.rstrip("/"))[1][1:]
    if not ext:
        return True
    global _types
    if _types is None:
        import objc
        try:
            objc.loadBundle("UniformTypeIdentifiers", {}, "/System/Library/Frameworks/"
                            "UniformTypeIdentifiers.framework")
            _types = objc.lookUpClass("UTType")
        except (ImportError, objc.error):
            _types = False
    kind = _types.typeWithFilenameExtension_(ext) if _types else None
    package = _types.typeWithIdentifier_("com.apple.package") if _types else None
    return not (kind and package and kind.conformsToType_(package))


_types = None


def _points(pos, size) -> tuple[float, float, float, float] | None:
    """Left, top, right, bottom in screen points, also of what is off the screen."""
    if pos is None or size is None:
        return None
    ok1, p = AX.AXValueGetValue(pos, AX.kAXValueCGPointType, None)
    ok2, z = AX.AXValueGetValue(size, AX.kAXValueCGSizeType, None)
    return (p.x, p.y, p.x + z.width, p.y + z.height) if ok1 and ok2 else None


def _display() -> tuple[float, float, float, float]:
    b = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
    return b.origin.x, b.origin.y, b.size.width, b.size.height


def _usable() -> tuple[float, float, float, float]:
    """The main display without the menu bar and the Dock: x, y, width, height in points."""
    import AppKit
    x, y, w, h = _display()
    try:
        whole, free = (AppKit.NSScreen.screens()[0].frame(),  # (measured from the bottom left)
                       AppKit.NSScreen.screens()[0].visibleFrame())
        top = whole.size.height - free.origin.y - free.size.height
        return x + free.origin.x, y + top, free.size.width, free.size.height
    except (IndexError, AttributeError):
        return x, y, w, h


def _windows() -> list[tuple[float, float, float, float]]:
    """Where the ordinary windows on the screen are, in points."""
    out = []
    for w in Quartz.CGWindowListCopyWindowInfo(
            Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
            Quartz.kCGNullWindowID) or []:
        b = w.get("kCGWindowBounds") or {}
        if int(w.get("kCGWindowLayer") or 0) == 0 and float(w.get("kCGWindowAlpha") or 0) > 0:
            x, y = float(b.get("X", 0)), float(b.get("Y", 0))
            out.append((x, y, x + float(b.get("Width", 0)), y + float(b.get("Height", 0))))
    return out


def scroll_files(shot: Shot, there: Files, f: File) -> str:
    """Scroll Finder's list until a file further up or down is in the middle of it, or one further
    along the strip of the view as a gallery."""
    l, t, r, b = there.area
    if l <= f.spot[0] <= r:
        scroll_by(shot, (l + r) / 2, (t + b) / 2, 0.0, f.spot[1] - (t + b) / 2)
    else:
        scroll_by(shot, (l + r) / 2, f.spot[1], f.spot[0] - (l + r) / 2, 0.0)
    return f"Scrolled to {f.name}."


@dataclass
class MenuItem:
    path: str            # "View > Show Sidebar"
    keys: str            # its keyboard shortcut, e.g. "cmd+alt+s", or ""
    ref: object = None   # the AXUIElement, to press it
    enabled: bool = True  # False: dimmed when the menus were read (nothing selected for it yet)


# Left out of the menu list, in any language: the Apple menu (the first one), Services, and
# lists of your own files, folders, pages and windows. Menus are told apart by AppKit's own
# names for them in every language macOS has ("Open Recent" is "Benutzte Dokumente" on a Mac
# in German), by the Clear Menu item such lists end with, and by shortcuts. Chrome's names
# (Profiles, Bookmarks Bar) are known in English only.
_SKIP_MENUS = {"Apple", "Services", "Open Recent", "Recent Items", "Recent Folders",
               "Profiles", "Bookmarks Bar", "Favorites"}
_APPKIT_NAMES = ("Open Recent", "Recent Items", "Services", "Clear Menu", "Window")
_appkit_names: dict[str, set[str]] = {}
# Browsers list your pages in History and Bookmarks: recently closed and visited pages, day by
# day, bookmark folders. A browser's menu with one of these shortcuts (Back, Show History, Add
# Bookmark...) is such a menu, whatever its name. Only its commands with a shortcut are kept,
# and these without one; never a submenu, a section under a disabled heading (Chrome's
# "Recently Closed"), or ⇧⌘T unless it is one of these (Chrome gives it to the last closed page).
_PAGE_LISTS = {"History", "Bookmarks"}  # in any app
_PAGE_LIST_KEYS = {"cmd+y", "cmd+[", "cmd+]", "shift+cmd+h", "alt+cmd+b", "cmd+d",
                   "shift+cmd+d", "shift+cmd+o"}
_PAGE_LIST_COMMANDS = {"Show History", "Show Full History", "Show All History",
                       "Clear History…", "Clear Browsing Data…", "Clear Recent History…",
                       "Return to Search Results", "Reopen Last Closed Tab",
                       "Reopen Last Closed Window", "Reopen All Windows from Last Session",
                       "Restore Previous Session", "Search History", "Search Tabs",
                       "Show Start Page", "Bookmark Manager", "Manage Bookmarks",
                       "Show Bookmarks", "Show All Bookmarks", "Edit Bookmarks",
                       "Search Bookmarks", "Add Bookmark…", "Add Bookmark Folder"}
_PAGE_LIST_PREFIXES = ("Add Bookmark for These ", "Add Bookmarks for These ")
_browser_ids: set[str] | None = None
_GLYPH_KEYS = {"\x7f": "delete", "\x08": "delete", "\x1b": "escape", "\r": "return",
               "\t": "tab", " ": "space", "\uf700": "up", "\uf701": "down", "\uf702": "left",
               "\uf703": "right", "\uf728": "forwarddelete", "\uf729": "home", "\uf72b": "end",
               "\uf72c": "pageup", "\uf72d": "pagedown",
               **{chr(0xF704 + i): f"f{i + 1}" for i in range(12)}}
_menu_cache: dict[int, tuple[float, list[MenuItem]]] = {}


def _shortcut(char, mods) -> str:
    if not char:
        return ""
    char = str(char)
    key = _GLYPH_KEYS.get(char, char.lower())
    if key not in KEYCODES:
        return ""
    m = int(mods or 0)
    parts = (["ctrl"] if m & 4 else []) + (["alt"] if m & 2 else []) + \
            (["shift"] if m & 1 else []) + ([] if m & 8 else ["cmd"])
    return "+".join(parts + [key])


def _names(key: str) -> set[str]:
    """`key` and AppKit's word for it in every language macOS has: "Window", "Fenster"..."""
    if not _appkit_names:
        found = {k: {k} for k in _APPKIT_NAMES}
        for table in ("MenuCommands", "Menus", "Services"):
            try:
                with open(f"/System/Library/Frameworks/AppKit.framework/Resources/{table}"
                          ".loctable", "rb") as f:
                    languages = plistlib.load(f)
            except (OSError, ValueError):
                continue
            for strings in languages.values():
                if isinstance(strings, dict):
                    for k in _APPKIT_NAMES:
                        if isinstance(strings.get(k), str):
                            found[k].add(strings[k])
        _appkit_names.update(found)
    return _appkit_names.get(key) or {key}


def _is_browser(pid: int) -> bool:
    """Is this app a web browser: one of BROWSERS, or one macOS can open web links with?"""
    global _browser_ids
    import AppKit
    app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if app is None:
        return False
    name = str(app.localizedName() or "")
    if name in BROWSERS or any(name.startswith(b + " ") for b in BROWSERS):  # "Firefox Nightly"
        return True
    if _browser_ids is None:
        urls = AppKit.NSWorkspace.sharedWorkspace().URLsForApplicationsToOpenURL_(
            Foundation.NSURL.URLWithString_("https://example.com")) or []
        bundles = (Foundation.NSBundle.bundleWithURL_(u) for u in urls)
        _browser_ids = {str(b.bundleIdentifier()) for b in bundles
                        if b is not None and b.bundleIdentifier()}
    return str(app.bundleIdentifier() or "") in _browser_ids


def _page_list_commands(items: list) -> list:
    """The commands of a browser's History or Bookmarks menu, without your pages."""
    kept, heading = [], False
    for i, it in enumerate(items):
        title, enabled, char, mods, kids, _ = it
        if not title:  # a separator: a new section
            heading = False
            continue
        keys = _shortcut(char, mods)
        command = title in _PAGE_LIST_COMMANDS or title.startswith(_PAGE_LIST_PREFIXES)
        if (i == 0 or not items[i - 1][0]) and not (enabled or keys or kids or command):
            heading = True  # "Recently Closed", "Recently Visited": pages follow
        if heading or kids:
            continue
        if command or (keys and keys != "shift+cmd+t"):
            kept.append(it)
    return kept


def menu_items(max_age: float = 15.0, pid: int | None = None) -> list[MenuItem]:
    """Menu commands of the app in front, dimmed ones marked (cached for each app for
    `max_age` s): Move to Trash is dimmed until a file is selected, and a request asked before
    that click still needs to name it."""
    pid = pid or front_pid()
    if pid is None:
        return []
    cached = _menu_cache.get(pid)
    if cached and time.time() - cached[0] < max_age:
        return cached[1]
    app = AX.AXUIElementCreateApplication(pid)
    bar = _get(app, "AXMenuBar")
    out: list[MenuItem] = []
    browser = _is_browser(pid)
    skip = _SKIP_MENUS | _names("Open Recent") | _names("Recent Items") | _names("Services")

    def walk(menu_el, path: list[str], depth: int, top: str) -> None:
        items = []
        for ch in (_get(menu_el, "AXChildren") or []):
            role, title, enabled, char, mods, kids = _attrs(
                ch, ["AXRole", "AXTitle", "AXEnabled", "AXMenuItemCmdChar",
                     "AXMenuItemCmdModifiers", "AXChildren"])
            if role == "AXMenu":
                walk(ch, path, depth, top)
                continue
            if role not in ("AXMenuItem", "AXMenuBarItem"):
                continue
            items.append((str(title or ""), enabled, char, mods, kids, ch))
        titles = [it[0] for it in items if it[0]]
        keys = {_shortcut(it[2], it[3]) for it in items}
        seps = [i for i, it in enumerate(items) if not it[0]]
        if depth == 0:
            items = items[1:]  # the Apple menu: Recent Items, Restart, Shut Down...
        elif depth == 1 and (top in _PAGE_LISTS or (browser and keys & _PAGE_LIST_KEYS)):
            items = _page_list_commands(items)  # no pages, and no submenus (they hold pages)
        elif depth == 1 and seps and (top in _names("Window") or "cmd+m" in keys):
            items = items[:seps[-1]]  # it ends with the list of your windows
        elif depth >= 2 and titles and titles[-1] in _names("Clear Menu"):
            return  # recent files or folders, under any name
        for title, enabled, char, mods, kids, ch in items:
            if not title or title in skip:
                continue
            if kids and depth < 3:
                walk(ch, path + [title], depth + 1, top or title)
            elif depth >= 1:
                out.append(MenuItem(" > ".join(path + [title]), _shortcut(char, mods), ch,
                                    bool(enabled)))

    if bar is not None:
        walk(bar, [], 0, "")
    _menu_cache[pid] = (time.time(), out)
    return out


def _menu_title(el) -> tuple[float, float] | None:
    """The middle of the menu-bar title (File, Edit...) that a menu item is under, in screen
    points."""
    for _ in range(8):  # item -> its menu -> (a submenu's item -> its menu ...) -> the title
        el = _get(el, "AXParent") if el is not None else None
        if el is None:
            return None
        if _get(el, "AXRole") == "AXMenuBarItem":
            pos, size = _attrs(el, ["AXPosition", "AXSize"])
            if pos is None or size is None:
                return None
            ok1, p = AX.AXValueGetValue(pos, AX.kAXValueCGPointType, None)
            ok2, z = AX.AXValueGetValue(size, AX.kAXValueCGSizeType, None)
            return (p.x + z.width / 2, p.y + z.height / 2) if ok1 and ok2 else None
    return None


# AXPress errors after which the shortcut is used instead: the app's Failure, an item that is
# gone (its menu was built anew), an item that can't be pressed
_PRESS_FALLBACK = (-25200, -25202, -25206)


def press_menu(item: MenuItem) -> str:
    """Use a menu command where the user sees it: the gold arrow goes to its menu's title in
    the menu bar, and the command is pressed there through Accessibility (the app does it as
    if it were clicked). Its keyboard shortcut only when the app won't take the press."""
    _need_ax()
    err = None
    if item.ref is not None:
        at = _menu_title(item.ref)
        if at:
            HANDS.move()
            time.sleep(_went(*at))
        HANDS.move()
        err = AX.AXUIElementPerformAction(item.ref, "AXPress")
        if err in (0, -25204):  # -25204: no answer in time (it opened a dialog): it was done
            return f"Chose {item.path}."
    if item.keys and (err is None or err in _PRESS_FALLBACK):
        press_keys(item.keys)
        return f"Chose {item.path} ({item.keys})."
    raise RuntimeError(f"could not choose {item.path}" + (f" (error {err})" if err else ""))


def resolve_names(module_name: str) -> None:
    """pyobjc looks up framework names on first use, and two threads doing that at once can
    fail (KeyError). look() reads the screen on several threads, so look up every name a
    module uses now, once."""
    import inspect
    src = inspect.getsource(sys.modules[module_name])
    for mod, prefix in ((Quartz, "Quartz"), (Vision, "Vision"), (Foundation, "Foundation"), (AX, "AX")):
        for name in set(re.findall(rf"\b{prefix}\.(\w+)", src)):
            getattr(mod, name, None)


resolve_names(__name__)

