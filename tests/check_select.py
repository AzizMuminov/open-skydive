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

    .venv/bin/python tests/check_select.py             # the counts, the failures
    .venv/bin/python tests/check_select.py --verbose   # and each miss
"""

from __future__ import annotations

import collections
import os
import re
import sys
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
    """Stands in for mac_actions in a Brain: notes the click or drag, does nothing."""
    def __init__(self):
        self.did = []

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
    rows = [SimpleNamespace(text=t, words=[(w, 0.0, 0.0) for w in t.split()]) for t in text]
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
