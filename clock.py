"""Where the time goes: every look at the screen, request to a model, action and pause is timed as it
happens.

    with clock.span("look", "the page in front"):
        ...

Spans lie inside each other (a request inside a job), and a moment counts for the innermost one around
it. Each thread has its own: what another one does meanwhile costs the person no time, so it is written
down but not added up. Nothing is decided here, and no request depends on it.

The log (steplog.py) keeps the seconds of every step with the step, and every span as a line in
times.jsonl. A goal and a command end with a line that sums them up (Tally). To see a whole run:

    python clock.py [logs/<run>]      the last run, or that one
"""

from __future__ import annotations

import functools
import itertools
import json
import os
import statistics
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable

# what is added up: in words, and what one of it is called. The other spans only hold these: "said"
# (from hearing it to being done with it), "goal" and "job"
KINDS = {"look": ("reading the screen", "look"), "picture": ("screenshots", "screenshot"),
         "ask": ("decision model", "request"), "plan": ("language model", "answer"),
         "act": ("mouse and keyboard", "action"), "page": ("waiting for a page", "wait"),
         "pause": ("pauses", "pause"), "speech": ("speech to text", "piece")}
FILE = "times.jsonl"
BEGAN = time.perf_counter()
_number = itertools.count(1).__next__
out: Callable[[dict], None] | None = None  # takes every span that is over (StepLog sets it)


class _Thread(threading.local):
    """What a thread has of its own."""
    def __init__(self):
        self.inner: span | None = None  # the span it is in
        self.spent: Counter = Counter()  # seconds by kind,
        self.times: Counter = Counter()  # and how often
        self.lapped: tuple = (0.0, Counter())


_me = _Thread()


class span:
    """A piece of work, timed: with span(kind, what) as s. `s.what` and `s.more` (other things to
    write down) can be set inside of it, once they are known."""
    __slots__ = ("kind", "what", "more", "n", "outer", "inside", "begun")

    def __init__(self, kind: str, what: str = ""):
        self.kind, self.what, self.more, self.n = kind, what, {}, _number()

    def __enter__(self) -> span:
        self.outer, _me.inner, self.inside = _me.inner, self, 0.0
        self.begun = time.perf_counter()
        return self

    def __exit__(self, *_) -> None:
        took, within = time.perf_counter() - self.begun, self.outer.kind if self.outer else ""
        _me.inner = self.outer
        if self.outer:
            self.outer.inside += took
        _me.spent[self.kind] += took - self.inside
        _me.times[self.kind] += within != self.kind  # (a part of a look is no other look)
        if out:  # (of: the number of the one around it)
            out({"n": self.n, "of": self.outer.n if self.outer else 0, "in": within,
                 "at": round(self.begun - BEGAN, 3), "s": round(took, 4),
                 "own": round(took - self.inside, 4), "kind": self.kind, "what": self.what,
                 "thread": threading.current_thread().name, **self.more})


def timed(kind: str, what: Callable = lambda got: "") -> Callable:
    """Makes every call of a function a span. what: what to note about it, from what it returned."""
    def wrap(f: Callable) -> Callable:
        @functools.wraps(f)
        def call(*args, **more):
            with span(kind) as s:
                got = f(*args, **more)
                s.what = what(got)
                return got
        return call
    return wrap


def lap() -> dict[str, float]:
    """The seconds since this thread's last lap, in all and by kind, for the log's next record.
    Nothing outside of a span: such a thread only helps the one that works."""
    if not _me.inner:
        return {}
    (begun, spent), now = _me.lapped, time.perf_counter()
    _me.lapped = now, Counter(_me.spent)
    return {"all": now - begun, **{k: s for k in KINDS if (s := _me.spent[k] - spent[k]) > 0.0005}}


class Tally:
    """What a thread spends from go() to stop(). It can go on later, as a goal does that waited for
    the person."""
    def __init__(self):
        self.all, self.spent, self.times = 0.0, Counter(), Counter()
        self._from: tuple | None = None

    def go(self) -> Tally:
        self._from = time.perf_counter(), _me.spent, _me.times, Counter(_me.spent), Counter(_me.times)
        return self

    def stop(self) -> Tally:
        if self._from:
            begun, spent, times, spent_before, times_before = self._from
            self.all += time.perf_counter() - begun
            for mine, now, before in ((self.spent, spent, spent_before),
                                      (self.times, times, times_before)):
                mine.update(now)
                mine.subtract(before)
            self._from = None
        return self

    def __str__(self) -> str:
        """In words, the most first."""
        rows = sorted(((s, k) for k, s in self.spent.items() if k in KINDS and s >= 0.005),
                      reverse=True)
        digits = 1 if self.all >= 10 else 2
        said = [f"{KINDS[k][0]} {s:.{digits}f} s ({counted(self.times[k], KINDS[k][1])})"
                for s, k in rows]
        return ", ".join([*said, f"the rest {self.all - sum(s for s, _ in rows):.{digits}f} s"])


def counted(n: int, one: str) -> str:
    return f"{n} {one}{'s' * (n != 1)}"


# ---------------------------------------------------------------- a run, looked at afterwards

def report(folder: str) -> str:
    """Where the time of a run went: of each thing said that something was done for, in all, by job
    and by page."""
    with open(os.path.join(folder, FILE)) as f:
        rows = {r["n"]: r for r in map(json.loads, f)}

    def within(r: dict, whole: dict) -> bool:
        while r := rows.get(r["of"]):
            if r is whole:
                return True
        return False
    lines = []
    for said in (r for r in rows.values() if r["kind"] == "said"):
        inside = [r for r in rows.values() if within(r, said)]
        acts = [r for r in inside if r["kind"] == "act"]
        if not acts:
            continue
        waited = said.get("waited", 0.0)
        lines.append(f"\n«{said['what']}»: {waited + said['s']:.1f} s, first action after "
                     f"{waited + min(r['at'] for r in acts) - said['at']:.2f} s")
        for kind, (words, one) in sorted(KINDS.items(), key=lambda k: -_own(inside, k[0])):
            whole = [r["s"] for r in inside if r["kind"] == kind and r["in"] != kind]
            if whole:
                own = _own(inside, kind)
                lines.append(f"  {words:20} {own:6.1f} s {100 * own / said['s']:4.0f}%   "
                             f"{counted(len(whole), one)}, {statistics.median(whole):.2f} s each")
        rest = said["s"] - sum(_own(inside, k) for k in KINDS)
        lines.append(f"  {'the rest':20} {rest:6.1f} s {100 * rest / said['s']:4.0f}%")
        big = [r for r in inside if r["kind"] == "ask" and r.get("questions")]
        if big:
            def middle(key: str) -> float:
                return statistics.median(r.get(key) or 0 for r in big)
            lines.append(f"  a request: {middle('questions'):.0f} questions, {middle('kb'):.0f} KB, "
                         f"{middle('tokens'):.0f} tokens (the middle one of {len(big)})")
        pages: dict[str, list[float]] = {}
        for r in inside:
            if r["kind"] == "look" and r["in"] != "look" and r["what"]:
                pages.setdefault(r["what"], []).append(r["s"])
        if len(pages) > 1:
            lines.append("  a look at:")
            lines += [f"    {statistics.median(s):5.2f} s  {page} ({counted(len(s), 'look')})"
                      for page, s in sorted(pages.items(), key=lambda p: -sum(p[1]))[:6]]
        jobs = [r for r in inside if r["kind"] == "job"]
        if jobs:
            lines.append("  job  starts   takes  actions  looks  requests")
        for n, job in enumerate(jobs, 1):
            part = Counter(r["kind"] for r in inside if within(r, job) and r["in"] != r["kind"])
            lines.append(f"  {n:3} {job['at'] - said['at']:6.1f} s {job['s']:5.1f} s  {part['act']:7} "
                         f"{part['look']:6}  {part['ask']:8}   {job['what'][:70]}")
    return "\n".join(lines).lstrip("\n") or "Nothing was done in this run."


def _own(rows: list[dict], kind: str) -> float:
    return sum(r["own"] for r in rows if r["kind"] == kind)


if __name__ == "__main__":
    logs = os.environ.get("SKYDIVE_LOGS") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
    runs = sys.argv[1:] or sorted(d for d in (os.path.join(logs, n) for n in (
        os.listdir(logs) if os.path.isdir(logs) else ())) if os.path.exists(os.path.join(d, FILE)))
    if not runs:
        raise SystemExit("No run with times in logs/ yet.")
    print(report(runs[-1]))
