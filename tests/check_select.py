"""Where select_text's drags press and release, against real glyph geometry, without your screen.

Lines of text are drawn with CoreText into a picture in memory (a 1440 x 900 point screen at 2x,
in several fonts and sizes), read with the agent's own text recognition (mac_actions.read_text),
and the agent computes its press and release points the way select_text does: agent.word_point
(words, or a word's letters without the mark before or after them) and agent.drag_x (whole
lines), with the picture for the gaps in the writing. Each point goes to the caret place
CoreText's hit test gives for it (the nearest place between characters, by half glyphs, as text
views do), and that is compared with where the selection should start or end.

A selection that leaves out a letter is a failure (and so is a whole line that isn't selected
whole); one that takes a mark next to the letters too (a full stop, a bracket, a quote) is
counted, not failed: it's the lesser miss. No decision model, nothing on the screen.

And a button just after a word (Google's source buttons: a grey pill with a red icon, a few
points after "11201."), with the word's box stretched over the button's icon the way text
recognition read it on a real Google page: the drag that ends after the word must be let go
before the button (agent.fit_words), and a release that would land on the button is moved off
it (agent.off_buttons). A release on the button is a failure: the page takes it as a hover.

And select_text itself (agent.Brain.plan, with made-up readings and answers, a stand-in Mac): a
one-line title in a browser whose drag would press at the page's left edge (YouTube's side menu
opens there) is a triple-click on a word near its middle, off links and the edge; in another
app, away from the edge, for some words, in a block of lines, or with no word to click, the
drag (triples).

And paragraphs and sentences named by their place, on a made-up article with a note above it, a
list and a table, its lines read as high as they really are (15 to 37 points in one paragraph):
which lines are one paragraph, which of them are the main text, which one "the second
paragraph" is, and where the text that words are picked from has a new line; a whole paragraph is a triple-click in a browser and a drag elsewhere, and "the
second sentence" is looked for from the main text's first line on (places). A paragraph further
down than the window shows is scrolled to, counting on the way, and a banner above the page's
main part isn't counted (further).

    .venv/bin/python tests/check_select.py             # the counts, the failures
    .venv/bin/python tests/check_select.py --verbose   # and each miss
"""

from __future__ import annotations

import collections
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import CoreText  # noqa: E402
import Foundation  # noqa: E402
import Quartz  # noqa: E402

import agent  # noqa: E402
import mac_actions as mac  # noqa: E402

PW, PH, S = 1440, 900, 2.0  # the screen in points, and its pixels per point
FONTS = [("Helvetica", 13), ("Helvetica", 16), ("ArialMT", 11), ("ArialMT", 16), ("Times-Roman", 13),
         ("Georgia", 16), ("Verdana", 13), ("HelveticaNeue", 9), ("AvenirNext-Regular", 15),
         ("Menlo-Regular", 12)]
# sentences, and spans to select in them: (first word, last word, without the marks before the
# first word's letters, without the marks after the last word's letters)
TEXTS = [("Juliana's Pizza is located at 19 Old Fulton St, Brooklyn, NY 11201 (in DUMBO, under the bridge).",
          [(5, 11, False, False), (0, 0, False, True), (6, 6, False, True), (12, 13, True, True),
           (15, 16, False, True)]),
         ("Call (212) 555-0147 or write to info@example.com before 11 am on Monday.",
          [(1, 2, False, False), (1, 1, True, True), (7, 8, False, False), (11, 11, False, True)]),
         ("Order 11 large pies, 1 tiny one and a lilt 'ill' word list: il, li, 1l1.",
          [(2, 2, False, False), (3, 3, False, True), (10, 10, True, True), (15, 15, False, True)])]
WORDS = ["Monday", "review", "for", "key", "story", "11201", "Brooklyn"]
ENDS = [".", ",", ").", "\".", "?"]      # marks after a word
STARTS = ["(", "\"", "“", "["]       # marks before one


def draw(specs: list) -> tuple:
    """specs: [(text, font, size, x, baseline)] in points -> (picture, [(CTLine, x, baseline)])."""
    w, h = int(PW * S), int(PH * S)
    ctx = Quartz.CGBitmapContextCreate(None, w, h, 8, 0, Quartz.CGColorSpaceCreateDeviceRGB(),
                                       Quartz.kCGImageAlphaPremultipliedLast)
    Quartz.CGContextSetRGBFillColor(ctx, 1, 1, 1, 1)
    Quartz.CGContextFillRect(ctx, Quartz.CGRectMake(0, 0, w, h))
    out = []
    for text, font, size, x, base in specs:
        attrs = {CoreText.kCTFontAttributeName: CoreText.CTFontCreateWithName(font, size * S, None),
                 CoreText.kCTForegroundColorAttributeName: Quartz.CGColorCreateGenericRGB(0.1, 0.1, 0.12, 1)}
        line = CoreText.CTLineCreateWithAttributedString(
            Foundation.NSAttributedString.alloc().initWithString_attributes_(text, attrs))
        Quartz.CGContextSetTextPosition(ctx, x * S, h - base * S)
        CoreText.CTLineDraw(line, ctx)
        out.append((line, x, base))
    return Quartz.CGBitmapContextCreateImage(ctx), out


CHIP_TEXT = "Juliana's is at 19 Old Fulton St, Brooklyn, NY 11201."
CHIP_LABEL = "Juliana's Pizza +1"
CHIP_GAPS = (0.2, 0.28, 0.4)  # points between the full stop and the button, per point of font size


def draw_chips(font: str, size: float, step: float) -> tuple:
    """CHIP_TEXT once per gap in CHIP_GAPS, each followed by a source button like Google's -> (picture,
    [(CTLine, x, baseline, (left, top, right, bottom) of the button, the right of its icon)]), in
    points."""
    w, h = int(PW * S), int(PH * S)
    ctx = Quartz.CGBitmapContextCreate(None, w, h, 8, 0, Quartz.CGColorSpaceCreateDeviceRGB(),
                                       Quartz.kCGImageAlphaPremultipliedLast)
    Quartz.CGContextSetRGBFillColor(ctx, 1, 1, 1, 1)
    Quartz.CGContextFillRect(ctx, Quartz.CGRectMake(0, 0, w, h))

    def text(s, sz, x, base, grey):
        attrs = {CoreText.kCTFontAttributeName: CoreText.CTFontCreateWithName(font, sz * S, None),
                 CoreText.kCTForegroundColorAttributeName: Quartz.CGColorCreateGenericRGB(grey, grey, grey + 0.02, 1)}
        line = CoreText.CTLineCreateWithAttributedString(
            Foundation.NSAttributedString.alloc().initWithString_attributes_(s, attrs))
        Quartz.CGContextSetTextPosition(ctx, x * S, h - base * S)
        CoreText.CTLineDraw(line, ctx)
        return line, CoreText.CTLineGetTypographicBounds(line, None, None, None)[0] / S

    out = []
    for i, gap in enumerate(CHIP_GAPS):
        x0, base = 60.0, 50.0 + i * step
        ctline, tw = text(CHIP_TEXT, size, x0, base, 0.1)
        left, top, bottom = x0 + tw + gap * size, base - 1.05 * size - 2, base + 0.35 * size + 2
        d = 0.8 * size  # the red icon
        il = left + 0.3 * size
        attrs = {CoreText.kCTFontAttributeName: CoreText.CTFontCreateWithName(font, 0.8 * size * S, None)}
        label = CoreText.CTLineCreateWithAttributedString(
            Foundation.NSAttributedString.alloc().initWithString_attributes_(CHIP_LABEL, attrs))
        lw = CoreText.CTLineGetTypographicBounds(label, None, None, None)[0] / S
        right = il + d + 0.3 * size + lw + 0.4 * size
        r = (bottom - top) / 2
        Quartz.CGContextSetRGBFillColor(ctx, 0.89, 0.9, 0.91, 1)
        Quartz.CGContextAddPath(ctx, Quartz.CGPathCreateWithRoundedRect(
            Quartz.CGRectMake(left * S, h - bottom * S, (right - left) * S, (bottom - top) * S), r * S, r * S, None))
        Quartz.CGContextFillPath(ctx)
        Quartz.CGContextSetRGBFillColor(ctx, 0.85, 0.15, 0.15, 1)
        Quartz.CGContextFillEllipseInRect(ctx, Quartz.CGRectMake(il * S, h - ((top + bottom) / 2 + d / 2) * S, d * S, d * S))
        text(CHIP_LABEL, 0.8 * size, il + d + 0.3 * size, base - 0.1 * size, 0.25)
        out.append((ctline, x0, base, (left, top, right, bottom), il + d))
    return Quartz.CGBitmapContextCreateImage(ctx), out


def chips(font: str, size: float, aspect: float, count: collections.Counter, misses: list) -> None:
    """The button checks (see the top) for one font: counted as "button: ..." in count."""
    img, drawn = draw_chips(font, size, max(40.0, size * 3.0))
    lines = mac.read_text(img)
    for gap, (ctline, x0, base, (bl, bt, br, bb), icon) in zip(CHIP_GAPS, drawn):
        t = ocr_line(lines, x0, base, size)
        ws = agent.row_words(t) if t is not None else []
        k = next((i for i, w in enumerate(ws) if w[0] in ("11201.", "11201")), None)
        if k is None:
            count["button: not read as written"] += 1
            continue
        # the word's box stretched over the button's icon, as read on a real Google page
        w, wl, wr = ws[k]
        stretched = replace(t, right=max(t.right, icon / PW),
                            words=[x if i != k else (w, wl, max(wr, icon / PW)) for i, x in enumerate(ws)])
        lines2 = [stretched if x is t else x for x in lines]
        el = mac.Element("button", CHIP_LABEL, bl / PW, bt / PH, br / PW, bb / PH)
        fitted = agent.fit_words(lines2, [el], aspect, img)
        t3 = fitted[lines2.index(stretched)]
        at = CHIP_TEXT.index("11201")
        # as select_words does: the word's end (word_point), then off the button (off_buttons)
        p = (t3.left + 0.002, t3.center[1])
        for cut in sorted({agent._core(w)[1], len(w)}):
            q = agent.word_point(fitted, [t3], (0, k, cut), True, aspect, img)
            q = agent.off_buttons([el], p, q, t3.left, t3.bottom - t3.top, aspect)
            kind = "release on the button" if q[0] >= el.left else miss(caret(ctline, x0, q[0]), at + cut, False)
            count[f"button: {kind}"] += 1
            if kind != "ok":
                misses.append(f"button, {kind}: {font} {size} gap {gap} x size, end of {w[:cut]!r}")
        # a release planned onto the button, near its start, is moved off it
        on = (el.left + 0.25 * (el.right - el.left), t3.center[1])
        off = agent.off_buttons([el], p, on, t3.left, t3.bottom - t3.top, aspect)
        ok = off[0] < el.left and caret(ctline, x0, off[0]) >= at + 5
        count["button: moved off" if ok else "button: release on the button"] += 1
        if not ok:
            misses.append(f"button, not moved off: {font} {size}")


TW, TH = 1470, 956  # the triple-click checks' screen, in points
TITLE = "Apollo 11: Landing on the Moon"


def tline(text: str, left: float, top: float, right: float, bottom: float) -> mac.TextLine:
    """A made-up line of text read on screen, its words spread over it by their characters."""
    words, per = [], (right - left) / len(text)
    for m in re.finditer(r"\S+", text):
        words.append((m.group(), left + m.start() * per, left + m.end() * per))
    return mac.TextLine(text, left, top, right, bottom, words)


def triple_cases() -> list:
    """select_text on made-up readings: (name, shot, answers, the words pick_words picks of the
    title: None (not asked: the whole line), "whole", "some" or "none", and what must happen:
    "triple" or "drag"). A YouTube watch page in a browser as wide as the screen: the
    player's time above the title, the channel row below it."""
    def shot(app="Safari", title=(0.0087, 0.186), window=(0.0, 0.03, 1.0, 1.0), extra=(), elements=()):
        lines = [tline("0:07 / 2:36", 0.045, 0.760, 0.095, 0.778),
                 tline(TITLE, title[0], 0.8013, title[1], 0.8259),
                 tline("NASA •", 0.040, 0.842, 0.075, 0.858), *extra]
        els = [mac.Element("link", "NASA", 0.039, 0.838, 0.076, 0.862), *elements]
        return mac.Shot(None, "", TW, TH, (0, 0, TW, TH), lines, els, app=app, window=window)

    def ans(name: str, part: float) -> dict:
        sure = {"type": "choice", "choice": name, "confidence": 0.97}
        return {"select_from": sure, "select_to": sure,
                "select_part": {"type": "noul", "noul": part}}
    t = f"{TITLE} (text)"
    second = tline("Streamed live on 20 July 1969", 0.0087, 0.8285, 0.17, 0.8531)
    return [
        ("browser, whole line", shot(), ans(t, 0.0), None, "triple"),
        ("browser, words: the whole line", shot(), ans(t, 0.59), "whole", "triple"),
        ("browser, words: none, so the whole line", shot(), ans(t, 0.59), "none", "triple"),
        ("browser, window not at the screen's edge", shot(title=(0.3087, 0.486), window=(0.3, 0.03, 1.0, 1.0)),
         ans(t, 0.0), None, "triple"),
        ("TextEdit, whole line", shot(app="TextEdit"), ans(t, 0.0), None, "drag"),
        ("TextEdit, words: the whole line", shot(app="TextEdit"), ans(t, 0.59), "whole", "drag"),
        ("browser, far from the window's edge", shot(title=(0.3087, 0.486)), ans(t, 0.0), None, "drag"),
        ("browser, far from the window's edge, words", shot(title=(0.3087, 0.486)), ans(t, 0.59), "whole", "drag"),
        ("browser, some words", shot(), ans(t, 0.59), "some", "drag"),
        ("browser, a line of a two-line block", shot(extra=[second]), ans(t, 0.0), None, "drag"),
        ("browser, a line of a two-line block, words", shot(extra=[second]), ans(t, 0.59), "whole", "drag"),
        ("browser, every word in a link", shot(elements=[mac.Element("link", "", 0.0, 0.795, 0.19, 0.832)]),
         ans(t, 0.0), None, "drag"),
        ("browser, the middle words in a link",  # «Landing on»: the triple-click goes on «11:»
         shot(elements=[mac.Element("link", "", 0.07, 0.795, 0.14, 0.832)]), ans(t, 0.0), None, "triple"),
        ("browser, a short line inside the edge zone",
         shot(extra=[tline("Home", 0.0087, 0.10, 0.0306, 0.12)]), ans("Home (text)", 0.0), None, "drag"),
    ]


class Recorder:
    """Stands in for mac_actions in a Brain: notes the click or drag, does nothing. `end`: how far
    its page can be scrolled, in heights of the screen."""
    def __init__(self, end: float = 0.0):
        self.did, self.page, self.end = [], 0.0, end

    def scroll_by(self, shot, fx, fy, right, down):
        self.page = min(max(self.page + down, 0.0), self.end)

    def click(self, shot, fx, fy, button="left", count=1):
        self.did.append(("click", count, (fx, fy)))
        return "clicked"

    def drag(self, shot, start, end, slow=False):
        self.did.append(("drag", tuple(start), tuple(end)))
        return "dragged"


def run_plan(shot, a: dict, got) -> tuple:
    """agent.Brain.plan's select_text on made-up answers, pick_words picking `got` of the title
    (see triple_cases) -> (what the stand-in Mac was asked to do, key, marks, desc)."""
    brain = agent.Brain.__new__(agent.Brain)  # no Jev, no apps: plan only needs a Mac
    brain.mac = Recorder()

    def pick_words(command, steps, shot, rows, starts, ends, marks):
        i = next(i for i, r in enumerate(rows) if r.text == TITLE)
        return None if got == "none" else ((i, 0, 0), (i, 5, 4)) if got == "whole" else ((i, 2, 0), (i, 5, 4))
    brain.pick_words = pick_words
    do, key, marks, desc = brain.plan("select_text", a, "Pause it and copy the title", [], shot)
    if callable(do):
        do()
    return brain.mac.did, key, marks, desc


def triples(count: collections.Counter, misses: list) -> None:
    """A one-line title in a browser, whose drag would press at the page's left edge (where a
    swipe-in menu can open, as YouTube's does), is selected with a triple-click on a word near
    the line's middle, inside the window, past the edge zone and off links and buttons; every
    other selection is the drag as before."""
    for name, shot, a, got, want in triple_cases():
        did, key, marks, desc = run_plan(shot, a, got)
        title = next(t for t in shot.lines if t.text == TITLE)
        why = ""
        if len(did) != 1:
            why = f"did {did}"
        elif want == "drag":
            if did[0][0] != "drag":
                why = f"not a drag: {did[0]}"
        elif did[0][:2] != ("click", 3):
            why = f"not a triple-click: {did[0]}"
        else:
            x, y = did[0][2]
            w = shot.window
            words = [(wl + wr) / 2 for _, wl, wr in title.words]
            mid = (title.left + title.right) / 2
            fine = [c for c in words if (c - w[0]) * TW > agent.EDGE_PT and not any(
                e.left <= c <= e.right and e.top <= y <= e.bottom for e in shot.elements)]
            if not (title.top <= y <= title.bottom and x in words):
                why = f"not on a word of the title: {(x, y)}"
            elif (x - w[0]) * TW <= agent.EDGE_PT:
                why = f"in the edge zone: {(x - w[0]) * TW:.0f} pt from the window's edge"
            elif any(e.left <= x <= e.right and e.top <= y <= e.bottom for e in shot.elements):
                why = "on a link or button"
            elif abs(x - mid) > min(abs(c - mid) for c in fine) + 1e-9:
                why = "not the word nearest the line's middle"
            elif ("triple-click" not in " ".join(marks.get("atoms") or []) or marks.get("text") is None
                  or tuple(marks.get("point") or ()) != (x, y)):
                why = f"marks: {marks}"
            elif got is None and (key[0] != "select_text" or desc != f"select «{TITLE}»"):
                why = f"key {key}, desc {desc!r}"
        count["triple: ok" if not why else "triple: wrong"] += 1
        if why:
            misses.append(f"triple: {name}: wants a {want}, {why}")


def article() -> dict[str, list]:
    """A made-up article as text recognition reads one: its parts, each a list of lines. A line
    with raised [5]s reads up to twice as high as its neighbours, a short one without tall
    letters lower; the steps between the lines are even."""
    def part(left: float, y: float, step: float, *rows: tuple) -> list:
        return [tline(text, left / TW, (y + i * step - high / 2) / TH, (left + 7.2 * len(text)) / TW,
                      (y + i * step + high / 2) / TH) for i, (text, high) in enumerate(rows)]
    return {
        "title": part(262.7, 227, 0, ("Point Lighthouse", 32.6)),
        "tabs": part(264.9, 260, 0, ("Article Talk", 12.8)),
        "from": part(264.9, 298, 0, ("From the open encyclopedia of lighthouses", 15.2)),
        "note": part(290.6, 340, 25.6, ("This article is about the lighthouse on the cape. For the village", 19.2),
                     ("near it, see Point (village).", 19.2)),
        "first": part(262.8, 400, 25.6,
                      ("Point Lighthouse stands on the northern cape of the island and has", 15.0),
                      ("guided ships since 1874.[1] It was built of grey granite in two years", 21.5),
                      ("by a crew of forty.[2][3] Its lamp is seen from thirty kilometres away", 36.8),
                      ("on clear nights.[4]", 19.2)),
        "second": part(262.8, 518, 25.6,
                       ("The keepers lived in the tower until 1962, when the lamp was made to", 23.7),
                       ("run by itself. Their rooms are now a museum, with the old lens and the", 23.5),
                       ("logs.", 15.3)),
        "list": part(276.0, 610, 0, ("• The ferry leaves the harbour every hour in the summer and twice", 17.1))
        + part(290.0, 635.6, 0, ("a day in the winter, unless the sea is too rough for it to land.", 17.1)),
        "third": part(262.8, 676, 0, ("The museum is open from May to September.", 17.2)),
        "table": part(1010.0, 400, 25.6, ("Height", 15.0), ("Built", 14.9), ("First lit", 15.1), ("Range", 14.8))}


def places(count: collections.Counter, misses: list) -> None:
    """Paragraphs and sentences the user names by their place in the text."""
    def check(name: str, ok: bool, why="") -> None:
        count["places: ok" if ok else "places: wrong"] += 1
        if not ok:
            misses.append(f"places: {name}: {why}")
    parts = article()

    def shot(app="Safari", elements=()):
        return mac.Shot(None, "", TW, TH, (0, 0, TW, TH), [x for p in parts.values() for x in p],
                        list(elements), app=app, window=(0.1, 0.03, 0.9, 1.0))

    def starts(lines) -> list:
        return [x.text[:20] for x in lines]
    blocks = {b[0].text: b for b in agent.paragraphs(shot().lines)}
    for name in ("first", "second", "note"):
        got = blocks.get(parts[name][0].text, [])
        check(f"the lines of the {name}", got == parts[name], starts(got))
    check("the title alone", parts["title"][0].text not in blocks, blocks.keys())
    main = [t.line for t in agent.main_text(shot())]
    check("the main text", main == [parts[k][0] for k in ("first", "second", "third")], starts(main))
    page = agent.running_text(shot().lines[:-4])  # all but the table: the text the words are picked from
    check("a title on a line of its own", page.startswith("Point Lighthouse\nArticle Talk\nFrom the open"), page[:80])
    check("the sentences run together", all(x in page for x in (
        "granite in two years by a crew", "seen from thirty kilometres away on clear", "lens and the logs. ")), page)
    plan = [tline(t, 40.6 / TW, (158 + 38 * i) / TH, (40.6 + 15 * len(t)) / TW, (186 + 38 * i) / TH) for i, t in enumerate(
        ("Pizza night", "Saturday at 7, four of us, and Sam brings the drinks and the", "ice cream"))]
    check("a title as big as its text", agent.running_text(plan) == f"{plan[0].text}\n{plan[1].text} {plan[2].text}",
          agent.running_text(plan))
    check("no main text in a list", agent.main_text(mac.Shot(
        None, "", TW, TH, (0, 0, TW, TH), parts["title"] + parts["list"] + parts["table"])) == [], "some")

    def ans(place: str, sure: float, part=0.0, sentence="none", own="note") -> dict:
        """The model's answers: the place the user's words name, and its own pick of the line."""
        name = max((bool(t.last), n) for n, t in agent.targets(shot()).items() if t.line is parts[own][0])[1]

        def choice(x: str, p: float) -> dict:
            return {"type": "choice", "choice": x, "confidence": p, "probabilities": {x: p}}
        return {"select_from": choice(name, 0.8), "select_to": choice(name, 0.8),
                "select_part": {"type": "noul", "noul": part}, "select_place": choice(place, sure),
                "select_sentence": choice(sentence, 0.9)}
    link = mac.Element("link", "", 262 / TW, 505 / TH, 560 / TW, 531 / TH)
    for name, screen, a, want in (  # want: the part selected whole, or the lines the words are in
            ("the second paragraph", shot(), ans("the second paragraph", 0.9), ("triple", "second")),
            ("the second paragraph, its middle a link", shot(elements=[link]), ans("the second paragraph", 0.9),
             ("triple", "second")),
            ("the second paragraph, in TextEdit", shot(app="TextEdit"), ans("the second paragraph", 0.9),
             ("drag", "second")),
            ("the first paragraph", shot(), ans("the first paragraph", 0.9), ("triple", "first")),
            ("the last paragraph, one line", shot(), ans("the last paragraph", 0.9), ("drag", "third")),
            ("not sure of the place: the model's own pick", shot(), ans("the second paragraph", 0.5), ("triple", "note")),
            ("a place that isn't there: its own pick", shot(), ans("the fifth paragraph", 0.9, own="first"),
             ("triple", "first")),
            ("no place named: its own pick", shot(), ans("none", 0.9, own="second"), ("triple", "second")),
            ("the second sentence", shot(), ans(agent.A_SENTENCE, 0.9, 0.9, "the second sentence"),
             ("words", ["first", "second"], "the second sentence")),
            ("the second sentence, though not called some words", shot(),
             ans(agent.A_SENTENCE, 0.9, 0.0, "the second sentence"), ("words", ["first", "second"], "the second sentence")),
            ("the last sentence of the first paragraph", shot(), ans("the first paragraph", 0.9, 0.9, "the last sentence"),
             ("words", ["first"], "the last sentence")),
            ("a name in the second paragraph", shot(), ans("the second paragraph", 0.9, 0.9, "only some words of a sentence"),
             ("words", ["second"], None))):
        brain, asked = agent.Brain.__new__(agent.Brain), []
        brain.mac, brain.look = Recorder(), lambda fresh=False, screen=screen: screen
        brain.pick_words = lambda command, steps, shot, rows, starts, ends, marks: asked.append(
            (rows, marks.get("sentence")))
        do, _, marks, desc = brain.plan("select_text", a, "Copy it", [], screen)
        do()
        did = brain.mac.did[0]
        if want[0] == "words":
            rows = [x for k in want[1] for x in parts[k]]
            got = asked[0][0] if asked else []
            ok = bool(asked) and got[:len(rows)] == rows[:len(got)] and asked[0][1] == want[2] \
                and got[0] is rows[0] and (len(want[1]) > 1 or got == rows)
            check(name, ok, (starts(got), asked and asked[0][1]))
            continue
        lines = parts[want[1]]
        if want[0] == "triple":
            x, y = did[2] if did[0] == "click" else (0, 0)
            ok = did[:2] == ("click", 3) and lines[0].top <= y <= lines[0].bottom \
                and any(wl < x < wr for _, wl, wr in lines[0].words) \
                and not any(e.left <= x <= e.right and e.top <= y <= e.bottom for e in screen.elements)
        else:
            ok = did[0] == "drag" and abs(did[1][1] - lines[0].center[1]) < 0.01 \
                and abs(did[2][1] - lines[-1].center[1]) < 0.01
        check(name, ok and not asked, (did, desc))
    # a date in the first paragraph, the answer torn between two of its lines and all of it: no
    # share is enough by itself, together they are, and the words are looked for in all its lines
    screen, asked, first = shot(), [], parts["first"]
    mine = [(n, t) for n, t in agent.targets(screen).items() if t.line in first]
    torn = {next(n for n, t in mine if t.line is first[2]): 0.3, next(n for n, t in mine if t.last): 0.2,
            next(n for n, t in mine if t.line is first[0] and not t.last): 0.2}
    a = {**ans("none", 0.9, 0.9), **{k: {"type": "choice", "choice": next(iter(torn)), "confidence": 0.3,
                                         "probabilities": torn} for k in ("select_from", "select_to")}}
    sure = agent.picked_line(a, "select_from", screen)[1]
    check("some words, their paragraph's lines torn", abs(sure - 0.7) < 1e-6, sure)
    brain = agent.Brain.__new__(agent.Brain)
    brain.mac, brain.look = Recorder(), lambda fresh=False: screen
    brain.pick_words = lambda command, steps, shot, rows, starts, ends, marks: asked.append(rows)
    brain.plan("select_text", a, "Copy the year it was built", [], screen)[0]()
    check("looked for in the whole paragraph", bool(asked) and asked[0][:4] == first, asked and starts(asked[0]))
    sure = agent.picked_line({**a, "select_part": {"type": "noul", "noul": 0.1}}, "select_from", screen)[1]
    check("a whole line: each for itself", sure == 0.3, sure)


def links(count: collections.Counter, misses: list) -> None:
    """Links in the text: its paragraphs stay whole, and no selection is pressed on one."""
    def check(name: str, ok: bool, why="") -> None:
        count["links: ok" if ok else "links: wrong"] += 1
        if not ok:
            misses.append(f"links: {name}: {why}")
    parts = article()
    first, second = parts["first"], parts["second"]

    def link(line, words: str, last=None) -> mac.Element:
        """A link on these words of a line; `last`: it goes on in that one."""
        at = line.text.index(words)
        k = len(line.text[:at].split())
        ws = line.words[k:k + len(words.split())]
        return mac.Element("link", words, *((min(line.left, last.left), line.top, max(line.right, last.right),
                                             last.bottom) if last else (ws[0][1], line.top, ws[-1][2], line.bottom)))

    def shot(*elements) -> mac.Shot:
        return mac.Shot(None, "", TW, TH, (0, 0, TW, TH), [x for p in parts.values() for x in p],
                        list(elements), app="Safari", window=(0.1, 0.03, 0.9, 1.0))
    tabs = parts["tabs"][0]
    menu = [link(tabs, "Article"), link(tabs, "Talk")]
    for name, at in (("in the middle of a line", [link(first[1], "It was")]),
                     ("a whole line", [link(second[1], second[1].text)]),
                     ("on two lines", [link(first[0], "Point Lighthouse", last=first[1])]),
                     ("in most lines", [link(first[0], "on the northern"), link(first[1], "It was"),
                                        link(first[2], "Its lamp"), link(second[0], "until 1962,"),
                                        link(second[1], "are now")])):
        s = shot(*menu, *at)
        got = [(t.line, t.last) for t in agent.main_text(s)]
        check(f"{name}: the paragraphs", got == [(first[0], first[-1]), (second[0], second[-1]), (parts["third"][0], None)],
              [(a.text[:20], b and b.text[:20]) for a, b in got])
        check(f"{name}: the links of a menu name it", not any(
            t.line is tabs for t in agent.targets(s).values()), "its line is text")
    y0, y1 = first[0].center[1], first[1].center[1]
    start, end = (first[0].left + 1 / TW, y0), (first[1].words[3][2], y1)  # to «1874.[1]»
    after = mac.Element("link", "[1]", end[0] - 1 / TW, first[1].top, end[0] + 14 / TW, first[1].bottom)
    ship = link(first[1], "ships since")
    for name, at, p, q, want in (
            ("no link", [], start, end, "as it is"),
            ("starts on a link", [link(first[0], "Point Lighthouse")], start, end, "back"),
            ("the link goes on in the next line", [link(first[0], "Point Lighthouse", last=first[1])], start, end, "back"),
            ("starts on a link, and one begins at its end", [link(first[0], "Point Lighthouse"), after], start, end, "back"),
            ("a link begins where it starts", [ship], (ship.left + 1 / TW, y1), end, "as it is"),
            ("inside a link", [link(first[1], first[1].text)], (first[1].left + 1 / TW, y1), end, "as it is")):
        a, b = agent.off_links(shot(*at), first, p, q)
        back = b[1] == p[1] and abs(b[0] - p[0]) < 1e-9 and abs(a[0] - q[0]) < 4 / TW
        check(f"{name}: the drag", (back if want == "back" else abs(a[0] - p[0]) < 4 / TW and b == q)
              and (name == "inside a link" or not any(e.left <= a[0] <= e.right and e.top <= a[1] <= e.bottom
                                                      and "goes on" not in name for e in at)), (a, b, p, q))


# how seven paragraphs begin, each of them eight lines long
BEGINNINGS = ["The first keeper came to the tower in the spring of 1874, with a family",
              "Storms broke the lamp twice in its early years, and each time the whole",
              "In 1901 a telegraph line reached the cape, and ships could be announced",
              "During the war the light stayed dark for four years, and only a small",
              "Electric light replaced the oil lamp in 1931, so that one keeper could",
              "Nobody has lived in the tower since 1962, but a group of friends looks",
              "Today some twenty thousand people a year climb the two hundred steps to"]


def further(count: collections.Counter, misses: list) -> None:
    """A long article under a banner that asks for donations: only its first two lines are in view."""
    def check(name: str, ok: bool, why="") -> None:
        count["further: ok" if ok else "further: wrong"] += 1
        if not ok:
            misses.append(f"further: {name}: {why}")

    def block(y: float, first: str, n: int) -> list:
        rows = [first, *["and so the light was kept burning for all the ships that passed the cape"] * (n - 1)]
        return [(262.8, y + 25.6 * i, text) for i, text in enumerate(rows)]
    banner = [*block(200, "Thank you for visiting this encyclopedia today. This year most of you may", 6),
              *block(380, "Like public libraries we exist to serve everyone, and not to make a profit", 6)]
    page = [*banner, *(x for k, b in enumerate(BEGINNINGS) for x in block(880 + 225 * k, b, 8))]
    top, end = 860 / TH, (880 + 225 * 7 + 60 - TH) / TH  # of the main part; how far it scrolls

    def look(mac_, main=True):
        lines = [tline(t, x / TW, y / TH - mac_.page, (x + 7.2 * len(t)) / TW, (y + 19) / TH - mac_.page)
                 for x, y, t in page if 0.12 < y / TH - mac_.page < 0.98]
        els = [mac.Element("link", "Edit", 0.8, 0.13, 0.83, 0.15)]
        if main:
            els.insert(0, mac.Element(mac.MAIN_PART, "", 0.17, max(top - mac_.page, 0.0), 0.97, 1.0))
        return SimpleNamespace(
            ui_elements=lambda budget, limit: els, read_text=lambda full: lines, menu_items=lambda max_age=0.0: [],
            screenshot=lambda: mac.Shot(None, "", TW, TH, (0, 0, TW, TH)), frontmost_app=lambda: "Safari",
            focused_field=lambda: "", app_context=lambda: {"window_frame": (0.0, 0.03, 1.0, 1.0)})

    def brain(main=True, end=end) -> agent.Brain:
        b = agent.Brain.__new__(agent.Brain)
        b.mac, b.workers = Recorder(end), ThreadPoolExecutor(4)

        def see(fresh=False):  # with the agent's own look, on what the made-up page shows now
            real, b.mac = b.mac, look(b.mac, main)
            try:
                return agent.Brain.look(b)
            finally:
                b.mac = real
        b.look = see
        return b

    def asked_for(place: str) -> dict:
        none = {"type": "choice", "choice": "none", "confidence": 0.9, "probabilities": {"none": 0.9}}
        return {"select_from": none, "select_to": none, "select_sentence": none, "select_part": {"type": "noul", "noul": 0.1},
                "select_place": {"type": "choice", "choice": place, "confidence": 0.95, "probabilities": {place: 0.95}}}

    def begins(t) -> str:
        return " ".join(t.line.text.split()[:3])
    b = brain()
    shot = b.look()
    check("the main part isn't a thing to click", (shot.main, [e.role for e in shot.elements])
          == ((0.17, top, 0.97, 1.0), ["link"]), (shot.main, shot.elements))
    check("a banner isn't the main text", [begins(t) for t in agent.main_text(shot)] == ["The first keeper"],
          agent.main_text(shot))
    check("a page that doesn't say: the most text", begins(agent.main_text(brain(False).look())[0]) == "Thank you for",
          agent.main_text(brain(False).look()))
    shot = b.look()
    shot.main = (0.0, 0.0, 1.0, 0.1)
    check("a main part without text: all of it counts", len(agent.main_text(shot)) == 3, agent.main_text(shot))
    for name, n in (("first", 0), ("second", 1), ("fifth", 4), ("seventh", 6)):
        b, a = brain(), asked_for(f"the {name} paragraph")
        shot = b.look()
        check(f"sure what to do about the {name}", agent.support(a, "select_text", shot) > 0.9, agent.support(a, "select_text", shot))
        do, _, marks, desc = b.plan("select_text", a, "Copy it", [], shot)
        result, did = do(), b.mac.did
        y = (880 + 225 * n) / TH - b.mac.page
        check(f"the {name} paragraph", len(did) == 1 and did[0][:2] == ("click", 3) and y < did[0][2][1] < y + 19 / TH
              and " ".join(BEGINNINGS[n].split()[:4]) in marks.get("desc", desc), (result, did, y, marks.get("desc", desc)))
    b = brain()
    result = b.plan("select_text", asked_for("the ninth paragraph"), "Copy it", [], b.look())[0]()
    check("one that isn't there", (result, b.mac.did) == ("stopped: there is no ninth paragraph", []), (result, b.mac.did))
    shot = brain().look()
    for said, place, scroll, select, want in (("copy the fifth", "fifth", 0.58, 0.35, "select_text"),
                                              ("scroll to the fifth", "fifth", 0.86, 0.02, "scroll"),
                                              ("copy the first", "first", 0.58, 0.35, "scroll")):
        a = {**asked_for(f"the {place} paragraph"), "action": {"type": "choice", "choice": "scroll", "probabilities": {
            "scroll": scroll, "select_text": select}}}
        probs = agent.action_probs(a, {}, shot)
        check(f"scrolling is the way to it: {said}", max(probs, key=probs.get) == want, probs)
    # a paragraph with more words than one question can offer
    words = [*["The keepers wrote down the wind and the height of the waves, day after day, and"] * 26,
             "ships passed. Nobody reads it today."]
    shot = mac.Shot(None, "", TW, TH, (0, 0, TW, TH), [
        tline(t, 262.8 / TW, (130 + 25.6 * i) / TH, (262.8 + 7.2 * len(t)) / TW, (149 + 25.6 * i) / TH)
        for i, t in enumerate(words)], [], app="Safari", window=(0.0, 0.03, 1.0, 1.0))
    for which, at in ((agent.LAST_SENTENCE, 26), ("the first sentence", 0)):
        b, seen = brain(), {}
        b.pick_words = lambda command, steps, shot, rows, starts, ends, marks: seen.update(starts=starts, ends=ends)
        a = {**asked_for("the first paragraph"), "select_part": {"type": "noul", "noul": 0.9}, "select_sentence": {
            "type": "choice", "choice": which, "confidence": 0.95, "probabilities": {which: 0.95}}}
        b.plan("select_text", a, "Copy it", [], shot)[0]()
        offered = [{at_[0] for at_ in seen[k].values()} for k in ("starts", "ends")] if seen else []
        check(f"{which} of a very long paragraph", len(offered) == 2 and all(at in x for x in offered)
              and max(len(seen["starts"]), len(seen["ends"])) <= 254, [sorted(x) for x in offered])


def main_part(count: collections.Counter, misses: list) -> None:
    """mac_actions.ui_elements on a made-up page with a banner and a main part."""
    class Part(dict):
        __hash__ = object.__hash__

    def part(role: str, box: tuple, *kids, **more) -> Part:
        return Part(AXRole=role, AXPosition=box, AXSize=box, AXChildren=list(kids), **more)
    page = part("AXWebArea", (0, 0.1, 1, 1),
                part("AXGroup", (0, 0.2, 1, 0.6), part("AXButton", (0.4, 0.5, 0.6, 0.55), AXTitle="Donate"),
                     AXSubrole="AXLandmarkRegion"),
                part("AXGroup", (0.2, 0.7, 1, 1), part("AXLink", (0.3, 0.8, 0.4, 0.82), AXTitle="Moon"),
                     AXSubrole="AXLandmarkMain"))
    app = Part(AXFocusedWindow=part("AXWindow", (0, 0, 1, 1), page))
    new = {"AX": SimpleNamespace(AXUIElementCreateApplication=lambda pid: app), "front_pid": lambda: 1,
           "_wake": lambda app, pid: None, "_get": lambda el, name: (el or {}).get(name),
           "_attrs": lambda el, names: [el.get(n) for n in names], "_frame": lambda pos, size: pos}
    old = {k: getattr(mac, k) for k in new}
    try:
        for k, v in new.items():
            setattr(mac, k, v)
        got = [(e.role, e.label, e.top) for e in mac.ui_elements(5.0)]
    finally:
        for k, v in old.items():
            setattr(mac, k, v)
    ok = got == [("button", "Donate", 0.5), (mac.MAIN_PART, "", 0.7), ("link", "Moon", 0.8)]
    count["main part" if ok else "main part wrong"] += 1
    if not ok:
        misses.append(f"main part: {got}")


def brackets(count: collections.Counter, misses: list) -> None:
    """agent.no_half_brackets: a picked span never keeps one bracket of a pair without the other."""
    for lines, start, end, want in (
            (["Apollo 11 (July 16-24, 1969) was the"], "July", "1969)", "July 16-24, 1969"),
            (["Apollo 11 (July 16-24, 1969) was the"], "(July", "1969", "July 16-24, 1969"),
            (["Apollo 11 (July 16-24, 1969) was the"], "(July", "1969)", "(July 16-24, 1969)"),
            (["Apollo 11 (July 16-24, 1969) was the"], "July", "1969", "July 16-24, 1969"),
            (["Apollo 11 (July 16-24, 1969) was the"], "1969)", "the", "1969) was the"),
            (["Apollo 11 (July 16-24, 1969) was the"], "Apollo", "1969", "Apollo 11 (July 16-24, 1969)"),
            (["Apollo 11 (July 16-24, 1969) was the"], "July", "was", "(July 16-24, 1969) was"),
            (["landed in the (Mare", "Tranquillitatis) on July 20"], "(Mare", "Tranquillitatis)",
             "(Mare Tranquillitatis)"),
            (["landed in the (Mare", "Tranquillitatis) on July 20"], "Mare", "Tranquillitatis)",
             "Mare Tranquillitatis"),
            (["call f(x) twice"], "f(x)", "f(x)", "f(x)"),
            (["see [1] below"], "1", "1]", "1")):
        rows = [SimpleNamespace(text=t, words=[(w, 0.0, 0.0) for w in t.split()]) for t in lines]
        at = [(ri, k, w) for ri, t in enumerate(rows) for k, (w, _, _) in enumerate(t.words)]
        r0, k0, w0 = next(x for x in at if start in x[2])
        r1, k1, w1 = next(x for x in at if end in x[2] and x[:2] >= (r0, k0))
        a, b = agent.no_half_brackets(
            rows, ((r0, k0, w0.index(start)), (r1, k1, w1.index(end) + len(end))))
        ws = [w for ri, k, w in at if a[:2] <= (ri, k) <= b[:2]]
        cut = len(ws[-1]) - b[2]
        got = " ".join(ws)[a[2]:]
        got = got[:len(got) - cut]
        count["brackets" if got == want else "brackets wrong"] += 1
        if got != want:
            misses.append(f"brackets: {start!r} to {end!r} gives {got!r}, not {want!r}")


def snippets(count: collections.Counter, misses: list) -> None:
    """agent._pick_words with a stand-in for Jev: a start and an end that don't go together are
    settled by its choice among whole selections; when that request fails, the likeliest stays."""
    text = ["see Apollo 11 (disambiguation).", "Apollo 11 (July 16-24, 1969) was the American"]
    rows = [tline(t, 0.1, 0.1 + 0.03 * i, 0.1 + 0.006 * len(t), 0.12 + 0.03 * i) for i, t in enumerate(text)]
    starts, ends = agent.word_marks(rows)

    def label(marks: dict, *mark) -> str:
        return next(k for k, v in marks.items() if v == mark)
    first = {"select_start": {"type": "choice", "confidence": 0.64, "choice": label(starts, 1, 2, 0), "probabilities": {
                 label(starts, 1, 2, 0): 0.64, label(starts, 1, 0, 0): 0.2}},
             "select_end": {"type": "choice", "confidence": 0.28, "choice": label(ends, 1, 7, 8), "probabilities": {
                 label(ends, 1, 7, 8): 0.28, label(ends, 1, 4, 5): 0.22, label(ends, 1, 4, 4): 0.2}}}
    for name, second, want in (
            ("settled", "(July 16-24, 1969)", "(July 16-24, 1969)"),
            ("none of them", "none", "(July 16-24, 1969) was the American"),
            ("the request fails", None, "(July 16-24, 1969) was the American")):
        asked = []

        def ask(state, questions, images=None):
            asked.append(questions)
            if len(asked) == 1:
                return first
            if second is None:
                raise agent.decide.DecisionError("made up")
            assert second in questions["select_exact"]["criteria"], questions
            return {"select_exact": {"type": "choice", "choice": second, "confidence": 0.9}}
        me = SimpleNamespace(jev=SimpleNamespace(ask=ask, last_ms=1.0),
                             memory=SimpleNamespace(summary=lambda shot: "none"))
        kind = next(c for c in vars(agent).values() if isinstance(c, type) and hasattr(c, "_pick_words"))
        span = kind._pick_words(me, "copy the dates", [], SimpleNamespace(app="Safari", context={}),
                                rows, starts, ends, {}, "lines")
        got = agent.span_text(rows, span)
        ok = got == want and len(asked) == 2
        count["snippets" if ok else "snippets wrong"] += 1
        if not ok:
            misses.append(f"snippets, {name}: {got!r}, not {want!r} ({len(asked)} requests)")


def caret(line, x0: float, fx: float) -> int:
    """The place between characters a press at fx (a fraction of the screen's width) goes to."""
    pos = (fx * PW - x0) * S
    return 0 if pos <= 0 else CoreText.CTLineGetStringIndexForPosition(line, Quartz.CGPointMake(pos, 0))


def ocr_line(lines: list, x0: float, base: float, size: float):
    near = [t for t in lines if t.top * PH <= base <= t.bottom * PH + size * 0.4]
    return min(near, key=lambda t: abs(t.left * PW - x0)) if near else None


def miss(got: int, want: int, start: bool) -> str:
    if got == want:
        return "ok"
    before = got < want
    return "takes a mark" if before == start else "drops a letter"


def main() -> int:
    verbose = "--verbose" in sys.argv
    count: collections.Counter = collections.Counter()
    misses: list[str] = []
    aspect = PW / PH
    for font, size in FONTS:
        step = max(30.0, size * 2.0)
        specs = [(text, font, size, 60.0, 50.0 + i * step) for i, (text, _) in enumerate(TEXTS)]
        extra = []  # (text, word, mark, word index, start?)
        for wd in WORDS:
            for m in ENDS:
                extra += [(f"We meet at the {wd}{m} then we go", wd, m, 4, False),
                          (f"We meet at the {wd}{m}", wd, m, 4, False)]
            for m in STARTS:
                extra += [(f"We meet {m}{wd} then we go", wd, m, 2, True),
                          (f"{m}{wd} then we go home", wd, m, 0, True)]
        per = int((PH - 60 - len(specs) * step) // step)
        for page in range(0, len(extra), per):
            chunk = extra[page:page + per]
            y0 = 50.0 + len(specs) * step
            img, drawn = draw(specs + [(e[0], font, size, 60.0, y0 + i * step) for i, e in enumerate(chunk)])
            lines = mac.read_text(img)
            if page == 0:  # the sentences: spans and whole lines
                for (text, spans), (ctline, x0, base) in zip(TEXTS, drawn):
                    t = ocr_line(lines, x0, base, size)
                    words = [(m.group(), m.start()) for m in re.finditer(r"\S+", text)]
                    if t is None or len(agent.row_words(t)) != len(words):
                        count["not read as written"] += 1
                        continue
                    ws = agent.row_words(t)
                    for k0, k1, strip0, strip1 in spans:
                        cut0 = agent._core(ws[k0][0])[0] if strip0 else 0
                        cut1 = agent._core(ws[k1][0])[1] if strip1 else len(ws[k1][0])
                        want0 = words[k0][1] + (agent._core(words[k0][0])[0] if strip0 else 0)
                        want1 = words[k1][1] + (agent._core(words[k1][0])[1] if strip1 else len(words[k1][0]))
                        p = agent.word_point(lines, [t], (0, k0, cut0), False, aspect, img)
                        q = agent.word_point(lines, [t], (0, k1, cut1), True, aspect, img)
                        g0, g1 = caret(ctline, x0, p[0]), caret(ctline, x0, q[0])
                        for kind in {miss(g0, want0, True), miss(g1, want1, False)} - {"ok"} or {"ok"}:
                            count[kind] += 1
                            if kind != "ok":
                                misses.append(f"{kind}: {font} {size} {text[want0:want1]!r} -> {text[g0:g1]!r}")
                    s = agent.drag_x(lines, t, 0, False, aspect, img)
                    e = agent.drag_x(lines, t, len(ws) - 1, True, aspect, img)
                    beside = s * PW < x0  # left of the first letter: outside its paragraph
                    count["pressed beside a line" if beside else "pressed on its first letter"] += 1
                    if beside:
                        misses.append(f"pressed {x0 - s * PW:.1f} pt beside a line: {font} {size} {text[:40]!r}")
                    whole = (caret(ctline, x0, s), caret(ctline, x0, e)) == (0, len(text))
                    count["whole line" if whole else "whole line missed"] += 1
                    if not whole:
                        misses.append(f"whole line missed: {font} {size} {text[:40]!r}")
            for (text, wd, m, k, start), (ctline, x0, base) in zip(chunk, drawn[len(specs):]):
                t = ocr_line(lines, x0, base, size)
                if t is None or len(agent.row_words(t)) != len(text.split()):
                    count["not read as written"] += 1
                    continue
                w = agent.row_words(t)[k][0]
                cut = agent._core(w)[0 if start else 1]
                if cut == (0 if start else len(w)):
                    count["not read as written"] += 1  # the mark wasn't read
                    continue
                p = agent.word_point(lines, [t], (0, k, cut), not start, aspect, img)
                got = caret(ctline, x0, p[0])
                want = text.index(wd) + (0 if start else len(wd))
                kind = miss(got, want, start)
                count[kind] += 1
                if kind != "ok":
                    misses.append(f"{kind}: {font} {size} {text!r} at {text[:got]!r}|")
        chips(font, size, aspect, count, misses)
    triples(count, misses)
    places(count, misses)
    links(count, misses)
    further(count, misses)
    main_part(count, misses)
    brackets(count, misses)
    snippets(count, misses)
    T = {"Apollo 11 - YouTube (tab)": agent.Target("t", "tab", (0.5, 0.08, 0.9, 0.12)),
         "Apollo 11 - YouTube (text)": agent.Target("a", "text", (0.55, 0.09, 0.8, 0.11)),
         "Apollo 11: Landing on the Moon (text)": agent.Target("b", "text", (0.01, 0.8, 0.2, 0.83))}
    ok = agent.selectable(T) == ["Apollo 11: Landing on the Moon (text)"]
    count["a tab's title left out" if ok else "a tab's title offered"] += 1
    if not ok:
        misses.append("a tab's title can be selected")
    print(", ".join(f"{k} {v}" for k, v in sorted(count.items())))
    bad = [x for x in misses if not x.startswith(("takes a mark", "button, takes a mark"))]
    for x in (misses if verbose else bad):
        print("  " + x)
    if bad:
        print(f"{len(bad)} wrong")
        return 1
    print("No letter left out, every whole line whole, no release on a button.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
