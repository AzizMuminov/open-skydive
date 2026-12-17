"""Render the test screens to tests/screens/<name>.png and <name>.json.

The pictures follow the display's scale: 2880x1800 on a Retina display (what the tests were
tuned on), 1440x900 on a 1x display.

The JSON lists each marked element's id, Accessibility role and label, and its frame as
fractions of the screen. Rendering happens off screen: nothing appears on your display.

    .venv/bin/python tests/render.py            # all screens
    .venv/bin/python tests/render.py finder     # some
"""

from __future__ import annotations

import json
import os
import sys
import time

import AppKit
import Foundation
import WebKit

sys.path.insert(0, os.path.dirname(__file__))
from screens import SCREENS  # noqa: E402

OUT = os.path.join(os.path.dirname(__file__), "screens")
W, H = 1440, 900
JS = """JSON.stringify([...document.querySelectorAll('[id],[data-ax]')].map(e => {
  const r = e.getBoundingClientRect(), ax = e.dataset.ax ? e.dataset.ax.split('|') : null;
  return {id: e.id || null, role: ax ? ax[0] : null, label: ax ? ax.slice(1).join('|') : null, state: e.dataset.state || null,
          box: [r.left / %d, r.top / %d, r.right / %d, r.bottom / %d]};
}))""" % (W, H, W, H)


def spin(seconds: float) -> None:
    end = time.time() + seconds
    while time.time() < end:
        Foundation.NSRunLoop.currentRunLoop().runUntilDate_(
            Foundation.NSDate.dateWithTimeIntervalSinceNow_(0.01))


def wait(done, timeout: float = 5.0) -> None:
    end = time.time() + timeout
    while not done() and time.time() < end:
        spin(0.02)


def main(names: list[str]) -> None:
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyProhibited)  # no Dock icon
    win = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        ((-30000, -30000), (W, H)), AppKit.NSWindowStyleMaskBorderless, AppKit.NSBackingStoreBuffered, False)
    view = WebKit.WKWebView.alloc().initWithFrame_configuration_(
        ((0, 0), (W, H)), WebKit.WKWebViewConfiguration.alloc().init())
    win.setContentView_(view)
    os.makedirs(OUT, exist_ok=True)
    for name in names:
        view.loadHTMLString_baseURL_(SCREENS[name], None)
        wait(lambda: not view.isLoading())
        spin(0.25)
        res: dict = {}
        view.evaluateJavaScript_completionHandler_(JS, lambda v, e: res.update(js=v, err=e))
        wait(lambda: "js" in res)
        cfg = WebKit.WKSnapshotConfiguration.alloc().init()
        view.takeSnapshotWithConfiguration_completionHandler_(cfg, lambda img, e: res.update(img=img, serr=e))
        wait(lambda: "img" in res)
        if not res.get("img") or not res.get("js"):
            print(f"{name}: failed ({res.get('err') or res.get('serr')})")
            continue
        rep = AppKit.NSBitmapImageRep.imageRepWithData_(res["img"].TIFFRepresentation())
        png = rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {})
        png.writeToFile_atomically_(os.path.join(OUT, f"{name}.png"), True)
        elements = json.loads(res["js"])
        with open(os.path.join(OUT, f"{name}.json"), "w") as f:
            json.dump({"elements": elements}, f, indent=0)
        print(f"{name}: {rep.pixelsWide()}x{rep.pixelsHigh()}, {len(elements)} elements")


if __name__ == "__main__":
    main(sys.argv[1:] or list(SCREENS))
