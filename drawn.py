"""What is in a window whose app draws all of it by itself and tells macOS nothing, such as Blender, many games and
CAD programs: read from its picture, as a person reads it.

    words      each with its place. The first look reads the whole window, in parts: single letters get lost in
               a big picture. After that only what has changed is read, and nothing twice that was there before
    fields     words in a box of their own, with a name beside it, in front of them or above it. A name of one
               letter goes on from the one above it: under "Location X", "Y" is "Location Y"
    cursor     a field in which text is marked, or in which a line stands that is as high as the field
    entries    words that came over the window with the last step: a menu or a list that has opened

Reader.read() gives them as the same Things that eyes.py makes of what an app tells, so whatever goes by names
goes by these, too: recipes, small steps, what a step has changed. It knows no app, and it only tells what is
there. What to do with it is the decision model's pick (agent.Brain).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

import numpy as np
import Quartz

import eyes
from eyes import Thing

SQUARE = 16          # pixels: what has changed is told by squares of this size, as a JPEG is made of
KEPT = 8             # looks that are remembered: a menu that closes shows what was there before it
PART = (1200, 1000)  # pixels: a bigger picture is read in parts,
CUT = 240            # each with so much of the next one, as words lie across,
LEAST, ROOM = (260, 130), 12  # and a smaller one with some of what is around it
SAME = 14            # two colours are the same up to this (of 255): a JPEG isn't exact
OTHER = 40           # and writing differs from what is behind it by more
APART = 0.55         # a gap wider than this part of the height of the words is more than a space
TALL, WIDE = 2.7, 0.4  # a field is at most so many times as high as its words, and so wide (of the window)
BESIDE = 14          # its name stands beside it, at most so many times their height away
MARKED = 0.85        # what is marked, or a cursor, takes so much of a field's height,
THIN = 5             # and a cursor is no wider (pixels)
LINE = 24            # and the line at the edge of a part of the window by this,
COVERED = 0.12       # of which so much can lie under something else
LAID = 20            # the colour behind words has changed by this: something was laid over the place,
A_LIST = 3           # and with so many of them on it, that is a list. A hint beside the pointer has one or two
SURE = 0.5
MENU = re.compile(r"[vV˅⌄~﹀∨]")  # how the little arrow of a pop-up menu is read
ADDS = "+"           # the one sign that says without words what a button is for

Box = tuple[int, int, int, int]  # left, top, right, bottom, in pixels


@dataclass
class Word:
    """Words that stand together."""
    text: str
    box: Box
    frame: Box | None = None     # the box of its own that they stand in
    menu: bool = False           # with the arrow of a pop-up menu behind them

    @property
    def high(self) -> int:
        return self.box[3] - self.box[1]


@dataclass
class Field:
    """A box with a name. It stays the same field while the pointer or the cursor is in it, however it looks then."""
    name: str
    frame: Box
    label: tuple[str, Box]       # the words that name it: it is there as long as they are
    menu: bool = False
    within: bool = False         # they stand in the box, too
    title: str = ""              # what stands over the column that it is in


@dataclass
class Look:
    marks: np.ndarray            # a number for each square: where it is the same, so is the picture
    words: list[Word]
    pixels: np.ndarray | None    # only of the newest one and of the one before the last step
    own: Box = (0, 0, 0, 0)      # the part of the picture that was looked at
    fields: list[Field] = field(default_factory=list)
    vain: list[Box] = field(default_factory=list)  # where a closer look found nothing


def pixels(img) -> np.ndarray:
    """A picture as height × width × 4 numbers."""
    w, h, row = (f(img) for f in (Quartz.CGImageGetWidth, Quartz.CGImageGetHeight, Quartz.CGImageGetBytesPerRow))
    data = Quartz.CGDataProviderCopyData(Quartz.CGImageGetDataProvider(img))
    return np.frombuffer(data, np.uint8)[:h * row].reshape(h, row)[:, :w * 4].reshape(h, w, 4)


_WEIGHTS = np.random.default_rng(1).uniform(0.5, 1.5, (2, SQUARE * 4)).astype(np.float32)


def marks(px: np.ndarray) -> np.ndarray:
    h, w = (n // SQUARE for n in px.shape[:2])
    rows = px[:h * SQUARE, :w * SQUARE].reshape(h * SQUARE, w, SQUARE * 4).astype(np.float32) @ _WEIGHTS[0]
    return np.einsum("ijk,j->ik", rows.reshape(h, SQUARE, w), _WEIGHTS[1][:SQUARE])


def alike(a: np.ndarray, b: np.ndarray, box: Box) -> bool:
    """Both pictures are the same there."""
    l, t, r, b_ = box
    return bool(np.abs(a[t:b_, l:r, :3].astype(np.int16) - b[t:b_, l:r, :3]).max(initial=0) <= SAME)


def cut_out(img, part: Box, closer: int = 1):
    l, t, r, b = part
    out = Quartz.CGImageCreateWithImageInRect(img, Quartz.CGRectMake(l, t, r - l, b - t))
    if closer == 1:
        return out
    w, h = (r - l) * closer, (b - t) * closer
    big = Quartz.CGBitmapContextCreate(None, w, h, 8, 0, Quartz.CGColorSpaceCreateDeviceRGB(), Quartz.kCGImageAlphaPremultipliedLast)
    Quartz.CGContextSetInterpolationQuality(big, Quartz.kCGInterpolationHigh)
    Quartz.CGContextDrawImage(big, Quartz.CGRectMake(0, 0, w, h), out)
    return Quartz.CGBitmapContextCreateImage(big)


def over(a: Box, b: Box, room: int = 0) -> bool:
    return a[0] < b[2] + room and b[0] < a[2] + room and a[1] < b[3] + room and b[1] < a[3] + room


def around(a: Box, b: Box) -> Box:
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


def size(b: Box) -> int:
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def in_line(a: Box, b: Box) -> bool:
    return min(a[3], b[3]) - max(a[1], b[1]) > 0.5 * min(a[3] - a[1], b[3] - b[1])


class Reader:
    """read: turns a picture into lines of text (mac_actions.read_text)."""

    def __init__(self, read):
        self.text_of, self.looks, self.before, self.doubts = read, [], None, []

    def step(self) -> None:
        """Something is about to be done: what comes over the window after this has come with it."""
        self.before = self.looks[0] if self.looks else None

    def doubt(self, places: list[tuple]) -> None:
        """The next look reads these again (fractions of the picture), and closer: they don't hold what they should."""
        self.doubts = places

    def read(self, img, area: tuple = (0.0, 0.0, 1.0, 1.0)) -> list[Thing]:
        """What is in this part of the picture (fractions of it)."""
        px = pixels(img)
        h, w = px.shape[:2]
        now, own = marks(px), tuple(round(x * n) for x, n in zip(area, (w, h, w, h)))
        looks = [x for x in self.looks if x.marks.shape == now.shape and x.own == own]
        new = np.zeros(now.shape, bool)
        new[max(0, own[1] // SQUARE):-(-own[3] // SQUARE), max(0, own[0] // SQUARE):-(-own[2] // SQUARE)] = True
        words, gone = [], []
        if looks:
            new &= now != looks[0].marks
            last = looks[0].pixels
            for t in looks[0].words:  # what hasn't changed stays as it was read
                (words if not new[squares(t.box)].any() or last is not None and alike(px, last, t.box) else gone).append(t)

        def take(some: list[Word]) -> None:
            words.extend(t for t in some if not any(over(t.box, o.box, -4) for o in words))
        for part in parts(px, new, gone, own):
            was = next((x for x in looks[1:] if (now == x.marks)[squares(part)].all()), None)
            if was:  # it was so at an earlier look
                take([t for t in was.words if inside(t.box, part)])
                continue
            for tile in tiles(px, part):
                take(self.words_in(img, px, tile, part))
        if self.doubts:
            again = [tuple(round(x * n) for x, n in zip(b, (w, h, w, h))) for b in self.doubts]
            self.doubts, words = [], [t for t in words if not any(inside(t.box, b) for b in again)]
            for part in near_each_other(again):
                take([t for t in self.words_in(img, px, part, closer=2) if any(inside(t.box, b) for b in again)])
        words.sort(key=lambda t: (t.box[1] // 12, t.box[0]))
        look = Look(now, words, px, own)
        look.fields = fields(px, words, looks[0].fields if looks else [])
        look.vain = [b for b in looks[0].vain if not new[squares(b)].any()] if looks else []
        nameless = [b for b in nameless_beside(look) if b not in look.vain]
        if nameless:  # single letters are easily missed: a person looks closer there
            before = len(words)
            for part in near_each_other(nameless):
                take(self.words_in(img, px, part, closer=2))
            look.fields = fields(px, words, look.fields) if len(words) > before else look.fields
            look.vain += nameless_beside(look)
        for x in self.looks:
            if x is not self.before:  # (20 MB each and more)
                x.pixels = None
        self.looks = [look, *looks][:KEPT]
        return self.things(look, own, w, h)

    @staticmethod
    def changed(was: Look | None, now: Look | None) -> bool:
        """The picture is another one, by whatever: not all that is done brings words."""
        return was is None or now is None or was.marks.shape != now.marks.shape or bool((was.marks != now.marks).any())

    def cursor_at(self, box: tuple) -> bool:
        """The cursor is in the field that was here (fractions of the picture): it can look quite different with it."""
        px = self.looks[0].pixels
        h, w = px.shape[:2]
        return cursor_in(px, tuple(round(x * n) for x, n in zip(box, (w, h, w, h))))

    def canvas(self, corner: tuple) -> tuple[float, float, float, float]:
        """The part of the window that has its name in this corner (fractions of the picture), such as one of several views. It
        ends at lines of one colour that go all along it. A row of menus or tools can lie over one end of such a line. What is
        drawn in it has edges, too, but they reach neither end."""
        look = self.looks[0]
        px, (h, w) = look.pixels, look.pixels.shape[:2]
        l, t, r, b = (round(x * n) for x, n in zip(corner, (w, h, w, h)))
        colour, high, (L, T, R, B) = behind(px, (l, t, r, b)), b - t, look.own

        def line(*two: np.ndarray) -> bool:  # (the lines of a grid are thinner, and an axis has a colour)
            for a in two:
                a = a[..., :3].astype(np.int16)
                its = np.median(a, axis=0)
                off, end = np.abs(a - its).max(axis=-1) > SAME, max(1, len(a) // 30)
                if np.abs(its - colour).max() <= LINE or np.ptp(its) >= OTHER / 2 or off.mean() > COVERED or (
                        off[:end].any() and off[-end:].any()):
                    return False
            return True

        def ends(across: slice, down: slice) -> Box:
            return (next((x for x in range(l - 2, L, -1) if line(px[down, x], px[down, x - 1])), L),
                    next((y for y in range(t - 2, T, -1) if line(px[y, across], px[y - 1, across])), T),
                    next((x for x in range(r + high, R - 1) if line(px[down, x], px[down, x + 1])), R),
                    next((y for y in range(b + high, B - 1) if line(px[y, across], px[y + 1, across])), B))
        box = ends(slice(l, min(R, l + w // 4), 3), slice(t, min(B, t + h // 4), 3))
        for _ in range(3):  # each side goes by how far the two beside it reach
            last, box = box, ends(slice(box[0] + 2, box[2] - 2, 3), slice(box[1] + 2, box[3] - 2, 3))
            if box == last:
                break
        return box[0] / w, box[1] / h, box[2] / w, box[3] / h

    def words_in(self, img, px: np.ndarray, part: Box, whole: Box | None = None, closer: int = 1) -> list[Word]:
        """The words in a part of the picture. whole: it is a piece of this one, so its edges can cut words. closer: so
        many times enlarged."""
        h, w = px.shape[:2]
        room = [max(ROOM, (least - (b - a) + 1) // 2) for a, b, least in ((part[0], part[2], LEAST[0]), (part[1], part[3], LEAST[1]))]
        if whole and whole != part:
            room = [CUT, CUT]
        l, t, r, b = (max(0, part[0] - room[0]), max(0, part[1] - room[1]), min(w, part[2] + room[0]), min(h, part[3] + room[1]))
        out = []
        for x in self.text_of(cut_out(img, (l, t, r, b), closer)):
            if x.sure < SURE:
                continue
            box = (l + x.left * (r - l), t + x.top * (b - t), l + x.right * (r - l), t + x.bottom * (b - t))
            said = [(word, l + a * (r - l), l + z * (r - l)) for word, a, z in x.words] or [(x.text, box[0], box[2])]
            out += [p for p in pieces(px, tuple(map(round, box)), said) if inside(p.box, part)]
        for p in out:  # (words that stand upright, such as on a tab at the side, are in no field)
            if p.text == ADDS:
                p.box = its_ink(px, p.box)
            p.frame = frame_of(px, p.box) if len(p.text) < 3 or p.box[2] - p.box[0] > p.high else None
        return [p for p in out if p.text != ADDS or p.frame]

    def things(self, look: Look, own: Box, w: int, h: int) -> list[Thing]:
        """What was read, by its names."""
        px, was, out, told = look.pixels, self.before, [], set()

        def share(b: Box) -> tuple:
            return b[0] / w, b[1] / h, b[2] / w, b[3] / h
        for f in look.fields:
            on = [t for t in look.words if inside(t.box, f.frame) and (t.text, t.box) != f.label and not MENU.fullmatch(t.text) and (
                not f.within or t.text != f.label[0])]
            told |= {id(t) for t in look.words if inside(t.box, f.frame) or (t.text, t.box) == f.label}
            out.append(Thing(f.name, "pop-up menu" if f.menu else "text field", f.title, share(f.frame), " ".join(
                t.text for t in on) or colour_of(px, f.frame), cursor=cursor_in(px, f.frame), full=f.name, drawn=True, by_eye=True))
        rest = [t for t in look.words if id(t) not in told and not MENU.fullmatch(t.text) and not (
            t.text == ADDS and any(o is not t and inside(o.box, t.frame) for o in look.words))]
        came = [t for t in rest if was is not None and was.pixels.shape == px.shape and not any(
            o.text == t.text and over(o.box, t.box) for o in was.words) and laid_over(was.pixels, px, t.box)]
        back = {id(t): behind(px, t.box) for t in came}
        came = {id(t) for t in came if sum(np.abs(back[id(t)] - back[id(o)]).max() <= SAME for o in came) >= A_LIST}
        for t in rest:
            cursor = bool(t.frame) and cursor_in(px, t.frame)
            kind = "text field" if cursor else "entry" if id(t) in came else "pop-up menu" if t.menu else "button" if t.frame else "text"
            out.append(Thing(t.text, kind, "", share(t.frame if t.frame and kind != "text" else t.box), t.text if cursor else "", cursor=cursor,
                             full=t.text, drawn=True, by_eye=True, at=share(t.box) if kind not in eyes.FIELDS else None))
        out.sort(key=lambda t: (round(t.box[1] * 100), t.box[0]))
        return out


def squares(b: Box) -> tuple[slice, slice]:
    return (slice(max(0, b[1] // SQUARE), max(1, -(-b[3] // SQUARE))), slice(max(0, b[0] // SQUARE), max(1, -(-b[2] // SQUARE))))


def inside(a: Box, b: Box) -> bool:
    x, y = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
    return b[0] <= x <= b[2] and b[1] <= y <= b[3]


def parts(px: np.ndarray, new: np.ndarray, was: list[Word], own: Box) -> list[Box]:
    """What has to be read: the parts of the picture that are new, if something can be written there. was: the words that stood
    there and have changed, which are read as a whole."""
    out = [(l * SQUARE, t * SQUARE, r * SQUARE, b * SQUARE) for t, l, b, r in dense(new, (0, 0, *new.shape))]
    out = [b for b in out if written_on(px, b)]
    out = near_each_other([*out, *(t.box for t in was)], [t.box for t in was])
    return [(max(own[0], l), max(own[1], t), min(own[2], r), min(own[3], b)) for l, t, r, b in out]


def dense(new: np.ndarray, box: tuple[int, int, int, int]) -> list[tuple[int, int, int, int]]:
    """The new squares as few boxes that are mostly full of them: top, left, bottom, right, in squares."""
    t, l, b, r = box
    ys, xs = np.flatnonzero(new[t:b, l:r].any(axis=1)), np.flatnonzero(new[t:b, l:r].any(axis=0))
    if not len(ys):
        return []
    t, l, b, r = t + int(ys[0]), l + int(xs[0]), t + int(ys[-1]) + 1, l + int(xs[-1]) + 1
    if new[t:b, l:r].mean() > 0.5 or (b - t) * (r - l) < 9:
        return [(t, l, b, r)]
    down = (b - t) >= (r - l)
    gap = np.flatnonzero(~new[t:b, l:r].any(axis=1 if down else 0))
    middle = (b - t if down else r - l) // 2
    cut = int(gap[np.argmin(np.abs(gap - middle))]) if len(gap) else middle
    a, z = ((t, l, t + cut, r), (t + cut, l, b, r)) if down else ((t, l, b, l + cut), (t, l + cut, b, r))
    return dense(new, a) + dense(new, z)


def written_on(px: np.ndarray, part: Box) -> bool:
    """Writing has many upright edges side by side. A line around something, such as the one that a window draws around its part
    under the pointer, has none or two, and an even area none."""
    l, t, r, b = part
    g = px[t:b, l:r, 1].astype(np.int16)
    return g.shape[1] > 1 and int((np.abs(np.diff(g, axis=1)) > OTHER / 2).any(axis=0).sum()) >= 5


def near_each_other(out: list[Box], known: list[Box] = ()) -> list[Box]:
    """Parts that are close are read as one. known: the words that they touch, which are not to be cut."""
    n = -1
    while len(out) != n:
        n = len(out)
        out = [grown(p, known) for p in out]
        for i in range(n):
            for j in range(len(out) - 1, i, -1):
                both = around(out[i], out[j])
                if over(out[i], out[j]) or size(both) < 1.3 * (size(out[i]) + size(out[j])) + LEAST[0] * LEAST[1]:
                    out[i] = both
                    del out[j]
    return out


def grown(part: Box, known: list[Box]) -> Box:
    while True:
        hit = [b for b in known if over(b, part) and around(b, part) != part]
        if not hit:
            return part
        for b in hit:
            part = around(b, part)


def tiles(px: np.ndarray, part: Box) -> list[Box]:
    """A big part in smaller ones, cut where the least stands: through no word."""
    l, t, r, b = part
    nx, ny = -(-(r - l) // PART[0]), -(-(b - t) // PART[1])
    if nx * ny <= 1:
        return [part]
    g = px[t:b:2, l:r:2, 1].astype(np.int16)
    edge = np.abs(np.diff(g, axis=1)) > OTHER / 2

    def cuts(ink: np.ndarray, n: int) -> list[int]:
        out, size_ = [0], len(ink)
        for k in range(1, n):
            mid, room = size_ * k // n, size_ // n // 4
            some = ink[mid - room:mid + room]
            quiet = np.nonzero(some == some.min())[0]
            out.append(mid - room + int(quiet[np.argmin(np.abs(quiet - room))]))
        return [*out, size_]
    out = []
    ys = cuts(edge.sum(axis=1), ny)
    for y0, y1 in zip(ys, ys[1:]):
        xs = cuts(edge[y0:y1].sum(axis=0), nx)
        out += [(l + 2 * x0, t + 2 * y0, min(r, l + 2 * x1 + 1), min(b, t + 2 * y1 + 1)) for x0, x1 in zip(xs, xs[1:])]
    return out


def differs(a: np.ndarray, colour: np.ndarray) -> np.ndarray:
    """How far each pixel is from a colour."""
    return np.abs(a[..., :3].astype(np.int16) - colour).max(axis=-1)


def behind(px: np.ndarray, box: Box) -> np.ndarray:
    """The colour behind words: that of the rows right above and below them."""
    l, t, r, b = box
    rows = px[[max(0, t - 2), max(0, t - 1), min(len(px) - 1, b), min(len(px) - 1, b + 1)], max(0, l):r, :3]
    return np.median(rows.reshape(-1, 3), axis=0) if rows.size else np.zeros(3)


def pieces(px: np.ndarray, box: Box, said: list[tuple[str, float, float]]) -> list[Word]:
    """A line of text in the pieces that belong together. A menu's entry has its little picture in front, a tab stands beside the
    next one: there the gap is wider than between two words, by the pixels themselves. What is left of a little picture is no word."""
    l, t, r, b = box
    ink = (differs(px[t:b, l:r], behind(px, box)) > OTHER).any(axis=0) if r > l and b > t else np.zeros(0, bool)
    out, some = [], [said[0]]
    groups = [some]
    for last, word in zip(said, said[1:]):
        a, z = round((last[1] + last[2]) / 2) - l, round((word[1] + word[2]) / 2) - l
        gap = longest(~ink[max(0, a):z])
        if gap > APART * (b - t):
            some = []
            groups.append(some)
        some.append(word)
    for some in groups:
        while len(some) > 1 and (MENU.fullmatch(some[0][0]) or not re.search(r"\w", some[0][0])):  # what is under it can be folded away
            some = some[1:]
        text = " ".join(w for w, _, _ in some)
        if out and MENU.fullmatch(text):
            out[-1].menu = True
            continue
        name = text if text == ADDS else re.sub(r"^[^\w\-+.($€£¥#«\"']+|[^\w)%°.!?:$€£¥»\"'…′″]+$", "", text)
        if name != ADDS and not re.search(r"\w", name) or name == "_":
            continue
        out.append(Word(name, (max(0, round(some[0][1])), t, round(some[-1][2]), b)))
    return out


def its_ink(px: np.ndarray, box: Box) -> Box:
    """The part of this box where something is drawn: that of a single sign can be as big as the button it is on."""
    l, t, r, b = box
    ink = differs(px[t:b, l:r], behind(px, box)) > OTHER
    x, y = np.flatnonzero(ink.any(axis=0)), np.flatnonzero(ink.any(axis=1))
    return (l + int(x[0]), t + int(y[0]), l + int(x[-1]) + 1, t + int(y[-1]) + 1) if len(x) else box


def longest(yes: np.ndarray) -> int:
    """The longest row of yes."""
    ends = np.flatnonzero(np.diff(np.concatenate(([0], yes.astype(np.int8), [0]))))
    return int((ends[1::2] - ends[::2]).max()) if len(ends) else 0


def frame_of(px: np.ndarray, box: Box) -> Box | None:
    """The box of its own that these words stand in: one colour, straight edges on all sides, and not much higher than they are."""
    H, W = px.shape[:2]
    l, t, r, b = box
    if b - t < 6 or r - l < 2:
        return None
    colour, x0, x1 = behind(px, box), max(0, l - int(WIDE * W)), min(W, r + int(WIDE * W))
    rows = (differs(px[[max(0, t - 2), min(H - 1, b + 1)], x0:x1], colour) <= SAME).all(axis=0)
    if rows[l - x0:r - x0].mean() < 0.8:
        return None
    left, right = np.flatnonzero(~rows[:l - x0]), np.flatnonzero(~rows[r - x0:])
    if not len(left) or not len(right):
        return None
    return edges(px, colour, (x0 + int(left[-1]) + 1, t - 2, r + int(right[0]), b + 2), b - t)


def edges(px: np.ndarray, colour: np.ndarray, core: Box, high: int) -> Box | None:
    """The box of one colour around this part of it, if something ends on each of its sides. high: so high are the words."""
    H, W = px.shape[:2]
    L, t, R, b = core
    if R - L > WIDE * W or R - L < 12:
        return None
    room = int(TALL * high)
    y0, y1, side = max(0, t - room), min(H, b + room), min(6, (R - L) // 6)
    line = (differs(px[y0:y1, L + side:R - side], colour) <= SAME).mean(axis=1)

    def edge(way: range) -> int | None:
        for y in way:
            if line[y] < 0.97:
                return y if any(0 <= y_ < len(line) and line[y_] < 0.15 for y_ in range(y, y + 3 * way.step, way.step)) else None
        return None
    up, down = edge(range(max(0, t - y0), -1, -1)), edge(range(min(len(line) - 1, b - 1 - y0), len(line)))
    if up is None or down is None:
        return None
    T, B = y0 + up + 1, y0 + down
    if B - T > TALL * high or B - T < high:
        return None
    for x in ((L - 3, L), (R, R + 3)):
        beside = (differs(px[T + side:B - side, max(0, x[0]):x[1]], colour) <= SAME).mean(axis=0) if B - T > 2 * side else np.zeros(1)
        if not len(beside) or beside.min() > 0.2:
            return None
    return L, T, R, B


def empty_beside(px: np.ndarray, t: Word) -> Box | None:
    """A box right beside words in which nothing is written, such as an empty field or one that shows a colour."""
    l, top, r, b = t.box
    y, x0 = (top + b) // 2, r + 3
    row = px[y, x0:x0 + 2 * BESIDE * t.high, :3].astype(np.int16)
    if len(row) < t.high:
        return None
    starts = [0, *(np.flatnonzero(np.abs(np.diff(row, axis=0)).max(axis=1) > SAME) + 1).tolist(), len(row)]
    for a, z in zip(starts, starts[1:]):
        colour = np.median(row[a:z], axis=0)
        if z - a > 1.2 * t.high and z < len(row) and np.abs(colour - behind(px, t.box)).max() > SAME:
            return edges(px, colour, (x0 + a, y - 2, x0 + z, y + 2), t.high)
    return None


def cursor_in(px: np.ndarray, frame: Box) -> bool:
    """Whether words are being edited in this field: some of them are marked in a colour, or a line stands in it. Both are as high
    as the field, which no letter is."""
    l, t, r, b = frame
    if b - t < 10 or r - l < 10:
        return False
    a = px[t + 3:b - 3, l + 3:r - 3, :3].astype(np.int16)
    flat = a.reshape(-1, 3).astype(np.int32)
    values, counts = np.unique(flat[:, 0] * 65536 + flat[:, 1] * 256 + flat[:, 2], return_counts=True)
    top = int(values[counts.argmax()])
    colour = np.array([top >> 16, (top >> 8) & 255, top & 255])
    other = np.abs(a - colour).max(axis=2) > OTHER
    tall = np.flatnonzero(other.mean(axis=0) >= MARKED)
    if not len(tall):
        return False
    for some in np.split(tall, np.flatnonzero(np.diff(tall) > (b - t) // 2) + 1):  # (the letters on it leave gaps)
        middle = np.median(a[:, some].reshape(-1, 3), axis=0)
        if some[0] > 1 and (len(some) <= THIN or np.ptp(middle) >= OTHER > np.ptp(colour)):  # (what is filled from its left
            return True                                                                      # edge on shows how much: a slider)
    return False


def colour_of(px: np.ndarray, frame: Box) -> str:
    """A box without words that shows a colour, in words."""
    l, t, r, b = frame
    c = np.median(px[t + 3:b - 3, l + 3:r - 3, :3].reshape(-1, 3), axis=0) if b - t > 8 and r - l > 8 else np.zeros(3)
    return "" if np.ptp(c) < OTHER and not 100 < c.max() < 250 else "a colour, about #{:02x}{:02x}{:02x}".format(*map(int, c))


def laid_over(was: np.ndarray, now: np.ndarray, box: Box) -> bool:
    """Something was laid over this place: also behind the words it isn't as it was."""
    return bool(np.abs(behind(now, box) - behind(was, box)).max() > LAID)


def still_there(px: np.ndarray, frame: Box) -> bool:
    """A field is where it was: on each of its sides something ends, whatever it looks like now."""
    l, t, r, b = frame
    a = px[..., :3].astype(np.int16, copy=False) if px.dtype != np.uint8 else px[..., :3]

    def ends(within: np.ndarray, beyond: np.ndarray) -> bool:  # (the line between two fields can be thin)
        far = np.abs(beyond.astype(np.int16) - within.astype(np.int16)).max(axis=-1)
        return bool(far.size) and (far.max(axis=0) > SAME / 2).mean() > 0.7
    if l < 3 or t < 3 or b + 3 > px.shape[0] or r + 3 > px.shape[1]:
        return False
    return (ends(a[t + 2:t + 3, l + 6:r - 6], a[t - 3:t, l + 6:r - 6]) and ends(a[b - 3:b - 2, l + 6:r - 6], a[b:b + 3, l + 6:r - 6])
            and ends(a[t + 6:b - 6, l + 2:l + 3].swapaxes(0, 1), a[t + 6:b - 6, l - 3:l].swapaxes(0, 1))
            and ends(a[t + 6:b - 6, r - 3:r - 2].swapaxes(0, 1), a[t + 6:b - 6, r:r + 3].swapaxes(0, 1)))


def fields(px: np.ndarray, words: list[Word], known: list[Field]) -> list[Field]:
    """The boxes with a name. known: those of the last look."""
    out, labels = [], [next((t for t in words if t.text == f.label[0] and size(meet(t.box, f.label[1])) > 0.6 * size(f.label[1])), None)
                       for f in known]
    columns = {f.frame[0] for f, label in zip(known, labels) if label}
    for f, label in zip(known, labels):  # (one that is edited, or under the pointer, can hide the name in it: the others say
        if (label or f.within and f.frame[0] in columns) and still_there(px, f.frame):  # that the form is still the same)
            out.append(replace(f, label=(label.text, label.box) if label else f.label))
    taken = [f.frame for f in out]
    boxes: dict[Box, list[Word]] = {}
    for t in words:
        if t.frame and not any(over(t.frame, f) for f in taken):
            at = next((b for b in boxes if size(around(b, t.frame)) < 1.25 * size(b)), t.frame)
            boxes.setdefault(at, []).append(t)
    free = [t for t in words if not t.frame and not any(inside(t.box, f) for f in [*taken, *boxes]) and not MENU.fullmatch(t.text)]
    names: list[tuple[Word, Box, bool]] = []
    for frame, some in boxes.items():
        some[:] = sorted((t for t in some if not MENU.fullmatch(t.text)), key=lambda t: t.box[0]) or some[:1]
        some[:] = [t for t in some if t.text != ADDS] or some[:1]
        high = some[0].high
        if some[0].text == ADDS:
            continue  # a button
        if len(some) > 1 and some[0].box[0] - frame[0] < 2 * high and some[-1].box[0] - some[0].box[2] > high:
            names.append((some[0], frame, True))  # "Start      1"
            continue
        left = max((t for t in free if in_line(t.box, frame) and -4 <= frame[0] - t.box[2] < BESIDE * high and not any(
            b is not frame and in_line(b, frame) and t.box[2] <= b[0] and b[2] <= frame[0] + 4 for b in [*taken, *boxes])),
            key=lambda t: t.box[2], default=None)
        if left:  # (one of a row of words, such as the menus of a window, is no name, and the one under the pointer no field)
            near = some[0].box[0] - frame[0] < 1.2 * high and frame[2] - some[-1].box[2] < 1.2 * high and any(
                in_line(o.box, frame) and 0 <= o.box[0] - frame[2] < 3 * high and len(o.text) > 1 for o in words)
            if not near and not any(o is not left and in_line(o.box, left.box) and 0 <= left.box[0] - o.box[2] < 3 * high for o in free):
                names.append((left, frame, False))
            continue
        above = max((t for t in free if 0 <= frame[1] - t.box[3] < 0.7 * high and abs(t.box[0] - frame[0]) < high / 2),
                    key=lambda t: t.box[3], default=None)
        if above:
            names.append((above, frame, False))
    named = {id(t) for t, *_ in names}
    for t in free:
        if id(t) not in named and len(t.text) > 1 and not any(f.label[1] == t.box for f in out):
            frame = empty_beside(px, t)
            if frame and not any(over(frame, f) for f in [*taken, *boxes, *(o.box for o in words)]):
                names.append((t, frame, False))
                boxes[frame] = []
    above = sorted((t for t in words if len(t.text) > 1), key=lambda t: -t.box[1])
    for t, frame, within in names:
        name = t.text.rstrip(":")
        if len(name) == 1:  # it goes on from the name above it, "Location X", or it is a part of what stands over the boxes
            near = [o for o in above if o.box[1] < t.box[1] - t.high / 2]
            up = next((o.text for o in near if not o.frame and abs(o.box[0] - frame[0]) < t.high), "") if within else next((
                o.text for o in near if abs(o.box[2] - t.box[2]) < t.high / 2 or abs(o.box[0] - t.box[0]) < t.high / 2), "")
            stem = re.fullmatch(r"(.*\w{2}.*?)[ :]+\w:?", up) or within and re.fullmatch(r"(.*\w{2}.*?):?", up)
            if not stem and not within:
                continue  # a little picture in front of a field, read as a letter
            name = f"{stem[1]} {name}" if stem else name
        out.append(Field(name, frame, (t.text, t.box), any(x.menu for x in boxes[frame]) or any(
            MENU.fullmatch(x.text) for x in words if inside(x.box, frame)), within))
    titles(out, free)
    return out


def titles(F: list[Field], free: list[Word]) -> None:
    """What stands over a column of fields, such as the name of their panel: it tells two fields with one name apart."""
    named = {f.label for f in F}
    for f in F:
        column = [x for x in F if abs(x.frame[0] - f.frame[0]) < 6]
        top = min(x.frame[1] for x in column)
        l = min(min(x.label[1][0], x.frame[0]) for x in column)
        high = f.label[1][3] - f.label[1][1]
        f.title = max((t for t in free if (t.text, t.box) not in named and len(t.text) > 1 and 0 < top - t.box[3] < 5 * high and (
            l - 6 * high < t.box[0] < f.frame[2]) and not t.text.endswith(":")), key=lambda t: t.box[3], default=Word("", f.frame)).text or f.title


def nameless_beside(look: Look) -> list[Box]:
    """Where a box stands in one column with fields, but nothing was read beside it: there its name should be."""
    out = []
    for t in look.words:
        f = t.frame
        if f and not any(over(f, x.frame) for x in look.fields) and any(
                abs(f[0] - x.frame[0]) < 4 and abs(f[2] - x.frame[2]) < 4 and not x.within and x.label[1][2] <= x.frame[0] + 4 for x in look.fields):
            out.append((max(0, f[0] - 6 * (f[3] - f[1])), f[1], f[0], f[3]))
    return out


def meet(a: Box, b: Box) -> Box:
    return max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
