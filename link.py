"""The line between the agent and the Open Skydive app, which starts it as `agent.py --app` (the app itself is in app/).

In, on stdin, one JSON object a line:
    {"hold": true}            the app's menu or text field is open: hands off the mouse and the keyboard, until
                              {"hold": false}
    {"say": "open notes"}     typed words. They go the way that spoken ones go. While it works on a goal, its hands
                              stay still until it has understood them
    {"listen": false}         the microphone off, or on again
    {"stop": true}            stop what it is doing, and forget what was typed before this and still waits. It stays
                              there for the next thing
    {"key": true}             there is another key in the Keychain
    {"keys": {"a": 12, ...}}  which key gives which character on the keyboard layout that is chosen now
    {"log": true}             keep a log from now on, or no longer
The end of stdin means that the app has quit, or crashed: then the agent ends, too, so it never works on unseen.

Out, on stderr, each line begun with MARK, so the app can tell it from an error message:
    {"state": "loading"}      what is under way, whenever that changes. Once it is ready: "listening", "opening" (the
                              microphone), "off" (it, too), "deaf" (there is none), "hearing", "working" or "waiting"
                              (for an answer)
    {"said": "open notes"}    what it heard
    {"tells": "Stopping."}    what it also shows by the gold pointer
    {"trouble": "..."}        why it couldn't do what was said last: a permission may be gone
    {"held": true}            its hands are still
Without --app nothing goes out and nothing is read.
"""

from __future__ import annotations

import json
import os
import sys
import threading

MARK = "\x1e"
END_S = 5.0  # s: so long it may take to end by itself once the app has gone
BACK_S = 0.3   # s: until macOS has given the keyboard back to the app in front, after the app's menu or field has closed

_to = None  # where it goes out
_state = ""  # the last one told
_lock = threading.Lock()


def open_up(to=None) -> None:
    """From now on, the app is told. A copy of stderr: while PortAudio starts, sounddevice sends stderr nowhere."""
    global _to, _state
    _to, _state = to or os.fdopen(os.dup(2), "w", encoding="utf-8"), ""


def on() -> bool:
    return _to is not None


def out(**what) -> None:
    global _state
    if not _to:
        return
    with _lock:
        if "state" in what:
            if what["state"] == _state:
                return
            _state = what["state"]
        try:
            _to.write(MARK + json.dumps(what) + "\n")
            _to.flush()
        except (OSError, ValueError):
            pass  # the app has gone. The end of stdin says so, too


def follow(brain, mic, lines=None) -> threading.Thread:
    """Does what the app says, on a thread of its own, until the app has gone."""
    def do(what: dict) -> None:
        words = what["say"].strip() if isinstance(what.get("say"), str) else ""
        if words:
            if brain.at_work:  # (they may stop the goal)
                brain.hold("words", True)
            mic.say(words)
        if isinstance(what.get("hold"), bool):
            brain.hold("app", what["hold"], 0.0 if words else BACK_S)
            out(held=what["hold"])
        if isinstance(what.get("keys"), dict):
            brain.new_layout(what["keys"])
        if isinstance(what.get("listen"), bool):
            mic.listen(what["listen"])
        if what.get("stop") is True:
            brain.halt()
        if what.get("key") is True:
            brain.new_key()
        if isinstance(what.get("log"), bool):
            brain.keep_log(what["log"])

    def work() -> None:
        try:
            for line in lines if lines is not None else sys.stdin:
                try:
                    what = json.loads(line)
                    if isinstance(what, dict):
                        do(what)
                except ValueError:
                    continue
                except Exception as e:  # the next line may be a stop
                    out(trouble=str(e) or type(e).__name__)
        finally:
            brain.leaving = True
            mic.end()
            if lines is None:  # (a request that hangs mustn't keep it alive)
                late = threading.Timer(END_S, os._exit, (0,))
                late.daemon = True
                late.start()
            brain.halt()  # (last: it prints, and nobody may be there to read it)
    t = threading.Thread(target=work, daemon=True, name="app")
    t.start()
    return t
