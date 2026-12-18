"""The agent's own mouse pointer: a big gold arrow drawn over everything on screen.

It runs as its own small process (AppKit needs a run loop of its own) and reads one command
per line on stdin, positions in screen points from the top-left of the main display:
    {"to": [x, y]}                     glide the tip there
    {"click": [x, y], "n": 2}          glide there, then a ripple for each click
    {"click": [x, y], "button": "right"}
    {"drag": [[x0, y0], [x1, y1]], "secs": 0.8}
                                       glide to the start, then slowly to the end (in secs)
    {"hide": true} / {"show": true}
It quits when stdin closes, so it never outlives the agent; the agent starts it in a session
of its own, so Ctrl-C in the terminal reaches only the agent. Clicks pass straight through the
window, and screenshots leave it out, so it never covers what the agent reads on screen (the
decision model is told in words where the tip is).

    python overlay.py --png out.png    # draw the arrow into a picture instead (to check it)
"""

from __future__ import annotations

import json
import math
import os
import signal
import sys
import threading
import time

import AppKit
import Foundation
import objc
from PyObjCTools import AppHelper

SIZE = 150            # the window, in points
TIP = 42              # where the tip sits in it, from its top-left (room for the ripple)
SCALE = 2.1           # the arrow is this many times a normal pointer
GLIDE_S = 0.16        # time to glide to a new place
DRAG_S = 0.45
RIPPLE_S = 0.38
# the classic arrow, tip at 0,0, y down, about the size of the normal pointer
ARROW = [(0, 0), (0, 25.5), (6.2, 19.8), (10.6, 29.8), (15.2, 27.8), (10.9, 18.1), (19, 18.1)]


def _rgb(hexstr: str, alpha: float = 1.0):
    r, g, b = (int(hexstr[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, alpha)


def _ease(t: float) -> float:
    return 1 - (1 - t) ** 3


class PointerView(AppKit.NSView):
    def initWithFrame_(self, frame):
        self = objc.super(PointerView, self).initWithFrame_(frame)
        if self is None:
            return None
        self.ripples: list = []  # (start time, right button?)
        return self

    def isFlipped(self):
        return True

    def drawRect_(self, rect):
        now = time.time()
        self.ripples = [r for r in self.ripples if now - r[0] < RIPPLE_S]
        for start, right in self.ripples:
            if start > now:  # the next click of a double-click: its ring starts a moment later
                continue
            t = (now - start) / RIPPLE_S
            radius = 7 + 30 * _ease(t)
            ring = AppKit.NSBezierPath.bezierPathWithOvalInRect_(
                ((TIP - radius, TIP - radius), (2 * radius, 2 * radius)))
            ring.setLineWidth_(4.0 * (1 - t) + 1)
            (_rgb("#ff8a3d", 0.9 * (1 - t)) if right else _rgb("#ffcc33", 0.95 * (1 - t))).setStroke()
            ring.stroke()
        path = AppKit.NSBezierPath.bezierPath()
        for i, (x, y) in enumerate(ARROW):
            p = (TIP + x * SCALE, TIP + y * SCALE)
            path.moveToPoint_(p) if i == 0 else path.lineToPoint_(p)
        path.closePath()
        path.setLineJoinStyle_(AppKit.NSRoundLineJoinStyle)
        AppKit.NSGraphicsContext.saveGraphicsState()
        glow = AppKit.NSShadow.alloc().init()
        glow.setShadowColor_(_rgb("#ffb300", 0.85))
        glow.setShadowBlurRadius_(14)
        glow.setShadowOffset_((0, 0))
        glow.set()
        _rgb("#ffc21a").setFill()
        path.fill()
        AppKit.NSGraphicsContext.restoreGraphicsState()
        gold = AppKit.NSGradient.alloc().initWithColors_atLocations_colorSpace_(
            [_rgb("#fff3b0"), _rgb("#ffd23f"), _rgb("#e8a200")], [0.0, 0.45, 1.0],
            AppKit.NSColorSpace.sRGBColorSpace())
        gold.drawInBezierPath_angle_(path, 70)
        path.setLineWidth_(2.6)
        _rgb("#4a3000").setStroke()
        path.stroke()


class Pointer(Foundation.NSObject):
    """Moves the window along glides; one timer at 60 frames a second while anything moves."""

    @objc.python_method
    def setup(self):
        self.window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            ((0, 0), (SIZE, SIZE)), AppKit.NSWindowStyleMaskBorderless,
            AppKit.NSBackingStoreBuffered, False)
        w = self.window
        w.setOpaque_(False)
        w.setBackgroundColor_(AppKit.NSColor.clearColor())
        w.setHasShadow_(False)
        w.setIgnoresMouseEvents_(True)  # clicks go to whatever is under it
        w.setSharingType_(AppKit.NSWindowSharingNone)  # left out of screenshots
        w.setLevel_(AppKit.NSScreenSaverWindowLevel)
        w.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                 | AppKit.NSWindowCollectionBehaviorStationary
                                 | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
                                 | AppKit.NSWindowCollectionBehaviorIgnoresCycle)
        self.view = PointerView.alloc().initWithFrame_(((0, 0), (SIZE, SIZE)))
        w.setContentView_(self.view)
        loc = AppKit.NSEvent.mouseLocation()  # start where the real pointer is
        self.pos = (loc.x, self._height() - loc.y)
        self.queue: list = []   # pending moves: (x, y, seconds, ripples, right button)
        self.move = None        # (from, to, start, seconds, ripples, right)
        self.timer = None
        self._place()
        w.orderFrontRegardless()

    @objc.python_method
    def _height(self) -> float:
        return AppKit.NSScreen.screens()[0].frame().size.height

    @objc.python_method
    def _place(self):
        x, y = self.pos
        self.window.setFrameOrigin_((x - TIP, self._height() - y - (SIZE - TIP)))

    @objc.python_method
    def command(self, msg: dict):
        if msg.get("hide"):
            self.window.orderOut_(None)
            return
        if msg.get("show"):
            self.window.orderFrontRegardless()
            return
        if "to" in msg:
            self.queue.append((*msg["to"], GLIDE_S, 0, False))
        elif "click" in msg:
            self.queue.append((*msg["click"], GLIDE_S, int(msg.get("n", 1)),
                               msg.get("button") == "right"))
        elif "drag" in msg:
            (x0, y0), (x1, y1) = msg["drag"]
            self.queue += [(x0, y0, GLIDE_S, 1, False),
                           (x1, y1, float(msg.get("secs") or DRAG_S), 0, False)]
        self.window.orderFrontRegardless()
        if self.timer is None:
            self.timer = Foundation.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                1 / 60, self, "tick:", None, True)

    def tick_(self, _timer):
        now = time.time()
        if self.move is None and self.queue:
            x, y, secs, ripples, right = self.queue.pop(0)
            far = math.dist(self.pos, (x, y))
            self.move = (self.pos, (x, y), now, secs if far > 2 else 0.0, ripples, right)
        if self.move:
            (x0, y0), (x1, y1), start, secs, ripples, right = self.move
            t = 1.0 if secs <= 0 else min(1.0, (now - start) / secs)
            k = _ease(t)
            self.pos = (x0 + (x1 - x0) * k, y0 + (y1 - y0) * k)
            self._place()
            if t >= 1.0:
                self.view.ripples += [(now + i * 0.12, right) for i in range(ripples)]
                self.move = None
        self.view.setNeedsDisplay_(True)
        if self.move is None and not self.queue and not self.view.ripples:
            self.timer.invalidate()
            self.timer = None


def read_commands(pointer: Pointer) -> None:
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        AppHelper.callAfter(pointer.command, msg)
    os._exit(0)  # the agent is gone: quit at once, whatever the run loop is doing


def picture(path: str) -> None:
    """Draw the arrow with a ripple into a PNG on a dark and a light background."""
    view = PointerView.alloc().initWithFrame_(((0, 0), (SIZE, SIZE)))
    view.ripples = [(time.time() - RIPPLE_S * 0.35, False)]
    rep = view.bitmapImageRepForCachingDisplayInRect_(view.bounds())
    view.cacheDisplayInRect_toBitmapImageRep_(view.bounds(), rep)
    img = AppKit.NSImage.alloc().initWithSize_((SIZE * 2, SIZE))
    img.lockFocus()
    for i, bg in enumerate(("#1f2430", "#f4f4f6")):
        _rgb(bg).setFill()
        AppKit.NSBezierPath.fillRect_(((i * SIZE, 0), (SIZE, SIZE)))
        rep.drawInRect_(((i * SIZE, 0), (SIZE, SIZE)))
    img.unlockFocus()
    data = AppKit.NSBitmapImageRep.imageRepWithData_(img.TIFFRepresentation()) \
        .representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {})
    data.writeToFile_atomically_(path, True)


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--png":
        AppKit.NSApplication.sharedApplication()
        picture(sys.argv[2])
        return
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # it stops when the agent does (stdin closes)
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)  # no Dock icon
    pointer = Pointer.alloc().init()
    pointer.setup()
    threading.Thread(target=read_commands, args=(pointer,), daemon=True).start()
    AppHelper.runEventLoop()


if __name__ == "__main__":
    main()
