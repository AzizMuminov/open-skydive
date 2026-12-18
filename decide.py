"""Client for decision models: TypeSafe's Jev through OpenRouter's decisions endpoint, or any
server with the same API, such as llama.cpp's llama-server running an open model on this Mac.

Jev answers typed questions about a `state` (text, JSON, images) instead of writing text:
    noul    yes/no as a probability 0..1
    choice  one of up to 255 named options, with confidence
    score   a level on a scale of 2-10 described levels
    box     where something is in an image, as fractions of its width and height
Many questions go in one request ("fan-out"); they run in parallel against the same state.
Jev keeps no memory between calls, so history travels in `state`.

    DECISIONS_URL       default https://openrouter.ai/api/v1/decisions (JEV_URL works too);
                        OpenRouter is always reached over HTTPS, whatever the URL says
    DECISIONS_MODEL     default typesafe/jev-1.14, pinned (JEV_MODEL works too)
    DECISIONS_KEY       a key for a server other than OpenRouter, if it wants one
    DECISIONS_PICTURES  1 or 0: the model takes screenshots and answers box questions
                        (default: 1 on OpenRouter, 0 elsewhere, so a local model picks what
                        to click by name)
"""

from __future__ import annotations

import copy
import http.client
import ipaddress
import json
import os
import re
import subprocess
import time
import urllib.parse
from dataclasses import dataclass

OPENROUTER = "https://openrouter.ai/api/v1/decisions"
LOCAL = "http://127.0.0.1:8080/v1/systemone"  # llama.cpp's llama-server, as the README starts it
LOCAL_MODEL = "d1-2b"  # Liquid AI's d1-2B; llama-server runs one model and ignores the name


def _env(*names: str) -> tuple[str, str]:
    """The first of these environment variables that is set: (its value, its name)."""
    for name in names:
        if os.environ.get(name):
            return os.environ[name], name
    return "", ""


ENV_URL, ENV_URL_NAME = _env("DECISIONS_URL", "JEV_URL")  # JEV_*: the names it had before
ENV_MODEL, ENV_MODEL_NAME = _env("DECISIONS_MODEL", "JEV_MODEL")
URL = ENV_URL or OPENROUTER
MODEL = ENV_MODEL or "typesafe/jev-1.14"
KEYCHAIN_SERVICE = "openrouter-api-key"
MAX_IMAGE_PX = 1568  # Jev rejects images with a side over 1568 or under 280 pixels
MIN_IMAGE_PX = 280


class DecisionError(Exception):
    pass


ERRORS = {
    400: "The decision model rejected the request",
    401: "The server wants an API key, or rejected the one sent (set DECISIONS_KEY)",
    402: "The account is out of credits.",
    403: "The key is disabled or over its spending limit.",
    404: "Nothing at that URL, or no decision model called {model} there (llama-server answers "
         "at /v1/systemone; Ollaya at /v1/decisions, with a model it has downloaded, such as "
         "--model d1:3b after ollaya pull d1:3b)",
    422: "The decision model can't take this request (too many options in one question, or "
         "too much text, for this model)",
    429: "Rate limited; try again in a moment.",
}
# a hosted model's name (provider/model) sent to another server: nothing there is called that
HOSTED_404 = ("No decision model called {model} there: that is the name of a model on "
              "OpenRouter. Name one this server has with --model or DECISIONS_MODEL (with "
              "Ollaya, for example --model d1:3b, after ollaya pull d1:3b)")
# llama-server turns down with 400 what Ollaya turns down with 422
LOCAL_ERRORS = {
    400: "The decision model rejected the request (on llama-server, for example, a question "
         "with too many options, or with too much text for its batch size: start it with "
         "bigger -c, -b and -ub, such as 16384)",
}
OPENROUTER_ERRORS = {
    401: "The API key was rejected. Check the key stored in the Keychain (or "
         "OPENROUTER_API_KEY).",
    402: "The OpenRouter account is out of credits.",
    404: "OpenRouter has no decision model by that name (--model or DECISIONS_MODEL)",
}


def _host(url: str) -> str:
    try:
        return urllib.parse.urlsplit(url).hostname or ""
    except ValueError:  # a broken address, such as an unclosed [ in an IPv6 one
        return ""


def on_openrouter(url: str) -> bool:
    host = _host(url)
    return host == "openrouter.ai" or host.endswith(".openrouter.ai")


def on_this_mac(url: str) -> bool:
    """Is the server on this Mac: localhost, or a loopback address such as 127.0.0.1 or ::1?"""
    host = _host(url)
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback  # not a name like 127.example.com
    except ValueError:
        return False


def api_key(url: str = URL) -> str:
    """The OpenRouter key (Keychain or OPENROUTER_API_KEY); for another server, DECISIONS_KEY
    if it wants one (a local server usually doesn't)."""
    if not on_openrouter(url):
        return os.environ.get("DECISIONS_KEY", "").strip()
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not key:  # read from the Keychain, so the key never sits in a file or shell history
        key = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
                             capture_output=True, text=True).stdout.strip()
    if key and not re.fullmatch(r"[!-~]+", key):  # never put the key itself in a message
        raise DecisionError("The OpenRouter key has a space, line break or other character a key "
                            "can't have. Store it again.")
    return key


def check_url(url: str) -> urllib.parse.SplitResult:
    """`url` taken apart, or DecisionError saying why it can't be a decisions URL."""
    try:
        u = urllib.parse.urlsplit(url)
        u.port  # a port that isn't a number fails here, not at the first request
    except ValueError:
        raise DecisionError(f"That decisions URL can't be used: {url}") from None
    if u.scheme not in ("http", "https") or not u.hostname:
        raise DecisionError(f"The decisions URL must start with http:// or https:// and "
                            f"name a server: {url}")
    if u.path in ("", "/"):
        raise DecisionError(f"The decisions URL needs its path, like {LOCAL}: {url}")
    return u


@dataclass
class Image:
    jpeg_b64: str
    width: int
    height: int


class Jev:
    """Jev, or another model behind the same decisions API (`url`, `model`)."""

    def __init__(self, key: str, url: str = URL, model: str = MODEL):
        self.key, self.url, self.model = key, url, model
        u = check_url(url)
        port = u.port
        openrouter = on_openrouter(url)
        # OpenRouter always over HTTPS, so the key never goes out in the clear (an old
        # http:// address in JEV_URL still works, safely)
        self.https = u.scheme == "https" or openrouter
        port = None if openrouter and u.scheme == "http" else port
        # the server as shown in messages (no user name or password, nor a port it doesn't use)
        self.host = u.hostname if port is None else u.netloc.rpartition("@")[2]
        # always with its port: http.client would take the end of an IPv6 address such as ::1
        # for a port number
        self.hostname, self.port = u.hostname, port or (443 if self.https else 80)
        self.path = u.path
        self.errors = {**ERRORS, **(OPENROUTER_ERRORS if openrouter else LOCAL_ERRORS)}
        if not openrouter and model.startswith("typesafe/"):
            self.errors[404] = HOSTED_404
        self.errors[404] = self.errors[404].replace("{model}", model)
        pictures = os.environ.get("DECISIONS_PICTURES", "").strip().lower()
        self.sees = openrouter if not pictures else pictures not in ("0", "no", "off")
        # answers requests side by side (OpenRouter); another server, such as llama-server on
        # this Mac, may answer one at a time, so a request sent ahead waits for those before it
        self.parallel = openrouter
        self.conn: http.client.HTTPConnection | None = None
        self.last_ms = 0.0
        self.last_model = model

    def clone(self) -> Jev:
        """Another client for the same server, model and key, with a connection of its own. A
        Jev is for one thread at a time (it keeps one connection, and the last request's time
        in last_ms), so a request sent from another thread needs its own."""
        twin = copy.copy(self)
        twin.conn, twin.last_ms, twin.last_model = None, 0.0, self.model
        return twin

    def connect(self) -> None:
        """Open the connection now (with the TLS handshake), so the next request doesn't wait
        for it. If that fails, the next request opens it again."""
        try:
            conn = self._connection()
            if conn.sock is None:
                conn.connect()
        except (http.client.HTTPException, OSError, ValueError):
            self._drop()

    def _connection(self) -> http.client.HTTPConnection:
        if self.conn is None:
            kind = http.client.HTTPSConnection if self.https else http.client.HTTPConnection
            self.conn = kind(self.hostname, self.port, timeout=30)
        return self.conn

    def _post(self, body: bytes) -> tuple[int, bytes]:
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        if self.sees:
            headers["TypeSafe-Danger-Zone-Images"] = "true"  # needed for images and box answers
        for attempt in range(2):  # reuse one connection: saves a TLS handshake on every call
            try:
                self._connection().request("POST", self.path, body, headers)
                r = self.conn.getresponse()
                return r.status, r.read()
            except (http.client.HTTPException, OSError):
                self._drop()
                if attempt:
                    raise DecisionError(f"Could not reach {self.host}." + (
                        "" if self.https else " Is the decision server (llama-server) running?"))
            except ValueError:  # http.client refused a header or the URL; its message holds the key
                self._drop()
                raise DecisionError("The request could not be sent: check the API key and "
                                    "DECISIONS_URL.") from None
        raise AssertionError

    def _drop(self) -> None:
        if self.conn is not None:
            self.conn.close()
        self.conn = None

    close = _drop  # close the connection; the next request opens one again

    def ask(self, state, questions: dict, images: dict[str, Image] | None = None) -> dict:
        """Ask all `questions` at once; returns {name: answer}. Images are referenced by
        name in backticks (e.g. `screen`) inside the state or a question."""
        if not self.sees:  # a model without pictures: no screenshot, no box questions
            images = None
            questions = {k: v for k, v in questions.items() if v.get("type") != "box"}
        body = {"model": self.model, "state": state, "questions": questions}
        if images:
            for name, img in images.items():
                if not (MIN_IMAGE_PX <= img.width <= MAX_IMAGE_PX
                        and MIN_IMAGE_PX <= img.height <= MAX_IMAGE_PX):
                    raise DecisionError(f"Image {name} is {img.width}x{img.height}; Jev needs "
                                        f"{MIN_IMAGE_PX}-{MAX_IMAGE_PX} px sides.")
            body["assets"] = {n: {"format": "jpeg", "data_base64": i.jpeg_b64}
                              for n, i in images.items()}
        t = time.time()
        status, raw = self._post(json.dumps(body).encode())
        self.last_ms = (time.time() - t) * 1000
        try:
            data = json.loads(raw)
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        if status != 200:
            err = data.get("error")  # {"message": ...}, or just text on some servers
            msg = err.get("message") if isinstance(err, dict) else err
            if not isinstance(msg, str) or not msg:
                msg = raw[:300].decode(errors="replace")
            raise DecisionError(f"{self.errors.get(status, f'Decision model error {status}')}: {msg}")
        self.last_model = data.get("model", self.model)
        return data.get("answers") or {}


# Helpers that treat refusals, missing answers and odd types as "no answer".

def noul(answers: dict, name: str, default: float = 0.0) -> float:
    a = answers.get(name) or {}
    return float(a["noul"]) if a.get("type") == "noul" and a.get("noul") is not None else default


def choice(answers: dict, name: str) -> tuple[str | None, float]:
    a = answers.get(name) or {}
    if a.get("type") != "choice":
        return None, 0.0
    return a.get("choice"), float(a.get("confidence") or 0.0)


def prob(answers: dict, name: str) -> float:
    """Probability of the winning option of a choice."""
    a = answers.get(name) or {}
    if a.get("type") != "choice":
        return 0.0
    return float((a.get("probabilities") or {}).get(a.get("choice"), 0.0))


def score(answers: dict, name: str) -> float | None:
    a = answers.get(name) or {}
    return float(a["score"]) if a.get("type") == "score" and a.get("score") is not None else None


def level(answers: dict, name: str) -> tuple[int | None, float]:
    """Most likely level of a score (0 = first level) and its probability."""
    a = answers.get(name) or {}
    if a.get("type") != "score":
        return None, 0.0
    p = a.get("probabilities") or {}
    k = max(p, key=lambda x: p[x] or 0) if p else None
    if k is None or not str(k).isdigit():  # no probabilities, or not keyed by level number
        return (round(a["score"]), 0.0) if a.get("score") is not None else (None, 0.0)
    return int(k), float(p[k] or 0)


def box(answers: dict, name: str) -> tuple[dict | None, float]:
    a = answers.get(name) or {}
    if a.get("type") != "box" or not a.get("box"):
        return None, 0.0
    return a["box"], float(a.get("confidence") or 0.0)
