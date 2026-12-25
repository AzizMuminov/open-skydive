"""A job of a goal in small steps (agent.Brain.in_steps), on a made-up page with made-up picks: what the
decision model picks is done, and nothing else. No network, no screen.

    .venv/bin/python tests/check_steps.py
"""
import os
import sys
import time
from dataclasses import replace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agent  # noqa: E402
import goals  # noqa: E402
import mac_actions  # noqa: E402
from check_goals import Log, Mac, has, same, wrong  # noqa: E402
from mac_actions import MenuItem, Node, Shot, TextLine  # noqa: E402

goals.SETTLE, goals.LATER, goals.MOMENT, goals.GLIDES, goals.LONGEST = 0, (0,), 0.01, 0, 0.15
SEARCH, SUBMIT, BOX = (("AXButton", "Search", .3), ("AXButton", "Submit application", .5),
                       ("AXCheckBox", "I am human", .4))


class Model:
    """Plays the decision model: its picks for one step after the other; the last one goes on."""
    last_ms, sees, boxes, parallel = 1.0, False, False, True

    def __init__(self, *picks: dict):
        self.picks, self.states, self.asked = list(picks), [], []

    def clone(self):
        return self

    def close(self) -> None:
        pass

    def ask(self, state, questions, images=None) -> dict:
        now = {}
        if "action" in questions:
            now = self.picks.pop(0) if len(self.picks) > 1 else self.picks[0]
            self.states.append(state)
            self.asked.append(questions)
        out = {}
        for k, q in questions.items():
            v = now.get(k)
            if q["type"] == "noul":
                out[k] = {"type": "noul", "noul": 0.03 if v is None else v}
            elif q["type"] == "choice":
                p = v if isinstance(v, dict) else {v or "none": 0.95}
                best = max(p, key=p.get)
                assert v is None or set(p) <= set(q["criteria"]), (k, v, list(q["criteria"])[:20])
                out[k] = {"type": "choice", "choice": best, "confidence": p[best], "probabilities": p}
        return out


class Page(Mac):
    """A page in a browser. `then`: what is there after the first click."""

    def __init__(self, *things, then=None, menus=()):
        super().__init__()
        self.things, self.then, self.menus, self.did, self.up = things, then, menus, [], 0.0

    def window_nodes(self, pid=None, beyond=False, letters=0, **_) -> list[Node]:
        out = [Node(0, "AXWebArea", "", "", "https://example.com", (0., .13, 1., 1.))]
        for role, name, top in self.things:
            y = top - self.up
            out.append(Node(1, role, "", name, "0" * (role == "AXCheckBox"), (.4, y, .5, y + .03),
                            far=0 if .13 < y < .97 else 1 if y > .97 else -1, part=(0., .13, 1., 1.)))
        return out

    def front_app(self, was=None) -> tuple:
        return "Safari", 1

    def no_shot(self) -> Shot:
        return Shot(None, "", 1000, 1000, (0, 0, 1000, 1000))

    def app_context(self, pid=None) -> dict:
        return {"window_title": "A page"}

    def menu_items(self, budget=0.0, pid=None) -> list[MenuItem]:
        return list(self.menus)

    def focused_field(self) -> str:
        return "not a text field"

    def click(self, shot, x, y, **_) -> str:
        self.did.append(f"click at {y:.2f}")
        self.things = self.then or self.things
        return "Clicked."

    def scroll_by(self, shot, x, y, across, down) -> str:
        self.did.append("scroll")
        self.up += down
        return "Scrolled."


def work(page: Page, *picks: dict, said: str = "Start the search") -> tuple:
    """One job. Returns whether it is done, what was told of its end, the agent."""
    b = agent.Brain(Model(*picks), Log(), env=page, planner=None)
    b.goal = goals.Goal("find a course", working=True)
    b.goal.jobs.append(goals.Job(said))
    ok = b.in_steps(said, b.near())
    return ok, b.goal.did[-1] if b.goal.did else "", b


def step(action, target: str = "none", **more) -> dict:
    return {"action": action, "target": target, **more}


def picked() -> None:
    page = Page(SEARCH, then=(("AXLink", "Spanish for beginners", .4),))
    ok, _, b = work(page, step("click", "Search (button)"), step("done", command_done=.9))
    same("a click", (ok, page.did), (True, ["click at 0.31"]))
    has("what came of it", str(b.jev.states[-1]["steps_already_done_for_this_command"]),
        "Spanish for beginners")
    page = Page(SEARCH, ("AXLink", "Spanish for beginners", 2.4))
    ok, _, b = work(page, step("click", "Spanish for beginners (link, further down)"), step("done"))
    same("further down", (ok, page.did[0], page.did[-1][:5]), (True, "scroll", "click"))


def waits() -> None:
    page = Page()
    began = time.time()
    ok, end, b = work(page, step("wait"))
    same("a page that never comes", (ok, end, page.did), (False, "stuck", []))
    same("not for ever", time.time() - began < 2, True)
    has("the time is told", str(b.jev.states[-1]["steps_already_done_for_this_command"]), "1. waited",
        "nothing changed")
    # the pick before it can't be done: then it waits, and doesn't click what it had an eye on
    ok, end, b = work(page := Page(SEARCH), step({"menu_command": .5, "wait": .4}, "Search (button)"),
                      step("done", command_done=.9))
    same("next in the row", (ok, page.did), (True, []))
    has("told as a wait", str(b.jev.states[-1]["steps_already_done_for_this_command"]), "waited a moment")


def no_circles() -> None:
    """The same step from the same screen isn't taken twice before something new has come, however often
    the model would pick it."""
    click = step("click", "Search (button)")

    class Stubborn(Model):
        def ask(self, state, questions, images=None):
            if "target" in questions and "Search (button)" not in questions["target"]["criteria"]:
                self.picks = [step("stuck")]
            return super().ask(state, questions, images)

    def stubborn(page: Page) -> tuple:
        b = agent.Brain(Stubborn(click), Log(), env=page, planner=None)
        b.goal = goals.Goal("find a course", working=True)
        b.goal.jobs.append(goals.Job("Start the search"))
        return b.in_steps("Start the search", b.near()), page.did
    same("a button that does nothing", stubborn(Page(SEARCH)), (False, ["click at 0.31"]))

    class Over(Page):  # other words lie in the middle of the button, where the click goes
        def window_nodes(self, pid=None, **k):
            return super().window_nodes(**k) + [Node(1, "AXStaticText", "", "", "Find it here", (.44, .31, .46, .32),
                                                     part=(0., .13, 1., 1.))]
    same("the same with other words lying over it", stubborn(Over(SEARCH)), (False, ["click at 0.31"]))

    class Ticker(Page):  # a number on it runs all the time, so no two looks are the same
        looks = 0

        def window_nodes(self, pid=None, **k):
            self.looks += 1
            return super().window_nodes(**k) + [Node(1, "AXStaticText", "", "", f"{40_000 + self.looks}",
                                                     (.44, .61, .46, .62), part=(0., .13, 1., 1.))]
    ok, did = stubborn(Ticker(SEARCH))
    same("what changes by itself is no new state", (ok, len(did) <= 3), (False, True))

    class Flip(Page):  # back and forth between two screens
        def click(self, shot, x, y, **_):
            self.did.append("click")
            self.things = (SEARCH, BOX) if len(self.did) % 2 else (SEARCH,)
            return "Clicked."
    ok, did = stubborn(Flip(SEARCH))
    same("two screens that lead to each other", (ok, len(did)), (False, 3))


def gets_nowhere() -> None:
    """A calendar whose pages turn for ever: each is another screen, but nothing gets set or chosen."""
    class Calendar(Page):
        def click(self, shot, x, y, **_):
            self.did.append("click")
            self.things = (SEARCH, ("AXLink", f"Month {len(self.did)}", .5))
            return "Clicked."
    secs, goals.NOTHING_S = goals.NOTHING_S, 1.5
    ok, end, _ = work(page := Calendar(SEARCH), step("click", "Search (button)"))
    goals.NOTHING_S = secs
    same("new screens that lead nowhere: the clock ends it", (ok, end, len(page.did) > 2), (False, "stuck", True))


def looks_through() -> None:
    """A long list is looked through once, down and up, and not again and again: a view that shows nothing new is
    no new state."""
    class Scroller(Model):
        def ask(self, state, questions, images=None):
            ways = questions.get("scroll_direction", {}).get("criteria", {})
            self.picks = [step("scroll", scroll_direction="down" if "down" in ways else "up")
                          if "scroll" in questions.get("action", {}).get("criteria", {}) else step("stuck")]
            return super().ask(state, questions, images)

    class Long(Page):
        def scroll_by(self, shot, x, y, across, down):
            self.did.append("down" if down > 0 else "up")
            self.up = min(max(self.up + down, 0.0), 4.0)
            return "Scrolled."
    page = Long(*((("AXLink", f"Hotel {n}", .2 + .1 * n)) for n in range(48)))
    page.up = 2.0  # it begins in the middle of it
    b = agent.Brain(Scroller(), Log(), env=page, planner=None)
    b.goal = goals.Goal("find a hotel", working=True)
    b.goal.jobs.append(goals.Job("Open the hotel by the sea"))
    ok = b.in_steps("Open the hotel by the sea", b.near())
    turns = sum(a != b_ for a, b_ in zip(page.did, page.did[1:]))
    same("down to the end, up to the top, and then it is stuck", (ok, page.did[0], turns, page.up), (False, "down", 1, 0.0))


def astray() -> None:
    """A button that only leads to an advert in another tab, and back it goes: that way isn't taken again, though the
    page looks a little different each time."""
    class Ad(Page):
        n, there = 0, False

        def window_nodes(self, pid=None, beyond=False, letters=0, **_):
            url, name = ("https://ad.example/x", "An offer") if self.there else ("https://a.example/list", f"{self.n} of 9 rooms left")
            return [Node(0, "AXRadioButton", "AXTabButton", "List", "" if self.there else "1", (0., .05, .1, .08)),
                    Node(0, "AXWebArea", "", "", url, (0., .13, 1., 1.)), Node(1, "AXHeading", "", name, "", (.4, .2, .6, .23), part=(0., .13, 1., 1.)),
                    *([] if self.there else [Node(1, "AXButton", "", x, "", (.4, y, .5, y + .03), part=(0., .13, 1., 1.)) for x, y in (("Done", .4), ("Close", .5))])]

        def click(self, shot, x, y, **_):
            self.did.append("tab" if y < .1 else "Done" if y < .45 else "Close")
            self.n += 1
            self.there = self.did[-1] == "Done"
            return "Clicked."

    class Wants(Model):  # the same button each time, as long as it is offered
        def ask(self, state, questions, images=None):
            there = list(questions.get("target", {}).get("criteria", {}))
            t = next((x for x in there if x.startswith("Done")), next((x for x in there if x.startswith("List") and "(tab" in x and page.there), next(
                (x for x in there if x.startswith("Close")), "none")))
            self.picks = [step("click", target=t) if t != "none" and page.did[-1:] != ["Close"] else step("stuck")]
            return super().ask(state, questions, images)
    page = Ad()
    b = agent.Brain(Wants(), Log(), env=page, planner=None)
    b.goal = goals.Goal("find a hotel", working=True)
    b.goal.jobs.append(goals.Job("Narrow the list down to hotels"))
    b.in_steps("Narrow the list down to hotels", b.near())
    same("once to the advert, back, and then another way", page.did, ["Done", "tab", "Close"])

    page = Page(("AXButton", "Done", .4))  # its box is far too big, and something else lies in its middle
    page.window_nodes = lambda *a, **k: [Node(0, "AXWebArea", "", "", "https://a.example/list", (0., .13, 1., 1.)),
                                         Node(1, "AXButton", "", "Done", "", (.4, .6, .8, .85), part=(0., .13, 1., 1.), el="x")]
    page.screenshot = lambda: Shot("a picture", "eA==", 1000, 1000, (0, 0, 1000, 1000))
    page.read_text = lambda img: [TextLine("View deal", .55, .7, .65, .73), TextLine("Done", .41, .62, .45, .65)]
    b = agent.Brain(Model(step("click", target="Done (button)"), step("done")), Log(), env=page, planner=None)
    b.goal = goals.Goal("find a hotel", working=True)
    b.goal.jobs.append(goals.Job("Close the panel"))
    b.in_steps("Close the panel", b.near())
    same("clicked where its name stands", page.did[:1], ["click at 0.64"])


def late() -> None:
    """Back at a list, whose page takes a moment: it still shows the title and the words of the page that it has only just
    left, and the list comes while the model is asked. An answer about that one doesn't count, so it doesn't go back
    once more."""
    class Slow(Page):
        at, there = "post", False

        def window_nodes(self, pid=None, beyond=False, letters=0, **_):
            time.sleep(0.01)  # (the question is on its way by then)
            old = self.at == "post" or not self.there
            return [Node(0, "AXRadioButton", "AXTabButton", "A post" if old else "The list", "1", (0., .05, .1, .08)),
                    Node(0, "AXButton", "", "Go back", "", (.1, .05, .12, .08)),
                    Node(0, "AXWebArea", "", "", f"https://a.example/{self.at}", (0., .13, 1., 1.)),
                    Node(1, "AXLink", "", "A comment" if self.at == "post" else "Related" if old else "Another post", "",
                         (.4, .4, .5, .43), part=(0., .13, 1., 1.))]

        def click(self, shot, x, y, **_):
            self.did.append("back")
            self.at = {"post": "list", "list": "start"}[self.at]
            return "Clicked."

    class Reads(Model):  # what it is told is all that it goes by
        def ask(self, state, questions, images=None):
            if "action" in questions:
                self.picks = [step("done", command_done=.9) if "Another post" in str(state) else step(
                    "click", target=next(x for x in questions["target"]["criteria"] if x.startswith("Go back")))]
                page.there = page.at == "list"
            return super().ask(state, questions, images)
    b = agent.Brain(model := Reads(), Log(), env=(page := Slow()), planner=None)
    b.goal = goals.Goal("read what they say", working=True)
    b.goal.jobs.append(goals.Job("Go back to the list"))
    same("back once, and not further", (b.in_steps("Go back to the list", b.near()), page.did), (True, ["back"]))


def ends() -> None:
    for what, pick, told in (
            ("done is next in the row", step({"menu_command": .5, "done": .4}), "nothing was tried yet"),
            ("only the person", step("click", "I am human (checkbox, off)", proof=.9), agent.NEEDS_PERSON),
            ("an account", step("click", "Search (button)", sign_in=.9), agent.NEEDS_SIGN_IN)):
        ok, end, _ = work(page := Page(SEARCH, BOX), pick)
        same(what, (ok, end or told, page.did), (False, told, []))


def asks_first() -> None:
    ok, end, b = work(page := Page(SUBMIT), step("click", "Submit application (button)", risky=.38))
    same("a yes comes first", (ok, end, page.did, b.pending is not None), (False, "waits for a yes", [], True))


def offered() -> None:
    menus = [MenuItem("View > Reload Page", "cmd+r", enabled=False), MenuItem("View > Stop", "cmd+.")]
    _, _, b = work(Page(SEARCH, menus=menus), step("done"))
    asked = str([q for k, q in b.jev.asked[0].items() if k.startswith("menu_")])
    same("only what can be done", ("View > Stop" in asked, "Reload" in asked), (True, False))


def main() -> int:
    for check in (picked, waits, no_circles, gets_nowhere, looks_through, astray, late, ends, asks_first, offered):
        check()
    print("\n".join(f"BAD  {w}" for w in wrong) or "Small steps: what is picked is done, it waits only so long, "
          "and some steps are the person's.")
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
