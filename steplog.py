"""Saves what the agent heard, saw and decided, so it can be tuned from real runs.

Each run gets a folder logs/<date-time>/ with, for every Jev request:
    NNN-<what you said>.json   what was said, the state sent, Jev's answers, the action and result,
                               and the seconds since the record before it, by what they went to
    NNN-<what you said>.jpg    the screenshot Jev saw, with marks drawn on it:
                               red box = Jev's box answer, orange = zoomed second look,
                               green = on-screen text it chose, red dot/line = click or drag
and times.jsonl: every look, request, action and pause, with when it began and how long it took
(`python clock.py` sums them up).
Screenshots stay on this Mac. AGENT_LOG=0 turns logging off. The newest 20 runs are kept.
"""

from __future__ import annotations

import base64
import json
import os
import queue
import re
import shutil
import threading
import time
from dataclasses import fields, is_dataclass

import Foundation
import Quartz

import clock
import mac_actions as mac

mac.resolve_names(__name__)  # safe to use from the logging thread
ON = os.environ.get("AGENT_LOG", "1") != "0"
ROOT = os.environ.get("SKYDIVE_LOGS") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
KEEP_RUNS = 20


def _plain(x):
    """Make answers, boxes and text lines JSON-friendly."""
    if is_dataclass(x):  # (without what macOS knows a thing by: it means nothing later)
        return {f.name: _plain(getattr(x, f.name)) for f in fields(x) if f.name not in ("words", "el")}
    if isinstance(x, dict):
        return {str(k): _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    if isinstance(x, float):
        return round(x, 4)
    return x if isinstance(x, (str, int, bool, type(None))) else str(x)


class StepLog:
    def __init__(self, folder: str | None = None):
        """Logs to logs/<date-time>/, or to `folder` if given (tests)."""
        self.dir = None
        self.n = 0
        self.q: queue.Queue = queue.Queue()
        clock.out = None
        if not ON:
            return
        self.dir = folder or os.path.join(ROOT, time.strftime("%Y-%m-%d_%H-%M-%S"))
        os.makedirs(self.dir, exist_ok=True)
        if not folder:
            runs = sorted(d for d in os.listdir(ROOT) if re.fullmatch(r"\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d", d))
            for old in runs[:-KEEP_RUNS]:  # only this agent's own run folders
                shutil.rmtree(os.path.join(ROOT, old), ignore_errors=True)
        threading.Thread(target=self._worker, daemon=True).start()
        clock.out = lambda row: self.q.put((0, row, None, None))

    def save(self, record: dict, shot: mac.Shot | None = None, marks: dict | None = None) -> None:
        """Queue one record; files are written in the background."""
        if not self.dir:
            return
        self.n += 1
        record = {"time": time.strftime("%H:%M:%S"), **record, "seconds": clock.lap()}
        self.q.put((self.n, record, shot, marks or {}))

    def flush(self) -> None:
        if self.dir:
            self.q.join()

    def _worker(self) -> None:
        while True:
            n, record, shot, marks = self.q.get()
            try:
                if n:
                    self._write(n, record, shot, marks)
                else:  # a span (clock.py)
                    with open(os.path.join(self.dir, clock.FILE), "a") as f:
                        f.write(json.dumps(record, ensure_ascii=False) + "\n")
            except Exception as e:  # logging must never stop the agent
                print(f"  (could not write log: {e})")
            finally:
                self.q.task_done()

    def _write(self, n: int, record: dict, shot, marks: dict) -> None:
        slug = re.sub(r"[^a-z0-9]+", "-", str(record.get("said", "")).lower()).strip("-")[:40]
        base = os.path.join(self.dir, f"{n:03d}-{slug or 'step'}")
        if shot is not None:
            if shot.jpeg_b64:  # (a look can do without a picture)
                with open(base + ".jpg", "wb") as f:
                    f.write(_annotate(shot, marks))
                record["screenshot"] = os.path.basename(base) + ".jpg"
            if getattr(shot, "things", None):
                record["things"] = [[t.label, t.kind, t.state, [round(x, 4) for x in t.box],
                                     t.cursor] for t in shot.things]
            record["text_on_screen"] = [t.text for t in shot.lines]
            record["elements_on_screen"] = [f"{e.label} ({e.role})" for e in shot.elements]
        record["marks"] = marks
        text = json.dumps(_plain(record), indent=1, ensure_ascii=False)
        with open(base + ".json", "w") as f:
            f.write(text)


def _annotate(shot: mac.Shot, marks: dict) -> bytes:
    raw = base64.b64decode(shot.jpeg_b64)
    if not marks:
        return raw
    data = Foundation.NSData.dataWithBytes_length_(raw, len(raw))
    img = Quartz.CGImageSourceCreateImageAtIndex(Quartz.CGImageSourceCreateWithData(data, None), 0, None)
    w, h = shot.width, shot.height
    ctx = Quartz.CGBitmapContextCreate(None, w, h, 8, 0, Quartz.CGColorSpaceCreateDeviceRGB(),
                                       Quartz.kCGImageAlphaPremultipliedLast)
    Quartz.CGContextDrawImage(ctx, Quartz.CGRectMake(0, 0, w, h), img)
    Quartz.CGContextSetLineWidth(ctx, 3)

    def rect(b, rgb):  # b: left, top, right, bottom as fractions from the top-left
        if b:
            Quartz.CGContextSetRGBStrokeColor(ctx, *rgb, 1)
            Quartz.CGContextStrokeRect(ctx, Quartz.CGRectMake(
                b[0] * w, (1 - b[3]) * h, (b[2] - b[0]) * w, (b[3] - b[1]) * h))

    def dot(p):
        Quartz.CGContextSetRGBFillColor(ctx, 1, 0, 0, 0.85)
        Quartz.CGContextFillEllipseInRect(ctx, Quartz.CGRectMake(p[0] * w - 7, (1 - p[1]) * h - 7, 14, 14))

    for key, rgb in (("box", (1, 0, 0)), ("zoom_box", (1, 0.55, 0)), ("text", (0, 0.75, 0)),
                     ("text_end", (0, 0.75, 0))):
        b = marks.get(key)
        if isinstance(b, dict) and "left" in b:
            b = (b["left"], b["top"], b["right"], b["bottom"])
        elif isinstance(b, mac.TextLine):
            b = (b.left, b.top, b.right, b.bottom)
        rect(b, rgb)
    if marks.get("point"):
        dot(marks["point"])
    if marks.get("drag"):
        (x0, y0), (x1, y1) = marks["drag"]
        dot((x0, y0))
        dot((x1, y1))
        Quartz.CGContextSetRGBStrokeColor(ctx, 1, 0, 0, 1)
        Quartz.CGContextMoveToPoint(ctx, x0 * w, (1 - y0) * h)
        Quartz.CGContextAddLineToPoint(ctx, x1 * w, (1 - y1) * h)
        Quartz.CGContextStrokePath(ctx)
    b64, _, _ = mac._jpeg(Quartz.CGBitmapContextCreateImage(ctx), max(w, h), 0.8)
    return base64.b64decode(b64)
