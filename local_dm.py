"""The local decision model's own request structure (agent.py --local).

Jev on OpenRouter answers a step's questions side by side, so Brain asks them all in one
request. A small model on this Mac (llama.cpp's llama-server running Liquid AI's d1-2B) reads
each pass from scratch, at most 16 questions at a time, one request after another. With
--local, Brain's request is therefore split into passes and asked in stages, as Brain reads
the answers:

- G: whether the words are a finished command (all hear() reads at a pause that isn't one);
- A (A2 on later steps): the action, with `risky` always in the same pass;
- C: on later steps, whether the command is done (if it is, nothing else is asked);
- D1, D2: the details of the actions that can still be chosen;
- P: pick_words' two questions; any other request: all its questions at once.

The questions, their wording and the thresholds never change: this module only decides
which of Brain's questions go in which pass, and when. agent.py imports it only with --local;
the Jev path never does. Settings: the SKYDIVE_LOCAL_* variables (Settings), read once, by
client(). Standard library and decide only; it never imports agent and starts no threads.
"""

from __future__ import annotations

import copy
import dataclasses
import http.client
import json
import math
import os
import sys
import threading
import time
from collections.abc import Iterable, Mapping

import clock
import decide

EPSILON, QFIX, WRAP = 0.05, 18, 25  # side-key share floor; tokens per question; per pass
RATIO0 = 3.3                 # characters per token to start with (calibrated as passes come back)
RATIO_MIN, RATIO_MAX = 2.8, 4.2
MAX_QUESTIONS = 16           # per pass: d1-2B's trained set size
MAX_OPTIONS = 255            # per choice: llama-server's limit
HEALTH_S = 2.0               # GET /health's timeout
LOAD_WAIT_S = 120.0          # how long the start waits for llama-server to load the model
HINT_EVERY_S = 10.0          # a hint that llama-server is down or loading: at most this often

NEVER_SENT = frozenset({"scroll_part", "target_box", "target_visible"})  # read only with pictures
GATE = ("finished", "has_command", "continues_last", "reply")
ACT = ("teach", "recipe", "action", "risky", "steps_needed", "get_to", "one_more", "last_step")
ACT_LATER = ("action", "risky", "last_step")  # what Brain asks of these after the first step
PAIR = ("action", "risky")   # always in one pass: never an action without its risky gate
MENUS = "menu_*"             # every asked menu_k
DETAILS = {"click": ("target",), "double_click": ("target",), "right_click": ("target",),
           "move_mouse": ("target",), "drag": ("target", "drop_target", "at_pointer"),
           "select_text": ("select_from", "select_to", "select_part", "select_place",
                           "select_sentence", "target"),
           "type_text": ("text", "browser"), "go_to_website": ("text", "browser"),
           "web_search": ("text", "browser"), "calculate": ("text",),
           "menu_command": (MENUS,), "shortcut": ("shortcut", "times"),
           "system_key": ("system_key", "times"), "open_app": ("app",),
           "open_folder": ("folder",),
           "scroll": ("scroll_direction", "scroll_amount", "times", "target", "at_pointer"),
           "nudge_mouse": ("scroll_direction", "times"), "done": (), "unclear": ()}
CHAIN = {"click_field_then_type": ("text", "browser"),
         "switch_app_then_act": ("app", "text", "browser", MENUS, "shortcut", "times"),
         "go_to_tab_then_key": (MENUS, "shortcut", "times"),
         "click_item_then_key": (MENUS, "shortcut", "times"),
         "select_text_then_key": (MENUS, "shortcut", "times")}
KNOWN_DETAILS = frozenset(k for names in (*DETAILS.values(), *CHAIN.values()) for k in names
                          if k != MENUS)
# choices whose options are things by name: the name goes in front of a description
REWRITE = frozenset({"target", "drop_target", "text", "shortcut", "app", "folder",
                     "select_start", "select_end", "select_exact"})
D_SCREEN = "not sent this time; a question that picks something on the screen lists it by name"
DROP = {"G": ("steps_already_done_for_this_command", "earlier_commands", "screen", "seen_before",
              "changes_after_the_last_step", "your_mouse_pointer", "things_on_screen"),
        "C": ("earlier_commands", "screen", "seen_before", "your_mouse_pointer",
              "things_on_screen"),
        "D1": ("things_on_screen",), "D2": ("things_on_screen",)}

# why a key reads as absent (the L4 test hook's `rule`)
NEVER = "never sent"                 # never read without pictures (NEVER_SENT, box questions)
DONE_CLOSED = "command done"         # the C pass said the command is done
NOT_NEEDED = "no contender needs it"  # left after D1 and D2
NOT_ASKED = "not asked"              # Brain never asked it


# ---------------------------------------------------------------- settings and rules

def _either(words: Iterable[str]) -> str:
    words = list(words)
    return ", ".join(words[:-1]) + " or " + words[-1]


@dataclasses.dataclass(frozen=True)
class Settings:
    """The SKYDIVE_LOCAL_* settings (README, Local mode)."""
    requests: str = "staged"  # staged | packed (everything, as few passes as fit) | one (today's)
    budget: int = 7400        # estimated tokens per pass (90% of -ub 8192)
    timeout: float = 30.0     # seconds of silence before a pass is given up (never resent)
    state: str = "trim"       # trim (each pass's own state) | full (Brain's state every time)
    exact: bool = False       # side keys fetched whenever their share is above 0 (ε = 0)
    log: bool = False         # one line per pass: kind, names, tokens, seconds, status

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        """Read once (by client()). An unknown value: the default, with a line saying so."""
        env = os.environ if env is None else env
        d = cls()

        def raw(name: str) -> str:
            return str(env.get(name) or "").strip().lower()

        def word(name: str, allowed: tuple, default: str) -> str:
            v = raw(name)
            if v and v not in allowed:
                print(f"({name}={v!r} is not {_either(allowed)}: using {default})")
            return v if v in allowed else default

        def number(name: str, default: float, lo: float, hi: float) -> float:
            v = raw(name)
            if not v:
                return default
            try:
                x = float(v)
            except ValueError:
                x = math.nan
            if not math.isfinite(x):
                print(f"({name}={v!r} is not a number: using {default:g})")
                return default
            return min(max(x, lo), hi)

        def flag(name: str, default: bool) -> bool:
            v = raw(name)
            if v in ("1", "yes", "on", "true"):
                return True
            if v in ("0", "no", "off", "false"):
                return False
            if v:
                print(f"({name}={v!r} is not 0 or 1: using {int(default)})")
            return default

        return cls(requests=word("SKYDIVE_LOCAL_REQUESTS", ("staged", "packed", "one"),
                                 d.requests),
                   budget=int(number("SKYDIVE_LOCAL_BUDGET", d.budget, 1000, 60000)),
                   timeout=number("SKYDIVE_LOCAL_TIMEOUT", d.timeout, 5, 600),
                   state=word("SKYDIVE_LOCAL_STATE", ("trim", "full"), d.state),
                   exact=flag("SKYDIVE_LOCAL_EXACT", d.exact),
                   log=flag("SKYDIVE_LOCAL_LOG", d.log))


class Rules:
    """agent.py's rules this module reads, from agent's globals (never imported: run as a
    script, agent.py is __main__, and an import would load a second copy)."""
    NAMES = ("ACTIONS", "ACTING", "GET_THERE", "THEN_STEP", "POINTER_ACTIONS", "SHORTCUTS",
             "HERE", "GO_FIRST", "ALT_SHARE", "RISKY", "DONE", "DONE_FIRST", "ONE_MORE",
             "PICK_SURE", "top", "support", "best_sum")

    def __init__(self, g: Mapping[str, object]):
        for name in self.NAMES:
            try:
                value = g[name]
            except (KeyError, TypeError):
                raise decide.DecisionError(f"--local: agent.py has no {name}; local_dm.py and "
                                           "agent.py are out of step") from None
            setattr(self, name, value)


# ---------------------------------------------------------------- questions and passes

def is_gate(k: str) -> bool:
    """A question of the gate (G): is it a finished command, and which."""
    return k in GATE or k.startswith(("split_", "corrects_"))


def is_menu(k: str) -> bool:
    return k.startswith("menu_") and k[5:].isdigit()


def _known_detail(k: str) -> bool:
    return k in KNOWN_DETAILS or is_menu(k)


def _is_detail(k: str) -> bool:
    return not (is_gate(k) or k in ACT or k == "command_done" or k in NEVER_SENT
                or k in ("select_start", "select_end", "select_exact"))


def detail_keys(action: str, asked: Iterable[str], menus: Iterable[str] | None = None) -> list[str]:
    """The detail keys of `action` among the questions asked (MENUS: every asked menu_k), in
    their order; an action this module doesn't know: every asked detail key."""
    asked = list(asked)
    menus = [k for k in asked if is_menu(k)] if menus is None else list(menus)
    names = DETAILS.get(action)
    if names is None:
        want = {k for k in asked if _is_detail(k)}
    else:
        want = {m for n in names for m in (menus if n == MENUS else (n,))}
    return [k for k in asked if k in want]


def request_kind(questions: Mapping) -> str:
    """Which of Brain's requests this is: listen (hear's), pick (pick_words), later (a step
    after the first), first (a first step not from a listen) or other."""
    if "finished" in questions:
        return "listen"
    if "select_start" in questions or "select_exact" in questions:
        return "pick"
    if "action" in questions:
        return "later" if "command_done" in questions else "first"
    return "other"


def _one_line(s: str) -> str:
    return s.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


def d1_options(name: str, question: Mapping, rules) -> dict:
    """The question as d1-2B gets it (a new dict; Brain's stays as it is). llama-server shows
    an option's description instead of its key, so where the key is the name of the thing (a
    tab, the words to type, a menu command), the name goes in front: 'Inbox (tab 2 of 5 from
    the left)'. Line breaks become spaces, instructions start with their first word (a
    leading newline breaks the prompt's layout), and a choice keeps at most 255 options."""
    q = dict(question)
    if isinstance(q.get("instructions"), str):
        q["instructions"] = q["instructions"].lstrip()
    crit = q.get("criteria")
    if q.get("type") != "choice" or not isinstance(crit, Mapping):
        return q
    named = name in REWRITE or is_menu(name)
    keep = {"none", getattr(rules, "HERE", None)}  # their descriptions already say what they are
    if name == "shortcut":
        keep |= set(getattr(rules, "SHORTCUTS", None) or ())
    out = {}
    for key, desc in crit.items():
        k = str(key)
        broken = "\n" in k or "\r" in k
        if named and key not in keep:
            if desc:
                desc = f"{k} ({desc})"
            elif "_" in k or broken:  # shown as it is, not with spaces for its _
                desc = k
        if isinstance(desc, str):
            desc = _one_line(desc)
        elif not desc and broken:
            desc = _one_line(k)
        out[key] = desc
    if len(out) > MAX_OPTIONS:  # Brain keeps lists within this; HERE and none come last
        items = list(out.items())
        out = dict(items[:MAX_OPTIONS - 2] + items[-2:])
        print(f"  (local: {name} had {len(items)} options; kept the first {MAX_OPTIONS - 2} "
              "and the last 2)")
    q["criteria"] = out
    return q


def state_text(state) -> str:
    """The state as llama-server puts it in the prompt."""
    return state if isinstance(state, str) else json.dumps(state, indent=2, ensure_ascii=False)


def rendered(question: Mapping) -> str:
    """The question as llama-server lays it out, each option's code counted as two letters."""
    instructions = question.get("instructions")
    text = instructions if isinstance(instructions, str) else str(instructions or "")
    kind, crit = question.get("type"), question.get("criteria")
    if kind == "choice" and isinstance(crit, Mapping):
        lines = "\n".join(f"AA {d if d else str(k).replace('_', ' ')}" for k, d in crit.items())
        return f"{text}\n\nOptions:\n{lines}\n\nReply with the option code only."
    if kind == "score" and isinstance(crit, (list, tuple)):
        lines = "\n".join(f"{i} {level}" for i, level in enumerate(crit))
        return f"{text}\n\n{lines}\nReply with a single digit 0-{max(0, len(crit) - 1)} only."
    if kind == "noul":
        return f"{text}\n\nReply with yes or no only."
    return f"{text}\n\n{json.dumps(crit, ensure_ascii=False, default=str)}" if crit else text


def _counts(s: str) -> tuple[int, int, int]:
    """(ASCII characters, other characters, the UTF-8 bytes of those)."""
    ascii_chars = len(s.encode("ascii", "ignore"))
    other = len(s) - ascii_chars
    wide = len(s.encode("utf-8", "surrogatepass")) - ascii_chars if other else 0
    return ascii_chars, other, wide


def tokens(s: str, ratio: float = RATIO0) -> int:
    """Estimated tokens: ASCII at `ratio` characters a token, any other character a token for
    each byte of its UTF-8, the most a byte-level tokenizer reads (GPT-2's reads about 2 a
    Chinese character, 2-3 an emoji or a Korean syllable, 1-2 an accented or Cyrillic letter)."""
    a, _, wide = _counts(s)
    return math.ceil(a / ratio) + wide


def estimate_tokens(state, questions: Mapping | None = None, ratio: float = RATIO0) -> int:
    """A pass's estimated tokens: the state, WRAP, and each question with QFIX. Also takes a
    Pass, or a request body (bytes, or a dict with "state" and "questions") on its own."""
    if questions is None:
        body = state
        if isinstance(body, Pass):
            state, questions = body.state, body.questions
        else:
            if isinstance(body, (bytes, bytearray)):
                body = state = body.decode("utf-8", errors="replace")
            if isinstance(body, str):
                try:
                    body = json.loads(body)
                except ValueError:  # a state that is text
                    body = None
            if isinstance(body, Mapping) and "questions" in body and "state" in body:
                state, questions = body["state"], body["questions"]
    ratio = ratio or RATIO0
    return (tokens(state_text(state), ratio) + WRAP
            + sum(tokens(rendered(q), ratio) + QFIX for q in (questions or {}).values()))


def pack(keys: Iterable[str], sizes: Mapping[str, int], state_tokens: int,
         budget: int) -> list[list[str]]:
    """The passes for these questions (in Brain's order): at most MAX_QUESTIONS and `budget`
    estimated tokens each, every pass starting at state + WRAP. action and risky are one item,
    placed first; the rest go first-fit, biggest first. A question too big for the budget
    alone gets a pass of its own. Each pass in Brain's order, passes by their first question."""
    keys = list(keys)
    where = {k: i for i, k in enumerate(keys)}
    pinned = PAIR if all(k in where for k in PAIR) else None
    items = [tuple(k for k in keys if k in PAIR)] if pinned else []
    rest = [(k,) for k in keys if not (pinned and k in PAIR)]
    rest.sort(key=lambda it: (-sizes[it[0]], where[it[0]]))
    base = state_tokens + WRAP
    passes: list[list] = []  # [keys, load, full]
    for item in items + rest:
        size = sum(sizes[k] for k in item)
        if base + size > budget:  # too big even alone: a pass of its own
            passes.append([list(item), base + size, True])
            continue
        for p in passes:
            if not p[2] and len(p[0]) + len(item) <= MAX_QUESTIONS and p[1] + size <= budget:
                p[0].extend(item)
                p[1] += size
                break
        else:
            passes.append([list(item), base + size, False])
    out = [sorted(p[0], key=where.__getitem__) for p in passes]
    return sorted(out, key=lambda ks: where[ks[0]])


def trim_state(state, kind: str):
    """The state a pass of this kind sends with SKYDIVE_LOCAL_STATE=trim: G, C and D leave out
    what their questions don't need (keys dropped, so a key Brain adds later still goes)."""
    drop = DROP.get(kind)
    if drop is None or not isinstance(state, Mapping):
        return state
    out = {k: v for k, v in state.items() if k not in drop}
    if kind in ("D1", "D2") and "screen" in out:
        out["screen"] = D_SCREEN
    return out


def _trimmable(state) -> bool:
    if not isinstance(state, Mapping):
        return False
    things = state.get("things_on_screen")
    return ("seen_before" in state or "earlier_commands" in state
            or (isinstance(things, list) and len(things) > 100))


def trim_400(state):
    """The state for a pass llama-server turned down (400): without what was seen and done
    before, and at most 100 things on the screen."""
    if not isinstance(state, Mapping):
        return state
    out = {k: v for k, v in state.items() if k not in ("seen_before", "earlier_commands")}
    things = out.get("things_on_screen")
    if isinstance(things, list) and len(things) > 100:
        out["things_on_screen"] = things[:100]
    return out


def shares(a: Mapping, name: str) -> dict[str, float]:
    """A choice answer's own probabilities, clipped at 0 (empty if not answered)."""
    answer = a.get(name)
    probs = answer.get("probabilities") if isinstance(answer, Mapping) else None
    out = {}
    for k, v in (probs.items() if isinstance(probs, Mapping) else ()):
        try:
            p = float(v or 0.0)
        except (TypeError, ValueError, OverflowError):  # (a JSON integer too big for a float)
            p = 0.0
        out[k] = p if p > 0 else 0.0
    return out


def valid_noul(answer) -> bool:
    """A noul answer with a finite number (not a JSON integer too big for a float)."""
    if not isinstance(answer, Mapping) or answer.get("type") != "noul":
        return False
    p = answer.get("noul")
    if not isinstance(p, (int, float)) or isinstance(p, bool):
        return False
    try:
        return math.isfinite(p)
    except OverflowError:
        return False


def _items(keys: list[str]) -> list[list[str]]:
    """The keys one by one, action and risky together (where the first of them is)."""
    pair = [k for k in keys if k in PAIR]
    out = []
    for k in keys:
        if k in PAIR and len(pair) == 2:
            if k == pair[0]:
                out.append(pair)
        else:
            out.append([k])
    return out


@dataclasses.dataclass
class Pass:
    """One request to llama-server: some of Brain's questions, with a state."""
    kind: str      # G, A, A2, C, D1, D2, P, other or packed
    keys: tuple    # the questions' names, in Brain's order
    state: object  # the state it sends
    questions: dict  # name -> the question as d1_options made it
    est: int       # estimated tokens

    def body(self, model: str) -> bytes:
        return json.dumps({"model": model, "state": self.state,
                           "questions": self.questions}).encode()


# ---------------------------------------------------------------- the server

class PassTimeout(decide.DecisionError):
    """No reply within SKYDIVE_LOCAL_TIMEOUT: the pass is given up, never sent again."""


class Unreachable(decide.DecisionError):
    """Connection refused or broken."""


class LocalServer:
    """llama-server, as every client for it uses it (one per client() call, shared by the
    clones): one pass on the wire at a time (`lane`), on the caller's thread."""

    name = "llama-server"  # the server, as the lines about a pass name it
    on_503 = ("is still loading the model", "is still loading")  # its 503: the error, the hint

    def __init__(self, base: decide.Jev, settings: Settings):
        self.base, self.settings = base, settings
        self.lane = threading.Lock()
        self.conn: http.client.HTTPConnection | None = None
        self.ratio = RATIO0
        self.passes: list[dict] = []
        self._hinted: dict[str, float] = {}

    # the transport: the only network code (tests replace post)

    def _connection(self) -> http.client.HTTPConnection:
        if self.conn is None:
            kind = http.client.HTTPSConnection if self.base.https else http.client.HTTPConnection
            self.conn = kind(self.base.hostname, self.base.port, timeout=self.settings.timeout)
        return self.conn

    def _drop(self) -> None:
        if self.conn is not None:
            self.conn.close()
        self.conn = None

    def _unreachable(self) -> str:
        return f"Could not reach {self.base.host}. Is llama-server running?"

    @clock.timed("ask", lambda got: "a pass")
    def post(self, body: bytes) -> tuple[int, bytes]:
        """(status, body) of one POST of a pass. Sent again only if a kept-alive connection
        that has already carried a request breaks before any reply; never after a timeout."""
        headers = {"Content-Type": "application/json"}
        if self.base.key:
            headers["Authorization"] = f"Bearer {self.base.key}"
        for attempt in (0, 1):
            conn = self._connection()
            kept, answered = conn.sock is not None, False  # open: it carried a request before
            try:
                conn.request("POST", self.base.path, body, headers)
                r = conn.getresponse()
                answered = True
                return r.status, r.read()
            except TimeoutError:
                self._drop()
                raise PassTimeout(f"{self.name} took over {self.settings.timeout:g} s") from None
            except (BrokenPipeError, ConnectionResetError):  # RemoteDisconnected is one too
                self._drop()
                if kept and not answered and not attempt:
                    continue  # the server had closed the idle connection: once more, on a new one
                raise Unreachable(self._unreachable()) from None
            except (OSError, http.client.HTTPException):
                self._drop()
                raise Unreachable(self._unreachable()) from None
            except ValueError:  # http.client refused a header or the URL; its message holds the key
                self._drop()
                raise decide.DecisionError("The request could not be sent: check the API key and "
                                           "DECISIONS_URL.") from None
        raise AssertionError

    def health(self) -> int | None:
        """GET /health's status; None if refused or unreachable, 0 if no reply in HEALTH_S."""
        kind = http.client.HTTPSConnection if self.base.https else http.client.HTTPConnection
        conn = kind(self.base.hostname, self.base.port, timeout=HEALTH_S)
        try:
            conn.request("GET", "/health")
            r = conn.getresponse()
            r.read()
            return r.status
        except TimeoutError:
            return 0
        except (OSError, http.client.HTTPException, ValueError):
            return None
        finally:
            conn.close()

    def wait_ready(self) -> None:
        """At the start: quits if nothing answers; waits while llama-server loads the model."""
        status = self.health()
        if status is None:
            raise decide.DecisionError(f"Could not reach {self.base.host}. Is the decision server "
                                       "(llama-server) running? Start it as the README's Local "
                                       "mode shows.")
        if status == 503:
            print("llama-server is loading the model…")
            end = time.monotonic() + LOAD_WAIT_S
            while status == 503 and time.monotonic() < end:
                time.sleep(1.0)
                status = self.health()

    # passes

    def run_pass(self, p: Pass, strict: bool = False) -> dict:
        """The answers to `p`'s questions (those it got): sent on the lane, with the failure
        rules of the design's section 9. strict (an early request's gate, pick_words): a
        failure that may pass raises DecisionError instead of leaving the answers missing."""
        with self.lane:
            return self._ladder(p, strict)

    def _ladder(self, p: Pass, strict: bool) -> dict:
        status, data, msg = self._send(p, "", strict)
        if status == 200:
            return self._got(p, data)
        if status == 400:
            return self._turned_down(p, msg, strict)
        if status in (500, "bad-json"):
            return self._broke(p, status, msg, strict)
        self._give_up(status, msg, strict)
        return {}

    def _turned_down(self, p: Pass, msg: str, strict: bool) -> dict:
        """400: once more with less state, then a question at a time, then missing (also when
        strict: a 400 is no hiccup, and neither is a 500 on the way). A part that times out or
        meets a server that is loading, gone or failing otherwise ends the pass: the rest stays
        missing, unsent (each part could take SKYDIVE_LOCAL_TIMEOUT again)."""
        if _trimmable(p.state):
            p = self._part(p, p.keys, trim_400(p.state))
            status, data, m = self._send(p, "trim", strict)
            if status == 200:
                return self._got(p, data)
            if status not in (400, 500, "bad-json"):
                self._give_up(status, m, strict)
                return {}
            msg = m or msg
        got: dict = {}
        refused: list[str] = []
        items = _items(list(p.keys))
        if len(items) > 1:
            for item in items:
                part = self._part(p, item, p.state)
                status, data, m = self._send(part, "split", strict)
                if status == 200:
                    got.update(self._got(part, data))
                elif status in (400, 500, "bad-json"):
                    refused += item
                    msg = m or msg
                else:
                    self._give_up(status, m, strict)
                    break  # the rest of the pass is not sent
        else:
            refused = list(p.keys)
        if refused:
            print(f"  ({self.name} turned down {', '.join(refused)}: {msg})")
        return got

    def _broke(self, p: Pass, status, msg: str, strict: bool) -> dict:
        """500 (or a reply that isn't answers): once more in another order, then in halves.
        A half that times out or meets a server that is loading, gone or failing otherwise
        ends the pass, as in _turned_down: the other half is not sent."""
        keys, got, lost = list(p.keys), {}, []
        if len(keys) > 1:
            rotated = self._part(p, keys[1:] + keys[:1], p.state)
            s, data, m = self._send(rotated, "rotate", strict)
            if s == 200:
                return self._got(rotated, data)
            if s not in (400, 500, "bad-json"):
                self._give_up(s, m, strict)
                return {}
            msg = m or msg
            items = _items(keys)
            if len(items) > 1:
                mid = (len(items) + 1) // 2
                for half in ([k for it in items[:mid] for k in it],
                             [k for it in items[mid:] for k in it]):
                    part = self._part(p, half, p.state)
                    s, data, m = self._send(part, "half", strict)
                    if s == 200:
                        got.update(self._got(part, data))
                    elif s in (400, 500, "bad-json"):
                        lost += half
                        msg = m or msg
                    else:
                        self._give_up(s, m, strict)
                        break  # the other half is not sent
            else:
                lost = keys
        else:
            lost = keys
        if lost:
            text = f"{self._error(500 if status == 'bad-json' else status)}: {msg}"
            if strict:
                raise decide.DecisionError(text)
            print(f"  ({self.name} failed on {', '.join(lost)}: {msg})")
        return got

    def _give_up(self, status, msg: str, strict: bool) -> None:
        """A pass that can't be answered now: its keys stay missing (lenient), with a hint;
        DecisionError if strict. A configuration error (401, 403, 404) always raises."""
        if status in (401, 403, 404):
            raise decide.DecisionError(f"{self._error(status)}: {msg}")
        if status == 503:
            if strict:
                raise decide.DecisionError(f"{self.name} {self.on_503[0]}")
            self._hint("loading", f"  ({self.name} {self.on_503[1]})")
        elif status == "unreachable":
            if strict:
                raise decide.DecisionError(self._unreachable())
            self._hint("unreachable", f"  ({self._unreachable()})")
        elif status == "timeout":
            text = f"{self.name} took over {self.settings.timeout:g} s"
            if strict:
                raise decide.DecisionError(text)
            print(f"  ({text}: skipped)")
        else:
            text = f"{self._error(status)}: {msg}"
            if strict:
                raise decide.DecisionError(text)
            print(f"  ({self.name}: {text}; skipped)")

    def _error(self, status) -> str:
        errors = getattr(self.base, "errors", None) or decide.ERRORS
        return errors.get(status, f"Decision model error {status}")

    def _hint(self, kind: str, text: str) -> None:
        now = time.monotonic()
        if now - self._hinted.get(kind, -math.inf) >= HINT_EVERY_S:
            self._hinted[kind] = now
            print(text)

    def _part(self, p: Pass, keys, state) -> Pass:
        qs = {k: p.questions[k] for k in keys}
        return Pass(p.kind, tuple(keys), state, qs, estimate_tokens(state, qs, self.ratio))

    @staticmethod
    def _got(p: Pass, data: dict) -> dict:
        answers = data.get("answers")
        answers = answers if isinstance(answers, Mapping) else {}
        return {k: answers[k] for k in p.keys if k in answers}

    def _send(self, p: Pass, retry: str, strict: bool) -> tuple:
        """One request on the wire: (status or "timeout"/"unreachable"/"bad-json", reply
        dict or None, the server's message). Logged in `passes`."""
        body = p.body(self.base.model)
        pieces = [state_text(p.state)] + [rendered(q) for q in p.questions.values()]
        est = (sum(tokens(s, self.ratio) for s in pieces) + WRAP + QFIX * len(p.keys))
        t = time.monotonic()
        try:
            status, raw = self.post(body)
        except (PassTimeout, TimeoutError):
            status, raw = "timeout", b""
        except (Unreachable, OSError, http.client.HTTPException):
            status, raw = "unreachable", b""
        ms = (time.monotonic() - t) * 1000
        data, msg, served = None, "", None
        if not isinstance(raw, (bytes, bytearray)):
            raw = str(raw).encode()
        if isinstance(status, int):
            try:
                data = json.loads(raw)
            except ValueError:
                data = None
            if not isinstance(data, dict):
                data = None
            if status == 200 and data is None:
                status, msg = "bad-json", raw[:300].decode(errors="replace")
            elif status != 200:
                err = (data or {}).get("error")  # {"message": ...}, or just text on some servers
                msg = err.get("message") if isinstance(err, dict) else err
                if not isinstance(msg, str) or not msg:
                    msg = raw[:300].decode(errors="replace")
            else:
                usage = data.get("usage")
                n = usage.get("input_tokens") if isinstance(usage, dict) else None
                served = n if isinstance(n, int) and not isinstance(n, bool) else None
                if served and served > 0 and est <= self.settings.budget:
                    self._calibrate(pieces, len(p.keys), served)
        self.passes.append({
            "kind": p.kind, "retry": retry, "keys": list(p.keys), "est": est, "served": served,
            "ms": round(ms), "status": status, "strict": strict,
            "thread": threading.current_thread().name, "chars": len(body),
            "options": sum(len(q.get("criteria") or {}) for q in p.questions.values()
                           if q.get("type") == "choice")})
        if self.settings.log:
            print(f"    (local {p.kind}{'/' + retry if retry else ''}: {len(p.keys)} q, est "
                  f"{est}, served {'-' if served is None else served} tokens, {ms / 1000:.2f} s, "
                  f"{status}: {' '.join(p.keys)})")
        return status, data, msg

    def _calibrate(self, pieces: list[str], questions: int, served: int) -> None:
        """ASCII characters per token, from the tokens the server says it read (a pass within
        the budget, so not split by the server). The other characters read at most a token a
        UTF-8 byte (and maybe none): the ratio moves only as far as that makes certain (an
        ASCII pass: all the way), so text in other scripts never makes it optimistic."""
        a = wide = 0
        for s in pieces:
            x, _, z = _counts(s)
            a, wide = a + x, wide + z
        if not a:
            return
        rest = served - QFIX * questions - WRAP  # the tokens of the ASCII and other characters
        most = a / (rest - wide) if rest > wide else math.inf  # the ratio is at most this
        least = a / rest if rest > 0 else 0.0                  # and at least this
        if most < self.ratio:
            target = most
        elif least > self.ratio:
            target = least
        else:
            return
        self.ratio = min(max(0.7 * self.ratio + 0.3 * target, RATIO_MIN), RATIO_MAX)

    def totals(self) -> dict:
        return _totals(self.passes)


def _totals(passes: list[dict]) -> dict:
    out = {"passes": 0, "failed": 0, "est": 0, "served": 0, "ms": 0, "by_kind": {},
           "by_status": {}}
    for e in passes:
        k = out["by_kind"].setdefault(e["kind"], {"passes": 0, "est": 0, "served": 0, "ms": 0})
        for d in (out, k):
            d["passes"] += 1
            d["est"] += e["est"]
            d["served"] += e["served"] or 0
            d["ms"] += e["ms"]
        out["failed"] += e["status"] != 200
        out["by_status"][str(e["status"])] = out["by_status"].get(str(e["status"]), 0) + 1
    return out


def pass_totals(passes: list[dict]) -> str:
    """The pass logs summed up, for a run of the tests (tests/run.py --local)."""
    if not passes:
        return "Local passes: none"
    t = _totals(passes)
    bad = ", ".join(f"{s} {n}" for s, n in sorted(t["by_status"].items()) if s != "200")
    lines = [f"Local passes: {t['passes']} on the wire" + (f" ({bad})" if bad else "")
             + f", {t['est']:,} tokens estimated, {t['served']:,} served, "
               f"{t['ms'] / 1000:.1f} s in all"]
    for kind, k in t["by_kind"].items():
        ms = sorted(e["ms"] for e in passes if e["kind"] == kind)
        est = sorted(e["est"] for e in passes if e["kind"] == kind)
        lines.append(f"  {kind:<6} {k['passes']:>5} passes, median {est[len(est) // 2]:,} tokens "
                     f"and {ms[len(ms) // 2] / 1000:.2f} s; {k['ms'] / 1000:.1f} s in all")
    return "\n".join(lines)


# ---------------------------------------------------------------- the plan of a request

class Plan:
    """Which of a request's questions go in which stage, and the passes of each stage."""

    def __init__(self, kind: str, state, questions: Mapping, rules: Rules, settings: Settings):
        self.kind, self.state, self.questions = kind, state, questions
        self.rules, self.settings = rules, settings
        self.asked = list(questions)
        self.asked_set = set(self.asked)
        boxes = {k for k, q in questions.items()
                 if isinstance(q, Mapping) and q.get("type") == "box"}
        self.never = [k for k in self.asked if k in NEVER_SENT or k in boxes]
        self.order = [k for k in self.asked if k not in NEVER_SENT and k not in boxes]
        self.menus = [k for k in self.order if is_menu(k)]
        packed = settings.requests == "packed"
        self.act: list[str] = []
        self.act_kind = ""
        if kind == "pick":
            self.eager, self.eager_kind = list(self.order), "P"
        elif packed or kind not in ("listen", "first", "later"):
            self.eager, self.eager_kind = list(self.order), "packed" if packed else "other"
        elif kind == "listen":
            self.eager, self.eager_kind = [k for k in self.order if is_gate(k)], "G"
            self.act, self.act_kind = [k for k in self.order if k in ACT], "A"
        elif kind == "first":
            self.eager, self.eager_kind = [k for k in self.order if k in ACT], "A"
        else:  # later
            self.eager, self.eager_kind = [k for k in self.order if k == "command_done"], "C"
            self.act, self.act_kind = [k for k in self.order if k in ACT], "A2"
        taken = set(self.eager) | set(self.act)
        self.details = [k for k in self.order if k not in taken]
        self.detail_set = set(self.details)
        self.unknown = {k for k in self.details if not _known_detail(k)}
        self.unknown_actions: set[str] = set()
        self.fetched_actions: set[str] = set()
        self.ub: dict[str, float] = {}
        self.moving = False
        self.stages: list[str] = []
        self.sent: set[str] = set()
        self._eager_set, self._act_set = set(self.eager), set(self.act)
        self._done = {"eager": False, "act": not self.act, "D1": False, "D2": False}

    def _passes(self, kind: str, keys: Iterable[str], ratio: float) -> list[Pass]:
        want = set(keys)
        keys = [k for k in self.order if k in want and k not in self.sent]
        if not keys:
            return []
        self.sent.update(keys)
        self.stages.append(kind)
        state = self.state if self.settings.state == "full" else trim_state(self.state, kind)
        qs = {k: d1_options(k, self.questions[k], self.rules) for k in keys}
        st = tokens(state_text(state), ratio)
        sizes = {k: tokens(rendered(q), ratio) + QFIX for k, q in qs.items()}
        return [Pass(kind, tuple(g), state, {k: qs[k] for k in g},
                     st + WRAP + sum(sizes[k] for k in g))
                for g in pack(keys, sizes, st, self.settings.budget)]

    def eager_stage(self, ratio: float = RATIO0) -> list[Pass]:
        """The passes ask() sends at once."""
        self._done["eager"] = True
        return self._passes(self.eager_kind, self.eager, ratio)

    def next_stage(self, key: str, snap: Mapping,
                   ratio: float = RATIO0) -> tuple[list[Pass], dict[str, str]]:
        """The passes of the next stage `key` needs (planned on `snap`, the answers so far),
        and the keys to close once they are answered, with the rule that closes them."""
        if key in self._eager_set and not self._done["eager"]:
            return self.eager_stage(ratio), {}
        if not self._done["act"] and (key in self._act_set or key in self.detail_set):
            self._done["act"] = True
            return self._passes(self.act_kind, self.act, ratio), {}
        if key in self.detail_set:
            if not self._done["D1"]:
                self._done["D1"] = True
                return self._passes("D1", self.plan_d1(snap), ratio), {}
            if not self._done["D2"]:
                self._done["D2"] = True
                keys = self.plan_d2(snap)
                return (self._passes("D2", keys, ratio),
                        {k: NOT_NEEDED for k in self.details if k not in keys})
        return [], {key: NOT_NEEDED}  # nothing left that would answer it

    def after(self, kind: str | None, snap: Mapping) -> dict[str, str]:
        """Keys to close after a stage: after the done check (C), if the command is done,
        every other question (run() then stops at its own done check)."""
        if kind == "C" and decide.noul(snap, "command_done") >= self.rules.DONE:
            return {k: DONE_CLOSED for k in self.order if k != "command_done"}
        return {}

    def _expand(self, names: Iterable[str]) -> set[str]:
        return {m for n in names for m in (self.menus if n == MENUS else (n,))}

    def plan_d1(self, a: Mapping) -> list[str]:
        """D1: the details of every action whose share could still reach the floor
        choose() tries, side keys that change the shares or ways, chain keys, the target a
        waiting step or a risky nudge needs, and any key this module doesn't know."""
        R = self.rules
        eps = 0.0 if self.settings.exact else EPSILON
        r, g = shares(a, "action"), shares(a, "get_to")
        hi = {w: p for w, p in g.items() if w in R.GET_THERE and p > 0}
        self.moving = sum(hi.values()) >= R.GO_FIRST  # away() may return ways
        receivers = {R.GET_THERE[w][0] for w in hi} if self.moving else set()
        moved = sum(r.get(x, 0.0) for x in R.ACTING) if self.moving else 0.0
        # selecting words first gets its part of that share too, but for typing's (action_probs)
        words = g.get("select_text_then_key", 0.0) if self.moving else 0.0
        part = (moved - r.get("type_text", 0.0)) * words / (R.GO_FIRST + words)
        total = sum(r.values())
        alive = total - r.get("shortcut", 0.0) - r.get("system_key", 0.0)
        k = total / alive if alive > 1e-9 else math.inf  # the dead-key rescale, at most
        self.ub = {}
        for x in set(r) | receivers | ({"select_text"} if part > 0 else set()):
            share = (r.get(x, 0.0) + (moved if x in receivers else 0.0)
                     + (part if x == "select_text" else 0.0))
            self.ub[x] = share * k if share > 0 else 0.0
        floor = max(0.05, R.ALT_SHARE * max(self.ub.values(), default=0.0))
        acts = {x for x, u in self.ub.items() if u > 0 and u >= floor}
        keys = self.per_action(a, acts)

        def wants(p: float) -> bool:
            return p > 0 and p >= eps

        sk, sc, done = (r.get(x, 0.0) for x in ("system_key", "shortcut", "done"))
        if sk > 0:
            keys.add("system_key")
        # The shortcut is left out only when its share is under eps of what the system_key
        # leaves (dead, it would rescale the others by at most 1/(1 - eps), next to a dead
        # system_key too) and its rescale can't lift "done" to DONE_FIRST, under which rank()
        # leaves "done" out of a first step.
        if sc > 0 and (sc >= eps * min(1.0, total - sk)
                       or self.kind != "later" and done < R.DONE_FIRST <= done * k):
            keys.add("shortcut")
        if self.moving and wants(r.get("menu_command", 0.0)):
            keys |= set(self.menus)
        # away() keeps the switch way only for an app open behind: the app is asked when the
        # way's share is eps or more, and when without the way the others fall under GO_FIRST
        # (then the app decides whether away() returns ways at all, and so whether every
        # acting share moves: next to a dead shortcut, whether "done" reaches DONE_FIRST)
        switch = hi.get("switch_app_then_act", 0.0)
        if self.moving and (wants(switch) or switch > 0
                            and sum(hi.values()) - switch < R.GO_FIRST):
            keys.add("app")
        if "reply" in self.asked_set and R.top(a, "action")[0] in R.POINTER_ACTIONS:
            keys.add("target")  # leans_to compares it with the waiting step's
        self.fetched_actions = set(acts)
        return [q for q in self.details if q in keys or q in self.unknown]

    def per_action(self, a: Mapping, acts: set[str]) -> set[str]:
        """The detail keys of these actions, the chain's keys when run() can chain a second
        step from these answers, and the target a risky nudge stores."""
        R, keys = self.rules, set()
        for x in acts:
            names = DETAILS.get(x)
            if names is None:
                self.unknown_actions.add(x)
                keys |= self.detail_set
            else:
                keys |= self._expand(names)
        way, p = R.top(a, "get_to")
        if (way in R.THEN_STEP and p >= R.GO_FIRST and decide.noul(a, "one_more") >= R.ONE_MORE
                and R.THEN_STEP[way] in acts):
            names = CHAIN.get(way)
            keys |= self.detail_set if names is None else self._expand(names)
        if "nudge_mouse" in acts and decide.noul(a, "risky") >= R.RISKY:
            keys.add("target")
        return keys

    def plan_d2(self, a: Mapping) -> list[str]:
        """D2 (after D1's answers): the details of actions not fetched whose share could
        still reach the floor of the best score D1's answers already guarantee, or that
        score itself while it is under the floor."""
        R, r = self.rules, shares(a, "action")

        def share_lb(x: str) -> float:
            if x in R.ACTING and self.moving:
                return 0.0  # its share may move away entirely
            if x == "done" and self.kind != "later" and r.get(x, 0.0) < R.DONE_FIRST:
                return 0.0  # rank may leave it out
            if x in ("shortcut", "system_key") and x in a and R.top(a, x, R.PICK_SURE)[0] is None:
                return 0.0  # a key no answer fits: action_probs gives it no share (dead)
            return r.get(x, 0.0)

        def s(x: str) -> float:
            if x == "menu_command":  # its support counts the asked menu_k
                return max((R.top(a, m)[1] for m in self.menus), default=0.0)
            try:
                return R.support(a, x, None)
            except Exception:  # a rule that wants the screen: no bound from it
                return 0.0

        best = max((share_lb(x) * s(x) for x in self.fetched_actions | {"done", "unclear"}
                    if x in r), default=0.0)
        floor = max(0.05, R.ALT_SHARE * best)
        # While that best score is under the floor (under 0.05), an action under the floor
        # could still be ranked first: as a "done" ranked first, which run() takes before
        # choose()'s floor, or as the label of a step run() stops ("not sure what to do",
        # kept in the step log and the memory). So everything that could beat it is fetched.
        cut = min(floor, best)
        more = {x for x, u in self.ub.items()
                if u > 0 and u >= cut and x not in self.fetched_actions}
        self.fetched_actions |= more
        keys = self.per_action(a, more) if more else set()
        return [q for q in self.details if q in keys and q not in self.sent]


# ---------------------------------------------------------------- answers, fetched as read

def _caller() -> tuple[str, int, str]:
    """The nearest frame outside this module and decide: (file, line, function)."""
    skip = {os.path.basename(__file__), os.path.basename(decide.__file__)}
    f = sys._getframe(1)
    while f is not None and os.path.basename(f.f_code.co_filename) in skip:
        f = f.f_back
    if f is None:
        return "?", 0, "?"
    return os.path.basename(f.f_code.co_filename), f.f_lineno, f.f_code.co_name


class LocalAnswers(dict):
    """Brain's answers, fetched stage by stage as Brain reads them. get, [] and `in` fetch
    the stages a key needs first; items, keys, values, iteration, len and repr only show what
    was fetched (steplog's thread reads them), and so do {**a}, dict(a) and a | b. A key
    closed (never needed for this request) reads as absent. A copy (a.copy(), copy.copy,
    copy.deepcopy, pickle) runs every stage still to come and is a plain dict of all the
    answers: it shares nothing with these. bool(a) is true while a stage is still to come or
    an answer is in."""

    # test hook (L4): hook(key, rule, (file, line, function)) for each read of a closed key or
    # of one never asked, after the read is settled
    on_closed_read = None

    def __init__(self, plan: Plan, server: LocalServer):
        super().__init__()
        self._plan, self._server = plan, server
        self._pending = set(plan.order)  # asked, not fetched, not closed
        self._closed = {k: NEVER for k in plan.never}
        self._fetch = threading.RLock()  # one fetch at a time for these answers
        self._data = threading.Lock()    # held only to copy or update

    @property
    def plan(self) -> Plan:
        return self._plan

    def closed(self) -> dict[str, str]:
        with self._data:
            return dict(self._closed)

    def pending(self) -> set[str]:
        with self._data:
            return set(self._pending)

    # reads that may fetch (all of Brain's reads)

    def get(self, key, default=None):
        self._settle(key)
        self._seen(key)
        return dict.get(self, key, default)

    def __getitem__(self, key):
        self._settle(key)
        self._seen(key)
        return dict.__getitem__(self, key)

    def __contains__(self, key):
        self._settle(key)
        self._seen(key)
        return dict.__contains__(self, key)

    # reads that never fetch

    def snapshot(self) -> dict:
        with self._data:
            return dict(dict.items(self))

    def items(self):
        return self.snapshot().items()

    def keys(self):
        return self.snapshot().keys()

    def values(self):
        return self.snapshot().values()

    def __iter__(self):
        return iter(self.snapshot())

    def __len__(self) -> int:
        with self._data:
            return dict.__len__(self)

    def __bool__(self) -> bool:
        with self._data:
            return bool(self._pending) or dict.__len__(self) > 0

    def __repr__(self) -> str:
        return repr(self.snapshot())

    # copies: every answer, fetched now (a copy shares no state with these answers)

    def settled(self) -> dict:
        """Every stage still to come, run; then a plain dict of all the answers."""
        for key in self._plan.order:
            if key in self._pending:
                self._settle(key)
        return self.snapshot()

    def copy(self) -> dict:
        return self.settled()

    __copy__ = copy

    def __deepcopy__(self, memo) -> dict:
        return copy.deepcopy(self.settled(), memo)

    def __reduce_ex__(self, protocol):
        return dict, (self.settled(),)

    # fetching

    def _eager(self, strict: bool) -> None:
        with self._fetch:
            passes = self._plan.eager_stage(self._server.ratio)
            for p in passes:
                self._store(p, self._server.run_pass(p, strict))
            if passes:
                self._close(self._plan.after(passes[0].kind, self.snapshot()))

    def _settle(self, key) -> None:
        if key not in self._pending:
            return
        with self._fetch:
            while key in self._pending:
                passes, closes = self._plan.next_stage(key, self.snapshot(), self._server.ratio)
                for p in passes:  # lazy: never strict (raising here would quit the agent)
                    self._store(p, self._server.run_pass(p, False))
                after = self._plan.after(passes[0].kind, self.snapshot()) if passes else {}
                self._close({**closes, **after})

    def _store(self, p: Pass, got: dict) -> None:
        if "action" in p.keys and "risky" in self._plan.asked_set and not valid_noul(
                got.get("risky")):
            got = {k: v for k, v in got.items() if k != "action"}  # never without its risky
        with self._data:
            dict.update(self, got)
            self._pending.difference_update(p.keys)

    def _close(self, closes: Mapping[str, str]) -> None:
        with self._data:
            for k, rule in closes.items():
                if k in self._pending:
                    self._pending.discard(k)
                    self._closed[k] = rule

    def _seen(self, key) -> None:
        hook = self.__dict__.get("on_closed_read") or type(self).on_closed_read
        if hook is None:
            return
        rule = self._closed.get(key) or (NEVER if key in NEVER_SENT else None
                                         if key in self._plan.asked_set else NOT_ASKED)
        if rule:
            hook(key, rule, _caller())


# ---------------------------------------------------------------- the client

class _Shared:
    """The connection a LocalDM shows Brain: always open (the LocalServer has the real one),
    so warm_early counts its clients as warm and never needs to connect them."""
    sock = True

    def close(self) -> None:
        pass


SHARED = _Shared()


class LocalDM(decide.Jev):
    """A decide.Jev for llama-server on this Mac: ask() returns LocalAnswers, asked in
    passes through the LocalServer shared by every clone."""

    def __init__(self, base: decide.Jev, server: LocalServer, rules: Rules, settings: Settings,
                 strict: bool = False):
        self.__dict__.update(vars(base))  # not Jev.__init__: the environment is read once
        self.sees, self.parallel = False, False
        self.conn = SHARED
        self.last_ms, self.last_model = 0.0, base.model
        self.server, self.rules, self.settings, self.strict = server, rules, settings, strict

    def clone(self) -> LocalDM:
        """A client for another thread (the early request): strict in its eager stage."""
        twin = copy.copy(self)
        twin.strict, twin.last_ms, twin.last_model = True, 0.0, self.model
        return twin

    def connect(self) -> None:
        pass

    def _drop(self) -> None:  # the connection is the LocalServer's, shared with the clones
        pass

    close = _drop

    def _connection(self):
        raise AssertionError("LocalDM sends through its LocalServer")

    def _post(self, body: bytes):
        raise AssertionError("LocalDM sends through its LocalServer")

    def ask(self, state, questions: dict, images=None) -> LocalAnswers:
        """Brain's request, as LocalAnswers: its first stage asked now (last_ms), the rest
        as Brain reads it. No pictures, and no box questions, as Jev.ask without pictures:
        the plan never sends them (they read as absent, closed as never sent)."""
        plan = Plan(request_kind(questions), state, questions, self.rules, self.settings)
        answers = LocalAnswers(plan, self.server)
        t = time.time()
        answers._eager(self.strict or plan.kind == "pick")
        self.last_ms = (time.time() - t) * 1000
        return answers


def client(jev: decide.Jev, rules: Mapping[str, object], *, wait: bool = True) -> decide.Jev:
    """The client --local uses: `jev` itself with SKYDIVE_LOCAL_REQUESTS=one or a server that
    takes pictures (today's single request); else a LocalDM, once llama-server answers
    (`wait`); a LocalDM as it is. `rules`: agent.py's globals. DecisionError if a rule is
    missing or nothing answers at the decisions URL."""
    if isinstance(jev, LocalDM):  # already wrapped (a test harness that wraps twice)
        return jev
    settings = Settings.from_env()
    if settings.requests == "one" or jev.sees:
        return jev
    r = Rules(rules)
    import local_ollama  # llama-server as before, or Ollama when that is the server
    jev, server = local_ollama.server_for(jev, settings, r.HERE, wait=wait)
    return LocalDM(jev, server, r, server.settings)
