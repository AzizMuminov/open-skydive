"""Recipes (recipes.py, and what agent.Brain does with them): teaching, remembering, finding the
right one, filling in the details, asking for one, and going on after a step didn't work.

Without options: no model, no screen; made-up answers play the decision model. With --jev: whole
conversations with the real decision model on a saved test screen; only the carrying out of each
command is left out (it is written down instead). Nothing happens on your Mac either way.

    .venv/bin/python tests/check_recipes.py
    .venv/bin/python tests/check_recipes.py --jev       # about 1 cent
"""
import contextlib
import io
import os
import re
import shutil
import sys
import tempfile
import threading
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
FOLDER = tempfile.mkdtemp(prefix="recipes-")
os.environ["SKYDIVE_RECIPES"] = FOLDER
sys.path[:0] = [os.path.dirname(HERE), HERE]
import agent  # noqa: E402
import recipes  # noqa: E402


def pick(name: str, p: float = 0.95) -> dict:
    return {"type": "choice", "choice": name, "confidence": p, "probabilities": {name: p}}


class Model:
    """Made-up answers: details in a goal, blanks from words after 'to'/'for', and so on."""
    last_ms = 1.0

    def __init__(self, **answers):
        self.answers, self.asked = answers, []

    def ask(self, state, questions, images=None) -> dict:
        self.asked.append(list(questions))
        out = {}
        for k, q in questions.items():
            v = self.answers.get(k)
            v = v(state, q) if callable(v) else v
            v = recipes.ALL if v is None and k == "wants" else v
            if q["type"] == "noul":
                out[k] = {"type": "noul", "noul": 0.9 if v is None else v}
            else:
                assert v is None or v in q["criteria"], (k, v, list(q["criteria"])[:12])
                out[k] = pick(v or "none")
                if k == "detail" and not v:
                    out[k]["probabilities"] = {"none": 1.0}
        return out


def brain(model, works=lambda command: True) -> agent.Brain:
    b = agent.Brain.__new__(agent.Brain)
    b.jev, b.mac, b.log = model, SimpleNamespace(), SimpleNamespace(save=lambda *a, **k: None)
    b.book, b.lesson, b.running, b.recent = recipes.Book(FOLDER), None, None, []
    b._heard = b._to_page = b._after = b.pending = b.last = None
    b._stop = threading.Event()
    b.did, b.said_on_screen = [], []
    b.mac.say = lambda text, secs=6.0: b.said_on_screen.append(text)
    b.mac.sound = lambda kind: True

    def run(command, shot=None, first=None, **_):
        b.did.append(command)
        return works(command)
    b.run = run
    return b


def hear(b, said: str, teach: str = "none", recipe: str = "none", has: float = 0.9) -> bool:
    """What agent.Brain.hear does with a finished sentence, from its answers on."""
    a = {"teach": pick(teach), "recipe": pick(recipe)}
    if b.recipe_words(a, said, None, {"ms": 1}, True, has, 0.0):
        return True
    b.run_all([said], None, None)
    return False


def detail(state, q):
    return next((d for d in ("Tokyo", "May") if d in q["criteria"]), "none")


def offline() -> list[str]:
    wrong = []

    def same(what, got, want):
        if got != want:
            wrong.append(f"{what}: {got!r}, not {want!r}")
    m = Model(goal="find flights to Tokyo in May", detail=detail,
              kind=lambda s, q: "place" if s["detail"] == "Tokyo" else "date",
              blank_0=lambda s, q: next((c for c in ("Paris", "Rome") if c in q["criteria"]), "not said"),
              blank_1=lambda s, q: "June" if "June" in q["criteria"] else "not said",
              answer=lambda s, q: "July" if "July" in q["criteria"] else "no answer")
    b = brain(m)
    hear(b, "let me show you how to find flights to Tokyo in May", "show")
    for s in ("open google flights", "type Tokyo in the where to field", "press the wrong button"):
        hear(b, s)
    hear(b, "no, not that one", "undo")
    hear(b, "pick May")
    hear(b, "that's it", "end")
    r = b.book.recipes[0]
    same("the goal", r.goal, "find flights to {place} in {date}")
    same("the steps", r.steps, ["open google flights", "type {place} in the where to field", "pick {date}"])
    same("how it was taught", r.taught, "find flights to Tokyo in May")
    b = brain(m)  # a new start: it comes back from the file
    hear(b, "get me flights to Paris in June", recipe="find flights to (place) in (date)")
    same("with other details", b.did, ["open google flights", "type Paris in the where to field", "pick June"])
    same("counted as worked", b.book.recipes[0].worked, 1)
    b = brain(m)
    hear(b, "I need flights to Rome", recipe="find flights to (place) in (date)")
    same("asks for what wasn't said", (b.did, b.said_on_screen[-1]), ([], "When?"))
    hear(b, "sometime in July")
    same("goes on with the answer", b.did, ["open google flights", "type Rome in the where to field", "pick July"])
    b = brain(m)
    hear(b, "I need flights to Rome", recipe="find flights to (place) in (date)")
    hear(b, "scroll down")
    same("another command instead of an answer", (b.did, b.running), (["scroll down"], None))
    b = brain(m, works=lambda c: c != "type Paris in the where to field")
    hear(b, "get me flights to Paris in June", recipe="find flights to (place) in (date)")
    same("stops where a step fails", (b.did[-1], b.running.stuck), ("type Paris in the where to field", True))
    hear(b, "click the destination box")
    hear(b, "write Paris")
    hear(b, "go on", "go on")
    same("goes on after being shown", b.did[-1], "pick June")
    same("does it that way from now on", b.book.recipes[0].steps,
         ["open google flights", "click the destination box", "write {place}", "pick {date}"])
    b = brain(Model(goal="my morning setup", part_0=0.1, part_1=0.9, part_2=0.9))
    for s in ("scroll down", "open Mail", "open the calendar"):
        hear(b, s)
    hear(b, "remember that as my morning setup", "remember")
    same("remembers what was just done", (b.book.recipes[0].goal, b.book.recipes[0].steps),
         ("my morning setup", ["open Mail", "open the calendar"]))
    b = brain(Model(goal="water the plants"))
    hear(b, "let me show you how to water the plants", "show")
    hear(b, "open Mail")
    hear(b, "never mind", "cancel")
    same("nothing saved after cancelling", [r.goal for r in b.book.recipes if "plants" in r.goal], [])
    b = brain(Model(recipe="my morning setup"))
    hear(b, "forget my morning setup", "forget")
    same("forgotten", [r.goal for r in recipes.Book(FOLDER).recipes], ["find flights to {place} in {date}"])
    with open(os.path.join(FOLDER, "broken.json"), "w", encoding="utf-8") as fh:
        fh.write("{not json")
    same("a broken file is left out", len(recipes.Book(FOLDER).recipes), 1)
    b = brain(Model())  # a risky step waits for a yes; the recipe goes on after it
    b.book.recipes = [recipes.Recipe("send the report", ["open Mail", "press send", "open Notes"], {})]

    def risky(command, shot=None, first=None, **_):
        b.did.append(command)
        b.pending = SimpleNamespace(desc="press send") if command == "press send" else None
        return command != "press send"
    b.run = risky
    hear(b, "send the report", recipe="send the report")
    same("waits for a yes", (b.did, b.running.step, b.running.stuck), (["open Mail", "press send"], 2, False))
    b.pending = None
    b.follow(b.running)
    same("goes on after the yes", b.did[-1], "open Notes")
    b = brain(Model())  # the user stops it
    b.book.recipes = [r := recipes.Recipe("send the report", ["open Mail", "press send"], {}, worked=2)]
    b.run = lambda command, shot=None, first=None, **_: b._stop.set()
    hear(b, "send the report", recipe="send the report")
    same("stopped: no fault of the recipe", (r.worked, r.failed, b.running), (2, 0, None))
    return wrong


TALKS = [  # each: what is said, and what must have been carried out by then (None: not checked)
    ("teach, then ask with another place", [
        ("Let me show you how to find cheap flights to Tokyo", []),
        ("open google flights", ["open google flights"]), ("type Tokyo in the where to field", None),
        ("press search", None), ("That's it", None),
        ("Find me cheap flights to Lisbon", ["open google flights", "type Lisbon in the where to field", "press search"])]),
    ("ask without the detail", [
        ("I'm looking for cheap flights", []),
        ("to Madrid", ["open google flights", "type Madrid in the where to field", "press search"])]),
    ("two details", [
        ("Learn how to text Sam that I'm running late", []), ("open Messages", None), ("click on Sam", None),
        ("type I'm running late", None), ("done, save it", None),
        ("Text Maria that the meeting moved to three", ["open Messages", "click on Maria", "type the meeting moved to three"])]),
    ("remember what was just done", [
        ("scroll down", ["scroll down"]), ("open Notes", None), ("make a new note", None), ("type shopping list", None),
        ("Remember that as starting a shopping list", []),
        ("Start a shopping list", ["open Notes", "make a new note", "type shopping list"])]),
    ("not when they ask for more, or for less", [
        ("Let me show you how to copy the mission dates into TextEdit", []), ("select the mission dates", None),
        ("copy them", None), ("open TextEdit", None), ("paste it", None), ("That's it", None),
        ("Copy the launch date into Notes", ["select the launch date", "copy them", "open Notes", "paste it"]),
        ("Copy the address and paste it into TextEdit without the formatting",
         lambda did: did and "select the address" not in did),
        ("copy the title", ["copy the title"])]),
    ("ordinary commands stay ordinary", [
        (c, [c]) for c in ("open Safari", "scroll down", "close this tab", "copy the title", "make the title bold", "go to the second tab",
                           "search the web for hotels in Vienna", "open Notes", "press play", "go back")]),
    ("take a step back, and stop teaching", [
        ("Let me teach you how to tidy my desktop", []), ("open Finder", None), ("open Mail", None),
        ("no, leave that one out", []), ("never mind, forget it", []), ("open Notes", ["open Notes"])]),
    ("forget", [("Forget how to find cheap flights", []), ("Find me cheap flights to Oslo", ["Find me cheap flights to Oslo"])]),
]


def with_jev(repeat: int) -> list[str]:
    import decide
    import run as tests
    screen = "safari_wiki"
    screens = {screen: tests.load_screen(screen)}
    wrong, right = [], 0
    for _ in range(repeat):
        for f in os.listdir(FOLDER):
            os.remove(os.path.join(FOLDER, f))
        b = agent.Brain(decide.Jev(decide.api_key()), tests.NoLog(), env=tests.FakeMac(screens, tests.CASES[0]))
        b.mac.go(screen)
        b.mac.say = lambda text, secs=6.0: None
        did: list[str] = []

        def carry_out(command, shot=None, first=None, **_):
            did.append(command)
            b._after, b._to_page = b.look(fresh=True), None
            return True
        b.run = carry_out
        for name, talk in TALKS:
            b.lesson = b.running = b.pending = b.last = None
            for said, want in talk:
                did.clear()
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    b.hear(said, b.look(fresh=True), final=True)
                bare = [re.sub(r"\W+", " ", d.lower()).strip() for d in did]
                if want is not None and not (want(bare) if callable(want) else bare == [
                        re.sub(r"\W+", " ", w.lower()).strip() for w in want]):
                    wrong.append(f"{name}: «{said}» did {did}, not {want}")
                elif want is not None:
                    right += 1
        kept = [(r.goal, r.steps) for r in b.book.recipes if r.path]
    print(f"with the real model: {right} of {right + len(wrong)} right")
    for goal, steps in kept:
        print(f"  learned: {goal}: {'; '.join(steps)}")
    return wrong


def main() -> int:
    try:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            wrong = offline()
        if wrong:
            print(out.getvalue()[-1500:])
        if "--jev" in sys.argv:
            n = [a for a in sys.argv[1:] if a.isdigit()]
            wrong += with_jev(int(n[0]) if n else 1)
        for w in wrong:
            print("  BAD ", w)
        print(f"{len(wrong)} wrong" if wrong else "Taught once, done again with other details; what went wrong is shown once.")
        return 1 if wrong else 0
    finally:
        shutil.rmtree(FOLDER, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
