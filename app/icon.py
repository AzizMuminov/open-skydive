"""Draws the app's icon and the picture behind the disk image, in the pixel style of docs/banner.png: python icon.py <folder>
Makes AppIcon.icns, disk.png and disk@2x.png there. Needs pyobjc (requirements.txt) and macOS's iconutil."""
import math
import os
import subprocess
import sys

import AppKit
import CoreText
import Quartz

SRGB = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
SKY = ["#1e3a8a", "#1d4ed8", "#2563eb", "#3b82f6", "#60a5fa", "#93c5fd"]
INK, ROPE, CLOUD, GOLD, RIM = "#15171c", "#eef2f7", "#ffffff", "#ffcc33", "#3a2800"
GORES = ["#ef4444", "#facc15", "#22c55e", "#f8fafc"]
POINTER = """X
XX
X.X
X..X
X...X
X....X
X.....X
X......X
X.......X
X........X
X.........X
X......XXXXX
X...X..X
X..XX..X
X.X  X..X
XX   X..X
X     X..X
      X..X
       XX""".split("\n")


def color(h, a=1.0):
    return Quartz.CGColorCreate(SRGB, [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)] + [a])


class Canvas:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.c = Quartz.CGBitmapContextCreate(None, w, h, 8, 0, SRGB, Quartz.kCGImageAlphaPremultipliedLast)

    def box(self, x, y, w, h, fill, a=1.0):  # from the top left
        Quartz.CGContextSetFillColorWithColor(self.c, color(fill, a))
        Quartz.CGContextFillRect(self.c, Quartz.CGRectMake(x, self.h - y - h, w, h))

    def save(self, path):
        r = AppKit.NSBitmapImageRep.alloc().initWithCGImage_(Quartz.CGBitmapContextCreateImage(self.c))
        r.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, None).writeToFile_atomically_(path, True)


def pointer(put, x, y):
    for j, row in enumerate(POINTER):
        for i, k in enumerate(row):
            if k != " ":
                put(x + i, y + j, RIM if k == "X" else GOLD)


def parachute(put, x, y, w, h):
    """A canopy of four colours, w cells wide and h high, scalloped below."""
    def inside(i, j):
        u = (i + .5 - w / 2) / (w / 2)
        low = h - 1 - 1.4 * abs(math.sin((i + .5) / w * math.pi * 4))  # four gores, each hanging down at its seams
        return 0 <= i < w and 0 <= j and u * u + ((h - j - .5) / h) ** 2 < 1.0 and j <= h - (h - low) * .9
    for j in range(h + 1):
        for i in range(w):
            if inside(i, j):
                edge = not all(inside(i + a, j + b) for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1)))
                put(x + i, y + j, INK if edge else GORES[min(3, i * 4 // w)])


def rope(put, x0, y0, x1, y1):
    n = max(abs(x1 - x0), abs(y1 - y0))
    for k in range(n + 1):
        put(round(x0 + (x1 - x0) * k / n), round(y0 + (y1 - y0) * k / n), ROPE)


def cloud(put, x, y, rows):
    for j, (a, b) in enumerate(rows):
        for i in range(a, b):
            put(x + i, y + j, CLOUD)


def sky(put, w, h):
    for j in range(h):
        t = j / h * len(SKY)
        for i in range(w):
            k = int(t)
            if t - k > 1 - 1.5 * len(SKY) / h and i % 2 and k + 1 < len(SKY):  # the bands run into each other, dotted
                k += 1
            put(i, j, SKY[k])


def icon(size):
    """The rounded square of macOS: 840 of 1024, with a soft shadow. Below 64 only the pointer: the rest would be dust."""
    big = size >= 64
    n = 40 if big else 24
    side = 840
    c = Canvas(1024, 1024)
    at = (1024 - side) / 2
    path = Quartz.CGPathCreateWithRoundedRect(Quartz.CGRectMake(at, at, side, side), side * .2237, side * .2237, None)
    Quartz.CGContextSaveGState(c.c)
    Quartz.CGContextSetShadowWithColor(c.c, Quartz.CGSizeMake(0, -10), 22, color("#000000", .35))
    Quartz.CGContextAddPath(c.c, path)
    Quartz.CGContextSetFillColorWithColor(c.c, color(SKY[2]))
    Quartz.CGContextFillPath(c.c)
    Quartz.CGContextRestoreGState(c.c)
    Quartz.CGContextAddPath(c.c, path)
    Quartz.CGContextClip(c.c)
    cell = side / n

    def put(i, j, k):
        if 0 <= i < n and 0 <= j < n:
            x0, y0 = round(at + i * cell), round(at + j * cell)
            c.box(x0, y0, round(at + (i + 1) * cell) - x0, round(at + (j + 1) * cell) - y0, k)
    sky(put, n, n)
    if big:
        cloud(put, 2, 25, [(3, 6), (1, 9), (0, 11)])
        cloud(put, 29, 20, [(3, 7), (1, 10), (0, 12)])
        for x in (8, 14, 25, 31):
            rope(put, x, 14, 17 if x < 20 else 18, 19)
        parachute(put, 6, 4, 28, 10)
        pointer(put, 16, 18)
    else:
        pointer(put, 7, 3)
    if size == 1024:
        return c
    out = Canvas(size, size)
    Quartz.CGContextSetInterpolationQuality(out.c, Quartz.kCGInterpolationHigh)
    Quartz.CGContextDrawImage(out.c, Quartz.CGRectMake(0, 0, size, size), Quartz.CGBitmapContextCreateImage(c.c))
    return out


def disk(scale):
    """Behind the disk image's window, 640 x 400 points: the app stands on the left, Applications on the right. The blue is of
    middle brightness, so Finder's labels can be read on it in black (light mode) and in white (dark mode)."""
    W, H, cell = 640, 400, 8
    c = Canvas(W * scale, H * scale)

    def put(i, j, k):
        c.box(i * cell * scale, j * cell * scale, cell * scale, cell * scale, k)
    for j in range(H // cell):
        for i in range(W // cell):
            put(i, j, "#4f8ff7" if j < 34 else "#5b98f8")
    cloud(put, 2, 4, [(3, 7), (1, 11), (0, 13)])
    cloud(put, 65, 6, [(4, 8), (1, 11), (0, 12)])
    for i in range(34, 45):  # an arrow from one to the other
        put(i, 19, CLOUD)
    for k in range(1, 4):
        put(45 - k, 19 - k, CLOUD)
        put(45 - k, 19 + k, CLOUD)
    for words, y, size, bold in (("Drag Open Skydive into Applications", 58, 21, True),
                                 ("Then open it from there. The first time, macOS says that it was not opened: click Done.", 290, 13, False),
                                 ("Allow it in System Settings > Privacy & Security, all the way down: Open Anyway.", 311, 13, True)):
        f = AppKit.NSFont.fontWithName_size_("HelveticaNeue-Medium" if bold else "HelveticaNeue", size * scale)
        s = AppKit.NSAttributedString.alloc().initWithString_attributes_(words, {AppKit.NSFontAttributeName: f, AppKit.NSForegroundColorAttributeName: AppKit.NSColor.whiteColor()})
        line = CoreText.CTLineCreateWithAttributedString(s)
        w = CoreText.CTLineGetTypographicBounds(line, None, None, None)[0]
        Quartz.CGContextSetTextPosition(c.c, (W * scale - w) / 2, (H - y) * scale)
        CoreText.CTLineDraw(line, c.c)
    return c


if __name__ == "__main__":
    out = sys.argv[1]
    os.makedirs(os.path.join(out, "AppIcon.iconset"), exist_ok=True)
    for s in (16, 32, 128, 256, 512):
        icon(s).save(f"{out}/AppIcon.iconset/icon_{s}x{s}.png")
        icon(2 * s).save(f"{out}/AppIcon.iconset/icon_{s}x{s}@2x.png")
    subprocess.run(["iconutil", "-c", "icns", "-o", f"{out}/AppIcon.icns", f"{out}/AppIcon.iconset"], check=True)
    disk(1).save(f"{out}/disk.png")
    disk(2).save(f"{out}/disk@2x.png")
