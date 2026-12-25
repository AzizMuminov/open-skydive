"""What eyes.py makes of the elements that macOS tells of a window. The places and values are those of
real pages, as Safari told them. No network, no screen.

    .venv/bin/python tests/check_eyes.py
"""
import os
import sys
import types
from dataclasses import replace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import agent  # noqa: E402
import eyes  # noqa: E402
from mac_actions import Node  # noqa: E402


def node(depth: int, role: str, name: str = "", value: str = "", box=None, **more) -> Node:
    return Node(depth, role, "", name, value, box, **more)


def page(*nodes: Node) -> list[Node]:
    return [node(0, "AXWebArea", "", "https://example.com", (0.0, 0.13, 1.0, 1.0)), *nodes]


def close(what: str, got, want, by: float = 0.002) -> None:
    assert len(got) == len(want) and all(abs(a - b) <= by for a, b in zip(got, want)), \
        f"{what}: {got}, not {want}"


# one handle on its track, a native one
ONE = page(node(1, "AXHeading", "Volume", "", (.17, .26, .3, .3)),
           node(1, "AXGroup", box=(.1728, .2584, .7456, .4017)),
           node(2, "AXSlider", "", "25.0", (.181, .3619, .5946, .4017), span=(0.0, 100.0)),
           node(3, "AXValueIndicator", "", "25.0", (.281, .3713, .2952, .3923)))
# two on one track, which the page tells as two dots at its left end
DOTS = page(node(1, "AXHeading", "Your budget (per night)", "", (.137, .6, .25, .62)),
            node(1, "AXStaticText", "", "$10 – $300+", (.137, .624, .194, .642)),
            node(1, "AXGroup", box=(.1442, .7479, .2884, .7814)),
            node(2, "AXSlider", "Min.", "10.0", (.1442, .7636, .1456, .7657), span=(10.0, 290.0)),
            node(3, "AXValueIndicator", "", "10.0", (.1442, .7563, .1605, .7741)),
            node(2, "AXSlider", "Max.", "300.0", (.1442, .7636, .1456, .7657), span=(20.0, 300.0)),
            node(3, "AXValueIndicator", "", "300.0", (.1442, .7563, .1605, .7741)))
# two that are told by their handles and count in steps of their own; the prices stand under them
HANDLES = page(node(1, "AXGroup", box=(.497, .47, 1.0, .639)),
               node(2, "AXSlider", "Minimum price", "0.0", (.499, .471, .515, .496), span=(0.0, 30.0)),
               node(2, "AXSlider", "Maximum price", "30.0", (.7, .471, .716, .496), span=(0.0, 30.0)),
               node(2, "AXStaticText", "", "$38", (.497, .508, .514, .527)),
               node(2, "AXStaticText", "", "$430+", (.698, .508, .72, .527)))


def sliders() -> None:
    """Where the handles are, what is told of them, and where they can go."""
    by = {t.name: t for nodes in (ONE, DOTS, HANDLES) for t in eyes.things(nodes) if t.slide}
    assert list(by) == ["Volume", "Min.", "Max.", "Minimum price", "Maximum price"], list(by)
    close("one handle", by["Volume"].slide, (.2880, .3818, 25, 0, 100, .3994, .2880))
    close("a dot, at the lowest", by["Min."].slide, (.1523, .7647, 10, 10, 300, .1279, .1523))
    close("a dot, at the highest", by["Max."].slide, (.2802, .7647, 300, 10, 300, .1279, .2802))
    close("a handle of its own", by["Maximum price"].slide, (.708, .4835, 30, 0, 30, .201, .708))
    assert by["Max."].group == "Your budget (per night)", by["Max."].group
    assert by["Maximum price"].holds == "$430+ (30, from 0 to 30)", by["Maximum price"].holds

    T = eyes.things(DOTS)
    ways = eyes.slides(T, "Narrow the hotels down to at most 150 dollars a night")
    t, x, would = ways["Max. in «Your budget (per night)»: to 150"]
    close("to a number", (x,), (.2141,))
    assert t.name == "Max." and would == "from 300 to about 150", would
    assert "Max. in «Your budget (per night)»: a little higher" not in ways, "it is at its end"
    ways = eyes.slides(eyes.things(HANDLES), "Narrow the hotels down to at most 150 dollars a night")
    assert not any(k.endswith("to 150") for k in ways), "it doesn't count in dollars"
    assert ways["Maximum price: a little lower"][2] == "from 30 to about 29", "at least one step"
    assert eyes.came(T, eyes.things([*DOTS[:-2], node(2, "AXSlider", "Max.", "150.0", DOTS[-2].box, span=(
        20.0, 300.0)), DOTS[-1]])).startswith("Max. in «Your budget (per night)»: 150, from 10 to 300 now")


def moves() -> None:
    """Told wrongly, a slider still gets where it should within three moves: the first ones say which place
    stands for which value. Some go by where the pointer is, others by how far it went."""
    told = eyes.Thing("Highest price", "slider", "", (0, 0, 0, 0))
    for beside, real, by_pointer in ((-.019, .121, True), (.03, .3, True), (0, .15, False), (.02, .4, False)):
        brain, value = types.SimpleNamespace(let_go={}), 250.0

        def look() -> types.SimpleNamespace:  # the handle is told `beside` where it is, the track as 0.2
            x = .3 + value / 400 * real + beside
            t = replace(told, slide=(x, .5, round(value), 0, 400, .2, x))
            if brain.let_go.get(t.key):
                t.slide = eyes.by_moves(t.slide, brain.let_go[t.key])
            return types.SimpleNamespace(things=[t])
        for n in range(1, 4):
            shot = look()
            was, x, _ = eyes.slides(shot.things, "at most 150 dollars")["Highest price: to 150"]
            value = min(400, max(0, (x - .3) / real * 400 if by_pointer else
                                 value + (x - was.slide[0]) / real * 400))
            now = look()
            agent.Brain.measure(brain, now, was, (was.slide[:2], (x, .5)))
            if round(value) == 150:
                break
        assert abs(value - 150) < 1, f"{beside}, {real}, {by_pointer}: {value:.0f} after {n} moves"


def further() -> None:
    """Of what is further down there is room for a part: what has a word in common with the job comes first,
    and a box to tick that a page draws itself (told as mere words) comes only so."""
    def far(kind: str, name: str, y: float) -> eyes.Thing:
        return eyes.Thing(name, kind, "", (.1, y, .3, y + .03), far=1)
    T = [far("link", f"Course {n} for beginners", 1 + n / 10) for n in range(60)]
    T += [far("button", "Add to list", 7), far("text", "Spanish (44)", 7.1), far("text", "Swedish", 7.2)]
    job = "Narrow the list down to courses for beginners in Spanish"
    names = [t.name for t in eyes.beyond(T, job)]
    assert names[:2] == ["Add to list", "Spanish (44)"] and "Swedish" not in names, names
    assert len(names) == eyes.MOST_FAR, len(names)
    assert [t.name for t in eyes.beyond(T)][0] == "Add to list", "what is there to be clicked, before links"
    shot = agent.mac_actions.Shot(None, "", 0, 0, (0, 0, 1440, 900), beyond=T, job=job, cut=120)
    there = agent.targets(shot)
    assert there["Spanish (44) (words, further down)"].far is T[61], list(there)[:3]
    assert agent.main_text(shot) == [], "words that aren't in view are no text on the screen"


def lost() -> None:
    """A page that is still building throws the field away while words are typed into it."""
    field = node(1, "AXTextField", "Search courses", "", (.2, .15, .4, .19), cursor=True)
    link, words = node(1, "AXLink", "Trending", "", (.1, .5, .2, .55)), "Spanish for beginners"
    before, gone = eyes.things(page(field, link)), eyes.things(page(link))
    assert "no field holds these words" in eyes.came(before, gone, typed=words)
    held = eyes.things(page(replace(field, value=words), link))
    assert "no field holds these words" not in eyes.came(before, held, typed=words)


def twins() -> None:
    """A page can tell one field twice, as a box without a name and as what is typed into."""
    T = eyes.things(page(node(1, "AXTextField", "", "", (.31, .15, .5, .21)),
                         node(1, "AXTextField", "Near", "Austin, TX", (.311, .151, .499, .209)),
                         node(1, "AXTextField", "", "", (.6, .15, .8, .21))))
    assert [t.name for t in T if t.kind == "text field"] == ["Near", eyes.NAMELESS], T


def named() -> None:
    for job, want in (
            ("Open the page of the first hotel in the list, Rodeway Inn Chicago North Shore - Lincolnwood",
             ["Rodeway Inn Chicago North Shore - Lincolnwood"]),
            ("Open the course «Spanish for beginners» on Coursera", ["Spanish for beginners"]),
            ("open its prices, the tab 'Info & prices', for two adults", ["Info & prices"]),
            ("Fill in the form: Maria Lopez, the evening course", ["Maria Lopez"]),
            ("find the opening hours on the page", [])):
        assert eyes.named(job) == want, (job, eyes.named(job))


def sheets() -> None:
    """A survey over a dimmed page: only that can be clicked. A small window in a corner leaves the page alone."""
    def page(*boxes) -> list:
        out = [Node(0, "AXWebArea", "", "", "https://a.example", (0., .13, 1., 1.)), Node(1, "AXGroup", "", "", "", (0., .13, 1., 1.))]
        out += [Node(2, "AXLink", "", f"Hotel {i}", "", (.1, .2 + .07 * i, .5, .24 + .07 * i)) for i in range(10)]
        return out + [Node(1, "AXGroup", "", "", "", (0., .13, 1., 1.)), Node(2, "AXGroup", "", "", "", boxes[0]),
                      *(Node(3, "AXButton", "", name, "", box) for name, box in zip(("Provide Feedback", "No Thanks"), boxes[1:]))]
    T = eyes.things(page((.37, .45, .63, .68), (.42, .56, .58, .61), (.42, .62, .58, .66)))
    assert eyes.over_page(T) == "Provide Feedback (button); No Thanks (button)", eyes.over_page(T)
    assert [t.name for t in T if not t.covered] == ["Provide Feedback", "No Thanks"]
    T = eyes.things(page((.7, .8, .98, .98), (.72, .9, .8, .95), (.85, .9, .95, .95)))
    assert not eyes.over_page(T) and not any(t.covered for t in T)


def background() -> None:
    """What the browser loads, but brings nothing any more, is no part of the page."""
    page = [eyes.Thing("Stop loading this page", "button", "", (0.7, 0.05, 0.72, 0.07), own=True), eyes.Thing("$146", "text", "", (0.3, 0.3, 0.4, 0.33))]
    assert eyes.loads(page, 1.0) is True
    assert eyes.loads(page[1:], 6.0) is False
    assert "in the background" in eyes.loads(page, 6.0)


def main() -> int:
    named()
    sheets()
    sliders()
    moves()
    twins()
    further()
    lost()
    background()
    print("Eyes: sliders by their handles, each field once, what is further down by what the job says.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
