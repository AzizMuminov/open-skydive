"""A made-up Finder that stands in for mac_actions: folders and files, one window (or only the
desktop), a selection, names being typed, the clipboard and the Trash. Clicks, drags, keys and menu
commands change it the way they change the real one, so a whole command, or a goal of many, can be
carried out on it. With `draw`, each screenshot is drawn off screen (WebKit) and its text is read
like that of a real one. No file of yours is read or changed, and nothing appears on your screen.
"""

from __future__ import annotations

import copy
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import agent  # noqa: E402
import mac_actions as mac  # noqa: E402
import scenarios  # noqa: E402
import screens  # noqa: E402

W, H = 1440, 900                       # the screen, in points
WIN = (190, 60, 1230, 700)             # the window: left, top, right, bottom
SIDE = 380                             # the sidebar ends here
LIST = (SIDE, 140, 1230, 700)          # where the files are, under the toolbar and the header
ROW, CELL = 24, (112, 104)             # a row of the list; a cell of the view as icons
COLUMN = 210                           # how wide a column is, in the view as columns
SIDEBAR = [("Recents", "clock"), ("Applications", "app"), ("Desktop", "desktop"),
           ("Documents", "doc"), ("Downloads", "download"), ("iCloud Drive", "cloud")]
NEEDS_ONE = ("Open", "Get Info", "Rename", "Compress", "Duplicate", "Make Alias", "Quick Look",
             "Add to Dock", "Move to Trash", "Copy", "Cut", "New Folder with Selection")
KIND = {**screens.KINDS, "docx": "Microsoft Word document", "pages": "Pages Document",
        "mp3": "MP3 audio", "m4a": "Apple MPEG-4 audio", "mp4": "MPEG-4 movie", "csv": "CSV document",
        "key": "Keynote Presentation", "numbers": "Numbers Spreadsheet"}

MESS = {  # a desktop to tidy
    "Projects": {"site": {}, "app": {}}, "untitled folder": {},
    **dict.fromkeys([
        "Screenshot 2026-11-28 at 09.12.05.png", "Screenshot 2026-12-02 at 10.14.33.png",
        "Screenshot 2026-12-02 at 10.15.01.png", "Screenshot 2026-12-07 at 18.40.12.png",
        "Screenshot 2026-12-11 at 08.03.47.png", "Screenshot 2026-12-14 at 21.55.30.png",
        "Screenshot 2026-12-15 at 13.22.09.png", "IMG_2041.HEIC", "IMG_2042.HEIC", "beach.jpg",
        "birthday cake.jpg", "Invoice March.pdf", "Invoice April.pdf", "Receipt train tickets.pdf",
        "lease agreement signed.pdf", "boarding pass.pdf", "Untitled.txt", "notes.txt",
        "todo old.txt", "Budget 2026.xlsx", "cv final v3.docx", "cv final FINAL.docx",
        "Zoom installer.dmg", "setup.dmg", "archive.zip"])}
HOME = {"Desktop": MESS, "Documents": {"Taxes": {}, "Letters": {}, "Report.pdf": None,
                                       "Family tree.pages": None},
        "Downloads": {"Installers": {}, "Firefox 146.dmg": None, "holiday song.mp3": None,
                      "Interview.m4a": None, "Invoice 881.pdf": None, "Invoice 902.pdf": None,
                      "menu.pdf": None, "trailer.mp4": None, "podcast 12.mp3": None},
        "Applications": {}, "iCloud Drive": {}, "Recents": {}, "Pictures": {}, "Movies": {},
        "Music": {}}


def ending(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


class Finder:
    """The same functions as mac_actions, on `home`: {folder: {name: None for a file, or a dict}}."""

    BROWSERS = mac.BROWSERS

    def __init__(self, home: dict | None = None, at: tuple = ("Desktop",), window: bool = True,
                 view: str = "list", draw: bool = False):
        self.home = copy.deepcopy(HOME if home is None else home)
        self.at, self.window, self.view, self.draw = list(at), window, view, draw
        self.app, self.title = "Finder", ""      # another app in front, and its window's title
        self.picked: set[str] = set()            # what is selected
        self.naming: str | None = None           # the file or folder whose name is being typed,
        self.typed: str | None = None            # and what was typed
        self.held: tuple | None = None           # the clipboard: (folder, names)
        self.shy = False                         # a new folder's name field closes by itself
        self.trash: list[str] = []
        self.top = 0                             # how far the list is scrolled, in points
        self.ids: dict[tuple, str] = {}          # each file's address, by its path
        self.been: list[list] = []               # folders to go back to
        self.kept: list = []                     # for Undo
        self.mouse = (0.5, 0.5)
        self.did: list[str] = []                 # each action, in words
        self.said: list[str] = []                # what was said on the screen
        self.sounds: list[str] = []
        self.shots, self.slow = 0, 0.0           # pictures drawn, and a pause after each action
        self._els: list | None = None

    # ------------------------------------------------------------ what is there

    def folder(self, at: list | None = None) -> dict:
        d = self.home
        for name in self.at if at is None else at:
            d = d[name]
        return d

    def name(self, at: list | None = None) -> str:
        """The folder's name; the home folder is the one with the others in it."""
        return ((self.at if at is None else at) or ["home"])[-1]

    def names(self, at: list | None = None) -> list[str]:
        """The files and folders listed, in order."""
        here = ["Desktop"] if not self.window else self.at if at is None else at
        return sorted(self.folder(here), key=lambda n: (n.lower(), n))

    def inner(self) -> list | None:
        """As columns: the folder that is picked. One more column shows what is in it."""
        if self.window and self.view == "columns" and len(self.picked) == 1:
            name, = self.picked
            if self.folder().get(name) is not None:
                return [*self.at, name]
        return None

    def address(self, path: list) -> str:
        """A file's address: as in Finder only a number, which it keeps when it is moved or gets
        another name."""
        if tuple(path) not in self.ids:
            self.ids[tuple(path)] = f"file:///.file/id=1.{len(self.ids) + sum(map(len, self.ids))}"
        return self.ids[tuple(path)]

    def _carry(self, old: list, new: list) -> None:
        """What was at the path `old` is at `new` now, with all that is in it."""
        for p in [p for p in self.ids if p[:len(old)] == tuple(old)]:
            self.ids[(*new, *p[len(old):])] = self.ids.pop(p)

    def place(self, n: int, inner: bool = False) -> tuple[float, float, float, float]:
        """Where the n-th one is drawn, in points; also when that is outside the window."""
        l, t, r, _ = LIST
        if self.window and self.view == "columns":
            # at the right edge, but one further left when something is picked: one more column
            # shows what is in that folder, or a look at the files
            x = r - COLUMN * (2 if self.picked and not inner else 1)
            y = t + 4 + ROW * n - (0 if inner else self.top)
            return x, y, x + COLUMN, y + ROW
        if self.window and self.view == "gallery":  # a strip under a large picture
            x = l + 6 + 60 * n - self.top
            return x, LIST[3] - 70, x + 56, LIST[3] - 6
        if not self.window:  # the desktop: columns from the right
            col, row = divmod(n, 7)
            x, y = W - 118 * (col + 1), 44 + 118 * row
            return x, y, x + 104, y + 100
        if self.view == "list":
            y = t + 4 + ROW * n - self.top
            return l, y, r, y + ROW
        across = int((r - l - 20) // CELL[0])
        row, col = divmod(n, across)
        x, y = l + 14 + CELL[0] * col, t + 8 + CELL[1] * row - self.top
        return x, y, x + CELL[0] - 8, y + CELL[1] - 6

    def spot(self, n: int) -> tuple[float, float]:
        """The middle of its icon."""
        return self._icon(self.place(n))

    def _icon(self, place: tuple) -> tuple[float, float]:
        x0, y0, x1, y1 = place
        return ((x0 + 34, (y0 + y1) / 2) if self.window and self.view == "list" else
                ((x0 + x1) / 2, (y0 + y1) / 2) if self.window and self.view == "columns" else
                ((x0 + x1) / 2, y0 + 32))

    def inside(self, x: float, y: float) -> bool:
        """Whether a point is where the files are shown."""
        if not self.window:
            return y > 25
        l, t, r, b = LIST
        return l <= x <= r and t <= y <= b

    def under(self, x: float, y: float) -> str:
        """The file at a point, or ''. In the list a row takes the click along its whole width."""
        if self.inside(x, y):
            for n, name in enumerate(self.names()):
                x0, y0, x1, y1 = self.place(n)
                if x0 <= x < x1 and y0 <= y < y1:
                    return name
        return ""

    def reach(self) -> float:
        """How far the list can be scrolled."""
        if not self.window or not self.names():
            return 0
        if self.view == "gallery":
            return max(0, self.place(len(self.names()) - 1)[2] + self.top - LIST[2] + 6)
        return max(0, self.place(len(self.names()) - 1)[3] + self.top - LIST[3] + 4)

    def parts(self) -> list[tuple]:
        """The rest of what can be clicked: (role, label, left, top, right, bottom, icon)."""
        out, x = [], 40
        titles = [self.app] + (["File", "Edit", "View", "Go", "Window", "Help"])
        for t in titles:
            w = 9 * len(t) + 14
            out.append(("menu", t, x, 0, x + w, 25, ""))
            x += w
        if self.app != "Finder" or not self.window:
            return out
        out += [("button", b, 202 + 20 * k, 72, 214 + 20 * k, 84, "") for k, b in enumerate(
            ("close window", "minimize window", "full screen window"))]
        for k, (name, icon) in enumerate(SIDEBAR):
            out.append(("item", name, 198, 124 + 28 * k, 372, 150 + 28 * k, icon))
        for x, name, icon in ((390, "Back", "back"), (422, "Forward", "forward"),
                              (1010, "as Icons", "grid"), (1042, "as List", "list"),
                              (1090, "Share", "share"), (1122, "Edit Tags", "tag"),
                              (1154, "Action", "more"), (1186, "Search", "search")):
            out.append(("button", name, x, 72, x + 30, 100, icon))
        return out

    # ------------------------------------------------------------ what the agent reads

    def installed_apps(self, limit: int = 250) -> list[str]:
        return scenarios.INSTALLED[:limit]

    def running_apps(self) -> list[str]:
        return list(scenarios.RUNNING)

    def frontmost_app(self) -> str:
        return self.app

    def region(self) -> str:
        return "United States, USD"

    def focused_field(self) -> str:
        return ("a text field: typed text goes there" if self.naming else
                "not a text field (Outline)" if self.app == "Finder" else "unknown")

    def app_context(self) -> dict:
        if self.app != "Finder":
            return {"window_title": self.title} if self.title else {}
        sel = [n for n in self.names() if n in self.picked]
        out: dict = {}
        if self.window:
            out = {"window_title": self.name(), "window_frame": (WIN[0] / W, WIN[1] / H, WIN[2] / W, WIN[3] / H)}
        if self.window and self.view == "columns":
            if self.naming:
                return {}
            out["window_title"] = self.name(self.inner())
            sel = sel or [self.name()]
        if sel and not self.naming:
            out["selected_items"] = sel[:12] + ([f"and {len(sel) - 12} more"] if len(sel) > 12 else [])
        return out

    def menu_items(self, max_age: float = 15.0) -> list:
        if self.app != "Finder":
            return []
        items = scenarios.menu_list("Finder")
        have = {p for p, _ in items}
        if "File > New Folder with Selection" not in have:
            items.append(("File > New Folder with Selection", "ctrl+cmd+n"))
        n = len(self.picked)
        out = []
        for path, keys in items:
            last = path.split(" > ")[-1]
            if last in NEEDS_ONE and not n:
                continue  # dimmed
            if last == "New Folder with Selection":  # how many, or the name of the only one
                path = path + f" ({n} Items)" if n > 1 else path.replace("Selection", f"“{min(self.picked)}”")
            out.append(mac.MenuItem(path, keys))
        return out

    def finder_files(self, whole: bool = True, budget: float = 6.0):
        if self.app != "Finder" or not self.names():
            return None
        columns = self.window and self.view == "columns"
        icons = self.window and self.view in ("icons", "gallery")
        out = None
        for at in [self.at if self.window else ["Desktop"], self.inner()]:
            if at is None or not self.folder(at):
                continue
            l, t, r, b = LIST if self.window else (0, 25, W, H)
            inside, files = self.folder(at), []
            if columns:
                l, _, r, _ = self.place(0, at != self.at)
            for n, name in enumerate(self.names(at)):
                x, y = self._icon(self.place(n, at != self.at))
                shown = t + 4 <= y <= b - 4 and l <= x <= r
                near = t - CELL[1] <= y <= b + CELL[1] and l - 60 <= x <= r + 60
                if near if icons else whole or shown:  # (as icons it has only those near the view)
                    files.append(mac.File(
                        name, inside[name] is not None, (x / W, y / H), shown,
                        at == (self.at if self.window else at) and name in self.picked,
                        self.address([*at, name])))
            out = mac.Files(files, (l / W, t / H, r / W, b / H),
                            sum(f.selected for f in files) if columns or icons
                            else len(self.picked), whole and not columns and
                            len(files) == len(inside), columns, out,
                            len(inside) - len(files) if columns or icons else None)
        return out

    def screenshot(self, max_px: int = 1024):
        self._els = None
        if not self.draw:
            return mac.Shot(None, "", W, H, (0, 0, W, H))
        full = _draw(self.html())
        self.shots += 1
        b64, w, h = mac._jpeg(full, max_px)
        return mac.Shot(full, b64, w, h, (0, 0, W, H))

    def read_text(self, img) -> list:
        return mac.read_text(img) if img is not None else []

    def ui_elements(self, budget: float = 0.15, limit: int = 150) -> list:
        out = [mac.Element(role, label, x0 / W, y0 / H, x1 / W, y1 / H)
               for role, label, x0, y0, x1, y1, _ in self.parts()]
        if self.app == "Finder":
            inside = self.folder(["Desktop"] if not self.window else self.at)
            for n, name in enumerate(self.names()):
                x0, y0, x1, y1 = self.place(n)
                if self.window and self.view == "columns":  # (their names are only in the picture)
                    out.append(mac.Element("text field", "", x0 / W, y0 / H, x1 / W, y1 / H))
                elif self.inside((x0 + x1) / 2, (y0 + y1) / 2):
                    label = name
                    if self.window and self.view == "list":
                        label += " " + " ".join(self.facts(n, name, inside[name] is not None))
                    out.append(mac.Element("item" if self.window else "icon", label[:70],
                                           x0 / W, y0 / H, x1 / W, y1 / H))
        return out[:limit]

    @staticmethod
    def facts(n: int, name: str, folder: bool) -> tuple[str, str, str]:
        dates = ("Today at 09:12", "Yesterday at 17:40", "14 Dec 2026 at 11:05",
                 "12 Dec 2026 at 16:22", "9 Dec 2026 at 08:47", "2 Dec 2026 at 19:30")
        size = "--" if folder else f"{(len(name) * 337 + 48) % 900 + 12} KB"
        return dates[len(name) % 6], size, "Folder" if folder else KIND.get(ending(name), "Document")

    def pointer(self, shot) -> tuple:
        return self.mouse

    # ------------------------------------------------------------ what the agent does

    def _note(self, what: str) -> str:
        self.did.append(what)
        if self.slow:
            time.sleep(self.slow)
        return what[0].upper() + what[1:] + "."

    def _keep(self) -> None:
        self.kept.append(copy.deepcopy((self.home, self.at, self.trash, self.ids)))

    def _name(self) -> None:
        """The name being typed is finished."""
        if self.naming is None:
            return
        old, new, self.naming = self.naming, self.typed, None
        self.typed = None
        d = self.folder()
        if new and new != old and old in d:
            ext = ending(old)
            if d[old] is None and ext and ending(new) != ext:
                new = f"{new}.{ext}"  # only the name before the ending was selected
            if new in d:
                self._note(f"the name {new} is taken")
                return
            d[new] = d.pop(old)
            self._carry([*self.at, old], [*self.at, new])
            self.picked = {new}
            self._note(f"named it {new}")

    def _go(self, at: list, back: bool = True) -> None:
        self._name()
        if back and self.window:
            self.been.append(list(self.at))
        self.app, self.title = "Finder", ""
        self.window, self.at, self.picked, self.top = True, list(at), set(), 0
        self._note(f"opened {self.name(at)}")

    def _open(self, name: str) -> None:
        if self.folder().get(name) is not None:
            self._go([*(self.at if self.window else ["Desktop"]), name])
        elif name:
            self.app, self.title = ("TextEdit" if ending(name) == "txt" else "Preview"), name
            self._note(f"opened the file {name}")

    def _move(self, names: list[str], to: list, copies: bool = False) -> None:
        here, there = self.folder(), self.folder(to)
        names = [n for n in names if n in here and [*self.at, n] != to[:len(self.at) + 1]]
        if here is there and copies and names:  # pasted where they are: copies beside them
            self._copy(names)
            return
        if here is there or not names:
            self._note("moved nothing")
            return
        self._keep()
        for n in names:
            new = n
            while new in there:  # (the real one asks; both are kept here)
                stem, dot, ext = new.rpartition(".")
                new = f"{stem} 2.{ext}" if dot else f"{new} 2"
            there[new] = copy.deepcopy(here[n]) if copies else here.pop(n)
            if not copies:
                self._carry([*self.at, n], [*to, new])
        self.picked -= set(names)
        self._note(f"{'copied' if copies else 'moved'} {len(names)} to {self.name(to)}")

    def click(self, shot, fx: float, fy: float, button: str = "left", count: int = 1,
              command: bool = False) -> str:
        x, y = fx * W, fy * H
        self.mouse = (fx, fy)
        self._name()
        for role, label, x0, y0, x1, y1, _ in self.parts():
            if x0 <= x < x1 and y0 <= y < y1:
                if role == "item" and count == 1:
                    self._go([label])
                elif label in ("as Icons", "as List"):
                    self.view, self.top = label[3:].lower(), 0
                    self._note(f"view {label}")
                elif label == "Back" and self.been:
                    self._go(self.been.pop(), back=False)
                elif label == "close window":
                    self.window = False
                    self._note("closed the window")
                else:
                    self._note(f"clicked {label} ({role})")
                return self.did[-1]
        if self.app != "Finder":
            return self._note("clicked in another app")
        self._column(x)
        name = self.under(x, y)
        if button == "right" or not name:
            self.picked = {name} if name and name not in self.picked else self.picked if name else set()
            return self._note(f"{'right-clicked' if button == 'right' else 'clicked'} {name or 'nothing'}")
        if command:
            self.picked ^= {name}
            return self._note(f"command-clicked {name}")
        self.picked = {name}
        if count == 2 and self.view != "columns":
            self._open(name)
            return self.did[-1]
        return self._note(f"clicked {name}")

    def _column(self, x: float) -> None:
        """As columns, a click in the last one is in the folder that was picked."""
        inner = self.inner()
        if inner and x >= LIST[2] - COLUMN:
            self.at, self.picked, self.top = inner, set(), 0

    def move_mouse(self, shot, fx: float, fy: float) -> str:
        self.mouse = (fx, fy)
        return self._note("moved the mouse")

    def drag(self, shot, start, end, slow: bool = False) -> str:
        x, y, x1, y1 = start[0] * W, start[1] * H, end[0] * W, end[1] * H
        self.mouse = tuple(end)
        self._name()
        self._column(x)
        name = self.under(x, y)
        if self.app != "Finder" or not self.inside(x, y):
            return self._note("dragged nothing")
        if not name:  # a frame around files selects them
            self.picked = {n for k, n in enumerate(self.names())
                           if min(y, y1) < self.spot(k)[1] < max(y, y1)
                           and min(x, x1) < self.spot(k)[0] < max(x, x1)}
            return self._note(f"dragged a frame around {len(self.picked)}")
        if name not in self.picked:
            self.picked = {name}
        moved, onto = sorted(self.picked), self.under(x1, y1)
        side = next((p[1] for p in self.parts() if p[0] == "item" and p[2] <= x1 < p[4]
                     and p[3] <= y1 < p[5]), "")
        if side in self.home and side not in ("Recents", "Applications"):
            self._move(moved, [side])
        elif onto and onto not in self.picked and self.folder().get(onto) is not None:
            self._move(moved, [*(self.at if self.window else ["Desktop"]), onto])
        else:
            self._note(f"dragged {len(moved)} to {onto or 'an empty place'}")
        return self.did[-1]

    def scroll(self, shot, fx: float, fy: float, direction: str = "down", lines: int = 8) -> str:
        self.top = min(self.reach(), max(0, self.top + 10 * lines * (1 if direction == "down" else -1)))
        return self._note(f"scrolled {direction}")

    def scroll_files(self, shot, there, f) -> str:
        l, t, r, b = there.area
        by = (f.spot[1] - (t + b) / 2) * H if l <= f.spot[0] <= r else (f.spot[0] - (l + r) / 2) * W
        if self.view != "gallery" or not l <= f.spot[0] <= r:  # (up or down does nothing there)
            self.top = min(self.reach(), max(0, self.top + round(by)))
        return self._note(f"scrolled to {f.name}")

    def type_text(self, text: str) -> str:
        if self.naming:
            self.typed = (self.typed or "") + text
        elif self.app == "Finder":
            hit = next((n for n in self.names() if n.lower().startswith(text.lower())), None)
            self.picked = {hit} if hit else self.picked
        return self._note(f"typed {text!r}")

    def press_keys(self, keys: str) -> str:
        mac.parse_keys(keys)  # unknown keys fail as they would for real
        for combo in keys.split():
            k = agent.combo_key(combo)
            self._command(k[1] if k else combo.lower())
        return f"Pressed {keys}."

    def press_menu(self, item) -> str:
        k = agent.combo_key(item.keys)
        self._command(k[1] if k else "", item.path)
        return f"Chose {item.path}."

    def _command(self, keys: str, path: str = "") -> None:
        """A key combination, or a menu command (its path)."""
        last = re.sub(r" \(\d+ Items\)$", "", path.split(" > ")[-1])
        if last.startswith("New Folder with “"):
            last = "New Folder with Selection"
        if self.app != "Finder":
            self._note(f"pressed {path or keys} in {self.app}")
            return
        if self.naming and keys in ("return", "enter"):
            self._name()
            return
        if self.naming and keys == "escape":
            self.naming = self.typed = None
            self._note("left the name as it was")
            return
        if self.naming and keys == "cmd+a":
            self.typed = ""
            return
        self._name()
        d, sel = self.folder(), [n for n in self.names() if n in self.picked]
        go = {"shift+cmd+d": ["Desktop"], "shift+cmd+o": ["Documents"], "alt+cmd+l": ["Downloads"],
              "shift+cmd+i": ["iCloud Drive"], "shift+cmd+h": []}
        if keys == "cmd+a":
            self.picked = set(self.names())
            self._note(f"selected all {len(self.picked)}")
        elif keys == "alt+cmd+a":
            self.picked = set()
            self._note("selected nothing")
        elif keys == "ctrl+cmd+n" and sel:
            self._keep()
            new = self._free("New Folder With Items")
            d[new] = {n: d.pop(n) for n in sel}
            for n in sel:
                self._carry([*self.at, n], [*self.at, new, n])
            self.picked, self.naming, self.typed = {new}, None if self.shy else new, None
            self._note(f"made a new folder with {len(sel)}")
        elif keys == "shift+cmd+n":
            self._keep()
            new = self._free("untitled folder")
            d[new] = {}
            self.picked, self.naming, self.typed = {new}, new, None
            self._note("made a new folder")
        elif keys == "cmd+c" and sel:
            self.held = (list(self.at), sel)
            self._note(f"copied {len(sel)}")
        elif keys in ("cmd+v", "alt+cmd+v") and self.held:
            (at, names), here = self.held, list(self.at)
            self.at = at  # (from where they are to here)
            self._move(names, here, copies=keys == "cmd+v")
            self.at, self.picked = here, set(names) & set(self.folder(here))
        elif keys == "cmd+delete" and sel:
            self._keep()
            for n in sel:
                d.pop(n)
            self.trash += sel
            self.picked = set()
            self._note(f"put {len(sel)} in the Trash")
        elif keys == "cmd+z" and self.kept:
            self.home, self.at, self.trash, self.ids = self.kept.pop()
            self.picked = set()
            self._note("undid it")
        elif (keys in ("return", "enter") or last == "Rename") and len(sel) == 1:
            self.naming, self.typed = sel[0], None
            self._note(f"renames {sel[0]}")
        elif keys in ("cmd+down", "cmd+o") and sel:
            self._open(sel[0])
        elif keys == "cmd+up" and len(self.at) > 1:
            self._go(self.at[:-1])
        elif keys == "cmd+[" and self.been:
            self._go(self.been.pop(), back=False)
        elif keys in go:
            self._go(go[keys])
        elif keys in ("cmd+1", "cmd+2", "cmd+3", "cmd+4"):
            self.view = ("icons", "list", "columns", "gallery")[int(keys[-1]) - 1]
            self.top = 0
            self._note(f"view as {self.view}")
        elif keys == "left" and self.window and self.view == "columns":
            if not self.picked and len(self.at) > 1:  # the folder itself is what is picked now
                self.at, self.picked = self.at[:-1], {self.at[-1]}
            else:
                self.picked = set()
            self._note(f"back to {self.name()}")
        elif keys == "cmd+n":
            self._go(["Recents"])
        elif keys == "cmd+w":
            self.window = False
            self._note("closed the window")
        elif last == "Compress" and sel:
            new = self._free("Archive.zip" if len(sel) > 1 else f"{sel[0]}.zip")
            d[new] = None
            self.picked = {new}
            self._note(f"compressed {len(sel)} into {new}")
        elif keys == "cmd+d" and sel:
            self._copy(sel)
        elif keys in ("down", "up") and self.names():
            at = self.names().index(sel[0]) if sel else -1
            self.picked = {self.names()[max(0, min(len(self.names()) - 1, at + (1 if keys == "down" else -1)))]}
            self._note(f"pressed {keys}")
        else:
            self._note(f"pressed {path or keys}")

    def _copy(self, names: list[str]) -> None:
        self._keep()
        d = self.folder()
        for n in names:
            stem, dot, ext = n.rpartition(".")
            d[f"{stem} copy.{ext}" if dot else f"{n} copy"] = copy.deepcopy(d[n])
        self._note(f"made copies of {len(names)}")

    def _free(self, name: str) -> str:
        """That name, or with a number if it is taken."""
        n, new = 2, name
        while new in self.folder():
            stem, dot, ext = name.rpartition(".")
            new, n = (f"{stem} {n}.{ext}" if dot else f"{name} {n}"), n + 1
        return new

    def open_app(self, name: str) -> str:
        self._name()
        self.app, self.title = name, ""
        self._note(f"opened the app {name}")
        return f"{name} is open and in front."

    def open_folder(self, name: str) -> str:
        if name not in self.home:
            return f"failed: there is no {name} folder"
        self._go([name])
        return f"Opened {name} in Finder."

    def open_url(self, url: str, browser: str | None = None) -> str:
        self.app, self.title = browser or "Safari", url
        return self._note(f"opened {url}")

    def system_key(self, name: str, times: int = 1) -> str:
        return self._note(f"pressed {name}")

    def sound(self, kind: str) -> bool:
        self.sounds.append(kind)
        return True

    def wait_sounds(self, timeout: float = 2.0) -> None:
        pass

    def say(self, text: str, secs: float = 6.0) -> None:
        self.said.append(text)

    # ------------------------------------------------------------ the picture

    def html(self) -> str:
        """The screen now."""
        esc = screens.html.escape

        def at(x0, y0, x1, y1, inner: str, css: str = "") -> str:
            return (f'<div style="position:absolute;left:{x0}px;top:{y0}px;width:{x1 - x0}px;'
                    f'height:{y1 - y0}px;white-space:nowrap;{css}">{inner}</div>')
        out = [at(0, 0, W, 25, "", "background:rgba(240,240,244,.86)"),
               at(W - 190, 0, W - 10, 25, "Tue 22 Dec&nbsp; 10:41", "line-height:25px;text-align:right")]
        if self.app == "Finder" and self.window:
            l, t, r, b = WIN
            out.append(f'<div class="win" style="left:{l}px;top:{t}px;width:{r - l}px;height:{b - t}px"></div>')
            out.append(at(l, t, SIDE, b, "", "background:#ececf0;border-right:1px solid #dcdcdf;border-radius:11px 0 0 11px"))
            out.append(at(SIDE, t, r, t + 52, "", "background:#f6f6f8;border-bottom:1px solid #dcdcdf;border-radius:0 11px 0 0"))
            out.append(at(460, t + 16, 900, t + 38, esc(self.name(self.inner())), "font-weight:700;font-size:15px"))
        if self.app == "Finder":
            out.append(self._files(esc))
        elif self.title:
            out.append(f'<div class="win" style="left:240px;top:70px;width:900px;height:640px"><div class="bar">'
                       f'{screens.LIGHTS}<span class="title">{esc(self.title)}</span></div></div>')
        for role, label, x0, y0, x1, y1, icon in self.parts():
            if role == "menu":
                out.append(at(x0, y0, x1, y1, esc(label), "line-height:25px;text-align:center"
                              + (";font-weight:700" if label == self.app else "")))
            elif role == "item":
                on = "background:#d8d8de;" if self.at == [label] else ""
                out.append(at(x0, y0, x1, y1, f'<span class="it" style="display:flex;gap:8px;padding:5px 8px">'
                              f'{screens.svg(icon)}{label}</span>', on + "border-radius:6px"))
            elif icon:
                out.append(at(x0, y0, x1, y1, f'<span class="btn">{screens.svg(icon)}</span>'))
            else:
                color = {"close window": "#ff5f57", "minimize window": "#febc2e"}.get(label, "#28c840")
                out.append(at(x0, y0, x1, y1, "", f"border-radius:50%;background:{color}"))
        return screens.page('<style>.it svg{width:16px;height:16px;stroke:#2f7cf6;fill:none;stroke-width:1.7}</style>'
                            + "".join(out))

    def _files(self, esc) -> str:
        inside = self.folder(["Desktop"] if not self.window else self.at)
        l, t, r, b = LIST if self.window else (0, 25, W, H)
        out = []
        columns = self.window and self.view == "columns"
        inner = self.inner()
        all_of_them = [(inside, self.place(n), name, name in self.picked) for n, name in enumerate(self.names())]
        if inner:
            all_of_them += [(self.folder(inner), self.place(n, True), name, False)
                            for n, name in enumerate(self.names(inner))]
        for n, (inside, (x0, y0, x1, y1), name, on) in enumerate(all_of_them):
            if y1 < t or y0 > b:
                continue
            kind = "folder" if inside[name] is not None else ending(name)
            shown = esc(name)
            if self.naming == name:
                typed = self.typed if self.typed is not None else name
                shown = (f'<span style="background:#fff;color:#1d1d1f;outline:3px solid #a9cdfb">'
                         f'<span style="background:#b3d7ff">{esc(typed)}</span></span>')
            box = f"position:absolute;left:{x0 - l}px;top:{y0 - t}px;width:{x1 - x0}px;height:{y1 - y0}px;"
            if self.window and self.view == "list":
                date, size, what = self.facts(n, name, inside[name] is not None)
                bg = "#2f7cf6;color:#fff" if on else "#f4f4f6" if n % 2 else "#fff"
                grey = "" if on else "color:#6e6e73"
                out.append(f'<div style="{box}background:{bg};line-height:{ROW}px;white-space:nowrap">'
                           f'<span style="position:absolute;left:26px;top:3px">{screens.mini_icon(kind)}</span>'
                           f'<span style="position:absolute;left:50px">{shown}</span>'
                           f'<span style="position:absolute;left:420px;{grey}">{date}</span>'
                           f'<span style="position:absolute;left:560px;width:80px;text-align:right;{grey}">{size}</span>'
                           f'<span style="position:absolute;left:664px;{grey}">{what}</span></div>')
            elif columns:
                bg = "#2f7cf6;color:#fff" if on else "#fff"
                out.append(f'<div style="{box}background:{bg};line-height:{ROW}px;white-space:nowrap;'
                           'border-right:1px solid #dcdcdf;overflow:hidden">'
                           f'<span style="position:absolute;left:8px;top:3px">{screens.mini_icon(kind)}</span>'
                           f'<span style="position:absolute;left:30px">{shown}</span></div>')
            else:
                white = "" if self.window else "color:#fff;"
                mark = "background:#2f7cf6;color:#fff;border-radius:4px;" if on else ""
                out.append(f'<div style="{box}text-align:center;font-size:11.5px;line-height:1.15;{white}">'
                           f'<div style="transform:scale(.86);height:58px">{screens.file_icon(kind)}</div>'
                           f'<div style="{mark}word-break:break-word">{shown}</div></div>')
        head = ""
        if self.window and self.view == "list":
            css = "position:absolute;top:0;line-height:27px;font-size:12px;color:#6e6e73"
            head = (f'<div style="position:absolute;left:{l}px;top:{t - 28}px;width:{r - l}px;height:28px;border-bottom:1px solid #e3e3e6">'
                    f'<span style="{css};left:50px">Name</span><span style="{css};left:420px">Date Modified</span>'
                    f'<span style="{css};left:610px">Size</span><span style="{css};left:664px">Kind</span></div>')
        return head + (f'<div style="position:absolute;left:{l}px;top:{t}px;width:{r - l}px;height:{b - t}px;overflow:hidden">'
                       f'{"".join(out)}</div>')


_view = None


def _draw(page: str):
    """The page as a picture (CGImage), drawn by WebKit in a window outside the screen. On the main
    thread only."""
    global _view
    import AppKit
    import WebKit

    import render
    if _view is None:
        app = AppKit.NSApplication.sharedApplication()
        app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyProhibited)
        win = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            ((-30000, -30000), (W, H)), AppKit.NSWindowStyleMaskBorderless,
            AppKit.NSBackingStoreBuffered, False)
        v = WebKit.WKWebView.alloc().initWithFrame_configuration_(
            ((0, 0), (W, H)), WebKit.WKWebViewConfiguration.alloc().init())
        win.setContentView_(v)
        _view = (v, win)
    v = _view[0]
    v.loadHTMLString_baseURL_(page, None)
    render.wait(lambda: not v.isLoading())
    render.spin(0.08)
    res: dict = {}
    v.takeSnapshotWithConfiguration_completionHandler_(
        WebKit.WKSnapshotConfiguration.alloc().init(), lambda img, e: res.update(img=img, err=e))
    render.wait(lambda: "img" in res)
    if not res.get("img"):
        raise RuntimeError(f"no picture: {res.get('err')}")
    rep = AppKit.NSBitmapImageRep.imageRepWithData_(res["img"].TIFFRepresentation())
    return rep.CGImage()


if __name__ == "__main__":  # a look at it: finder_world.py out.png [icons|columns|desktop]
    import AppKit
    f = Finder(draw=True, view=next((v for v in ("icons", "columns") if v in sys.argv), "list"),
               window="desktop" not in sys.argv)
    f.picked = {"Projects"} if f.view == "columns" else {"beach.jpg", "notes.txt"}
    shot = f.screenshot()
    rep = AppKit.NSBitmapImageRep.alloc().initWithCGImage_(shot.full)
    rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {}).writeToFile_atomically_(sys.argv[1], True)
    print(json.dumps({"size": [shot.width, shot.height], "elements": len(f.ui_elements()),
                      "text": [t.text for t in f.read_text(shot.full)][:30]}, ensure_ascii=False))
