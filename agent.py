"""Control your Mac by voice, with TypeSafe's Jev decision model making every decision.

How one sentence is handled (PLAN.md has the details):
  - When you start talking, the agent looks: a screenshot, the text on it (macOS text
    recognition), and the front app's buttons, fields, tabs and menus (Accessibility).
  - At every half-second pause, what you said so far goes to Jev with the screenshot in ONE
    request that asks all of these at once ("fan-out"):
        finished, has_command, split_N   done talking? a command? where does a new one start?
        continues_last, confirms         does it finish the last command / say yes to a risky step?
        action                           open app/folder/website, search, click, type, keys, menu...
        steps_needed                     how many actions it takes
        target, target_box, drop_target  what on screen (a named button/field/text, or a box)
        select_from, select_to           which lines of text to select
        text                             exactly what to type, visit or search for
        app, folder, shortcut, menu_N, system_key, times, scroll_*   the details
        risky                            would it send, delete for good, buy or submit?
  - Once you're done, it acts in front of you. Each further action of a command gets a new
    look and a new fan-out, until Jev says the command is done.
Every request is saved with its screenshot in logs/ (see steplog.py).

    python agent.py --voice          # speak
    python agent.py                  # type
    python agent.py "open notes"     # one command
"""

from __future__ import annotations

import argparse
import re
import time
import urllib.parse
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field

import decide
import mac_actions
from decide import Image, Jev
from steplog import StepLog

MAX_STEPS = 6
FINISHED = 0.6       # at a pause: act once Jev is this sure you have finished
HAS_COMMAND = 0.5    # below this, what was said isn't a command
SPLIT = 0.5          # a new command starts at a break point at or above this
CONTINUES = 0.6      # speech right after a command finishes or corrects it at or above this
CONFIRMS = 0.7       # "yes" to a risky step at or above this
STEPS_SURE = 0.6     # trust Jev's count of actions needed at or above this
DONE = 0.6           # after an action: stop once Jev is this sure the command is done
RISKY = 0.65         # at or above: wait for a spoken yes
LAST = 0.7           # Jev this sure the next step finishes the command: no check after it
TARGET_SURE = 0.45   # use the chosen thing's exact position at or above this
PICK_SURE = 0.3      # app, folder, menu command, key... chosen with at least this confidence
SMALL = 0.06         # boxes narrower/shorter than this (fraction of screen) get a zoomed look
BOX_SURE = 0.3       # a box Jev is less sure of is only used to pick a likely thing it touches
FOLLOW_S = 6.0       # speech this soon after a command may continue it
CONFIRM_S = 20.0     # a risky step waits this long for "yes"
REPEATABLE = {"shortcut", "scroll", "system_key"}  # may repeat within a command
DONE_FIRST = 0.8     # "done" before any step was taken needs this much; else do the next best
ALT_SHARE = 0.35     # the next best action is tried if it scores this share of the best
NOT_SURE = 0.15      # below this probability for the action chosen: ask to say it again

ACTIONS = {
    "open_app": "open, launch or switch to any app by name, in one step (no need for "
                "Spotlight): 'open Notes', 'open the calculator', 'open System Settings', "
                "'open Terminal', 'go to Safari', 'back to Mail'. Not for hiding, quitting "
                "or closing an app",
    "open_folder": "open a usual folder in Finder: Desktop, Documents, Downloads, Home, "
                   "Applications, Pictures, Music, Movies, iCloud Drive or Trash",
    "go_to_website": "open a website or web address in one step (it types the address "
                     "itself): 'go to youtube.com', 'open wikipedia dot org'",
    "web_search": "search the web in one step (opens the browser with the results): 'google "
                  "best pizza', 'search the web for flights to Rome'",
    "click": "click something visible on `screen`: a button, link, tab, menu, item, checkbox, "
             "switch or field ('click Save', 'open the File menu', 'open the second result', "
             "'tick remember me'), also "
             "ones named like these actions ('click Done', 'click the Action button'). Not "
             "Calculator's number and sign keys for a sum: calculate types the whole sum",
    "double_click": "double-click something on `screen`, such as a file or folder to open it",
    "right_click": "right-click something on `screen` to open its menu",
    "drag": "drag something on `screen` onto something else: 'move report.pdf to Downloads'",
    "type_text": "type words the user dictates into the field with the cursor: 'type hello', "
                 "'write dear John', 'enter my email'",
    "calculate": "work out a sum in Calculator in one step: it types the whole sum and =, "
                 "and the answer shows. '8 plus 5', 'what's 12 times 3', 'times 2' (goes on "
                 "from the number shown), 'divide 100 by 4'",
    "shortcut": "press a key or key combination, which does many commands in one step: "
                "'copy', 'paste', 'undo', 'select all', 'find', 'save', 'print this', 'new "
                "tab', 'close the window', 'quit', 'hide it', 'minimize', 'full screen', 'go "
                "back', 'reload', 'Quick Look', 'get info', 'take a screenshot', 'lock the "
                "screen', 'show Spotlight', 'Mission Control', 'press Return', 'Escape', "
                "'Tab', 'Delete', 'arrow down', 'page down'",
    "menu_command": "choose a command from the menu bar menus of the app in front, for things "
                    "with no usual key: 'show the sidebar', 'show downloads', 'sort by name', "
                    "'export as PDF', 'make it upper case', 'make this a heading', 'turn it "
                    "into a checklist'. Just opening a menu to look in it is click",
    "system_key": "a media key: volume up or down, mute, play or pause, next or previous song",
    "scroll": "scroll up, down, left or right: 'scroll down', 'scroll up a bit', 'show more of "
              "the page'",
    "select_text": "select (highlight) text on `screen` that the user names or describes: "
                   "'select the second paragraph', 'copy the title' (select it first). "
                   "Headings, lists and other paragraph styles apply where the cursor is, "
                   "without selecting",
    "done": "nothing (more) to do: the steps already done carried out the command, or the "
            "screen shows it is already so (the app asked for is already in front). Never "
            "while a command to type, click, press, select or scroll has had no step yet, "
            "even when the same words are already on screen: 'type milk' types it again "
            "('click Done' is click)",
    "unclear": "the words make no sense as a command, or ask for something none of the "
               "other actions can do",
}

SHORTCUTS = {  # name: (keys, description for Jev)
    "copy": ("cmd+c", "copy the selection; in Calculator, the number on its display (no "
                      "need to select it)"),
    "paste": ("cmd+v", "paste"),
    "cut": ("cmd+x", "cut the selection"),
    "undo": ("cmd+z", "undo the last change"),
    "redo": ("cmd+shift+z", "redo"),
    "select_all": ("cmd+a", "select everything"),
    "find": ("cmd+f", "find or search in the page, document or window"),
    "save": ("cmd+s", "save"),
    "print": ("cmd+p", "print"),
    "new_item": ("cmd+n", "new window, new note, new document or new message"),
    "private_window": ("cmd+shift+n", "new private (incognito) browser window"),
    "new_tab": ("cmd+t", "open a new browser tab"),
    "close": ("cmd+w", "close the tab, document or window in front"),
    "reopen_tab": ("cmd+shift+t", "reopen the last closed browser tab"),
    "next_tab": ("ctrl+tab", "go to the next tab"),
    "previous_tab": ("ctrl+shift+tab", "go to the previous tab"),
    "address_bar": ("cmd+l", "put the cursor in the browser's address bar"),
    "back": ("cmd+[", "go back a page in a browser, Finder or Settings (not to switch apps)"),
    "forward": ("cmd+]", "go forward a page"),
    "reload": ("cmd+r", "reload or refresh the web page"),
    "bookmark": ("cmd+d", "bookmark this web page"),
    "zoom_in": ("cmd+=", "zoom in, make things bigger"),
    "zoom_out": ("cmd+-", "zoom out, make things smaller"),
    "actual_size": ("cmd+0", "back to actual size, reset the zoom"),
    "bold": ("cmd+b", "make the selected text bold"),
    "italic": ("cmd+i", "make the selected text italic"),
    "get_info": ("cmd+i", "Get Info: details of the selected file or folder (Finder)"),
    "underline": ("cmd+u", "underline the selected text"),
    "return": ("return", "Return/Enter: submit or search what is in a field, press the default "
                         "button of a dialog on screen, or rename the selected file in Finder; "
                         "in a document or note it starts a new line"),
    "escape": ("escape", "Escape: cancel, close a popup or dialog, leave full screen, clear "
                         "Calculator"),
    "tab_key": ("tab", "Tab: go to the next field"),
    "space": ("space", "Space bar; in Finder, Quick Look (preview) the selected file; in a "
                       "video, play or pause"),
    "delete_back": ("delete", "Delete (backspace): delete the selected text or the character "
                              "before the cursor"),
    "delete_word": ("alt+delete", "delete the word before the cursor"),
    "move_to_trash": ("cmd+delete", "move the selected files to the Trash (Finder)"),
    "up": ("up", "up arrow"),
    "down": ("down", "down arrow"),
    "left": ("left", "left arrow"),
    "right": ("right", "right arrow"),
    "page_down": ("pagedown", "page down"),
    "page_up": ("pageup", "page up"),
    "top": ("cmd+up", "go to the top of the page or document"),
    "bottom": ("cmd+down", "go to the bottom or end of the page or document"),
    "line_start": ("cmd+left", "go to the start of the line"),
    "line_end": ("cmd+right", "go to the end of the line"),
    "settings": ("cmd+,", "open the settings of the app in front"),
    "minimize": ("cmd+m", "minimize the window"),
    "hide_app": ("cmd+h", "hide the app in front"),
    "quit_app": ("cmd+q", "quit the app in front"),
    "fullscreen": ("ctrl+cmd+f", "enter or leave full screen"),
    "next_window": ("cmd+`", "switch to the app's next window"),
    "last_app": ("cmd+tab", "switch back to the app used before"),
    "spotlight": ("cmd+space", "open Spotlight search"),
    "emoji": ("ctrl+cmd+space", "open the emoji picker"),
    "screenshot": ("cmd+shift+3", "take a screenshot of the whole screen"),
    "screenshot_part": ("cmd+shift+4", "take a screenshot of part of the screen"),
    "screen_recording": ("cmd+shift+5", "screenshot and screen recording tools"),
    "lock_screen": ("ctrl+cmd+q", "lock the screen"),
    "mission_control": ("ctrl+up", "Mission Control: show all open windows"),
    "app_windows": ("ctrl+down", "show all windows of the app in front"),
    "show_desktop": ("f11", "show the desktop"),
    "force_quit": ("alt+cmd+escape", "open Force Quit Applications"),
    "none": ("", "no key fits"),
}

SYSTEM_KEYS = {"volume_up": "turn the volume up", "volume_down": "turn the volume down",
               "mute": "mute or unmute the sound", "play_pause": "play or pause music or video",
               "next_track": "next song or track", "previous_track": "previous song or track",
               "none": "none of these"}
TIMES = {"1": "once, or no number said", "2": "twice", "3": "three times, or 'a few times'",
         "4": "four times", "5": "five times, or 'a lot'", "6": "six times",
         "7": "seven times", "8": "eight times", "9": "nine times", "10": "ten times"}
SCROLL_LEVELS = ["a little, a few lines", "about half a screen", "about one screen",
                 "a lot, several screens"]
SCROLL_LINES = [3, 8, 15, 40]
STEP_LEVELS = ["1 action", "2 actions", "3 actions", "4 actions", "5 or more actions"]

EXIT_WORDS = {"quit", "exit", "stop listening", "goodbye"}
CONNECTORS = {"and", "then", "also", "afterwards", "finally", "after"}  # not "next": "next song"
LEADING = re.compile(r"^(?:(?:and|then|also|after that|afterwards|finally|so|now|"
                     r"okay|ok)\b[\s,]*)+", re.I)
TRIGGERS = {"type", "write", "enter", "say", "search", "for", "google", "called", "named", "to",
            "visit", "open", "put", "add", "find", "dictate", "reply"}
MATH = [(r"\bmultiplied by\b|\btimes\b|×", "*"), (r"\bdivided by\b|\bover\b|÷", "/"),
        (r"\bplus\b", "+"), (r"\bminus\b|−", "-")]
UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: 10 * i for i, w in enumerate(
    "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"}
KEY_MODS = {"command": "cmd", "cmd": "cmd", "control": "ctrl", "ctrl": "ctrl", "option": "alt",
            "alt": "alt", "shift": "shift"}
KEY_NAMES = {"return": "return", "enter": "return", "escape": "escape", "esc": "escape",
             "tab": "tab", "space": "space", "spacebar": "space", "delete": "delete",
             "backspace": "delete", "up": "up", "down": "down", "left": "left", "right": "right",
             "comma": ",", "period": ".", "dot": ".", "slash": "/", "minus": "-",
             "equals": "=", "plus": "=", **{f"f{n}": f"f{n}" for n in range(1, 13)}}
MOD_ORDER = ["ctrl", "alt", "shift", "cmd"]


# ---------------------------------------------------------------- what was said

def clean(said: str) -> str:
    """Drop the full stop Whisper adds at every pause, so a cut-off sentence doesn't look done."""
    return re.sub(r"[\s.!?,;:…]+$", "", said.strip())


def words_to_digits(text: str) -> str:
    """'ten thousand two hundred and forty one' -> '10241' (for sums only)."""
    out: list[str] = []
    total = cur = 0
    active = False
    toks = text.split()

    def flush():
        nonlocal total, cur, active
        if active:
            out.append(str(total + cur))
        total = cur = 0
        active = False
    for i, tok in enumerate(toks):
        w = tok.lower().strip(",.?!")
        nxt = toks[i + 1].lower().strip(",.?!") if i + 1 < len(toks) else ""
        if w in UNITS or w in TENS:
            cur += UNITS.get(w, TENS.get(w, 0))
            active = True
        elif w in ("a", "an") and nxt in ("hundred", "thousand", "million") and not active:
            cur, active = 1, True  # 'a hundred'
        elif w == "hundred":
            cur, active = max(cur, 1) * 100, True
        elif w in ("thousand", "million"):
            total += max(cur, 1) * (1000 if w == "thousand" else 1_000_000)
            cur, active = 0, True
        elif w == "and" and active and (nxt in UNITS or nxt in TENS):
            continue
        else:
            flush()
            out.append(tok)
    flush()
    return " ".join(out)


def math_forms(text: str) -> list[str]:
    """Spoken sums written for Calculator: '10,241 multiplied by 3' -> '10241*3=',
    'times 2' -> '*2='."""
    num = r"(\d+(?:\.\d+)?)"
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", words_to_digits(text.lower()))
    t = re.sub(rf"\bdivide {num} by {num}", r"\1 / \2", t)
    t = re.sub(rf"\bmultiply {num} by {num}", r"\1 * \2", t)
    t = re.sub(rf"\badd {num} (?:and|to) {num}", r"\1 + \2", t)
    t = re.sub(rf"\bsubtract {num} from {num}", r"\2 - \1", t)
    for pattern, symbol in MATH:
        t = re.sub(pattern, symbol, t)
    out = []
    for m in re.finditer(r"(?:[-+*/]\s*)?\d+(?:\.\d+)?(?:\s*[-+*/x]\s*\d+(?:\.\d+)?)*", t):
        s = re.sub(r"\s+", "", m.group()).replace("x", "*")
        if re.search(r"\d[-+*/]\d|^[-+*/]", s):
            out.append(s + "=")
    return list(dict.fromkeys(out))


def phrases(text: str, limit: int = 240) -> list[str]:
    """Runs of words in what was said, for Jev to pick exactly what to type, visit or search:
    everything after 'type', 'search for'... up to the end of each clause, every run that ends
    a clause, and every short run."""
    words = text.split()
    n = len(words)
    ends = sorted({n, *break_points(words, 40)} |
                  {i + 1 for i, w in enumerate(words) if w[-1] in ",.;!?"})
    out: dict[str, None] = {}

    def add(i: int, j: int) -> None:
        s = " ".join(words[i:j]).strip(" \"'“”‘’.,!?;:")
        if s:
            out.setdefault(s, None)
    for i, w in enumerate(words):
        if w.lower().strip(",.:") in TRIGGERS:
            for e in ends:
                if e > i + 1:
                    add(i + 1, e)
    for i in range(n):
        for e in ends:
            if e > i:
                add(i, e)
    for length in range(1, 7):
        for i in range(n - length + 1):
            add(i, i + length)
    return list(out)[:limit]


def website(name: str) -> str:
    url = re.sub(r"\s*\bdot\b\s*", ".", name.strip().lower())
    url = re.sub(r"\s+", "", url).strip("./")
    if "." not in url:
        url += ".com"
    return url if url.startswith("http") else "https://" + url


def search_url(query: str) -> str:
    return "https://www.google.com/search?q=" + urllib.parse.quote_plus(query)


def spoken_keys(text: str) -> list[str]:
    """Key combinations named in what was said: 'press command shift G' -> 'cmd+shift+g'."""
    toks = [t.lower().strip(",.!?") for t in re.sub(r"[+\-]", " ", text).split()]
    out, i = [], 0
    while i < len(toks):
        j, mods = i, []
        while j < len(toks) and toks[j] in KEY_MODS:
            mods.append(KEY_MODS[toks[j]])
            j += 1
        if mods and j < len(toks):
            key = KEY_NAMES.get(toks[j], toks[j] if len(toks[j]) == 1 else "")
            if key in mac_actions.KEYCODES:
                out.append("+".join(sorted(set(mods), key=MOD_ORDER.index) + [key]))
                i = j + 1
                continue
        i = max(j, i + 1)
    return list(dict.fromkeys(out))


def break_points(words: list[str], limit: int = 8) -> list[int]:
    """Word positions where a new command might start: 'and', 'then', after a comma..."""
    out: list[int] = []
    for i in range(1, len(words)):
        if words[i].lower().strip(",.!?;:") in CONNECTORS or words[i - 1][-1] in ",.;!?":
            prev = words[i - 1]
            if out and out[-1] == i - 1 and prev.lower() in CONNECTORS:
                continue  # "and then" is one break
            out.append(i)
    return out[:limit]


def split_commands(words: list[str], cuts: list[int]) -> list[str]:
    parts, prev = [], 0
    for c in cuts + [len(words)]:
        part = LEADING.sub("", " ".join(words[prev:c])).strip(" ,.;")
        if part:
            parts.append(part)
        prev = c
    return parts


# ---------------------------------------------------------------- what is on screen

@dataclass
class Target:
    """Something on screen Jev can pick: an Accessibility element, a line of text, or a
    paragraph (several lines of text in one block)."""
    name: str
    kind: str                      # button, link, item, text field, ..., "text" or "paragraph"
    box: tuple[float, float, float, float]
    line: mac_actions.TextLine | None = None   # its (first) line of text
    last: mac_actions.TextLine | None = None   # a paragraph's last line

    @property
    def center(self) -> tuple[float, float]:
        return (self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2


def _words(s: str) -> set[str]:
    return set(re.findall(r"\w+", s.lower()))


def _inside(box, x: float, y: float, pad: float = 0.0) -> bool:
    return box[0] - pad <= x <= box[2] + pad and box[1] - pad <= y <= box[3] + pad


def _area(box) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _overlaps(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _blue(shot: mac_actions.Shot, box) -> bool:
    """The writing in this part of the screen is blue, as links usually are."""
    ink = mac_actions.ink(shot.full, box)
    return bool(ink) and ink[2] - max(ink[0], ink[1]) > 0.15


def _place(box) -> str:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    v = "top" if cy < 0.33 else "bottom" if cy > 0.67 else "middle"
    h = "left" if cx < 0.33 else "right" if cx > 0.67 else "centre"
    return "centre" if (v, h) == ("middle", "centre") else f"{v} {h}"


def paragraphs(lines: list) -> list[list]:
    """Lines of text that form one block: the same left edge, each just under the last."""
    rows = sorted(lines, key=lambda t: (t.top, t.left))
    blocks, used = [], set()
    for i, first in enumerate(rows):
        if i in used:
            continue
        block, cur = [first], first
        for j in range(i + 1, len(rows)):
            n, h = rows[j], cur.bottom - cur.top
            if n.top - cur.bottom > 0.6 * h:
                break  # rows are sorted by top: everything after is further down
            if j not in used and abs(n.left - cur.left) < 0.006 and n.top > cur.top + 0.5 * h \
                    and 0.7 < (n.bottom - n.top) / max(h, 1e-6) < 1.4:
                block.append(n)
                used.add(j)
                cur = n
        if len(block) > 1:
            blocks.append(block)
    return blocks


def targets(shot: mac_actions.Shot, limit: int = 254) -> dict[str, Target]:
    """Elements first, then on-screen text not already covered by an element with the same
    words, then paragraphs; named like 'Save (button)', 'Downloads (item)', 'Flavour or
    flavor is... (text)', 'The new website... list. (paragraph, 2 lines)'."""
    if getattr(shot, "_targets", None) is not None:
        return shot._targets
    found: list[tuple] = []  # label, kind, box, first line, last line
    for e in shot.elements:
        label = " ".join(e.label.split())[:70]
        kind = e.role + (f", {e.state}" if e.state else "")
        found.append((label, kind, (e.left, e.top, e.right, e.bottom), None, None))
    text = []
    for line in shot.lines:
        if not re.search(r"\w", line.text):
            continue
        cx, cy = line.center
        lw = _words(line.text)
        if any(_inside((e.left, e.top, e.right, e.bottom), cx, cy, 0.003)
               and (lw <= _words(e.label) or (_words(e.label) and _words(e.label) <= lw))
               for e in shot.elements):
            continue  # the element already names it
        text.append(line)
        found.append((line.text[:80], "text", (line.left, line.top, line.right, line.bottom), line, None))
    for block in paragraphs(text):
        a, z = block[0], block[-1]
        box = (min(t.left for t in block), a.top, max(t.right for t in block), z.bottom)
        found.append((f"{a.text[:45]} … {z.text[-25:]}", f"paragraph, {len(block)} lines", box, a, z))
    found = found[:limit]
    found.sort(key=lambda f: (round(f[2][1], 2), f[2][0]))
    base = [f"{label} ({kind})" if label else kind for label, kind, *_ in found]
    dupes = {b for b in base if base.count(b) > 1}
    out: dict[str, Target] = {}
    for b, (label, kind, box, line, last) in zip(base, found):
        name = b
        if b in dupes:
            shade = "blue " if kind == "text" and _blue(shot, box) else ""
            name = (f"{label} ({shade}{kind}, {_place(box)})" if label
                    else f"{kind} ({_place(box)})")
        k = 2
        while name in out or name == "none":
            name, k = f"{b} #{k}", k + 1
        out[name] = Target(name, kind.split(",")[0], box, line, last)
    shot._targets = out
    return out


def top(a: dict, name: str, minimum: float = 0.0) -> tuple[str | None, float]:
    """Jev's most likely answer to a choice question that isn't none, and its probability;
    (None, p) if that is below `minimum`."""
    probs = (a.get(name) or {}).get("probabilities") or {}
    p, best = max(((v or 0.0, k) for k, v in probs.items() if k != "none"), default=(0.0, None))
    return (best if p >= minimum else None), p


SUM = re.compile(r"[-+*/%.()=]*\d[-+*/%.\d()=]*")


def combo_key(keys: str) -> tuple | None:
    """("keys", "shift+cmd+n") for a key combination with cmd, ctrl or alt, so a menu command
    and its keys count as the same step; None for plain keys (Return, Tab, arrows)."""
    if not keys or " " in keys.strip():
        return None
    *mods, key = keys.lower().split("+")
    if not set(mods) & {"cmd", "ctrl", "alt"}:
        return None
    return "keys", "+".join(sorted(set(mods), key=lambda x: MOD_ORDER.index(x)
                                   if x in MOD_ORDER else 9) + [key])


def shortcut_criteria(shot: mac_actions.Shot) -> dict[str, str]:
    """SHORTCUTS for Jev, each with what its keys do in the app in front where a menu says so:
    cmd+n is File > New Finder Window in Finder, but File > New Note in Notes."""
    here: dict = {}
    for item in shot.menus or []:
        k = combo_key(item.keys)
        if k and k not in here:
            here[k] = item.path
    out = {}
    for name, (keys, desc) in SHORTCUTS.items():
        k = combo_key(keys)
        out[name] = f"{desc} (in {shot.app}: {here[k]})" if k in here else desc
    return out


def finishes(a: dict, action: str, ranked: list) -> bool:
    """Jev is sure the step it ranked first finishes the command (and that is the step taken)."""
    return action == ranked[0][0] and decide.noul(a, "last_step") >= LAST


def best_sum(a: dict) -> tuple[str | None, float]:
    """The likeliest answer to `text` that is a sum written with symbols (for Calculator)."""
    probs = (a.get("text") or {}).get("probabilities") or {}
    sums = [(v or 0.0, k) for k, v in probs.items() if SUM.fullmatch(k)]
    with_sign = [x for x in sums if re.search(r"[-+*/%=]", x[1])]  # '100/4=' over a bare '100'
    p, best = max(with_sign or sums, default=(0.0, None))
    return best, p


def support(a: dict, action: str, shot: mac_actions.Shot) -> float:
    """How sure Jev is of the details an action needs: its answer to that action's own
    question (which app, which key, what to click...). Used to rank the actions."""
    seen = 0.6 * decide.noul(a, "target_visible", 0.0)
    if action in ("click", "double_click", "right_click"):
        return max(top(a, "target")[1], seen)
    if action == "drag":
        return min(max(top(a, "target")[1], seen), top(a, "drop_target")[1])
    if action == "select_text":
        return max(top(a, "select_from")[1], top(a, "target")[1], seen)
    if action in ("type_text", "go_to_website", "web_search"):
        return top(a, "text")[1]
    if action == "calculate":
        return best_sum(a)[1]
    if action == "menu_command":
        return max((top(a, f"menu_{k}")[1] for k in range(len(menu_chunks(shot)))), default=0.0)
    if action in ("shortcut", "open_app", "open_folder", "system_key"):
        return top(a, action.replace("open_", ""))[1]
    if action == "scroll":
        return top(a, "scroll_direction")[1]
    if action == "unclear":
        return 0.5  # when torn, rather try the likeliest real action
    return 1.0


def rank(a: dict, shot: mac_actions.Shot, steps: list[str]) -> list[tuple[str, float, float]]:
    """Actions by Jev's probability for each, times how sure it is of that action's details:
    [(action, probability, score)], best first."""
    probs = (a.get("action") or {}).get("probabilities") or {}
    out = [(act, p, p * support(a, act, shot)) for act, p in probs.items()
           if act in ACTIONS and p and not (act == "done" and not steps and p < DONE_FIRST)]
    return sorted(out, key=lambda x: -x[2]) or [("unclear", 0.0, 0.0)]


def menu_chunks(shot: mac_actions.Shot, size: int = 254) -> list[list[str]]:
    names = list(dict.fromkeys(m.path for m in shot.menus))
    return [names[i:i + size] for i in range(0, len(names), size)]


@dataclass
class Pending:
    """A step that looked hard to undo, waiting for a spoken yes."""
    command: str
    desc: str
    do: object
    since: float
    steps: list = field(default_factory=list)  # done before it
    continuing: dict | None = None
    key: object = None
    finishes: bool = False  # Jev said this step finishes the command


# ---------------------------------------------------------------- the agent

class Brain:
    def __init__(self, jev: Jev, log: StepLog, env=None):
        self.mac = env or mac_actions  # tests pass a stand-in that records actions
        self.jev = jev
        self.log = log
        apps = dict.fromkeys(["Finder", *self.mac.running_apps(), *self.mac.installed_apps(250)])
        self.apps = sorted(list(apps)[:254], key=str.lower)  # a choice takes at most 255 options
        self.history: list[dict] = []  # earlier commands and what was done, newest last
        self.pool = ThreadPoolExecutor(1)     # looks at the screen while you talk
        self.workers = ThreadPoolExecutor(3)  # text, elements and menus, read in parallel
        self._heard: tuple | None = None      # (text, answers, state, ms) of the last pause
        self.last: dict | None = None         # the last command: said, did, end time
        self.pending: Pending | None = None   # a risky step waiting for "yes"

    def look(self) -> mac_actions.Shot:
        """Screenshot, the text on it, the front app's elements and menus (in parallel)."""
        m = self.mac
        shot = m.screenshot()
        lines = self.workers.submit(m.read_text, shot.full)
        elements = self.workers.submit(m.ui_elements)
        menus = self.workers.submit(m.menu_items)
        shot.app, shot.focus = m.frontmost_app(), m.focused_field()
        shot.lines, shot.elements, shot.menus = lines.result(), elements.result(), menus.result()
        return shot

    def look_soon(self) -> Future:
        return self.pool.submit(self.look)

    # ------------------------------------------------------------ one fan-out request

    def ask(self, said: str, shot: mac_actions.Shot, steps: list[str], listen: bool = False,
            follow: dict | None = None, pending: Pending | None = None,
            continuing: dict | None = None):
        first = " (if they asked for several things, the first one)" if listen else ""
        state = {
            "what_the_user_said": said,
            "steps_already_done_for_this_command": steps or "none yet",
            "earlier_commands": self.history[-5:] or "none",
            "app_in_front": shot.app,
            "keyboard_focus": shot.focus,
            "screen": "`screen` is a screenshot of the user's display right now",
        }
        if listen:
            state["note"] = ("A speech transcript taken when the user paused. They may not have "
                             "finished, and may have given several commands in a row.")
        if follow:
            state["previous_command"] = {"said": follow["said"], "did": follow["did"] or "nothing",
                                         "seconds_ago": round(time.time() - follow["end"], 1)}
        if pending:
            state["waiting_for_yes"] = (f"Before it would {pending.desc} (for «{pending.command}»), "
                                        "the agent asked the user to say yes.")
        if continuing:
            state["continues"] = (f"This command continues «{continuing['said']}», which was "
                                  f"already acted on: {continuing['did'] or 'nothing done'}. Do "
                                  "what the whole command asks: redo only what the first part "
                                  "got wrong or left out; don't repeat what was done right.")
        T = targets(shot)
        names = {**{n: None for n in T}, "none": None}
        lines = {**{n: None for n, t in T.items() if t.kind in ("text", "paragraph")}, "none": None}
        q: dict = {
            "action": {"type": "choice", "criteria": ACTIONS, "instructions":
                       f"What is the next action toward doing what the user said{first}, given "
                       "the steps already done, the keyboard focus and `screen`? Take the most "
                       "direct way: a key combination or menu command that does it in one "
                       "step; typing rather than clicking keys one by one; clicking only "
                       "something visible on `screen`; scrolling only when asked to scroll or "
                       "to see more."},
            "target": {"type": "choice", "criteria": names, "instructions":
                       "Things on `screen`, named by label and kind (button, link, tab, item, "
                       "text field, checkbox, menu...; 'text' is a line of text read from the "
                       "screen). If the next step clicks, double-clicks, right-clicks, drags or "
                       "scrolls something, which one? none if it isn't listed."},
            "target_box": {"type": "box", "instructions":
                           "In `screen`: the thing the next step should click, drag, select or "
                           "scroll."},
            "target_visible": {"type": "noul", "instructions":
                               "The thing the next step needs to click, select or drag is "
                               "visible in `screen`."},
            "drop_target": {"type": "choice", "criteria": names, "instructions":
                            "If the next step drags something: the thing to drop it on. none "
                            "if it doesn't drag."},
            "app": {"type": "choice", "criteria": {**{a: None for a in self.apps}, "none": None},
                    "instructions": "Which app should be opened or switched to? Speech "
                                    "recognition may misspell app names."},
            "folder": {"type": "choice", "instructions": "Which folder should be opened?",
                       "criteria": {**{f: None for f in mac_actions.FOLDERS}, "none": None}},
            "shortcut": {"type": "choice", "instructions":
                         "Which key or key combination is the next step?", "criteria": {
                             **shortcut_criteria(shot),
                             **{f"keys {k}": "the keys the user named" for k in spoken_keys(said)}}},
            "system_key": {"type": "choice", "criteria": SYSTEM_KEYS,
                           "instructions": "Which media key is the next step?"},
            "times": {"type": "choice", "criteria": TIMES, "instructions":
                      "How many times should the key, media key or scroll be repeated? 1 "
                      "unless the user said how many."},
            "scroll_direction": {"type": "choice", "instructions": "Which way to scroll?",
                                 "criteria": {"down": None, "up": None, "left": None,
                                              "right": None,
                                              "none": "the next step doesn't scroll"}},
            "scroll_amount": {"type": "score", "criteria": SCROLL_LEVELS,
                              "instructions": "How far to scroll?"},
            "risky": {"type": "noul", "instructions":
                      "Carrying out what the user said, from here on, can't be taken back and "
                      "affects other people, money or files: it would send a message or email, post or share publicly, "
                      "permanently delete files (such as emptying the Trash), move many files "
                      "or everything to the Trash at once, throw away unsaved work (Don't "
                      "Save, Discard) when the user didn't say to, buy or pay for something, "
                      "or submit an order, payment or application. Not risky: typing, "
                      "selecting, copying, opening apps, links or tabs, signing in, deleting "
                      "text in a document, moving a few chosen files to the Trash, closing "
                      "windows, or answering a save dialog the way the user said."},
        }
        if len(lines) > 1:
            q["select_from"] = {"type": "choice", "criteria": lines, "instructions":
                                "Lines and paragraphs of text read from `screen`. If the next "
                                "step selects text: where the selection starts (a whole "
                                "paragraph if it selects a paragraph)."}
            q["select_to"] = {"type": "choice", "criteria": lines, "instructions":
                              "Lines and paragraphs of text read from `screen`. If the next "
                              "step selects text: where the selection ends (the same as where "
                              "it starts if it selects one line or one paragraph)."}
        sums = math_forms(said)
        typed = list(dict.fromkeys(sums + phrases(said)))[:250]
        if typed:
            q["text"] = {"type": "choice", "criteria": {
                **{s: "the whole sum, for Calculator" if s in sums else None for s in typed},
                "none": None},
                         "instructions": "If the next step types something, opens a website or "
                                         "searches the web: exactly the words to type, the "
                                         "website's name or address, or the words to search "
                                         "for, without the words that ask for it ('type', "
                                         "'write', 'enter', 'google', 'search for'): 'write "
                                         "see you soon' types 'see you soon'. "
                                         "For Calculator, a sum written with symbols."}
        chunks = menu_chunks(shot)
        for k, chunk in enumerate(chunks):
            part = f" (part {k + 1} of {len(chunks)})" if len(chunks) > 1 else ""
            q[f"menu_{k}"] = {"type": "choice", "criteria": {**{c: None for c in chunk}, "none": None},
                              "instructions": f"Commands in the menus of {shot.app}{part}. If "
                                              "the next step is choosing a menu command, which "
                                              "one? none if it isn't here."}
        if steps:
            q["command_done"] = {"type": "noul", "instructions":
                                 "Judging by `screen` and the steps already done, what the user "
                                 "said has now been fully carried out; nothing is left to do. "
                                 "A page still loading after going to its address or searching "
                                 "the web counts as done, and so does a step that leaves no mark "
                                 "on screen once its key or menu command was used (saving a "
                                 "document that has a name, copying). Also yes when what is left needs something only the user "
                                 "can give, such as an email address, a password or the words to "
                                 "type ('sign in' on an empty sign-in form is done once a field "
                                 "is clicked)."}
        else:
            q["steps_needed"] = {"type": "score", "criteria": STEP_LEVELS, "instructions":
                                 f"How many separate actions does it take to do what the user "
                                 f"said{first}? 'open Notes' is 1, 'click the next tab' is 1, "
                                 "'go to github.com' is 1, 'search the web for flights' is 1, "
                                 "'save the document' is 1, "
                                 "'select the second paragraph' is 1, '8 plus 5' or "
                                 "'times 2' in Calculator is 1 (the whole sum is typed at once), "
                                 "'copy the second paragraph' is 2 (select it, then copy), "
                                 "'search Wikipedia for cats' is 3 (click the search box, type, "
                                 "press Return)."}
        q["last_step"] = {"type": "noul", "instructions":
                          f"From what `screen` shows now{', after the steps already done' if steps else ''}, "
                          f"one single action from the list does all that is left of what the "
                          f"user said{first}: once that one is done, nothing more is needed. "
                          "Yes: 'open Notes', 'go to github.com' (go_to_website types the "
                          "address itself), 'search the web for flights' (web_search does it "
                          "all), 'save the document' (cmd+s: only a document never saved "
                          "asks for a name), 'scroll down', 'select the second paragraph', "
                          "'drag report.pdf to Downloads', 'times 2' in Calculator (calculate "
                          "types it all), 'make it bold' with the text already selected, "
                          "'click the new note button'. No: 'copy the second paragraph' with "
                          "nothing selected yet (select it, then copy), 'search Wikipedia for "
                          "cats' (click the search box, type, press Return), or when nothing "
                          "is left to do."}
        if listen:
            q["finished"] = {"type": "noul", "instructions":
                             "The user has finished speaking: what was said is a complete "
                             "command (or several) that says everything needed, not cut off "
                             "mid-sentence (if it continues the previous command, judge the two "
                             "together). Cut off: 'copy the second', 'open the', 'click on', "
                             "'go to', 'type'. Complete: 'copy the second paragraph', "
                             "'open Notes', 'scroll down', 'go back', 'take a screenshot'."}
            q["has_command"] = {"type": "noul", "instructions":
                                "What was said asks the computer to do something (open, click, "
                                "type, scroll, go to, copy, search, yes to a question...). No "
                                "for chatter, a question to a person, thinking aloud, or noise."}
            words = said.split()
            for k, i in enumerate(break_points(words)):
                before, after = " ".join(words[:i]), " ".join(words[i:])
                q[f"split_{k}"] = {"type": "noul", "instructions":
                                   f"The user said «{before} {after}». Is «{after}» a second, "
                                   f"separate request (yes), or does it finish the first request "
                                   f"«{before}» (no)? Example yes: 'open Notes' / 'and make a new "
                                   "note'. Example no: 'type salt' / 'and pepper'."}
            if follow:
                q["continues_last"] = {"type": "noul", "instructions":
                                       f"The previous command «{follow['said']}» was just acted "
                                       f"on. Is «{said}» a continuation, completion or correction "
                                       "of that same command (yes), or a new, separate request "
                                       "(no)? Yes: 'select the third' then 'paragraph'; 'type dear "
                                       "John' then 'I hope you are well'; 'open the' then "
                                       "'downloads folder'. No: 'open Notes' then 'make a new "
                                       "note'; 'copy this' then 'paste it in Mail'."}
            if pending:
                q["confirms"] = {"type": "noul", "instructions":
                                 f"The agent asked the user to say yes before it would "
                                 f"{pending.desc}. Does «{said}» say yes, go ahead ('yes', 'do "
                                 "it', 'go ahead', 'send it')? No for 'no', 'wait', 'cancel' or "
                                 "anything else."}
        a = self.jev.ask(state, q, {"screen": Image(shot.jpeg_b64, shot.width, shot.height)})
        return a, state

    def refine(self, said: str, steps: list[str], shot: mac_actions.Shot, b: dict) -> dict:
        """Small target: look again at a zoomed-in crop around it for a precise position."""
        W, H = shot.full_size()
        side = max(0.22 * W, 360)  # crop size in full-resolution pixels
        cw, ch = min(1.0, side / W), min(1.0, side / H)
        cx, cy = (b["left"] + b["right"]) / 2, (b["top"] + b["bottom"]) / 2
        x0, y0 = min(max(cx - cw / 2, 0), 1 - cw), min(max(cy - ch / 2, 0), 1 - ch)
        b64, w, h = shot.crop(x0, y0, x0 + cw, y0 + ch)
        a = self.jev.ask({"what_the_user_said": said, "steps_already_done": steps or "none yet",
                          "zoom": "`zoom` is an enlarged part of the screen"},
                         {"target": {"type": "box", "instructions":
                                     "In `zoom`: the thing the next step should click, select "
                                     "or scroll."}},
                         {"zoom": Image(b64, w, h)})
        nb, _ = decide.box(a, "target")
        if not nb:
            return b
        return {"left": x0 + nb["left"] * cw, "right": x0 + nb["right"] * cw,
                "top": y0 + nb["top"] * ch, "bottom": y0 + nb["bottom"] * ch}

    # ------------------------------------------------------------ listening

    def hear(self, said: str, shot: mac_actions.Shot, final: bool = False) -> bool:
        """At a pause in speech (or typed input). Asks Jev whether it's a finished command and
        acts if so. Returns True when what was said is dealt with."""
        said = clean(said)
        if not said:
            return final
        now = time.time()
        follow = self.last if self.last and now - self.last["end"] < FOLLOW_S else None
        pending = self.pending if self.pending and now - self.pending.since < CONFIRM_S else None
        heard = (said, bool(follow), bool(pending))
        if self._heard and self._heard[0] == heard:  # same words as at the last pause
            _, a, state, ms = self._heard
        else:
            a, state = self.ask(said, shot, [], listen=True, follow=follow, pending=pending)
            ms = self.jev.last_ms
            self._heard = (heard, a, state, ms)
        fin, has = decide.noul(a, "finished"), decide.noul(a, "has_command")
        joins = decide.noul(a, "continues_last") if follow else 0.0
        words = said.split()
        cuts = [i for k, i in enumerate(break_points(words))
                if decide.noul(a, f"split_{k}") >= SPLIT]
        commands = split_commands(words, cuts) or [said]
        record = {"kind": "listen", "said": said, "end_of_speech": final, "ms": round(ms),
                  "finished": fin, "has_command": has, "continues_last": joins,
                  "commands": commands, "state": state, "answers": a}

        if pending:
            yes = decide.noul(a, "confirms")
            if yes >= CONFIRMS:
                self.pending = self._heard = None
                try:
                    result = pending.do()
                except (ValueError, RuntimeError, KeyError) as e:
                    result = f"failed: {e}"
                print(f"heard> {said}   [{ms:.0f} ms, yes {yes:.2f}]\n    -> {result}")
                self.log.save({**record, "decision": f"confirmed: {pending.desc}",
                               "result": result}, shot)
                if result.startswith("failed"):
                    self._remember(pending.command, pending.steps + [f"{pending.desc}: {result}"])
                elif pending.finishes:
                    self._remember(pending.command, pending.steps + [pending.desc])
                else:
                    time.sleep(0.15)  # let the screen update
                    self.run(pending.command, continuing=pending.continuing, confirmed=True,
                             steps=pending.steps + [pending.desc], done={pending.key})
                return True
            if fin >= FINISHED or final:
                print(f"    Not confirmed, so I didn't {pending.desc}.")
                self.pending = None
                joins = 0.0  # the reply was about that step, not more of the command

        if joins < CONTINUES and has < HAS_COMMAND:
            print(f"  … [{ms:.0f} ms] {said!r}: not a command ({has:.2f})")
            self.log.save({**record, "decision": "not a command"}, shot)
            return final
        if fin < FINISHED and not final:
            print(f"  … [{ms:.0f} ms] {said!r}: not finished ({fin:.2f}), listening")
            self.log.save({**record, "decision": "wait"}, shot)
            return False
        self._heard = None
        if joins >= CONTINUES:
            command = f"{follow['said']} {said}"
            self.log.save({**record, "decision": f"continues: {command}"}, shot)
            print(f"heard> {said}   [{ms:.0f} ms] continues: {command}")
            self.run(command, shot, continuing=follow)
            return True
        self.log.save({**record, "decision": "act"}, shot)
        print(f"heard> {said}   [{ms:.0f} ms, finished {fin:.2f}]")
        for n, command in enumerate(commands, 1):
            if len(commands) > 1:
                print(f"  command {n}/{len(commands)}: {command}")
            if not self.run(command, shot if n == 1 else None, first=(a, state, ms) if n == 1 else None):
                if n < len(commands):
                    print("  Stopped; the rest of what you said was not done.")
                break
        return True

    def _remember(self, said: str, did: list[str]) -> None:
        self.history = (self.history + [{"said": said, "did": did}])[-5:]
        self.last = {"said": said, "did": did, "end": time.time()}

    # ------------------------------------------------------------ acting

    def run(self, command: str, shot: mac_actions.Shot | None = None, first=None,
            continuing: dict | None = None, confirmed: bool = False,
            steps: list[str] | None = None, done: set | None = None) -> bool:
        """Carry out one command. Returns False if it stopped without finishing. After a "yes"
        it carries on from `steps` (already done) without asking again (`confirmed`)."""
        start = time.time()
        steps = list(steps or [])
        shot = shot or self.look()
        need, ok, done = MAX_STEPS, True, set(done or ())
        for step in range(len(steps), MAX_STEPS):
            if step == 0 and first:
                a, state, ms = first
            else:
                a, state = self.ask(command, shot, steps, continuing=continuing)
                ms = self.jev.last_ms
            ranked = rank(a, shot, steps)
            action, conf, _ = ranked[0]
            record = {"kind": "step", "said": command, "step": step + 1, "ms": round(ms),
                      "action": action, "confidence": conf, "state": state, "answers": a,
                      "ranked": [(x, round(p, 2), round(sc, 2)) for x, p, sc in ranked[:4]]}
            if step and decide.noul(a, "command_done") >= DONE:
                print(f"  [{ms:.0f} ms] done (command_done {decide.noul(a, 'command_done'):.2f})")
                self.log.save({**record, "result": "done"}, shot)
                break
            if step == 0:
                n, p = decide.level(a, "steps_needed")
                need = min(MAX_STEPS, n + 1) if n is not None and p >= STEPS_SURE else MAX_STEPS
            print(f"  [{ms:.0f} ms] {action} ({conf:.2f})" + (
                f", {need} action{'s' * (need > 1)} needed" if step == 0 and need < MAX_STEPS else ""))
            if action == "done":
                self.log.save({**record, "result": "done"}, shot)
                break
            marks: dict = {}
            desc = action
            if action == "unclear" or conf < NOT_SURE:
                result = "stopped: not sure what to do"
                print("    Not sure what to do; try saying it another way.")
            else:
                try:
                    action, do, key, marks, desc = self.choose(ranked, a, command, steps, shot,
                                                               continuing, done, need)
                    record["action"] = action
                    if do == "done":
                        self.log.save({**record, "result": "done"}, shot)
                        break
                    if do == "repeat":
                        print(f"    Already did {desc}; finished.")
                        self.log.save({**record, "result": "repeat: treated as done"}, shot, marks)
                        break
                    if isinstance(do, str):
                        result = do
                    elif not confirmed and decide.noul(a, "risky") >= RISKY:
                        self.pending = Pending(command, desc, do, time.time(), list(steps),
                                               continuing, key, finishes(a, action, ranked))
                        result = f"waiting for yes: {desc}"
                        print(f"    «{command}» can't be taken back (next: {desc}). "
                              "Say 'yes' to go ahead.")
                    else:
                        if action != ranked[0][0]:
                            print(f"    ({ranked[0][0]} can't be done; {action} instead)")
                        try:
                            result = do()
                        except BaseException as e:  # Ctrl-C, or a test stopping it: keep the record
                            if not isinstance(e, (ValueError, RuntimeError, KeyError)):
                                self.log.save({**record, "did": desc,
                                               "result": f"interrupted: {e}"}, shot, marks)
                            raise
                        done.add(key)
                except (ValueError, RuntimeError, KeyError) as e:
                    result = f"failed: {e}"
                print(f"    -> {result}")
            self.log.save({**record, "did": desc, "result": result}, shot, marks)
            failed = result.startswith(("failed", "stopped", "waiting"))
            steps.append(f"{desc}: {result}" if failed else desc)
            if failed:
                ok = False
                break
            if len(steps) >= need or finishes(a, action, ranked):
                break
            # let the screen update; a web page needs longer before it shows what it is
            time.sleep(1.0 if action in ("go_to_website", "web_search") else 0.15)
            shot = self.look()
        else:
            print("    Too many steps, stopped.")
            ok = False
        self._remember(command, steps)
        print(f"  done in {time.time() - start:.1f}s")
        return ok

    def choose(self, ranked, a, command, steps, shot, continuing, done, need):
        """The best-ranked action that can be carried out: its details are clear, and it
        doesn't repeat an earlier step of this command. Returns (action, do, key, marks,
        desc), where `do` is "done", "repeat" or a "stopped: ..." message if none can."""
        best = ranked[0][2]
        stop = None
        for action, p, score in ranked:
            if action == "unclear" or score < max(0.05, ALT_SHARE * best):
                break
            if action == "done":
                return action, "done", None, {}, "done"
            do, key, marks, desc = self.plan(action, a, command, steps, shot, continuing)
            if isinstance(do, str):
                stop = stop or (action, do, None, marks, desc)
                continue
            if key in done and (need == MAX_STEPS or action not in REPEATABLE
                                or key[0] == "keys"):  # cmd+b twice would undo it
                stop = stop or (action, "repeat", key, marks, desc)
                continue
            return action, do, key, marks, desc
        return stop or (ranked[0][0], "stopped: not sure what to do", None, {}, ranked[0][0])

    def times(self, a: dict) -> int:
        t, c = decide.choice(a, "times")
        return int(t) if t and t.isdigit() and c >= PICK_SURE else 1

    def plan(self, action: str, a: dict, command: str, steps: list[str], shot: mac_actions.Shot,
             continuing: dict | None = None):
        """Work out the action from Jev's answers. Returns (do, key, marks, desc): `do` performs
        it (or is a 'stopped: ...' message), `key` identifies it, `marks` are drawn in the log,
        `desc` says what it is in words."""
        m = self.mac
        if action == "open_app":
            app, c = top(a, "app", PICK_SURE)
            if not app:
                return "stopped: which app?", None, {}, "open an app"
            return lambda: m.open_app(app), (action, app), {}, f"open {app}"
        if action == "open_folder":
            folder, c = top(a, "folder", PICK_SURE)
            if folder not in mac_actions.FOLDERS:
                return "stopped: which folder?", None, {}, "open a folder"
            return lambda: m.open_folder(folder), (action, folder), {}, f"open the {folder} folder"
        if action == "calculate":
            text, _ = best_sum(a)
            if not text:
                return "stopped: what sum?", None, {}, "calculate"
            if shot.app != "Calculator":
                def do():
                    m.open_app("Calculator")
                    time.sleep(0.5)
                    return m.type_text(text)
                return do, (action, text), {}, \
                    f"open Calculator and type {text}: the answer shows on its display"
            return lambda: m.type_text(text), (action, text), {}, \
                f"type {text} into Calculator: the answer shows on its display"
        if action in ("go_to_website", "web_search", "type_text"):
            text, _ = top(a, "text", 0.1)
            if not text:
                return "stopped: what words?", None, {}, action.replace("_", " ")
            if action == "go_to_website":
                url = website(text)
                return lambda: m.open_url(url), (action, url), {}, \
                    f"go to {url}: the browser opens the page"
            if action == "web_search":
                url = search_url(text)
                return lambda: m.open_url(url), (action, url), {}, \
                    f"search the web for {text!r}: the browser opens with the results"
            if continuing and continuing["did"] and str(continuing["did"][-1]).startswith("type ") \
                    and text[:1].isalnum():
                text = " " + text  # dictation that went on after a pause
            return lambda: m.type_text(text), (action, text), {}, f"type {text!r}"
        if action == "shortcut":
            name, c = top(a, "shortcut", PICK_SURE)
            keys = name[5:] if name and name.startswith("keys ") else SHORTCUTS.get(name or "", ("",))[0]
            if not keys:
                return "stopped: no key fits", None, {}, "press a key"
            n = self.times(a)
            seq = " ".join([keys] * n)
            k = combo_key(keys)
            what = next((i.path for i in shot.menus or [] if k and combo_key(i.keys) == k), "")
            return (lambda: m.press_keys(seq)), k or (action, name), {}, \
                f"press {keys}" + (f" ({what})" if what else "") + (f" {n} times" if n > 1 else "")
        if action == "menu_command":
            item = self.menu_choice(a, shot)
            if item is None:
                return "stopped: no menu command fits", None, {}, "choose a menu command"
            return (lambda: m.press_menu(item)), combo_key(item.keys) or (action, item.path), {}, \
                f"choose {item.path}"
        if action == "system_key":
            name, c = top(a, "system_key", PICK_SURE)
            if name not in mac_actions.NX_KEYS:
                return "stopped: which key?", None, {}, "press a media key"
            n = self.times(a)
            return (lambda: m.system_key(name, n)), (action, name), {}, \
                f"press {name.replace('_', ' ')}" + (f" {n} times" if n > 1 else "")

        T = targets(shot)
        b, b_sure = decide.box(a, "target_box")
        visible = decide.noul(a, "target_visible", 1.0)
        marks: dict = {"box": b}

        def at(p):
            return action, (round(p[0], 2), round(p[1], 2))

        if action == "scroll":
            direction, _ = decide.choice(a, "scroll_direction")
            direction = direction if direction in ("up", "down", "left", "right") else "down"
            n, _ = decide.level(a, "scroll_amount")
            lines = SCROLL_LINES[min(3, max(0, n if n is not None else 1))] * self.times(a)
            name, c = decide.choice(a, "target")
            if name in T and c >= TARGET_SURE:
                p = T[name].center
            elif b and visible >= 0.5:
                p = ((b["left"] + b["right"]) / 2, (b["top"] + b["bottom"]) / 2)
            else:
                p = (0.5, 0.5)
            marks["point"] = p
            return (lambda: m.scroll(shot, *p, direction, lines)), at(p), marks, \
                f"scroll {direction} {lines} lines"
        if action == "select_text":
            f, cf = decide.choice(a, "select_from")
            t, ct = decide.choice(a, "select_to")
            if f in T and T[f].line and cf >= TARGET_SURE:
                # ends at what select_to ranks first, else where it starts
                ends = [T[f]] + ([T[t]] if t in T and T[t].line and ct >= PICK_SURE else [])
                pos = (lambda x: (x.top, x.left))
                l0 = min((e.line for e in ends), key=pos)
                l1 = max((e.last or e.line for e in ends), key=pos)
                start = (max(0.0, l0.left - 0.002), l0.center[1])
                end = (min(1.0, l1.right + 0.002), l1.center[1])
                marks.update(text=l0, text_end=l1, drag=(start, end))
                desc = f"select from «{l0.text[:40]}» to «{l1.text[:40]}»"
                return (lambda: m.drag(shot, start, end)), at(start), marks, desc
            name, c = decide.choice(a, "target")
            if name in T and c >= TARGET_SURE and T[name].line:
                l0, l1 = T[name].line, T[name].last or T[name].line
                start, end = (max(0.0, l0.left - 0.002), l0.center[1]), \
                    (min(1.0, l1.right + 0.002), l1.center[1])
            elif b and visible >= 0.3:
                h = b["bottom"] - b["top"]
                start, end = (b["left"] + 0.002, b["top"] + 0.25 * h), \
                    (b["right"], b["bottom"] - 0.25 * h)
            else:
                return "stopped: I can't see that text", None, marks, "select text"
            marks["drag"] = (start, end)
            return (lambda: m.drag(shot, start, end)), at(start), marks, "select text"

        p, what = self.locate(a, "target", command, steps, shot, b, visible, marks, b_sure)
        if p is None:
            return "stopped: I can't see that on screen", None, marks, f"{action.replace('_', ' ')}"
        marks["point"] = p
        if action == "drag":
            dest, c = decide.choice(a, "drop_target")
            if dest not in T or c < TARGET_SURE:
                return "stopped: where should it go?", None, marks, f"drag {what}"
            q = T[dest].center
            marks["drag"] = (p, q)
            return (lambda: m.drag(shot, p, q, slow=True)), at(p), marks, f"drag {what} onto {dest}"
        if action == "double_click":
            return (lambda: m.click(shot, *p, count=2)), at(p), marks, f"double-click {what}"
        if action == "right_click":
            return (lambda: m.click(shot, *p, button="right")), at(p), marks, f"right-click {what}"
        return (lambda: m.click(shot, *p)), at(p), marks, f"click {what}"

    def locate(self, a: dict, question: str, command: str, steps: list[str],
               shot: mac_actions.Shot, b: dict | None, visible: float, marks: dict,
               b_sure: float = 1.0):
        """Where to click: the chosen element's or text's exact position; else Jev's box,
        moved onto the element under it, or refined with a zoomed look when it is small."""
        T = targets(shot)
        name, c = decide.choice(a, question)
        if name in T and PICK_SURE <= c < TARGET_SURE and b and visible >= 0.3:
            probs = (a.get(question) or {}).get("probabilities") or {}
            cx, cy = (b["left"] + b["right"]) / 2, (b["top"] + b["bottom"]) / 2
            boxed = [t for t in T.values() if _inside(t.box, cx, cy)]
            other = min(boxed, key=lambda t: _area(t.box)) if boxed else None
            bb = (b["left"], b["top"], b["right"], b["bottom"])
            if other and other.name != name and 0.1 <= (probs.get(other.name) or 0) < c:
                c = TARGET_SURE  # it weighed both and liked the named one better
            elif ((not other or _area(other.box) > 6 * _area(bb) + 1e-4)
                  and _overlaps(T[name].box, bb)):
                c = TARGET_SURE  # the box's middle is on nothing, but it touches the named one
        if name in T and c >= TARGET_SURE:
            t = T[name]
            marks["target"] = t.box
            if t.line:
                marks["text"] = t.line
                return self.point_on(t.line, command, b), name
            return t.center, name
        if not b or visible < 0.3:
            return None, None
        cx, cy = (b["left"] + b["right"]) / 2, (b["top"] + b["bottom"]) / 2
        bb = (b["left"], b["top"], b["right"], b["bottom"])
        if b_sure < BOX_SURE:  # an unsure box: a named thing it touches, or it must be small
            probs = (a.get(question) or {}).get("probabilities") or {}
            near = [T[n] for n, p in probs.items() if n in T and p >= 0.05 and _overlaps(T[n].box, bb)]
            if near:
                t = max(near, key=lambda t: probs[t.name])
                marks["target"] = t.box
                return (self.point_on(t.line, command, b) if t.line else t.center), t.name
            if max(bb[2] - bb[0], bb[3] - bb[1]) > 0.1:
                return None, None
        under = [t for t in T.values() if _inside(t.box, cx, cy) and _area(t.box) <= 6 * _area(bb) + 1e-4]
        if under:
            t = min(under, key=lambda t: _area(t.box))
            marks["target"] = t.box
            return (self.point_on(t.line, command, b) if t.line else t.center), t.name
        w, h = b["right"] - b["left"], b["bottom"] - b["top"]
        if (w < SMALL or h < SMALL) and max(w, h) < 0.12:
            b = self.refine(command, steps, shot, b)
            marks["zoom_box"] = b
        return ((b["left"] + b["right"]) / 2, (b["top"] + b["bottom"]) / 2), "the spot Jev marked"

    @staticmethod
    def menu_choice(a: dict, shot: mac_actions.Shot):
        best, best_c = None, PICK_SURE
        items = {m.path: m for m in shot.menus}
        for k in range(len(menu_chunks(shot))):
            name, c = top(a, f"menu_{k}")
            if name in items and c >= best_c:
                best, best_c = items[name], c
        return best

    @staticmethod
    def point_on(line: mac_actions.TextLine, said: str, b: dict | None) -> tuple[float, float]:
        """Where to click on a line of text that may hold several things ('Save Cancel'): the
        words of it that were said, else where Jev's box is on it, else its middle."""
        cx, cy = line.center
        if len(line.words) > 1:
            spoken = set(re.findall(r"\w+", said.lower()))
            hit = [w for w in line.words if re.sub(r"\W", "", w[0].lower()) in spoken]
            if hit and len(hit) < len(line.words):
                return (hit[0][1] + hit[-1][2]) / 2, cy
            if b and line.left <= (b["left"] + b["right"]) / 2 <= line.right \
                    and b["top"] - 0.02 <= cy <= b["bottom"] + 0.02:
                return (b["left"] + b["right"]) / 2, cy
        return cx, cy


def voice_loop(brain: Brain) -> None:
    print("Loading the speech model (the first run downloads it: about 145 MB)...")
    import voice  # loads the speech model
    voice.set_vocabulary(brain.apps)
    voice.warm_up()
    mic = voice.Mic()
    seen: Future | None = None  # screenshot taken while you talk
    print(f"Speak; it acts when you pause ({voice.PAUSE_S}s). Say 'quit' to exit; "
          "Ctrl-C also exits.")
    for kind, text in mic.events():
        if kind == "start":
            seen = brain.look_soon()  # look at the screen while you're still talking
        elif text:
            if text.lower().strip(" .!?") in EXIT_WORDS:
                return
            shot = seen.result() if seen else brain.look()
            if brain.hear(text, shot, final=(kind == "final")):
                mic.cut()  # anything said after this is a new command
                seen = None
                print("Listening...")


def main() -> None:
    p = argparse.ArgumentParser(description="Control your Mac by voice or text, with Jev.")
    p.add_argument("--voice", action="store_true", help="speak commands instead of typing them")
    p.add_argument("command", nargs="*", help="run one command and exit")
    args = p.parse_args()

    try:
        key = decide.api_key()
    except decide.DecisionError as e:
        raise SystemExit(str(e))
    if not key:
        raise SystemExit("No API key. Store your OpenRouter key in the Keychain (it will ask):\n"
                         f'  security add-generic-password -a "$USER" -s {decide.KEYCHAIN_SERVICE} -w')
    missing = [n for n, ok in (("Screen Recording", mac_actions.screen_recording_ok()),
                               ("Accessibility", mac_actions.accessibility_ok())) if not ok]
    if missing:
        raise SystemExit(f"Missing permission: {' and '.join(missing)}. Turn it on for the app "
                         "you run this from (Terminal, iTerm, or Claude for its terminal panel) in "
                         "System Settings > Privacy & Security, then quit and reopen that app.")
    log = StepLog()
    brain = Brain(Jev(key), log)
    print(f"Decision model: {decide.MODEL}")
    if log.dir:
        print(f"Saving screenshots and decisions to logs/{log.dir.rsplit('/', 1)[-1]}/ "
              "(AGENT_LOG=0 turns this off)")
    try:
        if args.command:
            brain.hear(" ".join(args.command), brain.look(), final=True)
        elif args.voice:
            voice_loop(brain)
        else:
            while True:
                text = input("you> ").strip()
                if text.lower() in EXIT_WORDS:
                    break
                if text:
                    brain.hear(text, brain.look(), final=True)
    except decide.DecisionError as e:
        raise SystemExit(str(e))
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.")
    finally:
        log.flush()


if __name__ == "__main__":
    main()
