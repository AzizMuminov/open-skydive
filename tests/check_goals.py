"""Goals (goals.py, and what agent.Brain does with them): telling a goal from a command, working on
it job by job, asking the user, waiting for a yes, stopping, checking that it is reached, and
keeping how it was reached as a recipe.

Made-up answers play the decision model and the language model, and what each job would do is only
written down: no network, no screen, nothing happens on your Mac.

    .venv/bin/python tests/check_goals.py
    .venv/bin/python tests/check_goals.py --jev [words]  # whole goals (those with these words) with
                                                         # the real models, on a made-up Finder
                                                         # (finder_world.py): half a minute and about
                                                         # a US cent each. "apart": only whether
                                                         # goals are told from commands
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from dataclasses import replace
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
FOLDER = tempfile.mkdtemp(prefix="goals-")
os.environ["SKYDIVE_RECIPES"] = FOLDER
os.environ["SKYDIVE_MEMORY"] = os.path.join(FOLDER, "memory")
sys.path[:0] = [os.path.dirname(HERE), HERE]
import agent  # noqa: E402
import goals  # noqa: E402
import recipes  # noqa: E402
import mac_actions  # noqa: E402
from mac_actions import Element, Shot, TextLine  # noqa: E402

TIDY = "my desktop is a mess, sort it out"
SHOTS, BILLS = ("put all the screenshots into a folder called Screenshots",
                "put all the invoices into a folder called Invoices")
WHEN = ["No screenshots are loose on the desktop", "There is a folder called Invoices"]
LONG = ("The glass museum is open from ten until six, on Fridays until nine in the evening, and a "
        "ticket costs 14 euros")


def pick(name: str, p: float = 0.95) -> dict:
    return {"type": "choice", "choice": name, "confidence": p, "probabilities": {name: p}}


class Log:
    def save(self, *a, **k) -> None:
        pass


class Model:
    """Plays the decision model. `says`: for words said, the answers that matter; anything else is
    a finished, plain command. `true`: whether a statement about the screen is."""
    last_ms, sees, boxes, parallel = 1.0, True, True, True

    def __init__(self, says: dict, true=lambda statement: True):
        self.says, self.true, self.asked = says, true, []
        self.unseen = lambda statement: False  # one screen can't show whether it is so

    def clone(self):
        return self

    def close(self) -> None:
        pass

    def ask(self, state, questions, images=None) -> dict:
        self.asked.append(questions)
        words = state.get("what_the_user_said") or state.get("what_was_said") or ""
        said, out = self.says.get(words, {}), {}
        for k, q in questions.items():
            v = said.get(k)
            if k == "holds" or k.startswith("true_"):
                v = 0.95 if self.true(q["instructions"].split(": ", 1)[1]) else 0.1
            if k.startswith("seen_"):
                v = "can't be seen" if self.unseen(q["instructions"]) else "true"
            if q["type"] == "noul":
                out[k] = {"type": "noul", "noul": v if v is not None else
                          {"finished": 0.95, "has_command": 0.9}.get(k, 0.05)}
            elif q["type"] == "choice":
                v = v or {"goal": "a small thing", "wants": recipes.ALL, "steps_needed": "4"}.get(k) or (
                    "none" if "none" in q["criteria"] else next(iter(q["criteria"])))
                v, sure = v if isinstance(v, tuple) else (v, None)
                assert v in q["criteria"], (words, k, v)
                out[k] = pick(v, sure) if sure else pick(v)
        return out


class Planner:
    """Plays the language model: its answers in order (an exception is raised)."""
    model, last_ms = "made up", 1.0

    def __init__(self, *turns):
        self.turns, self.told, self.may_wait = list(turns), [], []
        self.pictures = []  # how many each request had

    def next(self, told: list[dict], first: bool = True, knows_when: bool = False, may_wait: bool = True,
             stopped=lambda: False) -> goals.Turn:
        self.may_wait.append(may_wait)
        self.told.append("\n\n".join(p["text"] for p in told if p["type"] == "text"))
        self.pictures.append(sum(p["type"] == "image_url" for p in told))
        turn = self.turns.pop(0)
        turn = turn() if callable(turn) else turn
        if isinstance(turn, BaseException):
            raise turn
        turn.raw = turn.raw or json.dumps([j.command for j in turn.jobs])
        turn.use = {"cost": 0.0001}
        return turn


class Mac:
    """No Mac: what it would say on the screen, and what it would type."""

    def __init__(self):
        self.said, self.typed = [], []

    def installed_apps(self, limit=250) -> list:
        return ["Finder", "Notes"]

    running_apps = installed_apps

    def pointer(self, shot):
        return None

    def say(self, text: str, secs: float = 6.0) -> None:
        self.said.append(text)

    def sound(self, kind: str) -> bool:
        return True

    def type_text(self, text: str) -> str:
        self.typed.append(text)
        return f"Typed {text!r}."

    def region(self) -> str:
        return "United States, USD"


class Look(Shot):
    def crop(self, *a, **k) -> tuple:
        return "", 1280, 800


def job(command: str, last: str = "yes", true_when=(), then=(), **more) -> goals.Turn:
    """An answer of the language model with a job, and those in `then` after it."""
    return goals.Turn("next", [goals.Job(command, **more), *map(replace, then)], last=last,
                      true_when=list(true_when))


FIRST = {"last": "first", "true_when": WHEN}
DONE = dict(status="done", last="yes", say="Your desktop is tidy.", keep=[1, 2])


def brain(says: dict, *turns, works=lambda command: True, true=lambda s: True, off: bool = False):
    """The agent, on a made-up desktop. `works`: whether a command works; "yes?" when it would come
    to a step that needs a yes; or called with the agent, to have something happen then."""
    b = agent.Brain(Model(says, true), Log(), env=Mac(),
                    planner=None if off else Planner(*turns))
    b.did = []

    def look(fresh=False):
        return Look(None, "-", 1470, 956, (0, 0, 1470, 956), [], [
            Element("item", "invoice march.pdf", 0.3, 0.3, 0.5, 0.33)], app="Finder",
            context={"window_title": "Desktop"})

    def run(command, shot=None, first=None, **_):
        b.did.append(command)
        ok = works(command)
        if ok == "yes?":
            b.pending = agent.Pending(command, "move 9 files to the Trash", lambda: b.did.append(
                "(moved them)") or "Moved.", time.time(), [], None, "key", True, 1)
            b._remember(command, ["waiting for yes: move 9 files to the Trash"])
            return False
        b._remember(command, [f"did it ({command})" if ok else "stopped: I can't see that"])
        return ok
    b.look, b.run = look, run
    return b


def hear(b, *words: str) -> bool:
    return all([b.hear(w, b.look(), final=True) for w in words])


GOAL = {"goal": goals.GOAL}
wrong: list[str] = []


def same(what: str, got, want) -> None:
    if got != want:
        wrong.append(f"{what}: {got!r}, not {want!r}")


def has(what: str, text: str, *parts: str) -> None:
    for x in parts:
        if x not in text:
            wrong.append(f"{what}: no {x!r} in {text!r}")


def reached_then_known() -> None:
    b = brain({TIDY: GOAL}, job(SHOTS, **FIRST), job(BILLS), goals.Turn(**DONE))
    hear(b, TIDY)
    same("the jobs of a goal", b.did, [SHOTS, BILLS])
    same("it says what came out", b.mac.said[-1], "Your desktop is tidy. I'll know how next time.")
    same("then no goal is left", (b.goal, b.planner.turns), (None, []))
    told = b.planner.told
    has("the first message", told[0], f"The goal: «{TIDY}»", "Finder is in front, window «Desktop»",
        "invoice march.pdf (item)")
    has("the last message", told[2], f"The goal: «{TIDY}»", f"1. «{SHOTS}»: done", f"2. «{BILLS}»: done")
    same("the state as it is, no longer each time", len(told[2]) < len(told[0]) + 300, True)
    same("a picture of the screen now", b.planner.pictures, [1, 1, 1])
    r = b.book.recipes[0]
    same("kept as a recipe", (r.goal, r.steps, r.true_when), (TIDY, [SHOTS, BILLS], WHEN))

    again = {"tidy up my desktop please": {"recipe": TIDY, **GOAL}}
    b = brain(again)  # a new start: from its file, with no language model
    hear(b, *again)
    same("the next time without the language model", (b.did, b.planner.told), ([SHOTS, BILLS], []))
    same("counted as worked", b.book.recipes[0].worked, 1)

    b = brain(again, job("make a folder called Invoices and put the invoices in it", last="no", instead_of=2),
              goals.Turn(**DONE), works=lambda c: c != BILLS)
    b.jev.true = lambda s: "folder" not in s or len(b.did) > 2
    hear(b, *again)
    same("another way where the recipe fails", b.did[1:], [BILLS, "make a folder called Invoices and put the "
                                                           "invoices in it"])
    has("it hears what was known", b.planner.told[0], "reached before with these jobs", f"2. «{BILLS}»: got stuck")
    same("done that way from now on", b.book.recipes[0].steps, [SHOTS, b.did[-1]])


def another_day() -> None:
    """What can be different another time becomes a blank, and what must be open comes first."""
    said, there = "get my desktop ready for Atlas", "Open the Desktop folder"
    jobs = ["Make a folder called Atlas", "Put all the loose files into the Atlas folder"]
    b = brain({said: GOAL}, job(jobs[0], last="first", true_when=["There is a folder called Atlas"]),
              job(jobs[1]), goals.Turn(**{**DONE, "first": there, "details": ["desktop ready", "Atlas"]}))
    hear(b, said)
    r = b.book.recipes[0]
    x = "{" + next(iter(r.blanks)) + "}"
    same("a detail becomes a blank", (r.goal, r.steps, r.true_when), (
        said.replace("Atlas", x), [there, *(j.replace("Atlas", x) for j in jobs)],
        [f"There is a folder called {x}"]))
    title, again, short = r.title, "get my desktop ready for Vesta", "get my desktop ready"
    b = brain({again: {"recipe": title, "blank_0": "Vesta", **GOAL}})
    hear(b, again)
    same("another one goes in it", b.did, [there, *(j.replace("Atlas", "Vesta") for j in jobs)])
    b = brain({short: {"recipe": title, "blank_0": recipes.NOT_SAID, **GOAL}}, job(SHOTS, **FIRST),
              goals.Turn(**{**DONE, "keep": []}))
    hear(b, short)
    same("without one the language model finds a way", (b.did, len(b.planner.told)), ([SHOTS], 2))
    for r in list(b.book.recipes):
        b.book.forget(r)
    b = brain({TIDY: GOAL}, job(there + " in a window", **FIRST), job(SHOTS),
              goals.Turn(**{**DONE, "first": there + "."}))
    hear(b, TIDY)
    same("what must be open comes once", b.book.recipes[0].steps, [there + " in a window", SHOTS])
    b.book.forget(b.book.recipes[0])
    said = "this folder is a mess, sort it out"
    b = brain({said: GOAL}, job(there, last="first", true_when=["The Desktop window shows only folders"]),
              job("put all the screenshots in the Desktop window into a folder called Screenshots"),
              job("Go back to the folder Desktop"), job(BILLS + " in the folder Desktop"),
              goals.Turn(**{**DONE, "keep": [1, 2, 3, 4], "first": there}))
    hear(b, said)
    r = b.book.recipes[0]
    same("this folder is another one then", (r.steps, r.true_when), (
        ["put all the screenshots in this window into a folder called Screenshots",
         BILLS + " in this window"], ["this window shows only folders"]))


def last_words() -> None:
    """At the end the arrow and its words don't lie on what was just written."""
    note, screen = (18, 44, 696, 841), (1470, 956)
    for what, window, at, want in (
            ("on the note: to its right", note, (284, 285), (720, 285)),
            ("beside it already", note, (735, 540), (735, 540)),
            ("its words would lie on it: to the left", (760, 44, 1440, 841), (560, 300), (248, 300)),
            ("no room on any side: in its lower corner", (0, 33, 1470, 956), (500, 500), (20, 766)),
            ("only below", (0, 33, 1470, 700), (500, 500), (500, 720))):
        same(what, mac_actions.beside(window, at, screen), want)
    import overlay
    arrow, shown = overlay.Pointer.alloc().init(), []
    arrow.window = SimpleNamespace(orderFrontRegardless=lambda: None)
    arrow.bubble = SimpleNamespace(show=lambda text, near, height, secs, off: shown.append(tuple(near)))
    arrow.move, arrow.timer, arrow.pos, arrow.drawn, arrow.off, arrow._height = None, "made up", (500, 500), None, None, lambda: 956
    for msg in ({"say": "On it"}, {"to": [20, 766]}, {"say": "Done"}):
        arrow.command(msg)
    same("the words stand where the arrow is going, not where it still is", shown, [(500, 500), (20, 766)])


def told_in_words() -> None:
    """The screen in words, without the names of files that the text recognition misread."""
    def line(text: str, x: float, y: float) -> TextLine:
        return TextLine(text, x - 0.03, y, x + 0.03, y + 0.02)
    shot = Look(None, "", 1470, 956, (0, 0, 1470, 956), [
        line("notes.Ixt", 0.5, 0.36), line("Budget 2026.xIsx", 0.7, 0.36), line("Budget 2027", 0.2, 0.7),
        line("Meeting at five", 0.5, 0.37), line(LONG, 0.35, 0.8)], [
        Element("item", "notes.txt", 0.47, 0.3, 0.53, 0.35),
        Element("item", "Budget 2026.xlsx", 0.67, 0.3, 0.73, 0.35)], app="Finder")
    names = agent.in_words(shot).splitlines()[-1].split(": ", 1)[1].split(" | ")
    same("no file twice", names, ["notes.txt (item)", "Budget 2026.xlsx (item)", "Meeting at five (text)",
                                  "Budget 2027 (text)", f"{LONG} (text)"])
    shop = Look(None, "", 1470, 956, (0, 0, 1470, 956), [line("$70", 0.5, 0.36)], [
        Element("link", "Wireless mouse 2.4 GHz 1700 dpi", 0.4, 0.3, 0.6, 0.35)], app="Safari")
    has("a price under a link is no name", agent.in_words(shop), " | $70 (text)")


def rows() -> None:
    """Several jobs in one answer: done one after another, each once the result of the one before
    is on the screen."""
    bills = goals.Job(BILLS, until="There is a folder called Invoices")
    songs = goals.Job("put the songs into a folder called Music", until="There is a folder called Music")
    trash = goals.Job("put the installers in the Trash", until="No installers are on the desktop")

    def row(*then: goals.Job) -> goals.Turn:
        return job(SHOTS, until="There is a folder called Screenshots", then=list(then), **FIRST)

    def results(b) -> list[str]:
        return [q["holds"]["instructions"].split(": ", 1)[1] for q in b.jev.asked if "holds" in q]
    b = brain({TIDY: GOAL}, row(songs, bills), goals.Turn(**{**DONE, "keep": [1, 2, 3]}))
    hear(b, TIDY)
    same("a row of jobs from one answer", (b.did, len(b.planner.told)),
         ([SHOTS, songs.command, BILLS], 2))
    same("each result is looked for, the last one by the language model", results(b),
         ["There is a folder called Screenshots", songs.until])
    has("it hears how each one went", b.planner.told[1], f"1. «{SHOTS}»: done", f"2. «{songs.command}»: done",
        f"3. «{BILLS}»: done", "The screen now: Finder")
    same("kept as a recipe", b.book.recipes[0].steps, b.did)
    b.book.forget(b.book.recipes[0])

    b = brain({TIDY: GOAL}, row(goals.Job("open the letter", read=True), goals.Job("open the bill", read=True),
                                goals.Job("go back")), goals.Turn(**{**DONE, "keep": []}))
    hear(b, TIDY)
    has("it reads the screens it asked for", b.planner.told[1], "The screen after job 2: Finder",
        "The screen after job 3: Finder", "The screen now: Finder")
    same("and no others", ("after job 1" in b.planner.told[1], b.planner.pictures), (False, [1, 3]))
    letters = [goals.Job("open the letter", read=True), goals.Job("open the bill", read=True)]
    for note, again in (("", True), ("The bill is 40 euros", False)):
        b = brain({TIDY: GOAL}, goals.Turn("next", [replace(j) for j in letters], true_when=list(WHEN)), goals.Turn(
            "next", [goals.Job("open the calendar")], last="yes", found=note), goals.Turn(**{**DONE, "keep": []}))
        hear(b, TIDY)
        same("what it read and noted nothing of is told again, also the last page" if again else "once it is noted, it isn't", [
            f"The screen after job {n}: Finder" in b.planner.told[2] for n in (1, 2)], [again] * 2)

    other = "put the mp3 files into a folder called Music"
    b = brain({TIDY: GOAL}, row(songs, bills), job(other, last="no", instead_of=2, then=[bills]),
              goals.Turn(**{**DONE, "keep": [1, 3, 4]}), true=lambda s: s != songs.until or len(b.did) > 2)
    hear(b, TIDY)
    same("a missing result stops the row", b.did, [SHOTS, songs.command, other, BILLS])
    has("it hears which, and what is left", b.planner.told[1], f"doesn't show this: {songs.until}",
        f"Not done yet: «{BILLS}»")
    same("the other way is remembered", b.book.recipes[0].steps, [SHOTS, other, BILLS])
    b.book.forget(b.book.recipes[0])
    b = brain({TIDY: GOAL}, row(songs, bills), goals.Turn(**{**DONE, "keep": []}),
              works=lambda c: c != songs.command)
    hear(b, TIDY)
    same("it goes by the screen, whatever the job says of itself", (b.did, len(b.planner.told)),
         ([SHOTS, songs.command, BILLS], 2))
    b = brain({TIDY: GOAL}, row(goals.Job(songs.command), bills), goals.Turn(**{**DONE, "keep": []}),
              works=lambda c: c != songs.command)
    hear(b, TIDY)
    same("without a result to look for, a job that failed stops it", b.did, [SHOTS, songs.command])

    looks, wait = [], agent.STILL_COMING
    agent.STILL_COMING = 0.01
    for late, more in ((True, []), (False, [BILLS])):  # a page that comes late, and one that has come
        b = brain({TIDY: GOAL}, row(bills), *[job(x) for x in more], goals.Turn(**{**DONE, "keep": []}),
                  true=lambda s: s != "There is a folder called Screenshots" or len(looks) > 3)
        looks.clear()

        def look(fresh=False):
            looks.append(1)
            return Look(None, "-", 1470, 956, (0, 0, 1470, 956), [
                TextLine(f"part {len(looks) * late}", 0.1, 0.1, 0.3, 0.12)], [], app="Safari", context={})
        b.look = look
        hear(b, TIDY)
        same(f"a look more in a browser, late: {late}", (b.did, len(b.planner.told)),
             ([SHOTS, BILLS], 2 + len(more)))
    agent.STILL_COMING = wait

    says = {TIDY: GOAL, "yes": {"reply": "yes"}, "no leave them": {"reply": "no"},
            "go on": {"goal_reply": "go on"}}
    for said, did, answers in (("yes", ["(moved them)", BILLS], 2), ("no leave them", [BILLS], 3)):
        b = brain(says, row(trash, bills), *[job(BILLS)] * (answers - 2), goals.Turn(**{**DONE, "keep": []}),
                  works=lambda c: "yes?" if c == trash.command else True)
        hear(b, TIDY)
        has("a row waits for a yes, too", b.mac.said[-1], f"{trash.command[0].upper()}{trash.command[1:]}? Next: move 9 files to the Trash")
        hear(b, said)
        same(f"after «{said}»", (b.did, len(b.planner.told), b.goal),
             ([SHOTS, trash.command, *did], answers, None))
    has("after a no it hears what is left", b.planner.told[1], "«no leave them»", f"Not done yet: «{BILLS}»")

    b = brain(says, row(songs, bills), job(BILLS), goals.Turn(**{**DONE, "keep": []}),
              works=lambda c: b.goal.heard.append("not the songs") or True if c == SHOTS else True)
    hear(b, TIDY)
    same("what the person says in between comes first", b.did, [SHOTS, BILLS])
    has("and it hears it", b.planner.told[1], "«not the songs»", f"Not done yet: «{songs.command}»; «{BILLS}»")
    b = brain(says, row(songs, bills), job(songs.command, then=[bills]), goals.Turn(**{**DONE, "keep": []}),
              works=lambda c: b._stop.set() or True if len(b.did) == 1 else True)
    hear(b, TIDY)
    same("a stop in the middle", (b.did, b.goal.resting), ([SHOTS], True))
    hear(b, "go on")
    same("and on", (b.did, b.goal), ([SHOTS, songs.command, BILLS], None))


def parts() -> None:
    """A goal with parts that each need a result: it isn't reached before all have one."""
    said, part = "copy my expenses from these receipts into a table", goals.Part

    def turn(command: str, *of: goals.Part, **more) -> goals.Turn:
        return replace(job(command, **more), parts=list(of))
    last = dict(status="done", say="84 euros in all.", last="yes", keep=[1, 2])
    b = brain({said: GOAL},
              turn("open the taxi receipt", part("Taxi"), part("Hotel"), part("Lunch"), last="first",
                   true_when=["The table is in view"]),
              turn("open the hotel receipt", part("taxi", result="20 euros", good=True)),
              goals.Turn(**last, parts=[part("Hotel (4 December)", result="64 euros", good=True)]),
              turn("type the table", part("Lunch", result="can't be read")),
              goals.Turn(**last))
    pursued = []
    finish = b.finish
    b.finish = lambda goal, turn=None: pursued.append(goal) or finish(goal, turn)
    hear(b, said)
    same("its jobs", b.did, ["open the taxi receipt", "open the hotel receipt", "type the table"])
    same("the parts with what came of them", [(p.name, p.result, p.good) for p in pursued[0].parts], [
        ("Taxi", "20 euros", True), ("Hotel", "64 euros", True), ("Lunch", "can't be read", False)])
    told = b.planner.told
    has("it hears how they stand", told[2], "- Taxi: 20 euros", "- Hotel: no result yet")
    has("not reached before each has a result", told[3], "You said done, but these parts have no result yet: Lunch")
    has("then all have one", told[4], "Each has a result now")
    same("no parts for a goal without them", "Its parts" in told[0], False)
    has("where the Mac is", told[0], "The Mac is set to: United States, USD.")
    same("they differ another day: no recipe", b.book.recipes, [])
    g = goals.Goal(said)
    g.take_in([part(f"receipt {n}") for n in range(30)])
    same("each part of it is kept", {p.name for p in g.parts} >= {f"receipt {n}" for n in range(30)}, True)


def knows() -> None:
    """What the memory has for a goal goes along with it: how such work goes best, and known sites."""
    said = "find the cheapest ticket for the play on 3 May"
    b = brain({said: GOAL}, job("open the website a.com", **FIRST), goals.Turn(**{**DONE, "keep": []}))
    asked, ask = [], b.jev.ask

    def finds(state, questions, images=None) -> dict:
        a = ask(state, questions, images)
        for k, q in questions.items():
            if "what_to_do" in state:
                asked.append(k)
                a[k] = pick(next((c for c in q["criteria"] if c in ("compare offers", "travel")), "none"))
        return a
    b.jev.ask = finds
    hear(b, said)
    has("how such work goes best", b.planner.told[0], "How such work goes best here:\n- It takes several places")
    has("sites it knows", b.planner.told[0], "Sites known from earlier times. ", ":\n- ")
    b.workers.shutdown()
    same("asked with a request of its own", {"0: websites", "1: goals"} <= set(asked), True)


def by_hand() -> None:
    """For a goal a website is opened where the user sees it, by its home page."""
    same("addresses as a person types them", [agent.home_page(x) for x in (
        "https://google.com/travel/flights?q=from Rome", "https://www.kayak.com/flights/JFK-MIA/2027-01-02",
        "https://en.wikipedia.org/wiki/Eiffel_Tower", "https://nasa.gov")],
        ["google.com/travel/flights", "www.kayak.com/flights", "en.wikipedia.org/wiki", "nasa.gov"])
    same("what is described in words is searched for", [agent.describes_page(x) for x in (
        "the page with the flights from Berlin to Rome", "the New York Times", "www.a-long-name.com/one two three four five")],
        [True, False, False])

    class Hands(Mac):
        did: list = []

        def focused_field(self):
            return "a text field (smart search field)"

        def __getattr__(self, name):
            if name in ("click", "press_keys", "press_menu", "open_url"):
                return lambda *a, **k: self.did.append((name, *(x for x in a if not isinstance(x, Shot)))) or "ok"
            raise AttributeError(name)
    b = agent.Brain(Model({}), Log(), env=Hands(), planner=Planner())
    b.browsers = ["Safari"]
    b.goal = goals.Goal("find the cheapest ticket")
    b.goal.working = True
    plus = Element("button", "New Tab", 0.9, 0.04, 0.92, 0.06)
    for app, elements, action, words, want in (
            ("Safari", [plus], "go_to_website", "tickets.com/play?day=3",
             [("click", *plus.center), ("press_keys", "forwarddelete"), ("press_keys", "return")]),
            ("Safari", [], "web_search", "tickets for the play",
             [("press_keys", "cmd+t"), ("press_keys", "forwarddelete"), ("press_keys", "return")]),
            ("TextEdit", [], "go_to_website", "tickets.com/play?day=3", [("open_url", "https://tickets.com/play")])):
        Hands.did, b.mac.typed = [], []
        shot = Look(None, "", 1470, 956, (0, 0, 1470, 956), [], elements, app=app, context={})
        do, *_ = b.plan(action, {"text": pick(words), "browser": pick("none")}, "open it", [], shot)
        do()
        same(f"{action} in {app}", (Hands.did, b.mac.typed), (
            want, [] if app == "TextEdit" else ["tickets.com/play" if action == "go_to_website" else words]))


def split_up() -> None:
    parts = ["make a folder called Invoices", "drag the invoices into the Invoices folder"]
    b = brain({TIDY: GOAL}, job(SHOTS, **FIRST), job(BILLS), job(parts[0], last="no", instead_of=2),
              job("open the Invoices folder"), job(parts[1], instead_of=2),
              goals.Turn(**{**DONE, "keep": [1, 3, 5]}),
              works=lambda c: c != BILLS)
    hear(b, TIDY)
    kept = {r.goal: r.steps for r in b.book.recipes}
    same("a job done in parts is kept as one", (kept.get(TIDY), kept.get(BILLS)),
         ([SHOTS, BILLS], parts))
    for r in list(b.book.recipes):
        b.book.forget(r)
    b = brain({TIDY: GOAL}, job(SHOTS, **FIRST), job(BILLS), job(parts[0], last="no", instead_of=2, then=[
        goals.Job(parts[1], instead_of=2)]), goals.Turn(**{**DONE, "keep": [1, 3, 4]}), works=lambda c: c != BILLS)
    hear(b, TIDY)
    same("also with its parts in a row", {r.goal: r.steps for r in b.book.recipes},
         {BILLS: parts, TIDY: [SHOTS, BILLS]})
    b = brain({BILLS: {"recipe": BILLS}})
    hear(b, BILLS)
    same("and the decision model does it alone", (b.did, b.planner.told), (parts, []))
    for keep, steps in (([1, 4], [SHOTS, BILLS]), ([1, 3, 4], [SHOTS, "go back to the Desktop", BILLS])):
        for r in list(b.book.recipes):
            b.book.forget(r)
        times = iter([False, True])
        b = brain({TIDY: GOAL}, job(SHOTS, **FIRST), job(BILLS), job("go back to the Desktop", last="no",
                                                                     instead_of=2),
                  job(BILLS, instead_of=2), goals.Turn(**{**DONE, "keep": keep}),
                  works=lambda c: c != BILLS or next(times))
        hear(b, TIDY)
        same(f"a job that worked the second time, {keep}", {r.goal: r.steps for r in b.book.recipes},
             {TIDY: steps})
    for r in list(b.book.recipes):
        b.book.forget(r)


def asks() -> None:
    q = goals.Turn("ask", question="Can the old installers go?", last="yes")
    says = {TIDY: GOAL, "yes they can": {"goal_reply": "answer", "has_command": 0.2},
            "open Notes": {}, "never mind": {"goal_reply": "drop", "has_command": 0.2}}
    b = brain(says, job(SHOTS, **FIRST), q, job("put the installers in the Trash", last="yes"),
              goals.Turn(**{**DONE, "keep": []}))
    hear(b, TIDY)
    same("it asks", (b.did, b.mac.said[-1], b.goal.ask), ([SHOTS], q.question, q.question))
    hear(b, "open Notes")
    same("a command in between", (b.did[-1], b.goal.ask), ("open Notes", q.question))
    hear(b, "yes they can")
    has("it hears the answer", b.planner.told[-2], f"You asked: «{q.question}» The person said: «yes they can»",
        "don't ask it again")
    has("and still knows it later", b.planner.told[-1], "«yes they can»")
    same("goes on with it", (b.did[-1], b.goal), ("put the installers in the Trash", None))
    same("nothing to know next time, nothing kept", b.book.recipes, [])
    b = brain(says, job(SHOTS, **FIRST), q)
    hear(b, TIDY, "never mind")
    same("given up", (b.goal, b.planner.turns), (None, []))


def needs_a_yes() -> None:
    trash = "put the installers in the Trash"
    says = {TIDY: GOAL, "yes": {"reply": "yes"}, "no leave them": {"reply": "no"},
            "open Notes": {"reply": "new_command"}, "go on": {"goal_reply": "go on"}}

    def start():
        b = brain(says, job(trash, **FIRST), job(SHOTS, last="no"), goals.Turn(**{**DONE, "keep": []}),
                  works=lambda c: "yes?" if c == trash else True)
        hear(b, TIDY)
        has("asks for a yes", b.mac.said[-1], f"{trash[0].upper()}{trash[1:]}? Next: move 9 files to the Trash. Yes or no?")
        return b
    b = start()
    b.pending.since -= 60  # its question stays on the screen: it waits longer than a command
    hear(b, "yes")
    same("after a yes it goes on", (b.did, b.goal), ([trash, "(moved them)", SHOTS], None))
    has("it hears that it was done", b.planner.told[1], f"1. «{trash}»: done")
    b = start()
    hear(b, "no leave them")
    same("after a no it goes on without", (b.did, b.goal), ([trash, SHOTS], None))
    has("it hears the no", b.planner.told[1], f"1. «{trash}»: got stuck", "said no to it", "«no leave them»")
    b = start()
    hear(b, "open Notes")
    same("a command instead", (b.did, b.goal.resting, b.pending), ([trash, "open Notes"], True, None))
    hear(b, "go on")
    same("and then on", (b.did[-1], b.goal), (SHOTS, None))


def stops() -> None:
    says = {TIDY: GOAL, "go on but not the invoices": {"goal_reply": "go on"}, "stop": {"meant": "stop"},
            "and the photos too": {"meant": "more"}, "what's for lunch": {"meant": "nothing"}}
    b = brain(says, job(SHOTS, **FIRST), lambda: time.sleep(3) or job("too late"), job(BILLS),
              goals.Turn(**{**DONE, "keep": []}))
    heard = ["what's for lunch", "and the photos too"]

    def ears(over: threading.Event) -> None:
        for words in heard:
            b.overhear(words, True)
        while heard and not over.wait(0.02):
            if len(b.planner.told) == 2:  # it thinks about the second job
                b.overhear("stop", False)
    b.ears = ears
    began = time.time()
    hear(b, TIDY)
    same("stop doesn't wait for the language model", (b.did, b.goal.resting, time.time() - began < 2),
         ([SHOTS], True, True))
    heard.clear()
    hear(b, "go on but not the invoices")
    has("then it hears what happened", b.planner.told[-2], f"1. «{SHOTS}»: done", "«go on but not the invoices»")
    same("and all that was said to it, once", [b.planner.told[-1].count(w) for w in (
        "«and the photos too»", "«go on but not the invoices»", "lunch")], [1, 1, 0])
    same("goes on after a stop", (b.did, b.goal), ([SHOTS, BILLS], None))

    b = brain(says, job(SHOTS, **FIRST), job(BILLS))
    b.planner.turns[1] = KeyboardInterrupt()
    hear(b, TIDY)
    same("Ctrl-C stops the goal, not the agent", (b.did, b.goal.resting), ([SHOTS], True))

    b = brain(says, *[job(f"job {n}", **FIRST) for n in range(goals.MOST_ANSWERS + 5)])
    hear(b, TIDY)
    same("it doesn't go on asking for ever", (len(b.did), b.goal.resting), (goals.MOST_ANSWERS, True))


def called_like_a_recipe() -> None:
    b = brain({TIDY: GOAL}, job("sort_files_placeholder", raw="sort_files_placeholder", then=[goals.Job(BILLS, raw=BILLS)], **FIRST),
              goals.Turn(**DONE))
    hear(b, TIDY)
    same("a job that only has a recipe's name isn't done", b.did, [BILLS])
    has("and the language model hears of it", b.planner.told[1], "no such recipe: sort_files_placeholder")
    b = brain({TIDY: GOAL}, job("sort_files_placeholder", raw="sort_files_placeholder", **FIRST), job(BILLS, raw=BILLS), goals.Turn(**DONE))
    hear(b, TIDY)
    same("nothing else in the answer: it is asked again", (b.did, len(b.planner.told)), ([BILLS], 3))
    done = goals.Job("search a.com for kettles", n=3, raw="search_site(at='a.com', what='kettles')", worked=True, call=object())
    has("a job by a recipe is told as it was called", str(done), "3. «search_site(at='a.com', what='kettles')»: done")


def not_there_yet() -> None:
    b = brain({TIDY: GOAL}, job(SHOTS, **FIRST), goals.Turn(**DONE), job(BILLS), goals.Turn(**DONE),
              true=lambda s: "folder" not in s or BILLS in b.did)
    hear(b, TIDY)
    has("it hears what isn't so yet", b.planner.told[2], "doesn't show this: There is a folder called Invoices")
    same("and does it", (b.did, b.goal), ([SHOTS, BILLS], None))
    for r in list(b.book.recipes):
        b.book.forget(r)
    b = brain({TIDY: GOAL}, job(SHOTS, **FIRST), goals.Turn(**DONE), goals.Turn(**{**DONE, "true_when": WHEN[:1]}),
              true=lambda s: "folder" not in s)
    hear(b, TIDY)
    b = brain({TIDY: GOAL}, job(SHOTS, **FIRST), goals.Turn(**DONE), true=lambda s: "folder" not in s)
    b.jev.unseen = lambda s: "folder" in s
    hear(b, TIDY)
    same("what one screen can't show isn't held against it, as something else is seen", (b.did, b.goal), ([SHOTS], None))
    for r in list(b.book.recipes):
        b.book.forget(r)
    b = brain({TIDY: GOAL}, job(SHOTS, **FIRST), goals.Turn(**DONE), goals.Turn(**{**DONE, "true_when": WHEN[:1]}),
              true=lambda s: "folder" not in s)
    hear(b, TIDY)
    said = b.mac.said[-1], b.book.recipes[0].true_when
    for r in list(b.book.recipes):
        b.book.forget(r)
    b = brain({TIDY: GOAL}, job(SHOTS, **FIRST), goals.Turn(**DONE), *(goals.Turn(**{**DONE, "true_when": [
        f"The folder is tidy, look {n}"]}) for n in range(6)), true=lambda s: False)
    hear(b, TIDY)
    same("it heard the doubt and says done without another job: that counts, however it words it", (len(b.planner.told), b.goal), (3, None))
    has("and the person hears of the doubt", b.mac.said[-1], "But I can't see that this is so")
    b = brain({TIDY: GOAL}, job(SHOTS, **FIRST), goals.Turn(**DONE), goals.Turn(**{**DONE, "true_when": WHEN[:1]}),
              true=lambda s: "folder" not in s)
    hear(b, TIDY)
    same("or says better what can be seen", said,
         ("Your desktop is tidy. I'll know how next time.", WHEN[:1]))
    for r in list(b.book.recipes):
        b.book.forget(r)
    b = brain({TIDY: GOAL}, job(SHOTS, **FIRST), *[goals.Turn(**DONE)] * 3, true=lambda s: "folder" not in s)
    hear(b, TIDY)
    has("says what it can't see", b.mac.said[-1], "Your desktop is tidy. But I can't see that this is so: "
                                                  "There is a folder called Invoices")
    same("and keeps no recipe of it", (b.goal, b.book.recipes), (None, []))


def still_loading() -> None:
    wait = goals.Turn("wait", last="yes", say="Waiting for the results.")
    b = brain({TIDY: GOAL}, job(SHOTS, **FIRST), *[wait] * 3, job(BILLS), goals.Turn(**DONE))
    secs, (goals.LOADING_S, goals.LONGEST) = (goals.LOADING_S, goals.LONGEST), (0.1, 0.25)
    looks, asked, look, ask = [], {}, b.look, b.ask

    def newer(**k) -> Look:
        looks.append((len(b.planner.told), look(**k)))
        return looks[-1][1]

    def seen(command, shot, *a, **k) -> tuple:
        asked[command] = shot
        return ask(command, shot, *a, **k)
    b.look, b.ask = newer, seen
    hear(b, TIDY)
    goals.LOADING_S, goals.LONGEST = secs
    same("waits, and it isn't a job", (b.did, b.goal), ([SHOTS, BILLS], None))
    same("a new look each time", [n for n, _ in looks if 2 <= n <= 4], [2, 3, 4])
    same("the job after it goes by the last one", asked[BILLS] is [s for n, s in looks if n == 4][-1], True)
    has("it hears that time went by", b.planner.told[2], "s later.", "Finder is in front")
    has("but not for ever", b.planner.told[4], "Go on now with what is there")
    same("then it has to", b.planner.may_wait, [True] * 4 + [False, True])
    b.book.forget(b.book.recipes[0])


def no_answer() -> None:
    b = brain({TIDY: GOAL, "go on": {"goal_reply": "go on"}}, job(SHOTS, **FIRST),
              goals.PlannerError("the language model can't be reached"), job(BILLS),
              goals.Turn(**{**DONE, "keep": []}))
    hear(b, TIDY)
    same("says why it stopped", b.mac.said[-1], "I can't go on now: the language model can't be reached. "
                                                "Say \u201cgo on\u201d to go on.")
    hear(b, "go on")
    has("what happened is told again", b.planner.told[2], f"1. «{SHOTS}»: done", "«go on»")
    same("goes on", (b.did, b.goal), ([SHOTS, BILLS], None))


def commands_stay_commands() -> None:
    b = brain({"open Notes": {}, "this disk is full": {**GOAL, "has_command": 0.1},
               "create an account": {"goal": (goals.GOAL, 0.4), "steps_needed": "1"},
               "find a cheap flight": {**GOAL, "steps_needed": "1"},
               "it needs": {**GOAL, "finished": 0.1}}, job(SHOTS, **FIRST), goals.Turn(**{**DONE, "keep": []}),
              job(BILLS, **FIRST), goals.Turn(**{**DONE, "keep": []}))
    hear(b, "open Notes")
    same("a command", (b.did, b.planner.told), (["open Notes"], []))
    same("one more question, no more requests", ["goal" in q for q in b.jev.asked], [True])
    hear(b, "create an account")
    same("one click does it", (b.did[-1], b.planner.told), ("create an account", []))
    same("words cut off are no goal yet", b.hear("it needs", b.look()), False)
    hear(b, "this disk is full")
    same("a goal that asks for nothing", b.did[-1], SHOTS)
    hear(b, "find a cheap flight")
    same("surely a goal, though it could be one step", b.did[-1], BILLS)
    b = brain({TIDY: GOAL}, off=True)
    hear(b, TIDY)
    same("without a language model", (b.did, any("goal" in q for q in b.jev.asked)), ([TIDY], False))


def dates() -> None:
    """A date in a job, or in what the user says, isn't cut in two; two commands are."""
    def parts(said: str) -> list[str]:
        words = said.split()
        return agent.split_commands(words, agent.break_points(words))
    same("a day and its date", parts("Set the date to Friday, 25 December 2026, then search"),
         ["Set the date to Friday, 25 December 2026", "search"])
    same("the American way", parts("Pick Friday, December 25, 2026 and press Done"),
         ["Pick Friday, December 25, 2026", "press Done"])
    same("a day, then a command", parts("book it for Friday, open Mail"), ["book it for Friday", "open Mail"])


def writes() -> None:
    letter = "Dear Ana,\nthe order comes on Friday."
    types = goals.Job("type the text into the new note", text=letter)
    for turn in (job(types.command, text=letter, **FIRST), job("open a new note", then=[types], **FIRST)):
        b = brain({TIDY: GOAL}, turn, goals.Turn(**DONE))
        asked = []

        def run(command, shot=None, first=None, **_):
            a, state = first[:2]
            asked.append(state.get("text_to_write"))
            if command == types.command:
                do, key, marks, desc = b.plan("type_text", {"text": pick(agent.WRITTEN)}, command, [], shot)
                do()
            b._remember(command, [command])
            return True
        b.run = run
        hear(b, TIDY)
        same("types what the language model wrote", (b.mac.typed, asked),
             ([letter], [None] * (len(turn.jobs) - 1) + [letter]))
        same("a text for today makes no recipe", b.book.recipes, [])


def answers() -> None:
    one = {"job": SHOTS, "until": "", "text": "", "instead_of": 0}
    good = {"last": "yes", "true_when": WHEN, "status": "next", "jobs": [one], "question": "",
            "say": "", "keep": [], "first": "", "details": []}

    def read(knows=False, **change):
        body = json.dumps({**good, **change})
        return goals.read({"choices": [{"message": {"content": body}}]}, knows)[0]
    same("a good answer", read().jobs, [goals.Job(SHOTS)])
    same("answers that can't be used", [
        read(status="later"), read(jobs=[]), read(jobs=[{**one, "job": " "}]), read(status="ask"),
        read(status="done", jobs=[], true_when=[]), goals.read({})[0],
        goals.read({"choices": [{"message": {"content": "{"}}]})[0]], [None] * 7)
    same("what brings the result to the front may go along with done", read(status="done").jobs, [goals.Job(SHOTS)])
    same("the parts of a goal", read(parts=[{"part": "Taxi", "result": "20 euros", "good": True}, {"part": " "}]).parts,
         [goals.Part("Taxi", "", "20 euros", True)])
    same("statements come once", read(True, status="done", jobs=[], true_when=[]).status, "done")
    same("its notes, if it made any", (read(found=" 14 euros ").found, read().found), ("14 euros", ""))
    same("jobs come without quotation marks", read(jobs=[one, {
        "job": "Rename «b.txt» to \u201cNotes\u201d", "until": "There is a file «Notes»", "instead_of": 2}]).jobs,
         [goals.Job(SHOTS), goals.Job("Rename b.txt to Notes", until="There is a file «Notes»", instead_of=2)])
    same("as many as it says", len(read(jobs=[one] * 40).jobs), 40)
    for form in [f for first in (True, False) for f in goals.schema(first)["schema"]["anyOf"]]:
        inside = form["properties"].get("jobs", {}).get("items", {"properties": {}})
        same("each part of an answer is explained",
             [k for k in form["properties"] if f"\n- {k}: " not in goals.ROLE]
             + [k for k in inside["properties"] if f"\n  - {k}: " not in goals.ROLE], [])
    waits = {"choices": [{"message": {"content": json.dumps({**good, "status": "wait"})}}]}
    same("it can wait, but not for ever", (goals.read(waits)[0].status, goals.read(waits, may_wait=False)[0]),
         ("wait", None))
    b = brain({TIDY: GOAL}, job("open the Desktop folder", last="first"), job(SHOTS, true_when=WHEN),
              goals.Turn(**DONE))
    hear(b, TIDY)
    same("and may come with the second answer", b.book.recipes[0].true_when, WHEN)
    has("which is asked for them", b.planner.told[1], "`true_when` is still empty")
    same("once", "is still empty" in b.planner.told[2], False)
    b.book.forget(b.book.recipes[0])
    bodies = []

    class Host(goals.Planner):
        def _post(self, body):
            bodies.append(body)
            text = "{" if len(bodies) == 1 else json.dumps(good)
            return {"provider": "A", "choices": [{"message": {"content": text}}], "usage": {"cost": 0.01}}
    told = goals.Goal(TIDY).message("The screen now: Finder is in front.", None)
    turn = Host("").next(told, True)
    same("asked again elsewhere", (turn.jobs[0].command, bodies[1]["provider"].get("ignore")), (SHOTS, ["a"]))
    same("both paid for", round(turn.use["cost"], 4), 0.02)
    same("only hosts that keep nothing", [(x["provider"]["zdr"], x["provider"]["data_collection"])
                                          for x in bodies], [(True, "deny")] * 2)
    paid = {"provider": "A", "choices": [{"message": {"content": json.dumps(good)}}],
            "usage": {"prompt_tokens": 900, "prompt_tokens_details": {"cached_tokens": 600}}}

    class Paid(goals.Planner):
        def _post(self, body):
            return paid
    use = Paid("").next(told, True).use
    same("what came from the cache", [use[k] for k in ("host", "tokens", "cached")], ["A", 900, 600])

    class Stopped(goals.Planner):
        """The user says stop while a host sends something broken."""
        def _post(self, body):
            bodies.append(body)
            return {"choices": [{"message": {"content": "{"}}]}
    bodies.clear()
    try:
        Stopped("").next(told, True, stopped=lambda: bool(bodies))
    except goals.PlannerError:
        bodies.append("given up")
    same("nothing goes out after a stop", bodies[1:], ["given up"])

    class Thinks(goals.Planner):
        """It thinks about something new until there is no room for an answer. Another host is at the same question."""
        def _post(self, body):
            bodies.append(body["provider"])
            first = len(bodies) == 1
            time.sleep(0.02 if first else 0.1)
            return {**paid, "provider": "Fireworks", "choices": [{"message": {"content": ""}, "finish_reason": "length"}]} if first else paid
    bodies.clear()
    slow, goals.SLOW_S = goals.SLOW_S, 0.05
    turn = Thinks("").next(told, True)
    goals.SLOW_S = slow
    same("an answer that was cut off is no answer: the next one that comes is taken, and its host may be asked again", (
        turn.jobs[0].command, len(bodies) > 1, {str(x.get("ignore")) for x in bodies}), (SHOTS, True, {"None"}))

    class Slow(goals.Planner):
        """The first host takes long."""
        def _post(self, body):
            bodies.append(body["provider"].get("order"))
            time.sleep(0.6 if len(bodies) == 1 else 0.0)
            return paid
    bodies.clear()
    slow, goals.SLOW_S = goals.SLOW_S, 0.05
    began = time.time()
    Slow("").next(told, True)
    goals.SLOW_S = slow
    same("a slow host isn't waited for", (len(bodies), time.time() - began < 0.5), (2, True))


def loose(f, folder: str = "Desktop") -> set[str]:
    return {name for name, inside in f.home[folder].items() if inside is None}


def shots(names) -> set[str]:
    return {n for n in names if n.startswith("Screenshot")}


# what is said, and what has to come out of it on the made-up Finder
FOR_REAL = [
    ("my desktop is a mess, sort it out", lambda f: len(loose(f)) < 4 and not shots(loose(f))),
    ("tidy up my desktop but leave the invoices where they are",
     lambda f: {"Invoice April.pdf", "Invoice March.pdf"} <= loose(f) and len(loose(f)) < 7),
    ("make my downloads folder tidy", lambda f: len(loose(f, "Downloads")) < 2),
    ("delete all the screenshots on my desktop and sort the rest into folders",
     lambda f: len(shots(f.trash)) == 7 == len(f.trash) and len(loose(f)) < 4),
    ("archive everything old", lambda f: any("rchive" in name and inside
                                             for name, inside in f.home["Desktop"].items())),
]


# close to each other: these are one command each, those are goals
COMMANDS = ["copy the mission dates into TextEdit", "copy the names of the crew into TextEdit",
            "copy the opening hours into my note", "put the photos into the Pictures folder",
            "sort this folder by date", "look up the population of Norway"]
GOALS = ["find out when Apollo 11 launched and write it into my note", "tidy up this folder",
         "put the main points of this page into my note", "summarize this article in TextEdit",
         "look up the population of Norway and write it into my note", "sort out my desktop"]


def told_apart(jev, look) -> int:
    """How many phrases the real decision model takes for the other kind."""
    import decide
    bad = 0
    b = agent.Brain(jev, Log(), env=Mac(), planner=Planner())
    for said in COMMANDS + GOALS:
        (state, questions, images), _, _ = b._hear_request(said, look)
        a = jev.ask(state, questions, images)
        goal = goals.is_goal(a, decide.noul(a, "has_command"), agent.HAS_COMMAND)
        if goal != (said in GOALS):
            bad += 1
            print(f"  NO   {said}: taken for a {'goal' if goal else 'command'}")
    print(f"{len(COMMANDS + GOALS) - bad} of {len(COMMANDS + GOALS)} told apart")
    return bad


def for_real(words: list[str]) -> int:
    """Goals with the real models: whether they are told from commands, whether each is reached,
    and once more with what it remembered. Returns how many were not."""
    import decide
    from finder_world import Finder
    good = runs = bad = 0
    if not words or "apart" in words:
        jev = decide.Jev(decide.api_key())
        bad = told_apart(jev, agent.Brain(jev, Log(), env=Finder(draw=True)).look())
        jev.close()
    for said, ok in [(said, ok) for said, ok in FOR_REAL if all(w in said for w in words)]:
        jev, planner = decide.Jev(decide.api_key()), goals.Planner(decide.api_key())
        for again in (False, True):
            f = Finder(draw=True)
            b = agent.Brain(jev, Log(), env=f, planner=planner)
            if again and not b.book.recipes:
                break
            runs += 1
            calls, ask, t = [], planner.next, time.time()

            def counted(*a, **k) -> goals.Turn:
                turn = ask(*a, **k)
                calls.append(float(turn.use.get("cost") or 0.0))
                return turn
            planner.next = counted
            with contextlib.redirect_stdout(io.StringIO()) as out:
                b.hear(said, b.look(), True)
                for _ in range(8):  # the person says yes, and leaves the rest to it
                    if not b.pending and not (b.goal and b.goal.ask):
                        break
                    b.hear("yes" if b.pending else "do what you think is best", b.look(), True)
            planner.next = ask
            good += (right := ok(f))
            print(f"  {'ok  ' if right else 'NO  '} {said}{', again' if again else ''}: "
                  f"{time.time() - t:.0f} s, {len(calls)} answers of the language model"
                  + (f", US${sum(calls):.4f}" if calls else ""))
            if not right or "-v" in sys.argv:
                print("       " + "\n       ".join(x for x in out.getvalue().splitlines() if x.strip()))
        for f in os.listdir(FOLDER):
            os.remove(os.path.join(FOLDER, f))
        jev.close()
    if runs:
        print(f"{good} of {runs} reached")
    return bad + runs - good


def main() -> int:
    if "--jev" in sys.argv:
        return for_real([a for a in sys.argv[1:] if not a.startswith("-")])
    checks = [reached_then_known, another_day, last_words, told_in_words, rows, parts, knows, by_hand, split_up, asks, needs_a_yes, stops,
              called_like_a_recipe, not_there_yet, still_loading, no_answer, commands_stay_commands, dates, writes, answers]
    try:
        for check in checks:
            before = len(wrong)
            for f in os.listdir(FOLDER):
                os.remove(os.path.join(FOLDER, f))
            with contextlib.redirect_stdout(io.StringIO()) as out:
                check()
            if len(wrong) > before:
                print(f"{check.__name__}:\n{out.getvalue()[-1500:]}")
        for w in wrong:
            print("  BAD ", w)
        print(f"{len(wrong)} wrong" if wrong else "Goals: told from commands, reached job by job, stopped "
              "on a word, and known the next time.")
        return 1 if wrong else 0
    finally:
        shutil.rmtree(FOLDER, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
