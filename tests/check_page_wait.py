"""The wait for a web page before the next look (agent.Brain.await_page), without your screen.

A stand-in for the agent's walk gives made-up reads of the front window's elements as a page
comes in, by the time since the wait began (a read takes a little time, as a real one does).
The wait must end only once the page has come and stopped changing, at most PAGE_WAIT:

- a search just opened in a new tab whose page can't be read yet: only the menu bar comes, as
  in a real take 1.6 s after a Google search, then the page: wait for it, not the whole time;
- the same, but the browser's toolbar is read before its page, and the look before had no
  toolbar (its walk stopped inside the long page before): the toolbar isn't the page;
- a new tab whose page is there at the first read, loading or not: end at once;
- a new tab whose page never comes: give up at PAGE_WAIT;
- a link in the same tab: the old page stays until the new one comes.

And between two commands of one sentence ("open YouTube and find ..."): the second waits for the
page the first one opened, and doesn't wait when the first one opened none.

No decision model, nothing on the screen.

    .venv/bin/python tests/check_page_wait.py
"""
import os
import sys
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import agent  # noqa: E402
from mac_actions import Element  # noqa: E402


def things(pairs: list, top: float) -> list:
    return [Element(role, label, 0.1, top + 0.03 * i, 0.4, top + 0.03 * i + 0.02)
            for i, (role, label) in enumerate(pairs)]


MENU = things([("menu", m) for m in ("Safari", "File", "Edit", "View", "History",
                                      "Bookmarks", "Window", "Help")], 0.0)
TOOLBAR = things([("button", "show sidebar"), ("button", "Tab Overview"),
                  ("text field", "Search"), ("button", "Share"), ("button", "New Tab")], 0.05)
STOP = things([("button", "Stop loading this page")], 0.08)
RELOAD = things([("button", "Reload this page")], 0.08)
YOUTUBE = things([("link", "YouTube Home"), ("text field", "Search"), ("button", "Search"),
                  ("link", "Apollo 11: Landing on the Moon"), ("button", "Pause (k)")], 0.2)
GOOGLE = things([("link", "Go to Google home"), ("text field", "Search"),
                 ("link", "Apollo 11 Wikipedia https://en.wikipedia.org › wiki › Apollo_11"),
                 ("link", "Apollo 11 - NASA"), ("link", "Images"), ("link", "Videos")], 0.2)


class Reads:
    """The agent's walk, made up: `reads` is [(from_s, elements, whole), ...], what a read
    returns from that many seconds after the wait began."""

    def __init__(self, reads: list, took: float = 0.05):
        self.reads, self.took, self.t0 = reads, took, time.time()

    def walk(self, budget: float = 0.15, limit: int = 150) -> tuple:
        at = time.time() - self.t0
        time.sleep(self.took)
        _, els, whole = [r for r in self.reads if r[0] <= at][-1]
        return list(els), whole


CASES = [  # name, page before, new tab, reads, (earliest, latest) end in s
    ("search in a new tab, its page late", MENU + YOUTUBE + TOOLBAR + RELOAD, True,
     [(0, MENU, False), (0.8, MENU + GOOGLE + TOOLBAR + RELOAD, False)], (0.8, 1.3)),
    ("new tab, the toolbar read before its page", MENU + YOUTUBE, True,
     [(0, MENU + TOOLBAR + RELOAD, False), (0.8, MENU + GOOGLE + TOOLBAR + RELOAD, False)],
     (0.8, 1.3)),
    ("new tab, its page there at once", MENU + YOUTUBE + TOOLBAR + RELOAD, True,
     [(0, MENU + GOOGLE + TOOLBAR + RELOAD, True)], (0.0, 0.4)),
    ("new tab, its page there but still loading", MENU + YOUTUBE + TOOLBAR + RELOAD, True,
     [(0, MENU + GOOGLE + TOOLBAR + STOP, True)], (0.0, 0.4)),
    ("new tab whose page never comes", MENU + YOUTUBE + TOOLBAR + RELOAD, True,
     [(0, MENU + TOOLBAR + STOP, False)], (agent.PAGE_WAIT - 0.1, agent.PAGE_WAIT + 0.5)),
    ("link in the same tab", MENU + YOUTUBE + TOOLBAR + RELOAD, False,
     [(0, MENU + YOUTUBE + TOOLBAR + RELOAD, True), (0.7, MENU + GOOGLE + TOOLBAR + RELOAD, True)],
     (0.7, 1.3)),
]


def between_commands() -> list[str]:
    """agent.Brain.hear's commands, one after another, with a stand-in for carrying them out:
    what is waited for before the second."""
    wrong = []
    for name, opened, want in (("a website opened first", ("the look before", True), 1),
                               ("nothing opened first", None, 0)):
        waits, ran = [], []

        class Stand(agent.Brain):
            def __init__(self):  # none of the real start-up
                self._to_page = self._after = self.lesson = self.running = None
                self.recent, self.book = [], SimpleNamespace(recall_question=lambda: None)

            def run(self, command, shot=None, first=None, **_):
                ran.append((command, len(waits)))
                self._to_page = opened if command == "open YouTube" else None
                return True

            def await_opened(self, before, opened):
                waits.append((before, opened))
                self._to_page = None
        Stand().run_all(["open YouTube", "find guitar lessons"], None, None)
        if ran != [("open YouTube", 0), ("find guitar lessons", want)] or len(waits) != want:
            wrong.append(f"{name}: ran {ran}, waits {waits}")
    return wrong


def main() -> int:
    bad = 0
    for why in between_commands():
        bad += 1
        print(f"  BAD  between two commands, {why}")
    if not bad:
        print("  ok   between two commands of a sentence: the page opened first is waited for")
    for name, page, new_tab, reads, (lo, hi) in CASES:
        before = SimpleNamespace(elements=page, whole=False)
        stand_in = Reads(reads)
        t = time.time()
        agent.Brain.await_page(stand_in, before, new_tab=new_tab)
        took = time.time() - t
        ok = lo <= took <= hi
        bad += not ok
        print(f"  {'ok  ' if ok else 'BAD '} {name}: ended after {took:.2f} s"
              f" (between {lo:.1f} and {hi:.1f} s)")
    t = time.time()  # after a button that seems to have done nothing it waits for less
    agent.Brain.await_page(Reads([(0, MENU + YOUTUBE, True)]), SimpleNamespace(
        elements=MENU + YOUTUBE, whole=False), most=0.5)
    ok = 0.4 <= time.time() - t <= 0.9
    bad += not ok
    print(f"  {'ok  ' if ok else 'BAD '} a shorter wait for a page that doesn't come: {time.time() - t:.2f} s")
    if bad:
        print(f"{bad} wrong")
        return 1
    print("Every wait ended once its page had come, or at PAGE_WAIT.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
