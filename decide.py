"""Client for TypeSafe's Jev decision model, through OpenRouter's decisions endpoint.

Jev answers typed questions about a `state` (text, JSON, images) instead of writing text:
    noul    yes/no as a probability 0..1
    choice  one of up to 255 named options, with confidence
    score   a level on a scale of 2-10 described levels
    box     where something is in an image, as fractions of its width and height
Many questions go in one request ("fan-out"); they run in parallel against the same state.
Jev keeps no memory between calls, so history travels in `state`.

    JEV_MODEL  default typesafe/jev-1.14 (pinned; ~typesafe/jev-latest follows new versions)
    JEV_URL    default https://openrouter.ai/api/v1/decisions
"""

from __future__ import annotations

import http.client
import json
import os
import re
import subprocess
import time
import urllib.parse
from dataclasses import dataclass

URL = os.environ.get("JEV_URL", "https://openrouter.ai/api/v1/decisions")
MODEL = os.environ.get("JEV_MODEL", "typesafe/jev-1.14")
KEYCHAIN_SERVICE = "openrouter-api-key"
MAX_IMAGE_PX = 1568  # Jev rejects images with a side over 1568 or under 280 pixels
MIN_IMAGE_PX = 280


class DecisionError(Exception):
    pass


ERRORS = {
    400: "Jev rejected the request",
    401: "The API key was rejected. Check the key stored in the Keychain.",
    402: "The OpenRouter account is out of credits.",
    403: "The key is disabled or over its spending limit.",
    404: "Jev is not available under that model name.",
    429: "Rate limited; try again in a moment.",
}


def api_key() -> str:
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not key:  # read from the Keychain, so the key never sits in a file or shell history
        key = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
                             capture_output=True, text=True).stdout.strip()
    if key and not re.fullmatch(r"[!-~]+", key):  # never put the key itself in a message
        raise DecisionError("The OpenRouter key has a space, line break or other character a key "
                            "can't have. Store it again.")
    return key


@dataclass
class Image:
    jpeg_b64: str
    width: int
    height: int


class Jev:
    def __init__(self, key: str):
        self.key = key
        u = urllib.parse.urlsplit(URL)
        self.host, self.path = u.netloc, u.path
        self.conn: http.client.HTTPSConnection | None = None
        self.last_ms = 0.0
        self.last_model = MODEL

    def _post(self, body: bytes) -> tuple[int, bytes]:
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json",
                   "TypeSafe-Danger-Zone-Images": "true"}  # needed for images and box answers
        for attempt in range(2):  # reuse one connection: saves a TLS handshake on every call
            if self.conn is None:
                self.conn = http.client.HTTPSConnection(self.host, timeout=30)
            try:
                self.conn.request("POST", self.path, body, headers)
                r = self.conn.getresponse()
                return r.status, r.read()
            except (http.client.HTTPException, OSError):
                self.conn.close()
                self.conn = None
                if attempt:
                    raise DecisionError(f"Could not reach {self.host}.")
            except ValueError:  # http.client refused a header or the URL; its message holds the key
                self.conn.close()
                self.conn = None
                raise DecisionError("The request could not be sent: check the API key and "
                                    "JEV_URL.") from None
        raise AssertionError

    def ask(self, state, questions: dict, images: dict[str, Image] | None = None) -> dict:
        """Ask all `questions` at once; returns {name: answer}. Images are referenced by
        name in backticks (e.g. `screen`) inside the state or a question."""
        body = {"model": MODEL, "state": state, "questions": questions}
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
        if status != 200:
            msg = (data.get("error") or {}).get("message", raw[:300].decode(errors="replace"))
            raise DecisionError(f"{ERRORS.get(status, f'Jev error {status}')}: {msg}")
        self.last_model = data.get("model", MODEL)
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
    if not p:
        return (round(a["score"]), 0.0) if a.get("score") is not None else (None, 0.0)
    k = max(p, key=lambda x: p[x] or 0)
    return int(k), float(p[k] or 0)


def box(answers: dict, name: str) -> tuple[dict | None, float]:
    a = answers.get(name) or {}
    if a.get("type") != "box" or not a.get("box"):
        return None, 0.0
    return a["box"], float(a.get("confidence") or 0.0)
