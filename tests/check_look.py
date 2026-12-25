"""A look at a window (mac_actions.window_nodes), on a made-up window whose answers are made up here: what
is read, what isn't known when something doesn't answer, and the second way to read a page. No screen.

    python tests/check_look.py
"""
import os
import sys
import time
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mac_actions as mac  # noqa: E402

wrong = []


class El:
    """A part of the window. slow: so many seconds until it says what is in it; gone: how many times it
    isn't there any more when it is asked."""

    def __init__(self, role, name="", box=(0, 0, 1, 1), kids=(), value=None, slow=0.0, gone=0):
        self.role, self.name, self.box, self.kids = role, name, box, list(kids)
        self.value, self.slow, self.gone, self.asked, self.secs = value, slow, gone, 0, 0.25
        self.up = None
        for k in self.kids:
            k.up = self


def rows(n, top, step=0.04, role="AXButton"):
    return [El(role, f"b{i}", (.1, top + i * step, .3, top + i * step + .03)) for i in range(n)]


def window(*in_page):
    page = El("AXWebArea", "page", (0, .13, 1, 1), in_page, "https://example.com/list?a=1")
    tabs = [El("AXRadioButton", "One", (0, .1, .2, .13)), El("AXRadioButton", "Two", (.2, .1, .4, .13))]
    return El("AXWindow", "w", (0, 0, 1, 1), [El("AXGroup", "", (0, .13, 1, 1), [page]), El("AXToolbar", "bar", (
        0, 0, 1, .1), rows(3, .01, .03)), El("AXGroup", "tab bar", (0, .1, 1, .13), tabs)])


class AX:
    """macOS, as far as a look asks it."""
    win = None
    AXUIElementCreateApplication = staticmethod(lambda pid: None)

    @staticmethod
    def AXUIElementSetMessagingTimeout(el, secs):
        if el:
            el.secs = secs or 0.25

    @classmethod
    def AXUIElementCopyMultipleAttributeValues(cls, el, names, how, out):
        el.asked += 1
        if el.gone:
            el.gone -= 1
            return mac.GONE, None
        if names == ["AXURL"]:
            return 0, [el.value]
        if el.slow and "AXChildren" in names:
            time.sleep(min(el.slow, el.secs))
            if el.slow > el.secs:
                return mac.BUSY, None
        return 0, [el.role, "", el.name, "", "", "", "" if el.role == "AXWebArea" else el.value, el.box, el.box,
                   el.kids if "AXChildren" in names else el.up]


    @staticmethod
    def AXUIElementCopyParameterizedAttributeValue(area, what, asked, out):
        """The things of a page that have these words."""
        found, row = [], list(area.kids)
        while row:
            el = row.pop(0)
            row[:0] = el.kids
            if asked["AXSearchText"].lower() in el.name.lower():
                found.append(el)
        return 0, found[:asked["AXResultsLimit"]]


def look(win, **k):
    AX.win = win
    t = time.time()
    out = mac.window_nodes(1, **k)
    return out, [n.name or n.value for n in out], time.time() - t


def same(what, got, want):
    if got != want:
        wrong.append(f"{what}: {got!r}, not {want!r}")


def main() -> int:
    mac.AX, mac._ok = AX, lambda v: v
    mac._get = lambda el, key: AX.win if key == "AXFocusedWindow" else None
    mac._wake = lambda *a: None
    mac._place = mac._frame = lambda pos, size, *a: pos

    out, names, _ = look(window(*rows(4, .2), *rows(40, .5)))
    same("in view, in order, with the browser's own", (names[:1] + names[2:4], names[-3:], out.unknown),
         (["w", "page", "b0"], ["tab bar", "One", "Two"], ()))
    same("only what is in view", len(names), 27)
    out, names, _ = look(window(*rows(40, .5)), beyond=True)
    same("and further down", (len([n for n in out if n.far]), out.unknown), (27, ()))

    # one thing in the page takes long to say what is in it, every time
    offers = El("AXGroup", "", (0, .5, 1, .8), [El("AXLink", "From $147, Frontier", (.1, .6, .9, .7))], slow=30)
    win = window(*rows(2, .2), offers, El("AXButton", "Next page", (.1, .9, .3, .93)))
    out, names, took = look(win, budget=4.0)
    same("a page at work on an answer isn't waited for: what is on it isn't known by name",
         (names[3:5], "Next page" in names, "Two" in names, out.unknown, took < 1), (
             ["b0", "b1"], False, True, ((0, .13, 1, 1),), True))
    offers.asked, offers.secs = 0, 0.25
    out, names, took = look(win, budget=4.0)
    same("the next time it isn't asked that again, and the rest is known", ("Next page" in names, out.unknown, took < .1),
         (True, ((0, .5, 1, .8),), True))
    mac.SLOW.clear()

    # a page that is still loading can be slow once: that isn't held against it
    win = window(offers)
    win.kids[1].kids.append(El("AXButton", "Stop loading this page", (.6, .01, .7, .04)))
    look(win, budget=4.0)
    same("busy while it loads: asked again the next time", mac.SLOW, {})

    # what the job calls by its name is found on a page of any length, also if the page says it a little differently
    far = El("AXLink", "Rodeway Inn Chicago, a hotel", (.1, 400, .3, 400.03))
    long = window(*rows(2000, .2), far)
    out, names, took = look(long, beyond=True)
    same("a long page is told in part", far.name in names, False)
    out, names, took = look(long, beyond=True, named=["Rodeway Inn Chicago North Shore", "Nowhere Inn Boston"])
    same("but it says where a name stands", ([(n.name, n.far) for n in out if n.el is far], took < 1), ([(far.name, 1)], True))

    # a calendar that cuts off the months beside it: they are in the page, but nobody sees them
    def week(day, left):
        return El("AXRow", "", (left, .5, left + .2, .55), [El("AXCell", "", (left, .5, left + .1, .55), [
            El("AXButton", day, (left, .5, left + .1, .55))])])
    out, names, _ = look(window(El("AXTable", "", (.3, .4, .7, .9), [week("January 1", .35), week("February 5", .75)])))
    same("what a table cuts off isn't on the screen", ("January 1" in names, "February 5" in names), (True, False))

    # a part of the window itself
    win = window(*rows(2, .2))
    win.kids[1].slow = 9
    out, names, took = look(win)
    same("a slow part of the window: the others are read", (out.unknown, "b1" in names, "Two" in names, took < 1),
         (((0.0, 0.0, 1.0, 1.0),), True, True, True))
    corner = El("AXGroup", "", (0, .7, .3, .9), [El("AXGroup", "", (0, .8, .3, .9), slow=9)])
    out, names, took = look(win := El("AXWindow", "w", (0, 0, 1, 1), [corner, El("AXButton", "Two", (.5, .1, .6, .2))]))
    same("only where it is isn't known", (out.unknown, "Two" in names), (((0, .7, .3, .9),), True))
    out, names, _ = look(window(*rows(2, .2), El("AXButton", "came and went", (.1, .6, .3, .63), gone=1)), budget=1)
    same("what goes away meanwhile: it looks again", ("came and went" in names, out.unknown), (True, ()))
    print("\n".join(wrong) or "Looks: all that is in view by its name, nobody is waited for, and it says what "
                              "it doesn't know.")
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
