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
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import agent  # noqa: E402
import decide  # noqa: E402
from mac_actions import Element, Shot  # noqa: E402


def choice(name: str, p: float = 0.95) -> dict:
    return {"type": "choice", "choice": name, "confidence": p, "probabilities": {name: p}}


def yes(p: float) -> dict:
    return {"type": "noul", "noul": p}


class Mac:
    """A made-up Mac with one link; `opens_at`: the click that opens its page (0: none does)."""

    def __init__(self, opens_at: int):
        self.opens_at, self.clicks, self.sounds = opens_at, 0, []

    def click(self, shot, x, y, button="left", count=1) -> str:
        self.clicks += 1
        return f"Clicked at ({x:.2f}, {y:.2f})."

    def press_keys(self, *a, **k) -> str:
        return "Pressed cmd+c in Notes."

    def sound(self, kind: str) -> bool:
        self.sounds.append(kind)
        return True


class Brain(agent.Brain):
    """The agent with a made-up Mac and model; `fails`: the check's request fails."""

    def __init__(self, mac: Mac, action: str = "click", risky: float = 0.0, fails: bool = False,
                 key: str = "copy"):
        self.mac, self.action, self.risky, self.fails, self.key = mac, action, risky, fails, key
        self.checks, self.memory, self.browsers = 0, agent.Memory(), []
        self.log = SimpleNamespace(save=lambda *a, **k: None)
        self.jev = SimpleNamespace(ask=self.check, last_ms=1.0)
        self._to_page = self._after = self._holds = self.pending = self._heard = None
        self._retries, self._unsure_sound, self.pointer_placed, self._last_key = 0, True, False, None
        self.says_done = 0.05  # what the model says of command_done in a step's own answers
        self.finishes = 0.95   # and of the step finishing the command

    def look(self, fresh: bool = False) -> Shot:
        opened = self.mac.opens_at and self.mac.clicks >= self.mac.opens_at
        els = [Element("text field", "Page", 0.1, 0.1, 0.4, 0.2)] if opened else [
            Element("button", "Open", 0.1, 0.1, 0.4, 0.2)]
        return Shot(None, "", 1470, 956, (0, 0, 1470, 956), [], els, app="Notes",
                    context={"window_title": "Page" if opened else "List"})

    def ask(self, *a, **k) -> tuple:
        return {"action": choice(self.action), "target": choice("Open (button)"), "risky": yes(self.risky),
                "last_step": yes(self.finishes), "steps_needed": {"type": "score", "score": 1 if self.finishes > 0.5 else 4},
                "command_done": yes(self.says_done),
                "shortcut": choice(self.key), "times": choice("1")}, {}

    def must_look(self, *a, **k) -> bool:
        return False

    def check(self, state, questions, images=None) -> dict:
        self.checks += 1
        assert set(questions) == {"command_done", "step_worked"}, questions
        if self.fails:
            raise decide.DecisionError("made up")
        good = 0.95 if self.mac.opens_at and self.mac.clicks >= self.mac.opens_at else 0.05
        return {"command_done": yes(good), "step_worked": yes(good)}


def unsure(mac: Mac, says_done: float) -> Brain:
    """The model doesn't expect the click to be the last step, then says the command is done."""
    b = Brain(mac)
    b.says_done, b.finishes = says_done, 0.2
    return b


CASES = [  # name, brain, (clicks, checks, finished, "not understood" sound)
    ("the click works", lambda: Brain(Mac(1)), (1, 1, True, False)),
    ("the first click does nothing, the second works", lambda: Brain(Mac(2)), (2, 2, True, False)),
    ("no click ever works", lambda: Brain(Mac(0)), (2, 2, False, True)),
    ("a risky click does nothing", lambda: Brain(Mac(0), risky=0.4), (1, 0, True, False)),
    ("copying leaves nothing to see", lambda: Brain(Mac(0), "shortcut"), (0, 0, True, False)),
    ("a paste that shows nothing", lambda: Brain(Mac(0), "shortcut", key="paste"), (0, 2, False, True)),
    ("called done, not surely, and it wasn't", lambda: unsure(Mac(2), 0.83), (2, 2, True, False)),
    ("called done, surely", lambda: unsure(Mac(0), 0.95), (1, 0, True, False)),
    ("the check's request fails", lambda: Brain(Mac(0), fails=True), (1, 1, True, False)),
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


def main() -> int:
    agent.time = SimpleNamespace(time=time.time, sleep=lambda s: None)  # no waiting here
    bad = 0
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
