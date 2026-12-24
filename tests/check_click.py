"""Where the agent clicks a link (agent.click_point), how far it scrolls, and how it scrolls until
something is in view (agent.Brain.scroll_until), without your screen.

A link's outline can hold several lines of text and the empty space beside them. A click in that
space does nothing, so a link with several lines is clicked on its title. How far to scroll is
one of four levels, from a few lines to several screens. "Scroll until you see the prices" goes on
screen by screen, on a made-up page, until they are there, the page ends or the user says stop. No
decision model, nothing on the screen.

    .venv/bin/python tests/check_click.py
"""
import os
import sys
import threading
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import agent  # noqa: E402
from mac_actions import Shot, TextLine  # noqa: E402

W, H = 1470.0, 956.0  # the points below are on a screen of this size


def line(text: str, left: float, top: float, right: float, bottom: float) -> TextLine:
    return TextLine(text, left / W, top / H, right / W, bottom / H, [])


def target(name: str, kind: str, left: float, top: float, right: float, bottom: float):
    return agent.Target(f"{name} ({kind})", kind, (left / W, top / H, right / W, bottom / H))


SITE = line("Wikipedia", 191, 298, 245, 312)
ADDRESS = line("https://en.wikipedia.org \u203a wiki \u203a Apollo_11", 191, 313, 412, 329)
TITLE = line("Apollo 11", 168, 340, 244, 360)
SNIPPET = line("Apollo 11 (July 16-24, 1969) was the American spaceflight that first landed", 168, 368, 700, 384)
# a Google result as read on a real page: the outline's middle, (290, 329), opened nothing
GOOGLE = target("Apollo 11 Wikipedia https://en.wikipedia.org \u203a wiki \u203a Apollo_11", "link", 168, 298, 412, 360)
HEADLINE = [line("How three people went to the", 100, 200, 400, 220), line("Moon and came back", 100, 224, 290, 244)]

CASES = [  # name, target, the screen's lines, the line it must be clicked on (None: its middle)
    ("a Google result", GOOGLE, [SITE, ADDRESS, TITLE, SNIPPET], TITLE),
    ("the same, its title misread", GOOGLE, [SITE, ADDRESS, line("Apolo 1l", 168, 340, 244, 360)], ADDRESS),
    ("a headline over two lines", target("How three people went to the Moon and came back", "link", 100, 200, 400, 244),
     HEADLINE, HEADLINE[0]),
    ("a link of one line", target("Images", "link", 300, 150, 360, 170), [line("Images", 302, 152, 358, 168)], None),
    ("a picture without text", target("Apollo 11 on the pad", "link", 300, 150, 500, 300), [], None),
    ("a button with two lines", target("Save As...", "button", 300, 150, 400, 200),
     [line("Save", 320, 155, 380, 172), line("As...", 320, 176, 380, 194)], None),
]

SCROLLS = [  # what is said, how likely each level is (as Jev answered), how many times; the lines
    ("scroll down", (0.39, 0.28, 0.33, 0.0), 1, 8), ("scroll down a little", (0.99, 0.01, 0.0, 0.0), 1, 3),
    ("scroll down one screen", (0.0, 0.01, 0.99, 0.0), 1, 15),
    ("scroll down three screens", (0.0, 0.01, 0.07, 0.92), 3, 45),
    ("scroll down a long way", (0.0, 0.0, 0.01, 0.99), 1, 40), ("scroll down twice", (0.2, 0.6, 0.2, 0.0), 2, 16),
]


def scrolled(levels: tuple, times: int) -> int:
    """The lines agent.Brain scrolls with these answers."""
    def choice(x: str) -> dict:
        return {"type": "choice", "choice": x, "confidence": 0.9, "probabilities": {x: 0.9}}
    brain, lines = agent.Brain.__new__(agent.Brain), []
    brain.mac = SimpleNamespace(scroll=lambda shot, fx, fy, way, n: lines.append(n))
    brain.scroll_spot = lambda *a: (0.5, 0.5)
    brain.plan("scroll", {"scroll_direction": choice("down"), "times": choice(str(times)), "scroll_amount": {
        "type": "score", "score": 1.0, "probabilities": {str(i): p for i, p in enumerate(levels)}}},
        "", [], Shot(None, "", int(W), int(H), (0, 0, W, H)))[0]()
    return lines[0]


class Page:
    """A made-up page with the prices on one of its screens, and the agent on it. `sure`: how sure
    the model is, by the words there, that a screen shows them; `picture`: and by the picture;
    `shows`: the screen on which the result of the goal's job is there."""

    def __init__(self, screens: int, prices: int, at: int = 1, sure: tuple = (0.05, 0.95),
                 picture: tuple = (0.05, 0.95), goal=None, stop_at: int = 0, shows: int = 0):
        self.screens, self.prices, self.at, self.stop_at = screens, prices, at, stop_at
        self.moves, self.asked, self.sure, self.picture = 0, 0, sure, picture
        self.brain = b = agent.Brain.__new__(agent.Brain)
        b.mac, b.look, b.goal = SimpleNamespace(scroll_by=self.scroll_by), self.look, goal
        b.jev, b._stop = SimpleNamespace(ask=self.ask, sees=True), threading.Event()
        b.holds = lambda statement, shot, enough: self.at == shows

    def look(self, fresh: bool = False) -> Shot:
        words = [f"part {self.at}", "Prices: 14 euros" if self.at == self.prices else "nothing here"]
        return Shot(None, "", int(W), int(H), (0, 0, W, H), [
            line(x, 100, 100 + 100 * n, 400, 120 + 100 * n) for n, x in enumerate(words)], app="Safari")

    def scroll_by(self, shot, x, y, right, down) -> None:
        self.at = min(self.screens, max(1, self.at + (1 if down > 0 else -1)))
        self.moves += 1
        if self.moves == self.stop_at:
            self.brain._stop.set()

    def ask(self, state, questions, images=None) -> dict:
        self.asked += 1
        there = any("Prices" in x for x in state["on_screen"])
        return {"in_view": {"type": "noul", "noul": (self.picture if images else self.sure)[there]}}

    def run(self, way: str = "down") -> tuple:
        said = self.brain.scroll_until(PRICES, self.look(), (0.5, 0.5), way)
        return self.moves, self.at, "stopped" if said.startswith("stopped") else "there"


def at_work(command: str = "", until: str = "") -> SimpleNamespace:
    return SimpleNamespace(working=True, passed=[], open=SimpleNamespace(command=command, until=until))


PRICES = "scroll until you see the prices"
UNTIL = [  # name, the page, which way; (scrolls, the screen it is at, what came out)
    ("two screens further down", lambda: Page(5, 3), "down", (2, 3, "there")),
    ("in view already", lambda: Page(5, 1), "down", (0, 1, "there")),
    ("further up", lambda: Page(5, 2, at=4), "up", (2, 2, "there")),
    ("not on the page", lambda: Page(4, 0), "down", (4, 4, "stopped")),
    ("on a page without an end", lambda: Page(99, 0), "down", (agent.MOST_SCREENS,) + (
        agent.MOST_SCREENS + 1, "stopped")),
    ("the words leave it open, the picture shows it", lambda: Page(5, 3, sure=(0.3, 0.4)), "down",
     (2, 3, "there")),
    ("a link to it, by the words not surely", lambda: Page(3, 0, sure=(0.4, 0.4)), "down",
     (3, 3, "stopped")),
    ("a stop on the way", lambda: Page(9, 0, goal=at_work(), stop_at=2), "down", (2, 3, "stopped")),
    ("a job whose result isn't there yet", lambda: Page(6, 0, sure=(0.9, 0.9), shows=4, goal=at_work(
        PRICES, "All the prices can be read")), "down", (3, 4, "there")),
    ("a job of two commands: its result comes later", lambda: Page(6, 3, goal=at_work(
        PRICES + " and copy them", "The prices are in the note")), "down", (2, 3, "there")),
]


def until() -> int:
    """How many of them scrolled wrong."""
    agent.time = SimpleNamespace(time=time.time, sleep=lambda s: None)  # no waiting here
    bad = 0
    for name, make, way, want in UNTIL:
        got = make().run(way)
        bad += got != want
        print(f"  {'ok  ' if got == want else 'BAD '} until it is in view, {name}: {got[0]} scrolls, "
              f"{got[2]}" + (f"; expected {want}" if got != want else ""))
    goal = at_work()
    Page(5, 4, goal=goal).run()  # the language model reads the screens passed: the 2nd and the 3rd
    ok = [x.split(":")[0] for x in goal.passed] == ["Passed on the way"] * 2 and all(
        f"part {n}" in x for n, x in enumerate(goal.passed, 2))
    print(f"  {'ok  ' if ok else 'BAD '} during a goal, the words of the screens on the way are kept")
    for sure, want in ((0.3, "lines"), (0.5, "until")):  # said what to look for, or only which way
        page, answers = Page(5, 3), {"scroll_direction": {"type": "choice", "choice": "down", "confidence": 0.9,
                                                          "probabilities": {"down": 0.9}},
                                     "scroll_to": {"type": "noul", "noul": sure}}
        desc = page.brain.plan("scroll", answers, "", [], page.look())[3]
        ok = ok and want in desc
        print(f"  {'ok  ' if want in desc else 'BAD '} something to look for, {sure:.0%} sure: {desc}")
    return bad + (not ok)


def main() -> int:
    bad = until()
    for said, levels, times, want in SCROLLS:
        got = scrolled(levels, times)
        bad += got != want
        print(f"  {'ok  ' if got == want else 'BAD '} {said}: {got} lines" + (f", not {want}" if got != want else ""))
    for name, t, lines, on in CASES:
        got = agent.click_point(t, lines)
        want = on.center if on else t.center
        ok = max(abs(a - b) for a, b in zip(got, want)) < 1e-9
        bad += not ok
        where = f"on \u00ab{on.text}\u00bb" if on else "in the middle"
        print(f"  {'ok  ' if ok else 'BAD '} {name}: ({got[0] * W:.0f}, {got[1] * H:.0f}), {where}")
    if bad:
        print(f"{bad} wrong")
        return 1
    print("Links with several lines are clicked on their text, everything else in the middle; scrolls "
          "go as far as said, or until what was named is in view.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
