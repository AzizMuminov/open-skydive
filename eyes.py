"""What is in the window in front, as macOS itself tells it: every word, button, field, list entry and
calendar day with its exact name and place. No picture and no text recognition: four websites with a
list or a calendar open took 0.02 to 0.13 s in Safari, and "Saturday, January 2, 2027 (button)" can't
be misread or mixed up with another 2.

    mac_actions.window_nodes()   reads the elements, in the order macOS tells them
    things()    what a person sees there, each once, with the group it is in: "Country, city or
                airport in «destination» (text field)"
    fields()    what stands in all the fields of a form, also in those further down
    came()      what a step changed, in a few words: "«Where to?» now holds «Miami»"
    words()     a page, a mail or a document in its own words, to be read

It only tells what is there. What to do with it is the decision model's pick (agent.Brain).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field, replace

import mac_actions as mac
from mac_actions import FIELDS, KINDS, Node, Shot

WORDS = ("text", "heading", "picture")  # to read; the rest is there to be clicked
# the words inside of these are told by their name
WHOLE = {"button", "link", "tab", "option", "checkbox", "pop-up menu", "menu button", "menu item",
         "heading", "entry", *FIELDS}
PAGES = {"AXWebArea", "AXSheet", "AXPopover"}  # a page, and what the browser puts in front of it
ASK = {*FIELDS, "pop-up menu", "checkbox", "option", "slider", "stepper"}  # what a form is made of
ONE_LINE = 0.045     # of the screen's height: a text area that is no higher has room for one line
GROUPS = {"AXGroup", "AXList", "AXTable", "AXOutline", "AXSheet", "AXMenu", "AXPopover", "AXRadioGroup"}
LISTS = {"AXList", "AXMenu", "AXOutline"}
NAME = 90            # letters of a name,
GROUP = 44           # of the name of a group,
FULL = 300           # and of a name that the language model reads
NEW = 7              # new things told after a step
MOST_FIELDS = 60
NAMELESS = "a field without a name"
ROW = 0.01           # a row is at least so high, of the screen's height
SHEET = 60           # things: more than that are a page of their own, and not laid over one
MOST_NAMED = 5       # names of a job that are looked up on the page
MOST_FAR = 40        # things further down or up that can be picked at one step
SHORT = 40           # letters at most of mere words that are offered there


@dataclass
class Thing:
    """Something on the screen, by what it is called."""
    name: str
    kind: str
    group: str
    box: tuple
    holds: str = ""      # what stands in a field, or what a pop-up menu is set to
    state: str = ""      # on, off, chosen, in front
    cursor: bool = False
    beside: str = ""     # a field: the words in front of it in its box, such as a chosen city
    near: str = ""       # one of several with this name: the words it stands next to
    full: str = ""       # its whole name: an offer's can be a sentence with all its details
    text: str = ""       # all that stands in a big field: a document, a mail
    own: bool = False    # the browser's own (its toolbar and tabs), not the page's
    menu: bool = False   # an entry of a menu that macOS has opened over the window,
    covered: bool = False  # and all the rest while it is open: it can't be clicked
    over: bool = False   # it lies over the page (_sheet)
    far: int = 0         # it comes into view by scrolling: 1 further down, -1 further up, in this
    part: tuple = ()     # part of the window
    at: tuple | None = None  # where its name stands: there it is clicked
    el: object = field(default=None, compare=False, repr=False)  # what macOS knows it by (Node.el)
    drawn: bool = False  # words read from a picture: the page or the app didn't tell them in time
    by_eye: bool = False  # and in a window that is always read so, with what kind of thing it is (drawn.py)
    restless: bool = False  # it changes by itself, such as a counter that runs (Brain.meanwhile)
    slide: tuple = ()    # a slider: the place of its handle (from the left, from the top), what it is
    #                      set to, from where to where it goes, over how much of the screen's width,
    #                      and which place (from the left) stands for what it is set to

    @property
    def key(self) -> tuple:
        """What tells it from the others, also on the next look. Of words read from a picture only what is read
        the same way each time: a sign beside them, or a light behind them, can add a letter that isn't there."""
        name = " ".join(re.findall(r"[^\W\d_]{2,}|\d+", self.name.lower())) or self.name if self.drawn else self.name
        return name, self.kind, self.group, self.near

    @property
    def spot(self) -> tuple[float, float]:
        """Where a person clicks it: on its name, else in its middle. A page can report a box that is
        much bigger than what shows of it, with other things over its middle."""
        l, t, r, b = self.at or self.box
        return (l + r) / 2, (t + b) / 2

    @property
    def place(self) -> tuple:
        """Where it is, whatever it is called now."""
        return self.kind, round(self.box[0], 2), round(self.box[1], 2)

    @property
    def short(self) -> str:
        """What it is called, without what may be different another time."""
        return f"«{self.name}»" + (f" in «{self.group}»" if self.group else "") + f" ({self.kind})"

    @property
    def label(self) -> str:
        """Its name with the group it is in, and what it holds."""
        return (self.name + (f" {self.near}" if self.near else "")
                + (f" in «{self.group}»" if self.group else "")
                + (f", holds «{self.holds}»" if self.holds else "")
                + (f", beside {self.beside}" if self.beside else ""))


def _clean(s: str, most: int = NAME) -> str:
    return " ".join(str(s or "").replace("\u200b", "").replace("\ufffc", "").split())[:most]


def _held(value: str) -> str:
    """What stands in a field: of a long text the beginning and the end, where typing goes on."""
    s = " ".join(str(value or "").replace("\u200b", "").replace("\ufffc", "").split())
    return s if len(s) <= NAME else f"{s[:NAME // 2]} ... {s[-NAME // 2:]} ({len(s)} letters)"


def _sheet(nodes: list[Node]) -> range:
    """What a page has laid over all of itself, such as a survey in the middle of a dimmed page: nothing else can be
    clicked then. A page that says so (a dialog) doesn't tell the rest. This one shows only by its place: it
    comes after the page, covers all of it, and only its middle holds something."""
    def area(b) -> float:
        return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])

    def told(some) -> list[Node]:
        return [m for m in some if m.box and not m.far and (m.name or m.value) and KINDS.get(m.role)]
    at = next((i for i, n in enumerate(nodes) if n.role == "AXWebArea" and n.box), None)
    if at is None:
        return range(0)
    page = nodes[at].box
    for i in range(at + 1, len(nodes)):
        n = nodes[i]
        if n.depth <= nodes[at].depth:
            break
        if not n.box or n.far or area(n.box) < 0.95 * area(page):
            continue
        end = next((j for j in range(i + 1, len(nodes)) if nodes[j].depth <= n.depth), len(nodes))
        on = told(nodes[i + 1:end])
        if not on or len(on) > SHEET or not any(KINDS.get(m.role) in ("button", "link") for m in on) or len(
                told(nodes[at + 1:i])) < 8:
            continue
        l, t, r, b = (f(m.box[k] for m in on) for k, f in enumerate((min, min, max, max)))
        if area((l, t, r, b)) <= 0.6 * area(page) and abs((l + r) - (page[0] + page[2])) < 0.3 and (
                abs((t + b) - (page[1] + page[3])) < 0.5 * (page[3] - page[1])):
            return range(i, end)
    return range(0)


def over_page(T: list[Thing]) -> str:
    """What lies over the page, in words, if something does (_sheet)."""
    on = [t for t in T if t.over]
    return "; ".join(f"{t.name[:80]} ({t.kind})" for t in on[:12])


def things(nodes: list[Node], browser: bool = True, letters: int = FULL) -> list[Thing]:
    """What a person sees there, each once. browser: what isn't in the page is the browser's own (in
    another app, such as Mail, a web page is only a part of what it shows). letters: so much of a
    paragraph is told (all of it, when the page is to be read)."""
    out: list[Thing] = []
    page = browser and any(n.role == "AXWebArea" for n in nodes)
    up: list[tuple] = []  # what it is inside of: depth, kind, role, name of the group, how it is told
    told: dict[int, Thing] = {}  # by its depth: what it is inside of, as it is told
    drawn: dict[int, tuple] = {}  # for boxes to tick that a page hides: where it draws its own
    once: set[tuple] = set()
    nodes = _sliders(_rows(nodes))
    sheet = _sheet(nodes) if page else range(0)
    for i, n in enumerate(nodes):
        while up and up[-1][0] >= n.depth:
            told.pop(up.pop()[0], None)
        kind, name, value = _kind(n, up), _clean(n.name), _clean(n.value)
        if kind == "text" and not name:
            name = value
        if kind in FIELDS and value and name == value:
            name = _clean(n.hint) or "a field"  # a site can call a field by what stands in it
        if not name and kind in ("button", "link", "item", "tab", "option", "menu item"):
            name = _inside(nodes, i)
        over = ""
        if kind == "slider" and len(name.split()) < 2:  # "Max." or nothing: the words before it say
            over = next((t.name for t in reversed(out) if t.kind in ("text", "heading") and not t.own
                         and re.search(r"[^\W\d_]{3}", t.name)), "")  # of what
            name, over = (name, over) if name else (over, "")
        full = _clean(max(n.name, n.value if kind == "text" else "", name, key=len), letters)
        whole = any(k in WHOLE for _, k, *_ in up)
        shown = not (whole and kind in (*WORDS, "item")) and n.sub not in mac._WINDOW_BUTTONS
        if kind == "item":  # a row of a calendar or a table: what is in it is told by itself
            inside = [KINDS.get(m.role) for m in _within(nodes, i)]
            shown = shown and not set(inside) & WHOLE and inside.count("item") < 2
        if kind in ("text", "item") and any(said and (k == "text" or k == "item" and full in said)
                                            for _, k, _, _, said in up):
            shown = False  # the words of a label or a cell, told by it already
        if kind == "text" and n.box and not n.far and told:
            _stands(told[max(told)], name, n.box)
        if n.box and kind and (name or kind in ASK) and shown:
            groups = [g for *_, g, _ in up if g]
            holds = _held(n.value) if kind in (*FIELDS, "pop-up menu") and value != name else (
                "{2:g}, from {3:g} to {4:g}".format(*n.span) if len(n.span) > 2 else "")
            box = tuple(round(x, 3) for x in n.box)
            if (kind, name, box) in once:
                continue
            once.add((kind, name, box))
            roles = {r for _, _, r, *_ in up}
            out.append(Thing(name, kind, over or next((g for g in reversed(groups)
                                                       if g.lower() not in name.lower()), ""),
                             n.box, holds, _state(kind, value), n.cursor, full=full,
                             text=n.value if kind == "text area" else "",
                             own=browser and not roles & {*PAGES, "AXMenu"} and (
                                 page or "AXToolbar" in roles or n.sub == "AXTabButton"), far=n.far, part=n.part,
                             menu=kind == "menu item" and "AXWebArea" not in roles, el=n.el,
                             slide=n.span if len(n.span) > 2 else (), over=i in sheet))
            if kind not in WORDS and not out[-1].own:
                told[n.depth] = out[-1]
            if n.role in mac.DRAWN and _hidden(n.box):
                drawn[id(out[-1])] = next((m.box for m in nodes[i + 1:i + 2] if m.depth == n.depth
                                           and m.box and m.role not in mac.DRAWN), None)
        up.append((n.depth, kind, n.role, _clean(n.name, GROUP) if n.role in GROUPS else "",
                   full if shown else ""))
    if any(t.menu for t in out):
        for t in out:
            t.covered = not t.menu
    elif any(t.over for t in out):
        for t in out:
            t.covered = not t.over and not t.own
    _labels(out, drawn)
    out = _joined(out)
    _named(out)
    for t in out:
        if t.slide:  # "$430+" under the handle says more than "30, from 0 to 30"
            says = next((w.name for w in out if w.kind == "text" and w.name[:1] and re.search(r"\d", w.name)
                         and abs(sum(w.box[::2]) / 2 - t.slide[0]) < HANDLE and
                         abs(sum(w.box[1::2]) / 2 - t.slide[1]) < WIDE), "")
            t.holds = f"{says} ({t.holds})" if says else t.holds
    out = [t for t in out if t.name != NAMELESS or t.box[3] - t.box[1] >= 3 * mac.SHOWS]
    out = [t for t in out if not _twin(t, out)]
    _beside(out)
    out = [t for t in out if not _names_it(t, out)]
    _told_apart(out)
    return out


def _rows(nodes: list[Node]) -> list[Node]:
    """A page can report the rows of a list much higher than what shows of them, each lying over the
    next ones. Each ends where the next one begins, and what is in it ends there, too."""
    ends: dict[int, float] = {}
    after: dict[int, Node] = {}  # by depth: the one that comes next beside it
    for i in range(len(nodes) - 1, -1, -1):
        a = nodes[i]
        b = after.get(a.depth)
        if a.box and b and b.box and not a.far and not b.far and a.role == b.role and (
                abs(a.box[0] - b.box[0]) < 0.003 and a.box[1] + ROW < b.box[1] < a.box[3]):
            ends[i] = b.box[1]
        after = {d: n for d, n in after.items() if d < a.depth}
        after[a.depth] = a
    if not ends:
        return nodes
    out, up = [], []  # what it is inside of: depth, where that ends
    for i, n in enumerate(nodes):
        while up and up[-1][0] >= n.depth:
            up.pop()
        end = min([ends.get(i, 1.0), *(e for _, e in up)])
        if n.box and not n.far and n.box[1] + ROW < end < n.box[3]:
            n = replace(n, box=(*n.box[:3], end))
        if i in ends:
            up.append((n.depth, end))
        out.append(n)
    return out


WIDE = 0.04          # the box of a slider that is wider than this is its whole track,
TRACK = 0.2          # which is taken to be so wide, if the page doesn't tell (parts of the screen),
HANDLE = 0.011       # and its handle so


def _sliders(nodes: list[Node]) -> list[Node]:
    """Each slider with the place of its handle (Thing.slide). A page tells the box of the handle, or of
    the whole track, or a dot on it. Two on one track (the lowest and the highest price) end where the
    other one stands, so the track goes from the lowest to the highest of both."""
    out, all_ = list(nodes), []
    for i, n in enumerate(nodes):
        if n.role == "AXSlider" and n.span and n.box and re.fullmatch(r"-?\d+(\.\d+)?", n.value):
            around = next((m.box for m in reversed(nodes[:i]) if m.depth < n.depth and m.box
                           and m.box[2] - m.box[0] > WIDE), n.box)
            all_.append((i, float(n.value), around, (n.box[1] + n.box[3]) / 2))
    for i, value, around, y in all_:
        both = [(j, v) for j, v, a, y_ in all_ if a == around and abs(y_ - y) < 0.01]
        lo, hi = min(nodes[j].span[0] for j, _ in both), max(nodes[j].span[1] for j, _ in both)
        l, _, r, _ = nodes[i].box
        if 3 * mac.SHOWS / 2 < r - l <= WIDE:
            x, width = (l + r) / 2, 0.0
            for j, v in both:
                if v != value:
                    width = ((nodes[j].box[0] + nodes[j].box[2]) / 2 - x) / (v - value) * (hi - lo)
            width = width if WIDE < width < 1 else TRACK
        else:
            l, r = (l, r) if r - l > WIDE else (around[0], around[2])
            h = next((m.box[2] - m.box[0] for m in nodes[i + 1:i + 2]
                      if m.role == "AXValueIndicator" and m.box), HANDLE)
            width = r - l - h
            x = l + h / 2 + (value - lo) / (hi - lo) * width
        out[i] = replace(nodes[i], box=(x - HANDLE, y - HANDLE, x + HANDLE, y + HANDLE),
                         span=(x, y, value, lo, hi, width, x))
    return out


def by_moves(slide: tuple, moves: list[tuple[float, float]]) -> tuple:
    """Where a slider's handle goes by, after its first moves: (where it was let go, what the slider was
    set to there). What the page tells of the track is only near, and the box of a handle can hold its
    number too. Two moves say exactly which place stands for which value."""
    x, y, now, lo, hi, width, _ = slide
    at, value = moves[-1]
    for x_, value_ in moves[-2::-1]:
        if value_ != value and WIDE / 2 < (at - x_) / (value - value_) * (hi - lo) < 1:
            width = (at - x_) / (value - value_) * (hi - lo)
            break
    return x, y, now, lo, hi, width, at + (now - value) / (hi - lo) * width


def slides(T: list[Thing], said: str) -> dict[str, tuple[Thing, float, str]]:
    """Where the handles of the sliders in view can go: to a number of the job, some way, or to an end.
    By what it is called: the slider, where from the left, and what it would be set to there."""
    numbers = sorted({float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", said)})
    out = {}
    for t in T:
        if not t.slide or t.far or t.covered:
            continue
        _, _, now, lo, hi, width, at = t.slide
        one = 1.0 if hi - lo >= 3 else 0.0  # many count in whole steps
        to = {f"to {n:g}": n for n in numbers if lo <= n <= hi}
        for way, sign in (("lower", -1), ("higher", 1)):
            for much, part in (("a lot ", 0.3), ("", 0.1), ("a little ", 0.03)):
                to[much + way] = now + sign * max(part * (hi - lo), one)
        to.update({"as low as it goes": lo, "as high as it goes": hi})
        for how, n in to.items():
            n = min(hi, max(lo, n))
            if n != now:
                name = t.name + (f" in «{t.group}»" if t.group else "")
                out[f"{name}: {how}"] = t, at + (n - now) / (hi - lo) * width, (
                    f"from {now:g} to about {n:g}")
    return out


def _hidden(box: tuple) -> bool:
    return box[3] - box[1] < 3 * mac.SHOWS


def _kind(n: Node, up: list[tuple]) -> str:
    """What it is, in the app's words."""
    kind = KINDS.get(n.role, "")
    pages = [i for i, u in enumerate(up) if u[2] in PAGES]  # (a page is itself in the browser's tabs)
    around = {role for _, _, role, *_ in up[pages[-1] if pages else 0:]}
    if n.role == "AXComboBox" and not n.typed:
        return "pop-up menu"
    if n.sub == "AXTabButton" or (n.role == "AXRadioButton" and "AXTabGroup" in around):
        return "tab"
    if kind == "text" and n.name and around & LISTS:
        return "entry"  # one of the choices in a list that a field opened
    return kind


def _state(kind: str, value: str) -> str:
    on = value in ("1", "True")
    return (("on" if on else "off") if kind == "checkbox" else "in front" if kind == "tab" and on
            else "chosen" if kind == "option" and on else "")


def _within(nodes: list[Node], i: int):
    """What an element holds."""
    for m in nodes[i + 1:]:
        if m.depth <= nodes[i].depth:
            break
        yield m


def _inside(nodes: list[Node], i: int) -> str:
    """The words inside of an element that has no name."""
    words: list[str] = []
    for m in _within(nodes, i):
        w = _clean(m.name or m.value)
        if w and w not in words:
            words.append(w)
    return _clean(" ".join(words))


def _stands(t: Thing, words: str, box: tuple) -> None:
    """These words are in it or next to it: if its name begins with them, there it is clicked."""
    if not t.at and not t.far and t.kind not in (*FIELDS, "pop-up menu") and words and (
            t.name.lower().startswith(words[:NAME].lower())):
        t.at = box


def _labels(T: list[Thing], drawn: dict[int, tuple]) -> None:
    """A box to tick that a page draws itself: the real one is hidden there, a point or two in size,
    and its label comes right after it, with its words or without (drawn: where it is, by the id of the
    thing; the box that a person sees is at its left end)."""
    for i, t in enumerate(T):
        if t.kind not in ("checkbox", "option") or t.own:
            continue
        for w in T[i + 1:i + 3]:
            if w.kind not in WORDS:
                break
            _stands(t, w.name, w.box)
        l, top, r, b = t.box
        d = drawn.get(id(t))
        if not t.at and not t.far and d and not _hidden(d) and abs(d[0] - l) < 0.05 and (
                abs(d[1] - top) < 0.03):
            t.at = (d[0], d[1], min(d[0] + 0.8 * (d[3] - d[1]), d[2]), d[3])
            t.box = (min(l, d[0]), min(top, d[1]), *d[2:])
        elif t.at and _hidden(t.box):  # with the box that is drawn there, if it is close by
            near = 0 <= t.at[0] - l < 0.05 and abs(t.at[1] - top) < 0.03
            t.box = (l if near else t.at[0], min(top, t.at[1]) if near else t.at[1], *t.at[2:])


def _joined(T: list[Thing]) -> list[Thing]:
    """The pieces of one line of words («Sign in to », «save 10% or more») as one."""
    out: list[Thing] = []
    for t in T:
        p = out[-1] if out else None
        if (p and p.kind == t.kind == "text" and abs(p.box[1] - t.box[1]) < 0.004
                and -0.002 < t.box[0] - p.box[2] < 0.012 and len(p.name) + len(t.name) < NAME):
            p.name = p.full = _clean(f"{p.name} {t.name}")
            p.box = (p.box[0], min(p.box[1], t.box[1]), t.box[2], max(p.box[3], t.box[3]))
        else:
            out.append(t)
    return out


def in_line(a: Thing, b: Thing) -> bool:
    """Side by side: they share more than half of the height of the lower one."""
    both = min(a.box[3], b.box[3]) - max(a.box[1], b.box[1])
    return both > 0.5 * min(a.box[3] - a.box[1], b.box[3] - b.box[1])


def _named(T: list[Thing]) -> None:
    """A field that a site gave no name is called by the words a person goes by: right above it, on
    its left, or for a box to tick on its right. A menu by what it shows, if they only say the same."""
    words = [t for t in T if t.kind in ("text", "heading") and not t.own]
    for f in T:
        if f.name or f.own:
            continue
        l, top, r, bottom = f.box
        side = [t for t in words if in_line(t, f)]
        left = min(((l - t.box[2], t) for t in side if -0.005 <= l - t.box[2] < 0.25),
                   key=lambda x: x[0], default=(1.0, None))
        if any(o is not f and o.kind in ASK and in_line(o, f) and o.box[0] < l
               and left[1] and o.box[0] > left[1].box[0] for o in T):
            left = (1.0, None)  # those words belong to the field before it
        right = min(((t.box[0] - r, t) for t in side if -0.005 <= t.box[0] - r < 0.03),
                    key=lambda x: x[0], default=(1.0, None))
        above = min(((top - t.box[3], t) for t in words if -0.005 <= top - t.box[3] < 0.05
                     and t.box[0] < r and t.box[2] > l), key=lambda x: x[0], default=(1.0, None))
        near = ([right, left, above] if f.kind in ("checkbox", "option") else
                [above, left] if above[0] < 0.013 else [left, above])
        f.name = f.full = next((t.name for _, t in near if t), "") or NAMELESS
        if f.kind == "pop-up menu" and f.holds and f.holds in f.name:
            f.name, f.full, f.holds = f.holds, f.holds, ""


def _twin(t: Thing, T: list[Thing]) -> bool:
    """A field without a name where one with a name lies: a page can tell the same field twice, as the
    box and as what is typed into. A click on either goes to the same one."""
    if t.kind not in FIELDS or t.name != NAMELESS:
        return False
    f = next((f for f in T if f is not t and f.kind in FIELDS and f.name != NAMELESS
              and all(abs(a - b) < 0.02 for a, b in zip(f.box, t.box))), None)
    if f:
        f.cursor, f.holds = f.cursor or t.cursor, f.holds or t.holds
    return bool(f)


def one_line(t: Thing) -> bool:
    """A field with room for one line, such as a search box: new words take the place of the old ones.
    Some sites make theirs of a text area."""
    return t.kind != "text area" or t.box[3] - t.box[1] < ONE_LINE


def _names_it(t: Thing, T: list[Thing]) -> bool:
    """Words that only say the name of the field, the menu or the choices right beside or under them:
    those are told by that name already, and a click on it does nothing."""
    if t.kind != "text" or t.far:
        return False
    l, top, r, b = t.box
    name = t.name.lower()
    return any((f.name.lower() == name or f.kind == "option" and f.group.lower() == name)
               and not f.far and not _hidden(f.box)
               and max(f.box[0] - r, l - f.box[2]) < 0.03 and max(f.box[1] - b, top - f.box[3]) < 0.03
               for f in T if f.kind in ASK)


def _beside(T: list[Thing]) -> None:
    """The words in front of a field in its own box. A city that was chosen can stand there as a
    little label, with the field itself empty."""
    for f in T:
        if f.kind in FIELDS and f.group:
            f.beside = ", ".join(f"«{t.name}»" for t in T if t.kind == "text" and in_line(t, f)
                                 and t.group == f.group and t.box[2] <= f.box[0] + 0.005)


def _told_apart(T: list[Thing]) -> None:
    """Things with the same name: each with the words it stands next to, on its left or else
    above it ("Remove right of «Oslo»", "Select under «$129»")."""
    same: dict[tuple, list[Thing]] = {}
    for t in T:
        if t.kind not in WORDS:
            same.setdefault((t.name, t.kind, t.group), []).append(t)
    words = [t for t in T if t.kind in WORDS]
    for ts in same.values():
        for t in ts if len(ts) > 1 else ():
            left = [(t.box[0] - w.box[2], w.name) for w in words
                    if in_line(w, t) and w.box[2] <= t.box[0] + 0.01]
            above = [(t.box[1] - w.box[3], w.name) for w in words if w.box[3] <= t.box[1] + 0.005
                     and w.box[0] < t.box[2] and w.box[2] > t.box[0]]
            if left and min(left)[0] < 0.25:
                t.near = f"right of «{min(left)[1][:GROUP]}»"
            elif above and min(above)[0] < 0.2:
                t.near = f"under «{min(above)[1][:GROUP]}»"
        if len(ts) > 1 and ts[0].kind == "tab":  # two pages with the same title
            for i, t in enumerate(ts, 1):
                t.near = f"({i} of {len(ts)} with this name)"


def fields(T: list[Thing]) -> dict[str, str]:
    """What stands in the fields and menus of a form, also in those that aren't in view."""
    out = {}
    for t in T:
        if (t.kind in FIELDS or t.kind == "pop-up menu" and t.holds or t.slide) and (
                not t.own or t.cursor) and len(out) < MOST_FIELDS:
            out.setdefault(t.name + (f" in «{t.group}»" if t.group else "")
                           + (f" ({where(t)})" if t.far else ""), (
                t.holds or "empty") + (f", beside {t.beside}" if t.beside else ""))
    return out


def where(t: Thing) -> str:
    return {1: "further down", -1: "further up"}.get(t.far, "")


JOINS = {"of", "the", "and", "de", "la", "le", "du", "del", "&", "-", "–"}


def named(words: str) -> list[str]:
    """What a job calls by its name, such as a hotel, a course or a button: words in quotes, and those in a row that
    begin with a capital letter. Each look asks the page where these stand (mac_actions.window_nodes), so nobody has
    to scroll through a long list for them. Which of them is meant, if any, isn't said here."""
    quoted = r"[«“\"]([^«»“”\"]{3,90})[»”\"]|(?<!\w)'([^']{3,90})'(?!\w)"
    out = [(m[1] or m[2]).strip() for m in re.finditer(quoted, words)]
    row: list[str] = []
    for w in [*re.findall(r"[,;:!?()]|\.(?=\s|$)|[^\s,;:!?()]+?(?=[,;:!?()\s]|\.(?:\s|$)|$)", re.sub(quoted, " , ", words)), ","]:
        if re.match(r"[^\W_a-z]", w) or row and w.lower() in JOINS:
            row.append(w)
            continue
        while row and row[-1].lower() in JOINS:
            row.pop()
        if len(row) > 1:
            out.append(" ".join(row))
        row = []
    return list(dict.fromkeys(out))[:MOST_NAMED]


def beyond(T: list[Thing], job: str = "") -> list[Thing]:
    """What isn't in view and can be picked all the same: the hands scroll to it first. Of an open menu
    all of it, else there is room for so many: first what has a word in common with the job (one that
    few things have counts more), then what a form is made of, then links. Mere words only if they are
    short and have such a word: many pages draw their own boxes to tick, and tell only the words."""
    far = [t for t in T if t.far and not t.covered]
    if any(t.menu for t in far):
        return [t for t in far if t.kind not in WORDS]
    asked, has = _words(job), [_words(t.name) for t in far]
    held = Counter(w for words_ in has for w in words_ & asked)
    fits = {id(t): sum(1 / held[w] for w in words_ & asked) for t, words_ in zip(far, has)}
    return sorted((t for t in far if t.kind not in WORDS or fits[id(t)] and len(t.name) <= SHORT),
                  key=lambda t: (-fits[id(t)], t.kind in ("link", "item", "entry", "tab")))[:MOST_FAR]


def _words(s: str) -> set[str]:
    return set(re.findall(r"\w{4,}", s.lower()))


def address(nodes: list[Node]) -> str:
    """The address of the page in front."""
    return next((n.value for n in nodes if n.role == "AXWebArea" and n.value), "")


def title(nodes: list[Node]) -> str:
    """What the page in front calls itself. Its tab has the same name."""
    return next((_clean(n.name) for n in nodes if n.role == "AXWebArea" and n.value), "")


def loading(T: list[Thing]) -> bool:
    """The page is still loading: the browser's button stops it."""
    return any(t.kind == "button" and t.own and t.name.lower().startswith("stop") for t in T)


BRINGS_S = 4.0  # s


def loads(T: list[Thing], quiet: float) -> bool | str:
    """Whether the page is still loading, as the decision model is told it. An advert can keep the browser at it for ever:
    what has brought nothing to the page for a while (it was `quiet` for so long) is no part of it."""
    if not loading(T) or quiet < BRINGS_S:
        return loading(T)
    return f"only something in the background, such as an advert: nothing on the page has changed for {quiet:.0f} s"


def words(T: list[Thing], most: int) -> str:
    """A page or a document in its own words, for the language model to read: from the top, what is
    side by side in one row. At most so many letters."""
    rows: list[list[str]] = []
    last = None
    for t in T:
        if t.own:
            continue
        holds = t.text.strip() or t.holds
        name = (t.full or t.name) + (f": {holds}" if holds else "") + (
            f" ({t.state})" if t.state else "")
        if last is not None and in_line(last, t):
            if name not in rows[-1]:
                rows[-1].append(name)
        else:
            rows.append([name])
        last = t
    out, size = [], 0
    for r in rows:
        row = " | ".join(r)
        if size + len(row) > most:  # (one long text: as much of it as fits)
            out += [row[:most - size]] * (most - size > most // 10)
            out.append(f"... and {len(rows) - len(out)} more rows further down")
            break
        size += len(row) + 1
        out.append(row)
    return "\n".join(out)


def tabs(T: list[Thing]) -> list[str]:
    """The names of the browser's tabs, from the left."""
    return [t.name + (" (in front)" if t.state else "") for t in T
            if t.kind == "tab" and t.own]


def state(T: list[Thing]) -> frozenset:
    """What makes a screen this one: the things in view, what they hold, and where the cursor is, but for
    what changes by itself. Of the browser's own row only the address and the tab in front count: a tab
    behind can change its title by itself, and a button shows on it while the pointer is there."""
    return frozenset((t.key, t.holds, t.state, t.cursor) for t in T if not t.restless
                     and (not t.own or t.state == "in front" or t.kind in FIELDS))


def stands(T: list[Thing]) -> frozenset:
    """What is set on a screen: what the fields hold, and what is chosen or on. To scroll, or to turn the pages
    of a calendar, changes the view and nothing of this."""
    return frozenset((t.key, t.holds, t.state) for t in T if (t.holds or t.state) and not t.restless and not t.far)


def alike(was: Shot, now: Shot, beyond: bool = False) -> tuple[list[Thing], list[Thing]]:
    """The things of two looks that can be compared. What one of them knows by its name and the other by the
    words of a picture isn't different for that. Where both read a picture, all the words there count."""
    def inside(t: Thing, shot: Shot) -> bool:
        x, y = (t.box[0] + t.box[2]) / 2, (t.box[1] + t.box[3]) / 2
        return any(l <= x <= r and a <= y <= b for l, a, r, b in shot.drawn)
    row = all(any(t.own for t in s.things) for s in (was, now))

    def those(s: Shot) -> list[Thing]:
        T = s.things if not was.drawn and not now.drawn else [
            t for t in s.things if (row if t.own else not inside(t, was) and not inside(t, now))] + [
            t for t in s.letters if inside(t, was) and inside(t, now)]
        return [*T, *s.beyond] if beyond else list(T)
    return those(was), those(now)


def same(a: list[Thing], b: list[Thing]) -> bool:
    """The very same screen."""
    return state(a) == state(b)


NOTHING = "nothing changed on the screen"
YET = "nothing else has changed yet"  # words were typed, and the list they bring isn't there
COMING = "the page's address has changed, and nothing else yet"


def came(before: list[Thing], after: list[Thing], was: str = "", now: str = "",
         typed: str = "", pages: tuple[str, str] = ("", "")) -> str:
    """What a step changed. was, now: the title of the page before and after it. typed: the words it
    typed, which often bring a list. pages: the address before and after it."""
    before, after = ([t for t in T if not t.restless] for T in (before, after))
    bits = [f"another page came: «{now}»"] if was != now else []
    into = next((t for t in before if t.cursor), None)
    if typed and into and not bits and not any(
            t.key == into.key or typed[:20] in (t.text or t.holds or t.name) for t in after):
        bits.append(f"«{into.name}» is gone, and no field holds these words")  # a page still building
    held, holds = fields(before), fields(after)
    bits += [f"{k}: {v} now"
             for k, v in holds.items() if held.get(k, v) != v][:4]
    only = bits[:] if typed and was == now else None
    old = {t.key[:3] for t in before}
    menu, was_menu = ([t for t in T if t.menu] for T in (after, before))
    if menu and not was_menu:
        bits.append(f"a menu with {len(menu)} entries is open now")
    elif was_menu and not menu:
        bits.append("the menu is closed")
    new = [t for t in after if t.key[:3] not in old and not t.own
           and not (was_menu or menu)]
    states = {t.key: t.state for t in before}
    bits += [f"«{t.name}» is {t.state} now" for t in after
             if t.state and states.get(t.key, t.state) != t.state][:4]
    if new and not bits[:1] == [f"another page came: «{now}»"]:
        by: dict[str, list[str]] = {}
        for t in new:
            by.setdefault(t.group, []).append(t.name)
        for group, names in list(by.items())[:2]:
            more = f" and {len(names) - NEW} more" if len(names) > NEW else ""
            bits.append((f"new in «{group}»: " if group else "new: ") + "; ".join(names[:NEW]) + more)
    gone = {t.group for t in before if t.group} - {t.group for t in after}
    if gone and not new:
        bits.append("gone: " + ", ".join(f"«{g}»" for g in sorted(gone)[:3]))
    if not bits and len({frozenset(t.key for t in T if not t.far and not t.own)
                         for T in (before, after)}) > 1:
        bits.append("another part of it is in view now")
    at = next((t for t in after if t.cursor), None)
    if not bits and at and not any(t.cursor and t.key == at.key for t in before):
        bits = [f"the cursor is in «{at.name}» now", YET]
    elif bits and bits == only:
        bits.append(YET)
    return "; ".join(bits) or (COMING if all(pages) and pages[0] != pages[1] else NOTHING)
