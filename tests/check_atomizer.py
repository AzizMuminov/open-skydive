"""Jobs of a goal by a recipe (book.py, atomizer.py), on a made-up page with made-up picks: the recipe is
the whole question, one pick does all its moves, and nothing goes on after a surprise. No network, no
screen. The recipe is one that the app doesn't have, as nothing in the engine may know a kind of work.

    python tests/check_atomizer.py
"""
import datetime
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agent  # noqa: E402
import atomizer  # noqa: E402
import book  # noqa: E402
import eyes  # noqa: E402
import goals  # noqa: E402
import mac_actions  # noqa: E402
from check_goals import Log, Mac, has, same, wrong  # noqa: E402
from mac_actions import Node, Shot  # noqa: E402

atomizer.AGAIN_S = atomizer.STEADY = atomizer.A_MOMENT = 0.001
atomizer.THERE_S = atomizer.LIST_S = atomizer.EFFECT_S = 0.05
atomizer.PATIENCE, atomizer.REST_S = 0.6, 0.01
goals.GLIDES = goals.SETTLE = 0
TABLES = {
    "any page/context": {"context": ["Any page."]},
    "any page/read_it": {"says": "read it at {at}", "for": "reads it", "options": {
        "go": {"when": "another tab is in front", "do": ["go to {at}"]},
        "read": {"when": "it is there", "do": ["read"], "ends": True}}},
    "any page/read_all": {"says": "read all at {at}", "for": "reads it", "look_for": {"there": {"ask": "Is it all there?"}}, "options": {
        "go": {"when": "another tab is in front", "do": ["go to {at}"]},
        "read": {"when": "it is there", "needs": "there", "else": "wait", "do": ["read"], "ends": True}}},
    "websites/context": {"context": ["It is in a browser."]},
    "websites/food/find_table": {
        "says": "find a table in {city} on {date}[ for {people}]", "for": "looks for a free table",
        "blanks": {"city": "a city", "date": "a day like 2027-05-31", "people": "text"},
        "look_for": {"right": {"ask": "Do the fields hold {city} and {date}?"},
                     "form": {"ask": "Where is the form?", "one_of": ["open", "not here"]}}},
    "websites/food/tables/find_table": {
        "at": "tables.example", "context": ["The list takes a moment."],
        "options": {
            "open": {"when": "another page is in front", "do": ["open {at}"]},
            "fill": {"when": "more than one is missing", "do": ["city", "date"]},
            "city": {"when": "{city} isn't in yet", "do": ["click «City» (text field)", "type {city}", "pick «{city}, *» (entry)"]},
            "people": {"when": "it isn't for {people}", "do": ["click «People» (button)"]},
            "date": {"when": "{date} isn't set", "do": ["click «Day» (button) unless «Next month» (button)", "day {date}"]},
            "month": {"when": "the calendar shows earlier days", "do": ["click «Next month» (button)"], "times": True},
            "start": {"when": "all is right", "needs": "right", "do": ["click «Find» (button)"], "ends": True}}}}
CALL = "find_table(at='tables.example', city='Rome', date='2027-03-05')"


class Form(Mac):
    """A page with a field that brings a list, a calendar, and a button that opens a new tab."""

    def __init__(self, towns=("Rome, Italy", "Romeo, Michigan"), lies_over="", months=("March",), opens=True, slow=0,
                 silent=0):
        super().__init__()
        self.tabs, self.front, self.typed, self.did = ["Start Page"], 0, "", []
        self.city, self.day, self.cursor, self.cal, self.month = "Oslo", "", False, False, 0
        self.towns, self.lies_over, self.months, self.opens = towns, lies_over, months, opens
        self.slow, self.coming = slow, 0  # so many looks until a page that was opened is there
        self.silent = silent              # and so many at which the page doesn't answer

    def window_nodes(self, pid=None, beyond=False, letters=0, **_):
        out = [Node(1, "AXRadioButton", "AXTabButton", t, "1" if i == self.front else "",
                    (.1 * i, .05, .1 * i + .09, .08)) for i, t in enumerate(self.tabs)]
        title, page = self.tabs[self.front], []
        self.coming = max(0, self.coming - 1)
        title = "" if self.coming else title
        if title == "Tables":
            page = [("AXTextField", "City", self.city if not self.typed else self.typed, .3), ("AXButton", "People", "", .35),
                    ("AXButton", f"Day {self.day}".strip(), "", .4), ("AXButton", "Find", "", .9)]
            page += [("AXMenuItem", t, "", .5 + .04 * i) for i, t in enumerate(self.towns)] if self.typed else []
            if self.cal:
                page += [("AXButton", "Next month", "", .45)] + [
                    ("AXButton", f"Friday, {self.months[self.month]} {d}, 2027", "", .5 + .004 * d) for d in (5, 12, 19)]
        elif title.startswith("Free"):
            page = [("AXLink", "Da Mario, 19:30", "", .3)]
        if title == "Tables" and self.silent:
            self.silent -= 1
            out = mac_actions.Nodes([*out, Node(1, "AXWebArea", "", "", "https://www.tables.example/", (0., .13, 1., 1.))])
            out.unknown = ((0., .13, 1., 1.),)  # the browser's own row, and nothing of the page
            return out
        url = {"Tables": "https://www.tables.example/"}.get(title, "https://www.tables.example/free" if page else "")
        if url:
            out.append(Node(1, "AXWebArea", "", "", url, (0., .13, 1., 1.)))
            out += [Node(2, r, "", n, v, (.4, y, .6, y + .03), cursor=n == "City" and self.cursor, part=(0., .13, 1., 1.))
                    for r, n, v, y in page]
        return out

    def front_app(self, was=None):
        return "Safari", 1

    def no_shot(self):
        return Shot(None, "", 1000, 1000, (0, 0, 1000, 1000))

    def app_context(self, pid=None):
        return {"window_title": self.tabs[self.front]}

    def menu_items(self, budget=0.0, pid=None):
        return []

    def screenshot(self):
        return Shot("a picture", "eA==", 1000, 1000, (0, 0, 1000, 1000))

    def read_text(self, img):
        return [mac_actions.TextLine(*x) for x in (("City", .4, .3, .6, .33), ("Find a table now", .4, .9, .6, .93),
                                                   ("Tables", .1, .05, .2, .08))]

    def focused_field(self):
        return "a text field: typed text goes there"

    def field_now(self):
        return ("City", self.typed or self.city) if self.cursor else None

    def on_top(self, shot, x, y):
        return mac_actions.Element("button", self.lies_over, .45, .88, .55, .96) if self.lies_over and y > .85 else None

    def fill(self, text, instead=False):
        self.did.append(f"type {text}")
        self.typed = text
        return "Typed."

    def type_text(self, text):
        self.did.append(f"type {text}")
        self.address = text
        return "Typed."

    def press_keys(self, keys):
        if keys == "return":
            self.coming = self.slow
            self.tabs.append("Tables")
            self.front = len(self.tabs) - 1
        return "Pressed."

    def click(self, shot, x, y, *_, **__):
        if y < .1:
            self.front = int(x / .1)
            self.did.append(f"tab {self.tabs[self.front]}")
            return "Clicked."
        silent, self.silent = self.silent, 0  # (a click finds what is there, told or not)
        n = next(n for n in self.window_nodes() if n.depth == 2 and n.box[1] <= y <= n.box[3])
        self.silent = silent
        self.did.append(f"click {n.name}")
        self.cursor = n.name == "City"
        if n.role == "AXMenuItem":
            self.city, self.typed, self.cal = n.name, "", True
        elif n.name.startswith("Day"):
            self.cal = True
        elif n.name == "Next month":
            self.month = min(self.month + 1, len(self.months) - 1)
        elif n.name.startswith("Friday"):
            self.day, self.cal = n.name, False
        elif n.name == "Find" and self.opens:
            self.tabs.append("Free tables")
            self.front = len(self.tabs) - 1
        return "Clicked."


class Model:
    """Plays the decision model. picks: the next option each time; answers: to any other question."""
    last_ms, sees, boxes, parallel = 1.0, False, False, True

    def __init__(self, *picks, **answers):
        self.picks, self.answers, self.calls = list(picks), answers, []

    def clone(self):
        return self

    def close(self):
        pass

    def ask(self, state, questions, images=None):
        self.calls.append((state, questions))
        out = {}
        for k, q in questions.items():
            v = self.answers.get(k)
            if k == "next":  # its page isn't there yet: it opens it; a way that isn't offered can't be picked
                there = q["criteria"]
                v = "open" if "open" in there else self.picks.pop(0) if self.picks and (
                    isinstance(self.picks[0], dict) or self.picks[0] in there) else "stuck"
            if q["type"] == "noul":
                out[k] = {"type": "noul", "noul": 0.03 if v is None else v}
            else:
                p = v if isinstance(v, dict) else {v or list(q["criteria"])[0]: 0.95}
                assert set(p) <= set(q["criteria"]), (k, p, list(q["criteria"]))
                best = max(p, key=p.get)
                out[k] = {"type": "choice", "choice": best, "confidence": p[best], "probabilities": p}
        return out


def brain(page, model, *calls):
    folder = tempfile.mkdtemp()
    for path, body in TABLES.items():
        os.makedirs(os.path.join(folder, os.path.dirname(path)), exist_ok=True)
        with open(os.path.join(folder, path + ".json"), "w") as f:
            json.dump(body, f)
    b = agent.Brain(model, Log(), env=page, planner=None)
    b.cook = book.Book(folder, "/none")
    b.goal = goals.Goal("dinner in Rome", working=True)
    b.goal.plan = [goals.Job(str(b.cook.call(c)), raw=c, call=b.cook.call(c)) for c in calls or (CALL,)]
    return b


def work(page, model, *calls):
    b = brain(page, model, *calls)
    while b.goal.plan and not b.pending:
        b.by_recipe(b.goal, b._after)
    return b


def in_one_go():
    page, model = Form(towns=("Rome, Italy",)), Model("fill", "start", look_right=.9)
    b = work(page, model)
    same("the whole form with one pick", page.did, ["type tables.example", "click City", "type Rome", "click Rome, Italy",
                                                    "click Friday, March 5, 2027", "click Find"])
    same("done, with three questions", (b.goal.jobs[0].worked, len(model.calls)), (True, 3))
    state, q = model.calls[1]
    has("the prompt has the recipe's context", str(state["good_to_know"]), "in a browser", "takes a moment")
    has("and the goal in one line", state["the_goal"], "dinner in Rome", "nothing but the job")
    same("its options are the question", list(q["next"]["criteria"])[:3], ["fill", "city", "date"])
    has("with the details in them", q["next"]["criteria"]["city"], "Rome isn't in yet", "type Rome")
    same("and it asks what the recipe looks for", "look_right" in q and q["look_form"]["criteria"], {"open": None, "not here": None})
    same("no detail, no option", "people" in q["next"]["criteria"], False)
    has("what it found is told next", str(model.calls[2][0]["found_before"]), "Where is the form", "open")
    has("the tab is labelled", b.goal.tabs[-1], "tables.example/free", "find a table in Rome")


def several_fit():
    page = Form(towns=("Rome, Italy", "Rome, Georgia"))
    work(page, model := Model("city", "date", "start", which="Rome, Georgia", look_right=.9))
    has("which one is the model's pick", str(page.did), "click Rome, Georgia")
    same("asked with nothing but these", list(model.calls[2][1]["which"]["criteria"]), ["Rome, Italy", "Rome, Georgia", "none"])


def surprises():
    page = Form(towns=("Rome, Italy",), months=("January", "February", "March"))
    b = work(page, model := Model("fill", "month", "date", "start", times="2", look_right=.9))
    has("the day isn't there: it stops and says so", model.calls[2][0]["the_last_step"], "stopped at «date»", "doesn't show Friday, March 5, 2027")
    same("on by as many months as the model says", page.did.count("click Next month"), 2)
    same("and it comes to an end", b.goal.jobs[0].worked, True)
    page = Form(towns=("Rome, Italy",), lies_over="Accept all cookies")
    b = brain(page, model := Model("fill", "start", "other", look_right=.9, action="stuck"))
    b.by_recipe(b.goal, None)
    state, q = model.calls[3]
    has("something lies over it", state["the_last_step"], "«Accept all cookies» lies over it")
    same("a way that led nowhere isn't offered there again", "start" in q["next"]["criteria"], False)
    has("a small step goes on from there, with what was done",
        str(model.calls[4][0]["steps_already_done_for_this_command"]), "fill: done", "lies over it")
    same("stuck is told", (b.goal.jobs[0].worked, "stuck" in b.goal.jobs[0].did), (False, True))


def slow_pages():
    page = Form(towns=("Rome, Italy",), slow=6)
    b = work(page, Model("fill", "start", look_right=.9))
    same("a page that takes a while is opened once", (page.did.count("type tables.example"), b.goal.jobs[0].worked), (1, True))
    page = Form(slow=10 ** 6)
    b = work(page, Model("wait", "wait"))
    same("one that never comes, too", (page.did.count("type tables.example"), b.goal.jobs[0].worked), (1, False))


def no_circles():
    page = Form(towns=("Rome, Italy",), opens=False)  # a button that does nothing
    b = work(page, Model("fill", *["start"] * 50, look_right=.9))
    same("whatever is picked, it comes to an end", (page.did.count("click Find"), b.goal.jobs[0].worked), (1, False))


def not_known():
    """What a page doesn't tell by name isn't nothing: it is read from the picture, as a person sees it."""
    b = brain(Form(silent=10 ** 6), Model())
    b.mac.tabs, b.mac.front = ["Start Page", "Tables"], 1
    shot = b.near(quick=True)
    same("the words of the page, not the browser's", [t.name for t in shot.things if t.drawn], ["City", "Find a table now"])
    same("a recipe's thing by its words", [t.name for t in atomizer.find("«Find» (button)", shot.things)], ["Find a table now"])
    b.mac.silent = 0
    named = b.near(quick=True)
    same("the same page once by its names and once from a picture: nothing has changed",
         (eyes.came(*eyes.alike(named, shot)), eyes.same(*eyes.alike(shot, named))), (eyes.NOTHING, True))
    b.mac.silent = 10 ** 6
    lit = b.near(quick=True)
    lit.letters[0].name = "City ("
    same("a light behind some words adds a sign to them: nothing has changed",
         (eyes.came(*eyes.alike(shot, lit)), eyes.same(*eyes.alike(shot, lit))), (eyes.NOTHING, True))
    b.mac.read_text = lambda img: [
        mac_actions.TextLine("City", .4, .3, .6, .33), mac_actions.TextLine("1008", .1, .3, .2, .33, sure=.3),
        mac_actions.TextLine("Rome is full", .4, .4, .6, .43)]
    later = b.near(quick=True)
    same("two pictures of it: their words count, and what can't be read is none", eyes.came(*eyes.alike(shot, later)),
         "new: Rome is full")
    page = Form(towns=("Rome, Italy",), silent=5)
    b = work(page, Model("fill", "start", look_right=.9))
    same("and the job goes on by names once they are there", (page.did.count("type tables.example"), b.goal.jobs[0].worked), (1, True))

    other = CALL.replace("tables.example", "elsewhere.example")
    b = brain(Form(), model := Model("wait", leave=.9), CALL, other, CALL.replace("Rome", "Bern"))
    b.by_recipe(b.goal, None)
    b.mac.tabs, b.mac.front = ["Start Page", "Tables"], 1
    b.atomizer.tabs.belongs(b.atomizer.tabs.see(b.near(quick=True)), "tables.example", str(b.cook.call(CALL)))
    has("a small step is told what a tab holds, too", str([e.label for e in b.near().elements]), "Tables, holds «find a table in Rome")
    b = brain(Form(), model := Model("wait", leave=.9), CALL, other, CALL.replace("Rome", "Bern"))
    b.by_recipe(b.goal, None)
    has("what could go on meanwhile is told", str(model.calls[1][0]), "at elsewhere.example")
    same("the other site goes on, and jobs for one site keep their order", [j.command for j in b.goal.plan], [
        str(b.cook.call(c)) for c in (other, CALL, CALL.replace("Rome", "Bern"))])

    def shot(*row, page="", drawn=False):
        s = Shot(None, "", 1000, 1000, (0, 0, 1000, 1000))
        s.things = [eyes.Thing(title, "tab", "", (.1 * i, .05, .1 * i + .09, .08), own=True, el=el,
                               state="in front" if front else "") for i, (el, title, front) in enumerate(row)]
        s.page, s.drawn = page, drawn
        return s
    tabs, call = atomizer.Tabs(), b.cook.call(CALL)
    tabs.see(shot((1, "Start Page", 0), (2, "Tables", 1), page="https://www.tables.example/"))
    tabs.belongs(tabs.see(shot((1, "Start Page", 0), (2, "Tables", 0), (3, "Untitled", 1))), call.at, str(call))
    tabs.see(shot((1, "Start Page", 0), (2, "Hotels", 0), (3, "ROM, 3/5", 0), (4, "Start Page", 1)))
    same("a tab stays with its job, whatever its title and the tabs beside it become", tabs.of("tables.example"), [2])
    tabs.belongs(tabs.see(shot((1, "Start Page", 0), (2, "Hotels", 0), (3, "ROM, 3/5", 0), (4, "Tables", 1))), call.at)
    tabs.belongs(tabs.see(shot((1, "Start Page", 0), (2, "Hotels", 0), (3, "ROM, 3/5", 0), (4, "Tables", 0), (5, "BRN", 1))),
                 call.at, str(b.cook.call(CALL.replace("Rome", "Bern"))))
    same("a job that goes on in another tab has left the one it opened", tabs.of("tables.example"), [2, 4])
    s = shot((1, "Start Page", 0), (2, "Hotels", 0), (3, "ROM, 3/5", 0), (4, "Start Page", 1), (5, "BRN", 0))
    tabs.told(s)
    same("each tab says what it holds", [t.label for t in s.things][1:3], ["Hotels", f"ROM, 3/5, holds «{call}»"])
    run, a = atomizer.Running(call), b.atomizer
    a.tabs = atomizer.Tabs()
    a.tabs.belongs(a.tabs.see(shot((1, "Start Page", 0), (2, "Tables", 1), page="https://www.tables.example/")), call.at, str(call))
    back = "return"

    def ways(s):
        s.things.append(eyes.Thing("Go back", "button", "", (.1, .02, .12, .04), own=True))
        a.tabs.see(s)
        return a.can("go to tables.example", run, s, a.here(run, s)), a.can(back, run, s, a.here(run, s))
    same("its tab was sent on to another site: back", ways(shot((1, "Start Page", 0), (2, "Hotels", 1), page="https://ads.example/")),
         (False, True))
    same("another tab is in front: to its own", ways(shot((1, "Start Page", 1), (2, "Hotels", 0), page="https://ads.example/")),
         (True, False))
    tabs.see(shot((1, "Start Page", 0), (2, "Hotels", 0), (3, "ROM, 3/5", 0), (4, "Start Page", 1)))
    tabs.see(shot(drawn=True))
    same("a look that saw no tabs closes none", len(tabs.row), 4)
    b = work(Form(), Model(), "find_table(at='elsewhere.example', city='Rome', date='2027-03-05')".replace("find_table", "read_it"))
    same("a page that isn't open, and no way there: that is told", (b.goal.jobs[0].worked, "nothing with elsewhere.example"
                                                                   in b.goal.jobs[0].did), (False, True))


def by_meaning():
    """An entry that isn't called just as the recipe says, a day as a fact, and a wait that has an end."""
    page = Form(towns=("Roma, Italy", "Bern, Switzerland"))
    b = work(page, model := Model("fill", "start", which="Roma, Italy", look_right=.9))
    same("the model says which entry is meant", (page.did[2:4], b.goal.jobs[0].worked), (["type Rome", "click Roma, Italy"], True))
    has("and hears that none is called just so", str([q for _, q in model.calls if "which" in q]), "just as the step says")
    page = Form(towns=("Bern, Switzerland", "Basel, Switzerland"))
    work(page, model := Model("fill", "stuck", which="none"))
    same("none of them: nothing is clicked", [x for x in page.did if "Switzerland" in x], [])
    days = [datetime.date(2027, 1, 1), datetime.date(2027, 2, 3)]
    same("a day in the calendar, after it, before it, and one that it leaves out", [
        atomizer.calendar(days, [d]).split(". ")[1] for d in (datetime.date(2027, 2, 3), datetime.date(
            2027, 4, 9), datetime.date(2026, 12, 31), datetime.date(2027, 2, 4))], [
        "Wednesday, February 3, 2027 is one of them", "Friday, April 9, 2027 is not in it: it comes 2 months later",
        "Thursday, December 31, 2026 is not in it: it comes 1 month earlier",
        "Thursday, February 4, 2027 is not among them, though its month is"])

    class Cut(Form):  # the calendar goes on below the edge of the window
        def window_nodes(self, pid=None, beyond=False, letters=0, **_):
            out = super().window_nodes()
            for n in out:
                n.far = 1 if n.name.startswith("Friday, March 19") and not self.up else 0
            return out if beyond else [n for n in out if not n.far]
        up = False

        def scroll_by(self, shot, x, y, across, down):
            self.up = True
            self.did.append("scroll")
    page = Cut(towns=("Rome, Italy",))
    b = work(page, Model("fill", "start", look_right=.9), CALL.replace("03-05", "03-19"))
    same("a day further down is scrolled to, not looked for in another month", (page.did[-3:], b.goal.jobs[0].worked), (
        ["scroll", "click Friday, March 19, 2027", "click Find"], True))

    b = brain(Form(), model := Model("city", "other", look_right=.2, action="click"))
    asked, ask1 = [], model.ask
    model.ask = lambda state, questions, images=None: (asked.append(questions), ask1(state, questions, images))[1]
    b.by_recipe(b.goal, None)
    small = next(q for q in asked if "next" not in q)["target"]["criteria"]
    same("no small step starts the search either, as long as the form isn't right", (
        "Day (button)" in small, "Find (button)" in small), (True, False))

    menu = [("cheapest", "click «Sort» (button)"), ("cheapest", "click «Price*» (option)")]
    s = Shot(None, "", 1000, 1000, (0, 0, 1000, 1000))
    s.things = [eyes.Thing("Sort", "button", "", (.1, .5, .2, .53))]
    closed = atomizer.begins(menu, s)
    s.things.append(eyes.Thing("Price, low to high", "option", "", (.1, .6, .2, .63)))
    lost = Form(towns=("Rome, Italy",))
    b = brain(lost, model := Model("fill", "start", "start", "date", "start"))
    ask0 = model.ask

    def right(state, questions, images=None):  # the page has taken the day back, as the click came too early
        if len(model.calls) == 2:
            lost.day = ""
        model.answers["look_right"] = .9 if lost.day else .1
        return ask0(state, questions, images)
    model.ask = right
    b.by_recipe(b.goal, None)
    same("all is filled in, but not right: its parts are open again", (
        b.goal.jobs[0].worked, lost.did.count("type Rome"), sum(x.startswith("click Friday") for x in lost.did)), (True, 1, 2))

    same("a menu that is open already isn't opened again", (closed, atomizer.begins(menu, s)), (0, 1))
    b = brain(Form(), model := Model("read", "read", "read", look_there=.1), "read_all(at='tables.example')")
    b.mac.tabs, b.mac.front, b.told = ["Start Page", "Tables"], 1, lambda *a: ("words", None)
    ask = model.ask
    model.ask = lambda *a, **k: (model.answers.update(look_there=.9 if len(model.calls) > 1 else .1), ask(*a, **k))[1]
    b.by_recipe(b.goal, None)
    same("it wants to read, but not all is there yet: it waits, and then it does", (
        [list(q) for _, q in model.calls].count(["next", "look_there", "proof", "sign_in", "risky", "weaker"]), b.goal.jobs[0].worked), (3, True))

    b.mac.read_text = lambda img: [mac_actions.TextLine("$156", .45, .5, .5, .53), mac_actions.TextLine("City", .4, .3, .6, .33),
                                   mac_actions.TextLine("People 12", .4, .35, .6, .38), mac_actions.TextLine("Day", .4, .4, .6, .43)]
    T = b.and_seen(s := b.near(quick=True), s.things)
    same("a page that keeps its prices back: they are read from the picture, in their place", [
        t.name for t in T if not t.own][1:6], ["People", "People 12", "Day", "$156", "Find"])
    still, atomizer.STILL_S = atomizer.STILL_S, 0.1
    b = work(Form(opens=False), model := Model(*["wait"] * 200))
    atomizer.STILL_S = still
    offered = [list(q["next"]["criteria"]) for _, q in model.calls if "open" not in q["next"]["criteria"]]
    same("it waits as long as something can come, then it has to pick another way", (
        "wait" in offered[0], "wait" in offered[-1], b.goal.jobs[0].worked), (True, False, False))
    has("and knows why", str(model.calls[-1][0]), "nothing on it has changed for")


def learns():
    """What a job without a recipe has shown is written down: a whole recipe, only what a site does differently, or
    nothing. And a small step that says that the job is done has the last word, unless something is to be read."""
    class Writer:
        def __init__(self, *answers):
            self.answers, self.told = list(answers), []

        def write(self, task, told):
            self.told.append(told)
            return self.answers.pop(0)
    b = brain(Form(), Model())
    b.cook.mine = tempfile.mkdtemp()
    steps = ["click «Sort» (button) -> new: Cheapest", "click «Cheapest» (option) -> chosen", "type 'Rome' -> City: Rome"]
    path = b.cook.learn(w := Writer({"name": "read_it", "options": {"cheapest": {"when": "the price counts", "do": [
        "click «Sort» (button)", "click «Cheapest» (option)"]}}}), "read the list by price", "https://www.tables.example/x", steps, "websites/food")
    r = b.cook.find("read_it", "tables.example")
    same("what a site does differently goes on top", (path, list(r.options)), ("websites/food/tables/read_it", ["go", "read", "cheapest"]))
    has("it hears what holds on any page", w.told[0], "read_it: reads it", "go: another tab is in front")
    b.cook.learn(Writer({"name": "read_it", "options": {"cheapest": {"when": "the price counts", "do": ["click «Cheapest» (option)"]}}}),
                 "read the other list by price", "https://www.tables.example/x", steps, "websites/food")
    same("another page of that site does it in another way: both stay", [(o.name, len(o.do)) for o in b.cook.find(
        "read_it", "tables.example").options.values()][2:], [("cheapest", 2), ("cheapest_2", 1)])
    b.cook.learn(Writer({"name": "find_seat", "options": {"open": {"when": "no form shows", "do": ["click «Sort» (button)"]}, "start": {
        "when": "it shows", "do": ["open", "type {city}"], "ends": True}}, "blanks": {"city": "a city"}}), "find a seat", "https://other.example/", steps, "websites/food")
    same("the way to the site is never lost", [o.do for o in b.cook.find("find_seat", "other.example").options.values()],
         [["open {at}"], ["click «Sort» (button)"], ["show", "type {city}"]])
    has("one that only some sites have is told, too", str(b.cook.names("websites/food")), "find_seat(at, city (a city))", "Only at other.example")
    same("a new one for another site", b.cook.learn(Writer({"name": "find_table", "blanks": {"city": "a city"}, "options": {
        "start": {"when": "all is right", "needs": "right", "do": ["type {city}", "click «Sort» (button)"], "ends": True}}}),
        "find a table", "https://other.example/", steps, "websites/food"), "websites/food/other/find_table")
    same("with the way there", list(b.cook.find("find_table", "other.example").options)[:2], ["open", "start"])
    same("of use only once: none", b.cook.learn(Writer({"name": "", "why": "one certain offer"}), "open it", "https://other.example/", steps, ""), "")
    same("a thing that never was there: asked again, then none", b.cook.learn(w := Writer(*[{"name": "sort_it", "options": {
        "a": {"when": "", "do": ["click «Nowhere» (button)"], "ends": True}}}] * 2), "sort", "https://other.example/", steps, ""), "")
    has("and told why", w.told[1], "«Nowhere» isn't in the steps")

    b = brain(Form(), model := Model("fill", "other", "other", "other", look_right=.2, action="done", command_done=.95))
    b.by_recipe(b.goal, None)
    same("done by a small step is done", b.goal.jobs[0].worked, True)
    q = next(q for _, q in model.calls if "look_right" in q)
    del TABLES["websites/food/find_table"]["look_for"]["right"]
    b = brain(Form(), model := Model("fill", "start", look_right=.9))
    b.by_recipe(b.goal, None)
    TABLES["websites/food/find_table"]["look_for"]["right"] = {"ask": "Do the fields hold {city} and {date}?"}
    has("a form is checked before the last click, whatever its recipe says", next(
        q["look_right"]["instructions"] for _, q in model.calls if "look_right" in q), "city: Rome; date: Friday, March 5, 2027")


def by_eye():
    """What only a person sees, as its name doesn't tell it: the day on a button, and which of three things with the
    same name is meant."""
    class Shy(Form):
        def window_nodes(self, *a, **k):
            out = super().window_nodes(*a, **k)
            for n in out:
                n.name = "Day" if n.name.startswith("Day") else n.name
            return out

        def read_text(self, img):
            return [mac_actions.TextLine("Fri 3/5", .45, .4, .5, .43)] if self.day else []
    b = brain(page := Shy(towns=("Rome, Italy",)), model := Model("fill", "start", "start"))
    ask = model.ask

    def right(state, questions, images=None):
        model.answers["look_right"] = .9 if any("Fri 3/5" in x for x in state.get("things_on_screen", [])) else .1
        return ask(state, questions, images)
    model.ask = right
    b.by_recipe(b.goal, None)
    same("the names don't say that the day is set, the picture does", (b.goal.jobs[0].worked, sum(
        x.startswith("click Friday") for x in page.did)), (True, 1))

    class Alike(Form):
        def read_text(self, img):
            return [mac_actions.TextLine(x, .45, .505 + .04 * i, .55, .525 + .04 * i) for i, x in enumerate(
                ("Airport FCO", "City", "Airport CIA"))] if self.typed else []
    b = brain(page := Alike(towns=("Rome, Italy",) * 3), model := Model("fill", "start", look_right=.9))
    ask1, offered, clicked = model.ask, [], []

    def which(state, questions, images=None):
        if "which" in questions:
            offered[:] = list(questions["which"]["criteria"])
            model.answers["which"] = next(x for x in offered if "City" in x)
        return ask1(state, questions, images)
    model.ask, click = which, page.click
    page.click = lambda shot, x, y, *a, **k: (clicked.append(round(y, 3)), click(shot, x, y, *a, **k))[1]
    b.by_recipe(b.goal, None)
    has("three with the same name are told apart by what stands in them", str(offered), "Airport FCO", "City", "Airport CIA")
    same("and the one that is meant is clicked", .555 in clicked, True)

    class Moves(Form):  # the list is still being sorted while the model answers
        turned = False

        def window_nodes(self, *a, **k):
            if self.typed and self.turned:
                self.towns = ("Rome, Georgia", "Rome, New York", "Rome, Italy")
            return super().window_nodes(*a, **k)
    b = brain(page := Moves(towns=("Rome, Italy", "Rome, Georgia", "Rome, New York")), model := Model("fill", "start", look_right=.9))
    ask2 = model.ask

    def turn(state, questions, images=None):
        if "which" in questions:
            page.turned = True
            model.answers["which"] = next(x for x in questions["which"]["criteria"] if "Italy" in x)
        return ask2(state, questions, images)
    model.ask, near = turn, b.near
    b.near = lambda *a, **k: (time.sleep(.02 if page.typed else 0), near(*a, **k))[1]
    b.by_recipe(b.goal, None)
    same("a list that moved meanwhile: the one that was picked, not what stands in its place now", "click Rome, Italy" in page.did, True)


def nothing_of_it():
    """Nothing that the recipe knows can be clicked, as something lies over the page, or as all is done already: it is
    asked all the same."""
    class Survey(Form):
        there = True

        def window_nodes(self, *a, **k):
            out = super().window_nodes(*a, **k)
            if self.there and self.tabs[self.front] == "Tables":
                out += [Node(2, "AXStaticText", "", "", f"Line {i}", (.1, .2 + .05 * i, .3, .23 + .05 * i), part=(0., .13, 1., 1.))
                        for i in range(9)]
                out += [Node(2, "AXGroup", "", "", "", (0., .13, 1., 1.)), Node(3, "AXButton", "", "No Thanks", "", (
                    .42, .62, .58, .66), part=(0., .13, 1., 1.))]
            return out

        def click(self, shot, x, y, *a, **k):
            if self.there and .6 < y < .68 and self.tabs[self.front] == "Tables":
                self.there = False
                self.did.append("click No Thanks")
                return "Clicked."
            return super().click(shot, x, y, *a, **k)
    b = brain(page := Survey(towns=("Rome, Italy",)), model := Model("other", "fill", "start", look_right=.9, action="click", target="No Thanks (button)"))
    b.by_recipe(b.goal, None)
    has("it hears what lies over the page", next(s["lies_over_the_page"] for s, _ in model.calls if "lies_over_the_page" in s), "No Thanks (button)")
    same("closes it with one small step, and goes on with the recipe", (page.did[1], page.did[-1], b.goal.jobs[0].worked), (
        "click No Thanks", "click Find", True))

    TABLES["any page/show_it"] = {"says": "show {at}", "for": "brings it to the front", "done": "it is in front already", "options": {
        "go": {"when": "it isn't in front yet", "do": ["go to {at}"], "ends": True}}}
    b = brain(page := Form(), model := Model("done"), "show_it(at='tables.example')")
    page.tabs, page.front = ["Start Page", "Tables"], 1
    b.by_recipe(b.goal, None)
    same("there is nothing left to do: done", (b.goal.jobs[0].worked, page.did), (True, []))


def called():
    """Something comes up by itself while it works, such as a call: nothing is touched, and on "go on" it takes up there."""
    class Rings(Form):
        rings = False

        def click(self, shot, x, y, *a, **k):
            out = super().click(shot, x, y, *a, **k)
            if self.did[-1].startswith("click Rome"):  # it rings right after that
                self.rings = True
            return out

        def front_app(self, was=None):
            return ("Telegram", 2) if self.rings else ("Safari", 1)

        def open_app(self, name):
            self.did.append(f"switch to {name}")
            self.rings = False
            return "Switched."
    b = brain(page := Rings(towns=("Rome, Italy",)), model := Model("fill", "date", "start", look_right=.9, came=goals.ITSELF))
    b.pursue(b.goal)
    same("it stops, and touches nothing of it", (page.did[-1], b.goal.resting, b.goal.plan[0].running is not None), (
        "click Rome, Italy", True, True))
    has("and says why", str(page.said), "Telegram came to the front")
    model.answers["came"] = "the last step brought it"
    done = list(page.did)
    b.next_jobs = lambda goal, shot: (setattr(b, "goal", None), shot)[1]  # (no language model here)
    b.pursue(b.goal)
    same("then it goes back and on from there", page.did[len(done):][:2], ["switch to Safari", "click Friday, March 5, 2027"])

    b = brain(page := Form(towns=("Rome, Italy",)), model := Model("fill", "start", look_right=.9, came=goals.ITSELF))
    page.window_over = lambda shot, x, y: "FaceTime" if y > .85 else ""
    b.no = b.mac.no_shot
    shot = b.no()
    page.no_shot = lambda: Shot(None, "", 1000, 1000, (0, 0, 1000, 1000))
    b.pursue(b.goal)
    same("a window that only lies over the button: no click either", ("click Find" in page.did, b.goal.resting), (False, True))


def told():
    """What the model is told is all that is in view, as it is now."""
    def text(name, x, y, kind="text"):
        return eyes.Thing(name, kind, "", (x, y, x + .1, y + .03))
    page = [text(f"{n} o'clock", .1, .1 + .008 * n, "link") for n in range(90)] + [
        text("Da Mario", .1, .9), text("19:30", .3, .9), text("$40", .5, .9)]
    rows = atomizer.names(page)
    same("a long list to its end, a line as one row", (len(rows), rows[-1]), (91, "Da Mario | 19:30 | $40 (text)"))

    b = brain(Form(), Model())
    run = atomizer.Running(b.cook.call(CALL))

    def shot(address, *things):
        s = Shot(None, "", 1000, 1000, (0, 0, 1000, 1000))
        s.things, s.page = list(things), address
        return s
    was = shot("tables.example/a", text("Da Mario $40", .1, .5))
    run.went, run.steps = ("start", "", was, "start", was), [""]
    b.atomizer.as_of_now(run, shot("tables.example/b", text("Da Mario $40", .1, .5)))
    has("right after it", run.last, "address has changed, and nothing else yet")
    b.atomizer.as_of_now(run, shot("tables.example/b", text("Al Forno $25", .1, .5)))
    same("and a moment later", (run.last, run.brought["start"], run.steps), (
        "start: done; new: Al Forno $25", "new: Al Forno $25", ["start: done; new: Al Forno $25"]))

    TABLES["websites/food/tables/find_table"]["done"] = "the free tables for {city} are there"
    b = brain(Form(), model := Model("fill", "done"))
    b.by_recipe(b.goal, None)
    del TABLES["websites/food/tables/find_table"]["done"]
    same("a recipe says how one can tell that it is done, and that is one question",
         (model.calls[-1][1]["next"]["criteria"]["done"], b.goal.jobs[0].worked), ("the free tables for Rome are there", True))


def conditions():
    page = Form(towns=("Rome, Italy",))
    work(page, Model("fill", {"start": .6, "stuck": .3}, look_right=.2))
    same("not started while the fields aren't right", "click Find" in page.did, False)
    b = brain(Form(), Model())
    run = atomizer.Running(b.cook.call(CALL))
    a = {"next": {"probabilities": {"city": .3, "date": .3, "stuck": .35}}, "look_right": {"noul": .1}}
    same("two right ones count together", b.atomizer.pick(run, a, ["city", "date"])[0], "city")


def rows_of_jobs():
    page = Form(towns=("Rome, Italy",))
    b = work(page, Model("stuck"), CALL, CALL.replace("Rome", "Bern"))
    same("one fails", [j.command[:20] for j in b.goal.jobs], ["find a table in Rome"])
    has("what follows on a site that failed is left out", str(b.goal.news), "Not begun", "Bern")
    page, sent = Form(), Model("start", look_right=.9, risky=.8)
    b = work(page, sent)
    same("a last click waits for a yes", (bool(b.pending), "click Find" in page.did), (True, False))


def calls():
    same("a call", book.parse("find_table(at='a.com', city='L\\'Aquila', n=\"2\")"), ("find_table", {"at": "a.com", "city": "L'Aquila", "n": "2"}))
    same("a job in words is none", book.parse("Open the website a.com (the second one)"), None)
    b = brain(Form(), Model())
    same("in words", str(b.cook.call(CALL)), "find a table in Rome on Friday, March 5, 2027 at tables.example")
    has("for the language model", next(x for x in b.cook.names("websites/food") if x.startswith("find_table")), "find_table(at, city (a city), date (a day like 2027-05-31), people)", "Known at tables.example")
    same("another country's address is the same site", book.same_site("https://www.kayak.co.uk/flights", "kayak.com"), True)
    same("another part of it isn't", book.same_site("https://www.google.com/search?q=a", "google.com/travel"), False)


if __name__ == "__main__":
    for check in (calls, in_one_go, several_fit, surprises, slow_pages, not_known, no_circles, by_meaning, learns, by_eye, nothing_of_it, called, told, conditions, rows_of_jobs):
        check()
    print("\n".join(wrong) or "Recipes: one pick, all its moves, and no step after a surprise.")
    sys.exit(bool(wrong))
