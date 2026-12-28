"""Windows that tell macOS nothing, as their app draws them itself (drawn.py), and drawing in them (atomizer.py), on made-up
pictures: what stands in a box and by which name, what a menu brought, where a view ends, and where the points of a drawing go.
No screen, no app, no network; the words are read from the made-up picture, not by macOS.

    python tests/check_drawn.py
"""
import os
import sys
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agent  # noqa: E402
import atomizer  # noqa: E402
import book  # noqa: E402
import drawn  # noqa: E402
from check_goals import has, same, wrong  # noqa: E402
from eyes import Thing  # noqa: E402
from mac_actions import TextLine  # noqa: E402

BACK, BOX, LIT, INK, MENU, EDGE = 60, 90, 120, 230, 25, 28
HIGH, WIDE, SPACE = 20, 11, 5  # pixels: the letters of this window, and what is between two words
drawn.pixels = lambda img: img
drawn.cut_out = lambda img, part, closer=1: (img, part)


class Window:
    """A picture, and which words stand in it. A word that something was laid over isn't read anymore."""

    def __init__(self, w: int = 1600, h: int = 960):
        self.px, self.words = np.full((h, w, 4), BACK, np.uint8), []

    def copy(self) -> "Window":
        new = Window.__new__(Window)
        new.px, new.words = self.px.copy(), list(self.words)
        return new

    def box(self, l: int, t: int, r: int, b: int, colour: int = BOX) -> None:
        self.px[t:b, l:r, :3] = colour

    def word(self, text: str, l: int, t: int) -> int:
        """Writes it there, and says where it ends."""
        x, each = l, []
        for word in text.split(" "):
            each.append((word, x, x + len(word) * WIDE))
            for c in word:
                if c == "+":
                    self.px[t + 9:t + 11, x - 2:x + 12, :3] = self.px[t + 3:t + 17, x + 4:x + 6, :3] = INK
                else:
                    self.px[t + 3:t + HIGH - 3, x + 1:x + 9, :3] = INK
                x += WIDE
            x += SPACE
        self.words.append((text, (l, t, x - SPACE, t + HIGH), each))
        return x - SPACE

    def read(self, cut: tuple) -> list[TextLine]:
        """What macOS would read in this part of the picture: each row of words is a line."""
        _, (l, t, r, b) = cut
        out = []
        for text, (x0, y0, x1, y1), each in self.words:
            if l <= x0 and x1 <= r and t <= y0 and y1 <= b and self.px[y0 + 3:y1 - 3, x0:x1, 0].max(initial=0) == INK:
                out.append(TextLine(text, (x0 - l) / (r - l), (y0 - t) / (b - t), (x1 - l) / (r - l), (y1 - t) / (b - t), words=[
                    (word, (a - l) / (r - l), (z - l) / (r - l)) for word, a, z in each]))
        return out


def look(reader: drawn.Reader, window: Window) -> dict:
    reader.text_of = window.read
    return {(t.name, round(t.box[0] * window.px.shape[1])): t for t in reader.read(window.px)}


def named(things: dict, name: str) -> list:
    return [t for (n, _), t in things.items() if n == name]


def a_form() -> Window:
    """A row of menus, a small form in a panel, and a button with only a sign on it."""
    w = Window()
    for text, x in (("File", 40), ("View", 140), ("Select", 240), ("Object", 360)):
        w.word(text, x, 40)
    w.word("Location X", 1100, 300)
    for n, (name, holds) in enumerate((("", "0 m"), ("Y", "2 m"), ("Z", "3 m"))):
        y = 296 + 40 * n
        w.box(1230, y, 1400, y + 28)
        w.word(holds, 1290, y + 4)
        if name:
            w.word(name, 1199, y + 4)
    w.box(1450, 296, 1486, 324)
    w.word("+", 1463, 300)
    w.box(1100, 500, 1300, 530)
    w.word("+", 1110, 505)
    w.word("New", 1180, 505)
    return w


def fields_by_their_names() -> None:
    things = look(drawn.Reader(None), a_form())
    same("a box is called what stands beside it, a single letter what stands above it", {
        n: t.holds for (n, _), t in things.items() if t.kind == "text field"}, {"Location X": "0 m", "Location Y": "2 m", "Location Z": "3 m"})
    same("a box with only a plus in it is a button, and in front of a word it is a little picture", [
        (n, t.kind) for (n, _), t in things.items() if n in ("+", "New")], [("+", "button"), ("New", "button")])
    same("a row of menus is no form", [t.kind for n in ("File", "View", "Select", "Object") for t in named(things, n)], ["text"] * 4)
    lit = a_form()
    lit.box(130, 30, 194, 70, LIT)
    lit.word("View", 140, 40)
    things = look(drawn.Reader(None), lit)
    same("nor the one that is lit up under the pointer", [(t.kind, t.holds) for t in named(things, "View")], [("button", "")])


def what_a_menu_brought() -> None:
    reader, plain = drawn.Reader(None), a_form()
    look(reader, plain)
    reader.step()
    menu = plain.copy()
    menu.box(130, 30, 194, 70, LIT)
    menu.word("View", 140, 40)
    menu.box(130, 72, 420, 420, MENU)
    for n, text in enumerate(("Toolbar", "Sidebar", "Frame Selected", "Frame All", "Area")):
        menu.word(text, 160, 90 + 40 * n)
    things = look(reader, menu)
    same("what came with the last step is an entry of a list", [n for (n, _), t in things.items() if t.kind == "entry"], [
        "Toolbar", "Sidebar", "Frame Selected", "Frame All", "Area"])
    reader.step()
    things = look(reader, plain)
    same("once it is closed, all is as before", ([n for (n, _), t in things.items() if t.kind == "entry"], len(named(things, "View"))), ([], 1))
    same("a drawing changes the picture without a word", (reader.changed(reader.looks[0], reader.looks[0]), reader.changed(
        reader.looks[1], reader.looks[0])), (False, True))
    hint = plain.copy()
    hint.box(600, 500, 900, 560, MENU)
    hint.word("Shows a list", 620, 520)
    reader.step()
    same("a hint beside the pointer is no list", [t.kind for t in named(look(reader, hint), "Shows a list")], ["text"])


def the_cursor() -> None:
    typing = a_form()
    typing.box(1230, 296, 1400, 324, 40)
    typing.word("7", 1290, 300)
    typing.px[298:322, 1302:1304, :3] = INK
    reader = drawn.Reader(None)
    look(reader, a_form())
    things = look(reader, typing)
    same("the field with the cursor", [n for (n, _), t in things.items() if t.cursor], ["Location X"])
    same("it is told by the place, too", (reader.cursor_at((1230 / 1600, 296 / 960, 1400 / 1600, 324 / 960)), reader.cursor_at(
        (1230 / 1600, 336 / 960, 1400 / 1600, 364 / 960))), (True, False))


def views() -> Window:
    """Four views with their names in the corner, a grid in each, and a long thing that is drawn in the first."""
    w = Window()
    for x in range(20, 1200, 46):
        w.px[60:900, x, :3] = 77
    for y in range(80, 900, 46):
        w.px[y, 4:1200, :3] = 77
    w.px[60:900, 300, :3] = (50, 130, 50)  # an axis
    for l, t, r, b in ((0, 0, 1600, 60), (0, 900, 1600, 960), (0, 0, 4, 960), (1200, 0, 1600, 960)):
        w.box(l, t, r, b, EDGE)
    w.box(600, 60, 602, 900, EDGE)
    w.box(4, 478, 1200, 480, EDGE)
    w.box(280, 90, 330, 450, 200)  # its edges are long, but don't go from end to end
    w.box(278, 90, 280, 450, 10)
    w.box(330, 90, 332, 450, 10)
    w.box(4, 60, 1200, 90, 50)  # a row of menus lies over the upper end of the lines, and tools over the left one
    w.box(4, 90, 44, 700, 70)
    for text, l, t in (("Top", 60, 110), ("User Perspective", 640, 110), ("Front", 60, 520), ("Right", 640, 520)):
        w.word(text, l, t)
    return w


def where_a_view_ends() -> None:
    reader = drawn.Reader(None)
    things = look(reader, views())
    same("a view ends where a line goes from end to end, not at the grid, an axis or what is drawn in it", {
        n: tuple(round(x * k) for x, k in zip(reader.canvas(named(things, n)[0].box), (1600, 960) * 2)) for n in ("Top", "Right", "User Perspective")},
         {"Top": (3, 59, 600, 478), "Right": (601, 479, 1200, 900), "User Perspective": (601, 59, 1200, 478)})


def at_a_drawing(move: str) -> list:
    """The dots that a move of a recipe makes in the four views, in pixels, and how."""
    reader, did = drawn.Reader(None), []
    T = [t for t in look(reader, views()).values()]
    shot = SimpleNamespace(things=T, beyond=[], bounds=(0, 0, 1600, 960))
    brain = SimpleNamespace(reader=reader, do_step=lambda act, key: act(), mac=SimpleNamespace(
        dots=lambda shot, at, button, held: did.append(([(round(x * 1600), round(y * 960)) for x, y in at], button, held))))
    a = atomizer.Atomizer.__new__(atomizer.Atomizer)
    a.brain, a.eye = brain, True
    a.await_ = lambda run, what, shot: (shot, atomizer.find(what, shot.things)[0])
    try:
        a.draw(None, move, shot)
    except atomizer.Surprise as e:
        return [str(e)]
    return did[0]


def points_of_a_drawing() -> None:
    same("so much of the measure is as wide as the view, its middle in the middle", at_a_drawing(
        "50 35, 100 35, 50 0 in «Right» (149.5 wide) with ctrl+right click"), ([(900, 690), (1101, 690), (900, 830)], "right", "ctrl"))
    same("from above it is how far back, and how far out from the middle", at_a_drawing(
        "50 0, 50 40, 20 0 from above in «Top» (149 wide)"), ([(302, 268), (462, 268), (302, 389)], "left", ""))
    has("nothing is drawn beyond the view", str(at_a_drawing("50 35, 200 35 in «Right» (100 wide)")), "beyond")
    has("nor what are no points", str(at_a_drawing("50, 35 in «Right»")), "no points")


def which_windows_are_read_so() -> None:
    brain, at = agent.Brain.__new__(agent.Brain), (0.0, 0.03, 1.0, 1.0)
    title, text = Thing("Untitled", "text", "", (0.45, 0.035, 0.55, 0.055)), Thing("text area", "text field", "", (0.0, 0.0593, 1.0, 1.0))
    brain.mac = SimpleNamespace(window_box=lambda pid: at)
    same("a window that tells only its title is read from its picture", brain.silent([title], 1), at)
    same("a plain text isn't: it begins right under the title", brain.silent([title, text], 1), None)
    brain.mac.window_box = lambda pid: None
    same("nor what stands behind an app whose window is still to come", brain.silent([], 1), None)
    page = [Thing("Hotels", "tab", "", (0.1, 0.02, 0.2, 0.04), own=True), Thing("Rome, Italy", "text", "", (0.1, 0.4, 0.2, 0.42), drawn=True)]
    same("on a page too busy to tell its names, the words read from it do as an entry", [
        t.name for t in atomizer.find("«Rome, *» (entry)", page)], ["Rome, Italy"])
    same("also when the browser itself didn't answer in time", [t.name for t in atomizer.find("«Rome, *» (entry)", page[1:])], ["Rome, Italy"])


def two_pictures_are_kept() -> None:
    reader = drawn.Reader(None)
    for n in range(5):
        w = a_form()
        w.word(f"Look {n}", 700, 700)
        look(reader, w)
        if n == 1:
            reader.step()
    same("of five looks only the pictures of the newest and of the one before the step", [x.pixels is not None for x in reader.looks], [
        True, False, False, True, False])


def names_read_wrong() -> None:
    T = [Thing(n, "entry", "", (0.1, 0.1, 0.2, 0.12), drawn=True) for n in (
        "Erame Selected", "Frame All", "Light", "Location Y", "83 Mirror", "ToggleQuad View", "The Mirror")]
    same("a letter, a space or the little picture in front was read wrong", [[t.name for t in atomizer.seen([n], "", "entry", T)] for n in (
        "frame selected", "frame all", "mirror", "toggle quad view")], [["Erame Selected"], ["Frame All"], ["83 Mirror"], ["ToggleQuad View"]])
    same("a name that is a letter away from another one is another one", [atomizer.seen([n], "", "entry", T) for n in ("right", "location x")], [[], []])


def what_an_option_needs() -> None:
    r = book.Recipe("x", options={n: book.Option(n, ["press a"], needs=needs) for n, needs in (
        ("first", "«Right»"), ("not", "no «Right»"), ("then", "first, «Right»"), ("asked", "right"))})
    run = atomizer.Running(book.Call(r, {}))
    here = SimpleNamespace(things=[Thing("Right", "text", "", (0, 0, 1, 1), drawn=True)])

    def ready() -> list[str]:
        return [n for n, o in r.options.items() if atomizer.Atomizer.ready(run, o, here, True)]
    same("something is there, isn't there, or was done before", ready(), ["first", "asked"])
    run.done["first"] = {}
    same("once that was done", ready(), ["first", "then", "asked"])


def measures() -> None:
    r = book.Recipe("x", words={"up": {"times": 0.15, "plus": -5.25}, "deep": {"times": 0.15}, "by": {"price": "Lowest price"}})
    call = book.Call(r, {"up": "10.5", "deep": "3", "by": "Price"})
    same("a detail in the measure of the app, or as it calls it", call.move("press g z {up} return e {deep} «{by}»"), "press g z -3.675 return e 0.45 «Lowest price»")


if __name__ == "__main__":
    for check in (fields_by_their_names, what_a_menu_brought, the_cursor, where_a_view_ends, points_of_a_drawing, which_windows_are_read_so,
                  two_pictures_are_kept, names_read_wrong, what_an_option_needs, measures):
        check()
    print("\n".join(wrong) or "Drawn windows: read by the eye, and drawn in point by point.")
    sys.exit(bool(wrong))
