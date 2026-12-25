#!/usr/bin/env python3
"""Checks the timing (clock.py): what a moment counts for, that nothing is counted twice or lost,
that other threads aren't added, and what the log and the report say. Offline, no app is touched.

    python tests/check_times.py
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import tempfile
import threading
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import clock  # noqa: E402

BAD = 0
NOW = [100.0]  # the time in here: it only goes on in passes()
clock.time = SimpleNamespace(perf_counter=lambda: NOW[0])


def passes(seconds: float) -> None:
    NOW[0] += seconds


def ok(what: str, right: bool, got: object = "") -> None:
    global BAD
    BAD += not right
    print(f"{'ok  ' if right else 'BAD '} {what}" + ("" if right else f": {got}"))


def same(got: dict, **want: float) -> bool:
    """The same kinds with the same seconds, but for rounding."""
    got = {k: v for k, v in got.items() if abs(v) > 1e-6}
    return got.keys() == want.keys() and all(abs(got[k] - want[k]) < 1e-3 for k in want)


def spans() -> None:
    rows: list[dict] = []
    clock.out = rows.append
    whole = clock.Tally().go()
    with clock.span("said", "do it"):
        clock.lap()
        with clock.span("look") as s:
            passes(3)
            with clock.span("look", "a part of it"):
                passes(2)
            with clock.span("ask"):
                passes(4)
            s.what = "a page"
        first = clock.lap()
        with clock.span("act", "click"):
            passes(1)
        second = clock.lap()
        passes(6)
    whole.stop()
    ok("a request inside of a look counts as a request", same(whole.spent, look=5, ask=4, act=1,
                                                              said=6), whole.spent)
    ok("a part of a look is no other look", same(whole.times, look=1, ask=1, act=1, said=1),
       whole.times)
    ok("all of it adds up", whole.all == 16, whole.all)
    ok("a lap has what happened since the last one", same(first, all=9, look=5, ask=4)
       and same(second, all=1, act=1), (first, second))
    ok("each span is written down when it is over", [(r["kind"], r["in"], r["s"], r["own"])
       for r in rows] == [("look", "look", 2, 2), ("ask", "look", 4, 4), ("look", "said", 9, 3),
                          ("act", "said", 1, 1), ("said", "", 16, 6)]
       and rows[2]["what"] == "a page" and rows[0]["of"] == rows[2]["n"], rows)
    ok("in words, the most first, with the rest", str(whole) == "reading the screen 5.0 s (1 look), "
       "decision model 4.0 s (1 request), mouse and keyboard 1.0 s (1 action), the rest 6.0 s", whole)
    clock.out = None


def a_goal_that_waits() -> None:
    t = clock.Tally().go()
    with clock.span("ask"):
        passes(2)
    t.stop()
    passes(50)  # the person thinks
    with clock.span("ask"):
        passes(7)  # something else
    t.go()
    with clock.span("act"):
        passes(3)
    t.stop()
    t.stop()
    ok("the wait for the person isn't counted", t.all == 5 and same(t.spent, ask=2, act=3),
       (t.all, t.spent))


def threads() -> None:
    laps: list[dict] = []

    def beside() -> None:
        with clock.span("ask"):
            passes(5)
        laps.append(clock.lap())
    t = clock.Tally().go()
    with clock.span("act"):
        other = threading.Thread(target=beside)
        other.start()
        other.join()
    t.stop()
    ok("another thread's work isn't added", same(t.spent, act=5), t.spent)
    ok("and has no laps of its own", laps == [{}], laps)


def errors() -> None:
    with contextlib.suppress(ValueError):
        with clock.span("goal"), clock.span("act"):
            raise ValueError
    ok("an error closes its spans", clock._me.inner is None, clock._me.inner)

    @clock.timed("look", lambda got: got)
    def look(what: str) -> str:
        """Looks."""
        return what
    rows: list[dict] = []
    clock.out = rows.append
    ok("a timed function stays what it was", look("here") == "here" and look.__doc__ == "Looks."
       and rows[0]["what"] == "here", rows)
    clock.out = None


REPORT = """\
«find a kettle»: 12.5 s, first action after 3.50 s
  decision model          6.0 s   50%   3 requests, 2.00 s each
  reading the screen      3.0 s   25%   3 looks, 1.00 s each
  mouse and keyboard      1.5 s   12%   3 actions, 0.50 s each
  the rest                1.5 s   12%
  a request: 24 questions, 39 KB, 11000 tokens (the middle one of 3)
  a look at:
     1.00 s  a.com (2 looks)
     1.00 s  b.com (1 look)
  job  starts   takes  actions  looks  requests
    1    0.0 s   4.0 s        1      1         1   look at a.com
    2    4.0 s   4.0 s        1      1         1   look at a.com
    3    8.0 s   4.0 s        1      1         1   look at b.com"""


def log_and_report() -> None:
    import steplog
    if not steplog.ON:
        print("--   the log is off (AGENT_LOG=0): not checked")
        return
    with tempfile.TemporaryDirectory() as folder:
        log = steplog.StepLog(folder)
        with clock.span("said", "find a kettle") as said:
            said.more = {"waited": 0.5}
            clock.lap()
            for page in ("a.com", "a.com", "b.com"):
                with clock.span("job", f"look at {page}"):
                    with clock.span("look", page):
                        passes(1)
                    with clock.span("ask") as s:
                        passes(2)
                        s.more = {"questions": 24, "kb": 39, "tokens": 11000}
                    with clock.span("act", "click"):
                        passes(0.5)
                    log.save({"kind": "small step", "said": page})
                    passes(0.5)
        with clock.span("said", "nothing came of this"):
            passes(1)
        log.flush()
        records = [json.load(open(os.path.join(folder, f))) for f in sorted(os.listdir(folder))
                   if f.endswith(".json")]
        ok("each record has its seconds", len(records) == 3 and same(
            records[0]["seconds"], all=3.5, look=1, ask=2, act=0.5) and same(
            records[2]["seconds"], all=4, look=1, ask=2, act=0.5), [r["seconds"] for r in records])
        text = clock.report(folder)
        clock.out = None
    ok("the report", text == REPORT, "\n" + text)


if __name__ == "__main__":
    for check in (spans, a_goal_that_waits, threads, errors, log_and_report):
        check()
    print("all right" if not BAD else f"{BAD} wrong")
    sys.exit(bool(BAD))
