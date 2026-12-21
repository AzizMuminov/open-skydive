"""Where the agent clicks a link (agent.click_point), without your screen.

A link's outline can hold several lines of text and the empty space beside them. A click in that
space does nothing, so a link with several lines is clicked on its title. No decision model,
nothing on the screen.

    .venv/bin/python tests/check_click.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import agent  # noqa: E402
from mac_actions import TextLine  # noqa: E402

W, H = 1470.0, 956.0  # the points below are on a screen of this size


def line(text: str, left: float, top: float, right: float, bottom: float) -> TextLine:
    return TextLine(text, left / W, top / H, right / W, bottom / H, [])


def target(name: str, kind: str, left: float, top: float, right: float, bottom: float):
    return agent.Target(f"{name} ({kind})", kind, (left / W, top / H, right / W, bottom / H))


SITE = line("Wikipedia", 191, 298, 245, 312)
ADDRESS = line("https://en.wikipedia.org \u203a wiki \u203a Apollo_11", 191, 313, 412, 329)
TITLE = line("Apollo 11", 168, 340, 244, 360)
SNIPPET = line("Apollo 11 (July 16-24, 1969) was the American spaceflight that first landed", 168, 368, 700, 384)
# a Google result as read on a real page: the outline's middle, (290, 329), opened nothing
GOOGLE = target("Apollo 11 Wikipedia https://en.wikipedia.org \u203a wiki \u203a Apollo_11", "link", 168, 298, 412, 360)
HEADLINE = [line("How three people went to the", 100, 200, 400, 220), line("Moon and came back", 100, 224, 290, 244)]

CASES = [  # name, target, the screen's lines, the line it must be clicked on (None: its middle)
    ("a Google result", GOOGLE, [SITE, ADDRESS, TITLE, SNIPPET], TITLE),
    ("the same, its title misread", GOOGLE, [SITE, ADDRESS, line("Apolo 1l", 168, 340, 244, 360)], ADDRESS),
    ("a headline over two lines", target("How three people went to the Moon and came back", "link", 100, 200, 400, 244),
     HEADLINE, HEADLINE[0]),
    ("a link of one line", target("Images", "link", 300, 150, 360, 170), [line("Images", 302, 152, 358, 168)], None),
    ("a picture without text", target("Apollo 11 on the pad", "link", 300, 150, 500, 300), [], None),
    ("a button with two lines", target("Save As...", "button", 300, 150, 400, 200),
     [line("Save", 320, 155, 380, 172), line("As...", 320, 176, 380, 194)], None),
]


def main() -> int:
    bad = 0
    for name, t, lines, on in CASES:
        got = agent.click_point(t, lines)
        want = on.center if on else t.center
        ok = max(abs(a - b) for a, b in zip(got, want)) < 1e-9
        bad += not ok
        where = f"on \u00ab{on.text}\u00bb" if on else "in the middle"
        print(f"  {'ok  ' if ok else 'BAD '} {name}: ({got[0] * W:.0f}, {got[1] * H:.0f}), {where}")
    if bad:
        print(f"{bad} wrong")
        return 1
    print("Links with several lines are clicked on their text, everything else in the middle.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
