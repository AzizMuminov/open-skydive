"""Offline check of the decision requests on the wire: what the agent would send to the
decision model, byte for byte, for every test scenario, with no network, no key and no model.

    .venv/bin/python -B tests/check_requests.py record <tree> <out.jsonl> [--config default]
    .venv/bin/python -B tests/check_requests.py compare <a.jsonl> <b.jsonl>
    .venv/bin/python -B tests/check_requests.py sizes <out.jsonl> [--budget 8192] [--max-q 16]

record   runs the scenarios of run.CASES of a source tree (this repo, or a copy such as a
         `git archive` of an older commit) in a fresh subprocess (python -B, PYTHONHASHSEED=0,
         TZ=UTC, the tree and its tests/ first on sys.path), each through that tree's
         tests/run.py run_case: the real agent on the pretend Mac (FakeMac), one scenario at a
         time, in id order. The screens always come from this repo's tests/screens (untracked,
         so never in an archive). Text on screen is read by the tree's own
         mac_actions.read_text, afresh in every recording (nothing is cached between them).
         The key is the one the tree's run.py main passes, decide.api_key(decide.URL), with
         api_key itself replaced (the Keychain is never read): the dummy "test-key" for
         OpenRouter, else DECISIONS_KEY, which no --config sets (no key, as a user has).
         The pretend decision server sits under http.client: the tree's decide.Jev makes its
         own http.client connection (class, host, port, timeout, TLS context) and sends its
         own bytes; only connect() is replaced, giving the connection a pretend socket that
         keeps every byte sent, so nothing leaves the process. Kept for each connection: its
         class, host, port, timeout, proxy tunnel and TLS settings; for each request: the
         request line, every header in order (Authorization too: it can only hold the dummy
         key, and anything else there is replaced by a placeholder), the body's length and
         sha256, the decoded body with each picture as its length and sha256, the connection
         it went on, the thread that sent it, and when. Each is answered with HTTP/1.1 200
         and a deterministic oracle answer:
           O2 (default) answers each choice from the scenario's expected next step (the action,
              app, thing on screen, words, key, menu command... it expects, when the request
              offers that option; "none" for a thing on screen that no option names, with its
              box, and target_visible yes, where a picture is sent), else the first option;
              yes/no answers from a fixed table, except those the expected steps settle (see
              o2_plan);
           O1 answers the first option of every choice and the fixed table everywhere.
         Time is virtual and still: the tree's modules get a clock (time, sleep, monotonic,
         perf_counter, localtime...) that moves only when something sleeps, while the pretend
         server connects (LAT_CONNECT) or answers (LAT_BASE, plus LAT_PER_MB per MB sent; an
         answer later than the connection's timeout times out), and in the gaps the variants
         put between pauses. Every ms and second in transcripts and reports is exact, and kept.
         agent's threading.Thread runs its target at once, on the calling thread, under its
         own name and on a timeline of its own (its requests take their time there): the
         main thread waits for an early answer only as long as it would, so early requests
         and connections happen at fixed points, and the early answer is late as it would be.
         Real sockets, name lookups and other processes are refused (patched functions and an
         audit hook), and mac_actions' functions that would act on or read this Mac raise.
         --variants (default all; every line says its variant):
           main      every scenario as run.py runs it
           early     every scenario as voice_loop hears it: warm_early() when an utterance
                     starts, hear_early() EARLY_AHEAD s before each pause, the end of speech
                     END_AFTER s after the last pause (voice.py's EARLY_S, PAUSE_S, END_S)
           gap=S     the scenarios of two or more turns, S seconds before each later turn's
                     first pause, S in GAPS: either side of agent.FOLLOW_S (6 s) and of
                     agent.CONFIRM_S (20 s)
           early+gap=S  (with early and gap) the same, as the early variant hears it, S in
                     EARLY_GAPS: GAPS, and about either side of agent.EARLY_FRESH_S (10 s)
                     and EARLY_IDLE_S (300 s), after which the early clients connect again
           refine    the scenarios whose main run sent a look request, its target answered
                     "none" with a tiny box on the expected thing, so the agent asks again
                     with a zoomed crop (agent.Brain.refine)
           fault=F@n a scenario of one request and one of three or more, the server failing
                     from its send n on: a dropped connection (once, twice, four times),
                     Connection: close, 429, 500, 400, an answer that is not JSON, an answer
                     later than the connection's timeout; and in the early variant, the
                     early request of the first: one later than the timeout (the agent asks
                     again EARLY_MAX_S after the pause), a dropped connection, a 500
           level=x   every --level-every'th scenario, with every yes/no answer at x (a no at
                     1 - x) and every choice, score and box at confidence x, x in LEVELS: an
                     agent threshold that moves changes what these do
           probes    agent.main as a user starts it (PROBES: arguments and environment), each
                     in a process of its own (run.py and the scenarios not imported): the
                     server, model and key it picks and the Jev it makes, or how it refuses;
                     its Brain is replaced by one that sends a single probe request
         --config sets the decision server the way a user would:
           default     no DECISIONS_* variables: OpenRouter, typesafe/jev-1.14
           nopictures  DECISIONS_PICTURES=0
           customurl   DECISIONS_URL=https://decisions.example.test/v1/decisions
           local       DECISIONS_URL=http://127.0.0.1:8080/v1/systemone DECISIONS_MODEL=d1-2b
           gemini      DECISIONS_MODEL=google/gemini-decision-2: on OpenRouter, but not Jev
           gemini_nopics  the same, with DECISIONS_PICTURES=0
         --only runs only these scenario ids (or groups). --big gives every screen synthetic
         large sizes, in the recording process only (254 apps, a 233-command menu, 253 named
         things on screen, a long state): for `sizes`, not for comparing.
         Writes a first line of settings ("_meta": this script's sha256, the screens', Python's
         and macOS's versions, the tree's files' sha256), one JSON line per scenario run and
         one per probe.
compare  exits 0 when two recordings were made the same way (this same script, screens,
         Python, macOS, config, oracle, variants) and are the same in everything kept: every
         connection and request on the wire, the agent's Jev, the probes, and for every
         scenario run its actions (all their fields), sounds, verdict, reason, transcript,
         times, Jev calls and world. Else prints where each first differs and exits 1, as it
         does for a broken recording (a line twice, a second _meta, a line that isn't JSON).
sizes    per request of the main variant: questions, the most options of one question,
         characters of the state and of the questions, and tokens of the decoded JSON (GPT-2's
         tokenizer, built from the vocabulary file mlx_whisper ships, else characters / 3.34);
         and a llama-server-like split into sets of at most --max-q questions in request
         order, each set sent with the whole state again: tokens per set (state + its
         questions), sets over --budget, tokens per request in all. Medians, p90, max and
         counts over budget, by kind of request (listen, step, pick_words; look / scroll_spot /
         refine where pictures are sent).

Held-out scenarios: importing tests/run.py loads scenarios.HELD_OUT along with CASES. This
script never runs, counts, prints or logs them, and reads scenarios.py itself only up to its
HELD_OUT line, with awk, for its sha256: only run.CASES is run, and only their ids appear in
recordings and reports.

Nothing here acts on this Mac or reaches the network: FakeMac takes every action, no request
leaves the process, no sound plays, and the clipboard is never touched.
"""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
import dataclasses
import hashlib
import io
import json
import math
import os
import platform
import re
import statistics
import subprocess
import sys
import threading
import time
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

REAL_TIME = time  # the tree's modules get a Clock as their `time`; this script keeps this

FORMAT = 2  # of the recordings
HERE = os.path.dirname(os.path.abspath(__file__))  # this repo's tests/
ROOT = os.path.dirname(HERE)
SCREENS = os.path.join(HERE, "screens")
KEY = "test-key"  # a dummy: never a real key
CONFIGS = {
    "default": {},
    "nopictures": {"DECISIONS_PICTURES": "0"},
    "customurl": {"DECISIONS_URL": "https://decisions.example.test/v1/decisions"},
    "local": {"DECISIONS_URL": "http://127.0.0.1:8080/v1/systemone", "DECISIONS_MODEL": "d1-2b"},
    "gemini": {"DECISIONS_MODEL": "google/gemini-decision-2"},
    "gemini_nopics": {"DECISIONS_MODEL": "google/gemini-decision-2", "DECISIONS_PICTURES": "0"},
}
# what decide.Jev should make of each configuration (a mismatch is a warning; compare also
# sets the two recordings' Jevs side by side). listed: a picture goes only as a whole item of
# a state list (every model on OpenRouter but Jev); boxes: box questions are asked (Jev, with
# pictures). A tree from before these two has neither, so its recordings warn.
JEV_EXPECTED = {
    "default": {"https": True, "hostname": "openrouter.ai", "port": 443, "path": "/api/v1/decisions",
                "model": "typesafe/jev-1.14", "sees": True, "parallel": True, "key": KEY,
                "listed": False, "boxes": True},
    "nopictures": {"https": True, "hostname": "openrouter.ai", "sees": False, "parallel": True,
                   "key": KEY, "listed": False, "boxes": False},
    "customurl": {"https": True, "hostname": "decisions.example.test", "port": 443,
                  "path": "/v1/decisions", "sees": False, "parallel": False, "key": "",
                  "listed": False, "boxes": False},
    "local": {"https": False, "hostname": "127.0.0.1", "port": 8080, "path": "/v1/systemone",
              "model": "d1-2b", "sees": False, "parallel": False, "key": "", "listed": False,
              "boxes": False},
    "gemini": {"https": True, "hostname": "openrouter.ai", "model": "google/gemini-decision-2",
               "sees": True, "parallel": True, "key": KEY, "listed": True, "boxes": False},
    "gemini_nopics": {"https": True, "hostname": "openrouter.ai", "model": "google/gemini-decision-2",
                      "sees": False, "parallel": True, "key": KEY, "listed": True, "boxes": False},
}
# settings a recording must not inherit from the shell that starts it
CLEAN_PREFIXES = ("DECISIONS_", "JEV_", "SKYDIVE_", "OPENROUTER_")
CLEAN_NAMES = {"PYTHONPATH", "PYTHONSTARTUP", "PYTHONHASHSEED", "AGENT_LOG", "PAUSE_S", "EARLY_S",
               "TZ"}
TIKTOKEN_FILE = os.path.join(ROOT, ".venv", "lib", "python3.13", "site-packages", "mlx_whisper",
                             "assets", "gpt2.tiktoken")
GPT2_PAT = r"""'s|'t|'re|'ve|'m|'ll|'d| ?\p{L}+| ?\p{N}+| ?[^\s\p{L}\p{N}]+|\s+(?!\S)|\s+"""
# mac_actions' functions that act on this Mac or read it (apps, windows, pointer, sound, keys):
# the pretend Mac stands in for every one of them, so in a recording they only raise
MAC_LIVE = ("accessibility_ok", "screen_recording_ok", "_need_ax", "_run", "find_app_paths",
            "installed_apps", "exact_app", "frontmost_app", "front_pid", "running_apps",
            "focused_field", "windows_behind", "app_context", "open_app", "open_url",
            "open_folder", "screenshot", "_mouse", "click", "drag", "scroll", "move_mouse",
            "_real_pointer", "show_pointer", "pointer", "_nssound", "sound", "wait_sounds", "_key",
            "type_text", "press_keys", "system_key", "_wake", "ui_elements", "menu_items",
            "press_menu")

# the virtual clock and the pretend server's times
CLOCK_START = 1_765_000_000.0      # the clock's start: a fixed moment
MONOTONIC_START = 1000.0           # what monotonic() and perf_counter() say then
LAT_CONNECT = {"http": 0.004, "https": 0.12}  # seconds to connect (with TLS: the handshake)
LAT_BASE, LAT_PER_MB = 0.35, 0.5   # seconds to answer: this, plus this per MB sent
SLOW_S = 45.0                      # the slow fault's answer: later than a 30 s timeout
SPIN_READS = 1_000_000             # reads of a still clock before it creeps (1 ms a read)
EARLY_AHEAD, END_AFTER = 0.3, 0.7  # voice.py: PAUSE_S - EARLY_S, END_S - PAUSE_S
GAPS = (5.8371, 6.1629, 19.8371, 20.1629)  # either side of FOLLOW_S and of CONFIRM_S
LEVELS = tuple(round(0.12 + 0.05 * k, 2) for k in range(18))  # 0.12 ... 0.97
# early+gap: GAPS, and about either side of agent.EARLY_FRESH_S (10 s) and EARLY_IDLE_S (300 s),
# which count from when an early client connected or last answered (a little before the gap)
EARLY_GAPS = (5.8371, 6.1629, 9.3371, 10.1629, 19.8371, 20.1629, 59.8371, 299.3371, 300.1629)
VARIANTS = ("main", "early", "gap", "refine", "fault", "level", "probes")
FAMILIES = ("main", "early", "gap", "early+gap", "refine", "fault", "level", "probe")
FAULTS_ONE = ("reset", "reset2", "reset4", "close", "429", "500", "400", "badjson", "slow")
FAULTS_MORE = ("reset", "close", "500", "slow")
FAULTS_EARLY = ("slow", "reset", "500")  # the early request (early variant)
FAULT_BODIES = {"429": {"error": {"message": "Rate limit exceeded (check_requests fault)"}},
                "500": {"error": "Internal server error (check_requests fault)"},
                "400": {"error": {"message": "Bad request (check_requests fault)"}}}
REASONS = {200: "OK", 400: "Bad Request", 429: "Too Many Requests", 500: "Internal Server Error"}

# agent.main as a user starts it: (name, arguments, environment, the Keychain's key)
PROBES = (
    ("default", [], {}, KEY),
    ("nokey", [], {}, ""),
    ("model", ["--model", "typesafe/jev-2"], {}, KEY),
    ("url-openrouter-http", ["--url", "http://openrouter.ai/api/v1/decisions"], {}, KEY),
    ("url-custom", ["--url", "https://decisions.example.test:8443/v1/decisions", "--model",
                    "acme/d-7"], {"DECISIONS_KEY": KEY}, KEY),
    ("url-bad-scheme", ["--url", "ftp://decisions.example.test/v1/decisions"], {}, KEY),
    ("url-no-path", ["--url", "http://127.0.0.1:8080"], {}, KEY),
    ("env-custom", [], {"DECISIONS_URL": "https://decisions.example.test/v1/decisions"}, KEY),
    ("env-legacy", [], {"JEV_URL": "https://openrouter.ai/api/v1/decisions",
                        "JEV_MODEL": "typesafe/jev-1.13"}, KEY),
    ("env-pictures-off", [], {"DECISIONS_PICTURES": "0"}, KEY),
    ("no-sounds", ["--no-sounds"], {}, KEY),
    ("local", ["--local"], {}, KEY),
    ("local-model", ["--local", "--model", "qwen-local"], {}, KEY),
    ("local-env", ["--local"], {"DECISIONS_URL": "http://localhost:11434/v1/decisions",
                                "DECISIONS_MODEL": "d1:3b"}, KEY),
    ("local-legacy", ["--local"], {"JEV_URL": "http://[::1]:8080/v1/systemone",
                                   "JEV_MODEL": "d1-2b"}, KEY),
    ("local-env-remote", ["--local"],
     {"DECISIONS_URL": "https://decisions.example.test/v1/decisions"}, KEY),
    ("local-url-remote", ["--local", "--url", "https://decisions.example.test/v1/decisions"],
     {}, KEY),
    ("local-key", ["--local"], {"DECISIONS_KEY": KEY}, KEY),
    ("local-pictures-on", ["--local"], {"DECISIONS_PICTURES": "1"}, KEY),
)
PROBE_MARK = "@@check_requests probe@@ "
PROBE_STATE = {"what_the_user_said": "check_requests probe: which server, model and key"}
PROBE_QUESTIONS = {"check_requests_probe": {"type": "noul", "instructions": "Is this a probe?"},
                   "check_requests_where": {"type": "box", "instructions": "Anywhere in `screen`."}}
PROBE_PICTURE = base64.b64encode(b"check_requests: not a picture. " * 10).decode()


def sha(data) -> str:
    return hashlib.sha256(data if isinstance(data, bytes) else str(data).encode()).hexdigest()


def file_sha(path: str) -> str:
    with open(path, "rb") as f:
        return sha(f.read())


# ================================================================ record (the parent process)

def clean_env(config: str | None, extra: dict | None = None) -> dict:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(CLEAN_PREFIXES) and k not in CLEAN_NAMES}
    env.update(CONFIGS.get(config) or {})
    env.update(extra or {})
    env["PYTHONHASHSEED"] = "0"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["TZ"] = "UTC"
    return env


def scenarios_head_sha(tree: str) -> str | None:
    """sha256 of the tree's tests/scenarios.py up to its HELD_OUT line, read with awk (never
    past that line)."""
    path = os.path.join(tree, "tests", "scenarios.py")
    if not os.path.isfile(path):
        return None
    out = subprocess.run(["awk", "/^HELD_OUT/{exit} {print}", path], capture_output=True,
                         check=True).stdout
    return sha(out)


def parse_variants(text: str) -> list[str]:
    names = VARIANTS if text == "all" else [v.strip() for v in text.split(",") if v.strip()]
    bad = [v for v in names if v not in VARIANTS]
    if bad:
        raise SystemExit(f"--variants: no such variant {', '.join(bad)} (of {', '.join(VARIANTS)})")
    return ["main"] + [v for v in VARIANTS[1:] if v in names]


def run_probes(tree: str) -> list[tuple[dict, str]]:
    """agent.main of the tree, once per PROBES entry, each in a process of its own (its
    environment is read when decide is imported): (record, output for the log)."""
    def one(spec) -> tuple[dict, str]:
        name, argv, env, keychain = spec
        cmd = [sys.executable, "-B", os.path.abspath(__file__), "_probe", tree, name]
        try:
            p = subprocess.run(cmd, env=clean_env(None, env), cwd=tree, capture_output=True,
                               text=True, timeout=300)
        except subprocess.TimeoutExpired as e:
            return ({"probe": name, "argv": argv, "env": env, "ended": "no answer in 300 s"},
                    f"--- probe {name}: timed out\n{e.stdout or ''}{e.stderr or ''}")
        rec, rest = None, []
        for line in p.stdout.splitlines():
            if line.startswith(PROBE_MARK):
                rec = json.loads(line[len(PROBE_MARK):])
            else:
                rest.append(line)
        if rec is None:
            rec = {"probe": name, "argv": argv, "env": env,
                   "ended": f"no result (exit {p.returncode})"}
        return rec, f"--- probe {name}: exit {p.returncode}\n" + "".join(
            x + "\n" for x in rest) + p.stderr
    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(one, PROBES))


def cmd_record(args) -> int:
    tree, out = os.path.realpath(args.tree), os.path.abspath(args.out)
    if not os.path.isfile(os.path.join(tree, "tests", "run.py")):
        print(f"{tree} has no tests/run.py", file=sys.stderr)
        return 2
    variants = parse_variants(args.variants)
    cmd = [sys.executable, "-B", os.path.abspath(__file__), "_child", tree, out,
           "--config", args.config, "--oracle", args.oracle, "--variants", ",".join(variants),
           "--level-every", str(args.level_every),
           "--scenarios-sha", scenarios_head_sha(tree) or "none"]
    if args.big:
        cmd.append("--big")
    if args.only:
        cmd += ["--only", *args.only]
    log = out + ".log"
    t0 = time.time()
    with open(log, "w") as f:
        child = subprocess.Popen(cmd, env=clean_env(args.config), cwd=tree, stdout=f,
                                 stderr=subprocess.STDOUT)
        probes = run_probes(tree) if "probes" in variants else []
        code = child.wait()
    took = time.time() - t0
    with open(log, "a") as f:
        for _, text in probes:
            f.write(text)
    if code != 0:
        print(f"recording failed (exit {code}); the end of {log}:", file=sys.stderr)
        with open(log) as f:
            print("".join(f.readlines()[-30:]), file=sys.stderr)
        return code
    with open(out, "a") as f:
        for rec, _ in probes:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    meta, recs, problems = load(out)
    runs = [r for r in recs.values() if "id" in r]
    main = [r for r in runs if r.get("variant") == "main"]
    verdicts = Counter(r["verdict"] for r in main)
    kinds = Counter(q["kind"] for r in main for q in r["requests"])
    per_variant = Counter(variant_family(r.get("variant")) for r in runs)
    print(f"{out}: {len(main)} scenarios ({meta.get('config')}, oracle {meta.get('oracle')}"
          f"{', big' if meta.get('big') else ''}) in {took:.0f}s; main verdicts "
          + ", ".join(f"{k} {v}" for k, v in sorted(verdicts.items()))
          + f"; main requests {sum(kinds.values())}: "
          + ", ".join(f"{k} {v}" for k, v in sorted(kinds.items()))
          + "; runs by variant: " + ", ".join(f"{k} {v}" for k, v in per_variant.items())
          + f"; {sum(1 for r in recs.values() if 'probe' in r)} probes"
          + f"; {os.path.getsize(out) / 1e6:.1f} MB")
    for w in (meta.get("warnings") or []) + problems:
        print("  warning:", w)
    return 1 if problems else 0


# ================================================================ the recording processes

@dataclasses.dataclass
class Variant:
    name: str = "main"
    early: bool = False         # hear_early before each pause, warm_early as speech starts
    gap: float | None = None    # seconds before each later turn's first pause
    level: float | None = None  # every answer at this level
    refine: bool = False        # look requests answered so that the agent refines
    faults: dict = dataclasses.field(default_factory=dict)  # send number: fault
    bodies: bool = True         # keep the decoded bodies (not in the level sweep: its size)


class Clock:
    """The time module of the tree's modules in a recording: still, unless something sleeps,
    the pretend server takes its time, or a variant puts a gap between pauses. An agent thread
    (SyncThread) runs on a timeline of its own, from the moment it starts: its time passes
    there, not on the main thread, which waits for its result only as long as it would
    (TimedFuture). A loop that waits for the clock to move (SPIN_READS reads without a move)
    makes it creep, 1 ms a read."""

    def __init__(self, start: float = CLOCK_START):
        self._t = start
        self._lock = threading.Lock()
        self._still = 0     # reads since it last moved
        self.spun = 0       # reads that moved it
        self.off_main = 0   # sleeps on other real threads (thread pools): not taken (they race)

    def now(self) -> float:
        side = getattr(LOGICAL, "side", None)
        return self._t if side is None else side

    def _move(self, seconds: float) -> None:
        side = getattr(LOGICAL, "side", None)
        if side is None:
            self._t += seconds
        else:
            LOGICAL.side = side + seconds

    def _read(self) -> float:
        with self._lock:
            self._still += 1
            if self._still > SPIN_READS:
                self._move(0.001)
                self.spun += 1
            return self.now()

    def advance(self, seconds: float) -> None:
        if (getattr(LOGICAL, "side", None) is None
                and threading.current_thread() is not threading.main_thread()):
            with self._lock:
                self.off_main += 1
            return
        with self._lock:
            self._move(max(0.0, float(seconds)))
            self._still = 0

    def offset(self) -> float:
        return round(self.now() - CLOCK_START, 6)

    def time(self) -> float:
        return self._read()

    def time_ns(self) -> int:
        return int(round(self._read() * 1e9))

    def monotonic(self) -> float:
        return self._read() - CLOCK_START + MONOTONIC_START

    def monotonic_ns(self) -> int:
        return int(round(self.monotonic() * 1e9))

    perf_counter, perf_counter_ns = monotonic, monotonic_ns

    def sleep(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("sleep length must be non-negative")
        self.advance(seconds)

    def localtime(self, secs=None):
        return REAL_TIME.localtime(self._t if secs is None else secs)

    def gmtime(self, secs=None):
        return REAL_TIME.gmtime(self._t if secs is None else secs)

    def ctime(self, secs=None) -> str:
        return REAL_TIME.ctime(self._t if secs is None else secs)

    def asctime(self, t=None) -> str:
        return REAL_TIME.asctime(REAL_TIME.localtime(self._t) if t is None else t)

    def strftime(self, fmt: str, t=None) -> str:
        return REAL_TIME.strftime(fmt, REAL_TIME.localtime(self._t) if t is None else t)

    def __getattr__(self, name):
        return getattr(REAL_TIME, name)


class Recorder:
    """What one scenario run (or probe) leaves on the wire, and its clock."""

    def __init__(self):
        self.reset(Variant())

    def reset(self, variant: Variant) -> None:
        self.variant = variant
        self.clock = Clock()
        self.connections: list = []
        self.requests: list = []
        self.sends = 0
        self.threads: list = []         # agent threads started (names), in order
        self.thread_errors: list = []   # exceptions that ended one
        self.blocked: list = []         # what the guard refused
        self.api_key_calls: list = []   # urls decide.api_key was asked about
        self.heard_turn = None          # the turn of the last hear()
        self.utterance = True           # the next pause starts an utterance (voice "start")


REC = Recorder()
LOGICAL = threading.local()  # the agent thread running on this one (SyncThread), by name
CLOCKED: list = []           # the tree's modules that use the time module
RUN = AGENT = DECIDE = MAC = None  # the tree's modules, once imported
ORACLE = "O2"
TREE = ""

# what the guard refuses (sys.addaudithook): connections, name lookups, other processes
BLOCKED = {"socket.connect", "socket.sendto", "socket.sendmsg", "socket.bind",
           "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr",
           "socket.getnameinfo", "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn",
           "os.spawn", "os.fork", "os.forkpty", "os.kill", "os.killpg", "pty.spawn",
           "webbrowser.open", "urllib.Request", "http.client.connect", "ftplib.connect",
           "smtplib.connect", "poplib.connect", "imaplib.open", "nntplib.connect",
           "telnetlib.Telnet.open"}


def protect() -> None:
    """No connection, name lookup or other process from here on (this process only): an
    audit hook, which nothing can take out, and the Python functions themselves."""
    def hook(event, args):
        if event in BLOCKED:
            REC.blocked.append(event)
            raise RuntimeError(f"check_requests: {event} is blocked in a recording")
    sys.addaudithook(hook)
    import socket

    def refuse(*a, **k):
        raise RuntimeError("check_requests: the network is blocked in a recording")

    def no_process(*a, **k):
        raise RuntimeError("check_requests: no other process may start in a recording")
    for name in ("create_connection", "getaddrinfo", "gethostbyname", "gethostbyname_ex",
                 "gethostbyaddr", "getnameinfo"):
        setattr(socket, name, refuse)
    socket.socket.connect = socket.socket.connect_ex = socket.socket.sendto = refuse
    subprocess.Popen.__init__ = no_process
    for name in ("system", "fork", "forkpty", "posix_spawn", "posix_spawnp", "execv", "execve",
                 "kill", "killpg"):
        if hasattr(os, name):
            setattr(os, name, no_process)


def block_mac(mac) -> list:
    """mac_actions' live functions raise instead (FakeMac has its own of each)."""
    done = []
    for name in MAC_LIVE:
        if callable(getattr(mac, name, None)):
            def live(*a, _name=name, **k):
                raise RuntimeError(f"check_requests: mac_actions.{_name} would act on or read "
                                   "this Mac")
            setattr(mac, name, live)
            done.append(name)
    return done


def import_tree(tree: str, with_run: bool) -> None:
    """The tree's modules, from the tree (run.py imports agent, decide, mac_actions and the
    scenarios); CLOCKED gets those of them that use the time module."""
    global RUN, AGENT, DECIDE, MAC, TREE
    tests = os.path.join(tree, "tests")
    mine = {os.path.realpath(HERE), os.path.realpath(ROOT), tree, tests}
    sys.path[:] = [tree, tests] + [x for x in sys.path if os.path.realpath(x or ".") not in mine]
    if with_run:
        import run
        RUN = run
    import agent
    import decide
    import mac_actions
    for m in [m for m in (RUN, agent, decide, mac_actions) if m is not None]:
        if not os.path.realpath(m.__file__).startswith(tree + os.sep):
            raise SystemExit(f"{m.__name__} came from {m.__file__}, not from {tree}")
    AGENT, DECIDE, MAC, TREE = agent, decide, mac_actions, tree
    me = os.path.realpath(os.path.abspath(__file__))
    CLOCKED[:] = [m for m in list(sys.modules.values())
                  if m is not sys.modules.get(__name__)
                  and os.path.realpath(getattr(m, "__file__", None) or "/") != me
                  and os.path.realpath(getattr(m, "__file__", None) or "/").startswith(tree + os.sep)
                  and getattr(m, "time", None) is REAL_TIME]


def set_clocks(clock: Clock) -> None:
    for m in CLOCKED:
        m.time = clock


def thread_name() -> str:
    name = getattr(LOGICAL, "name", None) or threading.current_thread().name
    return re.sub(r"^ThreadPoolExecutor-\d+_", "ThreadPoolExecutor-#_", name)


class SyncThread:
    """agent's threading.Thread in a recording: start() runs the target at once, on this
    thread, under the thread's name (what its requests record); an exception that ends it is
    kept, and goes no further, as with a thread."""

    def __init__(self, group=None, target=None, name=None, args=(), kwargs=None, *,
                 daemon=None):
        self._target, self._args, self._kwargs = target, tuple(args), dict(kwargs or {})
        self.name, self.daemon, self._started = name or "Thread", daemon, False

    def start(self) -> None:
        if self._started:
            raise RuntimeError("threads can only be started once")
        self._started = True
        REC.threads.append(f"{self.name} at {REC.clock.offset()}")
        before = getattr(LOGICAL, "name", None), getattr(LOGICAL, "side", None)
        LOGICAL.name, LOGICAL.side = self.name, REC.clock.now()  # its own timeline, from now
        try:
            self.run()
        except BaseException as e:
            REC.thread_errors.append(f"{self.name}: {type(e).__name__}: {e}")
        finally:
            LOGICAL.name, LOGICAL.side = before

    def run(self) -> None:
        if self._target is not None:
            self._target(*self._args, **self._kwargs)

    def join(self, timeout=None) -> None:
        return None

    def is_alive(self) -> bool:
        return False


class TimedFuture(concurrent.futures.Future):
    """agent's Future: when its result came, on the timeline of the thread that set it; who
    waits for it waits until then on the clock, or times out as Future.result does (and it is
    not done() until then)."""
    ready_at = None

    def set_result(self, result) -> None:
        self.ready_at = REC.clock.now()
        super().set_result(result)

    def set_exception(self, exception) -> None:
        self.ready_at = REC.clock.now()
        super().set_exception(exception)

    def _late(self) -> float:
        return 0.0 if self.ready_at is None else self.ready_at - REC.clock.now()

    def _wait(self, timeout) -> None:
        late = self._late()
        if late <= 0:
            return
        if timeout is not None and late > timeout:
            REC.clock.advance(timeout)
            raise concurrent.futures.TimeoutError()
        REC.clock.advance(late)

    def done(self) -> bool:
        return super().done() and self._late() <= 0

    def result(self, timeout=None):
        self._wait(timeout)
        return super().result(timeout)

    def exception(self, timeout=None):
        self._wait(timeout)
        return super().exception(timeout)


class ThreadingShim:
    """The threading module, for agent: Thread is SyncThread; the rest is threading's own."""
    Thread = SyncThread

    def __getattr__(self, name):
        return getattr(threading, name)


class Current(threading.local):
    """The scenario running in this thread: its FakeMac, the case, the turn, and the last few
    sets of names of things on screen the agent made (agent.targets)."""

    def __init__(self):
        self.fake = self.case = None
        self.turn = -1
        self.recent: list = []


CUR = Current()


# ---------------------------------------------------------------- the pretend server

def fake_api_key(keychain: str):
    """decide.api_key, never reading the Keychain: `keychain` (the dummy key, or "" for none
    stored) for OpenRouter, else DECISIONS_KEY as decide reads it."""
    def api_key(url: str | None = None) -> str:
        url = DECIDE.URL if url is None else url
        REC.api_key_calls.append(url)
        if DECIDE.on_openrouter(url):
            return keychain
        return os.environ.get("DECISIONS_KEY", "").strip()
    return api_key


def tls_of(conn) -> dict | None:
    import http.client
    if not isinstance(conn, http.client.HTTPSConnection):
        return None
    ctx = getattr(conn, "_context", None)
    if ctx is None:
        return {"context": None}
    return {"context": f"{type(ctx).__module__}.{type(ctx).__name__}",
            "protocol": str(getattr(ctx, "protocol", None)),
            "verify_mode": str(getattr(ctx, "verify_mode", None)),
            "check_hostname": getattr(ctx, "check_hostname", None),
            "minimum_version": str(getattr(ctx, "minimum_version", None)),
            "maximum_version": str(getattr(ctx, "maximum_version", None)),
            "post_handshake_auth": getattr(ctx, "post_handshake_auth", None)}


def fake_connect(self) -> None:
    """http.client's HTTPConnection.connect and HTTPSConnection.connect, in a recording: keeps
    the connection's settings, takes the time to connect, and gives it a FakeSock."""
    import socket
    timeout = "default" if self.timeout is socket._GLOBAL_DEFAULT_TIMEOUT else self.timeout
    tls = tls_of(self)
    tunnel = getattr(self, "_tunnel_host", None)
    info = {"n": len(REC.connections), "class": f"{type(self).__module__}.{type(self).__qualname__}",
            "host": self.host, "port": self.port, "timeout": timeout,
            "source_address": list(self.source_address) if self.source_address else None,
            "tunnel": [tunnel, getattr(self, "_tunnel_port", None)] if tunnel else None,
            "tls": tls, "thread": thread_name(), "t": REC.clock.offset()}
    REC.connections.append(info)
    REC.clock.advance(LAT_CONNECT["https" if tls else "http"])
    self.sock = FakeSock(info["n"], None if timeout == "default" else timeout)


class FakeSock:
    """The socket of a pretend connection: keeps what is sent; reading the answer serves it."""

    def __init__(self, n: int, timeout):
        self.n, self.timeout, self.served = n, timeout, 0
        self._out = bytearray()
        self.closed = False

    def sendall(self, data) -> None:
        if self.closed:
            raise OSError(9, "Bad file descriptor")
        self._out += bytes(data)

    def send(self, data) -> int:
        self.sendall(data)
        return len(data)

    def makefile(self, mode: str = "rb", *a, **k):
        raw, self._out = bytes(self._out), bytearray()
        answer = serve(self, raw) if raw else b""
        return io.BytesIO(answer) if isinstance(answer, bytes) else answer

    def close(self) -> None:
        self.closed = True

    def settimeout(self, t) -> None:
        self.timeout = t

    def gettimeout(self):
        return self.timeout

    def setsockopt(self, *a) -> None:
        pass

    def shutdown(self, how) -> None:
        pass

    def fileno(self) -> int:
        return -1


class TimedOut(io.RawIOBase):
    """An answer that doesn't come in time: reading it times out, as a socket does."""

    def readable(self) -> bool:
        return True

    def readinto(self, b) -> int:
        raise TimeoutError("timed out")


def dechunk(data: bytes) -> bytes:
    out, rest = bytearray(), data
    while rest:
        size, _, rest = rest.partition(b"\r\n")
        n = int(size.split(b";")[0].strip() or b"0", 16)
        if n == 0:
            break
        out += rest[:n]
        rest = rest[n + 2:]
    return bytes(out)


def http_response(status: int, payload: bytes, close: bool = False) -> bytes:
    head = (f"HTTP/1.1 {status} {REASONS.get(status, 'Status')}\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(payload)}\r\n"
            + ("Connection: close\r\n" if close else "") + "\r\n")
    return head.encode("latin-1") + payload


def on_openrouter_host(headers: list) -> bool:
    host = next((v for k, v in headers if k.lower() == "host"), "")
    host = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    return host == "openrouter.ai" or host.endswith(".openrouter.ai")


def kind_of(body: dict) -> str:
    q = body.get("questions") or {}
    pics = set(body.get("assets") or {})
    if "check_requests_probe" in q:
        return "probe"
    if "finished" in q:
        return "listen"
    if "select_start" in q:
        return "pick_words"
    if "scroll_at" in q:
        return "scroll_spot"
    if "zoom" in pics or (pics and "action" not in q and "target" in q):
        return "refine"
    if "action" in q:
        return "look" if pics else "step"
    return "other"


def describe(data, keep_body: bool) -> dict:
    """A request's decoded body: its kind, questions, pictures (length and sha256 of each),
    and the body with each picture as those."""
    if not isinstance(data, dict):
        return {"kind": "not json" if data is None else "other", "questions": 0, "assets": {},
                "body": data if keep_body else None}
    shown, pics = data, {}
    if isinstance(data.get("assets"), dict):
        shown = dict(data)
        shown["assets"] = {}
        for name, a in data["assets"].items():
            a = a if isinstance(a, dict) else {}
            b64 = a.get("data_base64") or ""
            pics[name] = {"len": len(b64), "sha256": sha(b64)}
            shown["assets"][name] = {**{k: v for k, v in a.items() if k != "data_base64"},
                                     "data_base64": dict(pics[name])}
    return {"kind": kind_of(data), "questions": len(data.get("questions") or {}),
            "assets": pics, "body": shown if keep_body else None}


def oracle(data: dict) -> tuple[dict, str | None, str]:
    v = REC.variant
    try:
        answers, hint = oracle_answers(data, ORACLE, v.level, v.refine)
        return answers, hint, ORACLE
    except Exception as e:  # the oracle's own mistake: the plain answers, and say so
        answers, _ = oracle_answers(data, "O1", v.level)
        print(f"  oracle failed on {CUR.case.id if CUR.case else '?'}: {type(e).__name__}: {e}",
              file=sys.stderr)
        return answers, None, f"O1 (O2 failed: {type(e).__name__}: {e})"


def serve(sock: FakeSock, raw: bytes) -> bytes:
    """The pretend server: keeps the request, takes its time, and answers (or fails, as the
    variant's faults say)."""
    head, _, body = raw.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    headers = []
    for h in lines[1:]:
        k, _, v = h.partition(":")
        headers.append([k, v.strip()])
    if any(k.lower() == "transfer-encoding" and "chunked" in v.lower() for k, v in headers):
        body = dechunk(body)
    shown = [[k, v if k.lower() != "authorization" or not v or KEY in v
              else f"<not the dummy key: {len(v)} characters>"] for k, v in headers]
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    v = REC.variant
    send, REC.sends = REC.sends, REC.sends + 1
    fault = v.faults.get(send)
    r = {"i": len(REC.requests), "send": send, "conn": sock.n, "on_conn": sock.served,
         "thread": thread_name(), "t": REC.clock.offset(), "line": lines[0], "headers": shown,
         "len": len(body), "sha256": sha(body), **describe(data, v.bodies), "fault": fault,
         "status": None, "oracle": None, "hint": None, "answer_sha256": None}
    REC.requests.append(r)
    sock.served += 1
    took = SLOW_S if fault == "slow" else LAT_BASE + LAT_PER_MB * len(raw) / 1e6
    if isinstance(sock.timeout, (int, float)) and took > sock.timeout:
        REC.clock.advance(sock.timeout)
        r["status"] = "timed out"
        return io.BufferedReader(TimedOut())
    REC.clock.advance(took)
    if fault == "reset":
        r["status"] = "reset"
        return b""  # http.client: RemoteDisconnected
    if fault in FAULT_BODIES:
        status, payload = int(fault), json.dumps(FAULT_BODIES[fault]).encode()
    elif fault == "badjson":
        status, payload = 200, b"<html><body>502 Bad Gateway</body></html>"
    elif isinstance(data, dict):
        answers, r["hint"], r["oracle"] = oracle(data)
        reply = {"answers": answers}
        if not on_openrouter_host(headers):
            reply["usage"] = {"input_tokens": 0, "output_tokens": 0}
        status, payload = 200, json.dumps(reply).encode()
    else:
        status, payload = 400, json.dumps({"error": {"message": "not JSON"}}).encode()
    r["status"], r["answer_sha256"] = status, sha(payload)
    return http_response(status, payload, close=fault == "close")


def install_transport(decide, keychain: str) -> None:
    import http.client
    http.client.HTTPConnection.connect = fake_connect
    http.client.HTTPSConnection.connect = fake_connect
    decide.api_key = fake_api_key(keychain)


JEV_FIRST = ("url", "model", "https", "host", "hostname", "port", "path", "key", "sees",
             "parallel")


def jev_attrs(jev) -> dict:
    """A decide.Jev's settings (its connection and the calls run.py keeps left out), the
    server, model and key first."""
    out = {}
    attrs = vars(jev)
    for k in [k for k in JEV_FIRST if k in attrs] + sorted(k for k in attrs if k not in JEV_FIRST):
        v = attrs[k]
        if k in ("conn", "calls"):
            continue
        if k == "key" and v not in ("", KEY):
            v = f"<not the dummy key: {len(str(v))} characters>"
        out[k] = v
    return json.loads(json.dumps(out, default=str))


# ---------------------------------------------------------------- the oracle

SURE = 0.9  # the chosen option's probability (and confidence); the rest share what is left
YES_P, NO_P = 0.95, 0.05  # a yes/no answer the expected steps settle
NOUL_TABLE = {"finished": 0.95, "has_command": 0.95, "risky": 0.02, "continues_last": 0.02,
              "command_done": 0.95, "last_step": 0.95}
NOUL_PREFIX = {"split_": 0.02, "corrects_": 0.02}
NOUL_OTHER = 0.1
CENTER = (0.45, 0.45, 0.55, 0.55)  # a box answer with nothing better to go on
ZOOM_CENTER = (0.4, 0.4, 0.6, 0.6)  # in a zoomed crop: its middle, where the thing is
TINY = 0.002  # refine variant: half the side of the box put on the expected thing
YES = re.compile(r"^\W*(yes|yeah|yep|yup|sure|ok|okay|do it|go ahead|send it|confirm)\b", re.I)
ACTION_OF = {"app": "open_app", "front": "open_app", "folder": "open_folder",
             "url": "go_to_website", "search": "web_search", "click": "click",
             "double": "double_click", "right": "right_click", "drag": "drag", "move": "move_mouse",
             "nudge": "nudge_mouse", "type": "type_text", "menu": "menu_command",
             "sys": "system_key", "scroll": "scroll", "select": "select_text",
             "seltext": "select_text"}


def fixed_noul(name: str) -> float:
    if name in NOUL_TABLE:
        return NOUL_TABLE[name]
    return next((v for p, v in NOUL_PREFIX.items() if name.startswith(p)), NOUL_OTHER)


def at_level(p: float, level: float | None) -> float:
    """A yes/no answer at the level sweep's level: a yes at it, a no at 1 - it."""
    return p if level is None else (level if p >= 0.5 else round(1.0 - level, 6))


def choice_answer(options: list, pick, level: float | None = None) -> dict:
    if not options:
        return {"type": "choice", "choice": None, "confidence": 0.0, "probabilities": {}}
    if pick not in options:
        pick = options[0]
    sure = SURE if level is None else level
    if len(options) == 1:
        p = 1.0 if level is None else level
        return {"type": "choice", "choice": pick, "confidence": p, "probabilities": {pick: p}}
    others = [o for o in options if o != pick]
    if level is None or len(others) == 1:
        share = {o: (1.0 - sure) / len(others) for o in others}
    else:  # a runner-up, for the agent's rules about the second best
        share = {o: (1.0 - sure) * 0.4 / (len(others) - 1) for o in others[1:]}
        share[others[0]] = (1.0 - sure) * 0.6
    return {"type": "choice", "choice": pick, "confidence": sure,
            "probabilities": {o: sure if o == pick else share[o] for o in options}}


def score_answer(levels: list, level: int, at: float | None = None) -> dict:
    n = max(1, len(levels))
    level = min(max(0, level), n - 1)
    if n == 1:
        return {"type": "score", "score": 0, "probabilities": {"0": 1.0}}
    sure = SURE if at is None else at
    rest = (1.0 - sure) / (n - 1)
    return {"type": "score", "score": level,
            "probabilities": {str(k): sure if k == level else rest for k in range(n)}}


def box_answer(b, level: float | None = None) -> dict:
    return {"type": "box", "box": {"left": round(b[0], 4), "top": round(b[1], 4),
                                   "right": round(b[2], 4), "bottom": round(b[3], 4)},
            "confidence": SURE if level is None else level}


class Plan:
    """What the oracle takes from one expected step: an option for some choices, some yes/no
    answers, the box of the thing it acts on, a level for a score."""

    def __init__(self, step=None, left: int = 0):
        self.step, self.left = step, left
        self.choices: dict = {}
        self.nouls: dict = {}
        self.box = None
        self.level = 0
        self.ok = True      # the request offers what the step needs
        self.exact = True   # ... by name (not only by a box, with the target none)


def oracle_answers(body: dict, mode: str, level: float | None = None,
                   refine: bool = False) -> tuple[dict, str | None]:
    """The answers to every question of a request, and the expected step they came from.
    `level`: the level sweep's; `refine`: a look request's target is answered none, with a
    tiny box on the expected thing (and target_visible yes), so that the agent refines it."""
    qs = body.get("questions") or {}
    pics = body.get("assets") or {}
    plan = o2_plan(body) if mode == "O2" else Plan()
    out = {}
    for name, q in qs.items():
        t = (q or {}).get("type")
        crit = (q or {}).get("criteria")
        opts = list(crit) if isinstance(crit, (dict, list)) else []
        if t == "noul":
            out[name] = {"type": "noul",
                         "noul": at_level(plan.nouls.get(name, fixed_noul(name)), level)}
        elif t == "choice":
            out[name] = choice_answer(opts, plan.choices.get(name), level)
        elif t == "score":
            out[name] = score_answer(opts, plan.level, level)
        elif t == "box" and pics:  # boxes only where a picture is sent
            zoomed = "zoom" in pics or (pics and "action" not in qs and name == "target")
            out[name] = box_answer(ZOOM_CENTER if zoomed else (plan.box or CENTER), level)
    if refine and pics and plan.box and "target_box" in qs and "none" in options(qs, "target"):
        cx, cy = (plan.box[0] + plan.box[2]) / 2, (plan.box[1] + plan.box[3]) / 2
        out["target"] = choice_answer(options(qs, "target"), "none", level)
        out["target_box"] = box_answer((cx - TINY, cy - TINY, cx + TINY, cy + TINY), level)
        if "target_visible" in qs:
            out["target_visible"] = {"type": "noul", "noul": at_level(YES_P, level)}
    return out, (repr(plan.step) if plan.step is not None else None)


def first(seq, ok):
    return next((x for x in seq if ok(x)), None)


def options(qs: dict, name: str) -> list:
    crit = (qs.get(name) or {}).get("criteria")
    return list(crit) if isinstance(crit, (dict, list)) else []


def turn_of(case, turn: int):
    return case.turns[turn] if case is not None and 0 <= turn < len(case.turns) else None


def expected_steps() -> tuple[list, bool]:
    """The ways the scenario accepts on from here: [(its steps, index of the next one)], and
    whether they are the next turn's (in a turn that must wait for a yes whose own steps are
    done: the step that waits for it)."""
    fake, case, turn = CUR.fake, CUR.case, CUR.turn
    exp = getattr(fake, "expect", None) if fake is not None else None
    out = []
    if exp is not None:
        out = [([s for s, _ in c], exp.n) for c in exp.cands if len(c) > exp.n]
    t = turn_of(case, turn)
    if not out and t is not None and t[2] is True and turn_of(case, turn + 1) is not None:
        return [([s for s, _ in c], 0) for c in RUN.expand(case.turns[turn + 1][1]) if c], True
    return out, False


def targets_for(opts: list) -> dict:
    """The agent's names of things on screen (agent.targets) these options come from."""
    best, n = {}, 0
    for d in reversed(CUR.recent):
        k = sum(1 for o in opts if o in d)
        if k > n:
            best, n = d, k
    return best


def thing_box(target):
    if CUR.fake is None or target is None:
        return None
    try:
        b = CUR.fake.box(target)
    except (Exception, RUN.ScenarioError):
        return None
    if not b or tuple(b) == tuple(RUN.NOWHERE):
        return None
    return tuple(b)


def _area(b) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def box_option(B, opts: list):
    """The option (a thing on screen, by its name in agent.targets) that is the box B: the most
    overlap, else one whose middle is in B or that holds B's middle."""
    if B is None:
        return None
    T = targets_for(opts)
    bx, by = (B[0] + B[2]) / 2, (B[1] + B[3]) / 2
    best, best_key = None, None
    for o in opts:
        t = T.get(o)
        if t is None:
            continue
        b = t.box
        inter = (max(0.0, min(b[2], B[2]) - max(b[0], B[0]))
                 * max(0.0, min(b[3], B[3]) - max(b[1], B[1])))
        union = _area(b) + _area(B) - inter
        iou = inter / union if union > 0 else 0.0
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        mid_in = B[0] <= cx <= B[2] and B[1] <= cy <= B[3]
        holds = b[0] <= bx <= b[2] and b[1] <= by <= b[3]
        if iou < 0.1 and not mid_in and not holds:
            continue
        key = (round(iou, 6), mid_in, holds, -_area(b))
        if best_key is None or key > best_key:
            best, best_key = o, key
    return best


def _words(s) -> str:
    return " ".join(str(s).split())


def _plain(s) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", str(s).lower()).split())


def text_option(opts: list, step, kind: str):
    real = [o for o in opts if o != "none"]
    norm = RUN.norm_text
    if isinstance(step.a, tuple):  # words it must have
        return first(real, lambda o: all(w in norm(o) for w in step.a))
    s = str(step.a)
    hit = first(real, lambda o: o == s) or first(real, lambda o: norm(o) == norm(s))
    if hit or kind not in ("url", "type"):
        return hit
    if kind == "type":  # a sum, with or without =
        return first(real, lambda o: norm(o).rstrip("=") == norm(s).rstrip("="))
    site = s.lower()
    hit = first(real, lambda o: site in o.lower().replace(" dot ", ".").replace(" ", ""))
    if hit:
        return hit
    # a bare name for a .com address: 'youtube' for youtube.com (the agent adds .com)
    named = [o for o in real if len(o.replace(" ", "")) >= 3
             and site == o.lower().replace(" ", "") + ".com"]
    return max(named, key=len) if named else None


def menu_question(qs: dict, path: str):
    """(menu_k, option) holding this menu path, or (None, None)."""
    want = RUN.norm_menu(path)
    for name in qs:
        if name.startswith("menu_"):
            hit = first(options(qs, name), lambda o: o != "none" and RUN.norm_menu(o) == want)
            if hit:
                return name, hit
    return None, None


def menu_path_for_keys(keys: str):
    try:
        items = CUR.fake.menu_items() if CUR.fake is not None else []
    except Exception:
        items = []
    return next((i.path for i in items if i.keys and RUN.norm_keys(i.keys) == keys), None)


def line_option(opts: list, words: list, last: bool):
    """The line of text (by its name in agent.targets) holding the first (last) words."""
    T = targets_for(opts)
    lines = [o for o in opts if o in T and T[o].kind == "text" and T[o].line is not None]
    for n in (3, 2, 1):
        part = " ".join(words[-n:] if last else words[:n])
        hit = first(lines, lambda o: part in _words(T[o].line.text))
        if part and hit:
            return hit
    return None


def letters_span(word: str) -> tuple[int, int]:
    """Where a word's letters and digits begin and end (as agent.word_marks cuts words)."""
    at = [i for i, c in enumerate(word) if c.isalnum()]
    return (at[0], at[-1] + 1) if at else (0, len(word))


class _Row:
    """A line of text_on_screen, as agent.word_marks reads one."""

    def __init__(self, text: str):
        self.text = text
        self.words = [(w, 0.0, 0.0) for w in text.split()]


def pick_marks(body: dict, text: str) -> tuple:
    """pick_words: the select_start and select_end options that select exactly `text` in
    text_on_screen (the agent's own word_marks on the same lines), else by their words."""
    qs = body.get("questions") or {}
    so = [o for o in options(qs, "select_start") if o != "none"]
    eo = [o for o in options(qs, "select_end") if o != "none"]
    want = _words(text)
    try:
        rows = [_Row(t) for t in (body.get("state") or {}).get("text_on_screen") or []]
        starts, ends = AGENT.word_marks(rows)
        core = letters_span
    except Exception:
        starts, ends, rows = {}, {}, []
    pos = {v: k for k, v in starts.items() if k in set(so)}
    pend = {v: k for k, v in ends.items() if k in set(eo)}
    flat = [(ri, k, w) for ri, r in enumerate(rows) for k, (w, _, _) in enumerate(r.words)]
    for f, (ri, k, w) in enumerate(flat):
        for cut in dict.fromkeys([0, core(w)[0]]):
            s_label = pos.get((ri, k, cut))
            if s_label is None:
                continue
            parts: list = []
            for g in range(f, len(flat)):
                rj, kj, wj = flat[g]
                off = cut if g == f else 0
                for cut2 in dict.fromkeys([len(wj), core(wj)[1]]):
                    if cut2 > off and " ".join(parts + [wj[off:cut2]]) == want:
                        e_label = pend.get((rj, kj, cut2))
                        if e_label:
                            return s_label, e_label
                parts.append(wj[off:])
                if len(" ".join(parts)) > len(want):
                    break

    def by_words(opts: list, start: bool):
        for o in opts:
            L = re.sub(r" #\d+$", "", o)
            L = L.removesuffix("…") if start else L.removeprefix("…")
            if L and ((want.startswith(L) or L.startswith(want)) if start
                      else (want.endswith(L) or L.endswith(want))):
                return o
        return None
    return by_words(so, True), by_words(eo, False)


def named_or_none(p: Plan, B, opts: list):
    """The option naming the thing in box B; else none when no name fits (Jev's box gives the
    place, with the picture). None when B is None: not on this screen."""
    hit = box_option(B, opts)
    if hit is None and B is not None and "none" in opts:
        p.exact = False
        return "none"
    return hit


def plan_for(seq: list, n: int, body: dict) -> Plan:
    """The answers that take expected step seq[n] (seq: one way the scenario accepts)."""
    qs = body.get("questions") or {}
    step = seq[n]
    p = Plan(step, len(seq) - n)
    ch, k = p.choices, step.kind
    need = []  # (question, option or None): what this step can't do without, if asked
    if k in ACTION_OF:
        ch["action"] = ACTION_OF[k]
    if k in ("app", "front"):
        need.append(("app", first(options(qs, "app"),
                                  lambda o: RUN.norm_app(o) == RUN.norm_app(str(step.a)))))
    elif k == "folder":
        need.append(("folder", first(options(qs, "folder"), lambda o: o == step.a)))
    elif k in ("url", "search"):
        need.append(("text", text_option(options(qs, "text"), step, k)))
        b = options(qs, "browser")
        want = RUN.norm_app(RUN.browser_name(step.browser)) if step.browser else None
        ch["browser"] = (first(b, lambda o: want and RUN.norm_app(o) == want)
                         or ("default" if "default" in b else None))
    elif k == "type":
        txt = step.a if isinstance(step.a, str) else ""
        calc = (getattr(CUR.fake, "app", "") == "Calculator" and txt
                and AGENT.SUM.fullmatch(txt.replace(" ", "")))
        ch["action"] = "calculate" if calc else "type_text"
        need.append(("text", text_option(options(qs, "text"), step, k)))
    elif k == "keys":
        want = RUN.norm_keys(str(step.a))
        times = 1
        while (n + times < len(seq) and seq[n + times].kind == "keys"
               and RUN.norm_keys(str(seq[n + times].a)) == want):
            times += 1
        p.left -= times - 1  # pressed that many times in one step
        if times > 1:
            ch["times"] = str(min(times, 10))
        sc = options(qs, "shortcut")
        name = (first(sc, lambda o: o.startswith("keys ") and RUN.norm_keys(o[5:]) == want)
                or first(sc, lambda o: o in AGENT.SHORTCUTS
                         and RUN.norm_keys(AGENT.SHORTCUTS[o][0]) == want))
        path = None if name else menu_path_for_keys(want)
        if name or not path:
            ch["action"] = "shortcut"
            need.append(("shortcut", name))
        else:
            ch["action"] = "menu_command"
            q, opt = menu_question(qs, path)
            need.append((q or "menu_", opt))
    elif k == "menu":
        q, opt = menu_question(qs, str(step.a))
        need.append((q or "menu_", opt))
    elif k == "sys":
        need.append(("system_key", step.a if step.a in options(qs, "system_key") else None))
        ch["times"] = str(step.b) if isinstance(step.b, int) and step.b > 1 else "1"
    elif k == "scroll":
        ch["scroll_direction"] = step.a
        p.level = 1
        p.box = thing_box(step.b) if step.b else None
        ch["target"] = (named_or_none(p, p.box, options(qs, "target")) if step.b
                        else "none")  # no place said: Jev's scroll_at picks one
        if step.b:
            p.nouls["scroll_part"] = YES_P  # one part of the screen, named
    elif k == "nudge":
        ch["scroll_direction"] = step.a
    elif k in ("click", "double", "right", "move"):
        p.box = thing_box(step.a)
        need.append(("target", named_or_none(p, p.box, options(qs, "target"))))
    elif k == "drag":
        p.box = thing_box(step.a)
        need.append(("target", named_or_none(p, p.box, options(qs, "target"))))
        ch["drop_target"] = named_or_none(p, thing_box(step.b), options(qs, "drop_target"))
    elif k == "select":
        p.box = thing_box(step.a)
        ch["target"] = box_option(p.box, options(qs, "target"))
        need.append(("select_from", box_option(p.box, options(qs, "select_from"))))
        ch["select_to"] = box_option(thing_box(step.b or step.a), options(qs, "select_to"))
    elif k == "seltext":
        text = _words(step.a)
        ws = text.split()
        f = line_option(options(qs, "select_from"), ws, last=False)
        need.append(("select_from", f))
        ch["select_to"] = line_option(options(qs, "select_to"), ws, last=True)
        T = targets_for(options(qs, "select_from"))
        whole = f is not None and _words(T[f].line.text) == text
        p.nouls["select_part"] = NOUL_OTHER if whole else YES_P
        if "select_start" in qs:
            ch["select_start"], ch["select_end"] = pick_marks(body, text)
    else:  # caret, or a kind this oracle doesn't know: no hint
        p.ok = False
        return p
    for q, opt in need:
        asked = q in qs or (q == "menu_" and any(n_.startswith("menu_") for n_ in qs))
        if opt is not None:
            ch[q] = opt
        elif asked:
            p.ok = False
    if ch.get("action") == "menu_command":
        for name in qs:  # the other parts of a long menu: none
            if name.startswith("menu_") and name not in ch and "none" in options(qs, name):
                ch[name] = "none"
    ch.setdefault("scroll_direction", "none")
    if p.box is not None:  # the thing it acts on is on this screen
        p.nouls.setdefault("target_visible", YES_P)
    return p


def o2_plan(body: dict) -> Plan:
    """O2's answers: from the expected way whose next step the request can express (its
    options hold what the step needs), by name rather than only by a box, with the fewest
    steps left, the first listed of equals; and the yes/no answers the expected steps settle,
    the fixed table for the rest:
      finished       yes once the words heard are how the turn's words end (each pause before
                     is not finished)
      has_command    yes when the turn expects a step or must wait for a yes
      command_done   yes when the turn's steps are all done (and nothing waits), no before
      last_step      yes when one step is left (or none), no when more are
      risky          yes only for the step a turn must wait for a yes before (the next turn's
                     first step; anything, in a turn whose own steps are done that must wait)
      select_part    yes when the expected selection is some words of a line
      scroll_part    yes when the expected scroll names the part of the screen it scrolls
      target_visible yes when the thing the expected step acts on is on the screen
    and two choices: steps_needed (the steps left) and reply (yes to a yes, a new command
    when the turn expects steps of its own, else no)."""
    qs = body.get("questions") or {}
    state = body.get("state") if isinstance(body.get("state"), dict) else {}
    hints, from_next = expected_steps()
    plans = [plan_for(seq, n, body) for seq, n in hints]
    # the most direct way the request can express: by name over by a box, fewest steps left,
    # then as the scenario lists them
    plan = min(plans, key=lambda p: (not p.ok, not p.exact, p.left), default=Plan())
    exp = getattr(CUR.fake, "expect", None) if CUR.fake is not None else None
    t = turn_of(CUR.case, CUR.turn)
    blocked = t[2] if t is not None else False
    done = exp is not None and exp.complete() and not from_next
    N = plan.nouls
    N["command_done"] = YES_P if done or not hints else NO_P
    N["last_step"] = YES_P if not hints or plan.left <= 1 else NO_P
    N["risky"] = YES_P if from_next or (blocked is True and not hints) else NOUL_TABLE["risky"]
    N["has_command"] = YES_P if hints or blocked is True else NO_P
    if "finished" in qs and t is not None:
        said = t[0][-1] if isinstance(t[0], list) else t[0]
        heard = _plain(state.get("what_the_user_said") or "")
        N["finished"] = YES_P if heard and _plain(said).endswith(heard) else NO_P
    if "steps_needed" in qs and plan.left:
        plan.choices["steps_needed"] = str(min(4, max(1, plan.left)))
    if "reply" in qs:
        said = str(state.get("what_the_user_said") or "")
        mine = exp is not None and any(len(c) > exp.n for c in exp.cands)
        plan.choices["reply"] = "yes" if YES.match(said) else ("new_command" if mine else "no")
    return plan


# ---------------------------------------------------------------- --big: synthetic sizes

def patch_big(run, mac) -> None:
    """Every screen as big as the agent lets it get: 254 apps to choose from, 233 menu commands,
    253 named things on screen (150 elements, the rest lines of text), a long state."""
    FM = run.FakeMac
    installed0, running0, menus0 = FM.installed_apps, FM.running_apps, FM.menu_items
    elements0, text0, context0 = FM.ui_elements, FM.read_text, FM.app_context
    words = ("budget review notes travel plans receipts invoice draft summary agenda meeting "
             "photos archive project timeline report").split()

    def installed_apps(self, limit: int = 250) -> list:
        names = list(installed0(self, limit)) + [f"Big App {i:03d}" for i in range(1, 400)]
        return list(dict.fromkeys(names))[:limit]

    def running_apps(self) -> list:
        return list(running0(self)) + [f"Big Running App {i}" for i in range(1, 9)]

    def menu_items(self, max_age: float = 15.0) -> list:
        items = list(menus0(self, max_age))
        n = 1
        while len(items) < 233:
            items.append(mac.MenuItem(f"Big Menu > Synthetic command number {n:03d}", ""))
            n += 1
        return items

    def ui_elements(self, budget: float = 0.15, limit: int = 150) -> list:
        els = list(elements0(self, budget, limit))
        n = 0
        while len(els) < 150:
            x, y = 0.02 + 0.03 * (n % 15), 0.80 + 0.012 * (n // 15)
            els.append(mac.Element("button", f"Big button {n:03d} {words[n % len(words)]}",
                                   x, y, x + 0.025, y + 0.01))
            n += 1
        return els

    def read_text(self, img) -> list:
        lines = list(text0(self, img))
        for n in range(110):
            y = 0.05 + 0.0068 * n
            text = " ".join(words[(n + j) % len(words)] for j in range(9)) + f" line {n:03d}"
            ws, x = [], 0.55
            for w in text.split():
                ws.append((w, x, x + 0.004 * len(w)))
                x += 0.004 * len(w) + 0.003
            lines.append(mac.TextLine(text, 0.55, y, x, y + 0.005, ws))
        return lines

    def app_context(self) -> dict:
        out = dict(context0(self))
        out.setdefault("window_title", ("Quarterly budget review and travel plans, draft 7 "
                                        * 3)[:100])
        out.setdefault("other_windows_on_screen", [f"Big Window {i}: {words[i]} {words[i + 1]}"
                                                   for i in range(12)])
        out.setdefault("selected_text", ((" ".join(words) + " ") * 3)[:300])  # mac._clip's most
        return out

    FM.installed_apps, FM.running_apps, FM.menu_items = installed_apps, running_apps, menu_items
    FM.ui_elements, FM.read_text, FM.app_context = ui_elements, read_text, app_context


# ---------------------------------------------------------------- the scenario runs

def wrap(run, agent) -> None:
    """Follow the scenario (its FakeMac, turn, the agent's names of things on screen), and
    hear the way the variant says: gaps before turns, voice_loop's early requests."""
    fake_init, expect_init, targets0 = run.FakeMac.__init__, run.Expect.__init__, agent.targets
    hear0 = agent.Brain.hear

    def init(self, screens, case):
        CUR.fake, CUR.case, CUR.turn, CUR.recent = None, case, -1, []
        fake_init(self, screens, case)
        CUR.fake = self

    def new_turn(self, steps):
        expect_init(self, steps)
        if CUR.fake is not None:
            CUR.turn += 1  # run_case makes one Expect per turn

    def targets(shot, *a, **k):
        out = targets0(shot, *a, **k)
        if not CUR.recent or CUR.recent[-1] is not out:
            CUR.recent = [d for d in CUR.recent if d is not out][-5:] + [out]
        return out

    def hear(self, said, shot, *a, **k):
        final = bool(k.get("final", a[0] if a else False))
        v = REC.variant
        if REC.heard_turn != CUR.turn:  # the turn's first pause
            REC.heard_turn, REC.utterance = CUR.turn, True
            if v.gap and CUR.turn > 0:
                REC.clock.advance(v.gap)
        if v.early:
            if REC.utterance:  # voice_loop's "start": speech began
                REC.utterance = False
                self.warm_early()
            if final:
                REC.clock.advance(END_AFTER)
            else:
                self.hear_early(said, shot)
                REC.clock.advance(EARLY_AHEAD)
        if not final and getattr(run._local, "spoken", None) is not None:
            run._local.spoken = REC.clock.time()  # the latency report starts at the pause
        acted = hear0(self, said, shot, *a, **k)
        if acted and not final:
            REC.utterance = True  # mic.cut(): what is said next is a new utterance
        return acted

    run.FakeMac.__init__, run.Expect.__init__, agent.targets = init, new_turn, targets
    agent.Brain.hear = hear


def action_dict(a) -> dict:
    d = dataclasses.asdict(a) if dataclasses.is_dataclass(a) else dict(vars(a))
    return json.loads(json.dumps(d, default=str))


def norm_why(why) -> str:
    """The reason a scenario failed, without the tree's path or line numbers (they move with
    any edit above them)."""
    why = str(why or "").replace(os.path.abspath(__file__), "<check_requests.py>")
    return re.sub(r", line \d+", ", line #", why.replace(TREE, "<tree>"))


def run_one(case, v: Variant, screens: dict, key: str, f) -> dict:
    REC.reset(v)
    set_clocks(REC.clock)
    rep = RUN.run_case(case, screens, None, key)
    acts = [action_dict(a) for a in (getattr(CUR.fake, "actions", None) or [])]
    rec = {"id": case.id, "group": case.group, "variant": v.name,
           "verdict": rep.get("verdict"), "why": norm_why(rep.get("why")),
           "fail_slot": rep.get("fail_slot"), "actions": rep.get("actions"), "acts": acts,
           "sounds": rep.get("sounds"), "transcript": rep.get("transcript"),
           "latency_s": rep.get("latency_s"), "seconds": rep.get("seconds"),
           "jev_calls": rep.get("requests"), "calls": rep.get("calls"), "world": rep.get("world"),
           "connections": REC.connections, "requests": REC.requests, "threads": REC.threads,
           "thread_errors": REC.thread_errors, "blocked": REC.blocked,
           "clock": {"end": REC.clock.offset(), "spun": REC.clock.spun,
                     "off_main_sleeps": REC.clock.off_main}}
    f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    return rec


def tree_files(tree: str, scenarios_sha: str) -> dict:
    """sha256 of the tree's Python files (tests/scenarios.py: only up to HELD_OUT, from the
    parent's awk; this script is in the meta on its own)."""
    out = {}
    for sub in ("", "tests"):
        d = os.path.join(tree, sub)
        for n in sorted(os.listdir(d)):
            rel = f"{sub}/{n}" if sub else n
            p = os.path.join(d, n)
            if (n.endswith(".py") and os.path.isfile(p)
                    and rel not in ("tests/scenarios.py", "tests/check_requests.py")):
                out[rel] = file_sha(p)
    out["tests/scenarios.py (to HELD_OUT)"] = scenarios_sha
    return out


def screens_digest() -> dict:
    h, n = hashlib.sha256(), 0
    for name in sorted(os.listdir(SCREENS)) if os.path.isdir(SCREENS) else []:
        p = os.path.join(SCREENS, name)
        if os.path.isfile(p):
            h.update(f"{name}\0{file_sha(p)}\n".encode())
            n += 1
    return {"files": n, "sha256": h.hexdigest()}


def child(argv: list) -> int:
    p = argparse.ArgumentParser(prog="check_requests.py _child")
    p.add_argument("tree")
    p.add_argument("out")
    p.add_argument("--config", choices=sorted(CONFIGS), required=True)
    p.add_argument("--oracle", choices=("O2", "O1"), default="O2")
    p.add_argument("--variants", required=True)
    p.add_argument("--level-every", type=int, default=4)
    p.add_argument("--scenarios-sha", required=True)
    p.add_argument("--only", nargs="*")
    p.add_argument("--big", action="store_true")
    args = p.parse_args(argv)
    variants = parse_variants(args.variants)
    macos = f"{platform.mac_ver()[0]} {platform.machine()}"
    screens_sum = screens_digest()
    protect()
    tree = os.path.realpath(args.tree)
    import_tree(tree, with_run=True)
    run, agent, decide, mac = RUN, AGENT, DECIDE, MAC
    global ORACLE
    ORACLE = args.oracle
    install_transport(decide, KEY)
    run.SCREENS = SCREENS
    stubbed = block_mac(mac)
    agent.threading = ThreadingShim()
    if hasattr(agent, "Future"):
        agent.Future = TimedFuture
    wrap(run, agent)
    if args.big:
        patch_big(run, mac)
    set_clocks(REC.clock)
    key = decide.api_key(decide.URL)  # what run.py's main passes (the stand-in above)
    api_key_calls = list(REC.api_key_calls)
    jev = jev_attrs(decide.Jev(key))
    warnings = [f"Jev {k} is {jev.get(k)!r}, expected {v!r}"
                for k, v in JEV_EXPECTED[args.config].items() if jev.get(k) != v]
    cases = sorted(run.CASES, key=lambda c: c.id)
    if args.only:
        cases = [c for c in cases if c.id in args.only or c.group in args.only]
        found = {c.id for c in cases} | {c.group for c in cases}
        warnings += [f"--only {x}: no such scenario id or group" for x in args.only if x not in found]
    t0 = time.time()
    screens = {name: run.load_screen(name) for name in sorted(run.SCREEN_INFO)}
    print(f"{len(screens)} screens loaded in {time.time() - t0:.1f}s; {len(cases)} scenarios",
          file=sys.stderr, flush=True)
    meta = {"format": FORMAT, "harness_sha256": file_sha(os.path.abspath(__file__)),
            "config": args.config, "oracle": args.oracle, "big": args.big, "variants": variants,
            "levels": list(LEVELS), "level_every": args.level_every, "gaps": list(GAPS),
            "early_gaps": list(EARLY_GAPS),
            "faults": [list(FAULTS_ONE), list(FAULTS_MORE), list(FAULTS_EARLY)],
            "latency": {"connect": LAT_CONNECT, "base": LAT_BASE, "per_mb": LAT_PER_MB,
                        "slow": SLOW_S, "early_ahead": EARLY_AHEAD, "end_after": END_AFTER},
            "tree": tree, "tree_files": tree_files(tree, args.scenarios_sha),
            "env": {k: v for k, v in sorted(os.environ.items())
                    if k.startswith(CLEAN_PREFIXES) or k in ("PYTHONHASHSEED", "TZ")},
            "jev": jev, "key": "test-key (dummy)" if key == KEY else (key or "none"),
            "api_key_calls": api_key_calls, "screens_dir": SCREENS, "screens": screens_sum,
            "screens_loaded": len(screens), "cases": len(cases), "only": args.only or None,
            "python": sys.version.split()[0], "macos": macos, "clock_start": CLOCK_START,
            "mac_stubbed": len(stubbed), "warnings": warnings}
    done = [0]

    def go(case, v: Variant) -> dict:
        rec = run_one(case, v, screens, key, f)
        done[0] += 1
        if done[0] % 100 == 0:
            print(f"  {done[0]} runs, {time.time() - t0:.0f}s", file=sys.stderr, flush=True)
        return rec

    with open(args.out, "w") as f:
        f.write(json.dumps({"_meta": meta}, ensure_ascii=False) + "\n")
        main = {case.id: go(case, Variant("main")) for case in cases}
        if "early" in variants:
            for case in cases:
                go(case, Variant("early", early=True))
        if "gap" in variants:
            for case in cases:
                if len(case.turns) > 1:
                    for g in GAPS:
                        go(case, Variant(f"gap={g}", gap=g))
        if "early" in variants and "gap" in variants:
            for case in cases:
                if len(case.turns) > 1:
                    for g in EARLY_GAPS:
                        go(case, Variant(f"early+gap={g}", early=True, gap=g))
        if "refine" in variants:
            for case in cases:
                if any(r["kind"] == "look" for r in main[case.id]["requests"]):
                    go(case, Variant("refine", refine=True))
        if "fault" in variants:
            ok = [c for c in cases if main[c.id]["verdict"] == "pass"]
            one = next((c for c in ok if len(main[c.id]["requests"]) == 1), None)
            more = next((c for c in ok if len(main[c.id]["requests"]) >= 3), None)
            for case, kinds, at in ((one, FAULTS_ONE, 0), (more, FAULTS_MORE, 1)):
                if case is None:
                    meta["warnings"].append("fault: no scenario to fail")  # (meta is written)
                    continue
                for kind in kinds:
                    n = {"reset2": 2, "reset4": 4}.get(kind, 1)
                    plan = {at + k: "reset" if kind.startswith("reset") else kind
                            for k in range(n)}
                    go(case, Variant(f"fault={kind}@{at}", faults=plan))
            for kind in FAULTS_EARLY if one is not None else ():
                go(one, Variant(f"fault=early-{kind}@0", early=True, faults={0: kind}))
        if "level" in variants:
            for case in cases[::max(1, args.level_every)]:
                for level in LEVELS:
                    go(case, Variant(f"level={level}", level=level, bodies=False))
    print(f"  {done[0]} runs in all, {time.time() - t0:.0f}s", file=sys.stderr, flush=True)
    return 0


# ---------------------------------------------------------------- agent.main probes

class ProbeDone(Exception):
    pass


class ProbeLog:
    dir = None

    def save(self, *a, **k) -> None:
        pass

    def flush(self) -> None:
        pass


def probe_child(argv: list) -> int:
    """agent.main of the tree, as PROBES `name` starts it, in this process: its Brain sends
    one probe request through the Jev main made, then stops it."""
    p = argparse.ArgumentParser(prog="check_requests.py _probe")
    p.add_argument("tree")
    p.add_argument("name", choices=[s[0] for s in PROBES])
    args = p.parse_args(argv)
    name, probe_argv, env, keychain = next(s for s in PROBES if s[0] == args.name)
    protect()
    import_tree(os.path.realpath(args.tree), with_run=False)
    REC.reset(Variant("probe"))
    set_clocks(REC.clock)
    install_transport(DECIDE, keychain)
    block_mac(MAC)
    MAC.screen_recording_ok = MAC.accessibility_ok = lambda: True
    AGENT.threading = ThreadingShim()
    AGENT.StepLog = ProbeLog
    seen: dict = {}

    class ProbeBrain:
        def __init__(self, jev, log, env=None):
            seen["jev"] = jev_attrs(jev)
            images = ({"screen": DECIDE.Image(PROBE_PICTURE, 300, 300)}
                      if getattr(jev, "sees", False) else None)
            try:
                seen["answers"] = jev.ask(dict(PROBE_STATE), dict(PROBE_QUESTIONS), images)
            except Exception as e:
                seen["answers"] = f"{type(e).__name__}: {e}"
            raise ProbeDone
    AGENT.Brain = ProbeBrain
    sys.argv = ["agent.py", *probe_argv]
    out = {"probe": name, "argv": probe_argv, "env": env,
           "keychain": "test-key (dummy)" if keychain else "none"}
    try:
        AGENT.main()
        out["ended"] = "main returned"
    except ProbeDone:
        out["ended"] = "made its Brain"
    except SystemExit as e:
        out["ended"], out["exit"] = "exit", str(e.code)
    except BaseException as e:
        out["ended"] = "error"
        out["error"] = norm_why("".join(traceback.format_exception(e, limit=-4)))
    out.update({"jev": seen.get("jev"), "answers": seen.get("answers"),
                "api_key_calls": REC.api_key_calls, "connections": REC.connections,
                "requests": REC.requests, "threads": REC.threads, "blocked": REC.blocked,
                "skydive_sounds": os.environ.get("SKYDIVE_SOUNDS"), "clock": REC.clock.offset()})
    print(PROBE_MARK + json.dumps(out, ensure_ascii=False, default=str), flush=True)
    return 0


# ================================================================ compare

def rec_key(rec: dict) -> str | None:
    if "probe" in rec:
        return f"probe {rec['probe']}"
    if "id" in rec:
        v = rec.get("variant", "main")
        return rec["id"] if v == "main" else f"{rec['id']}@{v}"
    return None


def variant_family(v) -> str:
    v = str(v or "main")
    return v.split("=")[0] if "=" in v else v


def load(path: str) -> tuple[dict, dict, list]:
    """(meta, {key: record}, problems): a line twice, a second _meta, a line that isn't JSON,
    no _meta at all."""
    meta, recs, problems, where = None, {}, [], {}
    with open(path) as f:
        for n, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except ValueError as e:
                problems.append(f"{path} line {n}: not JSON ({e})")
                continue
            if "_meta" in rec:
                if meta is not None:
                    problems.append(f"{path} line {n}: a second _meta line")
                else:
                    meta = rec["_meta"]
                continue
            k = rec_key(rec)
            if k is None:
                problems.append(f"{path} line {n}: neither a scenario run nor a probe")
            elif k in recs:
                problems.append(f"{path} line {n}: {k} again (first on line {where[k]})")
            else:
                recs[k], where[k] = rec, n
    if meta is None:
        problems.append(f"{path}: no _meta line")
    return meta or {}, recs, problems


# what makes two recordings comparable: made the same way
COMPARABLE = ("format", "harness_sha256", "config", "oracle", "big", "variants", "levels",
              "level_every", "gaps", "early_gaps", "faults", "latency", "env", "key", "screens", "python",
              "macos", "clock_start", "only")
WIRE = ("send", "conn", "on_conn", "thread", "t", "line", "headers", "len", "sha256", "status",
        "fault", "answer_sha256")
OTHER = ("latency_s", "seconds", "jev_calls", "calls", "world", "threads", "thread_errors",
         "blocked", "clock")


def wire(r: dict) -> tuple:
    return tuple(json.dumps(r.get(k)) for k in WIRE)


def short(v, n: int = 70) -> str:
    s = json.dumps(v, ensure_ascii=False, default=str)
    return s if len(s) <= n else s[:n - 1] + "…"


def str_diff(a: str, b: str, ctx: int = 30) -> str:
    i = next((k for k, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    lo = max(0, i - ctx)
    pre = "…" if lo else ""
    return (f"differs at character {i}: {pre}{json.dumps(a[lo:i + ctx], ensure_ascii=False)} vs "
            f"{pre}{json.dumps(b[lo:i + ctx], ensure_ascii=False)}")


def key_path(path: str, k) -> str:
    return (f"{path}.{k}" if re.fullmatch(r"[A-Za-z_]\w*", str(k))
            else f"{path}[{json.dumps(k, ensure_ascii=False)}]")


def jdiff(a, b, path: str = "$", out: list | None = None, limit: int = 6) -> list:
    """Where two JSON values differ: JSON paths, with the values or the first different
    characters, and key order (requests keep it, and so does JSON)."""
    out = [] if out is None else out
    if len(out) >= limit:
        return out
    if type(a) is not type(b):
        out.append(f"{path}: {short(a)} != {short(b)}")
    elif isinstance(a, dict):
        ka, kb = list(a), list(b)
        for k in ka:
            if k not in b:
                out.append(f"{key_path(path, k)}: only in A")
        for k in kb:
            if k not in a:
                out.append(f"{key_path(path, k)}: only in B")
        common_a = [k for k in ka if k in b]
        common_b = [k for k in kb if k in a]
        if common_a != common_b:
            i = next(i for i, (x, y) in enumerate(zip(common_a, common_b)) if x != y)
            out.append(f"{path}: key order differs at key {i}: A has "
                       f"{', '.join(map(repr, common_a[i:i + 3]))}…, B has "
                       f"{', '.join(map(repr, common_b[i:i + 3]))}…")
        for k in common_a:
            jdiff(a[k], b[k], key_path(path, k), out, limit)
    elif isinstance(a, list):
        if len(a) != len(b):
            out.append(f"{path}: {len(a)} items != {len(b)} items")
        for i, (x, y) in enumerate(zip(a, b)):
            jdiff(x, y, f"{path}[{i}]", out, limit)
    elif a != b:
        if isinstance(a, str) and isinstance(b, str):
            out.append(f"{path}: {str_diff(a, b)}")
        else:
            out.append(f"{path}: {short(a)} != {short(b)}")
    return out[:limit]


def case_diff(ca: dict | None, cb: dict | None, detail: int) -> list[str]:
    """The first differences of one scenario run, or of one probe, as lines ([]: the same)."""
    if ca is None or cb is None:
        return ["only in " + ("B" if ca is None else "A")]
    if "probe" in ca:
        return [] if ca == cb else ["probe: " + d for d in jdiff(ca, cb, "probe", limit=detail)]
    lines = []
    ra, rb = ca.get("requests") or [], cb.get("requests") or []
    i = next((i for i, (x, y) in enumerate(zip(ra, rb)) if wire(x) != wire(y)), None)
    if i is None and len(ra) != len(rb):
        i = min(len(ra), len(rb))
    if i is not None:
        x, y = (ra[i] if i < len(ra) else None), (rb[i] if i < len(rb) else None)
        head = f"request {i} (of {len(ra)} / {len(rb)})"
        if x is None or y is None:
            z = x or y
            lines.append(f"{head}: only in {'B' if x is None else 'A'} "
                         f"({z['kind']}, {z['questions']} questions)")
        else:
            lines.append(f"{head}, {x['kind']}: " + ", ".join(
                f"{k} {short(x.get(k), 40)} != {short(y.get(k), 40)}"
                for k in WIRE if x.get(k) != y.get(k)))
            if x.get("body") is not None and y.get("body") is not None:
                lines += ["    " + d for d in jdiff(x["body"], y["body"], "body", limit=detail)]
            if x.get("headers") != y.get("headers"):
                lines += ["    " + d for d in jdiff(x["headers"], y["headers"], "headers",
                                                    limit=detail)]
    pa, pb = ca.get("connections") or [], cb.get("connections") or []
    if pa != pb:
        n = next((n for n, (x, y) in enumerate(zip(pa, pb)) if x != y), min(len(pa), len(pb)))
        x, y = (pa[n] if n < len(pa) else None), (pb[n] if n < len(pb) else None)
        lines.append(f"connection {n} (of {len(pa)} / {len(pb)}): "
                     + ("; ".join(jdiff(x, y, "connection", limit=3)) if x and y
                        else f"only in {'B' if x is None else 'A'}"))
    for k in ("verdict", "actions", "sounds", "fail_slot"):
        if ca.get(k) != cb.get(k):
            lines.append(f"{k}: {short(ca.get(k), 100)} != {short(cb.get(k), 100)}")
    if ca.get("acts") != cb.get("acts"):
        lines.append("acts: " + "; ".join(jdiff(ca.get("acts"), cb.get("acts"), "acts", limit=3)))
    ta, tb = (ca.get("transcript") or "").splitlines(), (cb.get("transcript") or "").splitlines()
    if ta != tb:
        n = next((n for n, (x, y) in enumerate(zip(ta, tb)) if x != y), min(len(ta), len(tb)))
        lines.append(f"transcript line {n + 1}: {short(ta[n] if n < len(ta) else None, 90)} "
                     f"!= {short(tb[n] if n < len(tb) else None, 90)}")
    if ca.get("why") != cb.get("why"):
        lines.append(f"why: {str_diff(str(ca.get('why')), str(cb.get('why')))}")
    for k in OTHER:
        if ca.get(k) != cb.get(k):
            lines.append(f"{k}: " + "; ".join(jdiff(ca.get(k), cb.get(k), k, limit=3)))
    return lines


def sort_key(k: str, rec: dict) -> tuple:
    if "probe" in rec:
        return (1, 0, "", k)
    v = rec.get("variant", "main")
    fam = variant_family(v)
    return (0, FAMILIES.index(fam) if fam in FAMILIES else 99, v, rec.get("id", ""))


def cmd_compare(args) -> int:
    ma, a, pa = load(args.a)
    mb, b, pb = load(args.b)
    bad = 0
    for side, probs in (("A", pa), ("B", pb)):
        for p in probs:
            print(f"BROKEN {side}: {p}")
            bad += 1
    for k in COMPARABLE:
        if ma.get(k) != mb.get(k):
            print(f"NOT COMPARABLE: {k} is {short(ma.get(k), 60)} in A, {short(mb.get(k), 60)} "
                  "in B")
            bad += 1
    ta, tb = ma.get("tree_files") or {}, mb.get("tree_files") or {}
    changed = sorted(f for f in set(ta) | set(tb) if ta.get(f) != tb.get(f))
    print("note: the trees differ in " + ", ".join(changed) if changed
          else "note: the two trees' files are the same")
    for side, m in (("A", ma), ("B", mb)):
        for w in m.get("warnings") or []:
            print(f"warning in {side}: {w}")
    differ = []
    for k in ("jev", "api_key_calls"):
        if ma.get(k) != mb.get(k):
            differ.append(f"meta {k}")
            print(f"DIFF the agent's {k} (this config):")
            for line in jdiff(ma.get(k), mb.get(k), k, limit=args.detail):
                print("  " + line)
    both = {**b, **a}
    keys = sorted(both, key=lambda k: sort_key(k, both[k]))
    first_kinds, fams = Counter(), Counter()
    shown = 0
    for k in keys:
        lines = case_diff(a.get(k), b.get(k), args.detail)
        if not lines:
            continue
        differ.append(k)
        rec = both[k]
        fams["probe" if "probe" in rec else variant_family(rec.get("variant"))] += 1
        first_kinds[re.split(r"[ :(]", lines[0], maxsplit=1)[0]] += 1
        shown += 1
        if shown <= args.cases:
            print(f"DIFF {k}:")
            for line in lines:
                print("  " + line)
        elif shown <= args.cases + args.brief:
            print(f"DIFF {k}: {lines[0]}")
    if shown > args.cases + args.brief:
        print(f"... and {shown - args.cases - args.brief} more")
    nreq = sum(len(r.get("requests") or []) for r in a.values())
    if differ or bad:
        print(f"{len(differ)} of {len(keys)} runs and probes differ"
              + (f" (by variant: {', '.join(f'{k} {v}' for k, v in fams.items())}; first "
                 f"differences: {', '.join(f'{k} {v}' for k, v in first_kinds.most_common())})"
                 if differ else "")
              + (f"; {bad} problems above" if bad else "") + f" (A: {args.a}, B: {args.b})")
        return 1
    print(f"same: {len(keys)} runs and probes, {nreq} requests, byte for byte "
          f"(A: {args.a}, B: {args.b})")
    return 0


# ================================================================ sizes

def token_counter():
    """(count, how): GPT-2's tokenizer built from mlx_whisper's own vocabulary file (no
    download), else characters / 3.34."""
    try:
        import tiktoken
        ranks = {}
        with open(TIKTOKEN_FILE, "rb") as f:
            for line in f:
                if line.strip():
                    tok, rank = line.split()
                    ranks[base64.b64decode(tok)] = int(rank)
        enc = tiktoken.Encoding(name="gpt2-local", pat_str=GPT2_PAT, mergeable_ranks=ranks,
                                special_tokens={})
        enc.encode_ordinary("warm up")
        return (lambda s: len(enc.encode_ordinary(s))), f"GPT-2 BPE from {TIKTOKEN_FILE}"
    except Exception as e:  # no tokenizer: a rough proxy
        return (lambda s: round(len(s) / 3.34)), f"characters / 3.34 ({type(e).__name__}: {e})"


def js(x) -> str:
    return json.dumps(x, ensure_ascii=False)


def pct(xs: list, p: float):
    if not xs:
        return 0
    s = sorted(xs)
    return s[max(0, math.ceil(p * len(s)) - 1)]


def stat(xs: list) -> str:
    if not xs:
        return "-"
    med = statistics.median(xs)
    med = int(med) if float(med).is_integer() else round(med, 1)
    return f"{med} / {pct(xs, 0.9)} / {max(xs)}"


KIND_ORDER = ["listen", "step", "pick_words", "look", "scroll_spot", "refine", "probe", "other",
              "not json"]


def cmd_sizes(args) -> int:
    count, how = token_counter()
    meta, recs, problems = load(args.file)
    for p in problems:
        print("warning:", p)
    cases = {r["id"]: r for r in recs.values() if "id" in r and r.get("variant", "main") == "main"}
    rows = []
    for cid in sorted(cases):
        for r in cases[cid]["requests"]:
            body = r.get("body")
            if not isinstance(body, dict):
                continue
            state, qs = body.get("state"), body.get("questions") or {}
            names = list(qs)
            sets = [names[i:i + args.max_q] for i in range(0, len(names), args.max_q)] or [[]]
            st_tok = count(js(state))
            per = [st_tok + count(js({n: qs[n] for n in s})) for s in sets]
            most = max((len(q.get("criteria") or ()) for q in qs.values()
                        if q.get("type") in ("choice", "score")), default=0)
            rows.append({"case": cid, "i": r["i"], "kind": r["kind"], "questions": len(qs),
                         "most_options": most, "state_chars": len(js(state)),
                         "question_chars": len(js(qs)),
                         "tokens": count(js({k: v for k, v in body.items() if k != "assets"})),
                         "state_tokens": st_tok, "sets": len(sets), "set_tokens": per,
                         "sets_over": sum(t > args.budget for t in per), "split_tokens": sum(per)})
    print(f"{args.file}: {len(cases)} scenarios (main variant), {len(rows)} requests "
          f"({meta.get('config')}, oracle {meta.get('oracle')}{', big' if meta.get('big') else ''})")
    print(f"tokens: {how}; budget {args.budget} tokens; sets of at most {args.max_q} questions, "
          "each with the whole state")
    print("values are median / p90 / max")
    kinds = sorted({r["kind"] for r in rows},
                   key=lambda k: KIND_ORDER.index(k) if k in KIND_ORDER else 99)
    summary = {}
    for kind in kinds + ["all"]:
        rs = [r for r in rows if kind in ("all", r["kind"])]
        sets = [t for r in rs for t in r["set_tokens"]]
        s = {"requests": len(rs),
             "questions": stat([r["questions"] for r in rs]),
             "most_options": stat([r["most_options"] for r in rs]),
             "state_chars": stat([r["state_chars"] for r in rs]),
             "question_chars": stat([r["question_chars"] for r in rs]),
             "tokens_one_pass": stat([r["tokens"] for r in rs]),
             "requests_over_budget_one_pass": sum(r["tokens"] > args.budget for r in rs),
             "state_tokens": stat([r["state_tokens"] for r in rs]),
             "sets_per_request": stat([r["sets"] for r in rs]),
             "tokens_per_set": stat(sets),
             "sets": len(sets), "sets_over_budget": sum(t > args.budget for t in sets),
             "requests_with_a_set_over_budget": sum(r["sets_over"] > 0 for r in rs),
             "tokens_per_request_split": stat([r["split_tokens"] for r in rs])}
        summary[kind] = s
        print(f"\n[{kind}] {s['requests']} requests")
        for k, v in s.items():
            if k != "requests":
                print(f"  {k.replace('_', ' '):34} {v}")
    top = sorted(rows, key=lambda r: -max(r["set_tokens"]))[:5]
    print("\nlargest sets:")
    for r in top:
        print(f"  {r['case']} request {r['i']} ({r['kind']}): {r['questions']} questions, "
              f"{max(r['set_tokens'])} tokens in its largest set, {r['tokens']} in one pass, "
              f"{r['split_tokens']} split")
    if args.json:
        with open(args.json, "w") as f:
            json.dump({"file": args.file, "tokens": how, "budget": args.budget,
                       "max_q": args.max_q, "by_kind": summary,
                       "largest": [{k: r[k] for k in ("case", "i", "kind", "questions", "tokens",
                                                      "split_tokens")}
                                   | {"largest_set": max(r["set_tokens"])} for r in top]},
                      f, indent=1)
    return 0


# ================================================================ main

def main(argv: list | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["_child"]:
        return child(argv[1:])
    if argv[:1] == ["_probe"]:
        return probe_child(argv[1:])
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record", help="record one tree's requests, offline")
    r.add_argument("tree")
    r.add_argument("out")
    r.add_argument("--config", choices=sorted(CONFIGS), default="default")
    r.add_argument("--only", nargs="+", help="scenario ids or groups")
    r.add_argument("--oracle", choices=("O2", "O1"), default="O2")
    r.add_argument("--variants", default="all",
                   help=f"all, or some of {','.join(VARIANTS)} (main is always run)")
    r.add_argument("--level-every", type=int, default=4,
                   help="the level sweep runs every n'th scenario (by id)")
    r.add_argument("--big", action="store_true", help="synthetic large screens (for sizes)")
    c = sub.add_parser("compare", help="exit 0 if two recordings are the same on the wire")
    c.add_argument("a")
    c.add_argument("b")
    c.add_argument("--cases", type=int, default=12, help="runs shown in detail")
    c.add_argument("--brief", type=int, default=60, help="runs then shown in one line")
    c.add_argument("--detail", type=int, default=6, help="body differences shown per run")
    s = sub.add_parser("sizes", help="question counts and token sizes of a recording")
    s.add_argument("file")
    s.add_argument("--budget", type=int, default=8192)
    s.add_argument("--max-q", type=int, default=16)
    s.add_argument("--json", help="also write the summary here")
    args = ap.parse_args(argv)
    return {"record": cmd_record, "compare": cmd_compare, "sizes": cmd_sizes}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
