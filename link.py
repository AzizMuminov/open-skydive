"""The line between the agent and the Open Skydive app, which starts it as `agent.py --app` (the app itself is in app/).

In, on stdin, one JSON object a line:
    {"say": "open notes"}     typed words. They go the way that spoken ones go
    {"listen": false}         the microphone off, or on again
    {"stop": true}            stop what it is doing. It stays there for the next thing
The end of stdin means that the app has quit, or crashed: then the agent ends, too, so it never works on unseen.

Out, on stderr, each line begun with MARK, so the app can tell it from an error message:
    {"state": "loading"}      then "listening", "off" (the microphone), "hearing", "working" or "waiting" (for a yes)
    {"said": "open notes"}    what it heard
    {"tells": "Stopping."}    what it also shows by the gold pointer
    {"trouble": "..."}        why it couldn't do what the app said
Without --app nothing goes out and nothing is read.
"""

from __future__ import annotations

import json
import os
import sys
import threading

MARK = "\x1e"
END_S = 5.0  # s: so long it may take to end by itself once the app has gone

_on = False
_lock = threading.Lock()


def open_up() -> None:
    global _on
    _on = True


def out(**what) -> None:
    if not _on:
        return
    with _lock:
        try:
            sys.stderr.write(MARK + json.dumps(what) + "\n")
            sys.stderr.flush()
        except (OSError, ValueError):
            pass  # the app has gone. The end of stdin says so, too


def follow(brain, mic, lines=None) -> threading.Thread:
    """Does what the app says, on a thread of its own, until the app has gone."""
    def work() -> None:
        for line in lines if lines is not None else sys.stdin:
            try:
                what = json.loads(line)
            except ValueError:
                continue
            if not isinstance(what, dict):
                continue
            if isinstance(what.get("say"), str) and what["say"].strip():
                mic.say(what["say"].strip())
            if isinstance(what.get("listen"), bool):
                try:
                    mic.listen(what["listen"])
                except Exception as e:  # no microphone, or one that another app keeps for itself
                    out(trouble=f"The microphone can't be used: {e}")
                if not brain.busy:
                    out(state="listening" if mic.on else "off")
            if what.get("stop") is True:
                brain.halt()
        brain.leaving = True
        brain.halt()
        mic.end()
        if lines is None:  # (a request that hangs mustn't keep it alive)
            late = threading.Timer(END_S, os._exit, (0,))
            late.daemon = True
            late.start()
    t = threading.Thread(target=work, daemon=True, name="app")
    t.start()
    return t
