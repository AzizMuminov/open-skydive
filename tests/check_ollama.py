#!/usr/bin/env python3
"""Checks of local_ollama.py: Ollama as --local's decision server.

Offline (the default): a pretend Ollama, and a pretend llama-server to hold it against, each on
127.0.0.1 at a port of its own. The pretend Ollama keeps Ollama 0.40's limits exactly (a choice
lists 2 to 26 options, a request asks 1 to 64 questions; its error texts; no /health) and
answers deterministically by Luce's choice axiom (each option has a fixed weight), so a split
question's merged answer must equal the whole list's answer. Nothing else is reached:
127.0.0.1:8080, 127.0.0.1:11434 and other hosts are refused, and the run fails if anything
tried them.

    .venv/bin/python -B tests/check_ollama.py                 # offline
    .venv/bin/python -B tests/check_ollama.py --base OLD.py   # and llama-server's bytes on the
                                                              # wire through OLD.py's client()
    .venv/bin/python -B tests/check_ollama.py --live [N]      # N recorded passes (30) through
                                                              # the Ollama on this Mac, and more

--live asks the Ollama at 127.0.0.1:11434 for d1:2b only, one request at a time, with
keep_alive -1 on every request (it never unloads a model). It replays N passes of --recorded,
compares a few split answers with whole ones (--compare), and runs a few scenarios through
tests/run.py's pretend Mac (--flows).
"""

from __future__ import annotations

import argparse
import ast
import collections
import contextlib
import hashlib
import http.client
import http.server
import importlib.util
import json
import math
import os
import re
import socket
import statistics
import subprocess
import sys
import threading
import time
import traceback
import types
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
TREE = os.path.dirname(HERE)
RECORDED = ""  # --live: give --recorded, a recording of check_requests.py record (--config local)
# the defaults, in this process (decide reads these at import, local_dm at client())
for _name in [k for k in os.environ
              if k.startswith(("DECISIONS_", "JEV_", "SKYDIVE_", "OPENROUTER_"))]:
    del os.environ[_name]
sys.path[:0] = [TREE, HERE]

import decide  # noqa: E402
import local_dm  # noqa: E402
import local_ollama  # noqa: E402

PATH = local_ollama.PATH
MODEL = local_ollama.MODEL
HERE_TEXT = "where your gold mouse pointer is now"  # agent.HERE (SKYDIVE_POINTER unset)
EPS = 1e-9
UNBOUND = 10 ** 9  # a context so big that only Ollama's question limit packs requests
MISSING = object()
# mac_actions' functions that act on this Mac or read it (as tests/check_requests.py lists them)
MAC_LIVE = ("accessibility_ok", "screen_recording_ok", "_need_ax", "_run", "find_app_paths",
            "installed_apps", "exact_app", "frontmost_app", "front_pid", "running_apps",
            "focused_field", "windows_behind", "app_context", "open_app", "open_url",
            "open_folder", "screenshot", "_mouse", "click", "drag", "scroll", "move_mouse",
            "_real_pointer", "show_pointer", "pointer", "_nssound", "sound", "wait_sounds", "_key",
            "type_text", "press_keys", "system_key", "_wake", "ui_elements", "menu_items",
            "press_menu")
LLAMA_TYPES = {400: "invalid_request_error", 401: "authentication_error", 403: "permission_error",
               404: "not_found_error", 500: "server_error", 503: "unavailable_error"}
STATE = {"what_the_user_said": "click the blue button", "app_in_front": "Safari",
         "earlier_commands": ["opened Safari"]}  # earlier_commands: a 400 trims it
NOUL = {"type": "noul", "instructions": "Can this step not be taken back?"}
ACTION_Q = {"type": "choice", "instructions": "Which action is the next step?",
            "criteria": {f"act_{i:02d}": f"action number {i}" for i in range(19)}}
RULES = {**{name: None for name in local_dm.Rules.NAMES}, "HERE": HERE_TEXT}  # client() reads

RESULTS: list[bool] = []
TESTS: list = []
FAKES: list = []
OFF_LIMITS: list[str] = []


def check(name: str, ok, detail="") -> bool:
    ok = bool(ok)
    RESULTS.append(ok)
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok or detail in ("", None)
                                                  else f": {detail}"))
    return ok


def test(fn):
    TESTS.append(fn)
    return fn


@contextlib.contextmanager
def said(mod=local_dm):
    """local_dm's (and so local_ollama's) printed lines, kept instead of printed."""
    lines: list[str] = []
    old = mod.__dict__.get("print")
    mod.print = lambda *a, **k: lines.append(" ".join(map(str, a)))
    try:
        yield lines
    finally:
        if old is None:
            mod.__dict__.pop("print", None)
        else:
            mod.print = old


@contextlib.contextmanager
def patched(obj, **values):
    old = {k: getattr(obj, k) for k in values}
    for k, v in values.items():
        setattr(obj, k, v)
    try:
        yield
    finally:
        for k, v in old.items():
            setattr(obj, k, v)


_REAL_CONNECT = http.client.HTTPConnection.connect


def _guarded_connect(self):
    """Offline: the pretend servers only (127.0.0.1, never 8080 or 11434)."""
    if self.host != "127.0.0.1" or self.port in (8080, 11434):
        OFF_LIMITS.append(f"{self.host}:{self.port}")
        raise ConnectionRefusedError(f"check_ollama: {self.host}:{self.port} is off limits")
    return _REAL_CONNECT(self)


def closed_url(path: str = PATH) -> str:
    """A URL at a port of 127.0.0.1 where nothing listens."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{port}{path}"


def unit(*parts) -> float:
    h = hashlib.sha256("\x00".join(map(str, parts)).encode()).digest()
    return int.from_bytes(h[:8], "big") / 2.0 ** 64


def entropy_confidence(p: dict, n: int) -> float:
    """1 - H(p) / ln n: Ollama's confidence (measured on Ollama 0.40.24)."""
    if n < 2:
        return 1.0
    return 1.0 - -sum(x * math.log(x) for x in p.values() if x > 0) / math.log(n)


def llama_view(a):
    """An answer as llama-server gives the same probabilities: a choice's confidence is its
    choice's probability (lfm3-d1's get_decision_confidence)."""
    if isinstance(a, dict) and a.get("type") == "choice":
        return {**a, "confidence": a["probabilities"][a["choice"]]}
    return a


def llama_err(status: int, message: str) -> dict:
    return {"error": {"code": status, "message": message,
                      "type": LLAMA_TYPES.get(status, "server_error")}}


# ---------------------------------------------------------------- the pretend servers

class _HTTPD(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):  # a client that left: nothing to say
        pass


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # keep-alive, as Ollama and llama-server
    fake: Fake

    def log_message(self, *args):
        pass

    def send(self, status: int, payload, ctype: str = "application/json") -> None:
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _seen(self, method: str, raw: bytes, body) -> None:
        f = self.fake
        f.log.append((method, self.path, body))
        f.raw.append((method, self.path, [(k, v) for k, v in self.headers.items()
                                          if k.lower() != "host"], raw))

    def do_GET(self):
        f = self.fake
        self._seen("GET", b"", None)
        if f.kind == "llama":
            if self.path != "/health":
                self.send(404, llama_err(404, "File Not Found"))
                return
            status = f.health.pop(0) if f.health else 200
            if status == "slow":
                time.sleep(f.slow_s)
                status = 200
            self.send(status, {"status": "ok"} if status == 200
                      else llama_err(status, "Loading model"))
            return
        if self.path == "/api/version":
            self.send(200, {"version": f.version})
        elif self.path == "/api/ps":
            self.send(200, {"models": [f.ps_entry()] if f.loaded else []})
        elif self.path == "/":
            self.send(200, b"Ollama is running", "text/plain; charset=utf-8")
        else:
            self.send(404, b"404 page not found", "text/plain")

    def do_POST(self):
        f = self.fake
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            body = json.loads(raw)
        except ValueError:
            body = None
        self._seen("POST", raw, body)
        if f.kind == "ollama":
            if self.path == "/api/show":
                name = body.get("model") if isinstance(body, dict) else None
                if name != f.model:
                    self.send(404, {"error": f"model '{name}' not found"})
                else:
                    self.send(200, {"capabilities": f.capabilities}
                              if f.capabilities is not None else {"details": {}})
                return
            if self.path != PATH and self.path.rstrip("/") == PATH:  # as Ollama (gin) does
                self.send_response(307)
                self.send_header("Location", PATH)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if self.path != PATH:
                self.send(404, b"404 page not found", "text/plain")
                return
        f.decision(self, body)


class Fake:
    """A pretend Ollama (kind "ollama") or llama-server ("llama"). Faults by decision request
    (the warm-up not counted): a status, "slow" (answers after slow_s), "badjson" (200 with
    HTML) or "close" (no reply: the connection closes)."""

    def __init__(self, kind: str = "ollama", **kw):
        self.kind = kind
        self.model = MODEL
        self.version = "0.40.24"
        self.capabilities: list | None = ["decision", "vision"]
        self.loaded = True       # in /api/ps (a decision request loads it)
        self.context = 16384     # /api/ps's context_length
        self.health: list = []   # llama: GET /health's statuses in turn ("slow"), then 200
        self.faults: dict = {}   # decision request index -> fault
        self.always = None       # a fault on every decision request
        self.boost: dict = {}    # option -> its weight times this
        self.fixed: dict = {}    # option -> its weight
        self.omit: set = set()   # questions (wire names) left unanswered
        self.garble: dict = {}   # wire name -> "noul" | "zeros" | "nan": a broken answer
        self.delay = 0.0         # seconds before each decision request's answer
        self.warm_delay = 0.0    # before the warm-up's
        self.warm_status = None  # the warm-up's status instead of its answer
        self.slow_s = 1.5
        self.deliberate = False  # a test sends broken requests on purpose
        for k, v in kw.items():
            if not hasattr(self, k):
                raise TypeError(f"Fake has no {k}")
            setattr(self, k, v)
        self.log: list[tuple] = []      # (method, path, JSON body or None)
        self.raw: list[tuple] = []      # (method, path, headers but Host, body bytes)
        self.sent: list = []            # decision requests' bodies (not the warm-up)
        self.replies: dict = {}         # their replies (bytes), by index
        self.violations: list[str] = []
        self.active = self.max_active = 0
        self.lock = threading.Lock()
        self.httpd = _HTTPD(("127.0.0.1", 0), type("H", (_Handler,), {"fake": self}))
        self.port = self.httpd.server_address[1]
        self.host = f"127.0.0.1:{self.port}"
        self.url = f"http://{self.host}{PATH}"
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05},
                         daemon=True).start()
        FAKES.append(self)

    def __enter__(self) -> Fake:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def fault_next(self, fault, k: int = 0) -> None:
        """`fault` on the k'th decision request from now (0: the next)."""
        self.faults[len(self.sent) + k] = fault

    def ps_entry(self) -> dict:
        return {"name": self.model, "model": self.model, "size": 1_700_000_000,
                "expires_at": "2319-01-01T00:00:00Z", "context_length": self.context}

    def weight(self, q: dict, key: str) -> float:
        if key in self.fixed:
            return self.fixed[key]
        ins = str(q.get("instructions") or "").lstrip()
        return math.exp(5.0 * unit(ins, key)) * self.boost.get(key, 1.0)

    def answer(self, q: dict) -> dict:
        """The answer to a question (a whole list: what a split one's merge must equal)."""
        t = q.get("type")
        ins = str(q.get("instructions") or "").lstrip()
        if t == "choice":
            keys = list(q["criteria"])
            w = [self.weight(q, k) for k in keys]
            total = math.fsum(w)
            p = {k: x / total for k, x in zip(keys, w)}
            choice = max(keys, key=p.__getitem__)
            return {"type": "choice", "choice": choice, "probabilities": p,
                    "confidence": entropy_confidence(p, len(keys)) if self.kind == "ollama"
                    else p[choice]}  # llama-server's (lfm3-d1): the choice's probability
        if t == "score":
            crit = q.get("criteria")
            levels = list(crit.values()) if isinstance(crit, dict) else list(crit or [])
            w = [math.exp(3.0 * unit(ins, i)) for i in range(len(levels))]
            p = {str(i): x / math.fsum(w) for i, x in enumerate(w)}
            return {"type": "score",
                    "score": sum(i * v for i, v in enumerate(p.values())) / (len(levels) - 1),
                    "legend": {str(i): x for i, x in enumerate(levels)}, "probabilities": p,
                    "confidence": entropy_confidence(p, len(levels)) if self.kind == "ollama"
                    else max(p.values())}
        return {"type": "noul", "noul": unit(ins, "yes")}

    def broken(self, q: dict, how: str) -> dict:
        if how == "noul":
            return {"type": "noul", "noul": 0.5}
        keys = list(q.get("criteria") or {})
        v = 0.0 if how == "zeros" else math.nan
        return {"type": "choice", "choice": keys[0], "probabilities": dict.fromkeys(keys, v),
                "confidence": 0.0}

    def tokens(self, body: dict) -> int:
        return len(json.dumps(body.get("state"), ensure_ascii=False)) // 4 + 20 * len(
            body.get("questions") or {})

    def ollama_check(self, body) -> tuple | None:
        """Ollama 0.40.24's answer to a request it turns down (its texts), else None."""
        if not isinstance(body, dict):
            return 400, {"error": "unexpected end of JSON input"}
        if body.get("model") != self.model:
            return 404, {"error": f"model '{body.get('model')}' not found"}
        qs = body.get("questions")
        if not isinstance(qs, dict) or not 1 <= len(qs) <= 64:
            return 400, {"error": "questions must contain 1–64 fields"}
        for q in qs.values():
            if not isinstance(q, dict) or not isinstance(q.get("instructions"), str):
                return 400, {"error": "a question needs instructions"}
            t, crit = q.get("type"), q.get("criteria", MISSING)
            if t == "choice":
                if (not isinstance(crit, dict) or not 2 <= len(crit) <= 26
                        or any(v is not None and not isinstance(v, str) for v in crit.values())):
                    return 400, {"error": "criteria must contain 2–26 candidates"}
            elif t == "noul":
                if crit is not MISSING and not isinstance(crit, dict):
                    return 400, {"error": "noul criteria must be an object of true/false "
                                          "descriptions"}
            elif t == "score":
                levels = (crit if isinstance(crit, list)
                          else list(crit.values()) if isinstance(crit, dict) else None)
                if levels is None or not 2 <= len(levels) <= 10:
                    return 400, {"error": "score criteria must contain 2–10 levels"}
            else:
                return 400, {"error": f"unknown question type {t!r}"}
        return None

    def llama_check(self, body) -> tuple | None:
        qs = body.get("questions") if isinstance(body, dict) else None
        if not isinstance(qs, dict) or not qs:
            return 400, llama_err(400, '"questions" must be a non-empty object')
        for q in qs.values():
            crit = q.get("criteria") if isinstance(q, dict) else None
            if isinstance(crit, dict) and q.get("type") == "choice" and len(crit) > 255:
                return 400, llama_err(400, f"too many options ({len(crit)}), this model "
                                           "supports at most 255")
        return None

    def decision(self, h: _Handler, body) -> None:
        warm = (isinstance(body, dict) and body.get("state") == local_ollama.WARM_UP["state"]
                and isinstance(body.get("questions"), dict)
                and list(body["questions"]) == ["ready"])
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            i = None
            if not warm:
                i = len(self.sent)
                self.sent.append(body)
        try:
            status, payload, ctype = self._decide(i, warm, body)
            if status is None:  # "close": no reply, the connection closes
                h.close_connection = True
                return
            data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            if i is not None:
                self.replies[i] = data
            h.send(status, data, ctype)
        finally:
            with self.lock:
                self.active -= 1

    def _decide(self, i, warm: bool, body) -> tuple:
        if (self.kind == "ollama" and not self.deliberate
                and (not isinstance(body, dict) or body.get("keep_alive") != -1)):
            self.violations.append("keep_alive " + repr(body.get("keep_alive")
                                                        if isinstance(body, dict) else body))
        if warm:
            if self.warm_status is not None:
                return self.warm_status, {"error": f"warm-up {self.warm_status} (check_ollama)"}, \
                    "application/json"
            self.loaded = True
            if self.warm_delay:
                time.sleep(self.warm_delay)
        elif self.delay:
            time.sleep(self.delay)
        bad = self.ollama_check(body) if self.kind == "ollama" else self.llama_check(body)
        if bad:
            if bad[0] == 400 and not self.deliberate:
                self.violations.append(str(bad[1]))
            return bad[0], bad[1], "application/json"
        fault = None if warm else self.faults.get(i, self.always)
        if fault == "close":
            return None, b"", ""
        if fault == "slow":
            time.sleep(self.slow_s)
        elif fault == "badjson":
            return 200, b"<html><body>busy</body></html>", "text/html"
        elif isinstance(fault, int):
            msg = f"fault {fault} (check_ollama)"
            return fault, ({"error": msg} if self.kind == "ollama"
                           else llama_err(fault, msg)), "application/json"
        answers = {}
        for k, q in body["questions"].items():
            if k not in self.omit:
                answers[k] = self.broken(q, self.garble[k]) if k in self.garble else self.answer(q)
        reply = {"model": body.get("model"), "answers": answers,
                 "usage": {"input_tokens": self.tokens(body), "output_tokens": 0}}
        if self.kind == "ollama":
            reply["prompt_eval_cached_count"] = 0
        return 200, reply, "application/json"


# ---------------------------------------------------------------- helpers

def ollama_server(fake: Fake | None, timeout: float = 30.0, here: str | None = HERE_TEXT,
                  url: str | None = None, context: int | None = None,
                  budget: int | None = None) -> local_ollama.OllamaServer:
    url = url or fake.url
    jev = local_ollama._client(decide.Jev("", url, MODEL), url, MODEL)
    settings = local_dm.Settings(timeout=timeout, **({"budget": budget} if budget else {}))
    return local_ollama.OllamaServer(jev, settings, here, context=context)


def llama_server(url: str, timeout: float = 30.0) -> local_dm.LocalServer:
    return local_dm.LocalServer(decide.Jev("", url, decide.LOCAL_MODEL),
                                local_dm.Settings(timeout=timeout))


def a_pass(questions: dict, state=STATE, kind: str = "D1") -> local_dm.Pass:
    qs = dict(questions)
    return local_dm.Pass(kind, tuple(qs), state, qs, local_dm.estimate_tokens(state, qs))


def post(server, questions: dict, state=STATE) -> tuple[int, bytes]:
    return server.post(json.dumps({"model": decide.LOCAL_MODEL, "state": state,
                                   "questions": questions}).encode())


def options(n: int, specials=("here", "none"), tag: str = "item") -> dict:
    """n options in all: the regular ones, then the specials (here: HERE_TEXT)."""
    sp = [HERE_TEXT if s == "here" else s for s in specials]
    crit = {f"{tag} {i:04d}": f"thing {i} on the screen" for i in range(n - len(sp))}
    crit.update((s, None) for s in sp)
    return crit


def choice_q(crit: dict, ins: str = "Which thing on the screen should be clicked?") -> dict:
    return {"type": "choice", "instructions": ins, "criteria": crit}


def same_answers(a: dict, b: dict) -> tuple[bool, str]:
    if list(a) != list(b):
        return False, f"keys {list(a)} vs {list(b)}"
    for k in a:
        x, y = a[k], b[k]
        if isinstance(x, dict) and x.get("type") == "choice" and y.get("type") == "choice":
            if x["choice"] != y["choice"] or list(x["probabilities"]) != list(y["probabilities"]):
                return False, f"{k}: {x['choice']} vs {y['choice']}"
            d = max(abs(x["probabilities"][o] - y["probabilities"][o]) for o in x["probabilities"])
            dc = abs(x["confidence"] - y["confidence"])
            if d > EPS or dc > EPS:
                return False, f"{k}: probabilities off by {d:.1e}, confidence by {dc:.1e}"
        elif x != y:
            return False, f"{k}: {x} vs {y}"
    return True, ""


def balanced(items: list, n: int) -> list[list]:
    size, extra = divmod(len(items), n)
    out, i = [], 0
    for j in range(n):
        m = size + (j < extra)
        out.append(items[i:i + m])
        i += m
    return out


def import_agent():
    """agent.py's globals for the rules (its Mac functions raise instead of acting)."""
    import agent
    import mac_actions
    for name in MAC_LIVE:
        if callable(getattr(mac_actions, name, None)):
            def live(*a, _name=name, **k):
                raise RuntimeError(f"check_ollama: mac_actions.{_name} would act on this Mac")
            setattr(mac_actions, name, live)
    return agent


# ---------------------------------------------------------------- splitting and merging

def check_split(label: str, crit: dict, rounds: int, here: str | None = HERE_TEXT,
                boost: dict | None = None) -> dict | None:
    """One pass, target (crit) and risky, through OllamaServer.post: Ollama's limits, the
    parts, the final round and the merged answer, against the whole list's."""
    with Fake(boost=boost or {}) as fake:
        server = ollama_server(fake, here=here)
        q = choice_q(crit)
        status, raw = post(server, {"target": q, "risky": NOUL})
    name = f"split {label}"
    if not check(f"{name}: 200", status == 200, f"{status} {raw[:200]!r}"):
        return None
    data = json.loads(raw)
    n = len(crit)
    specials = {"none"} | ({here} if here else set())
    sp = [k for k in crit if k in specials]
    regular = [k for k in crit if k not in specials]
    check(f"{name}: within Ollama's limits", not fake.violations, fake.violations[:2])
    check(f"{name}: each of its {len(fake.sent)} requests names {MODEL} and says keep_alive -1",
          all(b.get("model") == MODEL and b.get("keep_alive") == -1 for b in fake.sent))
    check(f"{name}: each request has the pass's state", all(b.get("state") == STATE
                                                            for b in fake.sent))
    whole = fake.answer(q)
    if n <= local_ollama.OPTIONS:
        sent = json.loads(fake.replies[0])
        want = {**sent, "answers": {k: llama_view(a) for k, a in sent["answers"].items()}}
        check(f"{name}: one request, and its reply as Ollama sent it (usage too) but for each "
              "choice's confidence: its choice's probability, as llama-server's",
              len(fake.sent) == 1 and data == want and list(data) == list(sent)
              and data["usage"] == sent["usage"]
              and data["answers"]["target"]["confidence"] == llama_view(whole)["confidence"]
              != whole["confidence"], f"{len(fake.sent)} requests")
        return data
    wire = [(k, q2) for b in fake.sent for k, q2 in b["questions"].items()]
    parts = [q2 for k, q2 in wire if re.fullmatch(r"target~\d+", k)]
    p_n = math.ceil(len(regular) / (local_ollama.OPTIONS - len(sp)))
    check(f"{name}: {p_n} parts first ({len(regular)} options and {len(sp)} specials)",
          len(parts) == p_n and [k for k, _ in wire if re.fullmatch(r"target~\d+", k)]
          == [f"target~{j + 1}" for j in range(p_n)], len(parts))
    regs = [[k for k in p["criteria"] if k not in specials] for p in parts]
    sizes = [len(p["criteria"]) for p in parts]
    check(f"{name}: parts balanced ({min(map(len, regs))}-{max(map(len, regs))} options "
          f"and the specials), 2 to 26 options each",
          max(map(len, regs)) - min(map(len, regs)) <= 1 and all(2 <= s <= 26 for s in sizes),
          sizes)
    check(f"{name}: the parts are the list in order, cut in runs",
          sum(regs, []) == regular and all(list(p["criteria"]) == [k for k in crit
                                                                   if k in p["criteria"]]
                                           for p in parts))
    check(f"{name}: every part has the list's specials {sp}",
          all(all(s in p["criteria"] for s in sp) for p in parts))
    check(f"{name}: parts keep the question's type, instructions and descriptions",
          all(p["type"] == "choice" and p["instructions"] == q["instructions"]
              and all(p["criteria"][k] == crit[k] for k in p["criteria"]) for p in parts))
    final = fake.sent[-1]["questions"]
    check(f"{name}: the last request asks target itself, after the parts",
          list(final) == ["target"] and final["target"]["instructions"] == q["instructions"])
    fkeys = list(final["target"]["criteria"])
    if rounds == 2:
        each = 2 if sum(min(2, len(c)) for c in regs) + len(sp) <= 26 else 1
        best = set()
        for c in regs:
            best.update(sorted(c, key=lambda k: -fake.weight(q, k))[:each])
        want = [k for k in crit if k in best or k in sp]
        check(f"{name}: final round: the best {each} of each part and the specials "
              f"({len(want)} options)", fkeys == want, f"{len(fkeys)} options")
    else:
        check(f"{name}: final round within 26 options, with the specials",
              2 <= len(fkeys) <= 26 and all(s in fkeys for s in sp), len(fkeys))
    got_rounds = max(e["round"] for e in server.wire)
    check(f"{name}: {rounds} rounds", got_rounds == rounds, got_rounds)
    a = data["answers"].get("target")
    if not check(f"{name}: answered", isinstance(a, dict)):
        return data
    p = a["probabilities"]
    d = max(abs(p[k] - whole["probabilities"][k]) for k in crit)
    check(f"{name}: merged: every option, in the list's order, adding up to 1",
          a["type"] == "choice" and list(p) == list(crit) and abs(math.fsum(p.values()) - 1) < EPS)
    check(f"{name}: merged probabilities are the whole list's (off by {d:.1e})", d < EPS)
    check(f"{name}: choice {a['choice']!r} is the whole list's and the most likely",
          a["choice"] == whole["choice"] == max(p, key=p.__getitem__))
    check(f"{name}: confidence {a['confidence']:.4f} is the merged answer's p(choice), as "
          "llama-server's for the whole list",
          a["confidence"] == p[a["choice"]]
          and abs(a["confidence"] - llama_view(whole)["confidence"]) < EPS)
    check(f"{name}: risky as Ollama answered it; reply: model, answers (in order), ollama",
          data["answers"].get("risky") == fake.answer(NOUL)
          and list(data) == ["model", "answers", "ollama"]
          and list(data["answers"]) == ["target", "risky"]
          and data["ollama"]["split"] == ["target"]
          and data["ollama"]["requests"] == len(fake.sent))
    return data


@test
def splits():
    none_inside = {f"key {i:03d}": f"keys {i}" for i in range(42)}
    none_inside["none"] = None
    none_inside["key last"] = "the last keys"
    check_split("26 = 24 + HERE + none", options(26), 1)
    check_split("26 without specials", options(26, ()), 1)
    check_split("27 without specials", options(27, ()), 2)
    check_split("27 with none", options(27, ("none",)), 2)
    check_split("27 with HERE and none", options(27), 2)
    check_split("27 with HERE and none, no HERE known", options(27), 2, here=None)
    check_split("44, none second to last", none_inside, 2)
    check_split("136 with HERE and none", options(136), 2)
    check_split("255 without specials", options(255, ()), 2)
    check_split("255 with HERE and none", options(255), 2)
    check_split("400 with HERE and none (one a part)", options(400), 2)
    check_split("700 without specials", options(700, ()), 3)


@test
def specials_win():
    data = check_split("136, none far the most likely", options(136), 2, boost={"none": 1e6})
    a = (data or {}).get("answers", {}).get("target") or {}
    check("special: none chosen, from the final round", a.get("choice") == "none"
          and a["probabilities"]["none"] > 0.99)
    data = check_split("136, HERE far the most likely", options(136), 2,
                       boost={HERE_TEXT: 1e6})
    a = (data or {}).get("answers", {}).get("target") or {}
    check("special: HERE chosen, from the final round", a.get("choice") == HERE_TEXT)
    data = check_split("136, the last part's first option", options(136), 2,
                       boost={"item 0113": 1e6})
    a = (data or {}).get("answers", {}).get("target") or {}
    check("a part's option chosen", a.get("choice") == "item 0113")


@test
def confidence_as_llama():
    """Every choice's confidence as llama-server gives it: its choice's probability, the
    measure agent.py's STEPS_SURE, PICK_SURE and TARGET_SURE were set for."""
    agent = import_agent()
    steps = {"type": "choice", "instructions": "How many separate actions does it take?",
             "criteria": dict(agent.STEP_COUNTS)}
    fixed = {"1": 0.80, "2": 0.10, "3": 0.05, "4": 0.05}
    got = {}
    for kind in ("ollama", "llama"):
        with Fake(kind, fixed=fixed) as fake:
            server = ollama_server(fake) if kind == "ollama" else llama_server(fake.url)
            status, raw = post(server, {"steps_needed": steps, "risky": NOUL})
            got[kind] = json.loads(raw)["answers"]
            if kind == "ollama":
                sent = json.loads(fake.replies[0])["answers"]
    a, own = got["ollama"]["steps_needed"], sent["steps_needed"]["confidence"]
    check(f"confidence: steps_needed '1' at 0.8 through Ollama: 0.8, its probability, as "
          f"llama-server's (Ollama's own: {own:.3f})",
          a["confidence"] == a["probabilities"]["1"] == got["llama"]["steps_needed"]["confidence"]
          and abs(a["confidence"] - 0.8) < EPS and abs(own - 0.489) < 0.001, a)
    check(f"confidence: agent.needed() is 1 through Ollama, as through llama-server (with "
          f"Ollama's own confidence: {agent.needed(sent)})",
          agent.needed(got["ollama"]) == agent.needed(got["llama"]) == 1
          and agent.needed(sent) == agent.MAX_STEPS)
    with Fake() as fake:
        status, raw = post(ollama_server(fake), {"risky": NOUL, "other": dict(NOUL)})
        check("confidence: a reply without a choice goes back byte for byte",
              status == 200 and raw == fake.replies[0])
    with Fake() as fake:
        qs = {**{f"q{i:02d}": {"type": "noul", "instructions": f"Is it number {i}?"}
                 for i in range(64)}, "steps_needed": steps, "target": choice_q(options(22))}
        status, raw = post(ollama_server(fake), qs)
        answers = json.loads(raw)["answers"]
        wrong = [k for k, x in answers.items() if x.get("type") == "choice"
                 and x["confidence"] != x["probabilities"][x["choice"]]]
        check("confidence: a pass of 66 questions (2 requests): its choices' confidences are "
              "their probabilities, the rest as Ollama answered",
              status == 200 and len(fake.sent) == 2 and not wrong
              and all(answers[k] == fake.answer(q) for k, q in qs.items() if q["type"] == "noul")
              and answers["target"] == llama_view(fake.answer(qs["target"])), wrong)
    unchanged = [{"type": "noul", "noul": 0.3}, {"type": "choice", "choice": "a"},
                 {"type": "choice", "choice": "z", "probabilities": {"a": 1.0}},
                 {"type": "choice", "choice": "a", "probabilities": {"a": True}},
                 {"type": "choice", "choice": "a", "probabilities": {"a": math.nan}},
                 {"type": "choice", "choice": "a", "probabilities": {"a": 0.7},
                  "confidence": 0.7}, "text", None]
    check("confidence: as_llama leaves alone what isn't a choice with its choice's probability "
          "(the same object)", all(local_ollama.as_llama(x) is x for x in unchanged))
    x = {"type": "choice", "choice": "a", "probabilities": {"a": 0.7, "b": 0.3},
         "confidence": 0.12}
    check("confidence: as_llama: a new answer, only its confidence changed",
          local_ollama.as_llama(x) == {**x, "confidence": 0.7} and x["confidence"] == 0.12)


@test
def packing():
    with Fake() as fake:
        server = ollama_server(fake)
        qs = {f"q{i:02d}": {"type": "noul", "instructions": f"Is it number {i}?"}
              for i in range(70)}
        status, raw = post(server, qs)
        data = json.loads(raw)
        sizes = [len(b["questions"]) for b in fake.sent]
        check("pack: 70 questions: requests of 64 and 6, in order",
              status == 200 and sizes == [64, 6]
              and [k for b in fake.sent for k in b["questions"]] == list(qs), sizes)
        check("pack: 70 questions: each answered as Ollama answered it, in order",
              list(data["answers"]) == list(qs)
              and all(data["answers"][k] == fake.answer(q) for k, q in qs.items()))
    with Fake() as fake:
        server = ollama_server(fake)
        qs = {**{f"q{i:02d}": {"type": "noul", "instructions": f"Is it number {i}?"}
                 for i in range(60)}, "target": choice_q(options(136))}
        status, raw = post(server, qs)
        sizes = [len(b["questions"]) for b in fake.sent]
        check("pack: 60 questions and a 136-option choice: 60, its 6 parts together, final",
              status == 200 and sizes == [60, 6, 1]
              and list(fake.sent[1]["questions"]) == [f"target~{j}" for j in range(1, 7)],
              sizes)
    with Fake() as fake:
        server = ollama_server(fake)
        qs = {**{f"a{i:02d}": {"type": "noul", "instructions": f"Is it A{i}?"}
                 for i in range(30)}, "target": choice_q(options(136)),
              **{f"b{i:02d}": {"type": "noul", "instructions": f"Is it B{i}?"}
                 for i in range(30)}}
        status, raw = post(server, qs)
        sizes = [len(b["questions"]) for b in fake.sent]
        order = [k.split("~")[0] for b in fake.sent[:2] for k in b["questions"]]
        check("pack: a long choice between 30 and 30 questions: 64 and 2 in order, then final",
              status == 200 and sizes == [64, 2, 1]
              and order == list(qs)[:30] + ["target"] * 6 + list(qs)[31:], sizes)
        check("pack: ... and the answers in the pass's order", list(json.loads(raw)["answers"])
              == list(qs))
    with Fake() as fake:
        server = ollama_server(fake, context=UNBOUND)  # by question count (tokens: token_cap)
        qs = {f"c{i:02d}": choice_q(options(255, tag=f"c{i}"), f"Which one, {i}?")
              for i in range(16)}
        status, raw = post(server, qs)
        data = json.loads(raw)
        sizes = [len(b["questions"]) for b in fake.sent]
        where = collections.defaultdict(set)
        for r, b in enumerate(fake.sent):
            for k in b["questions"]:
                where[k.split("~")[0]].add(r)
        check("pack: 16 choices of 255 (11 parts each): requests of 55, 55, 55, 11, then 16 "
              "finals", status == 200 and sizes == [55, 55, 55, 11, 16], sizes)
        check("pack: each choice's 11 parts in one request",
              all(len(where[k] - {4}) == 1 for k in qs))
        ok = all(same_answers({k: data["answers"][k]}, {k: llama_view(fake.answer(q))})[0]
                 for k, q in qs.items())
        check("pack: 16 merged answers, each the whole list's", ok and not fake.violations)
    with Fake() as fake:
        server = ollama_server(fake, context=UNBOUND)
        q = choice_q(options(2000, ()))
        status, raw = post(server, {"target": q, "risky": NOUL})
        sizes = [len(b["questions"]) for b in fake.sent]
        rounds = [e["round"] for e in server.wire]
        check("pack: 2000 options: 77 parts in requests of 64 and 13 (and risky), then 3 "
              "parts of their best, then final", status == 200 and sizes == [64, 14, 3, 1]
              and rounds == [1, 1, 2, 3], f"{sizes} {rounds}")
        check("pack: 2000 options: the whole list's answer", status == 200 and same_answers(
            {"target": json.loads(raw)["answers"]["target"]},
            {"target": llama_view(fake.answer(q))})[0]
            and not fake.violations)


@test
def token_cap():
    """Requests within the model's context, by local_dm's estimate: a split pass's parts each
    repeat their question's instructions and specials, so its requests can hold more than the
    pass that local_dm kept to its budget."""
    pk = local_ollama._pack
    check("cap: _pack without sizes is by question count alone (64)",
          [len(r) for r in pk([[i] for i in range(70)])] == [64, 6])
    check("cap: _pack by size: units until the next would pass the cap",
          pk([["a"], ["b"], ["c"]], lambda u: 10, 5, 25) == [["a", "b"], ["c"]])
    check("cap: _pack: a question's parts move on together when they fit in one request",
          pk([["a"], ["b1", "b2"]], lambda u: 10, 0, 25) == [["a"], ["b1", "b2"]])
    check("cap: _pack: parts too big for one request together are cut where the cap is",
          pk([["g1", "g2", "g3"]], lambda u: 10, 0, 25) == [["g1", "g2"], ["g3"]])
    check("cap: _pack: a unit bigger than the cap alone goes in a request of its own",
          pk([["a"], ["big"], ["b"]], lambda u: 100 if u == "big" else 10, 0, 25)
          == [["a"], ["big"], ["b"]])
    # a pass within its budget whose parts aren't: long instructions repeated in 11 parts
    ins = "Which of the things on the screen should be clicked for the command? " * 6
    qs = {"risky": NOUL, "target": choice_q(options(255), ins)}
    est = local_dm.estimate_tokens(STATE, qs)
    context = math.ceil((est + 10) / 0.9)  # the pass fits the budget this context allows
    with Fake() as fake:
        server = ollama_server(fake, context=context)
        status, raw = post(server, qs)
        sizes = [local_dm.estimate_tokens(b["state"], b["questions"], server.ratio)
                 for b in fake.sent]
        first = [b for b, e in zip(fake.sent, server.wire) if e["round"] == 1]
        all_parts = {k: q for b in first for k, q in b["questions"].items()}
        once = local_dm.estimate_tokens(STATE, all_parts, server.ratio)
        a = json.loads(raw)["answers"] if status == 200 else {}
        check(f"cap: a pass of {est} estimated tokens (budget {server.settings.budget}): its "
              f"parts ({once}, over the cap {server.cap}) in {len(first)} requests, each within "
              "it", status == 200 and est <= server.settings.budget < once and len(first) > 1
              and all(n <= server.cap for n in sizes) and not fake.violations,
              f"{sizes} cap {server.cap}")
        check("cap: ... and the same answers as the whole list's",
              same_answers({"target": a.get("target")},
                           {"target": llama_view(fake.answer(qs["target"]))})[0]
              and a.get("risky") == fake.answer(NOUL))
    for ctx in (16384, None):
        with Fake() as fake:
            post(ollama_server(fake, context=ctx), SPLIT)
            capped = [list(b["questions"]) for b in fake.sent]
        with Fake() as fake:
            post(ollama_server(fake, context=UNBOUND), SPLIT)
            free = [list(b["questions"]) for b in fake.sent]
        check(f"cap: context {ctx or 'unknown (cap: the budget)'}: a 79-option pass's requests "
              "as without a cap", capped == free and len(free) == 2, f"{capped} vs {free}")
    with Fake() as fake:
        server = ollama_server(fake)  # context unknown: the pass budget is the cap
        qs = {f"c{i:02d}": choice_q(options(255, tag=f"c{i}"), f"Which one, {i}?")
              for i in range(16)}
        status, raw = post(server, qs)
        sizes = [local_dm.estimate_tokens(b["state"], b["questions"], server.ratio)
                 for b in fake.sent]
        data = json.loads(raw) if status == 200 else {"answers": {}}
        check(f"cap: 16 choices of 255 with no context known: {len(sizes)} requests within the "
              f"budget {server.cap}, the same merged answers",
              status == 200 and all(n <= server.cap for n in sizes) and not fake.violations
              and all(same_answers({k: data["answers"].get(k)},
                                   {k: llama_view(fake.answer(q))})[0] for k, q in qs.items()),
              sizes)


@test
def unanswered():
    for label, kw, requests in (("a part's answer missing", {"omit": {"target~2"}}, 1),
                                ("the final answer missing", {"omit": {"target"}}, 2),
                                ("a part answered as a noul", {"garble": {"target~1": "noul"}},
                                 1),
                                ("a part's probabilities all 0", {"garble": {"target~3":
                                                                             "zeros"}}, 1),
                                ("a part's probabilities NaN", {"garble": {"target~3": "nan"}},
                                 1),
                                ("the final answer NaN", {"garble": {"target": "nan"}}, 2)):
        with Fake(**kw) as fake:
            server = ollama_server(fake)
            status, raw = post(server, {"target": choice_q(options(136)), "risky": NOUL})
            data = json.loads(raw)
            check(f"unanswered: {label}: target left out, risky kept, {requests} request(s)",
                  status == 200 and list(data["answers"]) == ["risky"]
                  and len(fake.sent) == requests, f"{status} {list(data.get('answers', {}))}")


@test
def errors_converted():
    with Fake(always=400) as fake:
        server = ollama_server(fake)
        status, raw = post(server, {"risky": NOUL})
        check("error: Ollama's 400 {error: text} reaches local_dm as llama-server's",
              status == 400 and json.loads(raw) == llama_err(400, "fault 400 (check_ollama)"),
              raw)
    for code, kind in ((404, "not_found_error"), (500, "server_error"),
                       (503, "unavailable_error"), (429, "invalid_request_error")):
        with Fake(always=code) as fake:
            status, raw = post(ollama_server(fake), {"risky": NOUL})
            check(f"error: {code} as {kind}", status == code
                  and json.loads(raw)["error"] == {"code": code, "type": kind,
                                                   "message": "fault %d (check_ollama)" % code})
    with Fake() as fake:
        fake.fault_next(500, 1)
        status, raw = post(ollama_server(fake), {"target": choice_q(options(136)),
                                                 "risky": NOUL})
        check("error: a split pass's final request fails: its status, its message, which "
              "request", status == 500 and json.loads(raw)["error"]["message"]
              == "fault 500 (check_ollama) (request 2 of this pass to Ollama)", raw)
    with Fake(deliberate=True) as fake:
        server = ollama_server(fake)
        status, raw = server.post(b"{not json")
        sent = fake.log[-1][2]
        check("error: a body that isn't JSON goes as it is; Ollama's 400 as llama-server's",
              status == 400 and json.loads(raw)["error"]["message"]
              == "unexpected end of JSON input" and sent is None)
        status, raw = server.post(json.dumps({"model": "x", "state": "s"}).encode())
        sent = fake.log[-1][2]
        check("error: a body without questions: forwarded with the model and keep_alive -1",
              status == 400 and sent.get("model") == MODEL and sent.get("keep_alive") == -1
              and json.loads(raw)["error"]["message"] == "questions must contain 1–64 fields")
        status, raw = post(server, {"one": choice_q({"only": None})})
        check("error: a 1-option choice: Ollama's 400, passed on (see the report)",
              status == 400 and "2–26" in json.loads(raw)["error"]["message"])


# ---------------------------------------------------------------- local_dm's ladder

FAULTS = (400, 404, 422, 429, 500, 503, "slow", "badjson", "close")
UNSPLIT = {"action": ACTION_Q, "risky": NOUL, "target": choice_q(options(22))}
SPLIT = {"action": ACTION_Q, "risky": NOUL, "target": choice_q(options(79))}


def norm(text: str, server) -> str:
    """A server's own words taken out: what is left must be the same for both."""
    text = re.sub(r" \(request \d+ of this pass to Ollama\)", "", text)
    text = text.replace(server._unreachable(), "<unreachable>")
    for status, msg in sorted(server.base.errors.items(), key=lambda kv: -len(kv[1])):
        text = text.replace(msg, f"<error {status}>")
    for words in sorted(set(server.on_503), key=len, reverse=True):  # its 503, in its words
        text = text.replace(f"{server.name} {words}", "<server> <503>")
    return text.replace(server.name, "<server>")


def ladder(kind: str, fault, mode: str, strict: bool, questions: dict) -> dict:
    """A pass through run_pass, after a clean one (a kept-alive connection, as later passes
    have), with `fault` on its first request (once), its second (final: a split pass's final
    round), or all (always); refused: nothing listens."""
    fake = None if fault == "refused" else Fake(kind)
    url = closed_url() if fake is None else fake.url
    timeout = 0.5 if fault == "slow" else 30.0
    server = (ollama_server(fake, timeout, url=url) if kind == "ollama"
              else llama_server(url, timeout))
    out = {"answers": None, "error": None, "raw_error": None}
    with said() as lines:
        if fake is not None:
            server.run_pass(a_pass({"warm": NOUL}))
            if mode == "always":
                fake.always = fault
            else:
                fake.fault_next(fault, 1 if mode == "final" else 0)
        n0 = len(server.passes)
        try:
            out["answers"] = server.run_pass(a_pass(questions), strict)
        except decide.DecisionError as e:
            out["error"] = (type(e).__name__, norm(str(e), server))
            out["raw_error"] = str(e)
    out["passes"] = [(e["kind"], e["retry"], tuple(e["keys"]), e["status"], e["strict"])
                     for e in server.passes[n0:]]
    out["said"] = [norm(s, server) for s in lines]
    out["raw_said"] = list(lines)
    out["requests"] = len(fake.sent) if fake else 0
    if fake is not None:
        out["violations"] = fake.violations
        fake.close()
    return out


def same_run(a: dict, b: dict) -> tuple[bool, str]:
    for k in ("passes", "error", "said"):
        if a[k] != b[k]:
            return False, f"{k}: llama-server {a[k]} vs Ollama {b[k]}"
    if (a["answers"] is None) != (b["answers"] is None):
        return False, "answers vs an error"
    if a["answers"] is not None:
        ok, why = same_answers(a["answers"], b["answers"])
        if not ok:
            return False, why
    if b.get("violations"):
        return False, f"over Ollama's limits: {b['violations'][:2]}"
    return True, ""


def _story(run: dict) -> str:
    steps = " ".join(f"{r or 'first'}:{s}" for _, r, _, s, _ in run["passes"])
    end = (f"raises {run['error'][0]}" if run["error"] else
           f"{len(run['answers'])} answered")
    return f"{steps} -> {end}"


@test
def ladder_equivalence():
    shapes = (("whole", UNSPLIT, ("once", "always")),
              ("split", SPLIT, ("once", "final", "always")))
    for fault in FAULTS + ("refused",):
        runs, bad, story = 0, [], {}
        for strict in (False, True):
            for shape, qs, modes in shapes:
                for mode in (("always",) if fault == "refused" else modes):
                    llama = ladder("llama", fault, "once" if mode == "final" else mode, strict, qs)
                    ollama = ladder("ollama", fault, mode, strict, qs)
                    runs += 1
                    ok, why = same_run(llama, ollama)
                    if not ok:
                        bad.append(f"{shape} {mode}{' strict' if strict else ''}: {why}")
                    story.setdefault((mode, strict), _story(llama))
        first = "; ".join(f"{m}{' strict' if s else ''}: {t}" for (m, s), t in story.items()
                          if m != "final")
        check(f"ladder {fault}: {runs} runs (whole and split passes, the fault on the first, "
              f"the final or every request; lenient and strict) as with llama-server [{first}]",
              not bad, " | ".join(bad[:2]))


@test
def wording():
    """The lines about a pass name the server that answers it."""
    bad, n = [], 0
    for fault in FAULTS:
        for strict in (False, True):
            runs = [ladder(kind, fault, "always", strict, SPLIT) for kind in ("llama", "ollama")]
            n += 1
            words = [r["raw_said"] + ([r["raw_error"]] if r["raw_error"] else []) for r in runs]
            ours = [re.sub(r" \(request \d+ of this pass to Ollama\)", "", w) for w in words[1]]
            if (any("llama-server" in w for w in words[1])
                    or ["llama-server" in w for w in words[0]] != ["Ollama" in w for w in ours]):
                bad.append(f"{fault}{' strict' if strict else ''}: {words}")
    check(f"wording: in {n} faulty passes Ollama's lines and errors name Ollama where "
          "llama-server's name llama-server, and never llama-server", not bad, bad[:2])
    want = {(503, False): (["  (Ollama is busy)"], None),
            (503, True): ([], "Ollama is busy"),
            ("slow", False): (["  (Ollama took over 0.5 s: skipped)"], None),
            ("slow", True): ([], "Ollama took over 0.5 s"),
            (400, False): (["  (Ollama turned down action, risky, target: fault 400 "
                            "(check_ollama))"], None),
            (500, False): (["  (Ollama failed on action, risky, target: fault 500 "
                            "(check_ollama))"], None)}
    got = {k: (r["raw_said"], r["raw_error"]) for k in want
           for r in [ladder("ollama", k[0], "always", k[1], UNSPLIT)]}
    check("wording: Ollama's 503 (its queue is full): 'Ollama is busy'; a timeout, a 400, a "
          "500: 'Ollama ...'", got == want,
          [f"{k}: {got[k]}" for k in want if got[k] != want[k]][:2])
    want = {(503, False): (["  (llama-server is still loading)"], None),
            (503, True): ([], "llama-server is still loading the model"),
            ("slow", False): (["  (llama-server took over 0.5 s: skipped)"], None),
            (400, False): (["  (llama-server turned down action, risky, target: fault 400 "
                            "(check_ollama))"], None)}
    got = {k: (r["raw_said"], r["raw_error"]) for k in want
           for r in [ladder("llama", k[0], "always", k[1], UNSPLIT)]}
    check("wording: llama-server's lines as before", got == want,
          [f"{k}: {got[k]}" for k in want if got[k] != want[k]][:2])


@test
def calibration_and_timeouts():
    with Fake() as fake:
        server = ollama_server(fake)
        server.run_pass(a_pass(UNSPLIT))
        tokens = json.loads(fake.replies[0])["usage"]["input_tokens"]
        check("calibration: a pass in one request: served is Ollama's input_tokens",
              server.passes[-1]["served"] == tokens, server.passes[-1]["served"])
        got = server.run_pass(a_pass(SPLIT))
        check("calibration: a split pass: served is None (no calibration on it)",
              server.passes[-1]["served"] is None and len(got) == 3)
    with Fake(delay=0.35) as fake:
        server = ollama_server(fake, timeout=0.5)
        t = time.monotonic()
        got = server.run_pass(a_pass(SPLIT))
        took = time.monotonic() - t
        check(f"timeout: each request has its own (2 requests of 0.35 s in {took:.2f} s, "
              "timeout 0.5 s)", len(got) == 3 and server.passes[-1]["status"] == 200
              and took > 0.6)
    with Fake() as fake:
        server = ollama_server(fake, timeout=0.5)
        fake.fault_next("slow")
        with said() as lines:
            got = server.run_pass(a_pass(UNSPLIT))
        n = len(fake.sent)
        time.sleep(1.3)
        check("timeout: a request without a reply in time is never sent again",
              got == {} and server.passes[-1]["status"] == "timeout" and n == 1
              and len(fake.sent) == 1, f"{lines} {len(fake.sent)}")
        got = server.run_pass(a_pass(UNSPLIT))
        check("timeout: the next pass on a new connection", len(got) == 3)
    with Fake(delay=0.05) as fake:
        server = ollama_server(fake)
        outs: list = []
        threads = [threading.Thread(target=lambda: outs.append(server.run_pass(a_pass(SPLIT))))
                   for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        check("lane: three threads' split passes, one request on the wire at a time",
              fake.max_active == 1 and len(outs) == 3 and all(len(o) == 3 for o in outs),
              fake.max_active)


# ---------------------------------------------------------------- which server, the start

@contextlib.contextmanager
def start(local: str | None = None, env_url: str | None = None, env_model: str | None = None,
          fallback: str | None = None):
    """decide's addresses and local_ollama's fallback as a test needs them, nothing found."""
    local_ollama._FOUND.clear()
    try:
        with patched(decide, LOCAL=local or closed_url(), ENV_URL=env_url, ENV_MODEL=env_model), \
                patched(local_ollama, FALLBACK=fallback or closed_url()), said() as lines:
            yield lines
    finally:
        local_ollama._FOUND.clear()


def calls(fake: Fake) -> list[str]:
    return [f"{m} {p}" for m, p, _ in fake.log]


OLLAMA_START = ["GET /api/version", "POST /api/show", "GET /api/ps", f"POST {PATH}",
                "GET /api/ps"]


@test
def detection():
    with Fake() as fake, start(fallback=fake.url) as lines:
        jev = decide.Jev("", decide.LOCAL, decide.LOCAL_MODEL)
        dm = local_dm.client(jev, RULES, wait=True)
        llama_host = jev.host
    check("fallback: nothing at llama-server's address, DECISIONS_URL unset: Ollama at its own",
          isinstance(dm, local_dm.LocalDM) and isinstance(dm.server, local_ollama.OllamaServer)
          and dm.url == fake.url and dm.model == MODEL and dm.last_model == MODEL
          and dm.server.base.host == fake.host)
    check("fallback: Ollama's start: version, model, loaded, warm-up, context",
          calls(fake) == ["GET /api/version"] + OLLAMA_START, calls(fake))
    check("fallback: one line names the server, its version and the model",
          lines[:1] == [f"Decision server: Ollama 0.40.24 at {fake.host}, model {MODEL} "
                        f"(nothing answers at {llama_host})"], lines[:1])
    check("fallback: the warm-up says how long it took, and the model's context",
          len(lines) == 2 and re.fullmatch(
              rf"{re.escape(MODEL)} was loaded already \(answered in \d+\.\d\d s; context "
              r"16,384 tokens\); Ollama keeps it loaded", lines[1]), lines[1:])
    warm = [b for m, p, b in fake.log if m == "POST" and p == PATH]
    check("fallback: the warm-up names the model and says keep_alive -1",
          len(warm) == 1 and warm[0]["model"] == MODEL and warm[0]["keep_alive"] == -1)

    with Fake() as fake, start(fallback=fake.url) as lines:
        jev = decide.Jev("", decide.LOCAL, decide.LOCAL_MODEL)
        first = local_dm.client(jev, RULES, wait=True)
        n = len(fake.log)
        again = local_dm.client(decide.Jev("", decide.LOCAL, decide.LOCAL_MODEL), RULES,
                                wait=False)
        other = local_dm.client(decide.Jev("", decide.LOCAL, "d1:3b"), RULES, wait=False)
    check("no wait (run.py's clients): what the start found, with no request",
          isinstance(again.server, local_ollama.OllamaServer) and again.url == fake.url
          and again.server.context == first.server.context == 16384
          and again.server.version == "0.40.24" and len(fake.log) == n)
    check("no wait, another model than the start's: llama-server's client, no request",
          type(other.server) is local_dm.LocalServer and len(fake.log) == n)

    with Fake() as fake, start(fallback=fake.url) as lines:
        url = decide.LOCAL
        with patched(decide, ENV_URL=url):
            try:
                local_dm.client(decide.Jev("", url, decide.LOCAL_MODEL), RULES, wait=True)
                err = ""
            except decide.DecisionError as e:
                err = str(e)
    check("no fallback when DECISIONS_URL is set: llama-server's message, Ollama not asked",
          err.startswith("Could not reach") and "Ollama" not in err and fake.log == [], err)

    with Fake() as fake, start(fallback=fake.url):
        try:
            local_dm.client(decide.Jev("", closed_url(), decide.LOCAL_MODEL), RULES, wait=True)
            err = ""
        except decide.DecisionError as e:
            err = str(e)
    check("no fallback for another address (--url): llama-server's message",
          err.startswith("Could not reach") and fake.log == [], err)

    with start() as lines:
        there = local_ollama.FALLBACK.split("/")[2]
        try:
            local_dm.client(decide.Jev("", decide.LOCAL, decide.LOCAL_MODEL), RULES, wait=True)
            err = ""
        except decide.DecisionError as e:
            err = str(e)
    check("nothing at either address: llama-server's message, and how to start Ollama",
          err.startswith("Could not reach") and err.endswith(
              f"mode shows. Nor does Ollama answer at {there}: to use Ollama, open the Ollama "
              "app or run: ollama serve."), err)

    with Fake("llama") as fake, start(local=fake.url) as lines:
        jev = decide.Jev("", decide.LOCAL, decide.LOCAL_MODEL)
        dm = local_dm.client(jev, RULES, wait=True)
    check("llama-server at its address: as before (one GET /health, nothing printed)",
          type(dm.server) is local_dm.LocalServer and calls(fake) == ["GET /health"]
          and dm.url == jev.url and dm.model == decide.LOCAL_MODEL and lines == [],
          f"{calls(fake)} {lines}")

    with Fake("llama", health=[503, 503]) as fake, start(local=fake.url) as lines:
        dm = local_dm.client(decide.Jev("", decide.LOCAL, decide.LOCAL_MODEL), RULES)
    check("llama-server loading (503, 503, 200): waits as before, no other request",
          type(dm.server) is local_dm.LocalServer and calls(fake) == ["GET /health"] * 3
          and lines == ["llama-server is loading the model…"], f"{calls(fake)} {lines}")

    with Fake("llama", health=["slow"], slow_s=0.8) as fake, start(local=fake.url), \
            patched(local_dm, HEALTH_S=0.3):
        dm = local_dm.client(decide.Jev("", decide.LOCAL, decide.LOCAL_MODEL), RULES)
    check("llama-server not answering GET /health in time: as before, no other request",
          type(dm.server) is local_dm.LocalServer and calls(fake) == ["GET /health"],
          calls(fake))

    with Fake("llama", health=[404]) as fake, start(local=fake.url):
        dm = local_dm.client(decide.Jev("", decide.LOCAL, decide.LOCAL_MODEL), RULES)
    check("a server that isn't Ollama and has no /health at /v1/systemone: one GET "
          "/api/version more, then as before", type(dm.server) is local_dm.LocalServer
          and calls(fake) == ["GET /health", "GET /api/version"], calls(fake))

    with Fake("llama", health=[404]) as fake, start():
        url = fake.url.replace(PATH, "/v1/decisions")
        with patched(decide, ENV_URL=url):
            dm = local_dm.client(decide.Jev("", url, decide.LOCAL_MODEL), RULES)
    check("another path (Ollaya's /v1/decisions): never asked whether it is Ollama",
          type(dm.server) is local_dm.LocalServer and calls(fake) == ["GET /health"],
          calls(fake))

    with Fake() as fake, start(env_url=fake.url) as lines:
        dm = local_dm.client(decide.Jev("", fake.url, decide.LOCAL_MODEL), RULES)
    check("Ollama at DECISIONS_URL: found by its 404 at /health and /api/version, model d1:2b",
          isinstance(dm.server, local_ollama.OllamaServer) and dm.model == MODEL
          and calls(fake) == ["GET /health", "GET /api/version"] + OLLAMA_START
          and lines[:1] == [f"Decision server: Ollama 0.40.24 at {fake.host}, model {MODEL}"],
          f"{calls(fake)} {lines[:1]}")

    with Fake() as fake, start(env_url=fake.url, env_model="d1:3b") as lines:
        try:
            local_dm.client(decide.Jev("", fake.url, "d1:3b"), RULES)
            err = ""
        except decide.DecisionError as e:
            err = str(e)
    check("DECISIONS_MODEL names a model Ollama hasn't: how to download it",
          err == "Ollama has no model called d1:3b. Download it with: ollama pull d1:3b"
          and lines[:1] == [f"Decision server: Ollama 0.40.24 at {fake.host}, model d1:3b"],
          err)

    with Fake(model="d1:2b-q8") as fake, start(env_url=fake.url):
        dm = local_dm.client(decide.Jev("", fake.url, "d1:2b-q8"), RULES)
    check("--model d1:2b-q8: Ollama asked for d1:2b-q8",
          dm.model == "d1:2b-q8" and all(b.get("model") == "d1:2b-q8"
                                         for m, p, b in fake.log if m == "POST"))

    with Fake() as ollama, Fake("llama") as llama:
        check("is_ollama: Ollama yes; llama-server, nothing there and a broken URL no",
              local_ollama.is_ollama(ollama.url) and not local_ollama.is_ollama(llama.url)
              and not local_ollama.is_ollama(closed_url()) and not local_ollama.is_ollama("x")
              and local_ollama.is_ollama(decide.Jev("", ollama.url, MODEL)))


@test
def trailing_slash():
    """DECISIONS_URL ending in a /: Ollama answers a POST there with a redirect (307)."""
    with Fake() as fake, start(env_url=fake.url + "/") as lines:
        dm = local_dm.client(decide.Jev("", fake.url + "/", decide.LOCAL_MODEL), RULES)
        got = dm.server.run_pass(a_pass(UNSPLIT))
    posts = sorted({p for m, p, _ in fake.log if m == "POST" and p != "/api/show"})
    check("slash: DECISIONS_URL ending in /: Ollama found, its requests at its path itself, a "
          "pass answered", isinstance(dm.server, local_ollama.OllamaServer)
          and dm.url == fake.url and posts == [PATH] and len(got) == 3
          and dm.server.passes[-1]["status"] == 200, f"{dm.url} {posts} {len(got)}")
    check("slash: the line names Ollama at its host", any(
        line.startswith(f"Decision server: Ollama 0.40.24 at {fake.host}, model {MODEL}")
        for line in lines), lines[:2])
    with Fake() as fake, start(env_url=fake.url + "/"):
        local_dm.client(decide.Jev("", fake.url + "/", decide.LOCAL_MODEL), RULES)
        again = local_dm.client(decide.Jev("", fake.url + "/", decide.LOCAL_MODEL), RULES,
                                wait=False)
    check("slash: run.py's later clients too", isinstance(again.server, local_ollama.OllamaServer)
          and again.url == fake.url)


@test
def start_checks():
    def ready(fake: Fake, path: str = PATH, **kw) -> tuple:
        url = fake.url.replace(PATH, path)
        jev = local_ollama._client(decide.Jev("", url, MODEL), url, MODEL)
        server = local_ollama.OllamaServer(jev, local_dm.Settings(), HERE_TEXT)
        with said() as lines:
            try:
                server.wait_ready()
                err = ""
            except decide.DecisionError as e:
                err = str(e)
        return server, lines, err

    with Fake(model="other") as fake:
        _, _, err = ready(fake)
        check("start: Ollama without the model: how to download it, before any decision",
              err == f"Ollama has no model called {MODEL}. Download it with: ollama pull "
                     f"{MODEL}" and not fake.sent and calls(fake)[-1] == "POST /api/show", err)
    with Fake(capabilities=["completion"]) as fake:
        _, _, err = ready(fake)
        check("start: a model that isn't a decision model: said, with what to use",
              err.startswith(f"{MODEL} isn't a decision model (Ollama lists what it does as: "
                             "completion)") and f"ollama pull {MODEL}" in err, err)
    with Fake(capabilities=None) as fake:
        _, _, err = ready(fake)
        check("start: /api/show without capabilities: taken as it is", err == "", err)
    with Fake(loaded=False) as fake:
        server, lines, err = ready(fake)
        check("start: the model not loaded: the warm-up loads it, and says how long",
              err == "" and fake.loaded and len(lines) == 1 and re.fullmatch(
                  rf"Ollama loaded {re.escape(MODEL)} in \d+\.\d s \(context 16,384 tokens\) "
                  "and keeps it loaded",
                  lines[0]), lines)
    with Fake(warm_delay=1.2) as fake, patched(local_dm, LOAD_WAIT_S=0.5):
        server, lines, err = ready(fake)
        check("start: a warm-up over LOAD_WAIT_S: said, and the start goes on",
              err == "" and lines[:1] == [f"(Ollama took over 0.5 s to load {MODEL}: the first "
                                          "command may wait for it)"], f"{err} {lines}")
    for ctx, budget, notes in ((16384, 7400, 0), (8192, 7372, 1), (4096, 3686, 2)):
        with Fake(context=ctx) as fake:
            server, lines, err = ready(fake)
            check(f"start: context {ctx}: pass budget {budget}, {notes} line(s) about it",
                  err == "" and server.settings.budget == budget and server.context == ctx
                  and server.settings.timeout == 30.0 and len(lines) == 1 + notes
                  and (notes < 2 or "OLLAMA_CONTEXT_LENGTH=16384 ollama serve" in lines[-1]),
                  f"{server.settings.budget} {lines}")
    with Fake(context=4096) as fake, start(env_url=fake.url):
        dm = local_dm.client(decide.Jev("", fake.url, decide.LOCAL_MODEL), RULES)
        again = local_dm.client(decide.Jev("", fake.url, decide.LOCAL_MODEL), RULES, wait=False)
    check("start: the budget goes to LocalDM's plans too, and to run.py's later clients",
          dm.settings.budget == dm.server.settings.budget == 3686
          and again.settings.budget == again.server.settings.budget == 3686)
    with Fake() as fake:
        _, _, err = ready(fake, "/v1/decisions")
        check("start: Ollama asked at another path: where it answers",
              err == f"Ollama answers decisions at {PATH}, not at /v1/decisions: use "
                     f"http://{fake.host}{PATH}", err)
    with Fake() as fake:
        _, lines, err = ready(fake, PATH + "/")
        check("start: Ollama asked at its path with a / at the end (its 307): where it answers, "
              "before any command",
              err == f"Ollama answers decisions at {PATH}, not at {PATH}/: use "
                     f"http://{fake.host}{PATH}" and not lines and not fake.sent, f"{err} {lines}")
    for status, want in ((405, f"Ollama answered 405 at {PATH}, where it answers decisions: "
                               "warm-up 405 (check_ollama)"),
                         (308, f"Ollama answered 308 at {PATH}, where it answers decisions: "
                               "warm-up 308 (check_ollama)"),
                         (401, f"{decide.ERRORS[401]}: warm-up 401 (check_ollama)"),
                         (403, f"{decide.ERRORS[403]}: warm-up 403 (check_ollama)")):
        with Fake(warm_status=status) as fake:
            _, lines, err = ready(fake)
            check(f"start: the warm-up answered {status}: said at the start, which every pass "
                  "would meet", err == want and not lines, f"{err} {lines}")
    with Fake(warm_status=500) as fake:
        _, lines, err = ready(fake)
        check("start: the warm-up answered 500: said, and the start goes on", err == ""
              and lines[:1] == ["(Ollama's first request: 500, warm-up 500 (check_ollama))"],
              f"{err} {lines}")
    for loaded, want in ((True, rf"{re.escape(MODEL)} was loaded already \(answered in "
                                r"\d+\.\d\d s\); Ollama keeps it loaded"),
                         (False, rf"Ollama loaded {re.escape(MODEL)} in \d+\.\d s and keeps "
                                 "it loaded")):
        with Fake(context=None, loaded=loaded) as fake:
            server, lines, err = ready(fake)
            check(f"start: no context in /api/ps ({'loaded' if loaded else 'loading'}): the line "
                  "without one, the budget as it was",
                  err == "" and len(lines) == 1 and re.fullmatch(want, lines[0])
                  and server.context is None and server.settings.budget == 7400
                  and server.cap == 7400, f"{err} {lines}")
    url = closed_url()
    jev = local_ollama._client(decide.Jev("", url, MODEL), url, MODEL)
    try:
        local_ollama.OllamaServer(jev, local_dm.Settings()).wait_ready()
        err = ""
    except decide.DecisionError as e:
        err = str(e)
    check("start: Ollama gone: how to start it", err.endswith(
        "Is Ollama running? Open the Ollama app or run: ollama serve"), err)


@test
def imports():
    code = ("import sys; sys.path[:0] = [sys.argv[1]]; import {mod}; "
            "print('local_dm' in sys.modules, 'local_ollama' in sys.modules)")
    outs = {}
    for mod in ("local_dm", "agent"):
        p = subprocess.run([sys.executable, "-B", "-c", code.format(mod=mod), TREE], cwd=TREE,
                           capture_output=True, text=True, timeout=120)
        outs[mod] = p.stdout.strip()
    check("imports: local_dm alone doesn't import local_ollama (only client() does)",
          outs["local_dm"] == "True False", outs["local_dm"])
    check("imports: agent (a default run) imports neither", outs["agent"] == "False False",
          outs["agent"])
    def names_it(f: str) -> bool:
        with open(os.path.join(TREE, f), encoding="utf-8") as fh:
            return "local_ollama" in fh.read()
    users = sorted(f for f in os.listdir(TREE) if f.endswith(".py")
                   and f != "local_ollama.py" and names_it(f))
    check("imports: of the app's files only local_dm.py names local_ollama", users ==
          ["local_dm.py"], users)


FLOW_STATE = {"what_the_user_said": "open Safari", "app_in_front": "Finder",
              "screen": "a Finder window"}


def flow_questions(agent) -> dict:
    return {"action": {"type": "choice", "instructions": "Which action is the next step?",
                       "criteria": dict(agent.ACTIONS)},
            "risky": NOUL,
            "app": {"type": "choice", "instructions": "Which app should open?",
                    "criteria": {**{f"App {i:02d}": None for i in range(87)}, "none": None}},
            "target": choice_q(options(79))}


@test
def localdm_flow():
    agent = import_agent()
    qs = flow_questions(agent)
    with Fake(fixed={"open_app": 1e4, "click": 8e3}) as fake, start(env_url=fake.url):
        dm = local_dm.client(decide.Jev("", fake.url, decide.LOCAL_MODEL), vars(agent))
        answers = dm.ask(FLOW_STATE, qs)
        app, target = answers.get("app"), answers.get("target")
        risky = answers.get("risky")
    kinds = [(e["kind"], e["status"], tuple(e["keys"])) for e in dm.server.passes]
    check("LocalDM: A (action, risky), then D1 (app, target) through Ollama",
          kinds == [("A", 200, ("action", "risky")), ("D1", 200, ("app", "target"))], kinds)
    check("LocalDM: D1's long lists asked in parts then among their best (3 requests in all)",
          [len(b["questions"]) for b in fake.sent] == [2, 8, 2] and not fake.violations,
          [len(b["questions"]) for b in fake.sent])
    ok = same_answers({"app": app, "target": target},
                      {"app": llama_view(fake.answer(qs["app"])),
                       "target": llama_view(fake.answer(qs["target"]))})
    check("LocalDM: app (88 options) and target (79) as the whole lists' answers", ok[0], ok[1])
    check("LocalDM: risky as Ollama answered it; D1 not calibrated, A calibrated",
          risky == fake.answer(NOUL) and dm.server.passes[1]["served"] is None
          and isinstance(dm.server.passes[0]["served"], int))


@test
def served_model():
    """With Ollama, the model is Ollama's d1:2b: what is asked for, and what agent.py's line
    and run.py's report name."""
    with Fake() as fake, start(env_model="d1-2b", fallback=fake.url) as lines:
        try:
            dm = local_dm.client(decide.Jev("", decide.LOCAL, "d1-2b"), RULES, wait=True)
            err = ""
        except decide.DecisionError as e:
            dm, err = None, str(e)
    check("model: DECISIONS_MODEL=d1-2b (llama-server's name) with Ollama: d1:2b asked for, "
          "no 'ollama pull d1-2b'", dm is not None and dm.model == MODEL
          and all(b.get("model") == MODEL for m, p, b in fake.log if m == "POST"), err)
    with Fake(model="d1:3b") as fake, start(env_model="d1:3b", fallback=fake.url):
        dm = local_dm.client(decide.Jev("", decide.LOCAL, "d1:3b"), RULES, wait=True)
    check("model: another model named (d1:3b): that one", dm.model == "d1:3b")

    src = open(os.path.join(TREE, "agent.py"), encoding="utf-8").read()
    main = next(n for n in ast.parse(src).body
                if isinstance(n, ast.FunctionDef) and n.name == "main")
    blocks = [n for n in ast.walk(main) if isinstance(n, ast.If)
              and ast.unparse(n.test) == "args.local"
              and any(isinstance(x, ast.Import) and any(a.name == "local_dm" for a in x.names)
                      for x in n.body)]
    ns = {**RULES, "args": types.SimpleNamespace(local=True), "model": decide.LOCAL_MODEL}
    with Fake() as fake, start(fallback=fake.url):
        ns["jev"] = decide.Jev("", decide.LOCAL, decide.LOCAL_MODEL)
        exec(compile(ast.Module(body=blocks[:1], type_ignores=[]), "agent.py", "exec"), ns)
    check("model: agent.py --local with Ollama: 'Decision model:' names d1:2b, the model that "
          "answers (its --local block, run)", len(blocks) == 1 and ns["model"] == MODEL
          and ns["jev"].model == MODEL, f"{len(blocks)} {ns.get('model')}")

    src = open(os.path.join(TREE, "tests", "run.py"), encoding="utf-8").read()
    funcs = [n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef)
             and n.name in ("start_local", "model_name")]
    ns = {"decide": decide, "agent": types.SimpleNamespace(**RULES), "LOCAL": None,
          "_print": lambda *a, **k: None}
    ns["TimedJev"] = lambda key: decide.Jev(key, ns["LOCAL"]["url"], ns["LOCAL"]["model"])
    exec(compile(ast.Module(body=funcs, type_ignores=[]), "run.py", "exec"), ns)
    named = {}
    for kind in ("ollama", "llama"):
        with Fake(kind) as fake, said(), patched(decide, api_key=lambda url: ""), \
                start(local=fake.url if kind == "llama" else None,
                      fallback=fake.url if kind == "ollama" else None):
            ns["LOCAL"] = None
            ns["start_local"]()
            named[kind] = (ns["model_name"](), ns["LOCAL"]["model"])
    ns["LOCAL"] = None
    check("model: run.py --local: report.json names d1:2b with Ollama, d1-2b with llama-server; "
          "the scenarios' clients still find the start's server by d1-2b",
          len(funcs) == 2 and named == {"ollama": (MODEL, decide.LOCAL_MODEL),
                                        "llama": (decide.LOCAL_MODEL, decide.LOCAL_MODEL)}
          and ns["model_name"]() == decide.MODEL, named)


# ---------------------------------------------------------------- llama-server's bytes, as before

def base_compare(path: str) -> None:
    agent = import_agent()
    spec = importlib.util.spec_from_file_location("local_dm_base", path)
    old = importlib.util.module_from_spec(spec)
    sys.modules["local_dm_base"] = old  # dataclasses look their module up there
    spec.loader.exec_module(old)
    qs = flow_questions(agent)
    runs = []
    for mod in (old, local_dm):
        for env in (False, True):
            with Fake("llama", fixed={"open_app": 1e4, "click": 8e3}) as fake, \
                    start(local=fake.url, env_url=fake.url if env else None):
                dm = mod.client(decide.Jev("", fake.url, decide.LOCAL_MODEL), vars(agent))
                a = dm.ask(FLOW_STATE, qs)
                got = {k: a.get(k) for k in qs}
            runs.append(([(m, p, h, b) for m, p, h, b in fake.raw], got,
                         type(dm.server).__name__))
    for env in (0, 1):
        o, n = runs[env], runs[2 + env]
        check(f"--base: llama-server{' at DECISIONS_URL' if env else ''}: the same "
              f"{len(o[0])} requests, byte for byte, through the old client() and the new",
              o[0] == n[0] and o[2] == n[2] == "LocalServer" and o[1] == n[1],
              f"{len(o[0])} vs {len(n[0])}")
    diffs, count = [], 0
    for fault in FAULTS + ("refused",):
        for strict in (False, True):
            for mode in (("always",) if fault == "refused" else ("once", "always")):
                for qs in (UNSPLIT, SPLIT):
                    got = [old_words(mod, fault, mode, strict, qs) for mod in (old, local_dm)]
                    count += 1
                    if got[0] != got[1]:
                        diffs.append(f"{fault} {mode}{' strict' if strict else ''}: "
                                     f"{got[0]} vs {got[1]}")
    check(f"--base: llama-server's lines and errors in {count} faulty passes, byte for byte as "
          "the old local_dm's", not diffs, diffs[:2])


def old_words(mod, fault, mode: str, strict: bool, questions: dict) -> tuple:
    """What `mod`'s LocalServer prints and raises for a pass with `fault` (as ladder()), its
    address taken out (each pretend server has its own port)."""
    fake = None if fault == "refused" else Fake("llama")
    url = closed_url() if fake is None else fake.url
    server = mod.LocalServer(decide.Jev("", url, decide.LOCAL_MODEL),
                             mod.Settings(timeout=0.5 if fault == "slow" else 30.0))

    def a_pass_of(qs: dict):
        return mod.Pass("D1", tuple(qs), STATE, dict(qs), mod.estimate_tokens(STATE, qs))
    err = None
    with said(mod) as lines:
        if fake is not None:
            server.run_pass(a_pass_of({"warm": NOUL}))
            if mode == "always":
                fake.always = fault
            else:
                fake.fault_next(fault)
        try:
            server.run_pass(a_pass_of(questions), strict)
        except decide.DecisionError as e:
            err = (type(e).__name__, str(e))
    if fake is not None:
        fake.close()
    host = server.base.host
    return [x.replace(host, "<host>") for x in lines], err and (err[0], err[1].replace(host,
                                                                                      "<host>"))


def offline(args) -> int:
    http.client.HTTPConnection.connect = _guarded_connect
    t0 = time.monotonic()
    for fn in TESTS:
        if args.only and args.only not in fn.__name__:
            continue
        try:
            fn()
        except Exception as e:
            check(f"{fn.__name__}: runs to its end", False, f"{type(e).__name__}: {e}")
            traceback.print_exc(limit=6)
    if args.base:
        try:
            base_compare(args.base)
        except Exception as e:
            check("--base: runs to its end", False, f"{type(e).__name__}: {e}")
            traceback.print_exc(limit=6)
    asked = [(f, b) for f in FAKES if f.kind == "ollama" and not f.deliberate
             for m, p, b in f.log if m == "POST" and p == PATH]
    check(f"every one of the {len(asked)} decision requests to a pretend Ollama named its "
          "model and said keep_alive -1",
          all(isinstance(b, dict) and b.get("model") == f.model and b.get("keep_alive") == -1
              for f, b in asked))
    check("nothing tried 127.0.0.1:8080, 127.0.0.1:11434 or another host", not OFF_LIMITS,
          OFF_LIMITS[:3])
    bad = RESULTS.count(False)
    print(f"check_ollama: {len(RESULTS) - bad} ok, {bad} failed "
          f"({time.monotonic() - t0:.1f} s)")
    return 1 if bad else 0


# ---------------------------------------------------------------- --live

def pick_passes(path: str, n: int) -> list[tuple]:
    """n recorded passes (fault-free, 200): D passes with long lists (the longest first, one
    set of long questions after another, from different scenarios), then the others spread
    over the recording."""
    want = {"Dlong": 12, "D": 3, "G": 4, "A": 4, "A2": 2, "C": 3, "P": 2}
    if n != 30:
        want = {k: max(1, round(v * n / 30)) for k, v in want.items()}
    cands = {k: [] for k in want}
    with open(path, encoding="utf-8") as f:
        f.readline()  # _meta
        for line in f:
            case = json.loads(line)
            for r in case.get("requests") or ():
                body = r.get("body")
                if r.get("fault") is not None or r.get("status") != 200 or not isinstance(
                        body, dict) or not isinstance(body.get("questions"), dict):
                    continue
                kind = r.get("kind")
                longs = tuple(k for k, q in body["questions"].items() if local_ollama._long(q))
                key = "Dlong" if kind == "D" and longs else kind
                if key in cands:
                    cands[key].append((case.get("id"), kind, longs, body))
    out = []
    groups: dict = {}
    for c in cands["Dlong"]:
        groups.setdefault(c[2], []).append(c)

    def size(c) -> int:
        return max(len(c[3]["questions"][k]["criteria"]) for k in c[2])
    for g in groups.values():
        g.sort(key=lambda c: -size(c))
    order = sorted(groups, key=lambda g: -size(groups[g][0]))
    seen: set = set()  # scenarios taken: the next of a set comes from another, if it can
    taken: list = []
    while len(taken) < want["Dlong"] and any(groups[g] for g in order):
        for g in order:
            if groups[g] and len(taken) < want["Dlong"]:
                c = groups[g].pop(next((j for j, x in enumerate(groups[g]) if x[0] not in seen),
                                       0))
                seen.add(c[0])
                taken.append(c)
    out += taken
    for k in ("D", "G", "A", "A2", "C", "P"):
        cs, q = cands[k], want[k]
        out += [cs[int(j * len(cs) / q)] for j in range(min(q, len(cs)))]
    return out[:n]


def compact(data, questions: dict) -> str:
    if not isinstance(data, dict):
        return "(not JSON)"
    if "error" in data:
        err = data["error"]
        return "error: " + str(err.get("message") if isinstance(err, dict) else err)
    parts = []
    for k in questions:
        a = (data.get("answers") or {}).get(k)
        if not isinstance(a, dict):
            parts.append(f"{k}=-")
        elif a.get("type") == "choice":
            c = str(a.get("choice"))
            c = c if len(c) <= 28 else c[:27] + "…"
            parts.append(f"{k}={c!r} p{a['probabilities'].get(a.get('choice'), 0):.2f} "
                         f"c{a.get('confidence', 0):.2f}")
        elif a.get("type") == "noul":
            parts.append(f"{k}={a.get('noul', 0):.2f}")
        else:
            parts.append(f"{k}=s{a.get('score', 0):.2f}")
    return "; ".join(parts)


def sound(data, questions: dict) -> list[str]:
    """What is wrong with a 200 reply: questions unanswered, choices that don't add up."""
    out = []
    answers = (data or {}).get("answers") or {}
    for k, q in questions.items():
        a = answers.get(k)
        if not isinstance(a, dict):
            out.append(f"{k} unanswered")
        elif q.get("type") == "choice":
            p = a.get("probabilities") or {}
            if list(p) != list(q["criteria"]) or abs(math.fsum(p.values()) - 1) > 1e-6:
                out.append(f"{k}: probabilities over other options or not adding up to 1")
            elif a.get("choice") not in p:
                out.append(f"{k}: choice not an option")
            elif a.get("confidence") != p[a["choice"]]:
                out.append(f"{k}: confidence {a.get('confidence')} isn't its choice's "
                           f"probability {p[a['choice']]} (llama-server's)")
    return out


def live_guard() -> None:
    """--live: HTTP to this Mac's 127.0.0.1:11434 (Ollama) and :8080 (llama-server's address,
    tried first) only, and no other process (the scenarios' Mac is run.py's pretend one)."""
    def connect(self):
        if self.host != "127.0.0.1" or self.port not in (8080, 11434):
            OFF_LIMITS.append(f"{self.host}:{self.port}")
            raise ConnectionRefusedError(f"check_ollama --live: {self.host}:{self.port} is "
                                         "off limits")
        return _REAL_CONNECT(self)

    def no_process(*a, **k):
        raise RuntimeError("check_ollama --live: no other process may start")
    http.client.HTTPConnection.connect = connect
    subprocess.Popen.__init__ = no_process
    for name in ("system", "fork", "forkpty", "posix_spawn", "posix_spawnp", "execv", "execve",
                 "kill", "killpg"):
        if hasattr(os, name):
            setattr(os, name, no_process)


def live(args) -> int:
    if not os.path.isfile(args.recorded):
        print(f"live: no recording at {args.recorded or '(none given)'}; make one with "
              "`tests/check_requests.py record . FILE --config local`, then --recorded FILE")
        return 1
    live_guard()
    jev = decide.Jev("", decide.LOCAL, decide.LOCAL_MODEL)
    try:
        client, server = local_ollama.server_for(jev, local_dm.Settings(), HERE_TEXT, wait=True)
    except decide.DecisionError as e:
        print(f"live: {e}")
        return 1
    if not isinstance(server, local_ollama.OllamaServer) or client.model != MODEL:
        print(f"live: {type(server).__name__} at {client.host}, model {client.model}: not Ollama "
              f"with {MODEL}; stopped")
        return 1
    print(f"live: Ollama {server.version} at {client.host}, model {client.model}, context "
          f"{server.context}, pass budget {server.settings.budget}")
    picks = pick_passes(args.recorded, args.live)
    rows, problems = [], []
    for i, (case, kind, longs, body) in enumerate(picks, 1):
        qs = body["questions"]
        w0 = len(server.wire)
        t = time.monotonic()
        try:
            status, raw = server.post(json.dumps(body).encode())
        except decide.DecisionError as e:
            status, raw = type(e).__name__, str(e).encode()
        took = time.monotonic() - t
        wire = server.wire[w0:]
        data = local_ollama._json(raw)
        tag = f"{kind} split" if longs else kind
        rows.append((tag, status, took, wire))
        long_txt = " ".join(f"{k}:{len(qs[k]['criteria'])}" for k in longs)
        print(f"{i:>2} {tag:<8} {len(qs):>2} q{(' ' + long_txt) if long_txt else ''} [{case}] -> "
              f"{status} in {took:.2f} s, {len(wire)} request(s) "
              f"({', '.join(str(e['ms']) + ' ms' for e in wire)})")
        print(f"     {compact(data, qs)}")
        if status == 200:
            problems += [f"pass {i}: {x}" for x in sound(data, qs)]
    statuses = collections.Counter(str(r[1]) for r in rows)
    print(f"live: {len(rows)} passes: " + ", ".join(f"{s} {n}" for s, n in statuses.items())
          + (f"; problems: {problems}" if problems else "; every question answered, every "
             "choice's probabilities over its options and adding up to 1, its confidence its "
             "choice's probability"))
    by = collections.defaultdict(list)
    for tag, status, took, wire in rows:
        by[tag].append(took)
    for tag in sorted(by):
        v = by[tag]
        print(f"  {tag:<8} {len(v):>2} passes: median {statistics.median(v):.2f} s "
              f"(from {min(v):.2f} to {max(v):.2f})")
    first = [e["ms"] for _, _, _, w in rows for e in w if e["round"] == 1 and len(w) > 1]
    final = [e["ms"] for _, _, _, w in rows for e in w if e["round"] > 1]
    if first and final:
        print(f"  split passes: their parts' requests median {statistics.median(first):.0f} ms, "
              f"final rounds median {statistics.median(final):.0f} ms")
    bad = sum(s != "200" for s in statuses.elements()) + len(problems)
    if args.compare:
        bad += live_compare(server, args)
    if args.flows:
        bad += live_flows(args)
    if OFF_LIMITS:
        print(f"live: refused, off limits: {OFF_LIMITS[:5]}")
    loaded = server.loaded() or {}
    print(f"live: {MODEL} still loaded: {bool(loaded)} (expires_at {loaded.get('expires_at')})")
    return 1 if bad or OFF_LIMITS or not loaded else 0


def live_compare(server, args) -> int:
    """Questions of 14 to 26 options asked whole, and split as a 27-plus list is (with
    OPTIONS 10 for a moment): how far the merged answer is from the model's own."""
    seen, cands = set(), []
    for case, kind, longs, body in pick_passes(args.recorded, 400):
        for k, q in body["questions"].items():
            n = len(q.get("criteria") or {}) if q.get("type") == "choice" else 0
            if 14 <= n <= 26 and (k, n) not in seen:
                seen.add((k, n))
                cands.append((k, q, body["state"]))
    cands = cands[:args.compare]
    agree, deltas, dconf, problems = 0, [], [], []
    for k, q, state in cands:
        one = {"model": decide.LOCAL_MODEL, "state": state, "questions": {k: q}}
        s1, r1 = server.post(json.dumps(one).encode())
        with patched(local_ollama, OPTIONS=10):
            s2, r2 = server.post(json.dumps(one).encode())
        if s1 != 200 or s2 != 200:
            print(f"  compare {k}: {s1} / {s2}")
            continue
        a, b = json.loads(r1)["answers"].get(k), json.loads(r2)["answers"].get(k)
        if not a or not b:
            print(f"  compare {k}: unanswered")
            continue
        problems += sound({"answers": {k: a}}, {k: q}) + sound({"answers": {k: b}}, {k: q})
        d = max(abs(a["probabilities"][o] - b["probabilities"].get(o, 0)) for o in q["criteria"])
        agree += a["choice"] == b["choice"]
        deltas.append(d)
        dconf.append(abs(a["confidence"] - b["confidence"]))
        print(f"  compare {k} ({len(q['criteria'])} options): whole {a['choice']!r} "
              f"p{a['probabilities'][a['choice']]:.3f} c{a['confidence']:.3f}; split "
              f"{b['choice']!r} p{b['probabilities'][b['choice']]:.3f} c{b['confidence']:.3f}; "
              f"max |dp| {d:.3f}")
    if deltas:
        print(f"live compare: {agree} of {len(deltas)} split answers chose as the whole list; "
              f"max |dp| median {statistics.median(deltas):.3f} (largest {max(deltas):.3f}), "
              f"|d confidence| median {statistics.median(dconf):.3f}")
    if problems:
        print(f"live compare: problems: {problems}")
    return len(problems)


def live_flows(args) -> int:
    """A few scenarios, whole, as tests/run.py --local runs them: the agent, LocalDM and
    Ollama, with run.py's pretend Mac (no OpenRouter, no key: run.start_local isn't used)."""
    import run
    import_agent()
    run.LOCAL = {"url": decide.LOCAL, "model": decide.LOCAL_MODEL}
    local_dm.print = run._print
    try:
        local_dm.client(run.TimedJev(""), vars(run.agent), wait=True)
    except decide.DecisionError as e:
        print(f"live flows: {e}")
        return 1
    ids = [x for x in args.flow_cases.split(",") if x][:args.flows]
    cases = [c for c in run.CASES if c.id in ids]
    names = sorted(run.SCREEN_INFO)
    t = time.monotonic()
    with ThreadPoolExecutor(8) as pool:
        screens = dict(zip(names, pool.map(run.load_screen, names)))
    print(f"live flows: {len(screens)} screens in {time.monotonic() - t:.1f} s; "
          f"{', '.join(c.id for c in cases)}")
    passes, bad = [], 0
    for case in cases:
        rep = run.run_case(case, screens, None, "")
        ps = rep.get("passes") or []
        passes += ps
        kinds = collections.Counter(f"{p['kind']}:{p['status']}" for p in ps)
        print(f"  {case.id}: {rep['verdict']} {rep['why'][:160]!r} in {rep['seconds']} s, "
              f"{len(ps)} passes ({', '.join(f'{k} {n}' for k, n in kinds.items())})")
        for line in rep["transcript"].splitlines():
            if "(local" in line or "llama-server" in line or "Ollama" in line:
                print(f"     | {line.strip()[:200]}")
        bad += rep["verdict"] == "error"
    print(local_dm.pass_totals(passes))
    return bad


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--live", type=int, nargs="?", const=30, metavar="N",
                    help="N recorded passes through the Ollama on this Mac (30)")
    ap.add_argument("--recorded", default=RECORDED, help="the recording (check_requests')")
    ap.add_argument("--compare", type=int, default=8, metavar="M",
                    help="--live: M questions asked whole and split (0: none)")
    ap.add_argument("--flows", type=int, default=3, metavar="K",
                    help="--live: K scenarios through run.py's pretend Mac (0: none)")
    ap.add_argument("--flow-cases", default="apps-safari,web-tab,web-result2",
                    help="--live: which scenarios")
    ap.add_argument("--base", metavar="LOCAL_DM_PY",
                    help="offline: llama-server's requests through this local_dm.py's client() "
                         "and this one's: byte for byte the same")
    ap.add_argument("--only", help="offline: only the checks whose function has this name")
    args = ap.parse_args(argv)
    return live(args) if args.live is not None else offline(args)


if __name__ == "__main__":
    sys.exit(main())
