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
import threading
import time
from dataclasses import replace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agent  # noqa: E402
import atomizer  # noqa: E402
import book  # noqa: E402
import decide  # noqa: E402
import eyes  # noqa: E402
import goals  # noqa: E402
import mac_actions  # noqa: E402
from check_goals import Log, Look, Mac, has, same, wrong  # noqa: E402
from mac_actions import Node, Shot  # noqa: E402

atomizer.AGAIN_S = atomizer.STEADY = atomizer.A_MOMENT = 0.001
atomizer.THERE_S = atomizer.LIST_S = atomizer.EFFECT_S = 0.05
atomizer.PATIENCE, atomizer.REST_S, atomizer.NOW_AND_THEN = 0.6, 0.01, 0.02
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
            "fill": {"when": "more than one is missing", "do": ["city", "date", "people"]},
            "city": {"when": "{city} isn't in yet", "do": ["click «City» (text field)", "type {city}", "pick «{city}, *» (entry)"]},
            "people": {"when": "it isn't for {people}", "do": ["click «People» (button)"]},
            "date": {"when": "{date} isn't set", "do": ["click «Day» (button) unless «Next month» (button)", "day {date}"]},
            "month": {"when": "the calendar shows earlier days", "do": ["click «Next month» (button)"], "times": True},
            "start": {"when": "all is right", "needs": "right", "do": ["click «Find» (button)"], "ends": True}}}}
CALL = "find_table(at='tables.example', city='Rome', date='2027-03-05')"


class Form(Mac):
    """A page with a field that brings a list, a calendar, and a button that opens a new tab."""

    def __init__(self, towns=("Rome, Italy", "Romeo, Michigan"), lies_over="", months=("March",), opens=True, slow=0,
                 silent=0, hides=False):
        super().__init__()
        self.hides = hides  # a window with one tab doesn't show it
        self.tabs, self.front, self.typed, self.did = ["Start Page"], 0, "", []
        self.city, self.day, self.cursor, self.cal, self.month = "Oslo", "", False, False, 0
        self.towns, self.lies_over, self.months, self.opens = towns, lies_over, months, opens
        self.slow, self.coming = slow, 0  # so many looks until a page that was opened is there
        self.silent = silent              # and so many at which the page doesn't answer

    def window_nodes(self, pid=None, beyond=False, letters=0, **_):
        out = [Node(1, "AXRadioButton", "AXTabButton", t, "1" if i == self.front else "",
                    (.1 * i, .05, .1 * i + .09, .08)) for i, t in enumerate(self.tabs) if len(self.tabs) > self.hides]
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
        elif title.startswith("Mail"):
            page = [("AXButton", "Reply", "", .3)]
        if title == "Tables" and self.silent:
            self.silent -= 1
            out = mac_actions.Nodes([*out, Node(1, "AXWebArea", "", "", "https://www.tables.example/", (0., .13, 1., 1.))])
            out.unknown = ((0., .13, 1., 1.),)  # the browser's own row, and nothing of the page
            return out
        url = {"Tables": "https://www.tables.example/", "Mail: our trip": "https://mail.example/trip"}.get(
            title, "https://www.tables.example/free" if page else "")
        if url:
            out.append(Node(1, "AXWebArea", "", title * self.hides, url, (0., .13, 1., 1.)))
            out += [Node(2, r, "", n, v, (.4, y, .6, y + .03), cursor=n == "City" and self.cursor, part=(0., .13, 1., 1.))
                    for r, n, v, y in page]
        return out

    def front_app(self, was=None):
        return "Safari", 1

    def no_shot(self):
        return Shot(None, "", 1000, 1000, (0, 0, 1000, 1000))

    def app_context(self, pid=None):
        return {"window_title": self.tabs[self.front] + ", Private Browsing" * self.hides}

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
    same("the job has a state of its own: nothing of the goal is in it", "dinner in Rome" in str(state), False)
    same("its options are the question", list(q["next"]["criteria"])[:3], ["fill", "city", "date"])
    has("with the details in them", q["next"]["criteria"]["city"], "Rome isn't in yet", "type Rome")
    same("and it asks what the recipe looks for", "look_right" in q and q["look_form"]["criteria"], {"open": None, "not here": None})
    same("no detail, no option", "people" in q["next"]["criteria"], False)
    has("what it found is told next", str(model.calls[2][0]["found_before"]), "Where is the form", "open")
    has("the tab is labelled", b.goal.tabs[-1], "tables.example/free", "find a table in Rome")
    page = Form(towns=("Rome, Italy",))
    b = work(page, model := Model("fill", "start", look_right=.9), CALL[:-1] + ", people='four')")
    same("a part of the form that only some jobs have is filled in with the rest for those", (page.did[-3:], b.goal.jobs[0].worked),
         (["click Friday, March 5, 2027", "click People", "click Find"], True))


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


def missed_click():
    """A page that is still being built misses the click into its field: the field is clicked once more. And a list that is still
    that of the last search isn't read."""
    class Building(Form):
        misses = 1

        def click(self, shot, x, y, *a, **k):
            out = super().click(shot, x, y, *a, **k)
            if self.did[-1] == "click City" and self.misses:
                self.misses, self.cursor = self.misses - 1, False
            return out
    b = work(page := Building(towns=("Rome, Italy",)), model := Model("fill", "start", look_right=.9))
    same("a click that the page missed is made once more, and all goes on in one go", (page.did[1:4], len(model.calls), b.goal.jobs[0].worked), (
        ["click City", "click City", "type Rome"], 3, True))
    page = Building(towns=("Rome, Italy",))
    page.misses = 9
    b = work(page, Model("fill", "stuck", look_right=.9))
    same("a field that never takes it: twice, then the option ends", (page.did[1:], "no field has the cursor" in str(b.goal.jobs[0].went)), (
        ["click City", "click City"], True))

    class Lags(Form):  # a search on the page itself: the address is new at once, the list comes some looks later
        def window_nodes(self, *a, **k):
            out = super().window_nodes(*a, **k)
            if self.tabs[self.front] == "Free tables":
                self.lag -= 1
                url = next(n for n in out if n.role == "AXWebArea")
                url.value = "https://www.tables.example/" + ("free" if self.lag < 9 else "old")
                out[-1:] = [Node(2, "AXLink", "", f"{'Da Mario' if self.lag < 0 else 'Last week'} {i}, a small place with a terrace", "", (.4, .3 + .02 * i, .6, .31 + .02 * i),
                                 part=(0., .13, 1., 1.)) for i in range(20)]
            return out
    page = Lags()
    page.tabs, page.front, page.lag = ["Start Page", "Free tables"], 1, 10
    b = brain(page, model := Model("read"), "read_it(at='tables.example')")
    b.near(quick=True), b.near(quick=True)
    b.by_recipe(b.goal, None)
    same("the old list isn't taken for the new one", ("Da Mario 0" in b.goal.pages[0][0], "Last week" in b.goal.pages[0][0], len(model.calls)), (True, False, 1))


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
    def thing(name, kind, y, **more):
        return eyes.Thing(name, kind, "", (.1, y, .3, y + .03), **more)
    page = [thing("Search", "button", .1), thing("Clear search", "text area", .2, holds="a kettle"), thing("Clear search", "button", .3)]
    same("a field to type into goes before a button of that name", [t.kind for t in atomizer.find(
        "«Search|*search*» (text field)", page)], ["text area"])
    s = shot((1, "Tables", 1), page="https://www.tables.example/")
    s.things += [thing("Search", "text field", .2, holds="a kettle"), thing("Seek", "slider", .3, slide=(0, 9), holds="1 of 9")]
    same("a video that plays is no change of what stands in the fields", atomizer.held(s), {"Search": "a kettle"})
    same("a call that lacks what it needs is none", [bool(b.cook.call(c)) for c in (
        CALL, CALL.replace(", date='2027-03-05'", ""), "find_table(at='Rome on Friday')")], [True, False, False])

    def leads(title: str, page: str) -> str:
        s = shot((1, title, 1), page=f"https://a.example/{page}")
        s.things.append(eyes.Thing("Go back", "button", "", (.1, .02, .12, .04), own=True))
        one.told(s)
        return s.things[-1].holds
    one = atomizer.Tabs()
    one.see(shot((1, "Start Page", 1)))
    same("Go back says what it leads to, however often one went there and back", [leads(*x) for x in (
        ("A list", "list"), ("A post", "1"), ("A post", "1#more"), ("A post", "list"), ("A list", "list"), ("Another post", "2"))], [
        f"leads to {x}" for x in ("Start Page", "A list", "A list", "Start Page", "Start Page", "A list")])
    late = []
    for title, page in (("Another post", "2"), ("Another post", "list"), ("Another post", "list"), ("A list", "list"), ("Another post", "2")):
        leads(title, page)
        late.append(one.late)
    same("a page that it went back to isn't there as long as the title is the one it left", late, [False, True, True, False, False])
    def results(of: str, page: str, holds: str, *more) -> bool:
        s = shot((1, f"{holds} - Maps", 1), page=f"https://maps.example/{page}")
        s.things += [thing("Search", "text field", .1, holds=holds), *(thing(f"{of} {n}", "link", .2 + .02 * n) for n in range(30)), *more]
        one.see(s)
        return one.stale
    one = atomizer.Tabs()
    same("a new search: the old results aren't its own, though the address and the field say so", [results(*x) for x in (
        ("Museum", "museums", "museums"), ("Museum", "cafes", "cafes"), ("Museum", "cafes", "cafes", thing("Loading", "text", .9)),
        ("Cafe", "cafes", "cafes"), ("Cafe", "cafes/@1,2", "cafes"))], [False, True, True, False, True])
    one.front.since -= atomizer.LAGS_S / 2
    same("another address on the way there doesn't begin the wait anew", (results("Cafe", "cafes/@3,4", "cafes"), time.time() - one.front.since > .9), (True, True))
    one.front.since -= atomizer.LAGS_S
    same("but only for a moment: an address can change without another page", one.stale, False)
    same("and the next search has its own", (results("Cafe", "cafes/@3,4", "cafes"), results("Cafe", "bars", "bars")), (False, True))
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

    class Results(Form):  # one of them stands further down
        up = False

        def window_nodes(self, pid=None, beyond=False, letters=0, **_):
            out = super().window_nodes()
            if self.tabs[self.front] == "Tables":
                out = [n for n in out if n.depth < 2] + [Node(2, "AXLink", "", x, "", (.4, y, .6, y + .03), far=0 if y < 1 else 1, part=(0., .13, 1., 1.)) for x, y in (
                    ("Da Mario", .3), ("Trattoria \u201cAl Ponte\u201d", .5 if self.up else 1.4))]
            return out if beyond else [n for n in out if not n.far]

        def scroll_by(self, shot, x, y, across, down):
            self.up = True
            self.did.append("scroll")
    TABLES["any page/open_one"] = {"says": "open '{name}' at {at}", "for": "opens one", "blanks": {"name": "its name"}, "options": {
        "open": {"when": "it is there", "do": ["click «{name}*» (link)"], "ends": True}}}
    page = Results()
    page.tabs, page.front = ["Start Page", "Tables"], 1
    b = work(page, model := Model("open"), "open_one(at='tables.example', name='Trattoria \"Al Ponte\"')")
    has("a result that stands further down is scrolled to and opened", str(page.did), "scroll", "click Trattoria")
    del TABLES["any page/open_one"]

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
    seen = []
    for there in (.54, .66):
        b = brain(Form(), model := Model({"read": .1, "wait": .9}, "read", look_there=there), "read_all(at='tables.example')")
        b.mac.tabs, b.mac.front, b.told = ["Start Page", "Tables"], 1, lambda *a: ("words", None)
        b.by_recipe(b.goal, None)
        seen.append(len(model.calls))
    same("it would wait for what is there already, by its other answer: if that is clear, it goes on", seen, [2, 1])

    b.mac.read_text = lambda img: [mac_actions.TextLine("$156", .45, .5, .5, .53), mac_actions.TextLine("City", .4, .3, .6, .33),
                                   mac_actions.TextLine("People 12", .4, .35, .6, .38), mac_actions.TextLine("Day", .4, .4, .6, .43)]
    T = b.and_seen(s := b.near(quick=True), s.things)
    same("a page that keeps its prices back: they are read from the picture, in their place", [
        t.name for t in T if not t.own][1:6], ["People", "People 12", "Day", "$156", "Find"])

    def rows(names, drawn):
        return [eyes.Thing(x, "text", "", (.1, .5, .3, .53), full=x, drawn=d) for of, d in ((names, False), (drawn, True)) for x in of]
    same("so it looks at the next offers of the list, too. For the price in an advert it doesn't", [agent.keeps_back(rows(*x)) for x in (
        (("Hotel Adler 8.1", "Hotel Post 7.9"), ("$117", "$129")), (("$146 Frontier", "$149 Delta", "$196 United"), ("$970 to Athens",)), (("City",), ()))], [
        True, False, False])

    def at(name, x, y, drawn=False):
        return eyes.Thing(name, "text", "", (x, y, x + .08, y + .02), full=name, drawn=drawn)
    offers = [at("Hotel Adler", .3, .4), at("Per night $89", .8, .4), at("Hotel Post", .3, .6), at("Per night", .8, .6), at("Hotel Rex", .3, .8), at("Per night", .8, .8)]
    unseen = [at("$177", .8, .43, True), at("$77", .8, .63, True), at("$154", .8, .66, True)]
    same("the prices of a filter beside the list say nothing about those in it, and the signs on a map are no list", [agent.keeps_back(x) for x in (
        [*offers, *unseen, *(at(f"up to ${n}", .05, .3 + n / 1000) for n in range(100, 500, 100))],
        [at("Museum 4.8", .1, .4), *(at(str(n), .6, .1 + n / 1000, True) for n in range(100, 900, 100))],
        [at("$10 to $400", .05, .4), at("Hotel Post", .3, .6), at("Per night", .8, .6), at("Per night $77", .8, .6, True)],
        [at("$146 Delta", .3, .4), at("Hotel Post", .3, .6), at("Athens from $970", .3, .62, True)])], [True, False, True, False])

    def card(name, x, y, wide, kind="link"):
        return eyes.Thing(name, kind, "", (x, y, x + wide, y + .15), full=name)
    hotels = [(f"Hotel {n}", .2 + .2 * i) for i, n in enumerate(("Adler", "Post", "Rex", "Mill"))]
    prices = [at(f"${p}", .75, .25 + .2 * i, True) for i, p in enumerate((117, 129, 140))]
    signs = [at(f"${100 + 7 * i}", .5 + .11 * i, .25 + .17 * i, True) for i in range(4)]
    same("offers that are told as a link each are a list, too: the prices in them, or in a column beside them, aren't told. Signs beside it are none", [
        agent.keeps_back(x) for x in ([*(card(n, .3, y, .6) for n, y in hotels), *prices], [*(card(n, .3, y, .6, "button") for n, y in hotels), *prices],
                                      [*(card(n, .3, y, .2) for n, y in hotels), *prices], [*(card(n, .1, y, .2) for n, y in hotels), *signs])], [True, True, True, False])
    b.mac.read_text = lambda img: [mac_actions.TextLine("$545", .45, .36, .5, .38), mac_actions.TextLine("$777", .45, .41, .5, .43)]
    s = b.near(quick=True)
    next(t for t in s.things if t.name == "People").full = "From 545 US dollars round trip"
    same("a price that is told in words is told", [t.name for t in b.and_seen(s, s.things) if t.drawn], ["$777"])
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
    path = b.cook.learn(w := Writer(*[{"name": "find_table", "options": {"by_name": {"when": f"{{{x}}} isn't in yet", "do": [
        "click «Sort» (button)", f"type {{{x}}}"]}}, "blanks": {x: "a city"}} for x in ("town", "city")]), "find a table in Rome",
        "https://www.tables.example/x", steps, "websites/food", by=b.cook.find("find_table", "tables.example"))
    has("a recipe that is repaired hears which blanks it has", w.told[0], "city (a city); date (a day like 2027-05-31); people (text)")
    has("one that no job fills in is no use", w.told[1], "«type {town}» isn't one of the recipe's: city, date, people")
    same("so the second try counts", (path, b.cook.find("find_table", "tables.example").options["by_name"].do[-1]), ("websites/food/tables/find_table", "type {city}"))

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


def repairs():
    """A site calls its things by other names now. What worked instead is added to the recipe, and the next time that is
    taken; if it is wrong, the old one is offered again."""
    class Renamed(Form):
        names = {"City": "Town", "Find": "Look for a table"}

        def window_nodes(self, *a, **k):
            out = super().window_nodes(*a, **k)
            for n in out:
                n.name = self.names.get(n.name, n.name)
            return out

        def click(self, shot, x, y, *a, **k):
            out = super().click(shot, x, y, *a, **k)
            last = self.did[-1].removeprefix("click ")
            if last in self.names.values():
                self.did[-1] = f"click {last}"
                self.cursor = last == "Town"
                if last == "Look for a table":
                    self.tabs.append("Free tables")
                    self.front = len(self.tabs) - 1
            return out

    class Writer:
        def __init__(self, *answers):
            self.answers, self.told = list(answers), []

        def write(self, task, told):
            self.told.append(told)
            return self.answers.pop(0)

    class Small(Model):  # what a person would do in small steps
        def ask(self, state, questions, images=None):
            there = questions.get("target", {}).get("criteria", {})
            self.answers["look_right"] = .9 if self.page.city == "Rome, Italy" and self.page.day else .1
            self.answers.update({"action": "click", "target": "Look for a table (button)"} if "Look for a table (button)" in there else {})
            return super().ask(state, questions, images)
    b = brain(page := Renamed(towns=("Rome, Italy",)), model := Small("fill", "other", "done"))
    model.page = page
    b.cook.mine = tempfile.mkdtemp()
    page.names = {"Find": "Look for a table"}
    b.goal.kind = "websites/food"
    b.by_recipe(b.goal, None)
    job = b.goal.jobs[0]
    same("its button has another name now: a small step does it", (job.worked, page.did[-1]), (True, "click Look for a table"))
    b.planner = w = Writer({"name": "find_table", "options": {"start": {"when": "all is right", "do": ["click «Look for a table» (button)"], "instead_of": "start"}}})
    b._early_jev, b._early_done = lambda: model, lambda *a, **k: None
    b.learn_from(b.goal)
    r = b.cook.find("find_table", "tables.example")
    same("what worked stands beside the old one, for the same thing and with its condition", [
        (o.name, o.thing, o.needs, o.ends) for o in r.options.values() if o.thing == "start"], [
        ("start", "start", "right", True), ("start_2", "start", "right", True)])
    has("it heard what the recipe has, and what was done instead", w.told[0], "start: all is right: click «Find» (button)", "other: click Look for a table")
    goal = goals.Goal("dinner in Rome", working=True)
    goal.plan = [goals.Job("x", call=b.cook.call(CALL))]
    page = Renamed(towns=("Rome, Italy",))
    page.names = {"Find": "Look for a table"}
    b2 = agent.Brain(model := Small("fill", "start_2"), Log(), env=page, planner=None)
    model.page = page
    b2.cook, b2.goal = b.cook, goal
    b2.by_recipe(goal, None)
    same("the next time without a detour", (goal.jobs[0].worked, len(model.picks), page.did[-1]), (True, 0, "click Look for a table"))

    b = brain(page := Renamed(towns=("Rome, Italy",)), model := Small("fill", "stuck"))
    model.page = page
    b.cook.mine = tempfile.mkdtemp()
    page.names = {"City": "Town"}
    b.goal.kind = "websites/food"
    b.by_recipe(b.goal, None)
    job = b.goal.jobs[0]
    same("a field is missing, so its options never could be done", job.never, ["fill", "city", "month"])
    b.goal.jobs.append(goals.Job("Look for a table in Rome", n=2, worked=True, instead_of=1, page="https://www.tables.example/", trace=(
        "https://www.tables.example/", ["click Town (text field): cursor in Town", "type 'Rome': new: Rome, Italy", "click Rome, Italy (menu item): Town: Rome, Italy now"])))
    b.planner = w = Writer({"name": "find_table", "options": {"city": {"when": "{city} isn't in yet", "do": [
        "click «Town» (text field)", "type {city}", "pick «{city}, *» (entry)"], "instead_of": "city"}}})
    b._early_jev, b._early_done = lambda: model, lambda *a, **k: None
    b.learn_from(b.goal)
    has("it got stuck, and then went without the recipe: both are told", w.told[0], "never was on the page", "fill, city", "without the recipe", "other: type 'Rome'")
    same("and that is learned once", (len(w.told), [j.learned for j in b.goal.jobs]), (1, [True, True]))
    goal = goals.Goal("dinner in Rome", working=True)
    goal.plan = [goals.Job("x", call=b.cook.call(CALL))]
    page = Renamed(towns=("Rome, Italy",))
    page.names = {"City": "Town"}
    b2 = agent.Brain(model := Small("fill", "start"), Log(), env=page, planner=None)
    model.page = page
    b2.cook, b2.goal = b.cook, goal
    b2.by_recipe(goal, None)
    same("a longer option takes the part that fits now", (goal.jobs[0].worked, page.did[1:4]), (True, ["click Town", "type Rome", "click Rome, Italy"]))

    r = b.cook.find("find_table", "tables.example")
    b.cook.count(r, {"city_2": "«Town» (text field) isn't there", "city": ""})
    b3 = brain(page := Form(), Model())
    b3.cook = b.cook
    run = atomizer.Running(b.cook.call(CALL))
    page.tabs, page.front = ["Start Page", "Tables"], 1
    s = b3.atomizer.look()
    b3.atomizer.tabs.see(s)
    same("the one that worked last", ("city" in b3.atomizer.stands(run, s)[1], "city_2" in b3.atomizer.stands(run, s)[1], run.best["city"]), (True, False, "city"))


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

    class Late(Form):  # the button to sort its list comes a moment after the list
        begun = 0.0

        def window_nodes(self, *a, **k):
            self.begun = self.begun or time.time()
            out = super().window_nodes(*a, **k)
            return out + [Node(2, "AXButton", "", "Sort", "", (.4, .7, .6, .73), part=(0., .13, 1., 1.))] * (time.time() - self.begun > .15 and "click Sort" not in self.did)

        def click(self, shot, x, y, *a, **k):
            if .7 <= y <= .73:
                self.did.append("click Sort")
                return "Clicked."
            return super().click(shot, x, y, *a, **k)
    TABLES["any page/read_sorted"] = {"says": "read it at {at}[, sorted by {by}]", "for": "reads it", "blanks": {"by": "text"}, "options": {
        "sort": {"when": "the {by} counts", "do": ["click «Sort» (button)"]}, "read": {"when": "it is there", "after": "sort", "do": ["read"], "ends": True}}}

    def read_of(call):
        b = brain(page := Late(), model := Model(), call)
        page.tabs, page.front, b.told = ["Start Page", "Tables"], 1, lambda *a: (page.did.append("read"), ("words", None))[1]
        pick0 = model.ask

        def pick(state, questions, images=None):
            model.picks = ["sort" if "sort" in questions.get("next", {}).get("criteria", {}) else "read"]
            return pick0(state, questions, images)
        model.ask = pick
        b.by_recipe(b.goal, None)
        return page.did
    was, atomizer.SETTLED_S = atomizer.SETTLED_S, .3
    same("what comes before the reading may still come: it waits until the page has come to rest", read_of(
        "read_sorted(at='tables.example', by='price')"), ["click Sort", "read"])
    same("not if the job says nothing of it", read_of("read_sorted(at='tables.example')"), ["read"])
    atomizer.SETTLED_S = was
    del TABLES["any page/read_sorted"]

    class Priced(Form):  # its price is only in the picture, and its list begins below the edge of the window
        def read_text(self, img):
            return [mac_actions.TextLine("$ 12", .45, .5, .5, .53)]

        def window_nodes(self, pid=None, beyond=False, letters=0, **_):
            return super().window_nodes() + [Node(2, "AXLink", "", "A table for two", "", (.4, 1.2, .6, 1.23), far=1, part=(0., .13, 1., 1.))] * beyond
    was, (atomizer.STILL_S, atomizer.SETTLED_S) = (atomizer.STILL_S, atomizer.SETTLED_S), (.2, .1)
    b = brain(page := Priced(), model := Model(look_there=.3), "read_all(at='tables.example')")
    page.tabs, page.front, ask2 = ["Start Page", "Tables"], 1, model.ask

    def unsure(state, questions, images=None):
        model.picks = [{"read": .6, "stuck": .4} if "read" in questions.get("next", {}).get("criteria", {}) else "stuck"]
        return ask2(state, questions, images)
    model.ask = unsure
    b.by_recipe(b.goal, None)
    atomizer.STILL_S, atomizer.SETTLED_S = was
    same("words from the picture are no change of the page: it comes to an end by itself", "nothing new has come" in str(b.goal.jobs[0].did), False)
    has("in doubt it hears of what stands further down, too", str([s.get("further_down_on_the_page") for s, _ in model.calls][1]), "A table for two")
    same("but not before", "further_down_on_the_page" in model.calls[0][0], False)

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


def behind():
    """Another app is in front of the browser: a job on a website gets the browser first, and nothing is typed into the other
    app, whatever the tab behind it holds."""
    class Desk(Form):
        app = "Safari"

        def front_app(self, was=None):
            return (self.app, 1 if self.app == "Safari" else 2)

        def window_nodes(self, *a, **k):
            return super().window_nodes(*a, **k) if self.app == "Safari" else [
                Node(1, "AXTextArea", "", "", "My list", (.1, .1, .9, .9), cursor=True)]

        def open_app(self, name):
            self.did.append(f"switch to {name}")
            self.app = name
            return "Switched."
    b = brain(page := Desk(towns=("Rome, Italy",)), Model("fill", "start", look_right=.9), CALL, "read_it(at='tables.example')", CALL.replace("Rome", "Bern"))
    b.told = lambda *a: ("words", None)
    b.by_recipe(b.goal, None)
    page.app, done = "TextEdit", len(page.did)
    b.jev.picks = ["go", "read"]
    b.by_recipe(b.goal, None)
    same("its tab is the one in front, behind the other app", (b.goal.jobs[1].worked, page.did[done:]), (True, ["switch to Safari"]))
    page.app, done = "TextEdit", len(page.did)
    b.jev.picks = ["stuck"]
    b.by_recipe(b.goal, None)
    same("a new search opens in the browser", page.did[done:][:2], ["switch to Safari", "type tables.example"])


def another_address():
    """The address leads to a page that isn't there: it is opened once more, and not for ever."""
    class Lost(Form):
        wrong = 1

        def press_keys(self, keys):
            out = super().press_keys(keys)
            if keys == "return" and self.wrong:
                self.wrong -= 1
                self.tabs[-1] = "Not found"
            return out

        def window_nodes(self, *a, **k):
            return super().window_nodes(*a, **k) + [Node(1, "AXWebArea", "", "", "https://tabls.example/", (0., .13, 1., 1.)), Node(
                2, "AXHeading", "", "404", "", (.4, .3, .6, .33), part=(0., .13, 1., 1.))] * (self.tabs[self.front] == "Not found")
    b = work(page := Lost(towns=("Rome, Italy",)), Model("fill", "start", look_right=.9))
    same("a page that isn't there is opened again", (page.did.count("type tables.example"), b.goal.jobs[0].worked), (2, True))
    page = Lost()
    page.wrong = 9
    b = work(page, Model())
    same("but not for ever", (page.did.count("type tables.example") < 4, b.goal.jobs[0].worked), (True, False))


def led_elsewhere():
    """A result can be a page of another site: the job is there then. It reads that one, and doesn't look for it all over again."""
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "recipes/any page/find_page.json")) as f:
        TABLES["any page/find_page"] = known = json.load(f)
    known["options"]["site"] = known["options"].pop("open")  # (the played model takes "open" whenever it is there)

    class Rules(Form):
        page = ""
        shows = {"": ("", []), "home": ("https://rules.example/", [("AXTextField", "Search", .3), ("AXStaticText", "All our rules", .4)]),
                 "results": ("https://rules.example/search", [("AXTextField", "Search", .3), ("AXLink", "The permit", .5), ("AXLink", "Other rules", .6)]),
                 "result": ("https://office.example/permit", [("AXHeading", "The permit costs 20", .3), ("AXLink", "Apply", .5)])}

        def window_nodes(self, *a, **k):
            url, things = self.shows[self.page if self.front else ""]
            tabs = [Node(1, "AXRadioButton", "AXTabButton", t, "1" if i == self.front else "", (.1 * i, .05, .1 * i + .09, .08)) for i, t in enumerate(self.tabs)]
            return tabs + [Node(1, "AXWebArea", "", "", url, (0., .13, 1., 1.))] * bool(url) + [
                Node(2, r, "", n, "", (.4, y, .6, y + .03), cursor=n == "Search" and self.cursor, part=(0., .13, 1., 1.)) for r, n, y in things]

        def press_keys(self, keys):
            if keys == "return" and self.page == "home":
                self.page = "results"
            elif keys == "return":
                self.tabs, self.front, self.page = [*self.tabs, "Rules"], len(self.tabs), "home"
            return "Pressed."

        def click(self, shot, x, y, *_, **__):
            n = next(n for n in self.window_nodes() if n.box[1] <= y <= n.box[3] and n.depth == 2)
            self.did.append(f"click {n.name}")
            self.cursor, self.page = n.name == "Search", "result" if n.name == "The permit" else self.page
            if n.name == "The permit" and self.opens:
                self.tabs, self.front = [*self.tabs, "Office"], len(self.tabs)
            return "Clicked."
    for new_tab in (False, True):
        b = brain(page := Rules(opens=new_tab), model := Model("site", "search", "pick", "read", look_there=.9), "find_page(at='rules.example', what='permit')")
        b.told = lambda shot, *a: (f"words of {shot.page}", None)
        b.by_recipe(b.goal, None)
        same("the page of the result is read, whosever it is", (b.goal.jobs[0].worked, page.did, [w for w, _ in b.goal.pages]), (
            True, ["type rules.example", "click Search", "type permit", "click The permit"], ["words of https://office.example/permit"]))
        has("and the model hears whose it is", str(model.calls[-1][0].get("page")), "office.example", "led here from rules.example")
        same("nor is the site opened anew there", "site" in model.calls[-1][1]["next"]["criteria"], False)
        same("before its page is in front it can only be opened, not be stuck", list(model.calls[0][1]["next"]["criteria"]), ["site"])
    del TABLES["any page/find_page"]


def in_an_app():
    """A recipe for an app: a command from its menus, and nothing of what one waits for in a browser."""
    TABLES["apps/textedit/new_document"] = {"at": "TextEdit", "says": "open a new document in TextEdit", "for": "an empty document",
                                            "done": "the field is empty", "options": {
        "open": {"when": "another app is in front", "do": ["open {at}"]},
        "new": {"when": "the field isn't empty", "do": ["menu «File > New»"], "ends": True}}}

    class Desk(Form):
        app, text = "Finder", "An old list"

        def front_app(self, was=None):
            return (self.app, 2)

        def window_nodes(self, *a, **k):
            return [Node(1, "AXTextArea", "", "", self.text, (.1, .1, .9, .9), cursor=True)] if self.app == "TextEdit" else [
                Node(1, "AXButton", "", "A file", "", (.1, .1, .2, .2))]

        def open_app(self, name):
            self.did.append(f"open {name}")
            self.app = name
            return "Opened."

        def menu_items(self, budget=0.0, pid=None):
            return [mac_actions.MenuItem("File > New", "cmd+n"), mac_actions.MenuItem("File > Open…", "cmd+o")]

        def press_menu(self, item):
            self.did.append(item.path)
            self.text = ""
            return "Chose it."
    b = work(page := Desk(), Model("new"), "new_document(at='TextEdit')")
    same("the app comes to the front, then its command", (page.did, b.goal.jobs[0].worked), (["open TextEdit", "File > New"], True))
    has("and what it brought is seen", str(b.goal.jobs[0].call and b.goal.jobs[0].running.steps[-1]), "new: done", "empty now")
    del TABLES["apps/textedit/new_document"]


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


    b = brain(Form(), Model(), "read_it(at='tables.example')", CALL)
    words = goals.Job("Open the article", read=True)
    same("a page that a recipe has read isn't read once more", [b.to_read(j) for j in (goals.Job("x", read=True, call=b.goal.plan[0].call), goals.Job(
        "x", read=True, call=b.goal.plan[1].call), words, goals.Job("x"), None)], [False, True, True, False, False])


    g, again = goals.Goal("dinner in Rome"), []
    for command, tabs, text in (("read it", "one tab", "Closed on Mondays"), ("read it", "two tabs", "Closed on Mondays"), ("search for bars", "", ""),
                                ("read it", "two tabs", "Open now")):
        g.jobs.append(job := goals.Job(command))
        if text:
            g.saw(f"Its tabs: {tabs}\nWhat the page says, from the top to the end:\n{text}", None, command)
        g.over(job, True)
        again.append(g.ways.open(g.stands(job := goals.Job("read it")), job.command))
    same("a job that read the very same page twice isn't begun once more, until another one has worked there, and that is said once", (
        again, sum("the very same words" in x for x in g.news), len(g.pages)), ([True, False, True, True], 1, 3))
    g, kept = goals.Goal("tidy up this folder"), []
    for screen, after, found in (("Finder, with old.txt", 0, ""), ("Finder, with old.txt and new.txt", 0, ""), ("a text", None, ""), ("a text", None, "It holds old.txt")):
        words = "".join(p.get("text", "") for p in g.message(f"The screen now: {screen}", None, after=after))
        kept.append(words.count("The screen when the goal was said: Finder, with old.txt and new.txt"))
        g.answered(goals.Turn("next", found=found))
    words = "".join(p.get("text", "") for p in g.message("The screen now: a text", None))
    same("what \"this folder\" means is told until it is noted, as it was last", (kept, "when the goal was said" in words, "It holds old.txt" in words), (
        [0, 0, 1, 1], False, True))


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


def pictured(page):
    """A page whose picture the language model can get, too."""
    page.no_shot, page.screenshot = (lambda p=p, j=j: Look(p, j, 1000, 1000, (0, 0, 1000, 1000)) for p, j in ((None, ""), ("a picture", "eA==")))
    return page


def begun_ahead():
    """While the language model is still at its plan, the ground is prepared. The job of the plan goes on from there."""
    class Thinks:
        """Plays the language model: its plan comes once something has happened."""
        model, last_ms = "made up", 1.0

        def __init__(self, when, *jobs):
            self.when, self.jobs, self.told = when, jobs, []

        def next(self, told, *_):
            self.told.append(told)
            end = time.time() + 3
            while not self.when() and time.time() < end:
                time.sleep(.002)
            return goals.Turn("next", [goals.Job(j, raw=j) for j in self.jobs], true_when=["A table is free"], raw="{}")

    def dinner(page, model, when, *jobs):
        b = brain(pictured(page), model)
        b.goal, b.planner = goals.Goal("dinner in Rome on March 5", working=True, folders=["websites/food"]), Thinks(when, *(jobs or (CALL,)))
        b.next_jobs(b.goal, page.no_shot())
        ready = list(page.did)
        while b.goal.plan and b.goal.plan[0].call and not b.pending:
            b.by_recipe(b.goal, b._after)
        return b, ready
    could = {"find_table at tables.example": .8, "none": .2}
    whole = ["type tables.example", "click City", "type Rome", "click Rome, Italy", "click Friday, March 5, 2027", "click Find"]
    page = Form(towns=("Rome, Italy",))
    late, options = [0], TABLES["websites/food/tables/find_table"]["options"]

    def later():  # (the plan comes when nothing more could be prepared for a while)
        late[0] += "Tables" in page.tabs
        return late[0] > 40
    options["unfold"] = {"when": "the form is folded", "do": ["click «People» (button)"]}
    b, ready = dinner(page, model := Model("unfold", "fill", "start", look_right=.9, begin=could), later)
    del options["unfold"]
    same("the site is opened meanwhile, and nothing is clicked there before the details are known", (ready, page.did[1]), (whole[:1], "click People"))
    page, late = Form(towns=("Rome, Italy",)), [0]
    b, ready = dinner(page, model := Model("fill", "start", look_right=.9, begin=could), later)
    same("the job of the plan goes on in that tab", (page.did, page.tabs, b.goal.jobs[0].worked), (whole, ["Start Page", "Tables", "Free tables"], True))
    same("the model picks what to begin from the recipes that open their site by themselves", list(model.calls[0][1]["begin"]["criteria"]),
         ["find_table at tables.example", "none"])
    early = [q["next"]["criteria"] for state, q in model.calls if "in a moment" in str(state.get("details"))]
    same("it hears that the details are still to come, and until then the last click isn't even offered", (len(early) > 0, "start" in str(early)), (True, False))
    has("the job knows what was done for it before its turn", str(b.goal.jobs[0].went), "open", "fill", "start")
    page = Form(towns=("Rome, Italy",))
    b, ready = dinner(page, Model("fill", "start", look_right=.9, begin=could), lambda: True)
    same("a plan that is there at once isn't held up", (page.did, len(page.tabs), b.goal.jobs[0].worked), (whole, 3, True))
    for begin in ({"find_table at tables.example": .45, "none": .55}, {"find_table at tables.example": .1, "none": .9}):
        page, late = Form(towns=("Rome, Italy",)), [0]
        thinks = iter(range(40))
        b, ready = dinner(page, Model("fill", "start", look_right=.9, begin=begin), lambda: next(thinks, None) is None)
        same("nothing is begun that the goal may not need", (ready, page.did), ([], whole))
    page, late = Form(towns=("Rome, Italy",), lies_over="Accept all cookies"), [0]
    b, ready = dinner(page, Model("other", "fill", "start", look_right=.9, begin=could), later, "Open the website bars.example")
    same("no small step before the details are there; another plan is followed", (ready, [j.command for j in b.goal.plan], bool(b.goal.ahead)),
         (whole[:1], ["Open the website bars.example"], True))
    page, late = Form(towns=("Rome, Italy",)), [0]
    thinks = iter(range(40))
    b, ready = dinner(page, Model("fill", "start", look_right=.9, risky=.9, begin=could), lambda: next(thinks, None) is None, "Open the website bars.example")
    same("nothing that needs a yes is begun, and it isn't asked for", (ready, bool(b.pending)), ([], False))


def ahead_and_the_rest():
    """What can come in between while the ground is prepared, through the whole loop of a goal: a stop, an answer that doesn't come, a job
    about the page or the folder in front, a question, a page of the person's own."""
    TABLES["apps/studio/begin"] = {"at": "Studio", "says": "begin a model in {colour}", "for": "the beginning of every model", "blanks": {"colour": "a colour"}, "options": {
        "open": {"when": "another app is in front", "do": ["open {at}"]},
        "views": {"when": "there is one view", "do": ["click «Views» (button)"]},
        "mirror": {"when": "it has no mirror", "needs": "views", "do": ["click «Mirror» (button)"]},
        "colour": {"when": "it isn't {colour}", "needs": "mirror", "do": ["click «{colour}» (button)"]},
        "empty": {"when": "it is {colour}", "needs": "colour", "do": ["click «Empty» (button)"], "ends": True}}}
    MODEL, STEPS = "begin(at='Studio', colour='Green')", ["open Studio", "click Views", "click Mirror", "click Green", "click Empty"]

    class World(Form):
        """The browser, a document, and an app in which each click leaves its mark. comes: so many looks until its window is there."""
        def __init__(self, app="Safari", comes=0, **more):
            super().__init__(**more)
            self.app, self.comes, self.made = app, comes, []

        def front_app(self, was=None):
            return self.app, 1

        def open_app(self, name):
            self.did.append(f"open {name}")
            self.app = name
            return "Opened."

        def open_url(self, url):  # (as macOS does it, when another app is in front)
            self.app = "Safari"
            self.type_text(url.split("//")[1])
            return self.press_keys("return")

        def window_nodes(self, *a, **k):
            if self.app == "Safari":
                return super().window_nodes(*a, **k)
            if self.app == "Studio" and self.comes:
                self.comes -= 1
                return []
            names = [*("Views", "Mirror", "Green", "Red", "Empty"), *(f"has {x}" for x in self.made)] if self.app == "Studio" else ["invoice.pdf"]
            return [Node(1, "AXButton", "", n, "", (.1, .1 + .05 * i, .3, .13 + .05 * i)) for i, n in enumerate(names)]

        def click(self, shot, x, y, *a, **k):
            if self.app == "Safari":
                return super().click(shot, x, y, *a, **k)
            self.made.append(next(n.name for n in self.window_nodes() if n.box[1] <= y <= n.box[3]))
            self.did.append(f"click {self.made[-1]}")
            return "Clicked."

    class Thinks:
        """Plays the language model: each answer comes once something has happened. A text is a job, an exception is raised."""
        model, last_ms = "made up", 1.0

        def __init__(self, *answers):
            self.answers, self.told = list(answers), []

        def next(self, told, *_):
            self.told.append("\n".join(p.get("text", "(picture)") for p in told))
            when, answer = self.answers.pop(0)
            end = time.time() + 3
            while not when() and time.time() < end:
                time.sleep(.002)
            if isinstance(answer, BaseException):
                raise answer
            return replace(answer, raw="{}") if isinstance(answer, goals.Turn) else goals.Turn(
                "next", [goals.Job(j, raw=j) for j in answer], last="yes", true_when=["It is done"], raw="{}")

    def goal(page, model, begin, *answers, said="a model of a table"):
        b = brain(pictured(page), model)
        b.planner, b.goal = Thinks(*answers), goals.Goal(said, working=True, folders=["websites/food", "apps"])
        model.answers.setdefault("begin", {begin: .9, "none": .1})
        b.about_goal, b.learn_from, b.reached = lambda goal: None, lambda goal: None, lambda goal, shot, say="": seen.append(("the end", front(page))) or True
        carry = b.carry_out
        b.carry_out = lambda job, shot, first=None: carry(job, shot, first) if job.call else seen.append((job.command, front(page))) or True
        return b

    def front(page):
        return page.tabs[page.front] if page.app == "Safari" else page.app

    def go(b):
        b._stop, b.goal.resting = threading.Event(), False
        return b._pursue(b.goal, None, None)
    done, seen = goals.Turn("done", say="There it is."), []
    STUDIO, TABLE = "begin at Studio", "find_table at tables.example"
    at_once = lambda: True  # noqa: E731
    picks = ["views", "mirror", "colour", "empty"]

    page = World(comes=60)
    b = goal(page, Model(*picks), STUDIO, (lambda: "Mirror" in page.made, [MODEL]), (at_once, done))
    same("an app is set up as far as it goes without the details, also when its window takes a while to come", (go(b), page.did), (True, STEPS))
    same("a tab of the browser isn't its place", [x for x in b.atomizer.tabs.lines() if "model" in x or "Studio" in x], [])

    page = World()
    b = goal(page, Model(*picks), STUDIO, (lambda: b._stop.is_set(), done), (at_once, [MODEL]), (at_once, done))
    click = page.click
    page.click = lambda *a, **k: (click(*a, **k), page.made[-1] == "Mirror" and b._stop.set())[0]
    same("a stop while it is prepared", (go(b), page.did), (False, STEPS[:3]))
    page.click = click
    same("and on: nothing is begun a second time", (go(b), page.did), (True, STEPS))

    page = World()
    b = goal(page, Model(begin={"none": .9, STUDIO: .1}), STUDIO, (lambda: b._stop.is_set(), done), (at_once, done))
    threading.Timer(.1, lambda: b._stop.set()).start()
    same("a question that got no answer is asked again, though nothing has changed", (go(b), go(b)), (False, True))

    page = World()
    b = goal(page, model := Model(*picks), STUDIO, (lambda: "Mirror" in page.made, goals.PlannerError("no answer")), (at_once, [MODEL]), (at_once, done))
    try:
        go(b)
    except goals.PlannerError:
        page.did.append("(on)")
    same("nor when the plan didn't come", (go(b), page.did), (True, [*STEPS[:3], "(on)", *STEPS[3:]]))

    page = World(towns=("Rome, Italy",))
    b = goal(page, Model("fill", "start", look_right=.9), TABLE, (lambda: "Tables" in page.tabs, goals.PlannerError("no answer")), (at_once, [CALL]), (at_once, done))
    try:
        go(b)
    except goals.PlannerError:
        go(b)
    has("the page that the goal was said at isn't lost when something else is in front", b.planner.told[1], "The screen when the goal was said: Safari is in front, window «Start Page»",
        "The screen now: Safari is in front, window «Tables»", "(picture)")

    page = World()
    b, ask = goal(page, model := Model(*picks), STUDIO, (lambda: lost == [1], [MODEL]), (at_once, done)), model.ask
    lost = []

    def loses(state, questions, images=None):
        if page.made == ["Views"] and not lost:
            lost.append(1)
            raise decide.DecisionError("the network")
        return ask(state, questions, images)
    model.ask = loses
    same("nor when a request got lost in between", (go(b), page.did), (True, STEPS))

    for app, own in (("Safari", "Start Page"), ("Preview", "Preview")):
        seen.clear()
        page = World(app, towns=("Rome, Italy",))
        b = goal(page, Model("back", "fill", "start", look_right=.9), TABLE, (lambda: "Tables" in page.tabs, ["Open the programme on this page", CALL]), (at_once, done))
        same(f"a job about what was in front finds it there again ({app}), and the begun one goes on afterwards", (go(b), seen[0], len(page.tabs), page.did.count("type tables.example")),
             (True, ("Open the programme on this page", own), 3, 1))
    page = World()
    b = goal(page, Model(*picks), STUDIO, (lambda: "Mirror" in page.made, ["Open the programme on this page", MODEL]), (at_once, done))
    same("an app is opened again for it", (go(b), page.did), (True, [*STEPS[:3], "open Safari", "open Studio", *STEPS[3:]]))
    seen.clear()
    page = World()
    b = goal(page, Model(), TABLE, (lambda: "Tables" in page.tabs, done))
    same("so does the check of an answer that was on the page all along", (go(b), seen), (True, [("the end", "Start Page")]))

    page = World(towns=("Rome, Italy",))
    b = goal(page, Model("back", "fill", "start", look_right=.9), TABLE, (lambda: "Tables" in page.tabs, goals.Turn("ask", question="Which day?")), (at_once, [CALL]), (at_once, done))
    same("it asks, with the person's own page in front again", (go(b), b.goal.ask, front(page)), (False, "Which day?", "Start Page"))
    b.goal.ask, b.goal.heard = "", ["March 5"]
    go(b)
    has("the language model gets the page that the goal was said at", b.planner.told[1], "The screen now: Safari is in front, window «Start Page»")
    same("the page is opened once", (len(page.tabs), page.did.count("type tables.example")), (3, 1))

    page = World(towns=("Rome, Italy",))
    b = goal(page, model := Model("back", "fill", "start", look_right=.9), TABLE, (lambda: "Tables" in page.tabs, ["Open the programme on this page"]), (at_once, [CALL]), (at_once, done))
    g, press = b.goal, page.press_keys
    page.press_keys = lambda keys: (press(keys), keys == "return" and g.heard.append("but not at Tables"))[0]
    seen.clear()
    go(b)
    same("what is said while the plan is made is heard before anything is begun", ("Open the programme on this page" in str(seen), "but not at Tables" in b.planner.told[1]), (False, True))
    g = goals.Goal("dinner", folders=["websites/food"], heard=["but not at Tables"])
    goals.beginning(model, g, {TABLE: "a table"}, {})
    same("also when it is picked what to prepare", model.calls[-1][0]["the_goal"], "dinner; but not at Tables")

    for stops in (False, True):  # the decision model takes long: neither the plan nor a stop waits for it
        page = World(towns=("Rome, Italy",))
        b, ask, took = goal(page, model := Model("fill", "start", look_right=.9), TABLE, (lambda: stops and b._stop.is_set(), [CALL]) if stops else (at_once, [CALL]), (at_once, done)), model.ask, []
        model.ask = lambda state, q, images=None: ("begin" in q and time.sleep(.5), ask(state, q, images))[1]
        by = b.by_recipe
        b.by_recipe = lambda *a: (took.append(time.time() - began), by(*a))[1]
        stops and threading.Timer(.05, lambda: b._stop.set()).start()
        began = time.time()
        go(b)
        same(f"a slow pick holds up nothing, a stop: {stops}", (took[0] if took else time.time() - began) < .3, True)

    page = World(towns=("Rome, Italy",), slow=200)
    b, began, took = goal(page, Model("fill", "start", look_right=.9), TABLE, (lambda: page.did, [CALL]), (at_once, done)), time.time(), []
    by = b.by_recipe
    b.by_recipe = lambda *a: (took.append(time.time() - began), by(*a))[1]
    g = b.goal
    go(b)
    same("nor does a page that is still loading, and it doesn't count as a failure", (took[0] < .4, g.jobs[0].tried.get("open", "")), (True, ""))

    seen.clear()  # a window with one tab, which it doesn't show: the page's own name tells which one it was
    page = World(towns=("Rome, Italy",), hides=True)
    page.tabs = ["Mail: our trip"]
    b = goal(page, Model("back", "fill", "start", look_right=.9), TABLE, (lambda: "Tables" in page.tabs, ["Open the programme on this page", CALL]), (at_once, done))
    same("a page that was alone in its window is found again", (go(b), seen[0], page.did[-1], len([x for x in page.did if x == "type tables.example"])), (
        True, ("Open the programme on this page", "Mail: our trip"), "click Find", 1))
    has("and the language model was told it", b.planner.told[0], "window «Mail: our trip»")

    for app in ("Safari", "Preview"):  # (from another app, the browser is another state than the one it was opened in)
        page, since = World(app, towns=("Rome, Italy",)), []
        page.tabs = ["Mail: our trip"]

        def reads_on():  # the person goes back to a page of their own while the plan is made
            if "Tables" in page.tabs and not since:
                page.front = 0
                since.append((time.time(), len(page.did)))
            return bool(since) and time.time() - since[0][0] > .15 and seen.append((front(page), page.did[since[0][1]:])) is None
        seen.clear()
        b = goal(page, Model("back", "fill", "start", look_right=.9), TABLE, (reads_on, [CALL]), (at_once, done))
        same(f"who goes elsewhere meanwhile is left alone until the plan is there ({app})", (go(b), seen[0], page.did.count("type tables.example"), page.did[-1]), (
            True, ("Mail: our trip", []), 1, "click Find"))

    tabs, shot = atomizer.Tabs(), Shot(None, "", 1000, 1000, (0, 0, 1000, 1000))
    shot.app = "Safari"

    def window(title, page="", *row):  # a look at a window: its title, the address, and its tabs if it shows them
        shot.things, shot.page, shot.context = [eyes.Thing(n, "tab", "", (0, 0, .1, .1), state="in front" if n == title else "", own=True, el=el)
                                                for n, el in row], page, {"window_title": title}
        return tabs.see(shot)
    one = window("Mail: our trip", "https://mail.example/trip")
    same("one tab is the same one, also when its name isn't known at a look, or when it went on to another page",
         [window("", "https://mail.example/trip") is one, one.title, window("Mail: all", "https://mail.example/all") is one, one.before], [True, "Mail: our trip", True, "Mail: our trip"])
    two = window("Tables", "https://www.tables.example/", ("Mail: all", "a"), ("Tables", "b"))
    same("when a second one comes, both are shown, and the first is known", (two is one, tabs.row[0] is one, one.el), (False, True, "a"))
    same("when that is closed, the other one is left", (window("Mail: all", "https://mail.example/all") is one, one.el, window("Mail: new", "https://mail.example/new") is one), (True, None, True))

    for front_ in (True, False):  # an older tab of that site, from another job, isn't its own
        page = World(towns=("Rome, Italy",))
        page.tabs, page.front = ["Free tables for Bern", "Start Page"], 1
        first = [CALL] if front_ else ["Open the programme on this page", CALL]
        b = goal(page, model := Model(*([] if front_ else ["back"]), "fill", "start", look_right=.9), TABLE, (lambda: "Tables" in page.tabs, first), (at_once, done))
        b.atomizer.look()
        b.atomizer.tabs.row = [atomizer.Tab("Free tables for Bern", page="https://www.tables.example/free", at="tables.example", job="find a table in Bern"), atomizer.Tab("Start Page")]
        go(b)
        same(f"it goes on in its own tab, and isn't sent back when that is in front ({front_})", (page.did[-1], page.tabs[-1], [x for x in page.did if "Bern" in x], any(
            "back" in q["next"]["criteria"] for _, q in model.calls if "next" in q)), ("click Find", "Free tables", [], not front_))

    page = World(towns=("Rome, Italy",))
    page.tabs, page.city = ["Tables"], "Lisbon, for my mother"
    b = goal(page, Model("fill", "start", look_right=.9), TABLE, (iter([0] * 60 + [1]).__next__, ["Open the website bars.example"]), (at_once, done))
    g = b.goal
    go(b)
    same("a page of that site that is there already can be the person's own: nothing is done there ahead", (page.did, page.city, g.ahead), ([], "Lisbon, for my mother", None))

    page = World(towns=("Rome, Italy",))
    b = goal(page, Model("read", "fill", "start", look_right=.9), TABLE, (lambda: "Tables" in page.tabs, ["read_it(at='tables.example')", CALL]), (at_once, done))
    g = b.goal
    go(b)
    same("another job was at that place in between: the begun one starts anew, as nothing is as it was left", ([j.worked for j in g.jobs], g.jobs[1].running.steps[0].split(":")[0]), ([True, True], "fill"))
    del TABLES["apps/studio/begin"]


def the_first_job():
    """The first job of an answer goes the same way as those after it: put aside it comes back, and stopped it goes on."""
    for how in ("later", "stopped"):
        b, order = brain(pictured(Form(towns=("Rome, Italy",))), Model()), []
        jobs = [goals.Job(c, raw=c) for c in (CALL, "read_it(at='bars.example')")]
        turns = [goals.Turn("next", jobs, last="yes", true_when=["It is done"], raw="{}"), goals.Turn("done", say="There it is.", raw="{}")]
        b.planner = type("P", (), {"last_ms": 1.0, "next": lambda self, *a: turns.pop(0)})()
        b.goal, b.about_goal, b.learn_from, b.reached = goals.Goal("dinner"), lambda goal: None, lambda goal: None, lambda *a: True

        def run(job, shot=None, more=(), until=None):
            order.append(job.call.at.split(".")[0])
            job.running = job.running or f"what is known of {order[-1]}"
            if len(order) == 1:
                return None if how == "later" else (b._stop.set(), False)[1]
            order[-1] += f", {job.running}" if order[-1] == order[0] else ""
            return True
        b.atomizer.run = run
        for _ in range(2):
            b._stop = threading.Event()
            if b._pursue(b.goal, None, None):
                break
        again = "tables, what is known of tables"
        same(f"the first job of an answer, {how}", order, ["tables", "bars", again] if how == "later" else ["tables", again, "bars"])

    ASK = goals.Turn("ask", question="For how many?", raw="{}")
    for how, between in (("a lost request", None), ("a stop", None), ("a stop just as a step begins", None), ("a stop, and a question first", ASK)):
        page, lost = pictured(Form(towns=("Rome, Italy",))), []
        b = brain(page, model := Model("fill", "start", look_right=.9))
        turns = [goals.Turn("next", [goals.Job(CALL, raw=CALL)], last="yes", true_when=["It is done"], raw="{}"), *([between, goals.Turn(
            "next", [goals.Job(CALL, raw=CALL)], last="yes", raw="{}")] if between else []), goals.Turn("done", say="There it is.", raw="{}")]
        b.planner = type("P", (), {"last_ms": 1.0, "next": lambda self, *a: turns.pop(0)})()
        b.goal, b.about_goal, b.learn_from, b.reached = goals.Goal("dinner"), lambda goal: None, lambda goal: None, lambda *a: True
        ask, click, g = model.ask, page.click, b.goal

        def breaks(state, questions, images=None):
            if how == "a lost request" and page.city.startswith("Rome") and not lost:
                lost.append(1)
                raise decide.DecisionError("the network")
            return ask(state, questions, images)

        def stops(*a, **k):
            said = click(*a, **k)
            begins = how == "a stop just as a step begins"
            if how != "a lost request" and (begins or page.city.startswith("Rome")) and not lost:
                lost.append(1)
                b._stop.set()
                model.picks.insert(0, "fill" if begins else "date")
            return said
        model.ask, page.click = breaks, stops
        for more in ("and quickly", "for two", ""):  # (then the language model is asked first)
            b._stop, g.resting, g.ask = threading.Event(), False, ""
            try:
                if b._pursue(g, None, None):
                    break
            except decide.DecisionError:
                pass
            g.heard += [more] if between else []
        same(f"a job goes on after {how}, with all it knows", (page.did.count("type Rome"), [j.worked for j in g.jobs], str(g.jobs[-1].went).count("fill") > 0), (1, [True], True))

    b = brain(Form(), Model())
    b._after, b._pursue = "the last look of the goal before", lambda goal, shot, after: b._after
    same("a goal doesn't begin with an old look", b.pursue(goals.Goal("dinner")), None)


def names_as_written():
    b = brain(Form(), Model())
    call = b.cook.call(CALL.replace("Rome", "St. John\u2019s (Canada) | East"))
    same("a name may be written in another way on the page, words that are typed may not", [call.move(x) for x in (
        "pick «{city}, *» (entry)", "type {city} into «City» (text field)")], [
        "pick «St* John*s *Canada* * East, *» (entry)", "type St. John\u2019s (Canada) | East into «City» (text field)"])
    call = b.cook.call(CALL.replace("Rome", "A city whose name is so long that no page would tell all of it to the end"))
    same("of a long name the beginning is enough", call.move("pick «{city}*» (entry)"), "pick «A city whose name is so long that no page would tell all of**» (entry)")


def calls():
    same("a call", book.parse("find_table(at='a.com', city='L\\'Aquila', n=\"2\")"), ("find_table", {"at": "a.com", "city": "L'Aquila", "n": "2"}))
    same("a job in words is none", book.parse("Open the website a.com (the second one)"), None)
    c = book.Call(book.Recipe("x"), {"by": "price"})
    same("words in brackets are said only if the job has their detail", [f(x) for x in ("complete[, by {by}]", "complete[, in {n} days]", "«[x] {n}»") for f in (
        c.fill, c.known)], ["complete, by price", True, "complete", True, "«[x] {n}»", False])
    b = brain(Form(), Model())
    same("in words", str(b.cook.call(CALL)), "find a table in Rome on Friday, March 5, 2027 at tables.example")
    has("for the language model", next(x for x in b.cook.names("websites/food") if x.startswith("find_table")), "find_table(at, city (a city), date (a day like 2027-05-31), people)", "Known at tables.example")
    same("another country's address is the same site", book.same_site("https://www.kayak.co.uk/flights", "kayak.com"), True)
    ours, shot = atomizer.Running(book.Call(book.Recipe("x"), {"at": "kayak.co.uk"})), Shot(None, "", 1000, 1000, (0, 0, 1000, 1000))
    shot.app, homes = "Safari", []
    for shot.page, at in (("https://www.kayak.com/", "kayak.com"), ("https://www.kayak.co.uk/", "kayak.com"), ("https://www.kayak.com/", "kayak.co.uk"), ("https://www.kayak.com/", ""), ("", "kayak.co.uk"), ("", "kayak.com")):
        b.atomizer.tabs.front = atomizer.Tab("KAYAK", page=shot.page, at=at)
        homes.append(b.atomizer.home(ours, shot))
    same("but a page that was opened for one country isn't the one of another, unless the site leads there by itself", homes, [False, True, True, True, True, False])
    same("another part of it isn't", book.same_site("https://www.google.com/search?q=a", "google.com/travel"), False)


if __name__ == "__main__":
    for check in (calls, names_as_written, in_one_go, begun_ahead, ahead_and_the_rest, the_first_job, several_fit, surprises, slow_pages, missed_click, not_known, no_circles, by_meaning, learns, repairs, by_eye, nothing_of_it, behind, another_address, led_elsewhere, in_an_app, called, told, conditions, rows_of_jobs):
        check()
    print("\n".join(wrong) or "Recipes: one pick, all its moves, and no step after a surprise.")
    sys.exit(bool(wrong))
