"""The agent's own mouse pointer: a big gold arrow drawn over everything on screen.

It runs as its own small process (AppKit needs a run loop of its own) and reads one command
per line on stdin, positions in screen points from the top-left of the main display:
    {"to": [x, y], "by": 1798453935.2} glide the tip there, to be there at this time (time.time())
    {"click": [x, y], "n": 2}          glide there, then a ripple for each click
    {"click": [x, y], "button": "right"}
    {"say": "Which place?", "secs": 8} a bubble of text by the arrow
    {"off": [left, top, right, bottom]}
                                       the next text stands beside this place
    {"draw": [left, top, right, bottom]}
                                       it is about to draw there: the text makes room, and stands beside all
                                       that was drawn as long as that app is in front
    {"hide": true} / {"show": true}
The agent says by when the arrow has to be there, and presses then. It is always on its way to the newest
place, so it keeps up with the agent however fast that goes.
It quits when stdin closes, so it never outlives the agent; the agent starts it in a session
of its own, so Ctrl-C in the terminal reaches only the agent. Clicks pass straight through the
window, and screenshots leave it out, so it never covers what the agent reads on screen (the
decision model is told in words where the tip is).

    python overlay.py --png out.png    # draw the arrow and a bubble into a picture instead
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
GLIDE_S = 0.16        # time to glide to a new place, if it isn't told
RIPPLE_S = 0.38
# the classic arrow, tip at 0,0, y down, about the size of the normal pointer
ARROW = [(0, 0), (0, 25.5), (6.2, 19.8), (10.6, 29.8), (15.2, 27.8), (10.9, 18.1), (19, 18.1)]


def _rgb(hexstr: str, alpha: float = 1.0):
    r, g, b = (int(hexstr[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, alpha)


def _ease(t: float) -> float:
    return 1 - (1 - t) ** 3


def front() -> int:
    """The process of the app in front (macOS keeps it up to date here: this program has a run loop)."""
    app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
    return app.processIdentifier() if app else 0


WORDS_NEAR = (500, 190)  # points: so much room the arrow's words take, to its right and below


def beside(window: tuple, at: tuple, screen: tuple, room: tuple = WORDS_NEAR) -> tuple[float, float]:
    """Where the arrow goes so that neither it nor its words lie on a window: beside it or below it, where there is room;
    where it is, if they don't. A window that leaves no room has them in its lower corner: there they cover the least of it.
    window: left, top, right, bottom; screen: width, height; room: what is to stand there, as wide and high as this."""
    (l, t, r, b), (x, y), (w, h), (wide, high) = window, at, screen, room
    if x + wide <= l or x >= r or y + high <= t or y >= b:
        return at
    y = min(max(y, t + 20), h - high)
    if w - r >= wide + 24:
        return r + 24, y
    if h - b >= high + 20:
        return min(x, w - wide), b + 20
    if l >= wide + 12:
        return l - wide - 12, y
    return max(l, 0) + 20, min(b, h) - high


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


class BubbleView(AppKit.NSView):
    """A rounded box around some text, as big as the text needs: a question before files are moved
    to the Trash names some of them, and ends with what it asks."""

    def initWithText_(self, text):
        style = AppKit.NSMutableParagraphStyle.alloc().init()
        style.setLineBreakMode_(AppKit.NSLineBreakByWordWrapping)
        words = AppKit.NSAttributedString.alloc().initWithString_attributes_(text[:600], {
            AppKit.NSFontAttributeName:
                AppKit.NSFont.systemFontOfSize_weight_(17, AppKit.NSFontWeightSemibold),
            AppKit.NSForegroundColorAttributeName: _rgb("#ffffff"),
            AppKit.NSParagraphStyleAttributeName: style})
        size = words.boundingRectWithSize_options_(
            (560 if len(text) > 200 else 420, 400), AppKit.NSStringDrawingUsesLineFragmentOrigin).size
        self = objc.super(BubbleView, self).initWithFrame_(
            ((0, 0), (math.ceil(size.width) + 34, math.ceil(size.height) + 24)))
        if self is None:
            return None
        self.words = words
        return self

    def isFlipped(self):
        return True

    def drawRect_(self, rect):
        w, h = self.bounds().size
        box = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
            ((1, 1), (w - 2, h - 2)), 12, 12)
        _rgb("#1c1c1e", 0.95).setFill()
        box.fill()
        box.setLineWidth_(1.2)
        _rgb("#ffffff", 0.3).setStroke()
        box.stroke()
        self.words.drawWithRect_options_(((17, 12), (w - 34, h - 24)),
                                         AppKit.NSStringDrawingUsesLineFragmentOrigin)


class Bubble:
    """Text by the arrow, in a window of its own, for a few seconds."""

    def __init__(self):
        self.window, self.until, self.at = None, 0.0, (0.0, 0.0)

    def show(self, text: str, near: tuple, height: float, secs: float, off: list | None = None) -> None:
        self.hide()
        view = BubbleView.alloc().initWithText_(text)
        w, h = view.bounds().size
        screen = AppKit.NSScreen.screens()[0].frame().size
        x = min(max(near[0] + 34, 12), screen.width - w - 12)
        y = min(max(near[1] + 60, 40), screen.height - h - 12)  # from the top
        win = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            ((x, height - y - h), (w, h)), AppKit.NSWindowStyleMaskBorderless,
            AppKit.NSBackingStoreBuffered, False)
        win.setOpaque_(False)
        win.setBackgroundColor_(AppKit.NSColor.clearColor())
        win.setIgnoresMouseEvents_(True)
        win.setReleasedWhenClosed_(False)
        win.setSharingType_(AppKit.NSWindowSharingNone)  # left out of screenshots
        win.setLevel_(AppKit.NSScreenSaverWindowLevel)
        win.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                   | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
        win.setContentView_(view)
        self.window, self.until, self.at = win, time.time() + secs, (x, y)
        if off:
            self.keep_off(off, height)
        win.orderFrontRegardless()

    def keep_off(self, place: list, height: float) -> None:
        """Beside this place of the screen, if the text lies on it."""
        if self.window is not None:
            screen, size = AppKit.NSScreen.screens()[0].frame().size, self.window.frame().size
            x, y = beside(place, self.at, (screen.width, screen.height), (size.width, size.height))
            self.at = min(max(x, 12), screen.width - size.width - 12), min(max(y, 40), screen.height - size.height - 12)
            self.window.setFrameOrigin_((self.at[0], height - self.at[1] - size.height))

    def hide(self) -> None:
        if self.window is not None:
            self.window.orderOut_(None)
            self.window = None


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
        self.move = None        # its way to the newest place: (from, to, start, when to be there, ripples, right button)
        self.timer = None
        self.drawn = None       # (the app in front, all that was drawn there: left, top, right, bottom)
        self.off = None         # what the next text mustn't lie on
        self.bubble = Bubble()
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
        drawn = self.drawn[1] if self.drawn and self.drawn[0] == front() else None
        if msg.get("draw"):
            (l, t, r, b), (l0, t0, r0, b0) = msg["draw"], drawn or msg["draw"]
            self.drawn = front(), [min(l, l0), min(t, t0), max(r, r0), max(b, b0)]
            self.bubble.keep_off(self.drawn[1], self._height())
            return
        if msg.get("off"):
            self.off = msg["off"]
            return
        if msg.get("say"):  # (by the place that the arrow is on its way to)
            at = self.move[1] if self.move else self.pos
            self.bubble.show(str(msg["say"]), at, self._height(), float(msg.get("secs") or 6), self.off or drawn)
            self.off = None
            AppHelper.callLater(float(msg.get("secs") or 6) + 0.05, self.fade)
            return
        if "to" in msg or "click" in msg:
            now = time.time()
            self._go(now)  # (from wherever it has come to by now)
            self.move = (self.pos, tuple(msg.get("to") or msg["click"]), now, float(msg.get("by") or now + GLIDE_S),
                         int(msg.get("n", 1)) if "click" in msg else 0, msg.get("button") == "right")
        self.window.orderFrontRegardless()
        if self.timer is None:
            self.timer = Foundation.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                1 / 60, self, "tick:", None, True)

    @objc.python_method
    def fade(self):
        if time.time() >= self.bubble.until:  # else a newer text is showing
            self.bubble.hide()

    @objc.python_method
    def _go(self, now: float) -> None:
        """As far on its way as it has to be by now. A ripple for each click when it gets there."""
        if self.move:
            (x0, y0), (x1, y1), start, by, ripples, right = self.move
            t = 1.0 if now >= by else (now - start) / (by - start)
            k = _ease(t)
            self.pos = (x0 + (x1 - x0) * k, y0 + (y1 - y0) * k)
            if t >= 1.0:
                self.view.ripples += [(now + i * 0.12, right) for i in range(ripples)]
                self.move = None

    def tick_(self, _timer):
        self._go(time.time())
        self._place()
        self.view.setNeedsDisplay_(True)
        if self.move is None and not self.view.ripples:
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
    """Draw the arrow with a ripple, and a bubble of text, into a PNG on a dark and a light
    background."""
    arrow = PointerView.alloc().initWithFrame_(((0, 0), (SIZE, SIZE)))
    arrow.ripples = [(time.time() - RIPPLE_S * 0.35, False)]
    bubble = BubbleView.alloc().initWithText_(
        "I'm stuck at: type Lisbon in the where to field. Show me, then say \u201cgo on\u201d.")
    reps = []
    for view in (arrow, bubble):
        rep = view.bitmapImageRepForCachingDisplayInRect_(view.bounds())
        view.cacheDisplayInRect_toBitmapImageRep_(view.bounds(), rep)
        reps.append(rep)
    bw, bh = bubble.bounds().size
    width = SIZE + bw + 20
    img = AppKit.NSImage.alloc().initWithSize_((width * 2, SIZE))
    img.lockFocus()
    for i, bg in enumerate(("#1f2430", "#f4f4f6")):
        _rgb(bg).setFill()
        AppKit.NSBezierPath.fillRect_(((i * width, 0), (width, SIZE)))
        reps[0].drawInRect_(((i * width, 0), (SIZE, SIZE)))
        reps[1].drawInRect_(((i * width + SIZE, (SIZE - bh) / 2), (bw, bh)))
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
