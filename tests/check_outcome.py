"""The check after a command's last step (agent.Brain.missed), without your screen or a model.

A made-up screen changes, or doesn't, after each step, and made-up answers play the decision
model. The agent must: stop when the step worked; try again when it did nothing; stop and make its
"not understood" sound when it still didn't work; never try a risky step again; not check a step
that leaves nothing to see; and carry on as before when the check's request fails.

    .venv/bin/python tests/check_outcome.py
"""
import contextlib
import io
import os
import sys
import threading
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import agent  # noqa: E402
import drawn  # noqa: E402
import decide  # noqa: E402
from mac_actions import Element, MenuItem, Shot  # noqa: E402


def choice(name: str, p: float = 0.95) -> dict:
    return {"type": "choice", "choice": name, "confidence": p, "probabilities": {name: p}}


def yes(p: float) -> dict:
    return {"type": "noul", "noul": p}


class Mac:
    """A made-up Mac with one link; `opens_at`: the click that opens its page (0: none does)."""

    def __init__(self, opens_at: int, selected: bool = True):
        self.opens_at, self.clicks, self.sounds = opens_at, 0, []
        self.selected, self.copied = selected, 7  # what is selected can be copied; the clipboard's count

    def click(self, shot, x, y, button="left", count=1) -> str:
        self.clicks += 1
        return f"Clicked at ({x:.2f}, {y:.2f})."

    def press_keys(self, *a, **k) -> str:
        self.copied += self.selected
        return "Pressed cmd+c in Notes."

    def copies(self) -> int:
        return self.copied

    def press_menu(self, item) -> str:
        self.clicks += 1
        return f"Chose {item.path}."

    def sound(self, kind: str) -> bool:
        self.sounds.append(kind)
        return True


class Brain(agent.Brain):
    """The agent with a made-up Mac and model; `fails`: the check's request fails."""

    def __init__(self, mac: Mac, action: str = "click", risky: float = 0.0, fails: bool = False,
                 key: str = "copy"):
        self.reader = drawn.Reader(None)
        self.mac, self.action, self.risky, self.fails, self.key = mac, action, risky, fails, key
        self.checks, self.memory, self.browsers = 0, agent.Memory(), []
        self.log = SimpleNamespace(save=lambda *a, **k: None)
        self.jev = SimpleNamespace(ask=self.check, last_ms=1.0)
        self._to_page = self._after = self._holds = self.pending = self._heard = None
        self._retries, self._unsure_sound, self.pointer_placed, self._last_key = 0, True, False, None
        self._stop = threading.Event()
        self.says_done = 0.05  # what the model says of command_done in a step's own answers
        self.finishes = 0.95   # and of the step finishing the command
        self.looks_done = 0.05  # and in the check, when nothing changed
        self.app, self.late, self.waits = "Notes", False, 0  # late: its page comes with a wait

    def await_page(self, before, new_tab: bool = False, most: float = 0.0) -> None:
        self.waits, self.late = self.waits + 1, False

    def there(self) -> bool:
        return bool(self.mac.opens_at) and self.mac.clicks >= self.mac.opens_at and not self.late

    def look(self, fresh: bool = False) -> Shot:
        opened = self.there()
        els = [Element("text field", "Page", 0.1, 0.1, 0.4, 0.2)] if opened else [
            Element("button", "Open", 0.1, 0.1, 0.4, 0.2)]
        return Shot(None, "", 1470, 956, (0, 0, 1470, 956), [], els, app=self.app,
                    context={"window_title": "Page" if opened else "List"},
                    menus=[MenuItem("View > Reload Page", "")])

    def ask(self, *a, **k) -> tuple:
        return {"action": choice(self.action), "target": choice("Open (button)"), "risky": yes(self.risky),
                "last_step": yes(self.finishes), "steps_needed": {"type": "score", "score": 1 if self.finishes > 0.5 else 4},
                "command_done": yes(self.says_done), "menu_0": choice("View > Reload Page"),
                "shortcut": choice(self.key), "times": choice("1")}, {}

    def must_look(self, *a, **k) -> bool:
        return False

    def check(self, state, questions, images=None) -> dict:
        self.checks += 1
        assert set(questions) == {"command_done", "step_worked"}, questions
        if self.fails:
            raise decide.DecisionError("made up")
        good = 0.95 if self.there() else 0.05
        return {"command_done": yes(max(good, self.looks_done)), "step_worked": yes(good)}


def unsure(mac: Mac, says_done: float) -> Brain:
    """The model doesn't expect the click to be the last step, then says the command is done."""
    b = Brain(mac)
    b.says_done, b.finishes = says_done, 0.2
    return b


def on_a_page(opens_at: int, late: bool = False) -> Brain:
    """The button is on a web page, and its page may come a moment late."""
    b = Brain(Mac(opens_at))
    b.app, b.late = "Safari", late
    return b


def reload(looks_done: float) -> Brain:
    """A menu command after which the screen is as it was."""
    b = Brain(Mac(0), "menu_command")
    b.looks_done = looks_done
    return b


CASES = [  # name, brain, (clicks, checks, finished, "not understood" sound)
    ("the click works", lambda: Brain(Mac(1)), (1, 1, True, False)),
    ("the first click does nothing, the second works", lambda: Brain(Mac(2)), (2, 2, True, False)),
    ("no click ever works", lambda: Brain(Mac(0)), (2, 2, False, True)),
    ("a risky click does nothing", lambda: Brain(Mac(0), risky=0.4), (1, 0, True, False)),
    ("copying leaves nothing to see", lambda: Brain(Mac(0), "shortcut"), (0, 0, True, False)),
    ("a copy with nothing selected", lambda: Brain(Mac(0, selected=False), "shortcut"), (0, 0, False, True)),
    ("a paste that shows nothing", lambda: Brain(Mac(0), "shortcut", key="paste"), (0, 2, False, True)),
    ("called done, not surely, and it wasn't", lambda: unsure(Mac(2), 0.83), (2, 2, True, False)),
    ("called done, surely", lambda: unsure(Mac(0), 0.95), (1, 0, True, False)),
    ("the check's request fails", lambda: Brain(Mac(0), fails=True), (1, 1, True, False)),
    ("a page loaded again, from the menu", lambda: reload(0.6), (1, 1, True, False)),
    ("a menu command that isn't what was asked", lambda: reload(0.05), (2, 2, False, True)),
    ("a button on a web page", lambda: on_a_page(1), (1, 1, True, False)),
    ("a button whose page comes late: a second look, not a second click",
     lambda: on_a_page(1, late=True), (1, 2, True, False)),
    ("a button on a web page that does nothing", lambda: on_a_page(0), (2, 4, False, True)),
]


def second_step(typing: float) -> str | None:
    """After switching to Notes for 'quit notes', what the agent does next without asking again,
    when the model named 'quit notes' as words to type and typing itself was this likely."""
    def screen(app: str, focus: str) -> Shot:
        return Shot(None, "", 1470, 956, (0, 0, 1470, 956), [], [], app=app, focus=focus,
                    context={"window_title": app})
    a = {"action": {"type": "choice", "choice": "open_app", "confidence": 0.9,
                    "probabilities": {"open_app": 0.9 - typing, "type_text": typing}},
         "app": choice("Notes"), "text": choice("quit notes"), "risky": yes(0.0),
         "steps_needed": {"type": "score", "probabilities": {"2": 1.0}}}
    then = Brain(Mac(0)).then_step(a, "switch_app_then_act", screen("Safari", "not a text field"), None,
                                   screen("Notes", "a text field (note)"), "quit notes", ["open Notes"])
    return then and then[0]


NOTE = ("Nile and Amazon: which one is longer? The Nile: 7,088 km. The Amazon: 6,400 km, by some "
        "reports 7,062 km. Both lengths are from their Wikipedia articles.")
SEEN = [  # a text that was typed, the lines before and after, whether it is plain that it is there
    ("the words are there", "Rome", ["Berlin"], ["Berlin", "Rome"], True),
    ("other words are there", "Rome", ["Berlin"], ["Berlin", "Room"], False),
    ("a long text, one word misread, its top out of view", NOTE, ["Untitled"],
     ["The Nile: 7,088 km. The Amazon: 6,400 krn, by some", "reports 7,062 km. Both lengths are from",
      "their Wikipedia articles."], True),
    ("a long text that didn't come", NOTE, ["Untitled"], ["Untitled", "The Nile is a river in Africa"], False),
    ("most of it was there before, and nothing came", NOTE, [NOTE.replace("7,088", "6,650")],
     [NOTE.replace("7,088", "6,650")], False),
    ("it took the place of one like it", NOTE, [NOTE[:90]], [NOTE.replace("one", "ore")], True),
]


def seen(text: str, before: list[str], after: list[str]) -> bool:
    """Whether agent.took_effect finds a typed text on the screen."""
    def screen(lines: list[str]) -> SimpleNamespace:
        return SimpleNamespace(app="TextEdit", focus="a text field", lines=[SimpleNamespace(text=t) for t in lines])
    return agent.took_effect("type_text", "", {"words": text}, screen(before), screen(after))


def main() -> int:
    agent.time = SimpleNamespace(time=time.time, sleep=lambda s: None)  # no waiting here
    agent.COPIED_S = 0.05
    bad = 0
    for name, text, before, after, want in SEEN:
        got = seen(text, before, after)
        bad += got != want
        print(f"  {'ok  ' if got == want else 'BAD '} typed: {name}: {'there' if got else 'not sure'}")
    for typing, want in ((0.0, None), (0.4, "type_text")):
        got = second_step(typing)
        bad += got != want
        print(f"  {'ok  ' if got == want else 'BAD '} words to type after switching apps, typing "
              f"{typing:.0%} likely: {got or 'asks again'}")
    for name, make, want in CASES:
        b, out = make(), io.StringIO()
        with contextlib.redirect_stdout(out):
            ok = b.run("open it")
        got = (b.mac.clicks, b.checks, ok, "not understood" in b.mac.sounds)
        bad += got != want
        print(f"  {'ok  ' if got == want else 'BAD '} {name}: {got[0]} click(s), {got[1]} check(s), "
              f"{'finished' if got[2] else 'stopped'}" + ("" if got == want else f"; expected {want}\n{out.getvalue()}"))
    if bad:
        print(f"{bad} wrong")
        return 1
    print("What didn't work is tried once more, then another way; risky steps never are.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
