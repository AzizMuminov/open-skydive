"""One command for many files (agent.Brain.select_files): which files it picks out, the clicks,
the scrolling, and putting them into a folder that is there, in the sidebar, or new.

It works on a made-up Finder (finder_world.py): no file of yours is read or changed.

    .venv/bin/python tests/check_files.py            # made-up answers: no network
    .venv/bin/python tests/check_files.py --jev      # whole commands with the real decision model
    .venv/bin/python tests/check_files.py --jev trash icons     # only those with these words
"""
import contextlib
import io
import os
import sys
import tempfile
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("SKYDIVE_RECIPES", tempfile.mkdtemp(prefix="files-"))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import agent  # noqa: E402
import decide  # noqa: E402
import mac_actions as mac  # noqa: E402
from finder_world import HOME, MESS, Finder, ending  # noqa: E402

SHOTS = {n for n in MESS if n.startswith("Screenshot")}
PDFS = {n for n in MESS if ending(n) == "pdf"}
BILLS = {"Invoice March.pdf", "Invoice April.pdf"}
PHOTOS = {"IMG_2041.HEIC", "IMG_2042.HEIC", "beach.jpg", "birthday cake.jpg"}
SETUPS = {"Zoom installer.dmg", "setup.dmg"}
CVS = {"cv final v3.docx", "cv final FINAL.docx"}
LOOSE = {n for n, d in MESS.items() if d is None}
SONGS = {f"song {n:02}.mp3" for n in range(1, 13)}
LONG = {"Desktop": {**dict.fromkeys([*SONGS, *(f"letter {n:02}.pdf" for n in range(1, 31)),
                                     *(f"photo {n:02}.jpg" for n in range(1, 31))]),
                    "A folder for later": {}, "Music": {}, "zz last folder": {}},
        "Documents": {}, "Downloads": {}, "Applications": {}, "iCloud Drive": {}, "Recents": {}}


class Log:
    dir = None

    def save(self, *a, **k) -> None:
        pass


class Model:
    """Plays the decision model for files_meant: `are` says which files the words describe (it is
    in doubt about those in `maybe`, and as good as sure of those in `nearly`)."""
    last_ms, sees, boxes, parallel = 1.0, True, True, True

    def __init__(self, are, into: str = "none", name: str = "none", scope: str = "some",
                 kinds: str = "files", maybe=(), nearly=()):
        self.are, self.maybe, self.nearly, self.asked = are, maybe, nearly, []
        self.says = {"into": into, "name": name, "scope": scope, "kinds": kinds, "how": {
            "none": "none", agent.A_NEW_FOLDER: "called"}.get(into, "name")}

    def clone(self):
        return self

    def close(self) -> None:
        pass

    def ask(self, state, questions, images=None) -> dict:
        self.asked.append((state, questions))
        out = {}
        for k, q in questions.items():
            if q["type"] == "choice":
                v = self.says.get(k) or next(iter(q["criteria"]))
                assert v in q["criteria"], (k, v, list(q["criteria"]))
                out[k] = {"type": "choice", "choice": v, "confidence": 0.95, "probabilities": {v: 0.95}}
            else:
                name = q["instructions"].split("«")[2].split("»")[0]
                out[k] = {"type": "noul", "noul": 0.9 if name in self.are else 0.85 if
                          name in self.nearly else 0.55 if
                          name in self.maybe and k.startswith("named") else 0.1}
        return out


wrong: list[str] = []


def same(what: str, got, want) -> None:
    if got != want:
        wrong.append(f"{what}: {got!r}, not {want!r}")


def do(model: Model, f: Finder, said: str = "put them there", start=None) -> tuple[str, dict]:
    b = agent.Brain(model, Log(), env=f)
    marks: dict = {}
    with contextlib.redirect_stdout(io.StringIO()):
        return b.select_files(said, b.look(), marks, start), marks


def picks() -> None:
    f = Finder()
    result, marks = do(Model(PHOTOS), f)
    same("selected", f.picked, PHOTOS)
    same("a click, then Command-clicks", [d.split()[0] for d in f.did],
         ["clicked"] + ["command-clicked"] * 3)
    same("says which", marks["desc"], "select 4 files («beach.jpg», «birthday cake.jpg», "
                                      "«IMG_2041.HEIC», «IMG_2042.HEIC»)")
    f.did.clear()
    do(Model(PHOTOS), f)
    same("already selected: nothing to click", f.did, [])
    f = Finder()
    f.picked = {"notes.txt", "beach.jpg"}
    do(Model(PHOTOS), f)
    same("what was selected before isn't any more", f.picked, PHOTOS)
    result, _ = do(Model(set()), f)
    same("none", result, f"stopped: {agent.NOTHING}")
    f, m = Finder(), Model(PHOTOS, maybe=SHOTS)
    do(m, f, "select the photos")
    same("unsure of some: asked again", (f.picked, len(m.asked)), (PHOTOS, 2))
    f = Finder(view="icons")
    do(Model(SHOTS), f)
    same("as icons", f.picked, SHOTS)
    f = Finder(window=False)
    do(Model(SHOTS), f)
    same("on the desktop", f.picked, SHOTS)
    f = Finder()
    f.picked = set(BILLS)
    m = Model(set(), scope="selected")
    do(m, f)
    same("these", (f.picked, f.did), (BILLS, []))
    f.did.clear()
    m = Model(PHOTOS, scope="all")
    do(m, f)
    same("all the files, no folder", f.picked, LOOSE)
    same("all, then the two folders out of it", [d.split()[0] for d in f.did if "scroll" not in d],
         ["selected", "command-clicked", "command-clicked"])
    f = Finder()
    do(Model({"IMG_2041.HEIC"}, scope="one", nearly={"IMG_2042.HEIC"}), f)
    same("one, not the one named nearly the same too", f.picked, {"IMG_2041.HEIC"})
    m = Model({"Projects"}, scope="all", kinds="folders")
    do(m, f)
    same("all the folders", f.picked, {"Projects", "untitled folder"})
    m = Model(LOOSE | {"Projects"}, kinds="files and folders")
    do(m, f)
    same("files and folders", f.picked, LOOSE | {"Projects"})


def folders() -> None:
    f = Finder()
    result, marks = do(Model(SHOTS, agent.A_NEW_FOLDER, "Screenshots"), f,
                       "Put all the screenshots into a folder called Screenshots")
    same("into a new folder", set(f.folder().get("Screenshots") or ()), SHOTS)
    same("said", (marks["desc"].split(" (")[0], marks["desc"].rsplit(") ")[1], result),
         ("put 7 files", "into a new folder called «Screenshots»",
          "Put them into a new folder called Screenshots."))
    same("nothing else moved", set(f.folder()), set(MESS) - SHOTS | {"Screenshots"})
    f = Finder()
    do(Model(BILLS, "Projects"), f)
    same("into a folder in the list", set(f.folder(["Desktop", "Projects"])) & BILLS, BILLS)
    for view in ("list", "icons"):
        f = Finder(view=view)
        do(Model(PDFS, "Documents"), f)
        same(f"into one in the sidebar, {view}", set(f.home["Documents"]) & PDFS, PDFS)
    f = Finder()
    do(Model({"Projects", *BILLS}, "Projects", kinds="files and folders"), f)
    same("a folder doesn't go into itself", set(f.folder(["Desktop", "Projects"])),
         {"site", "app", *BILLS})
    f = Finder()
    do(Model({"beach.jpg"}, "Projects"), f)
    same("one file is dragged without a click", f.did, ["moved 1 to Projects"])
    f = Finder()
    f.picked = {"beach.jpg", "notes.txt"}
    do(Model({"beach.jpg"}, "Projects"), f)
    same("no other one that was selected goes with it", set(f.folder(["Desktop", "Projects"])),
         {"site", "app", "beach.jpg"})
    for what, words, on, moved in (
            ("'drag this into Projects': the one it starts on", set(), "notes.txt", {"notes.txt"}),
            ("'drag this invoice': the one of them it starts on", BILLS, "Invoice March.pdf",
             {"Invoice March.pdf"}),
            ("the words name others than the one it starts on", BILLS, "notes.txt", BILLS)):
        f = Finder()
        row = f.place(f.names().index(on))
        do(Model(words, "Projects"), f, start=(700 / 1440, (row[1] + row[3]) / 2 / 900))
        same(what, set(f.folder(["Desktop", "Projects"])) - {"site", "app"}, moved)
    f = Finder()
    do(Model(BILLS, agent.A_NEW_FOLDER, "projects"), f, "put them in a new folder called projects")
    same("a 'new' folder that is there already", (set(f.folder(["Desktop", "Projects"])) & BILLS,
                                                  "projects" in f.folder()), (BILLS, False))
    f = Finder()
    result, _ = do(Model({"Projects"}, "Projects", kinds="folders"), f, "rename Projects to Work")
    same("the folder to be renamed isn't where things go", (f.picked, result),
         ({"Projects"}, "Selected 1 file («Projects»)."))


def far() -> None:
    f = Finder(LONG)
    do(Model(SONGS), f)
    same("further down than the window shows", f.picked, SONGS)
    f = Finder(LONG)
    do(Model(SONGS, "Music"), f)
    same("into a folder further up", set(f.folder(["Desktop", "Music"])), SONGS)
    f = Finder(LONG)
    do(Model(SONGS, "A folder for later"), f)
    same("into one at the other end of the list", set(f.folder(["Desktop", "A folder for later"])), SONGS)
    same("and back in the folder", f.at, ["Desktop"])
    f = Finder(LONG)
    do(Model({"letter 02.pdf", "song 12.mp3"}, "zz last folder"), f)
    same("both ends", set(f.folder(["Desktop", "zz last folder"])), {"letter 02.pdf", "song 12.mp3"})
    f = Finder(LONG)
    do(Model(SONGS, "Documents"), f)
    same("from below into the sidebar", set(f.home["Documents"]), SONGS)
    f = Finder(LONG, view="icons")
    do(Model(SONGS, "Documents"), f)
    same("the same, as icons", set(f.home["Documents"]), SONGS)
    f = Finder({"Desktop": MESS, "Bilder": {}, "Filme": {}})
    do(Model(PHOTOS, "Pictures"), f)
    same("into Pictures, on a Mac in German", set(f.home["Bilder"]), PHOTOS)
    for window in (True, False):
        for to in ("Pictures", "Movies") if window else ("Pictures", "Documents"):
            f = Finder(window=window)
            do(Model(PHOTOS, to), f)
            same(f"into the Mac's own {to}, {'in a window' if window else 'on the desktop'}",
                 set(f.home[to]) & PHOTOS, PHOTOS)
            same("and back", (f.at if f.window else "the desktop"), ["Desktop"] if window else "the desktop")
    f = Finder(LONG)
    result, _ = do(Model(SONGS, "Movies"), f)
    same("one that isn't there", (result, f.at), ("failed: there is no Movies folder", ["Desktop"]))
    many = {f"scan {n:03}.pdf": None for n in range(700)}
    f = Finder({**LONG, "Desktop": {**many, "notes.txt": None}})
    m = Model({"notes.txt", "scan 650.pdf"})
    do(m, f)
    same("700 files", (f.picked, len(m.asked)), ({"notes.txt", "scan 650.pdf"}, 3))


def as_icons() -> None:
    """Finder has only the files near the view ready: the folder is scrolled through once."""
    everything = {n for n, d in LONG["Desktop"].items() if d is None}
    f = Finder(LONG, view="icons")
    result, _ = do(Model(everything), f)
    same("all the files of a long folder", (f.picked, result.split(" (")[0]),
         (everything, f"Selected {len(everything)} files"))
    same("with Command-A, and the folders out of it", [d.split()[0] for d in f.did if "scroll" not in d],
         ["selected"] + ["command-clicked"] * 3)
    f = Finder(LONG, view="icons")
    do(Model(SONGS, agent.A_NEW_FOLDER, "Songs"), f, "put the songs into a folder called Songs")
    same("those far down, into a new folder", set(f.folder().get("Songs") or ()), SONGS)
    for view in ("icons", "gallery"):
        some = {"letter 02.pdf", "photo 07.jpg", "song 12.mp3"}
        for top in (0, 300, 9999):
            f, m = Finder(LONG, view=view), Model(some, agent.A_NEW_FOLDER, "Mix")
            f.top = min(top, f.reach())
            do(m, f, "put them into a folder called Mix")
            same(f"all over the folder, {view}, from {top}", (
                set(f.folder().get("Mix") or ()), len(m.asked[0][0]["files_on_screen"])),
                (some, len(LONG["Desktop"])))
    f = Finder(LONG, view="icons")
    x, y = f.spot(f.names().index("letter 05.pdf"))
    do(Model(set(), "Documents"), f, "drag this into Documents", start=(x / 1440, y / 900))
    same("the one it starts on, before it is scrolled through", set(f.home["Documents"]), {"letter 05.pdf"})
    slow, agent.LOOK_THROUGH_S = agent.LOOK_THROUGH_S, 0.0
    _, marks = do(Model({"letter 02.pdf"}), Finder(LONG, view="icons"))
    agent.LOOK_THROUGH_S = slow
    same("too many to look at in time", marks["desc"].split(") ")[-1].split()[:2], ["of", "the"])
    f = Finder(LONG, view="icons")
    real = f.menu_items

    def one_more(*a, **k):
        f.picked.add("photo 01.jpg")
        return real(*a, **k)
    f.menu_items = one_more
    result, _ = do(Model(SONGS, agent.A_NEW_FOLDER, "Songs"), f, "put them into a folder called Songs")
    same("Finder has another number of them selected", (result, "Songs" in f.folder()),
         ("failed: 13 files are selected, not 12", False))


def one_with_a_number() -> None:
    """With one file selected, its name stands in the menu command, and there can be a number in it."""
    f = Finder(view="icons")
    result, _ = do(Model({"Budget 2026.xlsx"}, agent.A_NEW_FOLDER, "Spreadsheets"), f, "put the spreadsheet into a folder called Spreadsheets")
    same("a number in the name isn't how many are selected", (result.startswith("failed"), "Spreadsheets" in f.folder(),
         "Budget 2026.xlsx" in f.folder()), (False, True, False))


def as_columns() -> None:
    """A new folder, or one that is clicked, shows what is in it in one more column."""
    f = Finder(view="columns")
    result, _ = do(Model(CVS, agent.A_NEW_FOLDER, "Work"), f, "put the Word documents into a folder called Work")
    same("into a new folder", (set(f.folder(["Desktop", "Work"])), result),
         (CVS, "Put them into a new folder called Work."))
    same("and back in the folder they were in", (f.at, f.app_context()["window_title"]), (["Desktop"], "Desktop"))
    do(Model(BILLS, agent.A_NEW_FOLDER, "Bills"), f, "and the invoices into one called Bills")
    same("the next one too", (set(f.folder(["Desktop", "Bills"])), f.at), (BILLS, ["Desktop"]))
    do(Model(PDFS - BILLS, "Bills"), f, "put the other PDFs in there")
    same("into a folder in the same column", set(f.folder(["Desktop", "Bills"])), PDFS)
    same("still in it", f.at, ["Desktop"])
    f = Finder(view="columns")
    do(Model(PHOTOS), f)
    same("they move when the first one is clicked", (f.picked, len(f.did)), (PHOTOS, 4))
    f = Finder(view="columns")
    f.picked = {"Projects"}
    do(Model({"site"}, scope="one", kinds="folders"), f)
    same("what is in the folder that is picked", (f.at, f.picked), (["Desktop", "Projects"], {"site"}))
    f = Finder(view="columns")
    f.picked = {"Projects"}
    do(Model({"notes.txt", "todo old.txt"}, agent.A_NEW_FOLDER, "Texts"), f, "put them into one called Texts")
    same("and what is in the column before it", (f.at, set(f.folder().get("Texts") or ())),
         (["Desktop"], {"notes.txt", "todo old.txt"}))
    for view in ("columns", "list"):
        f = Finder(view=view)
        f.shy = True  # as Finder's did once: the name field closed by itself
        result, _ = do(Model(CVS, agent.A_NEW_FOLDER, "Work"), f, "put the Word documents into a folder called Work")
        same(f"the new folder's name field closed by itself, {view}", (set(f.folder().get("Work") or ()), result),
             (CVS, "Put them into a new folder called Work."))
    f = Finder(view="columns")
    result, _ = do(Model({"Projects"}, scope="one", kinds="folders"), f)
    same("one folder", (f.picked, result), ({"Projects"}, "Selected 1 file («Projects»)."))


class Part(dict):
    """A part of a window, as Accessibility tells it."""
    __hash__ = object.__hash__


def part(role: str, box: tuple | None = None, *kids, **more) -> Part:
    return Part(AXRole=role, AXPosition=box, AXSize=box, AXChildren=list(kids), **more)


def told(window: Part, whole: bool = True) -> mac.Files | None:
    """mac_actions.finder_files on that window."""
    old = {k: getattr(mac, k) for k in ("AX", "_attrs", "_get", "_points", "_display", "_usable",
                                       "frontmost_app", "front_pid")}
    app = Part(AXFocusedWindow=window)
    mac.AX = types.SimpleNamespace(
        AXUIElementCreateApplication=lambda pid: app,
        AXUIElementGetAttributeValueCount=lambda el, name, _: (0, el.get("all") or len(el.get(name) or ())))
    mac._attrs = lambda el, names: [el.get(n) for n in names]
    mac._get = lambda el, name: el.get(name)
    mac._points = lambda pos, size: pos
    mac._display = lambda: (0, 0, 1000, 1000)
    mac._usable = lambda: (0, 33, 1000, 950)
    mac.frontmost_app, mac.front_pid = lambda: "Finder", lambda: 1
    try:
        return mac.finder_files(whole)
    finally:
        for k, v in old.items():
            setattr(mac, k, v)


def real() -> None:
    """What the real one tells (macOS 26), and what has to be read from it."""
    def file(n: int, box: tuple, chosen: bool = False) -> Part:
        return part("AXImage", box, AXFilename=f"file {n}", AXURL=f"file:///.file/id=1.{n}", AXSelected=chosen)

    def row(n: int, y: int) -> Part:
        return part("AXRow", (200, y, 1000, y + 20), part("AXCell", (200, y, 600, y + 20), file(n, (240, y, 400, y + 20))))
    up = part("AXRow", (200, 95, 1000, 115), part("AXCell", (200, 95, 600, 115), part("AXStaticText", (240, 95, 300, 115))))
    rows = [up, *(row(n, 115 + 20 * n) for n in range(60))]
    header = part("AXGroup", (200, 85, 1000, 85), part("AXButton", (200, 85, 600, 113)), part("AXButton", (600, 85, 1000, 113)))
    window = part("AXWindow", (0, 33, 1000, 950), part("AXScrollArea", (200, 85, 1000, 900), part(
        "AXOutline", (200, 85, 1000, 1400), AXHeader=header, AXRows=rows, AXVisibleRows=rows[:40], AXSelectedRows=[])))
    f = told(window)
    same("a list: the row that goes up isn't a file", (len(f.files), f.whole), (60, True))
    for r in rows:  # scrolled: the first rows are under the header
        r["AXPosition"] = tuple(v - 40 * (i % 2) for i, v in enumerate(r["AXPosition"]))
    f = told(window)
    same("one under the header can't be clicked", [x.name for x in f.files if not x.shown][:3],
         ["file 0", "file 1", "file 41"])
    icons = [file(n, (200 + 100 * (n % 8), 90 + 100 * (n // 8), 260 + 100 * (n % 8), 150 + 100 * (n // 8)), n > 1)
             for n in range(146)]
    around = part("AXGroup", (200, 85, 1000, 2000))
    window = part("AXWindow", (0, 33, 1000, 950), part("AXScrollArea", (200, 85, 1000, 900), part("AXList", (200, 85, 1000, 2000), part(
        "AXList", (200, 85, 1000, 2000), around, *icons[:88], around, all=148))))
    f = told(window)
    same("icons: those near the view, and how many more", (len(f.files), f.more, f.whole), (88, 58, False))
    for n, i in enumerate(icons):  # scrolled down by five rows
        i["AXPosition"] = (200 + 100 * (n % 8), 100 * (n // 8) - 410, 260 + 100 * (n % 8), 100 * (n // 8) - 350)
    kids = window["AXChildren"][0]["AXChildren"][0]["AXChildren"][0]
    kids["AXChildren"] = [around, *icons[40:120], around]
    f = f.moved(told(window, whole=False))
    same("scrolled on: with the next ones", (len(f.files), f.more, f.picked, [round(x.spot[1], 3) for x in (
        f.files[0], f.files[100])]), (120, 26, 118, [-0.38, 0.82]))

    def column(left: int, ns: range) -> Part:
        return part("AXScrollArea", (left, 85, left + 200, 900), part("AXList", (left, 85, left + 200, 900), *(
            part("AXGroup", (left, 90 + 20 * k, left + 200, 110 + 20 * k), file(n, (left, 90 + 20 * k, left + 90, 110 + 20 * k), n == 21))
            for k, n in enumerate(ns))))
    window = part("AXWindow", (0, 33, 1000, 950), part("AXBrowser", (0, 85, 1000, 900), part("AXScrollArea", (200, 85, 1000, 900), *(
        column(left, ns) for left, ns in ((-200, range(5)), (400, range(10, 15)), (600, range(20, 25)), (800, range(30, 33)))))))
    f = told(window)
    same("columns: the last one", ([x.name for x in f.files], f.picked, f.whole, f.columns),
         (["file 30", "file 31", "file 32"], 0, False, True))
    same("and the one before it", (len(f.before.files), f.before.picked, f.before.before), (5, 1, None))
    same("a folder of the Mac's own, in German", "Bilder" in mac.own_folder("Pictures"), True)


def looked_for() -> None:
    """A scroll that only looks for a file is the files step's job; one that was asked for isn't."""
    def first(front: float, action: dict) -> str:
        a = {"action": {"type": "choice", "probabilities": action},
             "get_to": {"type": "choice", "probabilities": {
                 agent.IN_FRONT: front, "click_item_then_key": 1 - front}}}
        probs = agent.action_probs(a, {})
        return max(probs, key=probs.get)
    scrolls = {"scroll": 0.6, "click": 0.2, agent.SELECT_FILES: 0.01}
    same("rename a file further down", first(0.2, scrolls), agent.SELECT_FILES)
    same("scroll down", first(0.95, scrolls), "scroll")
    same("in another app", first(0.2, {"scroll": 0.6, "click": 0.2}), "scroll")


def odd() -> None:
    f = Finder()
    b = agent.Brain(Model(SHOTS), Log(), env=f)
    clicks, real = [], f.click

    def click(*a, **k):
        clicks.append(a)
        if len(clicks) == 3:
            b._stop.set()
        return real(*a, **k)
    f.click = click
    with contextlib.redirect_stdout(io.StringIO()):
        result = b.select_files("select the screenshots", b.look(), {})
    same("stop between two clicks", (result.split(":")[0], len(clicks)), ("stopped", 3))
    f = Finder()
    b, real, n = agent.Brain(Model(BILLS, "Projects"), Log(), env=f), f.click, []

    def last(*a, **k):
        n.append(1)
        if len(n) == len(BILLS):
            b._stop.set()
        return real(*a, **k)
    f.click = last
    with contextlib.redirect_stdout(io.StringIO()):
        result = b.select_files("put them there", b.look(), {})
    same("stop at the last click: they stay where they are", (result, any("dragged" in d or "moved" in d for d in f.did)), (agent.SAID_STOP, False))

    f = Finder()
    lost, real2 = ["Invoice April.pdf"], f.click

    def misses(shot, fx, fy, **k):  # one click doesn't take
        name = f.under(fx * 1440, fy * 900)
        if name in lost:
            lost.remove(name)
            return ""
        return real2(shot, fx, fy, **k)
    f.click = misses
    do(Model(PDFS), f)
    same("a click that didn't take is made again", f.picked, PDFS)

    f = Finder()
    f.drag = lambda *a, **k: ""
    slow, agent.MOVED_S = agent.MOVED_S, 0.3
    result, _ = do(Model(BILLS, "Projects"), f)
    agent.MOVED_S = slow
    same("a drag that did nothing", result.split(":")[0], "failed")


# ---------------------------------------------------------------- with the real decision model
# (words said, how Finder starts, what has to be true at the end; "yes": it has to ask first, None:
# it may)

def moved(names: set, to: str, at: str = "Desktop"):
    """These files are in that folder, and nothing else has gone from where they were."""
    def check(f: Finder) -> bool:
        there = f.folder(to.split("/"))
        was = HOME[at] if at in HOME else {}
        new = {to.split("/")[1]} if to.startswith(at + "/") and to.split("/")[1] not in was else set()
        return (names <= set(there) and set(f.home[at]) == set(was) - names | new
                and set(there) - names <= set(HOME.get(to) or was.get(to.split("/")[-1]) or ()))
    return check


def chosen(names: set):
    return lambda f: f.picked == names and not f.kept


CASES = [
    ("Put all the screenshots into a folder called Screenshots", {}, moved(SHOTS, "Desktop/Screenshots")),
    ("Put all the screenshots into a folder called Screenshots", {"view": "icons"}, moved(SHOTS, "Desktop/Screenshots")),
    ("put all the screenshots in a folder called Screenshots", {"window": False}, moved(SHOTS, "Desktop/Screenshots")),
    ("Move all the PDFs to Documents", {}, moved(PDFS, "Documents")),
    ("Drag the invoices into Projects", {}, moved(BILLS, "Desktop/Projects")),
    ("Drag the invoices into the Projects folder", {"view": "icons"}, moved(BILLS, "Desktop/Projects")),
    ("Put both CVs into a new folder called CVs", {}, moved(CVS, "Desktop/CVs")),
    ("Put all the photos and the screenshots into a folder called Pictures", {}, moved(PHOTOS | SHOTS, "Desktop/Pictures")),
    ("Put everything except the folders into a folder called Old stuff", {}, moved(LOOSE, "Desktop/Old stuff")),
    ("Move the installers to Downloads", {}, moved(SETUPS, "Downloads")),
    ("Select all the photos", {}, chosen(PHOTOS)),
    ("select the two installers", {}, chosen(SETUPS)),
    ("Select everything", {}, chosen(set(MESS))),
    ("Compress the invoices", {}, lambda f: "Archive.zip" in f.folder() and any("compressed 2" in d for d in f.did)),
    ("Duplicate all the text files", {}, lambda f: {"notes copy.txt", "todo old copy.txt", "Untitled copy.txt"} <= set(f.folder())
     and len(f.folder()) == len(MESS) + 3),
    ("Put the installers in the Trash", {"yes": None}, lambda f: set(f.trash) == SETUPS),
    ("Drag all the photos to Documents", {}, moved(PHOTOS, "Documents")),
    ("Move the CVs into the Projects folder", {}, moved(CVS, "Desktop/Projects")),
    ("Move all the PDFs to Documents", {"window": False}, moved(PDFS, "Documents")),
    ("Put the photos into my Pictures folder", {}, moved(PHOTOS, "Pictures")),
    ("Put all the photos into a folder called Pictures", {}, moved(PHOTOS, "Desktop/Pictures")),
    ("Delete all the screenshots", {"yes": None}, lambda f: set(f.trash) == SHOTS),
    ("Put these into a folder called Trip", {"picked": {"boarding pass.pdf", "Receipt train tickets.pdf"}},
     moved({"boarding pass.pdf", "Receipt train tickets.pdf"}, "Desktop/Trip")),
    ("Put the invoices into Documents", {"at": ("Downloads",)}, moved({"Invoice 881.pdf", "Invoice 902.pdf"}, "Documents", "Downloads")),
    ("Put the song and the podcast into a folder called Audio", {"at": ("Downloads",)},
     moved({"holiday song.mp3", "podcast 12.mp3"}, "Downloads/Audio", "Downloads")),
    ("Move all the songs into the Music folder", {"home": LONG}, lambda f: set(f.folder(["Desktop", "Music"])) == SONGS),
    ("Move all the songs into the Music folder", {"home": LONG, "view": "icons"},
     lambda f: set(f.folder(["Desktop", "Music"])) == SONGS),
    ("Put the Word documents into a folder called Work", {"view": "columns"}, moved(CVS, "Desktop/Work")),
    ("Drag the invoices into Projects", {"view": "columns"}, moved(BILLS, "Desktop/Projects")),
    ("Put the text files into a new folder called Texts", {"view": "columns", "picked": {"Projects"}},
     moved({"notes.txt", "todo old.txt", "Untitled.txt"}, "Desktop/Texts")),
    # things that aren't for several files stay as they are
    ("Open the Projects folder", {}, lambda f: f.at == ["Desktop", "Projects"] and not f.kept),
    ("Open Downloads", {}, lambda f: f.at == ["Downloads"]),
    ("Select beach.jpg", {}, chosen({"beach.jpg"})),
    ("Rename beach to sunset", {}, lambda f: f._name() or ("sunset.jpg" in f.folder() and "beach.jpg" not in f.folder())),
    ("Move the budget to Documents", {}, moved({"Budget 2026.xlsx"}, "Documents")),
    ("Make a new folder called Work", {}, lambda f: set(f.folder()) == set(MESS) | {"Work"}),
    ("Duplicate the budget", {}, lambda f: "Budget 2026 copy.xlsx" in f.folder() and len(f.folder()) == len(MESS) + 1),
    ("Put archive.zip in the Trash", {"yes": None}, lambda f: f.trash == ["archive.zip"]),
    ("Drag beach.jpg into Projects", {}, moved({"beach.jpg"}, "Desktop/Projects")),
    ("Move the boarding pass to Documents", {"view": "icons"}, moved({"boarding pass.pdf"}, "Documents")),
    ("Show the files as icons", {}, lambda f: f.view == "icons"),
    ("Rename notes.txt to Ideas", {"view": "columns"},
     lambda f: f._name() or ("Ideas.txt" in f.folder(["Desktop"]) and "notes.txt" not in f.folder(["Desktop"]))),
    ("Rename the Projects folder to Work", {"view": "columns"}, lambda f: f._name() or "Work" in f.folder(["Desktop"])),
]


def for_real(words: list[str]) -> None:
    good, took, asks = 0, [], []
    todo = [c for c in CASES if not words or any(w.lower() in (c[0] + str(c[1])).lower() for w in words)]
    for said, start, check in todo:
        start = dict(start)
        yes, picked = start.pop("yes", False), start.pop("picked", set())
        f = Finder(draw=True, **start)
        f.picked = set(picked)
        jev = decide.Jev(decide.api_key())
        real = jev.ask
        n = []

        def ask(state, questions, images=None):
            n.append(len(questions))
            return real(state, questions, images)
        jev.ask = ask
        b = agent.Brain(jev, Log(), env=f)
        out, t = io.StringIO(), time.time()
        asked = False
        try:
            with contextlib.redirect_stdout(out):
                b.run(said)
                if b.pending:
                    asked = True
                    f.did.append("(asked for a yes)")
                    if yes is not False:
                        p, b.pending = b.pending, None
                        b.confirmed(p, b.look(), {})
            ok = check(f) and (yes is None or asked == yes)
        except (Exception, SystemExit) as e:  # noqa: BLE001
            ok = False
            out.write(f"\n{type(e).__name__}: {e}")
        good += ok
        took.append(time.time() - t)
        asks.append(len(n))
        how = {k: v for k, v in start.items() if k != "home"}
        print(f"  {'ok  ' if ok else 'NO  '} {said}  {how or ''} {took[-1]:.1f} s, {len(n)} requests, {len(f.did)} actions")
        if not ok or "-v" in sys.argv:
            print("       " + "; ".join(f.did))
            print("       " + "\n       ".join(x for x in out.getvalue().splitlines() if x.strip()))
        jev.close()
    print(f"{good} of {len(todo)} commands right; {sum(took) / len(todo):.1f} s and {sum(asks) / len(todo):.1f} requests each")
    raise SystemExit(good < len(todo))


if __name__ == "__main__":
    if "--jev" in sys.argv:
        for_real([a for a in sys.argv[1:] if not a.startswith("-")])
    for check in (picks, folders, far, as_icons, one_with_a_number, as_columns, real, looked_for, odd):
        before = len(wrong)
        check()
        print(f"  {'ok  ' if len(wrong) == before else 'NO  '} {check.__name__}")
    for w in wrong:
        print("  " + w)
    print("Many files at once: picked out, clicked, and put where they belong." if not wrong else
          f"{len(wrong)} wrong.")
    raise SystemExit(bool(wrong))
