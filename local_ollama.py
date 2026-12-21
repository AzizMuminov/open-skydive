"""Ollama as --local's decision server: local_dm.py's passes, sent within Ollama's limits.

local_dm.py asks llama-server (llama.cpp) in passes. Ollama (0.40 or newer, with a decision
model such as d1:2b: `ollama pull d1:2b`) answers the same questions at /v1/systemone, by its
own rules:

- a choice lists 2 to 26 options, and a request asks 1 to 64 questions (else 400);
- it loads a model at its first request and unloads it after a while, unless the request
  says how long to keep it: every request here says keep_alive -1 (keep it loaded);
- it has no /health: GET /api/version answers once it runs, POST /api/show says what a model
  can do, GET /api/ps which models are loaded and with what context length;
- its errors read {"error": "text"}; more text than the model's context is a 400.

OllamaServer is a local_dm.LocalServer with Ollama's transport (post, health, wait_ready,
_unreachable): local_dm's plans, ladder, lane, timeouts and logs stay as they are (its lines
name Ollama). A pass whose choices fit is one request, and its reply goes back as Ollama gave
it, but for each choice's confidence, which is llama-server's: the choice's probability
(as_llama). A longer choice is asked in parts and then among the parts' best options
(OllamaServer.post says how, and what the merged answer means). Any request of a pass that
fails fails the pass with that request's status, so local_dm's ladder does with Ollama what
it does with llama-server.

server_for() is local_dm.client()'s choice of server: llama-server as before when it answers
GET /health with 200 or 503 (or not in time); Ollama when the decisions URL is Ollama's
(/v1/systemone, with or without a / at the end, at an origin that answers GET /api/version as
Ollama does; its /health is a 404); and, when DECISIONS_URL isn't set and nothing listens at
llama-server's address, Ollama at its own, 127.0.0.1:11434. Only local_dm.client() imports
this module (--local). Standard library, decide and local_dm only; it starts no threads.
"""

from __future__ import annotations

import builtins
import copy
import dataclasses
import http.client
import json
import math
import time
import urllib.parse
from collections.abc import Mapping

import decide
import local_dm

OPTIONS = 26                 # Ollama: options per choice, at most (and at least 2)
QUESTIONS = 64               # Ollama: questions per request, at most
PATH = "/v1/systemone"       # where Ollama answers decision questions
FALLBACK = "http://127.0.0.1:11434" + PATH  # Ollama's own address, out of the box
MODEL = "d1:2b"              # d1-2B as Ollama names it (llama-server's name, d1-2b, isn't one)
KEEP_ALIVE = -1              # keep the model loaded: on every request
PROBE_S = 2.0                # GET /api/version and /api/ps, POST /api/show: their timeout
SMALL_CONTEXT = 8192         # below this, say how to give the model a bigger context
START = "Open the Ollama app or run: ollama serve"
WARM_UP = {"state": "Open Skydive is starting.",
           "questions": {"ready": {"type": "noul", "instructions": "Is this a test?"}}}

_FOUND: dict[tuple, dict] = {}  # (url, model) asked for -> the Ollama found for them


def _say(*args) -> None:
    """local_dm's print (tests/run.py gives each scenario's lines their own place)."""
    getattr(local_dm, "print", builtins.print)(*args)


def _where(base) -> tuple | None:
    """(https, hostname, port) of a decisions URL or a decide.Jev; None if the URL can't be."""
    if not isinstance(base, str):
        return base.https, base.hostname, base.port
    try:
        u = urllib.parse.urlsplit(base)
        port = u.port
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or not u.hostname:
        return None
    return u.scheme == "https", u.hostname, port or (443 if u.scheme == "https" else 80)


def _http(where: tuple, method: str, path: str, body=None, timeout: float = PROBE_S,
          key: str = "") -> tuple[int | None, bytes]:
    """One request on a connection of its own (not a pass): (status, body); None if refused
    or unreachable, 0 if no reply within `timeout`."""
    https, hostname, port = where
    kind = http.client.HTTPSConnection if https else http.client.HTTPConnection
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    conn = kind(hostname, port, timeout=timeout)
    try:
        conn.request(method, path, None if body is None else json.dumps(body).encode(), headers)
        r = conn.getresponse()
        return r.status, r.read()
    except TimeoutError:
        return 0, b""
    except (OSError, http.client.HTTPException, ValueError):
        return None, b""
    finally:
        conn.close()


def _json(raw) -> dict | None:
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def version(base, timeout: float = PROBE_S) -> str | None:
    """Ollama's version: GET /api/version at the origin of `base` (a decisions URL or a
    decide.Jev) answering JSON with "version". None if nothing answers so there."""
    where = _where(base)
    if where is None:
        return None
    status, raw = _http(where, "GET", "/api/version", timeout=timeout,
                        key="" if isinstance(base, str) else base.key or "")
    v = (_json(raw) or {}).get("version") if status == 200 else None
    return v if isinstance(v, str) and v else None


def is_ollama(base) -> bool:
    """Is Ollama what answers at the origin of `base` (a decisions URL or a decide.Jev)?"""
    return version(base) is not None


def _message(status, raw: bytes) -> str:
    data = _json(raw)
    err = data.get("error") if data else None
    msg = err.get("message") if isinstance(err, Mapping) else err
    if not isinstance(msg, str) or not msg:
        msg = bytes(raw[:300]).decode(errors="replace").strip() or f"HTTP {status}"
    return msg


def llama_error(status: int, raw: bytes, note: str = "") -> bytes:
    """Ollama's error ({"error": "text"}) as llama-server words one, which local_dm reads:
    {"error": {"code", "message", "type"}}."""
    kind = {401: "authentication_error", 403: "permission_error", 404: "not_found_error",
            503: "unavailable_error"}.get(status) or ("server_error" if status >= 500
                                                       else "invalid_request_error")
    return json.dumps({"error": {"code": status, "message": _message(status, raw) + note,
                                 "type": kind}}).encode()


def _probs(answer, keys: list) -> dict | None:
    """A choice answer's probabilities over `keys` (one it leaves out: 0; below 0: 0); None if
    it isn't a choice answer with finite numbers that add up to more than 0."""
    if not isinstance(answer, Mapping) or answer.get("type") != "choice":
        return None
    probs = answer.get("probabilities")
    if not isinstance(probs, Mapping):
        return None
    out = {}
    for k in keys:
        v = probs.get(k)
        v = 0.0 if v is None else v
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        try:
            v = float(v)
        except OverflowError:
            return None
        if not math.isfinite(v):
            return None
        out[k] = v if v > 0 else 0.0
    return out if sum(out.values()) > 0 else None


def as_llama(answer):
    """An answer as llama-server gives it: a choice's confidence is its choice's probability
    (d1-2B's there, get_decision_confidence), the measure agent.py's thresholds were set for
    (STEPS_SURE, PICK_SURE, TARGET_SURE). Ollama's is 1 - H(p)/ln n, the entropy's share,
    which reads the same probabilities otherwise: steps_needed "1" at 0.8 (the others 0.1,
    0.05, 0.05) is 0.49 there, under STEPS_SURE 0.6. Anything else, or a choice without its
    choice's probability, as it is (the same object when nothing changes)."""
    if not isinstance(answer, Mapping) or answer.get("type") != "choice":
        return answer
    choice, probs = answer.get("choice"), answer.get("probabilities")
    if not isinstance(choice, str) or not isinstance(probs, Mapping):
        return answer
    p = probs.get(choice)
    if isinstance(p, bool) or not isinstance(p, (int, float)):
        return answer
    try:
        p = float(p)
    except OverflowError:
        return answer
    if not math.isfinite(p) or answer.get("confidence") == p:
        return answer
    return {**answer, "confidence": p}


def _llama_reply(raw: bytes) -> bytes:
    """Ollama's 200 reply with every choice's confidence as llama-server's (as_llama), its
    usage and the rest as they are; the same bytes when that changes nothing, or when the
    reply isn't JSON with answers (local_dm then reads it as before)."""
    data = _json(raw)
    answers = data.get("answers") if data else None
    if not isinstance(answers, Mapping):
        return raw
    new = {k: as_llama(a) for k, a in answers.items()}
    if all(new[k] is a for k, a in answers.items()):
        return raw
    return json.dumps({**data, "answers": new}).encode()


class _Round:
    """One round of a long choice: its options in balanced parts of at most OPTIONS, in the
    list's order, each with the specials the list has (none, HERE). Each part has at least
    13 options: a list is split only when it has over 26."""

    def __init__(self, keys: list, specials: frozenset):
        self.keys = keys
        self.specials = [k for k in keys if k in specials]
        regular = [k for k in keys if k not in specials]
        n = math.ceil(len(regular) / (OPTIONS - len(self.specials)))
        size, extra = divmod(len(regular), n)
        self.chunks, i = [], 0
        for j in range(n):
            m = size + (j < extra)
            self.chunks.append(regular[i:i + m])
            i += m
        self.parts = []
        for chunk in self.chunks:
            mine = set(chunk) | set(self.specials)
            self.parts.append([k for k in keys if k in mine])
        self.answers: list[dict | None] = [None] * n  # each part's probabilities

    def finalists(self) -> list:
        """The parts' best options, 2 each if they fit in OPTIONS with the specials, else 1
        each, and the specials: in the list's order."""
        two = sum(min(2, len(c)) for c in self.chunks) + len(self.specials) <= OPTIONS
        best = set()
        for chunk, p in zip(self.chunks, self.answers):
            best.update(sorted(chunk, key=lambda k: -p[k])[:2 if two else 1])  # a tie: the first
        return [k for k in self.keys if k in best or k in self.specials]

    def merge(self, final: Mapping[str, float]) -> dict | None:
        """This round's options' probabilities (adding up to 1, in the list's order) from the
        next round's over its finalists and specials (OllamaServer.post says why)."""
        w = {}
        for chunk, p in zip(self.chunks, self.answers):
            mine = [k for k in chunk if k in final]
            den = sum(p[k] for k in mine)
            scale = sum(final[k] for k in mine) / den if den > 0 else 0.0
            for k in chunk:
                w[k] = final[k] if k in final else p[k] * scale
        for k in self.specials:
            w[k] = final.get(k, 0.0)
        total = sum(w.values())
        if not total > 0 or not math.isfinite(total):
            return None
        return {k: w[k] / total for k in self.keys}


class _Long:
    """A choice with more options than Ollama takes: asked in parts, round after round, until
    one question can pick among what is left."""

    def __init__(self, name: str, question: Mapping, specials: frozenset):
        self.name, self.question = name, question
        self.keys = list(question["criteria"])
        self.specials = specials
        self.rounds = [_Round(self.keys, specials)]
        self.final_keys: list | None = None
        self.final = None    # the final question's answer
        self.stage = "parts"  # parts | final | done

    def ask(self, keys: list) -> dict:
        crit = self.question["criteria"]
        return {**self.question, "criteria": {k: crit[k] for k in keys}}

    def units(self, taken: set) -> list[tuple]:
        """The next request round's questions: (wire name, self, slot, question)."""
        if self.stage == "final":
            return [(self.name, self, "final", self.ask(self.final_keys))]
        r = len(self.rounds) - 1
        out = []
        for j, part in enumerate(self.rounds[-1].parts):
            wire = f"{self.name}~{j + 1}" if not r else f"{self.name}~{r + 1}.{j + 1}"
            while wire in taken:  # never another question's name
                wire += "~"
            taken.add(wire)
            out.append((wire, self, (r, j), self.ask(part)))
        return out

    def got(self, slot, answer) -> None:
        if slot == "final":
            self.final = answer
        else:
            r, j = slot
            self.rounds[r].answers[j] = _probs(answer, self.rounds[r].parts[j])

    def advance(self) -> None:
        """After a round: the final question next, or another round of parts, or done (a
        part without a usable answer leaves the question unanswered)."""
        if self.stage != "parts":
            self.stage = "done"
            return
        rnd = self.rounds[-1]
        if any(a is None for a in rnd.answers):
            self.stage = "done"
            return
        keys = rnd.finalists()
        if len(keys) <= OPTIONS:
            self.final_keys, self.stage = keys, "final"
        else:
            self.rounds.append(_Round(keys, self.specials))

    def answer(self) -> dict | None:
        """The merged answer over every option, or None (left unanswered)."""
        if self.final_keys is None:
            return None
        p = _probs(self.final, self.final_keys)
        choice = self.final.get("choice") if isinstance(self.final, Mapping) else None
        if p is None or choice not in p:
            return None
        for rnd in reversed(self.rounds):
            p = rnd.merge(p)
            if p is None:
                return None
        return {"type": "choice", "choice": choice, "confidence": p[choice], "probabilities": p}


def _pack(groups: list[list], size=None, base: int = 0, cap: float = math.inf) -> list[list]:
    """Requests of at most QUESTIONS questions and, by size(unit) (its estimated tokens), at
    most `cap` estimated tokens with the state's `base` in each, in order. A question's parts
    stay in one request when they fit in one; a unit too big for `cap` alone, in a request of
    its own."""
    size = size or (lambda unit: 0)
    out: list[list] = [[]]
    load = base
    for g in groups:
        sizes = [size(unit) for unit in g]
        alone = len(g) <= QUESTIONS and base + sum(sizes) <= cap
        if out[-1] and alone and (len(out[-1]) + len(g) > QUESTIONS or load + sum(sizes) > cap):
            out.append([])
            load = base
        for unit, s in zip(g, sizes):
            if out[-1] and (len(out[-1]) == QUESTIONS or load + s > cap):
                out.append([])
                load = base
            out[-1].append(unit)
            load += s
    return [r for r in out if r]


def _long(q) -> bool:
    return (isinstance(q, Mapping) and q.get("type") == "choice"
            and isinstance(q.get("criteria"), Mapping) and len(q["criteria"]) > OPTIONS)


class OllamaServer(local_dm.LocalServer):
    """Ollama, as local_dm's passes need it: LocalServer with Ollama's transport. The lane,
    each request's timeout (the local timeout setting; a pass with a long choice takes two
    requests, one after the other), PassTimeout and Unreachable are LocalServer's."""

    name = "Ollama"
    on_503 = ("is busy", "is busy")  # Ollama's 503: too many requests waiting (not loading)

    def __init__(self, base: decide.Jev, settings: local_dm.Settings, here: str | None = None,
                 version: str | None = None, context: int | None = None):
        super().__init__(base, settings)
        self.here, self.version, self.context = here, version, None
        self.specials = frozenset({"none"} | ({here} if here else set()))
        self.wire: list[dict] = []  # each request on the wire: questions, status, ms, tokens
        if context:
            self.fit(context, say=False)

    # what Ollama needs that llama-server doesn't

    def _target(self) -> tuple:
        return self.base.https, self.base.hostname, self.base.port

    def _unreachable(self) -> str:
        return f"Could not reach Ollama at {self.base.host}. Is Ollama running? {START}"

    def health(self) -> int | None:
        """GET /api/version's status (Ollama has no /health): None if refused or unreachable,
        0 if no reply within local_dm.HEALTH_S."""
        return _http(self._target(), "GET", "/api/version", timeout=local_dm.HEALTH_S,
                     key=self.base.key or "")[0]

    def loaded(self) -> dict | None:
        """The model's entry in GET /api/ps (the loaded models), or None."""
        status, raw = _http(self._target(), "GET", "/api/ps", key=self.base.key or "")
        models = (_json(raw) or {}).get("models") if status == 200 else None
        m = self.base.model
        names = {m} if ":" in m else {m, m + ":latest"}
        for e in models if isinstance(models, list) else ():
            if isinstance(e, Mapping) and (e.get("name") in names or e.get("model") in names):
                return e
        return None

    @property
    def cap(self) -> int:
        """A request's most estimated tokens: 90% of the model's context (the pass budget
        while that isn't known). A split pass's parts each repeat their question's
        instructions and specials, so its requests can hold more than the pass."""
        return int(0.9 * self.context) if self.context else self.settings.budget

    def _tokens(self, question) -> int:
        """A question's estimated tokens in a request, as local_dm counts them."""
        text = (local_dm.rendered(question) if isinstance(question, Mapping)
                else json.dumps(question, default=str))
        return local_dm.tokens(text, self.ratio) + local_dm.QFIX

    def fit(self, context: int, say: bool = True) -> None:
        """Passes within the model's context: the pass budget at most 90% of it."""
        self.context = context
        budget = int(0.9 * context)
        if budget >= self.settings.budget:
            return
        old = self.settings.budget
        self.settings = dataclasses.replace(self.settings, budget=budget)
        if say:
            _say(f"(Ollama runs {self.base.model} with a context of {context:,} tokens: each "
                 f"pass is kept to {budget:,} estimated tokens, not {old:,})")
            if context < SMALL_CONTEXT:
                _say("(For fewer, larger passes give it more: quit Ollama and run "
                     "OLLAMA_CONTEXT_LENGTH=16384 ollama serve, or raise Context length in the "
                     "Ollama app's settings)")

    def wait_ready(self) -> None:
        """At the start: Ollama answers, has the model, and it is a decision model; the model
        is loaded now (keep_alive -1), not at the first command; passes fit its context."""
        where, key, m = self._target(), self.base.key or "", self.base.model
        status, raw = _http(where, "GET", "/api/version", timeout=local_dm.HEALTH_S, key=key)
        if status is None:
            raise decide.DecisionError(self._unreachable())
        v = (_json(raw) or {}).get("version") if status == 200 else None
        self.version = v if isinstance(v, str) and v else self.version
        status, raw = _http(where, "POST", "/api/show", {"model": m}, key=key)
        if status == 404:
            raise decide.DecisionError(f"Ollama has no model called {m}. Download it with: "
                                       f"ollama pull {m}")
        caps = (_json(raw) or {}).get("capabilities") if status == 200 else None
        if isinstance(caps, list) and "decision" not in caps:
            raise decide.DecisionError(
                f"{m} isn't a decision model (Ollama lists what it does as: "
                f"{', '.join(map(str, caps)) or 'nothing'}). Name one with DECISIONS_MODEL or "
                f"--model, such as {MODEL} (ollama pull {MODEL})")
        was = self.loaded() is not None
        t = time.monotonic()
        status, raw = _http(where, "POST", self.base.path,
                            {"model": m, **WARM_UP, "keep_alive": KEEP_ALIVE},
                            timeout=local_dm.LOAD_WAIT_S, key=key)
        took = time.monotonic() - t
        if status is None:
            raise decide.DecisionError(self._unreachable())
        wrong = (f"Ollama answers decisions at {PATH}, not at {self.base.path}: use "
                 f"{'https' if self.base.https else 'http'}://{self.base.host}{PATH}")
        if status == 404:
            if _json(raw) is None:  # Ollama's own "404 page not found": not its decisions path
                raise decide.DecisionError(wrong)
            raise decide.DecisionError(f"Ollama has no model called {m} ({_message(404, raw)}). "
                                       f"Download it with: ollama pull {m}")
        # a redirect (Ollama's, for a / at the end of the path) or a method not allowed there,
        # and a key wanted or refused: every pass would meet them
        if 300 <= status < 400 or status == 405:
            raise decide.DecisionError(wrong if self.base.path != PATH else
                                       f"Ollama answered {status} at {PATH}, where it answers "
                                       f"decisions: {_message(status, raw)}")
        if status in (401, 403):
            raise decide.DecisionError(f"{self._error(status)}: {_message(status, raw)}")
        entry = self.loaded()
        ctx = entry.get("context_length") if entry else None
        ctx = ctx if isinstance(ctx, int) and not isinstance(ctx, bool) and ctx > 0 else None
        has = f"context {ctx:,} tokens" if ctx else ""
        if status == 0:
            _say(f"(Ollama took over {local_dm.LOAD_WAIT_S:g} s to load {m}: the first command "
                 "may wait for it)")
        elif status != 200:
            _say(f"(Ollama's first request: {status}, {_message(status, raw)})")
        elif was:
            _say(f"{m} was loaded already (answered in {took:.2f} s{'; ' + has if has else ''}); "
                 "Ollama keeps it loaded")
        else:
            _say(f"Ollama loaded {m} in {took:.1f} s{' (' + has + ')' if has else ''} and keeps "
                 "it loaded")
        if ctx:
            self.fit(ctx)

    # the passes

    def _request(self, state, questions: dict, round_: int) -> tuple[int, bytes]:
        """One request on LocalServer's connection, with the model and keep_alive -1."""
        body = json.dumps({"model": self.base.model, "state": state, "questions": questions,
                           "keep_alive": KEEP_ALIVE}).encode()
        e = {"round": round_, "questions": len(questions), "status": None, "ms": 0,
             "input_tokens": None}
        self.wire.append(e)
        t = time.monotonic()
        try:
            status, raw = super().post(body)
        except local_dm.PassTimeout:
            e["status"] = "timeout"
            raise
        except decide.DecisionError:
            e["status"] = "unreachable"
            raise
        finally:
            e["ms"] = round((time.monotonic() - t) * 1000)
        e["status"] = status
        usage = (_json(raw) or {}).get("usage") if status == 200 else None
        n = usage.get("input_tokens") if isinstance(usage, Mapping) else None
        e["input_tokens"] = n if isinstance(n, int) and not isinstance(n, bool) else None
        return status, raw

    def post(self, body: bytes) -> tuple[int, bytes]:
        """One pass (a llama-server body: model, state, questions) as (status, reply), as
        llama-server would answer it.

        Within Ollama's limits: every request names this server's model and says keep_alive
        -1. A pass whose choices list at most 26 options and that asks at most 64 questions
        is one request, and Ollama's reply goes back as it is (local_dm calibrates its token
        estimate from its usage), but for each choice's confidence (below). A longer choice is
        asked in balanced parts of at most 26 options, each part with the specials the list
        has (none, HERE). Requests hold at most 64 questions (a part counts as one) and at most
        `cap` estimated tokens (a part repeats its question's instructions and specials, so
        the parts can hold more than the pass that local_dm kept to its budget), in order, a
        question's parts together when they fit. Then a request with the same state asks each
        long choice among its parts' best two options (one each if two each and the specials
        don't fit in 26) and the specials. A request fails the pass: its status, its message
        as llama-server's, the rest unsent; a timeout or a refused or broken connection:
        PassTimeout or Unreachable, as LocalServer's. A reply that isn't JSON goes back as it
        is (local_dm: bad-json).

        The merged answer. What reads a choice's answer: agent.top() takes the most likely
        option that isn't none, by its probability, against PICK_SURE 0.3, CHAIN_SURE 0.5,
        NAME_SURE 0.7 and MENU_KEEP 0.8; local_dm's plans read shares() and top() (the action
        question, which never has over 26 options, and the details' top()); support()
        multiplies an action's share by its detail's top(); best_sum takes the most likely
        option that is a sum; best_span multiplies select_start's and select_end's
        probabilities over options at 0.01 or more; drag_from takes target's probabilities
        without the drop target, none and HERE, against NOT_SURE 0.15; locate compares
        another option's probability (0.1 or more) with the choice's confidence. All of them
        read an option's probability as its share of the whole list, compare options from
        anywhere in the list, and hold it against thresholds made for whole lists. So the
        merged probabilities are the whole list's, adding up to 1 over all N options, in the
        list's order. A part's own probabilities would overstate each option in it (each part
        adds up to 1 by itself) and can't be compared across parts.

        They come from Luce's choice axiom (the odds of two options don't depend on what else
        is listed), which a softmax over options keeps: the final round gives the finalists
        and the specials their probabilities f; an option of part j that isn't a finalist
        gets p_j(o) * (sum of f over j's finalists) / (sum of p_j over j's finalists), its
        odds against its own part's finalists; then all of them are divided by their sum.
        Where the model keeps the axiom, that is exactly the whole list's answer (the offline
        tests check it to 1e-9); where it doesn't, the finalists' odds are still the final
        round's, which saw them side by side. The specials' probabilities come from the
        final round only: none means none of the options listed, so a part's none (none of
        these 25) says little about the whole list, and HERE competes there with the best of
        every part.

        choice is the final round's choice: the most likely option of the merged answer too
        (an option that isn't a finalist gets at most its part's best finalist's weight).
        confidence, of every choice, merged or as Ollama answered it, is llama-server's: the
        choice's probability (as_llama), of the merged answer for a long one. decide.choice()
        hands it to agent.py, which holds it against STEPS_SURE 0.6, PICK_SURE 0.3 and
        TARGET_SURE 0.45, thresholds set for that measure (Jev's tracks it too). Ollama's own,
        1 - H(p)/ln n over the n options it was given, reads the same probabilities lower or
        higher (lower for a sure choice among a few options, higher for a tie among many), so
        the same answer would act otherwise on Ollama than on llama-server; and a part's or the
        final round's confidence would measure another list. A part or final question without
        a usable answer leaves the question unanswered (missing, as when a server doesn't
        answer it), never a guess. Such a reply has no usage.input_tokens (its requests read
        the state more than once, so local_dm doesn't calibrate on it); "ollama" has its
        requests and their tokens."""
        data = _json(body)
        questions = data.get("questions") if data else None
        if not isinstance(questions, Mapping):  # not a pass: as it is, with model and keep_alive
            if data is not None:
                body = json.dumps({**data, "model": self.base.model,
                                   "keep_alive": KEEP_ALIVE}).encode()
            status, raw = super().post(body)
            return (status, raw) if status == 200 else (status, llama_error(status, raw))
        state = data.get("state")
        longs = {k: _Long(k, q, self.specials) for k, q in questions.items() if _long(q)}
        if not longs and len(questions) <= QUESTIONS:
            status, raw = self._request(state, dict(questions), 1)
            return (status, _llama_reply(raw)) if status == 200 else (status,
                                                                       llama_error(status, raw))
        taken = set(questions)
        groups = [longs[k].units(taken) if k in longs else [(k, None, None, q)]
                  for k, q in questions.items()]
        base = local_dm.tokens(local_dm.state_text(state), self.ratio) + local_dm.WRAP
        got: dict = {}
        sent = tokens = 0
        round_ = 1
        while groups:
            for units in _pack(groups, lambda unit: self._tokens(unit[3]), base, self.cap):
                sent += 1
                status, raw = self._request(state, {w: q for w, _, _, q in units}, round_)
                if status != 200:
                    return status, llama_error(status, raw, f" (request {sent} of this pass "
                                                            "to Ollama)")
                reply = _json(raw)
                if reply is None:
                    return status, raw
                n = self.wire[-1]["input_tokens"]
                tokens += n or 0
                answers = reply.get("answers")
                answers = answers if isinstance(answers, Mapping) else {}
                for wire, owner, slot, _ in units:
                    if owner is None:
                        if wire in answers:
                            got[wire] = answers[wire]
                    else:
                        owner.got(slot, answers.get(wire))
            for x in longs.values():
                x.advance()
            groups = [x.units(taken) for x in longs.values() if x.stage != "done"]
            round_ += 1
        for k, x in longs.items():
            a = x.answer()
            if a is not None:
                got[k] = a
        out = {k: as_llama(got[k]) for k in questions if k in got}
        return 200, json.dumps({"model": self.base.model, "answers": out,
                                "ollama": {"requests": sent, "input_tokens": tokens,
                                           "split": list(longs)}}).encode()


# ---------------------------------------------------------------- which server

def _default(jev: decide.Jev) -> bool:
    """llama-server's address, not one the user gave in DECISIONS_URL (or JEV_URL)."""
    return not decide.ENV_URL and jev.url == decide.LOCAL


def model_for(jev: decide.Jev) -> str:
    """The model to ask Ollama for: the one DECISIONS_MODEL (or --model) names; d1:2b for
    d1-2b, llama-server's name for it (the default, and what a user of llama-server set),
    which no Ollama model has."""
    return MODEL if jev.model == decide.LOCAL_MODEL else jev.model


def _client(jev: decide.Jev, url: str, model: str) -> decide.Jev:
    """`jev` (its class, key and settings), for Ollama at `url` with `model`."""
    fresh = decide.Jev(jev.key, url, model)
    out = copy.copy(jev)
    for name in ("url", "model", "https", "host", "hostname", "port", "path", "last_model"):
        setattr(out, name, getattr(fresh, name))
    out.conn = None
    out.errors = {**fresh.errors,  # 404: what local_dm says when a pass meets one
                  404: f"Ollama has no model called {model} (download it with: ollama pull "
                       f"{model}), or nothing answers at {out.path}"}
    return out


def _ollama(jev: decide.Jev, found: Mapping, settings: local_dm.Settings,
            here: str | None) -> tuple[decide.Jev, OllamaServer]:
    client = _client(jev, found["url"], found["model"])
    return client, OllamaServer(client, settings, here, found.get("version"),
                                found.get("context"))


def server_for(jev: decide.Jev, settings: local_dm.Settings, here: str | None = None, *,
               wait: bool = True) -> tuple[decide.Jev, local_dm.LocalServer]:
    """local_dm.client()'s server, and the client for it: (jev, LocalServer) for llama-server,
    (jev for Ollama, OllamaServer) for Ollama.

    wait (the start): llama-server's start as before (one GET /health; waits while it loads;
    DecisionError if refused), unless its first GET /health is refused while DECISIONS_URL
    isn't set (Ollama at FALLBACK, if it answers there) or answers with another status than
    200 or 503 (Ollama, which says 404, at the decisions URL's origin if the URL's path is
    Ollama's; asked at PATH itself, as Ollama answers a POST to PATH/ with a redirect). Ollama
    then gets its own start (OllamaServer.wait_ready), after a line naming it, its version and
    the model. Not wait (tests/run.py's clients, one per scenario): what the last start found
    there, with no request."""
    key = (jev.url, jev.model)
    if not wait:
        found = _FOUND.get(key)
        return _ollama(jev, found, settings, here) if found else (jev, local_dm.LocalServer(
            jev, settings))
    llama = local_dm.LocalServer(jev, settings)
    seen: list = []

    def health() -> int | None:  # the statuses LocalServer.wait_ready sees
        status = local_dm.LocalServer.health(llama)
        seen.append(status)
        return status
    llama.health = health
    try:
        llama.wait_ready()
    except decide.DecisionError as e:
        if seen[:1] != [None] or not _default(jev):
            raise
        v = version(FALLBACK)
        if v is None:
            raise decide.DecisionError(f"{e} Nor does Ollama answer at "
                                       f"{urllib.parse.urlsplit(FALLBACK).netloc}: to use "
                                       f"Ollama, {START[0].lower()}{START[1:]}.") from None
        found = {"url": FALLBACK, "model": model_for(jev), "version": v,
                 "instead": jev.host}
    else:
        del llama.health
        first = seen[0] if seen else 200
        u = urllib.parse.urlsplit(jev.url)
        v = version(jev) if first not in (200, 503, 0) and u.path.rstrip("/") == PATH else None
        if v is None:
            _FOUND.pop(key, None)
            return jev, llama
        # PATH itself: Ollama answers a POST to it with a / at the end with a redirect
        found = {"url": urllib.parse.urlunsplit((u.scheme, u.netloc, PATH, "", "")),
                 "model": model_for(jev), "version": v}
    client, server = _ollama(jev, found, settings, here)
    _say(f"Decision server: Ollama {found['version']} at {client.host}, model {client.model}"
         + (f" (nothing answers at {found['instead']})" if found.get("instead") else ""))
    server.wait_ready()
    found = {**found, "version": server.version, "context": server.context}
    _FOUND[key] = found
    return client, server
