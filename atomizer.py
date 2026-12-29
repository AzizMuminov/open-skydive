"""The atomizer for the jobs of a goal: from a recipe with its details to single clicks.

A job is a recipe with its blanks filled in (book.py). For each round it looks at the screen, offers the
options of the recipe that can be done there, and the decision model picks one. Then the hands do all the
moves of that option, one or ten, each as soon as its own thing is there. At the first surprise the
option ends: what is done until then counts, and the model picks anew.

A job is always in a state (State): the page in front, what stands in the fields, what of the recipe can be
done there and what is done. Everything goes by it, on any page and in any app:

    it sees what a person sees: things by their names, and where a page doesn't tell those in time, the
    words from a picture (Brain.near). What it can't know doesn't count as gone
    nothing is done before the effect of the last move is known: effect() waits for what the move should
    bring, longer while something is loading, and says whether it came
    a way that was taken from a state isn't offered there again until a new state comes (ways.py), so
    nothing can go in circles, whatever it is
    an answer counts only for the state that it was given for: while the model answers, it looks again
    only the clock runs out: when nothing has come for so long, the job doesn't go on here
    what the model hasn't picked isn't done, also when there is only one way

    offers()    which options can be done on this screen: not what is done already, and not what changed
                nothing twice
    ask()       the whole call to the model: the goal in one line, the job, the recipe's context, what it
                has found and done, the screen; and the questions: which option, what the recipe looks
                for, and whether something there is the person's alone
    do()        the moves of an option
    Running     a recipe under way. It is a state of its own and can be put aside
    Tabs        which site is in which tab, and which job ended there

The code only finds things by their names, counts and compares. Which option, how often, which one of
several things with such a name: all of that is the model's pick. Where no recipe's option fits, it takes
one small step of its own (Brain.in_steps), and where nothing of the recipe is on the page, all of them.
"""

from __future__ import annotations

import contextlib
import copy
import datetime
import re
import time
from dataclasses import dataclass, field

import book
import clock
import decide
import eyes
import mac_actions
from ways import Steps, Ways

THERE_S = 3.0        # so long a move waits for its thing,
LIST_S = 4.0         # and so long for the list that typing brings
EFFECT_S = 2.5       # so long the effect of a move may take to come,
REST_S = 0.7         # a list of entries that is the same for so long has come
STILL_S = 5.0        # nothing more comes to a page on which nothing has changed for so long
PATIENCE = 20.0      # and so long anything at all that is on its way: a page, results, the next state
AGAIN_S = 0.05       # between two looks for the same thing
STEADY = 0.06        # s: the cursor is in a field once it was there twice, so far apart
AT_ONCE = 0.4        # s: a window that an app draws by itself shows by then what a click has opened
LAGS_S = 2.0         # so long a page with a new address may still show the one before it
PAGE = "a page"      # what comes `then`: a page of its own, whosever it is, and the job goes on there
MISSED_S = 0.9       # a field that has no cursor so long after the click on it has missed that
A_MOMENT = 0.3       # s: when the model picks to wait
SLOW_S = 0.45        # a look that takes longer isn't taken again while the model answers
YES = 0.5
CLEARLY = 0.6        # what an option needs is there, this surely: then it doesn't wait for it any more
SURE, SETTLED_S = 0.75, 1.0  # less sure than that, an option that ends the job waits until the page is still
NOW_AND_THEN = 1.0   # s: so often it looks whether something more can be prepared, while the plan is being made
OPEN = ["open {at}"]  # the moves of an option that brings up the place of its job, and nothing else
TOLD = 6000          # letters of what is on the screen are told, a line of a list as one row,
MORE = 120           # of what stands further down so many things, where it is in doubt
LETTERS = 70         # and so many of each name
MOST_THERE = 25      # things of a kind that are noted where one of the recipe is missing
MONTHS = ("january february march april may june july august september october november december").split()
_MONTH = "|".join(f"{m[:3]}(?:{m[3:]})?" for m in MONTHS)
DATES = (re.compile(rf"\b(?P<m>{_MONTH})\.? (?P<d>\d{{1,2}})(?:st|nd|rd|th)?,? (?P<y>\d{{4}})\b", re.I),
         re.compile(rf"\b(?P<d>\d{{1,2}})(?:st|nd|rd|th|\.)? (?P<m>{_MONTH})\.?,? (?P<y>\d{{4}})\b", re.I))
MONTH_OF = re.compile(rf"\b(?P<m>{_MONTH})\.? (?P<y>\d{{4}})\b", re.I)
REF = re.compile(r"«([^»]*)»(?: in «([^»]*)»)?(?: \(([a-z -]+)\))?")
DRAW = re.compile(r"(?P<points>[^«]+?)(?P<above> from above)? in (?P<name>«[^»]+»)(?: \((?P<wide>[\d.]+) wide\))?(?: with (?:(?P<held>\w+)\+)?(?P<button>left|right) click)?")
WIDE, HIGH = 100, 70  # the measure of a drawing
A_NAME, A_WORD = 8, 5  # letters: so long are a name and a word in it that can be told although one letter was read wrong,
A_PICTURE = 2        # and so much a little picture in front of it can be taken for
LIKE = {"entry": [("option", "menu item", "item", "link", "button")], "button": [("menu button", "pop-up menu", "link")],
        "option": [("tab", "button", "checkbox", "entry")], "text": [("entry", "option", "button", "item")],
        "text field": [("search field", "text area"), ("pop-up menu", "button")]}  # (some open the field with a button)
ENTRIES = ("entry", "option", "menu item")  # of a list that opens over the page
CLICKED = {*eyes.WHOLE, "item"} - {"heading", *eyes.FIELDS}  # one visit a site has a button there, another one a tick box
OTHER = {
    "other": "none of the others does what is needed now, but something else on the page does",
    "wait": "what is needed is still on its way, such as a list or the results. Not while one of the others can be "
            "done: a page can be used while it is still loading",
    "done": "all of the job is done",
    "stuck": "the job can't be done here: what it needs isn't on this page and won't come"}


COVERED = OTHER["other"] + (": closing a notice or an offer that covers it, or a thing that none of them uses")  # said only
#           while something does lie over the page: else it went looking for a notice instead of reading a list
LEAVE = {"type": "noul", "instructions":  # asked while other jobs wait. As one more option of the big question it
         "The `other_jobs` can go on while this page is still at work. Is it better to do them first and to come "
         "back to it then? Yes if it was loaded again, or still searches or fetches offers. No if it is only "  # was
         "opening, such as a form or a home page: that takes a second."}  # hardly ever picked


# what "right" asks before the last click of any form, where the recipe has no words of its own for it
RIGHT = ("Is the form set to just what the job says: {}, and no other place or day beside it? It can stand in the fields "
         "or on the buttons. A short name, a code or another way to write it is right, too.")


class Surprise(Exception):
    """A move can't be made now: its thing isn't there, or something lies over it."""


class Missing(Surprise):
    """Its thing isn't there: maybe the page has changed for good. there: what is there of that kind."""

    def __init__(self, what: str, there: list[str] = ()):
        super().__init__(f"{what} isn't there")
        self.there = there


@dataclass(frozen=True)
class State:
    """Where a job stands, as far as it matters for what comes next. What changes by itself on a page, such
    as an advert, is no part of it."""
    place: str             # the page in front, without its details
    loading: bool
    fields: frozenset      # what stands in them
    days: tuple            # what a calendar shows
    can: frozenset         # the options that can be done here, and with which of its moves each begins
    done: frozenset


@dataclass
class Running:
    """A recipe under way: what it has found and done."""
    call: book.Call
    found: dict[str, str] = field(default_factory=dict)
    done: dict[str, dict] = field(default_factory=dict)  # an option, and what the fields held after it,
    brought: dict[str, str] = field(default_factory=dict)  # and in words what it brought
    state: State | None = None
    since: float = 0.0                                   # when something came last: a new state, or what a
    #                                                       step should bring
    waiting: float = 0.0                                 # since when it waits
    seen: object = None                                  # the last look at the page, and since when it
    changed: float = 0.0                                 # is as it is
    went: tuple | None = None                            # the last option, and the looks it began with
    ways: Ways = field(default_factory=Ways)             # those taken from each state,
    small: Steps = field(default_factory=Steps)          # and the small steps from each screen
    bare: set = field(default_factory=set)               # pages on which it waited for something it knows
    last: str = ""
    steps: list[str] = field(default_factory=list)
    best: dict[str, str] = field(default_factory=dict)   # of several options for the same thing: the one to take now
    tried: dict[str, str] = field(default_factory=dict)  # how each option went the last time: "", or what was wrong
    there: list[str] = field(default_factory=list)       # what the page had where a thing of the recipe was missing
    scrolled: str | None = None                          # the way it has just scrolled
    told: set[str] = field(default_factory=set)          # what stood on its pages so far, without the numbers in it
    clicked: object = None                               # the field that was clicked last
    pressed: tuple | None = None                         # the thing that was clicked last in a window that an app draws by
    #                                                      itself, and when, as long as nothing has come of it
    typed: list[tuple] = field(default_factory=list)     # what the option under way has typed there: the field, the values
    could: set[str] = field(default_factory=set)         # the options that could be done at some time
    below: list = field(default_factory=list)            # what stands further down on the page, where something that the
    looked: tuple = ()                                   # job calls by its name isn't in view, and as of when
    asked: int = 0
    tab: Tab | None = None                               # the tab in which it was put aside
    led: tuple | None = None                             # a step led on to another page, whosever that is: the tab in which
    #                                                      it was done, and those that there were

    def at(self, state: State) -> None:
        """It is in this state now. The clock starts anew when it never was there before."""
        if self.ways.at(state) or self.state is None:
            self.since = time.time()
        self.state = state

    @property
    def time_left(self) -> float:
        return PATIENCE - (time.time() - self.since)

    def look(self, shot) -> None:
        """Another look at the page of the job: whether it is still changing."""
        if shot.both:  # the same look once more, with what only the picture has
            return
        if self.seen is None or shot.page != self.seen.page or not eyes.same(
                *([t for t in T if not t.own] for T in eyes.alike(self.seen, shot))):
            self.changed = time.time()
        self.seen = copy.copy(shot)

    def still(self, shot) -> float:
        """For so long nothing on it has changed, though nothing was loading."""
        return 0.0 if loading(shot) or self.seen is None else time.time() - self.changed

    def loads(self, shot) -> bool | str:
        """Whether it is still loading, or only something in the background (eyes.loads)."""
        return eyes.loads(shot.things, 0.0 if self.seen is None or empty(shot) else time.time() - self.changed)

    def coming(self, shot) -> bool:
        """What the job needs may still be on its way."""
        return empty(shot) or self.loads(shot) is True

    @property
    def days(self) -> list[datetime.date]:
        """The days that the job is about."""
        return [d for n, kind in self.call.recipe.blanks.items() if str(kind).startswith("a day") and (
            d := book.day_of(self.call.details.get(n, "")))]

    def left(self, name: str) -> list[tuple[str, str]]:
        """The moves of an option that are still to do, filled in."""
        return [(part, self.call.move(move)) for part, move in self.call.moves(name, self.best)
                if part == name or not self.is_done(part)]

    def is_done(self, name: str) -> bool:
        """It was done, or another option for the same thing."""
        o = self.call.recipe.options
        return any(o[d].thing == o[name].thing for d in self.done if d in o)


# ---------------------------------------------------------------- finding things by their names

def find(ref: str, T: list[eyes.Thing]) -> list[eyes.Thing]:
    """The things that are called so: what has the whole name goes before what only begins with it, and
    the kind that is meant before one like it, and then any kind that is clicked, with just that name. "browser button":
    one of the browser's own."""
    m = REF.search(ref)
    if not m:
        return []
    names, group, kind = m[1].split("|"), (m[2] or "").lower(), m[3] or ""
    own, kind = kind.startswith("browser "), kind.removeprefix("browser ")
    T = [t for t in T if not t.covered and (t.own == own or kind == "tab")]
    if T and all(t.by_eye for t in T):
        return seen(names, group, kind, T)
    if group:
        T = [t for t in T if t.group.lower() == group] or [t for t in T if t.group.lower().startswith(group)]
    for kinds in ((kind,), *LIKE.get(kind, ()), CLICKED if kind in CLICKED else ()) if kind else ((),):
        of = [t for t in T if t.kind in kinds] if kind else [t for t in T if t.kind not in eyes.WORDS]
        for name in names:
            rx = ".*".join(map(re.escape, name.split("*")))
            hits = [t for t in of if re.fullmatch(rx, t.name, re.I)] or ([] if kinds is CLICKED else [
                t for t in of if re.match(rx + (r"(?!\w)" if name[-1:].isalnum() else ""), t.name, re.I)])
            hits = [t for t in hits if not t.far] or hits
            if hits:
                return list({tuple(round(x, 2) for x in t.box): t for t in hits}.values())
    # a picture tells no kinds: the words by themselves have to do there
    return next((hits for name in names if (hits := [t for t in T if t.drawn and re.match(
        ".*".join(map(re.escape, name.split("*"))) + r"(?!\w)" * name[-1:].isalnum(), t.name, re.I)])), [])


def seen(names: list[str], group: str, kind: str, T: list[eyes.Thing]) -> list[eyes.Thing]:
    """The same in a window that is read from its picture (drawn.py). A whole name goes before the beginning of one. An entry is
    only what came with the last step: the same words can have stood somewhere else before. group: the panel that it is in,
    or something that stands in the same row, or else next to it."""
    marks = [t for t in T if group and t.name.lower() == group]

    def grouped(hits: list[eyes.Thing]) -> list[eyes.Thing]:
        if not group or not hits:
            return hits
        return [t for t in hits if t.group.lower() == group] or [t for t in hits if any(
            x is not t and eyes.in_line(x, t) for x in marks)] or ([min(hits, key=lambda t: min(apart(t, x) for x in marks))] if marks else [])
    kinds = (kind, *(k for some in LIKE.get(kind, ()) for k in some))
    those = [[t for t in T if t.kind == "entry"]] if kind in ENTRIES else [[t for t in T if t.kind in kinds], T] if kind else [T]
    for end in (r"$", None):
        for some in those:
            for name in names:
                rx = ".*".join(map(re.escape, name.split("*"))) + (end or r"(?!\w)" * name[-1:].isalnum())
                hits = grouped([t for t in some if re.match(rx, t.name, re.I)])
                if hits:
                    return hits
    return next((hits for some in those for name in names if (hits := grouped([t for t in some if nearly(name, t.name)]))), [])


def nearly(name: str, read: str) -> bool:
    """It was meant, but wasn't read as it is written: the space between two words is missing, the little picture in front of an
    entry was read as a letter or two, or a letter of a longer word was read wrong, as a menu can have one of each entry
    underlined. A short word, or a short name, has too many others that are a letter away: "Location Y" is not "Location X",
    "Light" not "Right"."""
    a, b = name.lower().split(), read.lower().split()
    if "*" in name:
        return False
    if "".join(a) in ("".join(b), "".join(b[1:]) if len(b[0]) <= A_PICTURE else None):
        return True
    return len(name) >= A_NAME and len(b) >= len(a) and all(
        x == y or len(x) >= A_WORD and len(x) == len(y) and sum(c != d for c, d in zip(x, y)) == 1 for x, y in zip(a, b))


def apart(a: eyes.Thing, b: eyes.Thing) -> float:
    return max(0.0, a.box[0] - b.box[2], b.box[0] - a.box[2]) + max(0.0, a.box[1] - b.box[3], b.box[1] - a.box[3])


def begins(moves: list[tuple[str, str]], shot) -> int:
    """With which of its moves an option goes on: a menu that is open already isn't opened again, which would
    close it."""
    return next((n for n in range(len(moves) - 1, 0, -1) if find(conditions(moves[n][1])[0], shot.things)), 0) if all(
        m.startswith("click ") for _, m in moves) else 0


def like(ref: str, T: list[eyes.Thing]) -> list[eyes.Thing]:
    """All of the kind and the group that a name says, whatever they are called."""
    m = REF.search(ref)
    group, kinds = (m[2] or "").lower(), ENTRIES if m[3] in ENTRIES else (m[3],)
    T = [t for t in T if not t.covered and not t.own and t.kind in kinds]
    return [t for t in T if t.group.lower() == group] or T if group else T


def conditions(move: str) -> tuple[str, str, str]:
    """A move without its conditions; what makes it needless; and what has to be there for it."""
    move, only = [*re.split(r" if (?=«)", move, maxsplit=1), ""][:2]
    move, unless = [*re.split(r" unless (?=«)", move, maxsplit=1), ""][:2]
    return move, unless, only


def day_on(t: eyes.Thing) -> datetime.date | None:
    """The day that a thing in a calendar stands for."""
    m = next((m for rx in DATES if (m := rx.search(t.name))), None)
    month = None if m else MONTH_OF.search(t.group)
    number = None if m else re.match(r"\d{1,2}(?!\d)", t.name)
    if not m and not (month and number):
        return None
    y, mon, d = (m or month)["y"], (m or month)["m"], m["d"] if m else number[0]
    try:
        return datetime.date(int(y), next(i for i, x in enumerate(MONTHS, 1) if x[:3] == mon[:3].lower()), int(d))
    except ValueError:
        return None


def in_calendar(shot) -> list[tuple[eyes.Thing, datetime.date]]:
    """The days that can be picked, also those that come into view by scrolling."""
    return [(t, d) for t in [*shot.things, *shot.beyond] if t.kind not in eyes.WORDS and (d := day_on(t))]


def calendar(days: list[datetime.date], wanted: list[datetime.date]) -> str:
    """A calendar in one line, and whether the days that the job is about are in it: a model that picks can't
    reckon with dates."""
    def month(d: datetime.date) -> int:
        return d.year * 12 + d.month
    first, last = min(days), max(days)
    out = f"a calendar with the days from {first:%B %-d, %Y} to {last:%B %-d, %Y}"
    for d in wanted:
        away = max(1, month(d) - month(last) if d > last else month(first) - month(d))
        out += f". {d:{book.DAY}} is " + ("one of them" if d in days else "not among them, though its month is" if (
            month(d) in map(month, days)) else (
            f"not in it: it comes {away} month{'s' * (away > 1)} {'later' if d > last else 'earlier'}"))
    return out


def reads(r: book.Recipe) -> bool:
    """The job ends with something that is read."""
    return any(m == "read" for o in r.options.values() if o.ends for _, m in r.moves(o.name))


def names(T: list[eyes.Thing], wanted: list[datetime.date] = ()) -> list[str]:
    """What is on the page, for the model: words that stand side by side as one row, the days of a calendar in
    one line, and without the browser's own buttons. wanted: the days that the job is about."""
    out, days, last = [], [], None
    for t in T:
        if t.covered or t.own and t.kind != "tab":
            continue
        d = day_on(t) if t.kind not in eyes.WORDS else None
        if d:
            days.append(d)
        elif t.kind == "text" and last is not None and last.kind == "text" and eyes.in_line(last, t):
            out[-1] = f"{out[-1].removesuffix(' (text)')} | {t.label[:LETTERS]} (text)"
        else:
            out.append(f"{t.label[:LETTERS]} ({t.kind}{', ' + t.state if t.state else ''})")
        last = None if d else t
    out = list(dict.fromkeys(out))
    size, n = 0, 0
    while n < len(out) and size + len(out[n]) <= TOLD:
        size, n = size + len(out[n]), n + 1
    return ([calendar(days, wanted)] if days else []) + (
        out[:n] + ([f"and {len(out) - n} more"] if n < len(out) else []))


# ---------------------------------------------------------------- tabs

@dataclass
class Tab:
    title: str
    el: object = None    # what macOS knows it by, whatever its title is
    page: str = ""       # its address when it was last in front
    at: str = ""         # the site of the job that ended there,
    job: str = ""        # and that job
    changed: bool = False  # its title is another one since
    been: list[tuple[str, str]] = field(default_factory=list)  # the pages it showed before this one, by address and title
    due: str = ""         # it went back to a page with this title,
    left: str = ""        # and still has that of the page it left: the page isn't there yet, only its address
    there: frozenset = frozenset()  # what was on the page at the last look,
    old: frozenset = frozenset()    # and what the page before it showed, as long as nothing else has come,
    since: float = 0.0              # and since when it has its new address

    def shows(self, page: str, title: str, there: frozenset = frozenset()) -> None:
        """Its page now. One that it showed before is there again when it went back to it. there: what is on it."""
        page = page.split("#")[0]
        if self.old and time.time() - self.since > LAGS_S:
            self.old = frozenset()
        if page and page != self.page:  # (an address can change several times before anything else does: that is one wait)
            self.old, self.since = self.old or self.there, self.since if self.old else time.time()
        if len(there - self.old) * 20 >= len(there) > 0:  # (a sign that it is loading is no new page yet)
            self.old = frozenset()
        self.there = there
        if page and page != self.page:
            pages, self.due = [at for at, _ in self.been], ""
            if page in pages:
                n = len(pages) - 1 - pages[::-1].index(page)
                self.due, self.left = self.been[n][1], self.title
                del self.been[n:]
            elif self.title:
                self.been.append((self.page, self.title))
            self.page = page
        self.title, self.due = title, self.due if title == self.left else ""

    @property
    def before(self) -> str:
        """What Go back leads to: the title of the page before this one, as far as it is known."""
        return next((title for _, title in reversed(self.been) if title != self.title), "")


class Tabs:
    """The browser's tabs. A title can change, be the same as another's, or say nothing of the site: so
    each tab is known by what macOS knows it by, and it belongs to the job that ended there."""

    def __init__(self):
        self.row: list[Tab] = []
        self.front: Tab | None = None
        self.app = ""     # the browser they are in

    @staticmethod
    def things(T: list[eyes.Thing]) -> list[eyes.Thing]:
        return [t for t in T if t.kind == "tab" and t.own]

    def see(self, shot) -> Tab | None:
        """The tabs as they are now; the one in front. Another app in front of the browser changes nothing of them."""
        if shot.app and shot.app not in mac_actions.BROWSERS:
            return None
        self.app, row, old = shot.app, self.things(shot.things), list(self.row)
        if not row and shot.drawn:
            return self.front  # not known, so nothing is gone
        self.row, front = [], None
        for t in row or [None]:  # (a window with one tab doesn't show it: that is the same one, whatever it shows now)
            title = t.name if t else str((shot.context or {}).get("window_title") or "")
            el = t.el if t else None
            tab = next((k for k in old if el is not None and k.el == el), None) or next(
                (k for k in old if k.title == title and (k.el is None or el is None)), None) or (
                old[0] if not t and len(old) == 1 and old[0].el is None else Tab(title))
            old, title = [k for k in old if k is not tab], title or tab.title
            tab.changed, tab.el = tab.changed or tab.title != title, el or (tab.el if t else None)
            if t is None or t.state == "in front":
                front = tab
                tab.shows(shot.page, title, frozenset(
                    t.key for t in shot.things if not t.own and not t.restless and t.kind not in eyes.FIELDS))
            tab.title = title
            self.row.append(tab)
        if front and shot.page:
            front.changed = False
        self.front = front
        return front

    @property
    def late(self) -> bool:
        """It went back, and the page isn't there yet: what shows is still the one that it left, or parts of both."""
        return bool(self.front and self.front.due not in ("", self.front.title))

    @property
    def stale(self) -> bool:
        """The page has a new address but still shows only what was there before it, such as the results of the last search."""
        return bool(self.front and self.front.old and time.time() - self.front.since < LAGS_S)

    def told(self, shot) -> None:
        """Each tab says what it holds, also where a job has no recipe: its title can be "NYC to MIA, 1/2", and
        says neither whose page that is nor what was done there."""
        self.see(shot)
        for t, k in zip(self.things(shot.things), self.row):
            t.holds = k.job or k.at
        if self.front and self.front.before and in_browser(shot):
            for t in find("«Go back|Back» (browser button)", shot.things):
                t.holds = f"leads to {self.front.before}"

    def of(self, at: str) -> list[int]:
        """The tabs with that site: where a job for it ended, else where it was in front."""
        def those(test) -> list[int]:
            return [i for i, t in enumerate(self.row) if test(t)]
        return those(lambda t: t.at and book.same_site(t.at, at)) or those(
            lambda t: book.same_site(t.page, at) and not t.changed) or those(
            lambda t: book.same_site(t.page, at))

    def belongs(self, tab: Tab | None, at: str, job: str = "") -> None:
        """A job has opened it, or ended there. That holds also while its page has no address and no title yet.
        A job is in one tab at a time: one that it only opened, before it went on in this one, isn't its tab any
        more, whatever that has turned into. job: the one that ended there."""
        if tab and at:
            for t in self.row:
                if t is not tab and not t.job and t.at and book.same_site(t.at, at):
                    t.at = t.page = ""
            tab.at, tab.job = at, job or tab.job

    def lines(self) -> list[str]:
        """For the language model."""
        return [f"{i}. «{t.title[:60]}»" + (f": {(t.page or t.at).split('?')[0][:60]}" if t.page or t.at else "")
                + (f", {t.job}" if t.job else "") + (", its title has changed since" if t.changed else "")
                for i, t in enumerate(self.row, 1)]


# ---------------------------------------------------------------- the atomizer

class Atomizer:
    """guards: the questions whether something is the person's alone; from which answer on, and what is
    said then."""

    def __init__(self, brain, guards: dict[str, tuple[dict, float, str]]):
        self.brain, self.guards, self.tabs = brain, guards, Tabs()
        self.eye = False  # the window in front draws all of it by itself: only its picture tells what is there (drawn.py)
        self.enough = None  # once this is so, a page that was only opened ahead isn't waited for any longer (run: until)

    def look(self, beyond: bool = False):
        began = time.time()
        shot = self.brain.near(beyond=None if beyond else [], quick=True)
        shot.took = time.time() - began
        self.eye = bool(shot.things) and all(t.by_eye for t in shot.things)
        return shot

    def all_days(self, run: Running, shot) -> None:
        """A calendar can be cut off at the edge of the window. If a month is in view but not the day of the job, the
        rest of its days is looked up: one further down is picked by scrolling to it."""
        days = {d for _, d in in_calendar(shot)}
        if days and not shot.beyond and any(
                d not in days and (d.year, d.month) in {(x.year, x.month) for x in days} for d in run.days):
            shot.beyond = [t for t in self.look(beyond=True).beyond if day_on(t)]

    def until(self, test, secs: float, why: str, shot=None, loads: bool = False) -> tuple:
        """Looks until something is so. Returns the look and what the test found there, or None once so
        much time went by. loads: it may take longer while something is loading."""
        begun = time.time()
        while True:
            shot = shot or self.look()
            found = test(shot)
            if found:
                return shot, found
            if self.brain._stop.is_set() or time.time() - begun > (
                    PATIENCE if loads and loading(shot) else secs):
                return shot, None
            settle(AGAIN_S, why)
            shot = None

    # ------------------------------------------------------------ what can be done

    def can(self, move: str, run: Running, shot, here: bool) -> bool:
        """Whether a move can be made on this screen."""
        verb, (what, unless, only) = move.split(" ", 1)[0], conditions(move)
        if verb == "open":
            return not here
        if verb == "return":
            return self.sent_away(run, shot) and bool(find("«Go back» (browser button)", shot.things))
        if verb == "go":  # (also from another page of that site, such as one offer of its list)
            return not self.sent_away(run, shot) and any(
                self.tabs.row[i] is not self.tabs.front or not in_browser(shot) for i in self.tabs.of(run.call.at))
        if not here:
            return False
        if verb in ("click", "pick"):
            return bool(find(what, [*shot.things, *shot.beyond]) or unless and find(unless, shot.things))
        if verb == "type":
            into = move.partition(" into ")[2]
            return bool(find(into, [*shot.things, *shot.beyond]) if into else any(t.cursor for t in shot.things))
        if verb == "day":
            return any(day_on(t) for t in shot.things)
        if verb == "point":
            return bool(find(what, shot.things))
        if verb == "draw":
            return bool(find(move.partition(" in ")[2], shot.things))
        return verb != "read" or not empty(shot)  # (a page of which nothing is there yet has nothing to read)

    @staticmethod
    def ready(run: Running, o: book.Option, shot, here: bool) -> bool:
        """What an option needs is so, as far as the screen or the job tells it by itself: something is there («name»), or isn't (no
        «name»), or another option of the recipe was done. What has to be asked is asked (met)."""
        for need in filter(None, map(str.strip, o.needs.split(","))):
            if "«" in need and (not here or bool(find(need, shot.things)) == need.startswith("no ")):
                return False
            if need in run.call.recipe.options and not run.is_done(need):
                return False
        return True

    @staticmethod
    def needless(move: str, shot) -> bool:
        """What makes this move needless is there."""
        unless = conditions(move)[1]
        return bool(unless and find(unless, shot.things))

    def sent_away(self, run: Running, shot) -> bool:
        """The tab of the job is in front, but it shows another site: some send it on to a partner by themselves."""
        return bool(shot.page) and self.tabs.front in [self.tabs.row[i] for i in self.tabs.of(run.call.at)] and (
            not book.same_site(shot.page, run.call.at))

    def here(self, run: Running, shot) -> bool:
        """The job can go on on this page: on one of its own site, or on the one that a step of it has led to, such as the
        page of a result, whosever that is, in the same tab or in a new one."""
        if self.home(run, shot) or not run.led or not in_browser(shot):
            return self.home(run, shot)
        front, (tab, there) = self.tabs.front, run.led
        return front is tab or front is not None and all(front is not t for t in there)

    def home(self, run: Running, shot) -> bool:
        """The page or the app of the job is in front. As long as a page doesn't tell its address, its tab
        says whose it is."""
        at, tab = run.call.at, self.tabs.front
        if not at or shot.app.lower() == at.lower():
            return True
        if tab and tab.at and book.host(at) not in (book.host(tab.at), book.host(shot.page)):
            return False  # it was opened for another site, or for the same one in another country
        return in_browser(shot) and (book.same_site(shot.page, at) or bool(
            not shot.page and tab and book.same_site(tab.at or tab.page, at)))

    def best(self, run: Running, shot, here: bool) -> None:
        """Of several options for the same thing the one that is taken for it now: one that can be begun on this
        screen, and that didn't fail the last time."""
        same: dict[str, list[book.Option]] = {}
        for o in run.call.recipe.options.values():
            same.setdefault(o.thing, []).append(o)
        run.best = {}
        for thing, some in same.items():
            some = [o for o in some if run.call.has(o.name)] or some
            if len(some) > 1 and thing in run.call.recipe.options:
                run.best[thing] = max(some, key=lambda o: (
                    bool(o.do) and self.can(run.call.move(o.do[0]), run, shot, here), o.went != "failed", o.went == "worked")).name

    def stands(self, run: Running, shot) -> tuple[State, list[str]]:
        """The state that the job is in on this screen, and the options that can be done from there."""
        call, out, can, here, whole = run.call, [], [], self.here(run, shot), run.call.whole
        now = held(shot) if here else {}
        for name, left in list(run.done.items()):  # a field that holds something else than it left there
            if any(k in now and now[k] != v for k, v in left.items()):
                del run.done[name]
        self.best(run, shot, here)
        for name, o in call.recipe.options.items():
            moves = run.left(name)
            if not self.ready(run, o, shot, here):
                continue
            if (run.is_done(name) or not moves
                    or not all(map(call.known, [o.when, *(m for _, m in call.moves(name, run.best))]))):
                continue
            if not whole and (o.ends or "." in call.at and o.do != OPEN or not call.known(
                    call.recipe.look_for.get(o.needs, {}).get("ask", ""))):
                continue  # its details are still to come: nothing that checks them, sends them or ends the job, and on a
                #           website nothing but its page, which can be the person's own if it is there already
            if o.do == OPEN and "back" in call.recipe.options and self.can(f"go to {call.at}", run, shot, here) or (
                    name == "back" and run.tab and run.tab is self.tabs.front and in_browser(shot)):
                continue  # (it has its tab already, or is in it)
            if here and all(self.needless(move, shot) for _, move in moves):
                continue  # (what it is for is there already)
            if len(call.parts(name, run.best)) > 1 and len({part for part, _ in moves}) < 2:
                continue  # of the options that it is made of only one is left: that one is offered itself
            if self.can(moves[begins(moves, shot)][1], run, shot, here):
                out.append(name)
        run.could.update(out)
        o = call.recipe.options  # of several for the same thing those that failed the last time are left out
        out = [n for n in out if o[n].went != "failed" or not any(
            m != n and o[m].thing == o[n].thing and o[m].went != "failed" for m in out)]
        can += [(n, begins(run.left(n), shot)) for n in out]
        days = [d for _, d in in_calendar(shot)] if here else []
        return State(re.split(r"[?#]", shot.page)[0], here and loading(shot),
                     frozenset(now.items()), (min(days), max(days)) if days else (), frozenset(can),
                     frozenset(run.done)), out

    def named_below(self, run: Running, shot) -> None:
        """What the job calls by its name, such as one of the results, can stand further down: then it is looked up on the
        whole page, and once more when that has changed."""
        call = run.call
        out = [m for n in call.recipe.options if not run.is_done(n) for _, m in call.moves(n, run.best)[:1] if re.match(
            r"(?:click|pick) «[^»]*\{", m) and call.known(m) and not self.can(call.move(m), run, shot, True)]
        if not out or shot.beyond or loading(shot):
            return
        if run.looked != (shot.page, run.changed):
            self.brain.named = [call.fill("{" + b + "}") for m in out for b, _ in book.BLANK.findall(m)]
            run.below, run.looked = self.look(beyond=True).beyond, (shot.page, run.changed)
            self.brain.named = []
        shot.beyond = run.below

    def offers(self, run: Running, shot) -> list[str]:
        """The options that can be done now, but for those that were taken from this state already."""
        state, out = self.stands(run, shot)
        run.at(state)
        page, new = shot.page.split("#")[0] or shot.app, {t.key for t in shot.things if not t.own and not t.restless}
        told = {re.sub(r"\d+", "0", str(k)) for k in new}  # (what differs only in its numbers may be a clock that runs)
        if self.here(run, shot) and run.small.sights.look(page, new, run.scrolled) and (run.scrolled or not told <= run.told):
            run.since = time.time()  # (it goes on, so the clock starts anew)
        run.told, run.scrolled = run.told | told, None

        def is_open(name: str) -> bool:
            ways = [m for _, m in run.left(name) if m.startswith("scroll ")]  # to scroll goes by what has been seen of the
            if ways:                                                          # page: it leads on as long as something
                return not set(ways) & run.small.sights.of(page)              # new comes
            return run.ways.open(state, name)
        return [name for name in out if is_open(name)]

    # ------------------------------------------------------------ the call

    def ask(self, run: Running, shot, offers: list[str], more: list[str], not_yet: tuple = ()) -> tuple[dict, dict, dict]:
        """The whole call. more: the jobs that could go on while this one waits. not_yet: options whose
        condition isn't met now."""
        b, call, r, here = self.brain, run.call, run.call.recipe, self.here(run, shot)
        still, front = run.still(shot), self.tabs.front
        asks = {**({"right": {"ask": RIGHT.format("; ".join(f"{k}: {{{k}}}" for k in call.details if k != "at"))}} if any(
            o.needs == "right" for o in r.options.values()) else {}), **r.look_for}
        offers = [n for n in offers if n not in not_yet]
        state = {
            "the_job": str(call),  # (not the goal: that draws it on to what comes after this job)
            "details": {k: v if len(v) <= LETTERS else v[:LETTERS] + "..." for k in call.details if k != "at" for v in [call.fill("{" + k + "}")]}
            if call.whole else "they come in a moment: until then only what needs none of them",
            **({"good_to_know": r.context} if r.context else {}),
            **({"found_before": run.found} if run.found else {}),
            "done_of_the_job": {n: run.brought.get(n) or "done" for n in run.done} or "nothing yet",
            **({"the_last_step": run.last} if run.last else {}),
            **({"the_page_is_still": f"nothing on it has changed for {still:.0f} s"} if still > STILL_S else {}),
            **({"waited_so_far": f"{time.time() - run.waiting:.0f} s"} if run.waiting else {}),
            **({"other_jobs": more} if more else {}),
            **({"lies_over_the_page": f"{on}. Nothing else on the page can be clicked until it is closed"} if (
                on := eyes.over_page(shot.things)) else {}),
            **({"not_right_yet": [f"{call.fill(asks[r.options[n].needs]['ask'])} No. So «{n}» can't be done yet"
                                  for n in not_yet]} if not_yet else {}),
            **({"page": shot.page.split("?")[0][:80] + (
                "" if self.home(run, shot) else f" (a step of the job has led here from {call.at})"),
                "what_stands_in_the_fields": eyes.fields(shot.things) or "no fields here",
                "still_loading": run.loads(shot), "things_on_screen": names([*shot.things, *(t for t in shot.beyond if day_on(t))], run.days),
                **({"further_down_on_the_page": names(below[:MORE])} if shot.both and (
                    below := [t for t in shot.beyond if t.far > 0 and not day_on(t)]) else {}),
                **({"this_tab": {"shows": front.title, "go_back_leads_to": front.before or "not known"}} if front and any(
                    "(browser button)" in m for o in r.options.values() for m in o.do) else {}),
                **({"tabs": self.tabs.lines()} if len(self.tabs.of(call.at)) > 1 else {})} if here else {
                "page": f"The page of the job isn't in front. In front is another one: {shot.page.split('?')[0][:80] or 'an empty tab'}"
                        + (". This is the tab of the job, but it was sent on to another site" if self.sent_away(run, shot) else ""),
                "tabs": self.tabs.lines()})}

        def words(name: str) -> str:
            o, parts = r.options[name], list(dict.fromkeys(p for p, _ in run.left(name)))
            return (f"{call.fill(o.when)}: " if o.when else "") + (
                "does all of these in one go: " + ", ".join(parts) if len(parts) > 1 else
                ", ".join(m for _, m in run.left(name)))
        other = {**OTHER, **({"done": call.fill(r.done)} if r.done else {}), **({"other": COVERED} if "lies_over_the_page" in state else {})}
        ends = reads(r) and not r.done  # (what is to be read isn't done before that)
        q = {"next": {"type": "choice", "criteria": {
            **{n: words(n) for n in offers}, **{
                k: v for k, v in other.items() if run.ways.open(run.state, k) and (k != "done" or not ends) and (
                    k != "wait" or here and still <= STILL_S)
                and (k != "other" or here) and (k != "stuck" or here or not offers)}},  # (it can't say that of another page)
            "instructions": "What is next for `the_job`, going by `what_stands_in_the_fields`, `things_on_screen` and "
                            "what is done of it? Where several are right, the one that does the most of what is left."}}
        if any(r.options[n].times for n in offers):
            q["times"] = {"type": "choice", "criteria": {str(n): None for n in range(1, 13)}, "instructions":
                          "How many times in a row, if that is next: " + " or ".join(
                              n for n in offers if r.options[n].times) + "?"}
        for name, x in (asks if here else {}).items():
            q[f"look_{name}"] = {"type": "choice", "criteria": dict.fromkeys(x["one_of"]), "instructions": call.fill(
                x["ask"])} if x.get("one_of") else {"type": "noul", "instructions": call.fill(x["ask"])}
        if more and run.ways.open(run.state, "later"):
            q["leave"] = LEAVE
        q.update({k: g[0] for k, g in self.guards.items()})
        a = b.jev.ask(state, q)
        run.asked += 1
        for name, x in r.look_for.items():
            if x.get("one_of") and f"look_{name}" in a:
                run.found[call.fill(x["ask"])] = decide.choice(a, f"look_{name}")[0] or "it can't be told"
        return a, state, q

    @staticmethod
    def may_come(run: Running, name: str, offers: list[str]) -> bool:
        """What an option comes after, such as sorting the list before it is read, isn't done and isn't there: some pages show
        the button for it a moment after the rest."""
        o = run.call.recipe.options
        first = [n for n in o if o[name].after and o[n].thing == o[name].after and run.call.known(o[n].when)]
        return bool(first) and not any(map(run.is_done, first)) and not any(n in offers for n in first)

    def met(self, run: Running, a: dict, name: str) -> bool:
        """What an option needs is so, by the answers."""
        needs = run.call.recipe.options[name].needs
        return f"look_{needs}" not in a or decide.noul(a, f"look_{needs}") >= YES

    def blocked(self, run: Running, a: dict, shot) -> frozenset:
        """The clicks of the options whose condition isn't met, such as starting a search before the form is right: no
        small step makes them either."""
        r = run.call.recipe
        return frozenset(("click", t.key) for n, o in r.options.items() if o.needs and not self.met(run, a, n)
                         for _, move in r.moves(n) if move.startswith("click ")
                         for t in find(run.call.move(conditions(move)[0]), shot.things))

    @staticmethod
    def form(run: Running) -> set[str]:
        """The options that a longer one is made of, such as the fields of a form."""
        of = [run.call.parts(name, run.best) for name in run.call.recipe.options]
        return {p for parts in of if len(parts) > 1 for p in parts}

    def filled(self, run: Running) -> bool:
        return bool(self.form(run)) and all(map(run.is_done, self.form(run)))

    def pick(self, run: Running, a: dict, offers: list[str]) -> tuple[str, float]:
        """The option that is next. Several can be right, such as each field of a form: they share the
        probability, so it counts together against waiting, being done or stuck. Then the likeliest one."""
        p = {k: v or 0.0 for k, v in ((a.get("next") or {}).get("probabilities") or {}).items()}
        for n in offers:  # to wait for what is there by the other answer: the two contradict each other, and in 60 recorded
            o = run.call.recipe.options[n]  # runs the other one was right
            if n in p and o.other == "wait" and f"look_{o.needs}" in a and decide.noul(a, f"look_{o.needs}") >= CLEARLY:
                p[n] += p.pop("wait", 0.0)
        mine = {n: p.get(n, 0.0) for n in offers if n in p}
        rest = {n: v for n, v in p.items() if n in OTHER}
        if mine and sum(mine.values()) >= max(rest.values(), default=0.0):
            return max(mine.items(), key=lambda x: x[1])[0], sum(mine.values())
        return max(rest.items(), key=lambda x: x[1]) if rest else ("stuck", 0.0)

    def answered(self, run: Running, shot, offers: list[str], more: bool) -> tuple:
        """The answers, the state they are for, and the screen as it is now if the job is in another state
        meanwhile: a calendar was still closing, a page still building."""
        if shot.took > SLOW_S or shot.both or self.eye:  # by then it has come to rest, or nothing changes there by itself
            return *self.ask(run, shot, offers, more)[:2], None
        (a, state, _), now = self.brain.meanwhile(shot, lambda: self.ask(run, shot, offers, more))
        now.took = shot.took
        return a, state, None if self.stands(run, now)[0] == run.state else now

    # ------------------------------------------------------------ the moves

    def await_(self, run: Running, what: str, shot, secs: float = THERE_S, unless: str = "", entry: bool = False):
        """The thing that is called so, once it is there; None if it isn't needed (unless). entry: it is one of a
        list. If the list is there and none in it is called just so, the model says which one is meant."""
        needless, before, others, seen = ["needless"], [], [], []

        def there(shot) -> list | None:
            if unless and find(unless, shot.things):
                return needless
            hits = find(what, shot.things)
            if not hits and run.pressed and time.time() - run.pressed[1] > AT_ONCE:
                self.once_more(run, shot)
            before.append(hits)
            if entry and not hits:
                others[:] = like(what, shot.things)
                now = tuple(t.name for t in others)
                if not seen or now != seen[-1][1]:
                    seen.append((time.time(), now))
                elif now and len(seen) > 1 and time.time() - seen[-1][0] > REST_S:
                    return others  # (it has come since the first look, and is complete)
            return hits if not unless or len(before) > 1 else None  # (what makes it needless may take
        shot, hits = self.until(there, secs, "for a thing to come", shot)  # a moment to come)
        if hits is needless:
            return shot, None
        if others and not hits or hits is others:
            return self.one_of(run, what, others, shot, just_so=False)
        if not hits:
            shot = self.look(beyond=True)
            hits = find(what, [*shot.things, *shot.beyond])
        if not hits:
            raise Missing(what, [f"«{t.name[:40]}»" + (f" in «{t.group}»" if t.group else "") + f" ({t.kind})" for t in like(what, shot.things)][:MOST_THERE])
        return self.one_of(run, what, hits, shot)

    def one_of(self, run: Running, what: str, hits: list[eyes.Thing], shot, called: list[str] = (),
               just_so: bool = True) -> tuple:
        """Several things are called so: the model says which one is meant. called: what they are called
        for it, if their names don't say enough. just_so: False if none has the name that the recipe says.
        Returns the screen as it is after the answer, and the thing there: a list can still be moving."""
        if len(hits) == 1 and just_so:
            return shot, hits[0]
        labels = dict(zip(called or self.brain.told_apart(shot, hits), hits))
        goal = self.brain.goal.line if self.brain.goal else ""

        def ask() -> dict:
            return self.brain.jev.ask({**({"the_goal": goal} if goal else {}), "the_job": str(run.call),
                                "good_to_know": run.call.recipe.context,
                                "the_step": f"{what}, for: {run.last or 'the job'}"},
                               {"which": {"type": "choice", "criteria": {**dict.fromkeys(labels), "none": "none of them"},
                                          "instructions": ("The step fits several things on the page" if just_so else
                                                           "Nothing here is called just as the step says") +
                                                          ". Which one is meant, "
                                                          "going by `the_job`, `good_to_know`" + (
                                                              " and what `the_goal` needs?" if goal else "?")}})
        near = getattr(shot, "took", SLOW_S) < SLOW_S and not any(t.far or t.own for t in hits)
        a, now = self.brain.meanwhile(shot, ask) if near else (ask(), shot)
        name, _ = decide.choice(a, "which")
        run.asked += 1
        print(f"    [{self.brain.jev.last_ms:.0f} ms] which one: {name}")
        if name not in labels:
            raise Surprise(f"none of these is it: {'; '.join(labels)[:200]}")
        t = labels[name]
        if now is not shot:
            now.took = shot.took
            there = [x for x in now.things if x.key == t.key]
            t = next((x for x in now.things if t.el is not None and x.el == t.el and x.name == t.name), None) or next(
                (x for x in there if x.box == t.box), there[0] if len(there) == 1 else None)
            if t is None:
                raise Surprise(f"«{name}» isn't there any more")
        return now, t

    def once_more(self, run: Running, shot) -> None:
        """Nothing has come over the window since the last click, and what the next move needs isn't there: such a click only
        closes what was open before, as many apps have it. So it is made again."""
        t, run.pressed = run.pressed[0], None
        now = next((x for x in shot.things if x.name == t.name and at_one_place(x, t)), None)
        if now is not None and not any(x.kind == "entry" for x in shot.things):
            self.press(shot, now)

    def press(self, shot, t: eyes.Thing) -> None:
        b = self.brain
        try:
            b.do_step(lambda: b.reach(shot, t, "click", {}) if t.far else b.press(shot, t.spot, t.box), ("click", t.key))
        except RuntimeError as e:
            raise Surprise(str(e)) from None

    def cursor(self, run: Running, secs: float = 2.0) -> str:
        """What the field with the cursor holds, once the cursor stays in one. A page that is still being built can miss a
        click: then its field is clicked once more."""
        begun, was, field = time.time(), None, run.clicked
        if self.eye:
            return self.cursor_seen(run, secs)
        while time.time() - begun < secs:
            now = self.brain.mac.field_now()
            if now is not None and now == was:
                return now[1]
            was = now
            if field is not None and time.time() - begun > min(MISSED_S, secs / 2):
                shot = self.look()
                again = next((t for t in shot.things if t.key == field.key and not t.covered), None)
                begun, field = time.time(), None
                if again is not None and not any(t.cursor for t in shot.things):
                    self.press(shot, again)
            settle(STEADY, "for the cursor")
        raise Surprise("no field has the cursor")

    def cursor_seen(self, run: Running, secs: float) -> str:
        """The same where only the picture shows it: words typed while no field is open can be commands to such an app."""
        into = run.clicked

        def there(shot):
            t = next((t for t in shot.things if t.cursor and (into is None or t.key == into.key or at_one_place(t, into))), None) or (
                into if into is not None and self.brain.reader.cursor_at(into.box) else None)
            if t is None and run.pressed and time.time() - run.pressed[1] > AT_ONCE:
                self.once_more(run, shot)
            return t
        t = self.until(there, secs, "for the cursor")[1]
        if t is None:
            raise Surprise("no field has the cursor" if into is None else f"the cursor isn't in «{into.name}»")
        run.clicked = t
        return t.holds or "something"

    def move(self, run: Running, move: str, shot):
        """One move. Returns the look it went by if nothing has changed since, else None."""
        b, m = self.brain, self.brain.mac
        verb, _, rest = move.partition(" ")
        if verb in ("click", "pick"):
            what, unless, only = conditions(rest)
            if only:
                shot = shot or self.look()
                if not find(only, shot.things):
                    return shot
            shot, t = self.await_(run, what, shot, LIST_S if verb == "pick" else THERE_S, unless, verb == "pick")
            if t is None:
                return shot
            self.press(shot, t)
            run.clicked, run.pressed = t if t.kind in eyes.FIELDS else None, (t, time.time()) if self.eye else None
        elif verb == "type":
            words, _, into = rest.partition(" into ")
            values = [v.strip() for v in words[5:].split(",")] if words.startswith("each ") else [words]
            if into:
                shot, t = self.await_(run, into, shot)
                if not t.cursor or self.eye:  # (a click marks all that stands in it)
                    self.press(shot, t)
                    run.clicked, run.pressed = t, (t, time.time()) if self.eye else None
            holds, run.pressed = self.cursor(run), None
            text = "\t".join(values)
            b.do_step(lambda: m.fill(text, bool(holds), real=True) if self.eye else m.fill(text, bool(holds)), ("type_text", words))
            if self.eye:
                run.typed.append((run.clicked, values))
        elif verb == "day":
            self.press(*self.day(run, rest, shot))
        elif verb == "menu":
            path, there = REF.search(rest)[1], m.menu_items(0.0, (shot or self.look()).pid or None)
            it = next((i for i in there if i.path.lower() == path.lower()), None)
            if it is None:
                raise Missing(f"the command «{path}»", [i.path for i in there if i.path.split(" > ")[0] == path.split(" > ")[0]])
            if not it.enabled:
                raise Surprise(f"«{path}» can't be chosen now")
            b.do_step(lambda: m.press_menu(it), ("menu_command", path))
        elif verb == "press":
            b.do_step(lambda: m.keys(rest) if self.eye else m.press_keys(rest), ("press", rest))
        elif verb == "point":  # what the keys are for can go by where the pointer is
            shot, t = self.await_(run, rest, shot)
            b.do_step(lambda: m.move_mouse(shot, *t.spot), ("point", t.key))
        elif verb == "draw":
            self.draw(run, rest, shot)
        elif verb == "open" and "." not in rest:  # an app
            b.do_step(lambda: m.open_app(rest), ("open_app", rest))
        elif verb == "open":
            shot = self.to_browser(shot or self.look())
            if in_browser(shot):
                b.do_step(lambda: b.in_new_tab(shot, rest), ("open", rest))
            else:
                b.do_step(lambda: m.open_url("https://" + rest), ("open", rest))
        elif verb == "go":
            was = shot or self.look()
            shot = self.to_browser(was)
            self.tabs.see(shot)
            row = self.tabs.things(shot.things)
            if shot is not was and self.tabs.front in [self.tabs.row[i] for i in self.tabs.of(run.call.at)]:
                return None  # (it was in front there)
            mine, lines = [i for i in self.tabs.of(run.call.at) if i < len(row) and self.tabs.row[i] is not self.tabs.front
                           ], self.tabs.lines()
            mine = [i for i in mine if self.tabs.row[i] is run.tab] or mine  # (another job's tab of that site isn't its own)
            if not mine:
                raise Surprise(f"no tab with {run.call.at} is there")
            self.press(*self.one_of(run, f"the tab with {run.call.at}", [row[i] for i in mine], shot,
                                    [lines[i] for i in mine]))
        elif verb == "return":
            shot = shot or self.look()
            self.press(*self.one_of(run, "back to its page", find("«Go back» (browser button)", shot.things), shot))
        elif verb == "scroll":
            shot = shot or self.look()
            b.do_step(lambda: m.scroll_by(shot, 0.5, 0.5, 0.0, -0.6 if "up" in rest else 0.6), ("scroll", rest))
        elif verb == "read":
            shot = shot or self.look()
            words, picture = b.told(shot, True, f"The page of {run.call.at}" if self.home(run, shot) else f"The page that {run.call.at} led to")
            b.goal.saw(words, picture, str(run.call))
            return shot
        else:
            raise Surprise(f"no such move: {move}")
        return None

    def draw(self, run: Running, rest: str, shot) -> None:
        """A drawing, point by point, on the canvas that has this name in its corner. Its measure goes from 0 to 100 from the left and
        from 0 up; so much of it is as wide as the canvas, else it takes most of it. From above, a point says how far back it is, and
        how far out from the middle."""
        how = DRAW.fullmatch(rest)
        points = [tuple(map(float, re.findall(r"-?\d+(?:\.\d+)?", p))) for p in re.split(r"[;,]", how["points"])] if how else []
        if len(points) < 2 or any(len(p) != 2 for p in points):
            raise Surprise("these are no points of a drawing")
        if how["above"]:
            points = [(WIDE / 2 + out, HIGH / 2 + back - WIDE / 2) for back, out in points]
        shot, name = self.await_(run, how["name"], shot)
        (l, t, r, b), (_, _, w, h) = self.brain.reader.canvas(name.box), shot.bounds
        one = (r - l) * w / float(how["wide"]) if how["wide"] else 0.86 * min((r - l) * w / WIDE, (b - t) * h / HIGH)
        at = [((l + r) / 2 + (x - WIDE / 2) * one / w, (t + b) / 2 - (y - HIGH / 2) * one / h) for x, y in points]
        if any(not (l < x < r and t < y < b) for x, y in at):
            raise Surprise("the drawing goes beyond the canvas")
        self.brain.do_step(lambda: self.brain.mac.dots(shot, at, how["button"] or "left", how["held"] or ""), ("draw", rest[:40]))

    def to_browser(self, shot):
        """A job on a website begins in the browser: with another app in front of it, that comes to the front first."""
        app = self.tabs.app
        if in_browser(shot) or not app:
            return shot
        self.brain.do_step(lambda: self.brain.mac.open_app(app), ("open_app", app))
        shot, there = self.until(lambda s: s.app == app, PATIENCE, "for the browser")
        if not there:
            raise Surprise(f"{app} doesn't come to the front")
        return shot

    def day(self, run: Running, day: str, shot):
        want = datetime.datetime.strptime(day, book.DAY).date()
        other = ["other days"]

        def shown(shot) -> list | None:
            self.all_days(run, shot)
            days = in_calendar(shot)
            hits = [t for t, d in days if d == want]
            return [t for t in hits if not t.far] or hits or (
                other if days and not min(d for _, d in days) <= want <= max(d for _, d in days) else None)
        shot, hits = self.until(shown, THERE_S, "for the calendar", shot)
        if not hits or hits is other:
            raise Surprise(f"the calendar doesn't show {day}" if hits else "no calendar with that day is open")
        return self.one_of(run, f"the day {day}", hits, shot)

    def effect(self, run: Running, move: str, before, ends: bool, then: str) -> tuple:
        """The look once the effect of a move is there, and whether it came: what the recipe says comes
        then, the page that was opened, a new page or tab for the end of a job, else any change on the page. A
        new address can come before that, and is all that came if nothing else does. While something is
        loading it may take longer."""
        def another(shot) -> bool:  # another tab, which the browser tells also while its page is busy, or page
            tab, was = (next(((i, t.el) for i, t in enumerate(self.tabs.things(s.things)) if t.state), (0, None))
                        for s in (shot, before))
            return tab != was if tab[1] is None else tab[1] != was[1] or bool(shot.page) and (
                shot.page.split("#")[0] != before.page.split("#")[0])
        verb = move.split(" ", 1)[0]

        def changed(shot) -> bool:
            if self.eye and verb in ("press", "draw"):  # (what keys do, and a drawing, needn't bring any words)
                return self.brain.reader.changed(before.look, shot.look)
            return not eyes.same(*([t for t in T if not t.own] for T in eyes.alike(before, shot)))

        def came(shot) -> bool:
            if verb == "open":
                self.tabs.belongs(self.tabs.see(shot), run.call.at)
                return book.same_site(shot.page, run.call.at) or shot.app.lower() == run.call.at.lower() or bool(
                    self.enough and self.enough())
            if verb in ("go", "return") or ends and not then:  # (in an app there is no other page)
                return changed(shot) and (another(shot) or not in_browser(before))
            if then == "loading":
                return loading(shot)
            if then == PAGE:
                return another(shot)
            if then:
                return bool(find(then, shot.things))
            return changed(shot)
        shot, there = self.until(came, EFFECT_S, "for the effect of a move", loads=True)
        return shot, there or not then and verb != "open" and another(shot)

    def do(self, run: Running, name: str, shot, times: int = 1):
        """All the moves of an option. Returns the look after them, and what came of it."""
        before, moves = shot, run.left(name)
        moves = moves[begins(moves, shot):] * times
        ended, was, last = "", shot, shot
        run.last, run.typed, run.pressed = name, [], None

        def is_done(part: str, now) -> None:
            before, after = held(was), held(now)
            run.done[part] = {k: v for k, v in after.items() if before.get(k) != v}
            run.brought[part] = eyes.came(*eyes.alike(was, now))[:120]
        for n, (part, move) in enumerate(moves):
            if self.brain._stop.is_set():
                ended = "it was stopped"
                break
            if n and moves[n - 1][0] != part:  # one part is done: what it left in the fields
                then = run.call.recipe.options[moves[n - 1][0]].then
                if then and then != PAGE and shot is None:
                    shot, there = self.effect(run, moves[n - 1][1], last, False, run.call.move(then))
                    if not there:
                        ended, shot = f"it stopped after «{moves[n - 1][0]}», as what that should bring didn't come", None
                        break
                shot = shot or self.look()
                is_done(moves[n - 1][0], shot)
                run.tried[moves[n - 1][0]] = ""
                was = shot
            try:
                if not (self.eye and move.startswith("press ")):  # (keys need no look)
                    last = shot = shot or self.look()
                shot = self.move(run, move, shot)
            except (Surprise, RuntimeError) as e:
                ended = f"it stopped at «{part}», as {e}"
                if isinstance(e, Missing):
                    run.tried[part] = str(e)
                    run.there += [x for x in e.there if x not in run.there]
                shot = None
                break
        o = run.call.recipe.options[name]
        if not ended and o.then == PAGE:  # (it can come a while later)
            run.led = self.tabs.front, list(self.tabs.row)
        verb = moves[-1][1].split(" ", 1)[0] if moves else ""
        if not ended and shot is None:  # (a move that only looks leaves its look)
            shot, there = self.effect(run, moves[-1][1], last, o.ends, run.call.move(o.then))
            ended = "" if there else "what it should bring didn't come"
            run.tried[moves[-1][0]] = ended
        shot = shot or self.look()
        if not ended and run.typed:
            shot, ended = self.read_back(run, shot)
            run.tried[moves[-1][0]] = ended
        if not ended:
            run.since = time.time()
        part = "" if ended or o.times or verb in ("open", "go", "return") else moves[-1][0]
        if part:
            is_done(part, shot)
        run.went = name, ended, before, part, was
        run.steps.append(run.last)
        return shot, ended, self.as_of_now(run, shot)

    def read_back(self, run: Running, shot) -> tuple:
        """What was typed is read back where only the picture shows it. Returns the look, and what isn't there."""
        def wrong(shot) -> str:
            return next((w for first, values in run.typed if (w := missing(shot.things, first, values))), "")
        shot, right = self.until(lambda s: not wrong(s), AT_ONCE, "for what was typed", shot)
        if not right:  # before it says so, it looks closer
            self.brain.reader.doubt([t.box for t in shot.things if t.kind in eyes.FIELDS])
            shot = self.look()
        return shot, wrong(shot)

    @staticmethod
    def as_of_now(run: Running, shot) -> str:
        """What has come of the last option until now: a page goes on changing after it, such as a list that is
        sorted a moment later."""
        name, ended, before, part, was = run.went
        what = eyes.came(*eyes.alike(before, shot), *(
            (s.context or {}).get("window_title", "") for s in (before, shot)), pages=(before.page, shot.page))
        if part:
            run.brought[part] = eyes.came(*eyes.alike(was, shot))[:120] if was is not before else what[:120]
        run.last = run.steps[-1] = f"{name}: {ended or 'done'}" + (f"; {what}" if what != eyes.NOTHING else "")
        return what

    # ------------------------------------------------------------ a job

    def run(self, job, shot=None, more: list[str] = (), until=None) -> bool | None:
        """Carry out a job. Returns whether it is done, or None if it is put aside, as its page still needs a
        while and others can go on. until: it is only begun, before its details are known: it goes as far as it can
        without them, and looks now and then whether more can be done, until this is so (Brain.get_ready)."""
        b, run, last = self.brain, job.running or Running(job.call), None
        job.running, call, run.since, run.went, run.seen = run, run.call, time.time(), None, None
        self.enough = until
        shot = shot if shot is not None and shot.things and hasattr(shot, "took") else None
        while True:
            if until and (b._stop.is_set() or until()):
                return self.aside(run, shot or last) if run.steps else None
            if b._stop.is_set():
                return self.over(run, job, shot, "stopped")
            shot = last = shot or self.look()
            self.tabs.see(shot)
            if run.went:
                self.as_of_now(run, shot)
            here = self.here(run, shot)
            if here and self.tabs.stale:
                settle(0.1, "for the page")
                shot = None
                continue
            if here:
                run.look(shot)
                self.named_below(run, shot)
            offers = self.offers(run, shot)
            if until and run.steps and not here:
                offers = []  # (the person has gone elsewhere since: they are left alone until the plan is there)
            if here:
                self.all_days(run, shot)
            if until and not offers:  # the rest needs its details, or the window is still to come
                end = time.time() + NOW_AND_THEN
                while not until() and not b._stop.is_set() and time.time() < end:
                    settle(0.05, "for the plan")
                shot = None
                continue
            if not here and not run.state.can:
                return self.over(run, job, shot, f"stuck: nothing with {call.at} is open")
            if not run.state.can and run.state.place not in run.bare and not (
                    eyes.over_page(shot.things) or call.recipe.done and not run.coming(shot)):
                if run.time_left > (0 if run.coming(shot) else PATIENCE - EFFECT_S):
                    settle(0.1, "for the page")  # nothing that the recipe knows is there yet
                    shot = None
                    continue
                run.bare.add(run.state.place)  # (nor will it come: what is there has to do)
            if not run.state.can and empty(shot):
                return self.over(run, job, shot, "stuck: the page didn't come")
            if not offers and not run.ways.open(run.state, "other"):
                print("  no way of the recipe is left here: small steps")
                return self.small_steps(run, job)
            if run.time_left < 0:
                return self.over(run, job, shot, "stuck: nothing new has come for a while")
            a, state, moved = self.answered(run, shot, offers, more)
            if moved:  # it was given for a screen that isn't there any more
                shot = moved
                continue
            ms = b.jev.last_ms
            why = next((g[2] for k, g in self.guards.items() if here and g[2] and decide.noul(a, k) >= g[1]), "")
            name, sure = self.pick(run, a, offers)
            if until and (why or name not in (*offers, "wait") or any(
                    decide.noul(a, k) >= g[1] for k, g in self.guards.items() if not g[2])):
                return self.aside(run, shot) if run.steps else None
            if why:
                return self.over(run, job, shot, why)
            short = name in offers and not self.met(run, a, name)  # what it needs isn't so
            wrong = (name in ("other", "stuck") or short) and self.filled(run) and "look_right" in a and (
                decide.noul(a, "look_right") < YES)
            doubt = name in ("other", "stuck", "wait") and any(
                call.recipe.options[n].needs != "right" and not self.met(run, a, n) for n in offers)
            if (short or wrong or doubt) and not shot.both and not shot.drawn and not eyes.over_page(shot.things):
                # before it goes by what is missing, it looks with both pairs of eyes, and below the edge of the window
                shot.beyond = self.look(beyond=True).beyond
                shot.things, shot.both = b.and_seen(shot, shot.things), True
                continue
            if wrong:  # a click can come too early, or a page take back what was set: its parts are open again, and
                print("  all of it was filled in, but it isn't right: its parts are open again")  # the model says
                form = {call.recipe.options[p].thing for p in self.form(run)}  # which one is missing
                run.done = {n: v for n, v in run.done.items() if call.recipe.options[n].thing not in form}
                continue
            if name in offers and call.recipe.options[name].ends and run.still(shot) < SETTLED_S and (
                    sure < SURE or self.may_come(run, name, offers)):
                settle(0.1, "for a page that is still changing")  # what would make it sure can still come, such as
                shot = None                                       # the button to sort a list
                continue
            if short and call.recipe.options[name].other == "wait" and run.still(shot) <= STILL_S:
                print(f"  [{ms:.0f} ms] {name} ({sure:.2f}), but not yet: {call.recipe.options[name].needs} is no")
                name = "wait"
            if name in offers and not self.met(run, a, name):  # not yet: what else, then?
                blocked = tuple(n for n in offers if not self.met(run, a, n))
                print(f"  [{ms:.0f} ms] {name} ({sure:.2f}), but not yet: {call.recipe.options[name].needs} is no")
                a, state, _ = self.ask(run, shot, offers, more, blocked)
                if not self.met(run, a, name):  # (asked about the doubt itself, it may be sure)
                    name, sure = self.pick(run, a, [n for n in offers if n not in blocked])
            if name == "wait" and "leave" in a and decide.noul(a, "leave") >= YES:
                name, sure = "later", decide.noul(a, "leave")
            times = int(decide.choice(a, "times")[0] or 1) if name in offers and call.recipe.options[name].times else 1
            record = {"kind": "option", "said": str(call), "option": name, "sure": round(sure, 2), "offered": offers,
                      "ms": round(ms), "state": state, "answers": a}
            parts = [p for p in call.parts(name, run.best) if not run.is_done(p)] if name in offers else []
            print(f"  [{ms:.0f} ms] {name}" + (f" ({', '.join(parts)})" if len(parts) > 1 else "")
                  + (f" × {times}" if times > 1 else "") + f" ({sure:.2f})")
            if name == "wait":  # (this one can be taken again, until the page has been still for a while)
                b.log.save({**record, "did": "waited"}, shot)
                run.waiting = run.waiting or time.time()
                settle(A_MOMENT, "a wait it picked")
                shot = None
                continue
            run.waiting, run.went = 0.0, None
            run.ways.take(run.state, name)
            run.scrolled = next((m for _, m in reversed(run.left(name)) if m.startswith("scroll ")), None) if name in offers else None
            if run.scrolled:
                run.small.sights.take(shot.page.split("#")[0] or shot.app, run.scrolled)
            if name in offers and any(decide.noul(a, k) >= g[1] for k, g in self.guards.items() if not g[2]):
                b.log.save({**record, "did": "waits for a yes"}, shot)
                b.ask_first(str(call), f"{name}: " + ", ".join(m for _, m in run.left(name)), list(run.steps),
                            lambda: self.do(run, name, shot, times) and run.last, lambda: self.run(job, None, more))
                return False
            if name in ("done", "stuck", "later"):
                b.log.save({**record, "did": name}, shot)
                if name != "later":
                    return self.over(run, job, shot, "" if name == "done" else "stuck")
                return self.aside(run, shot)
            if name == "other":
                b.log.save({**record, "did": "a small step"}, shot)
                was, done = run.state, b.in_steps(str(call), None, list(run.steps), knows=call.recipe.context,
                                                  most=len(run.steps) + 1, ways=run.small, not_now=self.blocked(run, a, shot))
                run.last = "other: " + (b.goal.did[-1] if b.goal and b.goal.did else "a small step")
                run.steps.append(run.last)
                if done and not reads(call.recipe):  # (what is to be read isn't done before that)
                    return self.over(run, job, b._after, "")
                shot = self.look()
                self.goes_on(run, here, shot)
                if run.small.at(eyes.state(shot.things)):  # another screen: it has small steps of its own
                    run.ways.taken.discard((was, "other"))
                    run.since = time.time()
                continue
            before = shot
            shot, ended, what = self.do(run, name, shot, times)
            if b._stop.is_set():  # (it can be done when the job goes on)
                run.ways.taken.discard((run.state, name))
            self.goes_on(run, here, shot)
            print(f"    -> {ended or 'done'}" + (f"; {what[:300]}" if what != eyes.NOTHING else ""))
            b.log.save({**record, "did": run.steps[-1], "result": ended or "done"}, before)
            if call.recipe.options[name].ends and not ended:
                return self.over(run, job, shot, "")

    def aside(self, run: Running, shot) -> None:
        """The job goes on later, with all that this run knows; on a website in its own tab. Its place can be opened again then."""
        call, run.waiting = run.call, 0.0
        opens = {n for n, o in call.recipe.options.items() if o.do == OPEN}
        run.ways.taken = {(state, way) for state, way in run.ways.taken if way not in opens}
        if "." in call.at:
            if shot and in_browser(shot) and self.here(run, shot):
                run.tab = self.tabs.front
                self.tabs.belongs(run.tab, call.at, str(call) if call.whole else "")
            call.recipe.options.setdefault("back", book.Option("back", ["go to {at}"], "this job was begun already, in another tab", thing="back"))
        self.brain._after = shot

    def back_to(self, app: str, tab: Tab | None) -> None:
        """An app that was in front before, and in a browser one of its tabs. If something else comes up at that moment, such as a
        call, it is left alone: the next look finds out what it is (Brain.near)."""
        b = self.brain
        with contextlib.suppress(RuntimeError):
            if app and b.mac.front_app()[0] != app:
                b.do_step(lambda: b.mac.open_app(app), ("open_app", app))
            shot, _ = self.until(lambda s: s.app == app, PATIENCE, "for the app")
            if tab and self.tabs.see(shot) is not tab:
                there = dict(zip(map(id, self.tabs.row), self.tabs.things(shot.things)))
                if id(tab) in there:
                    self.press(shot, there[id(tab)])
                    self.until(lambda s: self.tabs.see(s) is tab, PATIENCE, "for the tab")

    def goes_on(self, run: Running, here: bool, shot) -> None:
        """A step on the page of the job has led to a new tab: the job is there now, also while that has no address."""
        was, front = self.tabs.front, self.tabs.see(shot)
        if here and front is not None and front is not was and not front.at and not front.page:
            self.tabs.belongs(front, run.call.at)

    def small_steps(self, run: Running, job) -> bool:
        """The job without a recipe: one move at a time, each picked from all that is there."""
        had = len(run.steps)
        ok = self.brain.in_steps(str(run.call), None, list(run.steps), knows=[*run.call.recipe.context, *job.knows],
                                 read=job.read, ways=run.small)
        run.steps += [f"other: {s}" for s in self.brain.trace[1][had:]]
        self.noted(job, run)
        if ok and self.brain._after:
            self.tabs.belongs(self.tabs.see(self.brain._after), run.call.at, str(run.call))
        return ok

    @staticmethod
    def noted(job, run: Running) -> None:
        """How it went, for what is learned from it."""
        job.went, job.tried, job.there = list(run.steps), dict(run.tried), list(run.there)
        job.never = [n for n, o in run.call.recipe.options.items() if n not in run.could and n != "back" and all(
            map(run.call.known, [o.when, *o.do]))]

    def over(self, run: Running, job, shot, why: str) -> bool:
        """The job is over. why: it isn't done, and this is the reason."""
        b = self.brain
        b._after = shot
        tab = self.tabs.see(shot) if shot else None
        if not why:
            self.tabs.belongs(tab, run.call.at, str(run.call))
        job.page = shot.page if shot else ""
        self.noted(job, run)
        if b.goal:
            b.goal.did += run.steps[-6:] + ([why] if why else [])
        print(f"  {'done' if not why else why} ({run.asked} questions to the decision model)")
        return not why


def key(shot) -> frozenset:
    """What tells one screen from another: its things, not the days of a calendar or the tabs."""
    return frozenset((t.key[:3], t.holds, t.state) for t in shot.things if not t.own)


def missing(T: list[eyes.Thing], first: eyes.Thing, values: list[str]) -> str:
    """Which of these values, typed one after the other from this field on, isn't in the fields, in words. "" if all are."""
    F = [t for t in T if t.kind in eyes.FIELDS]
    at = next((i for i, t in enumerate(F) if t.key == first.key or at_one_place(t, first)), None)
    if at is None:
        return ""  # (it has closed with the last key)
    column = sorted((t for t in F if abs(t.box[0] - F[at].box[0]) < 0.01), key=lambda t: t.box[1])
    n = column.index(F[at])
    rest = iter(column[n:] + column[:n])  # (after the last field Tab leads to the first one)
    for v in values:
        if v and not any(as_much(v, t.holds) for t in rest):
            return f"{v} isn't in the fields: " + ", ".join(f"{t.name} holds «{t.holds}»" for t in column)
    return ""


def at_one_place(a: eyes.Thing, b: eyes.Thing) -> bool:
    return all(abs(x - y) < 0.006 for x, y in zip(a.box, b.box))


def as_much(typed: str, holds: str) -> bool:
    """A field holds what was typed: the same number, which it can write with a unit and with fewer or more places, or the same
    letters."""
    try:
        want, m = float(typed), re.search(r"[-\u2212\u2013]?\s*\d+(?:[.,]\d+)?", holds)
    except ValueError:
        return bool(bare(typed)) and bare(typed) in bare(holds)
    if not m:
        return False
    text = re.sub(r"[\u2212\u2013]", "-", m[0]).replace(" ", "").replace(",", ".")
    return abs(want - float(text)) <= 0.6 * 10.0 ** -len(text.partition(".")[2]) if "." in text else want == float(text)


def bare(s: str) -> str:
    return "".join(re.findall(r"\w", s.lower()))


def held(shot) -> dict[str, str]:
    """What stands in the fields, but for what moves by itself, such as the slider of a video that plays."""
    return eyes.fields([t for t in shot.things if not t.slide and not t.restless])


def in_browser(shot) -> bool:
    return not shot.app or shot.app in mac_actions.BROWSERS


def loading(shot) -> bool:
    """Something is still on its way: the browser says so, or the page has nothing on it yet."""
    return eyes.loading(shot.things) or empty(shot)


def empty(shot) -> bool:
    """A browser with nothing on its page."""
    return shot.app in mac_actions.BROWSERS and not any(not t.own for t in shot.things)


def settle(seconds: float, why: str) -> None:
    with clock.span("pause", why):
        time.sleep(seconds)
