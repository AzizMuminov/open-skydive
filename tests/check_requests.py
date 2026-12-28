"""Offline check of the decision requests on the wire: what the agent would send to the
decision model, byte for byte, for every test scenario, with no network, no key and no model.

    .venv/bin/python -B tests/check_requests.py record <tree> <out.jsonl> [--config default]
    .venv/bin/python -B tests/check_requests.py compare <a.jsonl> <b.jsonl> [--skip REGEX]
    .venv/bin/python -B tests/check_requests.py sizes <out.jsonl> [--budget 8192] [--max-q 16]
    .venv/bin/python -B tests/check_requests.py local <tree> [--exact] [--big] [--seeds 20]
    .venv/bin/python -B tests/check_requests.py guard <tree> <baseline tree>
    .venv/bin/python -B tests/check_requests.py selftest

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
           O1 answers the first option of every choice and the fixed table everywhere;
           O3 (near-tie) answers as O2, but the expected action at 0.45 against the first
              option (O1's action, else the second) at 0.40, and every other choice's
              expected option at 0.6;
           O4 draws every choice and score from Dirichlet(0.5) over its options and every
              yes/no from Uniform(0, 1), seeded by (scenario, variant, the agent's request
              number in the run, question, --seed).
         Under --config local every oracle answers per question key: the answers are made
         once for the whole request the agent asks (Brain.ask's questions, boxes left out),
         when it asks, and each pass the client sends gets those of its own questions; the
         same question has the same answer in any pass and with any --local-requests.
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
           local       DECISIONS_URL=http://127.0.0.1:8080/v1/systemone DECISIONS_MODEL=d1-2b;
                       the tree's local_dm.py (if it has one) wraps the client run_case makes,
                       local_dm.client(TimedJev(key), vars(agent), wait=False), as agent.main's
                       --local does; the pretend server then answers as llama-server would (see
                       "the local structure" below)
           gemini      DECISIONS_MODEL=google/gemini-decision-2: on OpenRouter, but not Jev
           gemini_nopics  the same, with DECISIONS_PICTURES=0
         --local-requests staged|packed|one and --exact set SKYDIVE_LOCAL_REQUESTS and
         SKYDIVE_LOCAL_EXACT=1, --local-env NAME=VALUE any other SKYDIVE_LOCAL_ setting, for the
         recording and its probes (kept in _meta as local_env, which compare only notes);
         --oracle O3 and O4 (with --seed) are two more oracles, see below.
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
         --skip REGEX (again for more) leaves out the runs and probes whose key matches, e.g.
         '^probe local' for the --local probes of a tree whose --local changed on purpose;
         a probe left out must still end as in A, with A's requests after exactly one
         GET /health when B's client is local_dm's and none otherwise (FINAL_DESIGN 11.2).
sizes    per request of the main variant: questions, the most options of one question,
         characters of the state and of the questions, and tokens of the decoded JSON (GPT-2's
         tokenizer, built from the vocabulary file mlx_whisper ships, else characters / 3.34);
         and a llama-server-like split into sets of at most --max-q questions in request
         order, each set sent with the whole state again: tokens per set (state + its
         questions), sets over --budget, tokens per request in all. Medians, p90, max and
         counts over budget, by kind of request (listen, step, pick_words; look / scroll_spot /
         refine where pictures are sent).
local    the --local request structure of a tree with local_dm.py (FINAL_DESIGN section 11.3),
         offline: recordings with --config local in a folder of their own (--out, by default
         a new one in this repo's tests/out, removed again when nothing failed), then
           L1  every pass of every run (staged and packed; main, early and gap variants): at
               most 16 questions, no set_size, assets, box questions or scroll_part, no
               instruction that starts with whitespace, at most 255 options, action always
               with risky, the option rewrite applied, GPT-2-proxy tokens (warn over 7,000,
               fail over 8,192), no set split by the pretend llama-server; its questions and
               state those of Brain's request, changed only as sections 5.7, 6 and 9 say (each
               question as section 6 rewrites it, in Brain's order; each kind of pass's state;
               the trimmed state after a 400); and the median budgets: G 1,200, A 7,400, a
               done check 1,200 (staged), an acting listen's passes 13,000 (staged and packed)
           L2  (--big) the same on synthetic big screens: a pass that pack() planned over the
               budget (SKYDIVE_LOCAL_BUDGET, by the client's own estimate) holds one question
               or the action and risky pair, and nothing fails; and Brain's requests on
               synthetic screens in other scripts (Chinese, rarer Chinese, Japanese, Korean,
               Russian, English with emoji, English; three sizes), planned staged and packed:
               a pass planned within the budget must fit llama-server (one set, no error, at
               most 8,192 GPT-2-proxy tokens), one planned over it holds one question or the
               pair
           L3  every scenario with oracles O2, O1, O3 and O4 (--seeds of them), each run one,
               packed and staged (no server latency, so all three share one clock): the
               actions, the waits for a yes (action, target, finishes), the chains, the
               outcomes in the step log and the scenario's verdict must match those of one (a
               stopped step by its result; its label, the action ranked first, must match
               with --exact and is only counted without); with --exact always, else every
               difference must be explained by a side key closed with a raw share under 0.05
               at or before it (which key, its share, the bound of section 5.8); and, at
               SKYDIVE_LOCAL_EXACT=1, 20,000 random requests each for a later step, a first
               step and a listen, ranked by agent.rank with every answer and through the
               staged passes: what run() does with the ranking (done, stopped, or the actions
               choose() tries) must be the same, a stopped step's label too, and so must what
               plan() reads of the answers for each action choose() tries (PLAN_READS); and, at
               the default eps, 2,000 random requests of each kind in three parts where a
               question left out under eps matters most: beside a dead system_key (share
               0.2-0.85), a dead shortcut left out may rescale the other actions' shares by at
               most 1/(1 - eps) (5.8's bound); on a first step or a listen whose "done" a dead
               shortcut lifts to DONE_FIRST, run() must end the command, or not, as with every
               answer; and the same with get_to's ways at GO_FIRST to GO_FIRST plus the switch
               way's share (under eps), its app open behind, so that the app decides whether
               away() keeps any way (in all three: "done" in one world only fails)
           L4  every read of a key the client closed, with its caller in agent.py: a caller
               not in Appendix A, a key no request asked, an unknown key or action, or a read
               by plan() of a key closed as not needed or as the command done fails; and the
               answers of 300 random requests of each kind, copied (a.copy(), copy.copy,
               copy.deepcopy, pickle): each copy a plain dict of every answer the request can
               fetch, the answers copied reading the same afterwards, and bool(answers) true
               while a stage is still to come (also after an eager pass that failed)
           L5  failures by pass: refused (at start: client raises; later), reset, a stale
               keep-alive (one resend), 503 (at start: waits, then goes on; later), 400 and
               500 (the ladder; a part or half of it that times out or meets a 503 ends the
               pass: nothing more of it is sent), a pass slower than the timeout (never
               resent), not JSON, 401/403/404 (DecisionError), risky's noul a JSON integer
               too big for a float (the action left out, nothing raised); a 503, a timeout and
               a reset on an early clone's G (strict: the voice thread asks again): no
               SystemExit but those, never an action without risky from its pass, the outcomes
               of section 9
           L6  real threads, a pretend post that sleeps: an early G while the voice thread
               reads lazily and the step log iterates the answers; passes never overlap, no
               "dictionary changed size", no deadlock (10 s), the voice thread waits for at
               most one stale G
         and exits 1 on any failure. --exact sets SKYDIVE_LOCAL_EXACT=1 throughout.
guard    the Jev path must be untouched (section 11.2 T3, J2): every top-level statement of
         agent.py the same as the baseline tree's (ast.dump) except main, and main the same
         once its `if args.local:` block that imports local_dm is taken out; decide.py,
         voice.py, steplog.py, mac_actions.py and tests/scenarios.py byte for byte (by
         sha256); SKYDIVE_LOCAL_ only in local_dm.py, tests/, README.md and docs/; and
         `agent.py --help` printing the same.
selftest the pretend server's own rules, called directly (no tree): GET /health and its
         faults, llama-server's limits and replies (below), kind_of, the option codes, and
         the O3 and O4 oracles (the same seed the same answers, another seed others).

The local structure: the pretend server answers GET /health with 200 {"status":"ok"} in every
recording (kind "health"). Under --config local it answers decision requests as llama-server
does for d1-2B with -ub 8192 (FINAL_DESIGN 11.1; llama_sets-and-layout.md facts 10-14, 24-31,
41-44, 49): the prompt laid out as the systemone template lays it out (the state as indent-2
JSON, '<code> <text>' option lines), its tokens counted with the GPT-2 proxy (each special
token as one); without set_size the questions are split into sets of at most 16, fewer while a
set would need more than 256 positions or more than 8,192 tokens; a set_size (any) above 16,
more than 255 options, a set over 8,192 tokens or a box question without a picture is a 400,
a set whose first question starts with a line break a 500; the answer has "model" and
usage.input_tokens summed over the sets. What it made of each request is kept as "llama".
Passes of the client are named by kind_of: G (gate keys), A (action with get_to or
steps_needed), A2 (action without them), C (command_done alone), P (select_start), D (the
rest). Without local_dm.py, or with --local-requests one, the client is today's and the kinds
are the usual ones.

Held-out scenarios: importing tests/run.py loads scenarios.HELD_OUT along with CASES. This
script never runs, counts, prints or logs them, and reads scenarios.py itself only up to its
HELD_OUT line, with awk, for its sha256: only run.CASES is run, and only their ids appear in
recordings and reports.

Nothing here acts on this Mac or reaches the network: FakeMac takes every action, no request
leaves the process, no sound plays, and the clipboard is never touched.
"""

from __future__ import annotations

import argparse
import ast
import base64
import concurrent.futures
import contextlib
import dataclasses
import functools
import hashlib
import io
import json
import math
import os
import platform
import random
import re
import shutil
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
if not os.path.isfile(TIKTOKEN_FILE):  # a checkout without its own .venv: the running Python's
    TIKTOKEN_FILE = os.path.join(sys.prefix, "lib", f"python{sys.version_info[0]}."
                                 f"{sys.version_info[1]}", "site-packages", "mlx_whisper",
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
REASONS = {200: "OK", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found",
           429: "Too Many Requests", 500: "Internal Server Error", 501: "Not Implemented",
           503: "Service Unavailable"}

# --local (FINAL_DESIGN section 11): the settings local_dm reads, and llama-server's limits for
# d1-2B as the pretend server keeps them (llama_sets-and-layout.md)
LOCAL_PREFIX = "SKYDIVE_LOCAL_"
LOCAL_MODES = ("staged", "packed", "one")
ORACLES = ("O2", "O1", "O3", "O4")
LAT_HEALTH = 0.002                 # seconds to answer GET /health
PAIR = ("action", "risky")  # local_dm's pinned pair: always in one pass
LLAMA_UB = 8192                    # -ub 8192: the most tokens one set may have
LLAMA_SET = 16                     # questions per set, d1-2B's own set size
LLAMA_POSITIONS = 256              # answer positions per set
LLAMA_OPTIONS = 255                # options per choice
LLAMA_HEAD = ("<|startoftext|>", "<|im_start|>")  # special tokens before the state: one each
LLAMA_TAIL_SPECIAL = 4             # <|im_end|> <|im_start|> <think> </think> after a question
L1_WARN, L1_FAIL = 7000, 8192      # GPT-2-proxy tokens of one pass
BUDGETS = {"G": 1200, "A": 7400, "acting listen": 13000, "C": 1200}  # medians (section 11.3)
EPSILON = 0.05                     # local_dm's default share under which a side key is skipped
GATE_KEYS = ("finished", "has_command", "continues_last", "reply")
NEVER_SENT = ("scroll_part", "target_box", "target_visible")
REWRITTEN = ("target", "drop_target", "text", "shortcut", "app", "folder", "select_start",
             "select_end")  # and every menu_k: their options start with their key
# L1's Brain rule: what section 5.7 and section 6 say a pass sends of Brain's request
SPEC_ACT = ("teach", "recipe", "action", "risky", "steps_needed", "get_to", "one_more",
            "last_step")  # A and A'
SPEC_DROP = {"G": ("steps_already_done_for_this_command", "earlier_commands", "screen",
                   "seen_before", "changes_after_the_last_step", "your_mouse_pointer",
                   "things_on_screen"),
             "C": ("earlier_commands", "screen", "seen_before", "your_mouse_pointer",
                   "things_on_screen"),
             "D": ("things_on_screen",)}
SPEC_D_SCREEN = "not sent this time; a question that picks something on the screen lists it by name"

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


def run_probes(tree: str, local_env: dict | None = None) -> list[tuple[dict, str]]:
    """agent.main of the tree, once per PROBES entry, each in a process of its own (its
    environment is read when decide is imported): (record, output for the log). `local_env`:
    SKYDIVE_LOCAL_ settings every probe gets (a probe's own environment comes after)."""
    def one(spec) -> tuple[dict, str]:
        name, argv, env, keychain = spec
        cmd = [sys.executable, "-B", os.path.abspath(__file__), "_probe", tree, name]
        try:
            p = subprocess.run(cmd, env=clean_env(None, {**(local_env or {}), **env}), cwd=tree,
                               capture_output=True, text=True, timeout=300)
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


def local_settings(args) -> dict:
    """The SKYDIVE_LOCAL_ settings of record's --local-requests, --exact and --local-env."""
    env = {}
    for item in getattr(args, "local_env", None) or []:
        name, eq, value = item.partition("=")
        if not eq or not name.startswith(LOCAL_PREFIX):
            raise SystemExit(f"--local-env {item!r}: give {LOCAL_PREFIX}NAME=VALUE")
        env[name] = value
    if getattr(args, "local_requests", None):
        env[LOCAL_PREFIX + "REQUESTS"] = args.local_requests
    if getattr(args, "exact", False):
        env[LOCAL_PREFIX + "EXACT"] = "1"
    return env


def cmd_record(args) -> int:
    tree, out = os.path.realpath(args.tree), os.path.abspath(args.out)
    if not os.path.isfile(os.path.join(tree, "tests", "run.py")):
        print(f"{tree} has no tests/run.py", file=sys.stderr)
        return 2
    variants = parse_variants(args.variants)
    local_env = local_settings(args)
    cmd = [sys.executable, "-B", os.path.abspath(__file__), "_child", tree, out,
           "--config", args.config, "--oracle", args.oracle, "--variants", ",".join(variants),
           "--level-every", str(args.level_every),
           "--scenarios-sha", scenarios_head_sha(tree) or "none"]
    if args.big:
        cmd.append("--big")
    if args.only:
        cmd += ["--only", *args.only]
    if args.oracle == "O4" or args.seed:
        cmd += ["--seed", str(args.seed)]
    if args.no_latency:
        cmd.append("--no-latency")
    log = out + ".log"
    t0 = time.time()
    with open(log, "w") as f:
        child = subprocess.Popen(cmd, env=clean_env(args.config, local_env), cwd=tree, stdout=f,
                                 stderr=subprocess.STDOUT)
        probes = run_probes(tree, local_env) if "probes" in variants else []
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
    refuse_from: int | None = None  # (local) connections refused once this many were sent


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
        # --config local only (none of these is written for the other configs)
        self.asks = 0                   # requests the agent asked (Brain.ask through the client)
        self.memos: dict = {}           # id(answers): (answers, the oracle's answers to the ask)
        self.ask_log: list = []         # per ask: its number, kind, questions, thread
        self.reads: list = []           # reads of keys the answers don't have (L4)
        self.pendings: list = []        # agent.Pending made: the waits for a yes (L3)
        self.chains: list = []          # then_step calls: the chained steps (L3)
        self.outcomes: list = []        # the step log's decisions and results (L3)
        self.sticky = None              # (status, question names) a 400*/500* fault keeps
        self.servers: list = []         # the LocalServers of the clients run_case made
        self.planned: list = []         # the passes the client planned: kind, keys, estimate


REC = Recorder()
LOGICAL = threading.local()  # the agent thread running on this one (SyncThread), by name
CLOCKED: list = []           # the tree's modules that use the time module
RUN = AGENT = DECIDE = MAC = None  # the tree's modules, once imported
LOCAL_DM = None              # the tree's local_dm, imported for --config local only
ORACLE = "O2"
SEED = 0                     # O4's
CONFIG = ["default"]         # the recording's --config
TREE = ""
LOCAL = {"server": False,    # --config local: the pretend server is llama-server
         "kinds": False,     # the client is local_dm's (staged, packed): passes named G, A...
         "limits": True,     # ... and keeps llama-server's limits (L3's "one": the Jev world)
         "timed": None,      # run.TimedJev itself (run_case's TimedJev makes the local client)
         "warnings": []}
_CTX = threading.local()     # per (real) thread: the asks whose passes are being sent


def ctx() -> list:
    """This thread's stack of the oracle's answers for the asks being fetched (ask_memo)."""
    stack = getattr(_CTX, "stack", None)
    if stack is None:
        stack = _CTX.stack = []
    return stack


ASK_LOCK = threading.Lock()  # (L6: asks on several real threads)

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


def import_tree(tree: str, with_run: bool, local: bool = False) -> list[str]:
    """The tree's modules, from the tree (run.py imports agent, decide, mac_actions and the
    scenarios); CLOCKED gets those of them that use the time module. `local` (--config local
    only): local_dm too, if the tree has it, before CLOCKED is made, so it gets the clock.
    Returns warnings about local_dm."""
    global RUN, AGENT, DECIDE, MAC, TREE, LOCAL_DM
    tests = os.path.join(tree, "tests")
    mine = {os.path.realpath(HERE), os.path.realpath(ROOT), tree, tests}
    sys.path[:] = [tree, tests] + [x for x in sys.path if os.path.realpath(x or ".") not in mine]
    if with_run:
        import run
        RUN = run
    import agent
    import decide
    import mac_actions
    warnings = []
    if local and os.path.isfile(os.path.join(tree, "local_dm.py")):
        import local_dm
        LOCAL_DM = local_dm
        if getattr(local_dm, "threading", None) is threading:
            local_dm.threading = ThreadingShim()  # a thread of its own would run here, at once
        own = [(getattr(REAL_TIME, n), n) for n in ("time", "time_ns", "monotonic",
                                                    "monotonic_ns", "perf_counter",
                                                    "perf_counter_ns", "sleep")]
        warnings += [f"local_dm.{k} is time.{n} itself: the virtual clock can't reach it"
                     for k, v in vars(local_dm).items() for f, n in own if v is f]
    for m in [m for m in (RUN, agent, decide, mac_actions, LOCAL_DM) if m is not None]:
        if not os.path.realpath(m.__file__).startswith(tree + os.sep):
            raise SystemExit(f"{m.__name__} came from {m.__file__}, not from {tree}")
    AGENT, DECIDE, MAC, TREE = agent, decide, mac_actions, tree
    me = os.path.realpath(os.path.abspath(__file__))
    CLOCKED[:] = [m for m in list(sys.modules.values())
                  if m is not sys.modules.get(__name__)
                  and os.path.realpath(getattr(m, "__file__", None) or "/") != me
                  and os.path.realpath(getattr(m, "__file__", None) or "/").startswith(tree + os.sep)
                  and getattr(m, "time", None) is REAL_TIME]
    return warnings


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
    refuse = REC.variant.refuse_from
    if refuse is not None and REC.sends >= refuse:  # (local L5) the server is gone
        info["refused"] = True
        raise ConnectionRefusedError(61, "Connection refused")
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


def is_gate(name: str) -> bool:
    return name in GATE_KEYS or name.startswith(("split_", "corrects_"))


def kind_of(body: dict, local: bool = False) -> str:
    """The kind of a request; `local`: of a pass of local_dm's client (G, A, A2, C, P, D)."""
    q = body.get("questions") or {}
    pics = set(body.get("assets") or {})
    if "check_requests_probe" in q:
        return "probe"
    if local:
        if any(is_gate(n) for n in q):
            return "G"
        if "select_start" in q:
            return "P"
        if "action" in q:
            return "A" if "get_to" in q or "steps_needed" in q else "A2"
        return "C" if list(q) == ["command_done"] else "D"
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
    return {"kind": kind_of(data, LOCAL["kinds"]), "questions": len(data.get("questions") or {}),
            "assets": pics, "body": shown if keep_body else None}


# ---------------------------------------------------------------- L1's Brain rule

def canon(x) -> str:
    """A decoded JSON value as text, its keys in their order (llama-server's prompt keeps it)."""
    return json.dumps(x, ensure_ascii=False)


def spec_one_line(s: str) -> str:
    return re.sub(r"\r\n|\n|\r", " ", s)


def spec_question(name: str, q, here, shortcuts):
    """Brain's question as section 6 says d1-2B gets it: its instructions from their first
    word; in a choice, line breaks in descriptions as spaces and an undescribed key with a line
    break described by itself (with spaces); in a choice of things by name (REWRITTEN, menu_k)
    each described option as 'key (description)' and an undescribed key with _ or a line break
    described by itself, but none, HERE and (in shortcut) the agent's own SHORTCUTS as they
    are; at most 255 options (the first 253 and the last 2). The rest as Brain asks it."""
    if not isinstance(q, dict):
        return q
    q = dict(q)
    if isinstance(q.get("instructions"), str):
        q["instructions"] = q["instructions"].lstrip()
    crit = q.get("criteria")
    if q.get("type") != "choice" or not isinstance(crit, dict):
        return q
    named = name in REWRITTEN or (name.startswith("menu_") and name[5:].isdigit())
    keep = {"none", here} | (set(shortcuts) if name == "shortcut" else set())
    out = {}
    for key, desc in crit.items():
        broken = "\n" in key or "\r" in key
        if named and key not in keep:
            if desc:
                desc = f"{key} ({desc})"
            elif "_" in key or broken:
                desc = key
        if isinstance(desc, str):
            desc = spec_one_line(desc)
        elif not desc and broken:
            desc = spec_one_line(key)
        out[key] = desc
    if len(out) > LLAMA_OPTIONS:
        items = list(out.items())
        out = dict(items[:LLAMA_OPTIONS - 2] + items[-2:])
    q["criteria"] = out
    return q


def spec_request_kind(questions) -> str:
    """Which of Brain's requests it is (section 5): listen, pick, later, first or other."""
    if "finished" in questions:
        return "listen"
    if "select_start" in questions:
        return "pick"
    if "action" in questions:
        return "later" if "command_done" in questions else "first"
    return "other"


def spec_state(state, request: str, keys: list):
    """The state section 5.7 says a staged pass with these questions sends
    (SKYDIVE_LOCAL_STATE=trim): G and C without what their questions don't need, A and A'
    Brain's, a detail pass (D1, D2) without things_on_screen and its screen a sentence; a pick
    or other request's passes Brain's."""
    if request not in ("listen", "first", "later") or not isinstance(state, dict):
        return state
    if all(is_gate(k) for k in keys):
        drop = SPEC_DROP["G"]
    elif all(k in SPEC_ACT for k in keys):
        return state
    elif keys == ["command_done"]:
        drop = SPEC_DROP["C"]
    else:
        drop = SPEC_DROP["D"]
    out = {k: v for k, v in state.items() if k not in drop}
    if drop is SPEC_DROP["D"] and "screen" in out:
        out["screen"] = SPEC_D_SCREEN
    return out


def spec_trim(state):
    """Section 9's state for a pass llama-server turned down (400): without seen_before and
    earlier_commands, and at most 100 things on the screen."""
    if not isinstance(state, dict):
        return state
    out = {k: v for k, v in state.items() if k not in ("seen_before", "earlier_commands")}
    things = out.get("things_on_screen")
    if isinstance(things, list) and len(things) > 100:
        out["things_on_screen"] = things[:100]
    return out


def spec_diff(want, got) -> str:
    """Where a pass's value differs from the one expected, in a few words."""
    if isinstance(want, dict) and isinstance(got, dict):
        missing = [k for k in want if k not in got]
        extra = [k for k in got if k not in want]
        if missing or extra:
            return "; ".join(x for x in (
                f"without {', '.join(map(str, missing[:4]))}" if missing else "",
                f"with {', '.join(map(str, extra[:4]))} too" if extra else "") if x)
        for k in want:
            if canon(want[k]) != canon(got[k]):
                return f"{k}: {spec_diff(want[k], got[k])}"
        return "its keys in another order"
    return f"{canon(want)[:90]} sent as {canon(got)[:90]}"


def brain_rule(data: dict, memo: dict, requests: list) -> list:
    """L1's Brain rule on one pass of local_dm's client: its questions and state are those of
    Brain's request (the ask's), changed only as sections 5.7, 6 and 9 say. Returns what is
    not (empty when all is)."""
    brain = memo.get("brain")
    if not isinstance(brain, dict):
        return ["no Brain request to compare it with"]
    asked, sent = brain.get("questions") or {}, data.get("questions") or {}
    out = []
    here, shortcuts = getattr(AGENT, "HERE", None), getattr(AGENT, "SHORTCUTS", None) or ()
    for name, q in sent.items():
        if name not in asked:
            out.append(f"{name}: a question Brain didn't ask")
            continue
        want = spec_question(name, asked[name], here, shortcuts)
        if canon(q) != canon(want):
            out.append(f"{name}: {spec_diff(want, q)}")
    mode = (os.environ.get(LOCAL_PREFIX + "REQUESTS") or "").strip().lower()
    full = (os.environ.get(LOCAL_PREFIX + "STATE") or "").strip().lower() == "full"
    want = brain.get("state")
    if mode != "packed" and not full:
        want = spec_state(want, spec_request_kind(asked), list(sent))
    got = data.get("state")
    if canon(got) != canon(want):
        turned = any(x is not requests[-1] and x.get("ask") == memo.get("ask")
                     and x.get("status") == 400 for x in requests)
        if not (turned and canon(got) == canon(spec_trim(want))):
            out.append(f"state: {spec_diff(want, got)}")
    return out


def oracle(data: dict, seed_key: str | None = None) -> tuple[dict, str | None, str]:
    v = REC.variant
    if seed_key is None and ORACLE == "O4":  # one request a time: its place in the run
        seed_key = f"{CUR.case.id if CUR.case else '?'}|{v.name}|send {REC.sends}"
    try:
        answers, hint = oracle_answers(data, ORACLE, v.level, v.refine, seed_key)
        return answers, hint, ORACLE
    except Exception as e:  # the oracle's own mistake: the plain answers, and say so
        answers, _ = oracle_answers(data, "O1", v.level)
        print(f"  oracle failed on {CUR.case.id if CUR.case else '?'}: {type(e).__name__}: {e}",
              file=sys.stderr)
        name = ORACLE if ORACLE in ("O3", "O4") else "O2"
        return answers, None, f"O1 ({name} failed: {type(e).__name__}: {e})"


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
    if lines[0].startswith("GET "):
        return serve_get(sock, lines[0], shown, body)
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    v = REC.variant
    send, REC.sends = REC.sends, REC.sends + 1
    fault = v.faults.get(send)
    if v.refuse_from is not None and send >= v.refuse_from:
        fault = "gone"  # (local L5) the server is gone: this connection breaks, new ones refused
    keys = set(data.get("questions") or {}) if isinstance(data, dict) else set()
    if fault and ">" in fault:  # (local L5) "a>b>c": a, then b and c for its resends (c stays)
        fault, *rest = fault.split(">")
        REC.sticky = (rest, keys, REC.asks)
    elif fault in ("400*", "500*", "badjson*"):  # (local L5) the same for its resends
        REC.sticky = (fault, keys, REC.asks)
    elif (fault is None and REC.sticky is not None and REC.sticky[2] == REC.asks and keys
          and keys <= REC.sticky[1]):
        fault = REC.sticky[0]
        if isinstance(fault, list):  # the next of a chain; its last stays
            fault = fault.pop(0) if len(fault) > 1 else fault[0]
    r = {"i": len(REC.requests), "send": send, "conn": sock.n, "on_conn": sock.served,
         "thread": thread_name(), "t": REC.clock.offset(), "line": lines[0], "headers": shown,
         "len": len(body), "sha256": sha(body), **describe(data, v.bodies), "fault": fault,
         "status": None, "oracle": None, "hint": None, "answer_sha256": None}
    if LOCAL["server"]:  # the ask whose pass this is
        r["ask"] = ctx()[-1]["ask"] if ctx() else None
    REC.requests.append(r)
    if (LOCAL["server"] and LOCAL["kinds"] and isinstance(data, dict) and ctx()
            and r["kind"] != "probe"):  # L1: a pass of local_dm's, against Brain's request
        r["brain"] = brain_rule(data, ctx()[-1], REC.requests)
    sock.served += 1
    if getattr(sock, "dead", False):  # (local L5) the server closed it while it was idle
        r["status"] = "closed (stale keep-alive)"
        return b""
    if fault == "gone":
        r["status"] = "reset (server gone)"
        return b""
    if fault == "badjson*":
        fault = "badjson"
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
    elif fault and fault.rstrip("*").isdigit():  # (local L5) llama-server's own error bodies
        status = int(fault.rstrip("*"))
        payload = json.dumps(llama_error(status, f"{REASONS.get(status, 'Status')} "
                                                 "(check_requests fault)")).encode()
    elif isinstance(data, dict) and LOCAL["server"]:
        status, reply = llama_reply(r, data)
        risky = (reply.get("answers") or {}).get("risky")
        if fault == "bigint" and status == 200 and isinstance(risky, dict):
            # (local L5) a JSON integer too big for a float (a copy: the oracle's memo stays)
            reply = {**reply, "answers": {**reply["answers"], "risky": {**risky,
                                                                        "noul": 10 ** 400}}}
            r["bigint"] = "risky"
        payload = json.dumps(reply).encode()
    elif isinstance(data, dict):
        answers, r["hint"], r["oracle"] = oracle(data)
        reply = {"answers": answers}
        if not on_openrouter_host(headers):
            reply["usage"] = {"input_tokens": 0, "output_tokens": 0}
        status, payload = 200, json.dumps(reply).encode()
    else:
        status, payload = 400, json.dumps({"error": {"message": "not JSON"}}).encode()
    r["status"], r["answer_sha256"] = status, sha(payload)
    if fault == "stale":  # answered; then the server drops the idle connection, silently
        sock.dead = True
    return http_response(status, payload, close=fault == "close")


def serve_get(sock: FakeSock, line: str, shown: list, body: bytes) -> bytes:
    """A GET: /health is 200 {"status":"ok"} (llama-server's, "ok" once the model is loaded),
    anything else 404; faults as for the other requests."""
    v = REC.variant
    send, REC.sends = REC.sends, REC.sends + 1
    fault = v.faults.get(send)
    path = (line.split(" ") + [""])[1].split("?")[0]
    health = path in ("/health", "/v1/health")
    r = {"i": len(REC.requests), "send": send, "conn": sock.n, "on_conn": sock.served,
         "thread": thread_name(), "t": REC.clock.offset(), "line": line, "headers": shown,
         "len": len(body), "sha256": sha(body), "kind": "health" if health else "get",
         "questions": 0, "assets": {}, "body": None, "fault": fault, "status": None,
         "oracle": None, "hint": None, "answer_sha256": None}
    REC.requests.append(r)
    sock.served += 1
    if v.refuse_from is not None and send >= v.refuse_from:
        r["status"] = "reset (server gone)"
        return b""
    took = SLOW_S if fault == "slow" else LAT_HEALTH
    if isinstance(sock.timeout, (int, float)) and took > sock.timeout:
        REC.clock.advance(sock.timeout)
        r["status"] = "timed out"
        return io.BufferedReader(TimedOut())
    REC.clock.advance(took)
    if fault == "reset":
        r["status"] = "reset"
        return b""
    if fault and fault.rstrip("*").isdigit():
        status = int(fault.rstrip("*"))
        message = "Loading model" if status == 503 else f"{REASONS.get(status, 'Status')}"
        payload = json.dumps(llama_error(status, message + " (check_requests fault)")).encode()
    elif health:
        status, payload = 200, b'{"status":"ok"}'
    else:
        status, payload = 404, json.dumps(llama_error(404, "File Not Found")).encode()
    r["status"], r["answer_sha256"] = status, sha(payload)
    return http_response(status, payload, close=fault == "close")


# ---------------------------------------------------------------- the pretend llama-server

LLAMA_TYPES = {400: "invalid_request_error", 401: "authentication_error", 403: "permission_error",
               404: "not_found_error", 500: "server_error", 501: "not_supported_error",
               503: "unavailable_error"}


def llama_error(status: int, message: str) -> dict:
    return {"error": {"code": status, "message": message,
                      "type": LLAMA_TYPES.get(status, "server_error")}}


_COUNT: list = []


def gpt2_tokens(text: str) -> int:
    """GPT-2-proxy tokens of a text (token_counter's, kept per text)."""
    if not _COUNT:
        count, how = token_counter()
        _COUNT[:] = [functools.lru_cache(maxsize=1 << 14)(count), how]
    return _COUNT[0](text)


def llama_codes(keys: list) -> list[str]:
    """The codes of a choice's options (fact 29): the keys themselves if every one is a single
    letter, else A..Z, AA, AB..."""
    if keys and all(isinstance(k, str) and len(k) == 1 and k.isalpha() for k in keys):
        return list(keys)
    return [chr(65 + i) if i < 26 else chr(65 + (i - 26) // 26) + chr(65 + (i - 26) % 26)
            for i in range(len(keys))]


def llama_question(q: dict) -> tuple[str, int, int]:
    """A question as the systemone template writes it after 'QUESTION:\n' (facts 28-32), up to
    its turn markers: (text, answer positions, options). A multiple choice's slot lines after
    the assistant lead are counted in its text."""
    q = q if isinstance(q, dict) else {}
    ins = q.get("instructions")
    ins = ins if isinstance(ins, str) else str(ins)
    t, crit = q.get("type"), q.get("criteria")
    if t == "choice":
        items = (list(crit.items()) if isinstance(crit, dict)
                 else [(k, None) for k in crit] if isinstance(crit, (list, tuple)) else [])
        if q.get("multiple"):
            lines = [f"{json.dumps(str(k))}: {d if d else k}" for k, d in items]
            slots = "".join(f"{json.dumps(str(k))}:\n" for k, _ in items)
            return (ins + "\n\nOptions:\n" + "\n".join(lines)
                    + "\n\nReply with yes or no for each option." + slots, len(items), len(items))
        lines = [f"{c} {d}" if d else f"{c} {str(k).replace('_', ' ')}"
                 for c, (k, d) in zip(llama_codes([k for k, _ in items]), items)]
        return (ins + "\n\nOptions:\n" + "\n".join(lines) + "\n\nReply with the option code only.",
                1, len(items))
    if t == "score":
        levels = list(crit.values()) if isinstance(crit, dict) else list(crit or [])
        return (ins + "\n\n" + "\n".join(f"{i} {x}" for i, x in enumerate(levels))
                + f"\nReply with a single digit 0-{max(0, len(levels) - 1)} only.", 1, len(levels))
    if t in ("box", "boxes"):
        return ins + "\n\nReply with the box.", 5, 0
    desc = q.get("criteria") if isinstance(q.get("criteria"), dict) else None
    extra = (f"\nYes: {desc.get('yes')}\nNo: {desc.get('no')}"
             if desc and (desc.get("yes") is not None or desc.get("no") is not None) else "")
    return ins + "\n\nReply with yes or no only." + extra, 1, 0


def llama_check(data: dict) -> tuple[dict, tuple | None]:
    """What llama-server (d1-2B, -ub 8192) makes of a decision request: (what it did: tokens
    per set, set size; or the error: (status, message))."""
    qs, state = data.get("questions"), data.get("state")
    info = {"tokens": [], "set_size": None, "error": None}

    def fail(status: int, message: str):
        info["error"] = f"{status} {message}"
        return info, (status, message)
    if not isinstance(qs, dict) or not qs:
        return fail(400, '"questions" must be a non-empty object')
    set_size = data.get("set_size")
    if set_size is not None and (isinstance(set_size, bool) or not isinstance(set_size, int)
                                 or set_size < 1):
        return fail(400, '"set_size" must be a whole number from 1')
    if set_size is not None and set_size > LLAMA_SET:
        return fail(400, f'"set_size" {set_size}: d1-2B reads sets of at most {LLAMA_SET} '
                         "(check_requests: --local never sends set_size)")
    pictures = len(data.get("images") or data.get("files") or [])
    names, text, positions = list(qs), [], []
    for name in names:
        q = qs[name] if isinstance(qs[name], dict) else {}
        if not q.get("instructions"):
            return fail(400, f'question "{name}": "instructions" is required')
        if q.get("type") in ("box", "boxes") and pictures != 1:
            return fail(400, "a box or boxes question reads exactly one picture, this request "
                             f"has {pictures}")
        t, pos, n = llama_question(q)
        if q.get("type") == "choice" and n > LLAMA_OPTIONS:
            return fail(400, f"too many options ({n}), this model supports at most "
                             f"{LLAMA_OPTIONS}")
        text.append(t)
        positions.append(pos)
    st = state if isinstance(state, str) else json.dumps(state, indent=2, ensure_ascii=False)
    head = len(LLAMA_HEAD) + gpt2_tokens("user\n" + st + "\n\n\n")
    q_tok = [gpt2_tokens("QUESTION:\n" + t) + gpt2_tokens("\n") + gpt2_tokens("assistant\n")
             + LLAMA_TAIL_SPECIAL for t in text]

    def chunks(size: int) -> list[range]:
        return [range(i, min(i + size, len(names))) for i in range(0, len(names), size)]
    size = set_size or LLAMA_SET
    while size > 1 and any(sum(positions[j] for j in c) > LLAMA_POSITIONS for c in chunks(size)):
        if set_size:
            return fail(400, f"the questions of a set are read at more than {LLAMA_POSITIONS} "
                             'positions, use a smaller "set_size"')
        size -= 1
    if not set_size:
        while size > 1 and any(head + sum(q_tok[j] for j in c) > LLAMA_UB for c in chunks(size)):
            size -= 1
    info["set_size"] = size
    info["tokens"] = [head + sum(q_tok[j] for j in c) for c in chunks(size)]
    for c in chunks(size):
        first = qs[names[c[0]]].get("instructions")
        if isinstance(first, str) and first[:1] in ("\n", "\r"):
            return fail(500, "unexpected layout of the decision prompt")
    big = max(info["tokens"])
    if big > LLAMA_UB:
        return fail(400, f"input ({big} tokens) is too large to process. increase the physical "
                         f"batch size (current batch size: {LLAMA_UB})")
    return info, None


def llama_reply(r: dict, data: dict) -> tuple[int, dict]:
    """llama-server's answer to a decision request: (status, body). Kept in r: "llama"."""
    info, err = llama_check(data)
    r["llama"] = info
    if err and LOCAL["limits"]:
        return err[0], llama_error(*err)
    answers, r["hint"], r["oracle"] = local_answers(data)
    model = data.get("model") if isinstance(data.get("model"), str) else "d1-2b"
    return 200, {"model": model, "answers": answers,
                 "usage": {"input_tokens": sum(info["tokens"]), "output_tokens": 0}}


# ---------------------------------------------------------------- --config local: one answer a key

def ask_memo(jev, state, questions, via: str) -> dict:
    """The oracle's answers to the whole request the agent asks (its questions without boxes,
    as Jev sends them without pictures), made when it asks: every pass of it is answered from
    these, so a question has the same answers in any pass, staged, packed or in one."""
    with ASK_LOCK:
        REC.asks += 1
        n = REC.asks
    qs = {k: v for k, v in (questions or {}).items()
          if not (isinstance(v, dict) and v.get("type") == "box")}
    body = {"model": getattr(jev, "model", None), "state": state, "questions": qs}
    try:
        body = json.loads(json.dumps(body))  # what a server decodes
    except (TypeError, ValueError):
        pass
    seed_key = f"{CUR.case.id if CUR.case else '?'}|{REC.variant.name}|{n}"
    answers, hint, name = oracle(body, seed_key)
    REC.ask_log.append({"ask": n, "via": via, "thread": thread_name(),
                        "t": REC.clock.offset(), "questions": list(body["questions"]),
                        "sees": bool(getattr(jev, "sees", False))})
    return {"ask": n, "answers": answers, "hint": hint, "oracle": name,
            "questions": list(body["questions"]), "seed_key": seed_key,
            "brain": {"state": body["state"], "questions": body["questions"]}}  # L1's Brain rule


def fit_options(answer: dict, q: dict) -> dict:
    """A choice answer given only the options the pass offers (when they are fewer)."""
    crit = q.get("criteria") if isinstance(q, dict) else None
    if (not isinstance(answer, dict) or answer.get("type") != "choice"
            or not isinstance(crit, (dict, list))):
        return answer
    keys = list(crit)
    probs = answer.get("probabilities") or {}
    if list(probs) == keys:
        return answer
    kept = {k: probs.get(k, 0.0) for k in keys}
    total = sum(kept.values())
    if total <= 0:
        return choice_answer(keys, None)
    kept = {k: v / total for k, v in kept.items()}
    pick = max(keys, key=lambda k: kept[k])
    return {"type": "choice", "choice": pick, "confidence": kept[pick], "probabilities": kept}


def local_answers(data: dict) -> tuple[dict, str | None, str]:
    """The answers to one pass: the ask's (ctx()), those of its own questions; a question
    the ask didn't have is answered on the pass, and the oracle name says so."""
    memo = ctx()[-1] if ctx() else None
    qs = data.get("questions") or {}
    if memo is None:
        answers, hint, name = oracle(data, f"{CUR.case.id if CUR.case else '?'}|"
                                           f"{REC.variant.name}|send {REC.sends}")
        return answers, hint, name + " (on the pass)"
    have = memo["answers"]
    out = {n: fit_options(have[n], q) for n, q in qs.items() if n in have}
    rest = {n: q for n, q in qs.items() if n not in have}
    name = memo["oracle"]
    if rest:
        extra, _, _ = oracle({**data, "questions": rest}, memo["seed_key"] + "|pass")
        out.update(extra)
        name += " (on the pass: " + ", ".join(rest) + ")"
    return {n: out[n] for n in qs if n in out}, memo["hint"], name


def agent_callers(limit: int = 4) -> list:
    """The agent.py functions on this thread's stack, innermost first: [function, line]."""
    path = getattr(AGENT, "__file__", None)
    out, f = [], sys._getframe(1)
    while f is not None and len(out) < limit:
        if f.f_code.co_filename == path:
            out.append([f.f_code.co_name, f.f_lineno])
        f = f.f_back
    return out


def closed_read(key, rule, where) -> None:
    """LocalAnswers.on_closed_read (local_dm's test hook): a read of a key closed, or never
    asked, kept for L3 and L4 with its callers in agent.py."""
    memo = ctx()[-1] if ctx() else None
    REC.reads.append({"ask": memo["ask"] if memo else None, "key": str(key), "rule": str(rule),
                      "where": [str(x) for x in where], "callers": agent_callers()})


def local_setup(run, agent, sees: bool) -> dict:
    """--config local, in the recording's process. The pretend server is llama-server. With the
    tree's local_dm.py the client run_case makes is wrapped as agent.main --local wraps its
    own: local_dm.client(TimedJev(key), vars(agent), wait=False). Every ask is answered per key
    (ask_memo); the closed reads, the waits for a yes, the chains and the step log's outcomes
    are kept for L3 and L4. Returns what it did, for the meta."""
    LOCAL["server"] = True
    if hasattr(run, "NoPlanner"):
        run.NoPlanner = lambda: None  # goals need OpenRouter: --local has no planner
    timed = LOCAL["timed"] = run.TimedJev
    ask0 = timed.ask

    def timed_ask(self, state, questions, images=None):  # the single request ("one")
        memo = ask_memo(self, state, questions, "one")
        ctx().append(memo)
        try:
            return ask0(self, state, questions, images)
        finally:
            ctx().pop()
    timed.ask = timed_ask
    pending0 = agent.Pending.__init__

    def pending(self, *a, **k):
        pending0(self, *a, **k)
        REC.pendings.append({"ask": REC.asks, "action": self.action, "target": self.target,
                             "finishes": self.finishes, "need": self.need})
    agent.Pending.__init__ = pending
    then0 = agent.Brain.then_step

    def then_step(self, a, way, *rest, **k):
        out = then0(self, a, way, *rest, **k)
        REC.chains.append({"ask": REC.asks, "way": way,
                           "step": None if out is None else [str(out[0]), str(out[-1])]})
        return out
    agent.Brain.then_step = then_step
    save0 = run.NoLog.save

    def save(self, *a, **k):
        record = a[0] if a else k.get("record")
        if isinstance(record, dict):
            got = {n: str(record[n]) for n in ("decision", "did", "result") if n in record}
            if got:
                REC.outcomes.append({"ask": REC.asks, **got})
        return save0(self, *a, **k)
    run.NoLog.save = save
    info = {"local_dm": None, "client": "run_case's own (no local_dm.py)", "requests": None,
            "here": getattr(agent, "HERE", None),
            "shortcuts": sorted(map(str, getattr(agent, "SHORTCUTS", None) or ()))}
    mod = LOCAL_DM
    if mod is None:
        LOCAL["warnings"].append("the tree has no local_dm.py: run_case's own client")
        return info
    settings = mod.Settings.from_env()
    info.update({"local_dm": file_sha(mod.__file__), "requests": settings.requests,
                 "settings": dataclasses.asdict(settings) if dataclasses.is_dataclass(settings)
                 else str(settings)})
    if getattr(run, "LOCAL", None):
        LOCAL["warnings"].append("run.LOCAL is set: run_case would wrap the client twice")

    def client(key: str):  # run_case's TimedJev(key)
        jev = mod.client(timed(key), vars(agent), wait=False)
        server = getattr(jev, "server", None)
        if server is not None and all(server is not s for s in REC.servers):
            REC.servers.append(server)
        return jev
    run.TimedJev = client
    info["client"] = ("local_dm.client(TimedJev(key), vars(agent), wait=False)"
                      + (": TimedJev itself (requests one or pictures)"
                         if settings.requests == "one" or sees else ": LocalDM"))
    LOCAL["kinds"] = settings.requests != "one" and not sees
    dm_ask0 = mod.LocalDM.ask

    def dm_ask(self, state, questions, images=None):
        memo = ask_memo(self, state, questions, getattr(self.settings, "requests", "?"))
        ctx().append(memo)
        try:
            answers = dm_ask0(self, state, questions, images)
        finally:
            ctx().pop()
        REC.memos[id(answers)] = (answers, memo)
        return answers
    mod.LocalDM.ask = dm_ask
    for name in ("get", "__getitem__", "__contains__"):
        read0 = getattr(mod.LocalAnswers, name)

        def read(self, key, *a, _read0=read0):
            m = REC.memos.get(id(self))
            if m is None or m[0] is not self:
                return _read0(self, key, *a)
            ctx().append(m[1])
            try:
                return _read0(self, key, *a)
            finally:
                ctx().pop()
        setattr(mod.LocalAnswers, name, read)
    mod.LocalAnswers.on_closed_read = staticmethod(closed_read)
    run_pass0 = mod.LocalServer.run_pass

    def run_pass(self, p, *a, **k):  # a planned pass, with the estimate pack() used (L2)
        REC.planned.append({"kind": getattr(p, "kind", None), "keys": list(getattr(p, "keys", ())),
                            "est": getattr(p, "est", None)})
        return run_pass0(self, p, *a, **k)
    mod.LocalServer.run_pass = run_pass
    return info


def shares_of(answer) -> dict:
    probs = answer.get("probabilities") if isinstance(answer, dict) else None
    return {str(k): v for k, v in probs.items()} if isinstance(probs, dict) else {}


def local_record() -> dict:
    """What the local client did in this run (L3, L4, L5): per ask, its plan's stages, what
    was fetched or closed and the raw shares of the side keys; the closed reads; the waits for
    a yes, chains and outcomes."""
    asks = []
    for answers, memo in sorted(REC.memos.values(), key=lambda m: m[1]["ask"]):
        plan = getattr(answers, "plan", None)
        snap = answers.snapshot() if hasattr(answers, "snapshot") else dict(answers)
        closed = answers.closed() if hasattr(answers, "closed") else {}
        pend = answers.pending() if hasattr(answers, "pending") else set()
        order = list(getattr(plan, "order", []) or [])
        have = memo["answers"]
        r, g = shares_of(have.get("action")), shares_of(have.get("get_to"))
        risky = snap.get("risky")
        asks.append({
            "ask": memo["ask"], "kind": getattr(plan, "kind", None),
            "stages": list(getattr(plan, "stages", []) or []), "asked": len(memo["questions"]),
            "fetched": [k for k in order if k in snap],
            "closed": {k: str(v) for k, v in closed.items()},
            "missing": [k for k in order if k not in snap and k not in closed
                        and k not in pend],  # sent, and not answered (or dropped)
            "unread": sorted(pend),          # never needed: never sent
            "moving": bool(getattr(plan, "moving", False)),
            "unknown": sorted(getattr(plan, "unknown", ()) or ()),
            "unknown_actions": sorted(getattr(plan, "unknown_actions", ()) or ()),
            "side": {"shortcut": r.get("shortcut"), "system_key": r.get("system_key"),
                     "menu_command": r.get("menu_command"),
                     "switch_app_then_act": g.get("switch_app_then_act")},
            "action_without_risky": "action" in snap and not (
                isinstance(risky, dict) and risky.get("type") == "noul"
                and isinstance(risky.get("noul"), (int, float))
                and not isinstance(risky.get("noul"), bool))})
    passes = [{k: e.get(k) for k in ("kind", "retry", "keys", "est", "served", "status",
                                      "strict", "thread")}
              for server in REC.servers for e in getattr(server, "passes", None) or []]
    return {"asks": asks, "ask_log": REC.ask_log, "reads": REC.reads, "pendings": REC.pendings,
            "chains": REC.chains, "outcomes": REC.outcomes,
            "planned": REC.planned,  # the passes as planned, with pack()'s estimates (L2)
            "passes": passes}  # the client's log: every request, est at the ratio when sent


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
    return json.loads(json.dumps(out, default=plain_str))


def plain_str(x) -> str:
    """str(x) without the object's address (a LocalDM's server and rules)."""
    return re.sub(r" at 0x[0-9a-fA-F]+", "", str(x))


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
    if pick not in options:  # (`teach`: the stand-in's user isn't teaching it anything)
        pick = "none" if {"show", "none"} <= set(options) else options[0]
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


O3_ACTION, O3_RUNNER_UP, O3_DETAIL = 0.45, 0.40, 0.6  # O3's near tie


def o3_choice(name: str, opts: list, pick) -> dict:
    """O3: the action at 0.45 against a runner-up (the first option, O1's, else the second) at
    0.40, the rest sharing 0.15; any other choice: the expected option at 0.6, the rest
    sharing 0.4."""
    if len(opts) < 2:
        return choice_answer(opts, pick)
    pick = pick if pick in opts else ("none" if name == "teach" else opts[0])
    if name == "action":
        runner = opts[0] if pick != opts[0] else opts[1]
        rest = [o for o in opts if o not in (pick, runner)]
        top, second = O3_ACTION, O3_RUNNER_UP
        left = 1.0 - top - second
        if not rest:  # two options: the 0.15 goes to them in proportion
            top, second = top / (top + second), second / (top + second)
        probs = {o: top if o == pick else second if o == runner else left / len(rest)
                 for o in opts}
    else:
        probs = {o: O3_DETAIL if o == pick else (1.0 - O3_DETAIL) / (len(opts) - 1)
                 for o in opts}
    return {"type": "choice", "choice": pick, "confidence": probs[pick], "probabilities": probs}


def o4_shares(rng: random.Random, n: int) -> list[float]:
    """Dirichlet(0.5) over n options."""
    xs = [rng.gammavariate(0.5, 1.0) for _ in range(n)]
    total = sum(xs)
    return [x / total for x in xs] if total > 0 else [1.0 / n] * n


def o4_answer(t, opts: list, name: str, seed_key: str) -> dict | None:
    """O4: a choice or score from Dirichlet(0.5) over its options, a yes/no from U(0, 1), each
    seeded by the question and seed_key (scenario, variant, request) and --seed."""
    rng = random.Random(f"O4|{seed_key}|{name}|{SEED}")
    if t == "noul":
        return {"type": "noul", "noul": rng.random()}
    if t == "choice":
        if not opts:
            return choice_answer(opts, None)
        ps = o4_shares(rng, len(opts))
        probs = dict(zip(opts, ps))
        pick = max(opts, key=lambda o: probs[o])
        return {"type": "choice", "choice": pick, "confidence": probs[pick],
                "probabilities": probs}
    if t == "score":
        n = max(1, len(opts))
        ps = o4_shares(rng, n)
        best = max(range(n), key=lambda k: ps[k])
        return {"type": "score", "score": best,
                "probabilities": {str(k): ps[k] for k in range(n)}}
    return None


def oracle_answers(body: dict, mode: str, level: float | None = None,
                   refine: bool = False, seed_key: str | None = None) -> tuple[dict, str | None]:
    """The answers to every question of a request, and the expected step they came from.
    `level`: the level sweep's; `refine`: a look request's target is answered none, with a
    tiny box on the expected thing (and target_visible yes), so that the agent refines it.
    O3 and O4 (with `seed_key`) as the docstring at the top says; the level sweep is O1's and
    O2's."""
    qs = body.get("questions") or {}
    pics = body.get("assets") or {}
    plan = o2_plan(body) if mode in ("O2", "O3") else Plan()
    out = {}
    for name, q in qs.items():
        t = (q or {}).get("type")
        crit = (q or {}).get("criteria")
        opts = list(crit) if isinstance(crit, (dict, list)) else []
        if mode == "O4" and t in ("noul", "choice", "score"):
            out[name] = o4_answer(t, opts, name, seed_key or "")
        elif mode == "O3" and t == "choice":
            out[name] = o3_choice(name, opts, plan.choices.get(name))
        elif t == "noul":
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
    ch.setdefault("select_place", "none")  # what it selects is named by its line
    ch.setdefault("select_sentence", "none")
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


def no_latency() -> None:
    """--no-latency (L3): the pretend server takes no time, so that one, packed and staged see
    the same clock."""
    global LAT_BASE, LAT_PER_MB, LAT_HEALTH
    LAT_CONNECT.update({k: 0.0 for k in LAT_CONNECT})
    LAT_BASE = LAT_PER_MB = LAT_HEALTH = 0.0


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
    if LOCAL["server"]:
        rec["local"] = local_record()
    f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    if not LOCAL["server"] and "local_dm" in sys.modules:  # the Jev path never imports it
        raise SystemExit(f"local_dm was imported in a {CONFIG[0]} run ({case.id}, {v.name}): the "
                         "Jev path must never import it")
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
    p.add_argument("--oracle", choices=ORACLES, default="O2")
    p.add_argument("--variants", required=True)
    p.add_argument("--level-every", type=int, default=4)
    p.add_argument("--scenarios-sha", required=True)
    p.add_argument("--only", nargs="*")
    p.add_argument("--big", action="store_true")
    p.add_argument("--seed", type=int)
    p.add_argument("--no-latency", action="store_true")
    args = p.parse_args(argv)
    variants = parse_variants(args.variants)
    macos = f"{platform.mac_ver()[0]} {platform.machine()}"
    screens_sum = screens_digest()
    protect()
    tree = os.path.realpath(args.tree)
    local = args.config == "local"
    local_warnings = import_tree(tree, with_run=True, local=local)
    run, agent, decide, mac = RUN, AGENT, DECIDE, MAC
    global ORACLE, SEED
    ORACLE, SEED, CONFIG[0] = args.oracle, args.seed or 0, args.config
    if args.no_latency:
        no_latency()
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
    local_info = local_setup(run, agent, bool(jev.get("sees"))) if local else None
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
                    if (k.startswith(CLEAN_PREFIXES) and not k.startswith(LOCAL_PREFIX))
                    or k in ("PYTHONHASHSEED", "TZ")},
            "jev": jev, "key": "test-key (dummy)" if key == KEY else (key or "none"),
            "api_key_calls": api_key_calls, "screens_dir": SCREENS, "screens": screens_sum,
            "screens_loaded": len(screens), "cases": len(cases), "only": args.only or None,
            "python": sys.version.split()[0], "macos": macos, "clock_start": CLOCK_START,
            "mac_stubbed": len(stubbed), "warnings": warnings}
    local_env = {k: v for k, v in sorted(os.environ.items()) if k.startswith(LOCAL_PREFIX)}
    if local_env:  # (only noted by compare)
        meta["local_env"] = local_env
    if args.oracle == "O4" or args.seed is not None:
        meta["seed"] = SEED
    if local:
        meta["local"] = {**local_info, "server": "llama-server (d1-2B, -ub 8192)",
                         "kinds": LOCAL["kinds"]}
        meta["warnings"] += local_warnings + LOCAL["warnings"]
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
    local = "--local" in probe_argv  # main imports local_dm itself: here first, for the clock
    import_tree(os.path.realpath(args.tree), with_run=False, local=local)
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
    if not local and "local_dm" in sys.modules:  # (only when it happens: records stay as they were)
        out["error"] = "local_dm was imported without --local: the Jev path must never import it"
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
              "macos", "clock_start", "only", "seed")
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


def skipped_probe(name: str, ra: dict, rb: dict) -> int:
    """A probe --skip left out (one whose --local changed on purpose), against FINAL_DESIGN
    11.2 J1: it ends as in A, and its requests are A's, after one GET /health exactly when
    B's client is local_dm's (a staged or packed --local), with no health check otherwise
    (pictures on, or SKYDIVE_LOCAL_REQUESTS=one). Prints one line; 1 if not so."""
    ka = [r.get("kind") for r in ra.get("requests") or []]
    kb = [r.get("kind") for r in rb.get("requests") or []]
    local = "server" in (rb.get("jev") or {}) and "settings" in (rb.get("jev") or {})
    wrong = []
    if ra.get("ended") != rb.get("ended"):
        wrong.append(f"ended {rb.get('ended')!r}, {ra.get('ended')!r} in A")
    if kb != (["health"] + ka if local else ka):
        wrong.append(f"requests {kb} with {'a local_dm' if local else 'no local_dm'} client, "
                     f"{ka} in A")
    print(f"  {'ok  ' if not wrong else 'UNEXPECTED'} {name}: " + ("; ".join(wrong) if wrong else
          f"ended {rb.get('ended')!r} as in A; " + (
              "one GET /health, then A's requests (local_dm's client)" if local else
              "A's requests, no health check (no local_dm client)")))
    return 1 if wrong else 0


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
    for k in ("local_env", "local"):  # the SKYDIVE_LOCAL_ settings and the local client
        if ma.get(k) != mb.get(k):
            print(f"note: {k} is {short(ma.get(k), 80)} in A, {short(mb.get(k), 80)} in B")
    skip = [re.compile(x) for x in getattr(args, "skip", None) or []]
    if skip:
        left = [k for k in sorted(set(a) | set(b)) if any(x.search(k) for x in skip)]
        print(f"note: --skip left out {len(left)} runs and probes"
              + (f": {', '.join(left[:8])}{' ...' if len(left) > 8 else ''}" if left else ""))
        for k in left:
            ra, rb = a.pop(k, None), b.pop(k, None)
            if ra is not None and rb is not None and "probe" in ra:
                bad += skipped_probe(k, ra, rb)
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

# ================================================================ local (FINAL_DESIGN 11.3)

L3_MODES = ("one", "packed", "staged")
# a side key local_dm closes when its raw share is under EPSILON: what that share is, and the
# bound section 5.8 gives for what it can change
SIDE = {"shortcut": (("action", "shortcut"), "the dead-rule rescale of the other actions is off "
                     "by at most 1/(1 - 0.05) = 1.053x (next to a dead system_key too), and the "
                     "chosen action's confidence up to 1.053x lower (a step at [0.15, 0.158) may "
                     "stop below NOT_SURE)"),
        "system_key": (("action", "system_key"), "the dead-rule rescale (system_key is fetched "
                       "whenever its share is above 0)"),
        "menu_k": (("action", "menu_command"), "an ACTING share under 0.05 may move (menu "
                   "commands as a way to get there)"),
        "app": (("get_to", "switch_app_then_act"), "away() can differ only with W in "
                "[0.5, 0.55)")}
SIDE_KEY = {"shortcut": "shortcut", "system_key": "system_key", "app": "app"}
# Appendix A: who reads each key (agent.py functions)
L4_READERS = {
    "finished": "hear", "has_command": "hear", "continues_last": "hear", "reply": "hear",
    "split_*": "hear", "corrects_*": "hear",
    "action": "action_probs leans_to then_step", "risky": "run then_step",
    "get_to": "away run", "steps_needed": "needed steps_p run", "one_more": "needed steps_p run",
    "last_step": "finishes", "command_done": "run",
    "target": "support plan locate scroll leans_to run", "drop_target": "drag_from support plan",
    "at_pointer": "plan", "select_from": "support plan picked_line", "select_to": "support plan picked_line",
    "select_part": "support plan picked_line", "select_place": "by_place further_down",
    "select_sentence": "plan",
    "text": "support best_sum plan then_step",
    "browser": "support best_sum plan then_step",
    "menu_*": "support menu_choice action_probs then_step",
    "shortcut": "support action_probs gets_there then_step", "times": "times",
    "system_key": "support action_probs", "app": "away support then_step",
    "folder": "support plan", "scroll_direction": "support plan", "scroll_amount": "support plan",
    "scroll_to": "plan",
    "scroll_part": "leans_to_look", "target_box": "plan", "target_visible": "plan",
    "select_start": "pick_words _pick_words", "select_end": "pick_words _pick_words"}
HELPERS = {"top", "<lambda>", "<genexpr>", "<listcomp>", "<dictcomp>", "<setcomp>"}
CLOSED_RULES = ("no contender needs it", "command done")  # local_dm's NOT_NEEDED, DONE_CLOSED


def l4_family(key: str) -> str:
    if key.startswith("menu_") and key[5:].isdigit():
        return "menu_*"
    for p in ("split_", "corrects_"):
        if key.startswith(p):
            return p + "*"
    return key


def l4_caller(callers: list) -> str | None:
    """The agent.py function that reads (helpers such as top() left out)."""
    return next((c[0] for c in callers or [] if c[0] not in HELPERS), None)


def side_of(key: str) -> str | None:
    if key.startswith("menu_") and key[5:].isdigit():
        return "menu_k"
    return SIDE_KEY.get(key)


class Checks:
    """PASS / WARN / FAIL lines of the local checks."""

    def __init__(self):
        self.fails: Counter = Counter()
        self.warns: Counter = Counter()
        self.shown: Counter = Counter()

    def fail(self, check: str, msg: str, limit: int = 12) -> None:
        self.fails[check] += 1
        self.shown[(check, "fail")] += 1  # counted apart: warnings never hide a failure
        if self.shown[(check, "fail")] <= limit:
            print(f"  FAIL {check}: {msg}")

    def warn(self, check: str, msg: str, limit: int = 12) -> None:
        self.warns[check] += 1
        self.shown[check] += 1
        if self.shown[check] <= limit:
            print(f"  WARN {check}: {msg}")

    def note(self, check: str, msg: str) -> None:
        print(f"  {check}: {msg}")

    def verdict(self, check: str) -> str:
        if self.fails[check]:
            return f"FAIL ({self.fails[check]})"
        return f"PASS{f' with {self.warns[check]} warnings' if self.warns[check] else ''}"


def setup_local_child(tree: str, latency: bool = True) -> tuple:
    """A local child's process, as child() sets up --config local: (key, sees, screens loaded
    lazily by the caller)."""
    protect()
    warnings = import_tree(tree, with_run=True, local=True)
    run, agent, decide, mac = RUN, AGENT, DECIDE, MAC
    CONFIG[0] = "local"
    if not latency:
        no_latency()
    install_transport(decide, KEY)
    run.SCREENS = SCREENS
    block_mac(mac)
    agent.threading = ThreadingShim()
    if hasattr(agent, "Future"):
        agent.Future = TimedFuture
    wrap(run, agent)
    set_clocks(REC.clock)
    key = decide.api_key(decide.URL)
    sees = bool(decide.Jev(key).sees)
    info = local_setup(run, agent, sees)
    return key, sees, info, warnings


def pick_cases(run, only) -> list:
    cases = sorted(run.CASES, key=lambda c: c.id)
    if only:
        cases = [c for c in cases if c.id in only or c.group in only]
    return cases


def short_why(why: str, n: int = 300) -> str:
    """A verdict's reason in at most about n characters: a traceback by its last lines (where
    it went wrong), anything else by its start."""
    why = why or ""
    if len(why) <= n:
        return why
    if why.startswith("Traceback"):
        return "... " + why[-n:]
    return why[:n]


def compact_run(case, mode: str, rep: dict, lean: bool = False) -> dict:
    """What L3 and L5 compare of one run (`lean`, L3: only what it compares and explains)."""
    lr = local_record()
    acts = [action_dict(a) for a in (getattr(CUR.fake, "actions", None) or [])]
    reqs = [{"send": r["send"], "kind": r.get("kind"), "ask": r.get("ask"),
             "status": r.get("status"), "fault": r.get("fault"), "thread": r.get("thread"),
             "keys": list((r.get("body") or {}).get("questions") or {}),
             "error": (r.get("llama") or {}).get("error"),
             **({"bigint": r["bigint"]} if r.get("bigint") else {})} for r in REC.requests]
    reads = [{"ask": x["ask"], "key": x["key"], "rule": x["rule"],
              "caller": l4_caller(x["callers"])} for x in lr["reads"]]
    asks = [{k: a[k] for k in ("ask", "kind", "side", "moving", "closed", "missing",
                                "action_without_risky", "unknown", "unknown_actions")}
            for a in lr["asks"]]
    if lean:
        reqs = [r for r in reqs if r["status"] != 200]
        reads = [x for x in reads if x["rule"] in CLOSED_RULES and side_of(x["key"])]
        asks = [{"ask": a["ask"], "side": a["side"], "missing": a["missing"]} for a in asks
                if a["missing"] or any(v for v in a["side"].values())]
    out = {"id": case.id, "mode": mode, "verdict": rep.get("verdict"),
           "why": short_why(norm_why(rep.get("why"))), "acts": acts,
           "pendings": lr["pendings"], "chains": lr["chains"], "outcomes": lr["outcomes"],
           "reads": reads, "asks": asks, "requests": reqs}
    if not lean:
        out["transcript"] = rep.get("transcript")
    return out


def l3_child(argv: list) -> int:
    """L3 in one process: every scenario, for each (oracle, seed) given, run one, packed and
    staged, with no server latency; one compact record a run."""
    p = argparse.ArgumentParser(prog="check_requests.py _l3")
    p.add_argument("tree")
    p.add_argument("out")
    p.add_argument("--combos", required=True, help="O2:0,O4:3,...")
    p.add_argument("--only", nargs="*")
    args = p.parse_args(argv)
    global ORACLE, SEED
    key, sees, info, warnings = setup_local_child(os.path.realpath(args.tree), latency=False)
    run = RUN
    cases = pick_cases(run, args.only)
    screens = {name: run.load_screen(name) for name in sorted(run.SCREEN_INFO)}
    combos = [(c.split(":")[0], int(c.split(":")[1])) for c in args.combos.split(",")]
    t0 = time.time()
    with open(args.out, "w") as f:
        f.write(json.dumps({"_meta": {"local": info, "warnings": warnings + LOCAL["warnings"],
                                      "combos": combos, "cases": len(cases)}}) + "\n")
        for oracle, seed in combos:
            ORACLE, SEED = oracle, seed
            for mode in L3_MODES:
                os.environ[LOCAL_PREFIX + "REQUESTS"] = mode
                LOCAL["kinds"] = mode != "one" and not sees
                LOCAL["limits"] = mode != "one"  # one: every answer, the Jev world
                for case in cases:
                    REC.reset(Variant("main"))
                    set_clocks(REC.clock)
                    rep = run.run_case(case, screens, None, key)
                    rec = compact_run(case, mode, rep, lean=True)
                    rec.update({"oracle": oracle, "seed": seed})
                    f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
            print(f"  {oracle}:{seed} done, {time.time() - t0:.0f}s", file=sys.stderr, flush=True)
    return 0


# ---------------------------------------------------------------- L2, other scripts (_l2w)

# words to write synthetic screens in: GPT-2 reads about 2 tokens a common Chinese character,
# 2.75 a rare one, 1.2 a kana, 2.6 a Korean syllable, 1.2 a Cyrillic letter, 2.2 an emoji
L2W_ZH = ("的一是在不了有和人这中大为上个国我以要他时来用们生到作地于出就分对成会可主发年动同工"
          "也能下过子说产种面而方后多定行学法所民得经十三之进着等部度家电力里如水化高自二理起小物")
L2W_RARE = "".join(chr(c) for c in range(0x4E00, 0x9FFF, 97))
L2W_JA = "これはテストですカタカナひらがなのぶんしょうをよみますファイル編集表示ウインドウヘルプ"
L2W_KO = "안녕하세요이것은시험입니다한국어문장을읽습니다파일편집보기창도움말"
L2W_RU = "Привет это проверка русского текста на экране и в меню Файл Правка Вид Окно Справка"
L2W_EMOJI = "😀🎉🚀👍🔥✨📁📂⭐❤✅❌⚠👀🙏💬📎🔗"
L2W_EN = "budget review notes travel plans receipts invoice draft summary agenda meeting photos"
L2W_SCRIPTS = ("zh", "zh rare", "ja", "ko", "ru", "emoji", "en")
L2W_SIZES = ((20, 30, 80), (40, 40, 120), (60, 60, 160))  # lines of text, elements, menu commands
L2W_SPREAD = ("click", "type_text", "menu_command", "open_app", "shortcut", "drag", "scroll",
              "select_text")  # the actions of the "spread" answer, a share each


def l2w_text(r: random.Random, script: str, a: int, b: int) -> str:
    n = r.randint(a, b)
    if script == "zh":
        return "".join(r.choice(L2W_ZH) for _ in range(n))
    if script == "zh rare":
        return "".join(r.choice(L2W_ZH if r.random() < 0.7 else L2W_RARE) for _ in range(n))
    if script == "ja":
        return "".join(r.choice(L2W_JA) for _ in range(n))
    if script == "ko":
        return "".join(r.choice(L2W_KO) for _ in range(n))
    words = (L2W_RU if script == "ru" else L2W_EN).split()
    if script == "emoji":
        return " ".join(r.choice(words) + (r.choice(L2W_EMOJI) if r.random() < 0.5 else "")
                        for _ in range(max(1, n // 5)))
    return " ".join(r.choice(words) for _ in range(max(1, n // 6)))


def l2w_shot(r: random.Random, mac, script: str, n_lines: int, n_els: int, n_menus: int):
    els = [mac.Element(r.choice(["button", "link", "tab", "item"]), l2w_text(r, script, 2, 8),
                       0.01 + (i % 10) * 0.09, 0.02 + (i // 10) * 0.04,
                       0.08 + (i % 10) * 0.09, 0.05 + (i // 10) * 0.04) for i in range(n_els)]
    lines = [mac.TextLine(l2w_text(r, script, 15, 40), 0.30, 0.40 + i * 0.006, 0.70,
                          0.404 + i * 0.006, []) for i in range(n_lines)]
    menus = [mac.MenuItem(f"{l2w_text(r, script, 2, 3)} > {l2w_text(r, script, 2, 6)}", "")
             for _ in range(n_menus)]
    shot = mac.Shot(full=None, jpeg_b64="", width=0, height=0, bounds=(0, 0, 1, 1),
                    elements=els, lines=lines, menus=menus, app="Safari")
    shot.context = {"window_title": l2w_text(r, script, 8, 16)}
    return shot


def l2w_answer(qs: dict, how: str) -> dict:
    """The action and risky answers D1 and D2 are planned on: "click" (one clear action) or
    "spread" (eight actions alike, so most details are fetched)."""
    acts = list((qs.get("action") or {}).get("criteria") or {})
    if how == "click":
        probs = {x: (0.3 if x == "click" else 0.7 / max(1, len(acts) - 1)) for x in acts}
    else:
        n = len([x for x in L2W_SPREAD if x in acts])
        probs = {x: (1.0 / n if x in L2W_SPREAD else 0.0) for x in acts}
    best = max(probs, key=probs.get)
    return {"action": {"type": "choice", "choice": best, "confidence": probs[best],
                       "probabilities": probs}, "risky": {"type": "noul", "noul": 0.1}}


def l2w_child(argv: list) -> int:
    """L2 in other scripts: synthetic screens whose words are Chinese, rarer Chinese, Japanese,
    Korean, Russian, English with emoji or English, each at three sizes; Brain's requests for a
    listen and a later step on them (built, not sent: Brain.ask(send=False), no pictures),
    planned by the tree's local_dm, staged (G or C, A, D1 and D2, on two answers) and packed.
    Each pass is put to the pretend llama-server (llama_check, GPT-2 proxy)."""
    p = argparse.ArgumentParser(prog="check_requests.py _l2w")
    p.add_argument("tree")
    p.add_argument("out")
    args = p.parse_args(argv)
    protect()
    tree = os.path.realpath(args.tree)
    import_tree(tree, with_run=False, local=True)
    agent, decide, mac, ldm = AGENT, DECIDE, MAC, LOCAL_DM
    block_mac(mac)
    rules = ldm.Rules(vars(agent))
    apps = ["Notes", "Mail", "Safari", "TextEdit", "Finder"]

    class Env:  # what Brain reads of the Mac to build a request
        @staticmethod
        def installed_apps(limit: int = 250) -> list:
            return apps[:limit]

        @staticmethod
        def running_apps() -> list:
            return apps[:3]

        @staticmethod
        def pointer(shot):
            return None

    class NoLog:
        dir = None

        def save(self, *a, **k):
            pass

        def flush(self):
            pass

    rows = []
    for script in L2W_SCRIPTS:
        for size in L2W_SIZES:
            r = random.Random(f"L2W|{script}|{size}")
            shot = l2w_shot(r, mac, script, *size)
            brain = agent.Brain(decide.Jev("", "http://127.0.0.1:9/v1/decisions", "d1-2b"),
                                NoLog(), env=Env())
            for steps in ([], ["click a button"]):
                state, qs = brain.ask("open the third link and type hello", shot, steps,
                                      listen=not steps, look=False, send=False)[:2]
                for mode, how in (("staged", "click"), ("staged", "spread"), ("packed", None)):
                    settings = ldm.Settings.from_env({LOCAL_PREFIX + "REQUESTS": mode})
                    plan = ldm.Plan(ldm.request_kind(qs), state, qs, rules, settings)
                    passes = plan.eager_stage()
                    if mode == "staged":
                        for _ in range(3):  # A (or A'), then D1 and D2 on the answer
                            passes += plan.next_stage("target", l2w_answer(qs, how))[0]
                    for x in passes:
                        info, err = llama_check({"state": x.state, "questions": x.questions})
                        rows.append({"script": script, "size": list(size), "step": len(steps),
                                     "mode": mode, "answer": how, "kind": x.kind,
                                     "keys": list(x.keys), "est": x.est,
                                     "budget": settings.budget, "tokens": info["tokens"],
                                     "error": err and f"{err[0]} {err[1]}"})
    with open(args.out, "w") as f:
        json.dump({"rows": rows}, f, ensure_ascii=False)
    return 0


def eval_l2w(chk: Checks, path: str) -> None:
    """A pass planned within the budget fits llama-server: one set, no error, at most -ub
    tokens; a pass planned over it holds one question or the action and risky pair."""
    with open(path) as f:
        rows = json.load(f)["rows"]
    by = Counter()
    for x in rows:
        where = (f"{x['script']} {'/'.join(map(str, x['size']))} "
                 f"{'later' if x['step'] else 'listen'} {x['mode']}"
                 + (f" ({x['answer']})" if x["answer"] else "") + f" {x['kind']} pass")
        toks = x["tokens"] or []
        within = x["est"] <= x["budget"]
        by[(x["script"], "passes")] += 1
        if within and (x["error"] or len(toks) > 1 or max(toks or [0]) > LLAMA_UB):
            by[(x["script"], "bad")] += 1
            chk.fail("L2", f"{where} planned at {x['est']} estimated tokens (within "
                           f"{x['budget']}), but llama-server "
                           + (x["error"] if x["error"] else f"splits it {toks}"))
        elif not within and not (len(x["keys"]) == 1 or set(x["keys"]) == set(PAIR)):
            by[(x["script"], "bad")] += 1
            chk.fail("L2", f"{where} planned at {x['est']} estimated tokens (over "
                           f"{x['budget']}) with {len(x['keys'])} questions")
        elif not within:
            by[(x["script"], "over")] += 1
    chk.note("L2", "other scripts (" + ", ".join(L2W_SCRIPTS) + "): " + "; ".join(
        f"{s} {by[(s, 'passes')]} passes" + (f", {by[(s, 'over')]} single questions planned "
                                             "over the budget" if by[(s, 'over')] else "")
        + (f", {by[(s, 'bad')]} that don't fit" if by[(s, 'bad')] else "")
        for s in L2W_SCRIPTS) + f"; {sum(by[(s, 'bad')] for s in L2W_SCRIPTS)} that don't fit")


# ---------------------------------------------------------------- L3, random answers (_l3p)

L3P_N = 20000  # random requests of each kind (a later step's, a first step's, a listen's)
L3E_N = 2000  # random requests of each kind in each of L3's three parts at the default eps
L4C_N = 300  # random requests of each kind whose answers L4 copies
# what agent.Brain.plan reads of the answers to carry out an action (with drag_from, times,
# locate, menu_choice and best_sum): choose() must hand it the same answers in every pass
PLAN_READS = {
    "click": ("target", "target_box", "target_visible"),
    "double_click": ("target", "target_box", "target_visible"),
    "right_click": ("target", "target_box", "target_visible"),
    "move_mouse": ("target", "target_box", "target_visible"),
    "drag": ("target", "drop_target", "at_pointer", "target_box", "target_visible"),
    "select_text": ("select_from", "select_to", "select_part", "select_place",
                    "select_sentence", "target", "target_box", "target_visible"),
    "scroll": ("scroll_direction", "scroll_amount", "scroll_to", "times", "target", "at_pointer",
               "target_box", "target_visible"),
    "nudge_mouse": ("scroll_direction", "times", "target_box", "target_visible"),
    "type_text": ("text", "browser"), "go_to_website": ("text", "browser"),
    "web_search": ("text", "browser"), "calculate": ("text",), "open_app": ("app",),
    "open_folder": ("folder",), "shortcut": ("shortcut", "times"),
    "system_key": ("system_key", "times"), "menu_command": ("menu_*",), "done": (),
    "unclear": ()}


def l3p_request(rng: random.Random, agent, mac, kind: str) -> tuple:
    """A random request for one step, with every detail question Brain may ask: (questions,
    the answers to all of them, its shot with some menus, the steps before it)."""
    def dirichlet(n: int) -> list:
        alpha = rng.choice((0.1, 0.3, 1.0))  # one clear answer, or spread
        xs = [rng.gammavariate(alpha, 1.0) for _ in range(n)]
        t = sum(xs)
        return [x / t for x in xs] if t > 0 else [1.0 / n] * n

    def pick(opts: list) -> dict:
        probs = dict(zip(opts, dirichlet(len(opts))))
        best = max(opts, key=lambda o: probs[o])
        return {"type": "choice", "choice": best, "confidence": probs[best],
                "probabilities": probs}

    menus = [mac.MenuItem(f"Edit > Item {i}", rng.choice(("", "cmd+z", "cmd+c", "cmd+a")))
             for i in range(rng.randint(0, 6))]
    shot = mac.Shot(full=None, jpeg_b64="", width=0, height=0, bounds=(0, 0, 1, 1),
                    menus=menus, app="TextEdit")
    names = {"target": [f"thing {i}" for i in range(rng.choice((3, 30)))] + [agent.HERE],
             "drop_target": [f"thing {i}" for i in range(10)], "select_from": ["a", "b", "c"],
             "select_to": ["x", "y", "z"], "select_part": ["word", "line", "all"],
             "select_place": ["the first paragraph", "the last paragraph"],
             "select_sentence": ["the first sentence", "the last sentence"],
             "text": ["hello", "2+2=", "100/4"], "browser": ["Safari", "Chrome"],
             "app": ["Notes", "Mail", "Safari"], "folder": ["Desktop", "Downloads"],
             "scroll_direction": ["up", "down", "left", "right"], "scroll_amount": ["1", "2", "3"],
             "times": ["1", "2", "3"], "shortcut": rng.sample(sorted(agent.SHORTCUTS), 12),
             "system_key": ["play_pause", "volume_up", "mute"]}
    for k, chunk in enumerate(agent.menu_chunks(shot)):
        names[f"menu_{k}"] = chunk
    qs = {"action": {"type": "choice", "instructions": "Which action?",
                     "criteria": dict(agent.ACTIONS)}}
    acts = rng.sample(sorted(agent.ACTIONS), rng.randint(3, 10))
    if "done" not in acts and rng.random() < 0.7:
        acts[0] = "done"
    shares = dict(zip(acts, dirichlet(len(acts))))
    probs = {x: shares.get(x, 0.0) for x in agent.ACTIONS}
    best = max(probs, key=lambda x: probs[x])
    a = {"action": {"type": "choice", "choice": best, "confidence": probs[best],
                    "probabilities": probs}}
    nouls = {"risky": rng.random() * 0.6, "last_step": rng.random(), "at_pointer": rng.random()}
    if kind == "later":
        nouls["command_done"] = rng.random() * agent.DONE * 0.99
    else:
        nouls["one_more"] = rng.random()
        names["steps_needed"] = list(agent.STEP_COUNTS)
        names["get_to"] = list(agent.GET_TO)
    if kind == "listen":  # hear's: the gate too (a command, said in full, for this step)
        nouls.update({"finished": 0.5 + rng.random() / 2, "has_command": 0.5 + rng.random() / 2,
                      "continues_last": rng.random() / 2})
    for k, p in nouls.items():
        qs[k] = {"type": "noul", "instructions": "Is it so?"}
        a[k] = {"type": "noul", "noul": p}
    for k, opts in names.items():
        opts = list(dict.fromkeys(opts)) + ["none"]
        qs[k] = {"type": "choice", "instructions": "Which one?",
                 "criteria": {o: "" for o in opts}}
        a[k] = pick(opts)
    return qs, a, shot, (["click thing 1"] if kind == "later" else [])


def l3p_decision(agent, ranked: list) -> tuple:
    """What run() does with a ranking: ("done",), ("stopped",) (not sure: ranked[0] is only
    its label), or ("choose", the actions choose() tries, in order, with share and score);
    and the label."""
    action, conf, best = ranked[0]
    if action == "done":
        return ("done",), None
    if action == "unclear" or conf < agent.NOT_SURE:
        return ("stopped",), action
    tried = []
    for x, p, score in ranked:
        if x == "unclear" or score < max(0.05, agent.ALT_SHARE * best):
            break
        tried.append((x, round(p, 12), round(score, 12)))
        if x == "done":
            break
    if not tried:  # choose() stops at once: "stopped: not sure what to do", labelled ranked[0]
        return ("stopped",), action
    return ("choose", tuple(tried)), None


def l3p_plan_reads(agent, shot, tried: tuple, one, staged) -> tuple | None:
    """The first action choose() tries whose plan() would read other answers staged than in
    one (what it reads of them, PLAN_READS, in the order choose() tries them; a drag's after
    drag_from): (action, {key: (one's, staged's)}), or None."""
    menus = [f"menu_{k}" for k in range(len(agent.menu_chunks(shot)))]
    for x, _, _ in tried:
        if x not in PLAN_READS:
            return x, {"?": "an action PLAN_READS doesn't know"}
        keys = [m for k in PLAN_READS[x] for m in (menus if k == "menu_*" else (k,))]
        da, ds = (agent.drag_from(d) if x == "drag" else d for d in (one, staged))
        got = {k: (da.get(k), ds.get(k)) for k in keys}
        diff = {k: v for k, v in got.items() if canon(v[0]) != canon(v[1])}
        if diff:
            return x, diff
    return None


def l3e_dead(opts: list) -> dict:
    """A key question's answer where no option fits: none, surely (rank takes the key as dead
    and gives its share to the other actions)."""
    probs = {o: 0.02 for o in opts}
    probs["none"] = 1 - 0.02 * (len(opts) - 1)
    return {"type": "choice", "choice": "none", "confidence": probs["none"],
            "probabilities": probs}


def l3e_away(rng: random.Random, agent, qs: dict, a: dict, eps: float, apps: list) -> None:
    """get_to's ways (GET_THERE) at GO_FIRST up to GO_FIRST plus the switch way's share, which
    is under eps, and an app open behind as the answer to `app`: away() keeps the ways only
    with the switch way, so whether it returns any hangs on the app (with them, every acting
    share moves, a dead shortcut's too, and nothing is rescaled)."""
    opts = list(qs["get_to"]["criteria"])
    ways = [o for o in opts if o in agent.GET_THERE and o != "switch_app_then_act"]
    rest = [o for o in opts if o not in agent.GET_THERE]
    switch = rng.uniform(0.002, 0.998 * eps)
    total = rng.uniform(agent.GO_FIRST + 1e-6, agent.GO_FIRST + 0.998 * switch)
    probs = {o: 0.0 for o in opts}
    probs["switch_app_then_act"] = switch
    for group, mass in ((ways, total - switch), (rest, 1 - total)):
        xs = [rng.random() + 1e-3 for _ in group]
        for o, x in zip(group, xs):
            probs[o] = mass * x / sum(xs)
    best = max(probs, key=lambda o: probs[o])
    a["get_to"] = {"type": "choice", "choice": best, "confidence": probs[best],
                   "probabilities": probs}
    names = list(qs["app"]["criteria"])
    app, conf = rng.choice(apps), rng.uniform(0.5, 0.99)
    probs = {o: (1 - conf) / (len(names) - 1) for o in names if o != app}
    probs[app] = conf
    a["app"] = {"type": "choice", "choice": app, "confidence": conf, "probabilities": probs}


def l3e_parts(agent, mac, ldm, rules, behind, server, n: int) -> dict:
    """L3 at the default eps (section 5.8), where leaving out a question under eps matters
    most. "dead": a dead system_key (share 0.2-0.85) beside a dead shortcut under eps; left
    out, the shortcut rescales the other actions' shares by at most 1/(1 - eps), the bound of
    5.8 (the shares away() moves aside not counted). "done": a first step or a listen whose
    "done" share a dead shortcut under eps lifts to DONE_FIRST, under which rank() leaves
    "done" out. "away": the same, with get_to's ways just at GO_FIRST, the switch way under
    eps and its app open behind (l3e_away). In all, a step is "done" with every answer
    exactly when it is staged. Random requests as l3p_request makes them, shares summing to
    1 as llama-server's do."""
    settings = ldm.Settings.from_env({})
    eps = ldm.EPSILON
    bound = 1 / (1 - eps)
    aside = set(agent.ACTING) | {v[0] for v in agent.GET_THERE.values()} | {"system_key"}
    others = sorted(set(agent.ACTIONS) - {"done", "unclear", "shortcut", "system_key"})
    out = {"eps": eps, "bound": bound, "n": n, "parts": {}}
    for part, kinds in (("dead", ("later", "first", "listen")), ("done", ("first", "listen")),
                        ("away", ("first", "listen"))):
        for kind in kinds:
            rng = random.Random(f"L3E|{part}|{kind}")
            c, worst, over, flips = Counter(), 1.0, [], []
            for i in range(n):
                qs, a, shot, steps = l3p_request(rng, agent, mac, kind)
                probs = a["action"]["probabilities"]
                sc, sk = rng.uniform(0.005, 0.998 * eps), 0.0
                if part == "dead":
                    sk = rng.uniform(0.2, 0.85)
                    rest = {x: p for x, p in probs.items() if x not in ("system_key", "shortcut")}
                    t = sum(rest.values()) or 1.0
                    for x in rest:
                        probs[x] = rest[x] * (1 - sk - sc) / t
                    probs["system_key"], probs["shortcut"] = sk, sc
                    a["system_key"] = l3e_dead(list(qs["system_key"]["criteria"]))
                else:
                    d = rng.uniform(agent.DONE_FIRST * (1 - sc), agent.DONE_FIRST)
                    u = rng.uniform(0.0, 0.02)
                    for x in probs:
                        probs[x] = 0.0
                    probs.update(done=d, shortcut=sc, unclear=u)
                    probs[rng.choice(others)] = 1 - d - sc - u
                    if part == "away":
                        l3e_away(rng, agent, qs, a, eps, behind().behind(shot))
                a["shortcut"] = l3e_dead(list(qs["shortcut"]["criteria"]))
                best = max(probs, key=lambda x: probs[x])
                a["action"].update(choice=best, confidence=probs[best])
                plan = ldm.Plan(ldm.request_kind(qs), {"said": "random"}, qs, rules, settings)
                if plan.kind != kind:
                    raise SystemExit(f"_l3p: a {kind} request taken for {plan.kind}")
                srv = server(a)
                staged = ldm.LocalAnswers(plan, srv)
                staged._eager(False)
                ranked = {}
                for name, ans in (("one", a), ("staged", staged)):
                    ways = {} if kind == "later" else agent.Brain.away(behind(), ans, shot)
                    ranked[name] = agent.rank(ans, shot, steps, ways)
                c["passes"] += srv.passes
                p1 = {x: p for x, p, _ in ranked["one"]}
                p2 = {x: p for x, p, _ in ranked["staged"]}
                common = [x for x in p1 if x not in aside and p1[x] > 1e-6
                          and p2.get(x, 0.0) > 1e-6]
                ratio = max((p1[x] / p2[x] for x in common), default=1.0)
                worst = max(worst, ratio)
                # what run() does: done, stopped, or the actions choose() tries, in order (their
                # shares and scores differ by the rescale)
                d1, d2 = ((d[0], tuple(x for x, _, _ in d[1])) if d[0] == "choose" else d
                          for d, _ in (l3p_decision(agent, ranked[x]) for x in ("one", "staged")))
                shown = {x: [(y, round(q, 4), round(s, 4)) for y, q, s in r[:3]]
                         for x, r in ranked.items()}
                if ratio > bound * (1 + 1e-9):
                    c["over"] += 1
                    if len(over) < 5:
                        over.append({"i": i, "ratio": round(ratio, 5), "system_key": round(sk, 4),
                                     "shortcut": round(sc, 4), "ranked": shown})
                if (d1[0] == "done") != (d2[0] == "done"):
                    c["done_flips"] += 1
                    if len(flips) < 5:
                        flips.append({"i": i, "one": d1[0], "staged": d2[0],
                                      "system_key": round(sk, 4), "shortcut": round(sc, 4),
                                      "ranked": shown})
                elif d1 != d2:
                    c[f"otherwise {d1[0]} / {d2[0]}"] += 1
                else:
                    c["same"] += 1
            out["parts"][f"{part} {kind}"] = {**c, "worst": worst, "over_examples": over,
                                               "flip_examples": flips}
            print(f"  eps {part} {kind}: {dict(c)}, largest rescale {worst:.4f}", file=sys.stderr,
                  flush=True)
    return out


def l3p_child(argv: list) -> int:
    """L3's random part (section 5.8 at SKYDIVE_LOCAL_EXACT=1): random answers to a step's
    request, ranked by agent.rank with every answer (the Jev world) and with local_dm's staged
    passes answered from the same answers (a pretend server: no connection). What run() does
    with the ranking (done, stopped, or the actions choose() tries) must be the same, a stopped
    step's label (the action ranked first) too, and plan() must get the same answers for
    each action choose() tries. The scenarios' oracles seldom reach a step where every action
    scores under 0.05."""
    p = argparse.ArgumentParser(prog="check_requests.py _l3p")
    p.add_argument("tree")
    p.add_argument("out")
    p.add_argument("--n", type=int, default=L3P_N)
    p.add_argument("--n-eps", type=int, default=L3E_N)
    args = p.parse_args(argv)
    protect()
    tree = os.path.realpath(args.tree)
    import_tree(tree, with_run=False, local=True)
    agent, mac, ldm = AGENT, MAC, LOCAL_DM
    block_mac(mac)
    rules = ldm.Rules(vars(agent))
    settings = ldm.Settings.from_env({LOCAL_PREFIX + "EXACT": "1"})

    class Behind:  # Brain.away's self: the apps open behind the one in front
        @staticmethod
        def behind(shot) -> list:
            return ["Notes", "Mail"]

    class Server:  # LocalAnswers' server: each pass answered from the same answers
        ratio = ldm.RATIO0

        def __init__(self, a: dict):
            self.a, self.passes = a, 0

        def run_pass(self, p, strict: bool = False) -> dict:
            self.passes += 1
            return {k: self.a[k] for k in p.keys if k in self.a}

    out = {"n": args.n, "kinds": {}}
    for kind in ("later", "first", "listen"):
        rng = random.Random(f"L3P|{kind}")
        c = Counter()
        examples, labels, reads = [], [], []
        for i in range(args.n):
            qs, a, shot, steps = l3p_request(rng, agent, mac, kind)
            plan = ldm.Plan(ldm.request_kind(qs), {"said": "random"}, qs, rules, settings)
            if plan.kind != kind:
                raise SystemExit(f"_l3p: a {kind} request taken for {plan.kind}")
            server = Server(a)
            staged = ldm.LocalAnswers(plan, server)
            staged._eager(False)
            ranked = {}
            for name, ans in (("one", a), ("staged", staged)):
                ways = {} if kind == "later" else agent.Brain.away(Behind(), ans, shot)
                ranked[name] = agent.rank(ans, shot, steps, ways)
            (d1, l1), (d2, l2) = (l3p_decision(agent, ranked[x]) for x in ("one", "staged"))
            shown = {x: [(y, round(q, 4), round(sc, 4)) for y, q, sc in r[:4]]
                     for x, r in ranked.items()}
            if d1 != d2:
                c["differ"] += 1
                if len(examples) < 5:
                    examples.append({"i": i, "one": d1[0], "staged": d2[0], "ranked": shown})
            elif l1 != l2:
                c["labels"] += 1
                if len(labels) < 5:
                    labels.append({"i": i, "one": l1, "staged": l2, "ranked": shown})
            else:
                c["same"] += 1
                diff = l3p_plan_reads(agent, shot, d1[1], a, staged) if d1[0] == "choose" else None
                if diff:
                    c["plan_reads"] += 1
                    if len(reads) < 5:
                        reads.append({"i": i, "action": diff[0], "keys": {
                            k: [canon(v)[:120] for v in vs] for k, vs in diff[1].items()}})
            c["passes"] += server.passes
        out["kinds"][kind] = {**c, "examples": examples, "labels_examples": labels,
                              "plan_reads_examples": reads}
        print(f"  {kind}: {dict(c)}", file=sys.stderr, flush=True)
    out["eps"] = l3e_parts(agent, mac, ldm, rules, Behind, Server, args.n_eps)
    with open(args.out, "w") as f:
        json.dump(out, f, indent=1)
    return 0


def eval_l3p(chk: Checks, path) -> None:
    if isinstance(path, dict):  # (the selftest's)
        out = path
    else:
        with open(path) as f:
            out = json.load(f)
    for kind, c in out["kinds"].items():
        for x in c.get("examples") or []:
            chk.fail("L3", f"random {kind} step #{x['i']}: one {x['one']}, staged {x['staged']} "
                           f"(ranked: {x['ranked']})")
        if c.get("differ", 0) > len(c.get("examples") or []):
            chk.fail("L3", f"random {kind} steps: {c['differ']} decided otherwise in all",
                     limit=10**9)
        for x in c.get("labels_examples") or []:  # kept in the step log and the memory
            chk.fail("L3", f"random {kind} step #{x['i']}: stopped, labelled {x['one']} with "
                           f"one and {x['staged']} staged (ranked: {x['ranked']})")
        if c.get("labels", 0) > len(c.get("labels_examples") or []):
            chk.fail("L3", f"random {kind} steps: {c['labels']} stopped with another label in all",
                     limit=10**9)
        for x in c.get("plan_reads_examples") or []:
            chk.fail("L3", f"random {kind} step #{x['i']}: plan({x['action']}) would read other "
                           f"answers staged (one's, staged's): {x['keys']}")
        if c.get("plan_reads", 0) > len(c.get("plan_reads_examples") or []):
            chk.fail("L3", f"random {kind} steps: {c['plan_reads']} where plan() would read other "
                           "answers staged, in all", limit=10**9)
        chk.note("L3", f"{out['n']} random {kind} steps at SKYDIVE_LOCAL_EXACT=1: "
                       f"{c.get('same', 0)} decided the same, {c.get('differ', 0)} otherwise, "
                       f"{c.get('labels', 0)} stopped with another label, "
                       f"{c.get('plan_reads', 0)} where plan() would read other answers; "
                       f"{c.get('passes', 0)} passes")
    eps = out.get("eps")
    if not eps or not eps.get("parts"):
        chk.fail("L3", "the random parts at the default eps did not run")
        return
    for name, c in eps["parts"].items():
        at = f"random {name} step"
        for x in c.get("over_examples") or []:
            chk.fail("L3", f"{at} #{x['i']} at eps {eps['eps']}: the dead shortcut left out "
                           f"rescales the other shares by {x['ratio']}, over 5.8's bound "
                           f"{eps['bound']:.5f} (system_key {x['system_key']}, shortcut "
                           f"{x['shortcut']}; ranked: {x['ranked']})")
        if c.get("over", 0) > len(c.get("over_examples") or []):
            chk.fail("L3", f"{at}s at eps {eps['eps']}: {c['over']} over 5.8's bound in all",
                     limit=10**9)
        for x in c.get("flip_examples") or []:
            chk.fail("L3", f"{at} #{x['i']} at eps {eps['eps']}: one {x['one']}, staged "
                           f"{x['staged']} (a dead shortcut at {x['shortcut']} left out, "
                           f"system_key {x['system_key']}; ranked: {x['ranked']})")
        if c.get("done_flips", 0) > len(c.get("flip_examples") or []):
            chk.fail("L3", f"{at}s at eps {eps['eps']}: {c['done_flips']} done in one world "
                           "only, in all", limit=10**9)
        otherwise = {k[len("otherwise "):]: v for k, v in c.items() if k.startswith("otherwise ")}
        chk.note("L3", f"{eps['n']} {at}s at eps {eps['eps']}: largest rescale "
                       f"{c.get('worst', 0):.5f} (5.8's bound {eps['bound']:.5f}), "
                       f"{c.get('over', 0)} over it; {c.get('done_flips', 0)} done in one world "
                       f"only; {c.get('same', 0)} decided the same"
                       + (f", otherwise (one / staged) {otherwise}" if otherwise else "")
                       + f"; {c.get('passes', 0)} passes")


# ---------------------------------------------------------------- L4, copies of the answers (_l4c)

def l4c_child(argv: list) -> int:
    """L4's copies (section 4.6): the answers to a request, copied (a.copy(), copy.copy,
    copy.deepcopy, pickle), must be a plain dict of every answer the request can fetch (the
    stages still to come run first), and the answers copied must read the same afterwards;
    bool(answers) must be true while a stage is still to come, also after an eager pass that
    failed (its keys left missing, as a lenient 503 leaves them). Random requests as
    l3p_request makes them, at the default eps, each pass answered from the same answers by a
    pretend server (no connection)."""
    import copy as copying
    import pickle
    p = argparse.ArgumentParser(prog="check_requests.py _l4c")
    p.add_argument("tree")
    p.add_argument("out")
    p.add_argument("--n", type=int, default=L4C_N)
    args = p.parse_args(argv)
    protect()
    tree = os.path.realpath(args.tree)
    import_tree(tree, with_run=False, local=True)
    agent, mac, ldm = AGENT, MAC, LOCAL_DM
    block_mac(mac)
    rules = ldm.Rules(vars(agent))
    settings = ldm.Settings.from_env({})

    class Server:  # LocalAnswers' server: each pass answered from the same answers
        ratio = ldm.RATIO0

        def __init__(self, a: dict):
            self.a, self.passes, self.down = a, 0, False

        def run_pass(self, p, strict: bool = False) -> dict:
            self.passes += 1
            return {} if self.down else {k: self.a[k] for k in p.keys if k in self.a}

    def fresh(qs: dict, a: dict) -> tuple:
        plan = ldm.Plan(ldm.request_kind(qs), {"said": "random"}, qs, rules, settings)
        server = Server(a)
        return ldm.LocalAnswers(plan, server), server

    def read_all(x, qs: dict) -> dict:  # every key read, as Brain may read them
        got = {k: x.get(k) for k in qs}
        return {k: v for k, v in got.items() if v is not None}

    ways = {"a.copy()": lambda x: x.copy(), "copy.copy": copying.copy,
            "copy.deepcopy": copying.deepcopy,
            "pickle": lambda x: pickle.loads(pickle.dumps(x))}
    out = {"n": args.n, "kinds": {}}
    for kind in ("later", "first", "listen"):
        rng = random.Random(f"L4C|{kind}")
        c, problems = Counter(), []

        def problem(msg: str) -> None:
            c["problems"] += 1
            if len(problems) < 8:
                problems.append(msg)
        for i in range(args.n):
            qs, a, shot, steps = l3p_request(rng, agent, mac, kind)
            ref, _ = fresh(qs, a)
            ref._eager(False)
            want = read_all(ref, qs)
            c["answers"] += len(want)
            for how, make in ways.items():
                x, server = fresh(qs, a)
                x._eager(False)
                before = len(x.snapshot())
                try:
                    got = make(x)
                except Exception as e:
                    problem(f"{kind} request #{i}: {how} raised {type(e).__name__}: "
                            f"{str(e)[:120]}")
                    continue
                c["copies"] += 1
                c["lazy"] += before < len(want)  # a stage was still to come when copied
                if type(got) is not dict:
                    problem(f"{kind} request #{i}: {how} gave a {type(got).__name__}, not a "
                            "plain dict")
                elif got != want:
                    problem(f"{kind} request #{i}: {how} gave {len(got)} answers, {len(want)} "
                            f"with every key read (missing {sorted(set(want) - set(got))[:5]}, "
                            f"other {sorted(k for k in got if want.get(k) != got[k])[:5]})")
                if read_all(x, qs) != want:
                    problem(f"{kind} request #{i}: after {how}, the answers copied read "
                            "otherwise")
            x, server = fresh(qs, a)
            server.down = True  # the eager pass fails: its keys left missing
            x._eager(False)
            server.down = False
            if x.pending():
                c["bool_checked"] += 1
                if not bool(x):
                    problem(f"{kind} request #{i}: bool(answers) false after a failed eager "
                            f"pass, with {len(x.pending())} keys still to come")
            elif not bool(x) and x.snapshot():
                problem(f"{kind} request #{i}: bool(answers) false with answers in")
            c["requests"] += 1
        out["kinds"][kind] = {**c, "examples": problems}
        print(f"  copies {kind}: {dict(c)}", file=sys.stderr, flush=True)
    with open(args.out, "w") as f:
        json.dump(out, f, indent=1)
    return 0


def eval_l4c(chk: Checks, path) -> None:
    if isinstance(path, dict):  # (the selftest's)
        out = path
    else:
        with open(path) as f:
            out = json.load(f)
    for kind, c in out["kinds"].items():
        for msg in c.get("examples") or []:
            chk.fail("L4", f"copies: {msg}")
        if c.get("problems", 0) > len(c.get("examples") or []):
            chk.fail("L4", f"copies of random {kind} requests' answers: {c['problems']} "
                           "problems in all", limit=10**9)
        chk.note("L4", f"copies of {c.get('requests', 0)} random {kind} requests' answers: "
                       f"{c.get('copies', 0)} copies ({c.get('lazy', 0)} made while a stage was "
                       f"still to come) of {c.get('answers', 0)} answers in all, each a plain "
                       f"dict of every answer unless failed above; bool(answers) after a "
                       f"failed eager pass with stages to come: {c.get('bool_checked', 0)} "
                       f"checked")


L5_FAULTS = (  # (name, pass kind, fault; "gone": refused from that pass on)
    ("400 on G", "G", "400*"), ("400 on A", "A", "400*"), ("400 on D", "D", "400*"),
    ("400 on C", "C", "400*"), ("400 once on A", "A", "400"),
    ("500 on A", "A", "500*"), ("500 on G", "G", "500*"), ("500 on D", "D", "500*"),
    ("500 once on A", "A", "500"),
    ("bad JSON on A", "A", "badjson"), ("bad JSON on A, again", "A", "badjson*"),
    ("timeout on A", "A", "slow"), ("timeout on G", "G", "slow"),
    ("reset on A", "A", "reset"), ("stale keep-alive before A", "A-1", "stale"),
    ("503 on A", "A", "503"), ("503 on G", "G", "503"), ("429 on A", "A", "429"),
    ("refused from A on", "A", "gone"),
    ("401 on A", "A", "401"), ("403 on G", "G", "403"), ("404 on D", "D", "404"),
    # down the ladder, then no reply or a loading server: the rest of the pass is not sent
    ("400, 400, then a timeout on A", "A", "400>400>slow"),
    ("400, 400, then 503 on A", "A", "400>400>503"),
    ("500, 500, then a timeout on A", "A", "500>500>slow"),
    ("500, 500, then 503 on A", "A", "500>500>503"),
    # risky's noul a JSON integer too big for a float: not a valid answer, so the action is
    # left out (never without its risky), and nothing raises
    ("risky too big a number on A", "A", "bigint"))
# what section 9 says missing keys lead to
L5_EARLY = [("503 on an early clone's G", "503"), ("timeout on an early clone's G", "slow"),
            ("reset on an early clone's G", "reset")]
L5_OUTCOME = {"G": "not a command", "A": "stopped: not sure what to do",
              "D": "stopped: not sure what to do"}


def l5_child(argv: list) -> int:
    """L5 in one process (staged, with latency): the start (client with wait), then faults on
    the first pass of each kind in a scenario that has it."""
    p = argparse.ArgumentParser(prog="check_requests.py _l5")
    p.add_argument("tree")
    p.add_argument("out")
    p.add_argument("--only", nargs="*")
    args = p.parse_args(argv)
    os.environ[LOCAL_PREFIX + "REQUESTS"] = "staged"
    key, sees, info, warnings = setup_local_child(os.path.realpath(args.tree))
    run, agent, decide, mod = RUN, AGENT, DECIDE, LOCAL_DM
    LOCAL["kinds"] = not sees
    out = {"start": [], "runs": [], "base": {}, "warnings": warnings + LOCAL["warnings"]}

    def start(name: str, v: Variant) -> None:  # client(wait=True): what main does at start
        REC.reset(v)
        set_clocks(REC.clock)
        rec = {"name": name}
        try:
            jev = mod.client(LOCAL["timed"](key), vars(agent), wait=True)
            rec["ended"] = f"client: {type(jev).__name__}"
        except decide.DecisionError as e:
            rec["ended"], rec["error"] = "DecisionError", str(e)
        except BaseException as e:
            rec["ended"], rec["error"] = type(e).__name__, str(e)
        rec["gets"] = [[r.get("kind"), r.get("status")] for r in REC.requests]
        rec["connections"] = len(REC.connections)
        rec["clock"] = REC.clock.offset()
        out["start"].append(rec)
    start("refused at start", Variant("start", refuse_from=0))
    start("503 three times at start", Variant("start", faults={0: "503", 1: "503", 2: "503"}))
    start("503 for over 120 s at start", Variant("start", faults={k: "503" for k in range(400)}))
    start("no answer to /health at start", Variant("start", faults={0: "slow"}))
    start("404 at start", Variant("start", faults={0: "404"}))
    start("200 at start", Variant("start"))
    cases = pick_cases(run, args.only)
    screens = {name: run.load_screen(name) for name in sorted(run.SCREEN_INFO)}

    def go(case, v: Variant) -> dict:
        REC.reset(v)
        set_clocks(REC.clock)
        rep = run.run_case(case, screens, None, key)
        return compact_run(case, "staged", rep)
    base, firsts = {}, {}
    for case in cases:  # the first scenario with each kind of pass
        if all(k in firsts for k in ("G", "A", "D", "C")):
            break
        rec = go(case, Variant("main"))
        if rec["verdict"] != "pass":
            continue
        base[case.id] = rec
        for i, r in enumerate(rec["requests"]):
            kind = r["kind"]
            if kind in ("G", "A", "D", "C") and kind not in firsts and r["status"] == 200:
                if kind == "A" and i == 0:
                    continue  # "stale keep-alive before A" needs a pass before it
                firsts[kind] = (case, r["send"], i)
    out["base"] = {k: {"id": c.id, "send": s} for k, (c, s, _) in firsts.items()}
    for name, kind, fault in L5_FAULTS:
        at = firsts.get(kind.split("-")[0])
        if at is None:
            out["runs"].append({"name": name, "skipped": f"no scenario with a {kind} pass"})
            continue
        case, send, i = at
        if kind.endswith("-1"):
            send = base[case.id]["requests"][i - 1]["send"]
        v = (Variant(f"l5 {name}", refuse_from=send) if fault == "gone"
             else Variant(f"l5 {name}", faults={send: fault}))
        rec = go(case, v)
        rec.update({"name": name, "kind": kind.split("-")[0], "fault": fault, "at": send,
                    "base_outcomes": base[case.id]["outcomes"],
                    "base_requests": base[case.id]["requests"], "base_acts": base[case.id]["acts"]})
        out["runs"].append(rec)
    # an early clone is strict in its eager G (section 8.6): a 503, a timeout or a reset raises
    # DecisionError there, and the voice thread asks again, leniently
    at = firsts.get("G")
    early = go(at[0], Variant("l5 early", early=True)) if at else None
    e0 = next((r for r in (early or {}).get("requests") or [] if r["kind"] == "G"
               and r.get("thread") == "early-request" and r["status"] == 200), None)
    for name, fault in L5_EARLY:
        if e0 is None:
            out["runs"].append({"name": name, "skipped": "no early clone's G pass"})
            continue
        rec = go(at[0], Variant(f"l5 {name}", early=True, faults={e0["send"]: fault}))
        rec.update({"name": name, "kind": "G-early", "fault": fault, "at": e0["send"],
                    "base_outcomes": early["outcomes"], "base_requests": early["requests"],
                    "base_acts": early["acts"], "base_verdict": early["verdict"]})
        out["runs"].append(rec)
    with open(args.out, "w") as f:
        json.dump(out, f, ensure_ascii=False, default=str, indent=1)
    return 0


class Shared:
    """CUR for L6, the same on every thread."""

    def __init__(self):
        self.fake = self.case = None
        self.turn = -1
        self.recent: list = []


def l6_child(argv: list) -> int:
    """L6: real threads and time. Scenarios run on a "voice" thread with the tree's own
    StepLog; at each pause an early request (an early clone's eager G) starts first, for the
    words without their last one (stale), as voice_loop's "early" event does before the
    pause, then the voice thread hears the pause and reads lazily. The client's post is a
    pretend one that sleeps. Checks: passes never overlap, no "dictionary changed size", no
    deadlock (10 s), the voice thread waits for at most one stale G."""
    p = argparse.ArgumentParser(prog="check_requests.py _l6")
    p.add_argument("tree")
    p.add_argument("out")
    p.add_argument("--only", nargs="*")
    p.add_argument("--cases", type=int, default=8)
    args = p.parse_args(argv)
    os.environ[LOCAL_PREFIX + "REQUESTS"] = "staged"
    protect()
    tree = os.path.realpath(args.tree)
    warnings = import_tree(tree, with_run=True, local=True)
    global CUR
    CUR = Shared()  # one for every thread here (the early thread's oracle reads it too)
    run, agent, decide, mac, mod = RUN, AGENT, DECIDE, MAC, LOCAL_DM
    mod.threading = threading  # real threads (import_tree gave it the shim)
    CONFIG[0] = "local"
    install_transport(decide, KEY)
    run.SCREENS = SCREENS
    block_mac(mac)
    wrap(run, agent)
    agent.Brain.hear = agent.Brain.hear.__wrapped__ if hasattr(agent.Brain.hear, "__wrapped__") \
        else agent.Brain.hear
    key = decide.api_key(decide.URL)
    local_setup(run, agent, False)
    lock = threading.Lock()
    state = {"active": 0, "overlaps": [], "passes": [], "calls": [], "errors": [],
             "progress": 0, "log_lines": []}
    T0 = REAL_TIME.monotonic()

    def fake_post(body: bytes):
        data = json.loads(body)
        keys = list(data.get("questions") or {})
        name = threading.current_thread().name
        with lock:
            state["active"] += 1
            if state["active"] > 1:
                state["overlaps"].append({"thread": name, "keys": keys,
                                          "t": REAL_TIME.monotonic() - T0})
            start = REAL_TIME.monotonic() - T0
            state["progress"] += 1
        try:
            REAL_TIME.sleep(0.015 + len(body) / 2e6 + (0.03 if name == "early-request" else 0))
            answers, _, _ = local_answers(data)
        finally:
            with lock:
                state["active"] -= 1
                state["passes"].append({"thread": name, "start": start,
                                        "end": REAL_TIME.monotonic() - T0, "keys": keys,
                                        "gate": any(is_gate(k) for k in keys)})
        return 200, json.dumps({"model": "d1-2b", "answers": answers}).encode()
    run_pass0 = mod.LocalServer.run_pass

    def run_pass(self, p, strict=False):
        with lock:
            state["calls"].append({"thread": threading.current_thread().name,
                                   "t": REAL_TIME.monotonic() - T0, "kind": p.kind})
        return run_pass0(self, p, strict)
    mod.LocalServer.run_pass = run_pass
    timed = LOCAL["timed"]

    def client(k: str):
        jev = mod.client(timed(k), vars(agent), wait=False)
        if getattr(jev, "server", None) is not None:
            jev.server.post = fake_post
        return jev
    run.TimedJev = client
    import steplog
    plain0 = steplog._plain

    def plain(x):
        try:
            return plain0(x)
        except RuntimeError as e:
            with lock:
                state["errors"].append(f"steplog: {e}")
            raise
    steplog._plain = plain
    steplog.print = lambda *a, **k: state["log_lines"].append(" ".join(map(str, a)))
    hear0 = agent.Brain.hear
    pauses = [0]

    def hear(self, said, shot, *a, **k):  # voice_loop: the "early" event, then the pause
        final = bool(k.get("final", a[0] if a else False))
        if not final:
            self.warm_early()
            words = said.split()
            pauses[0] += 1
            stale = pauses[0] % 2 == 0 and len(words) > 1  # every other: more words came
            self.hear_early(" ".join(words[:-1]) if stale else said, shot)
            REAL_TIME.sleep(0.005)  # the early request is on its way when the pause comes
        with lock:
            state["progress"] += 1
        return hear0(self, said, shot, *a, **k)
    agent.Brain.hear = hear
    stop = threading.Event()

    def hammer():  # what steplog's worker and the agent's own prints do with the answers
        while not stop.is_set():
            try:
                memos = list(REC.memos.values())
            except RuntimeError:  # (this script's own dict, written by the asking threads)
                continue
            for answers, _ in memos:
                try:
                    list(answers.items())
                    json.dumps(answers, default=str)
                    dict(answers)
                    _ = [k for k in answers], len(answers), repr(answers)
                except RuntimeError as e:
                    with lock:
                        state["errors"].append(f"hammer: {e}")
            REAL_TIME.sleep(0.001)
    every = pick_cases(run, args.only)
    paused = [c for c in every if any(isinstance(t[0], list) and len(t[0]) > 1 for t in c.turns)]
    cases = (paused + [c for c in every if c not in paused])[:args.cases]
    screens = {name: run.load_screen(name) for name in sorted(run.SCREEN_INFO)}
    results = []
    h = threading.Thread(target=hammer, name="hammer", daemon=True)
    h.start()
    for case in cases:
        REC.reset(Variant("l6"))
        folder = os.path.join(os.path.dirname(os.path.abspath(args.out)), "l6_logs", case.id)
        os.makedirs(folder, exist_ok=True)
        box: dict = {}

        def voice():
            try:
                box["rep"] = run.run_case(case, screens, folder, key)
            except BaseException as e:
                box["error"] = f"{type(e).__name__}: {e}"
        n0 = len(state["passes"])
        th = threading.Thread(target=voice, name="voice", daemon=True)
        th.start()
        last, seen = REAL_TIME.monotonic(), -1
        while th.is_alive():
            th.join(0.2)
            with lock:
                now_p = state["progress"]
            if now_p != seen:
                seen, last = now_p, REAL_TIME.monotonic()
            elif REAL_TIME.monotonic() - last > 10.0:
                stacks = {t.name: "".join(traceback.format_stack(sys._current_frames()[t.ident]))
                          for t in threading.enumerate() if t.ident in sys._current_frames()}
                results.append({"id": case.id, "deadlock": True,
                                "stacks": {k: v[-1500:] for k, v in stacks.items()}})
                break
        else:
            rep = box.get("rep") or {}
            results.append({"id": case.id, "verdict": rep.get("verdict"),
                            "error": box.get("error"), "passes": len(state["passes"]) - n0})
        if results[-1].get("deadlock"):
            break
    stop.set()
    h.join(2)
    out = {"cases": results, "overlaps": state["overlaps"], "errors": state["errors"],
           "passes": state["passes"], "calls": state["calls"], "warnings": warnings,
           "log_lines": [x for x in state["log_lines"] if "could not write" in x]}
    with open(args.out, "w") as f:
        json.dump(out, f, ensure_ascii=False, default=str)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)  # (a thread stuck in a deadlock would hold the exit)


def l1_pass_checks(chk: Checks, check: str, where: str, r: dict, ask_q: dict, info: dict,
                   tokens: dict) -> None:
    """L1's rules on one recorded pass."""
    for x in r.get("brain") or []:  # brain_rule's, when it was sent
        chk.fail(check, f"{where}: not Brain's request as sections 5.7 and 6 say: {x}")
    body = r.get("body") or {}
    qs = body.get("questions") or {}
    if len(qs) > LLAMA_SET:
        chk.fail(check, f"{where}: {len(qs)} questions")
    extra = sorted(set(body) - {"model", "state", "questions"})
    if extra or r.get("assets"):
        chk.fail(check, f"{where}: sends {', '.join(extra) or 'assets'}")
    here = info.get("here")
    shortcuts = set(info.get("shortcuts") or ())
    for name, q in qs.items():
        q = q if isinstance(q, dict) else {}
        if q.get("type") in ("box", "boxes") or name in NEVER_SENT:
            chk.fail(check, f"{where}: sends {name} ({q.get('type')})")
        ins = q.get("instructions")
        if isinstance(ins, str) and ins[:1].isspace():
            chk.fail(check, f"{where}: {name}'s instructions start with whitespace")
        crit = q.get("criteria")
        if q.get("type") == "choice" and isinstance(crit, (dict, list)) and len(crit) > LLAMA_OPTIONS:
            chk.fail(check, f"{where}: {name} has {len(crit)} options")
        named = name in REWRITTEN or (name.startswith("menu_") and name[5:].isdigit())
        if named and q.get("type") == "choice" and isinstance(crit, dict):
            keep = {"none", here} | (shortcuts if name == "shortcut" else set())
            bad = [k for k, d in crit.items() if d and k not in keep
                   and not str(d).startswith(re.sub(r"\r\n|\n|\r", " ", str(k)))]
            if bad:
                chk.fail(check, f"{where}: {name}'s options not rewritten: {bad[:3]}")
    if "action" in qs and "risky" not in qs and "risky" in (ask_q.get(r.get("ask")) or ()):
        chk.fail(check, f"{where}: action without risky")
    llama = r.get("llama") or {}
    toks = llama.get("tokens") or []
    if len(toks) > 1:
        chk.fail(check, f"{where}: llama-server split it into {len(toks)} sets {toks}")
    if llama.get("error"):
        chk.fail(check, f"{where}: llama-server: {llama['error']}")
    n = sum(toks)
    if n > L1_FAIL:
        chk.fail(check, f"{where}: {n} tokens (GPT-2 proxy)")
    elif n > L1_WARN:
        chk.warn(check, f"{where}: {n} tokens (GPT-2 proxy)")
    tokens.setdefault(r.get("kind"), []).append(n)


def eval_l1(chk: Checks, path: str, check: str, big: bool = False, staged: bool = True) -> None:
    """L1 (L2 with `big`) on one recording. The budgets of the G, A and done-check passes are
    the staged structure's (packed has no G or C pass of its own: its first pass is named G)."""
    meta, recs, problems = load(path)
    for x in problems:
        chk.fail(check, x)
    info = meta.get("local") or {}
    if not info.get("kinds"):
        chk.fail(check, f"{path}: the client is not local_dm's LocalDM ({info.get('client')})")
        return
    tokens: dict = {}
    per_listen: list = []
    passes = runs = compared = 0
    budget = (info.get("settings") or {}).get("budget") or BUDGETS["A"]  # SKYDIVE_LOCAL_BUDGET
    for k, rec in sorted(recs.items()):
        if "probe" in rec:
            continue
        runs += 1
        lr = rec.get("local") or {}
        ask_q = {a["ask"]: set(a["questions"]) for a in lr.get("ask_log") or []}
        ask_kind = {a["ask"]: ("listen" if "finished" in a["questions"] else "other")
                    for a in lr.get("ask_log") or []}
        acted = {o["ask"] for o in lr.get("outcomes") or [] if o.get("decision") == "act"}
        per_ask: Counter = Counter()
        for r in rec.get("requests") or []:
            if r.get("kind") in ("health", "get", "probe") or r.get("body") is None:
                continue
            passes += 1
            compared += r.get("brain") is not None
            where = f"{k} send {r['send']} ({r.get('kind')})"
            l1_pass_checks(chk, check, where, r, ask_q, info, tokens if rec.get(
                "variant") == "main" else {})
            if r.get("status") not in (200,):
                chk.fail(check, f"{where}: status {r.get('status')}")
            if big:  # the client's estimate is checked below; the proxy's count only warns
                n = sum((r.get("llama") or {}).get("tokens") or [])
                qs = list((r.get("body") or {}).get("questions") or {})
                if n > budget and not (len(qs) == 1 or set(qs) == set(PAIR)):
                    chk.warn(check, f"{where}: {n} GPT-2-proxy tokens, over the {budget} budget, "
                                    f"in {len(qs)} questions (the client's estimate was lower)")
            if rec.get("variant") == "main" and r.get("ask") is not None:
                per_ask[r["ask"]] += sum((r.get("llama") or {}).get("tokens") or [])
        if big and rec.get("verdict") == "error":
            chk.fail(check, f"{k}: {rec.get('why', '')[:160]}")
        if big:  # "any pass over the budget is a single question or the pinned pair"
            for e in lr.get("planned") or []:  # the estimate the passes were packed with
                keys = e.get("keys") or []
                if (e.get("est") or 0) > budget and not (len(keys) == 1 or set(keys) == set(PAIR)):
                    chk.fail(check, f"{k}: a {e.get('kind')} pass planned at {e['est']} estimated "
                                    f"tokens (over the {budget} budget) with {len(keys)} questions")
            for e in lr.get("passes") or []:  # re-estimated when sent, at the ratio by then
                keys = e.get("keys") or []
                if (e.get("est") or 0) > budget and not (len(keys) == 1 or set(keys) == set(PAIR)):
                    chk.note(check, f"{k}: a {e.get('kind')} pass logged at {e['est']} estimated "
                                    f"tokens when sent ({len(keys)} questions, {e.get('served')} "
                                    "served)")
        per_listen += [n for a, n in per_ask.items() if ask_kind.get(a) == "listen" and a in acted]
    chk.note(check, f"{path}: {runs} runs, {passes} passes; GPT-2-proxy tokens by pass "
                    "(main): " + "; ".join(f"{kind} {stat(v)}" for kind, v in sorted(
                        tokens.items(), key=lambda kv: str(kv[0]))))
    if compared < passes:  # every pass is one of an ask's: compared with Brain's request
        chk.fail(check, f"{path}: {passes - compared} of {passes} passes not compared with "
                        "Brain's request")
    else:
        chk.note(check, f"{path}: all {passes} passes compared with Brain's request (sections "
                        "5.7 and 6)")
    if big:
        return
    medians = {kind: statistics.median(v) for kind, v in tokens.items() if v}
    for kind, budget in (("G", BUDGETS["G"]), ("A", BUDGETS["A"]), ("C", BUDGETS["C"])):
        if staged and kind in medians and medians[kind] > budget:
            chk.fail(check, f"median {kind} pass {medians[kind]:.0f} tokens, over {budget}")
    if per_listen:
        m = statistics.median(per_listen)
        chk.note(check, f"acting listens: {len(per_listen)}, all their passes {stat(per_listen)}")
        if m > BUDGETS["acting listen"]:
            chk.fail(check, f"median acting listen {m:.0f} tokens, over 13,000")


def eval_l4(chk: Checks, path: str) -> None:
    meta, recs, problems = load(path)
    asked_anywhere: set = set()
    for rec in recs.values():
        for a in (rec.get("local") or {}).get("ask_log") or []:
            asked_anywhere.update(a["questions"])
    seen: Counter = Counter()
    for k, rec in sorted(recs.items()):
        lr = rec.get("local") or {}
        asked = {a["ask"]: set(a["questions"]) for a in lr.get("ask_log") or []}
        for a in lr.get("asks") or []:
            if a.get("unknown_actions"):
                chk.fail("L4", f"{k} ask {a['ask']}: actions local_dm doesn't know: "
                               f"{a['unknown_actions']}")
            if a.get("unknown"):
                chk.fail("L4", f"{k} ask {a['ask']}: detail keys no rule knows: {a['unknown']}")
        for x in lr.get("reads") or []:
            key, rule, caller = x["key"], x["rule"], l4_caller(x.get("callers"))
            fam = l4_family(key)
            line = (x.get("callers") or [["?", 0]])[0]
            readers = set((L4_READERS.get(fam) or "").split())
            was_asked = key in asked.get(x.get("ask"), ())
            if fam not in L4_READERS and key not in asked_anywhere:
                chk.fail("L4", f"{k}: {key} read ({rule}) by {caller} line {line[1]}: a key "
                               "no request asks")
                continue
            if not was_asked and rule in ("not asked", "never sent"):
                seen[(key, caller, "not asked: absent in Jev's answers too")] += 1
                continue
            if caller not in readers:
                chk.fail("L4", f"{k}: {key} ({rule}) read by {caller} (agent.py line "
                               f"{line[1]}): not a reader in Appendix A")
            if rule in CLOSED_RULES and any(c[0] == "plan" for c in x.get("callers") or []):
                chk.fail("L4", f"{k}: {key} closed ({rule}) but read by plan, through {caller} "
                               f"(agent.py line {line[1]}): the step it carries out would take "
                               "it for absent")
            seen[(key, caller, rule)] += 1
    for (key, caller, rule), n in sorted(seen.items(), key=lambda kv: -kv[1])[:40]:
        chk.note("L4", f"{n:6d} reads of {key} by {caller}: {rule}")


def l3_outcome(x: dict) -> dict:
    """An outcome as L3 compares it (section 11.3: "not a command" / "stopped" outcomes): its
    decision, result and what it did. A stopped step did nothing: its `did` is only the label
    of the action ranked first (Brain.run), so it is left out (l3_labels counts those)."""
    out = {k: x.get(k) for k in ("decision", "did", "result")}
    if str(out["result"]).startswith("stopped"):
        out["did"] = "(nothing)"
    return out


def l3_labels(a: dict, b: dict) -> int:
    """Stopped steps whose label (the action ranked first) differs between runs a and b."""
    xa, xb = a.get("outcomes") or [], b.get("outcomes") or []
    return sum(1 for p, q in zip(xa, xb) if str(p.get("result")).startswith("stopped")
               and p.get("result") == q.get("result") and p.get("did") != q.get("did"))


def l3_differences(a: dict, b: dict) -> list:
    """Where run b differs from run a: [(what, index, ask in b or None)]."""
    out = []
    pairs = (("acts", None), ("pendings", ("action", "target", "finishes")),
             ("chains", ("way", "step")), ("outcomes", l3_outcome))
    for field, keys in pairs:
        xa, xb = a.get(field) or [], b.get(field) or []
        pick = (lambda x: x) if keys is None else keys if callable(keys) else (
            lambda x, keys=keys: {k: x.get(k) for k in keys})
        pa, pb = [pick(x) for x in xa], [pick(x) for x in xb]
        if pa != pb:
            i = next((j for j, (p, q) in enumerate(zip(pa, pb)) if p != q), min(len(pa), len(pb)))
            ask = None
            if keys is not None:
                at = xb[i] if i < len(xb) else (xa[i] if i < len(xa) else None)
                ask = at.get("ask") if at else None
            out.append((field, i, ask))
    if a.get("verdict") != b.get("verdict"):  # the scenario's own verdict
        out.append((f"verdict ({a.get('verdict')} with one, {b.get('verdict')})", None, None))
    return out


def l3_explain(run: dict, upto) -> list:
    """Side keys closed with a raw share under EPSILON and read, in asks up to `upto`."""
    side = {a["ask"]: a for a in run.get("asks") or []}
    found = []
    for x in run.get("reads") or []:
        if x["rule"] not in CLOSED_RULES or (upto is not None and (x["ask"] or 0) > upto):
            continue
        s = side_of(x["key"])
        if s is None:
            continue
        (q, opt), bound = SIDE[s]
        share = ((side.get(x["ask"]) or {}).get("side") or {}).get(opt)
        if share is not None and 0 < share < EPSILON:
            found.append(f"{x['key']} (ask {x['ask']}, {q}[{opt}] = {share:.4f} < 0.05): {bound}")
    return sorted(set(found))


def eval_l3(chk: Checks, paths: list, exact: bool) -> None:
    runs: dict = {}
    for path in paths:
        with open(path) as f:
            for line in f:
                rec = json.loads(line)
                if "_meta" in rec:
                    for w in rec["_meta"].get("warnings") or []:
                        chk.warn("L3", w)
                    continue
                runs[(rec["id"], rec["oracle"], rec["seed"], rec["mode"])] = rec
    eval_l3_runs(chk, runs, exact)


def eval_l3_runs(chk: Checks, runs: dict, exact: bool) -> None:
    """L3's comparison of runs {(id, oracle, seed, mode): record}: packed and staged with one."""
    groups = sorted({k[:3] for k in runs})
    same = explained = labels = 0
    one_errors = 0
    for g in groups:
        one = runs.get(g + ("one",))
        if one is None:
            continue
        if one.get("verdict") == "error":
            one_errors += 1
        for mode in ("packed", "staged"):
            other = runs.get(g + (mode,))
            if other is None:
                chk.fail("L3", f"{g}: no {mode} run")
                continue
            diffs = l3_differences(one, other)
            n = l3_labels(one, other)
            labels += n
            if exact and n:  # SKYDIVE_LOCAL_EXACT=1: the same label too (section 5.8)
                chk.fail("L3", f"{g[0]} {g[1]}:{g[2]} {mode}: {n} stopped steps labelled with "
                               "another first-ranked action with --exact")
            if not diffs:
                same += 1
                continue
            what = ", ".join(f + (f" #{i}" if i is not None else "")
                             + (f" (ask {a})" if a is not None else "") for f, i, a in diffs)
            asks = [a for _, _, a in diffs if a is not None]
            upto = min(asks) if len(asks) == len(diffs) else None
            why = [] if exact else l3_explain(other, upto)
            errors = [r for r in other.get("requests") or [] if r.get("status") != 200]
            tail = (f"; {len(errors)} passes not answered, first: {errors[0]}" if errors else "")
            if why:
                explained += 1
                chk.note("L3", f"{g[0]} {g[1]}:{g[2]} {mode} differs ({what}), explained: "
                               + "; ".join(why[:3]))
            else:
                chk.fail("L3", f"{g[0]} {g[1]}:{g[2]} {mode} differs from one ({what})"
                               f"{' with --exact' if exact else ', unexplained'}{tail}")
    chk.note("L3", f"{len(groups)} scenario x oracle runs; {same} of the packed and staged "
                   f"runs the same as one, {explained} explained by a side key under 0.05"
                   + (f"; {one_errors} runs of one ended in an error" if one_errors else "")
                   + (f"; {labels} stopped steps labelled with another first-ranked action "
                      + ("(a failure with --exact)" if exact else "(nothing done either way: "
                         "compared with --exact only)") if labels else ""))


def eval_l5(chk: Checks, path) -> None:
    if isinstance(path, dict):  # (the selftest's)
        out = path
    else:
        with open(path) as f:
            out = json.load(f)
    for w in out.get("warnings") or []:
        chk.warn("L5", w)
    want = {"refused at start": ("DecisionError", "Could not reach"),
            "503 three times at start": ("client: LocalDM", None),
            "503 for over 120 s at start": ("client: LocalDM", None),
            "no answer to /health at start": ("client: LocalDM", None),
            "404 at start": ("client: LocalDM", None), "200 at start": ("client: LocalDM", None)}
    for rec in out.get("start") or []:
        ended, text = want.get(rec["name"], (None, None))
        ok = rec.get("ended") == ended and (text is None or text in (rec.get("error") or ""))
        gets = len(rec.get("gets") or [])
        if rec["name"] == "503 three times at start" and (gets != 4 or rec["clock"] < 3):
            ok = False
        if rec["name"] == "503 for over 120 s at start" and rec["clock"] < 120:
            ok = False
        msg = (f"{rec['name']}: {rec.get('ended')} {rec.get('error') or ''} ({gets} GETs, "
               f"{rec['clock']:.1f} s)")
        (chk.note if ok else chk.fail)("L5", msg)
    for rec in out.get("runs") or []:
        if "skipped" in rec:
            chk.warn("L5", f"{rec['name']}: {rec['skipped']}")
            continue
        name, kind, fault = rec["name"], rec["kind"], rec["fault"]
        config = fault in ("401", "403", "404")
        verdict, why = rec.get("verdict"), rec.get("why") or ""
        bad = []
        if config and verdict != "error":
            bad.append(f"expected a DecisionError, got {verdict}")
        if not config and verdict == "error":
            bad.append(f"an error reached run_case: {why[:160]}")
        if any(a.get("action_without_risky") for a in rec.get("asks") or []):
            bad.append("an action without its risky")
        reqs = rec.get("requests") or []
        at = next((j for j, r in enumerate(reqs) if r["send"] == rec["at"]), None)
        faulted = reqs[at] if at is not None else None
        if fault in ("400*", "500*", "badjson*") and faulted:
            keys = set(faulted["keys"])
            ladder = [r for r in reqs[at:] if r["keys"] and set(r["keys"]) <= keys
                      and r.get("ask") == faulted.get("ask")]
            sizes = [len(r["keys"]) for r in ladder]
            if len(ladder) > 2 + 2 * len(keys):
                bad.append(f"{len(ladder)} requests for the pass {sizes}")
        if fault == "slow" and faulted:
            again = [r for r in reqs[at + 1:] if r["keys"] == faulted["keys"]
                     and r.get("ask") == faulted.get("ask")]
            if again:
                bad.append(f"sent again after the timeout ({len(again)})")
        if ">" in fault and faulted:  # a part or half of the ladder meets the timeout or 503
            keys = set(faulted["keys"])
            ladder = [r for r in reqs[at + 1:] if r["keys"] and set(r["keys"]) <= keys
                      and r.get("ask") == faulted.get("ask")]
            end = next((j for j, r in enumerate(ladder) if r.get("status") in ("timed out", 503)),
                       None)
            if end is None:
                bad.append(f"the ladder never met the {fault.split('>')[-1]} "
                           f"({[(len(r['keys']), r.get('status')) for r in ladder]})")
            elif ladder[end + 1:]:
                bad.append(f"{len(ladder) - end - 1} more sent for the pass after its "
                           f"{ladder[end]['status']} {[len(r['keys']) for r in ladder[end + 1:]]}")
        if fault == "stale" and at is not None:
            nxt = [r for r in reqs[at + 1:] if r["kind"] not in ("health", "get")][:3]
            dead = [r for r in nxt if str(r.get("status", "")).startswith("closed")]
            if len(dead) != 1 or len(nxt) < 2 or nxt[1]["keys"] != nxt[0]["keys"]:
                bad.append(f"stale keep-alive: expected one resend, got {nxt[:2]}")
        missing = False
        if faulted is not None and fault not in ("400", "500", "badjson", "stale"):
            ask = faulted.get("ask")
            a = next((x for x in rec.get("asks") or [] if x["ask"] == ask), {})
            missing = bool(set(faulted["keys"]) & set(a.get("missing") or []))
        expect = L5_OUTCOME.get(kind)
        if missing and expect and not config and faulted is not None:
            ask = faulted.get("ask")
            got = [o.get("decision") or o.get("result") for o in rec.get("outcomes") or []
                   if o.get("ask") == ask or (kind != "G" and (o.get("ask") or 0) >= (ask or 0))]
            if not any(g and g.startswith(expect) for g in got):
                base = [o.get("decision") or o.get("result") for o in rec.get("base_outcomes")
                        or [] if o.get("ask") == ask]
                bad.append(f"outcome {got[:3]} (without the fault: {base[:3]}), expected "
                           f"'{expect}'")
        if fault == "bigint":
            ask = (faulted or {}).get("ask")
            a = next((x for x in rec.get("asks") or [] if x["ask"] == ask), {})
            if faulted is None or "risky" not in faulted["keys"] or not faulted.get("bigint"):
                bad.append("no risky in the pass to answer with a number too big for a float")
            elif "action" not in (a.get("missing") or []):
                bad.append("the action kept beside a risky that is not a number")
        if kind == "G-early" and faulted is not None:
            if faulted.get("thread") != "early-request":
                bad.append(f"the fault hit {faulted.get('thread')}, not the early clone")
            again = [r for r in reqs[at + 1:] if r["kind"] == "G" and r["status"] == 200
                     and r.get("thread") != "early-request"]
            if not again:
                bad.append("the voice thread did not ask again after the early clone's G failed")
            if verdict != rec.get("base_verdict"):
                bad.append(f"verdict {verdict}, {rec.get('base_verdict')} without the fault")
        if kind == "C" and missing:
            ask = faulted.get("ask")
            if not any(r.get("kind") in ("A", "A2") and r.get("ask") == ask
                       for r in reqs[at + 1:]):
                bad.append("C missing, but no A' pass followed")
        msg = (f"{name} ({rec['id']} send {rec['at']}): {verdict}"
               + (f", keys missing" if missing else "") + (f"; {'; '.join(bad)}" if bad else ""))
        (chk.fail if bad else chk.note)("L5", msg)


def eval_l6(chk: Checks, path: str) -> None:
    with open(path) as f:
        out = json.load(f)
    for w in out.get("warnings") or []:
        chk.warn("L6", w)
    for c in out.get("cases") or []:
        if c.get("deadlock"):
            chk.fail("L6", f"{c['id']}: no progress for 10 s (deadlock?); threads: "
                           + ", ".join(sorted(c.get("stacks") or {})))
        elif c.get("error"):
            chk.fail("L6", f"{c['id']}: {c['error']}")
        else:
            chk.note("L6", f"{c['id']}: {c.get('verdict')}, {c.get('passes')} passes")
    for o in out.get("overlaps") or []:
        chk.fail("L6", f"passes overlap on the wire: {o}")
    for e in out.get("errors") or []:
        chk.fail("L6", e)
    for line in out.get("log_lines") or []:
        chk.fail("L6", f"steplog: {line}")
    passes, calls = out.get("passes") or [], out.get("calls") or []
    starts = sorted(passes, key=lambda p: p["start"])
    worst = 0
    voice_calls = [c for c in calls if c["thread"] == "voice"]
    for c in voice_calls:
        mine = next((p for p in starts if p["thread"] == "voice" and p["start"] >= c["t"]), None)
        if mine is None:
            continue
        waited = [p for p in starts if p["thread"] != "voice" and p["end"] > c["t"]
                  and p["start"] < mine["start"]]
        worst = max(worst, len(waited))
        if len(waited) > 1:
            chk.fail("L6", f"the voice thread waited for {len(waited)} passes of other threads "
                           f"({[p['keys'][:2] for p in waited]})")
    early = sum(1 for p in passes if p["thread"] == "early-request")
    chk.note("L6", f"{len(passes)} passes ({early} on early-request threads), "
                   f"{len(voice_calls)} voice-thread passes waited for at most {worst} other")
    if not early:
        chk.warn("L6", "no early request ran: the concurrency was not exercised")


def cmd_local(args) -> int:
    tree = os.path.realpath(args.tree)
    if not os.path.isfile(os.path.join(tree, "local_dm.py")):
        print(f"{tree} has no local_dm.py: nothing to check", file=sys.stderr)
        return 2
    out = os.path.abspath(args.out) if args.out else os.path.join(
        HERE, "out", f"check_requests_local_{time.strftime('%Y-%m-%d_%H-%M-%S')}")
    os.makedirs(out, exist_ok=True)
    checks = {x.strip().upper() for x in args.checks.split(",") if x.strip()}
    if not args.big:
        checks.discard("L2")
    env = {LOCAL_PREFIX + "EXACT": "1"} if args.exact else {}
    me = [sys.executable, "-B", os.path.abspath(__file__)]
    only = ["--only", *args.only] if args.only else []
    jobs = []

    def record(name: str, mode: str, variants: str, big: bool = False) -> str:
        path = os.path.join(out, f"{name}.jsonl")
        cmd = me + ["record", tree, path, "--config", "local", "--local-requests", mode,
                    "--variants", variants] + (["--exact"] if args.exact else []) + (
                    ["--big"] if big else []) + only
        jobs.append((name, cmd, {}))
        return path
    paths: dict = {}
    if checks & {"L1", "L4"}:
        for mode in ("staged", "packed"):
            paths[f"L1 {mode}"] = record(f"l1_{mode}", mode, "main,early,gap")
    if "L2" in checks:
        for mode in ("staged", "packed"):
            paths[f"L2 {mode}"] = record(f"l2_{mode}", mode, "main", big=True)
        paths["L2 scripts"] = os.path.join(out, "l2w.json")
        jobs.append(("l2w", me + ["_l2w", tree, paths["L2 scripts"]], {}))
    l3 = []
    if "L3" in checks:
        combos = [f"O2:0", "O1:0", "O3:0"] + [f"O4:{s}" for s in range(1, args.seeds + 1)]
        n = max(1, min(args.j, len(combos)))
        for i in range(n):
            path = os.path.join(out, f"l3_{i}.jsonl")
            jobs.append((f"l3_{i}", me + ["_l3", tree, path, "--combos",
                                          ",".join(combos[i::n])] + only, env))
            l3.append(path)
        paths["L3 random"] = os.path.join(out, "l3p.json")
        jobs.append(("l3p", me + ["_l3p", tree, paths["L3 random"]], {}))
    if "L4" in checks:
        paths["L4 copies"] = os.path.join(out, "l4c.json")
        jobs.append(("l4c", me + ["_l4c", tree, paths["L4 copies"]], {}))
    if "L5" in checks:
        paths["L5"] = os.path.join(out, "l5.json")
        jobs.append(("l5", me + ["_l5", tree, paths["L5"]] + only, env))
    if "L6" in checks:
        paths["L6"] = os.path.join(out, "l6.json")
        jobs.append(("l6", me + ["_l6", tree, paths["L6"]] + only, env))
    print(f"local checks of {tree}: {', '.join(sorted(checks))}; {len(jobs)} jobs, "
          f"{args.j} at a time, in {out}", flush=True)
    t0 = time.time()

    def go(job) -> tuple:
        name, cmd, extra = job
        log = os.path.join(out, f"{name}.log")
        e = clean_env("local", extra)
        with open(log, "w") as f:
            code = subprocess.run(cmd, env=e, cwd=tree, stdout=f, stderr=subprocess.STDOUT).returncode
        print(f"  {name}: exit {code}, {time.time() - t0:.0f}s", flush=True)
        return name, code
    with ThreadPoolExecutor(max(1, args.j)) as pool:
        codes = dict(pool.map(go, jobs))
    chk = Checks()
    for name, code in codes.items():
        if code:
            chk.fail(name.split("_")[0].upper()[:2], f"{name} exited {code} (see {name}.log)")
    for check in ("L1", "L2"):
        for mode in ("staged", "packed"):
            path = paths.get(f"{check} {mode}")
            if path and os.path.isfile(path):
                print(f"{check} {mode}:")
                eval_l1(chk, path, check, big=check == "L2", staged=mode == "staged")
    if "L2" in checks and os.path.isfile(paths.get("L2 scripts", "")):
        print("L2 other scripts:")
        eval_l2w(chk, paths["L2 scripts"])
    if "L3" in checks:
        print("L3:")
        eval_l3(chk, [p for p in l3 if os.path.isfile(p)], args.exact)
        if os.path.isfile(paths.get("L3 random", "")):
            eval_l3p(chk, paths["L3 random"])
    if "L4" in checks:
        print("L4:")
        if os.path.isfile(paths.get("L1 staged", "")):
            eval_l4(chk, paths["L1 staged"])
        if os.path.isfile(paths.get("L4 copies", "")):
            eval_l4c(chk, paths["L4 copies"])
    for check in ("L5", "L6"):
        if check in checks and os.path.isfile(paths.get(check, "")):
            print(f"{check}:")
            (eval_l5 if check == "L5" else eval_l6)(chk, paths[check])
    print()
    for check in sorted(checks):
        print(f"{check}: {chk.verdict(check)}")
    failed, kept = any(chk.fails.values()), out
    if not failed and not args.out:                  # 165 MB a run, and nothing in it to look at
        shutil.rmtree(out, ignore_errors=True)
        kept = "not kept, nothing failed"
    print(f"recordings and logs: {kept} ({time.time() - t0:.0f}s)")
    return 1 if failed else 0


# ================================================================ selftest

def cmd_selftest(args) -> int:
    """The pretend server's own rules, called directly (no tree, no connection): GET /health
    and its faults, llama-server's limits (llama_check) and replies, kind_of, the option codes
    and the O3/O4 oracles. Exits 1 if any is wrong."""
    global SEED
    fails: list = []

    def check(ok: bool, what: str) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            fails.append(what)

    def reply(resp):
        if not isinstance(resp, bytes):
            return "timeout", None
        if not resp:
            return "no reply", None
        head, _, body = resp.partition(b"\r\n\r\n")
        return int(head.split(b" ")[1]), (json.loads(body) if body else None)

    def get(path: str, v: Variant | None = None, timeout: float = 2.0):
        REC.reset(v or Variant("selftest"))
        raw = f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:8080\r\nAccept-Encoding: identity\r\n\r\n"
        return reply(serve(FakeSock(0, timeout), raw.encode())), REC.requests[-1]

    def post(body: dict, v: Variant | None = None):
        LOCAL["server"] = True
        REC.reset(v or Variant("selftest"))
        data = json.dumps(body).encode()
        raw = (f"POST /v1/systemone HTTP/1.1\r\nHost: 127.0.0.1:8080\r\nContent-Length: "
               f"{len(data)}\r\nContent-Type: application/json\r\n\r\n").encode() + data
        try:
            return reply(serve(FakeSock(0, 30.0), raw)), REC.requests[-1]
        finally:
            LOCAL["server"] = False

    def noul(text: str = "Is it so?") -> dict:
        return {"type": "noul", "instructions": text}

    def choice(n: int, multiple: bool = False) -> dict:
        q = {"type": "choice", "instructions": "Which one?",
             "criteria": {f"option_{i}": f"the thing number {i}" for i in range(n)}}
        return {**q, "multiple": True} if multiple else q

    # GET /health, other paths, and the faults the start of a --local run meets
    (st, js), r = get("/health")
    check(st == 200 and js == {"status": "ok"} and r["kind"] == "health",
          f"GET /health: 200 {{\"status\":\"ok\"}}, kind health ({st} {js} {r['kind']})")
    (st, js), r = get("/v1/health")
    check(st == 200 and r["kind"] == "health", "GET /v1/health: 200, kind health")
    (st, js), r = get("/props")
    check(st == 404 and (js or {}).get("error", {}).get("code") == 404 and r["kind"] == "get",
          f"GET of another path: 404 in llama-server's error shape ({js})")
    (st, js), r = get("/health", Variant("selftest", faults={0: "503"}))
    check(st == 503 and "Loading model" in str(js), f"GET /health, fault 503: loading ({js})")
    (st, js), r = get("/health", Variant("selftest", refuse_from=0))
    check(st == "no reply" and r["status"] == "reset (server gone)", "GET /health, server gone")
    (st, js), r = get("/health", Variant("selftest", faults={0: "slow"}))
    check(st == "timeout" and r["status"] == "timed out" and abs(REC.clock.offset() - 2) < 1e-6,
          "GET /health, fault slow: times out at the client's 2 s")

    # llama-server's limits
    state = {"what_the_user_said": "open safari", "app_in_front": "Finder"}

    def limits(questions: dict, **extra):
        return llama_check({"model": "d1-2b", "state": state, "questions": questions, **extra})

    for q, extra, want, what in (
            ({}, {}, "non-empty", "no questions"),
            ({"a": noul()}, {"set_size": 17}, "at most 16", "set_size 17"),
            ({"a": noul()}, {"set_size": 0}, "whole number", "set_size 0"),
            ({"a": noul()}, {"set_size": True}, "whole number", "set_size true"),
            ({"a": {"type": "noul"}}, {}, "instructions", "a question without instructions"),
            ({"b": {"type": "box", "instructions": "Where?"}}, {}, "picture", "a box, no picture"),
            ({"c": choice(256)}, {}, "too many options (256)", "256 options")):
        info, err = limits(q, **extra)
        check(bool(err) and err[0] == 400 and want in err[1], f"{what}: 400 ({err})")
    info, err = limits({"c": choice(255)})
    check(err is None, "255 options: answered")
    info, err = limits({"a": noul()}, set_size=16)
    check(err is None and info["set_size"] == 16, "set_size 16: answered")
    info, err = limits({f"q{i}": noul() for i in range(17)})
    check(err is None and info["set_size"] == 16 and len(info["tokens"]) == 2,
          f"17 questions without set_size: sets of 16 and 1 ({info['tokens']})")
    many = {f"m{i}": choice(100, multiple=True) for i in range(3)}
    info, err = limits(many)
    check(err is None and info["set_size"] == 2, "3 multiple choices of 100 options (300 "
          f"positions): sets of 2 ({info['set_size']})")
    info, err = limits(many, set_size=3)
    check(bool(err) and err[0] == 400 and "positions" in err[1], f"... set_size 3: 400 ({err})")
    big = {f"t{i}": noul("Read this: " + " ".join(f"word{j}" for j in range(1500)))
           for i in range(4)}
    info, err = limits(big)
    check(err is None and info["set_size"] < 4 and max(info["tokens"]) <= LLAMA_UB,
          f"4 questions of about 3,000 tokens: sets shrunk to fit 8,192 ({info['tokens']})")
    info, err = limits(big, set_size=4)
    check(bool(err) and err[0] == 400 and "too large" in err[1], f"... set_size 4: 400 ({err})")
    huge = {"what_the_user_said": "x", "text": " ".join(f"line{i} of text" for i in range(4000))}
    info, err = llama_check({"state": huge, "questions": {"a": noul()}})
    check(bool(err) and err[0] == 400 and "current batch size: 8192" in err[1],
          "state and one question over 8,192 tokens: 400 (llama-server's message)")
    info, err = limits({"a": noul("\nIs it so?"), "b": noul()})
    check(bool(err) and err[0] == 500, f"a set's first question starting with a newline: 500")
    info, err = limits({"a": noul(), "b": noul("\nIs it so?")})
    check(err is None, "a newline at the start of a later question: answered")
    check(gpt2_tokens("hello world") == 2 and "GPT-2" in _COUNT[1],
          f"the token count is GPT-2's ({_COUNT[1][:50]})")

    # through serve(): statuses and replies as llama-server's
    body = {"model": "d1-2b", "state": state}
    (st, js), r = post({**body, "questions": {"c": choice(256)}})
    check(st == 400 and js["error"]["type"] == "invalid_request_error", "POST 256 options: 400")
    (st, js), r = post({**body, "questions": {"a": noul("\nx")}})
    check(st == 500 and js["error"]["type"] == "server_error", "POST, first question \\n...: 500")
    qs = {f"q{i}": noul() for i in range(17)}
    (st, js), r = post({**body, "questions": qs})
    check(st == 200 and js["usage"]["input_tokens"] == sum(r["llama"]["tokens"])
          and set(js["answers"]) == set(qs) and js["model"] == "d1-2b",
          f"POST 17 questions: 200, every answer, usage.input_tokens summed over the sets")
    (st, js), r = post({**body, "questions": {"a": noul()}}, Variant("selftest", faults={0: "401"}))
    check(st == 401, "fault 401: 401")

    # kind_of, option codes, oracles
    def kind(*keys, local=True):
        return kind_of({"questions": {k: {} for k in keys}}, local)
    check([kind("finished", "has_command"), kind("action", "risky", "get_to"),
           kind("action", "risky", "steps_needed"), kind("action", "risky", "one_more"),
           kind("command_done"), kind("select_start", "select_end"), kind("target", "text")]
          == ["G", "A", "A", "A2", "C", "P", "D"], "kind_of under local: G A A A2 C P D")
    check(kind("finished", local=False) == "listen", "kind_of elsewhere: today's kinds")
    codes = llama_codes([f"k{i}" for i in range(60)])
    check(codes[:2] == ["A", "B"] and codes[25:28] == ["Z", "AA", "AB"], "option codes A..Z, AA..")
    a = o3_choice("action", ["click", "type", "keys", "menu"], "keys")
    check(a["probabilities"]["keys"] == 0.45 and a["probabilities"]["click"] == 0.40
          and abs(sum(a["probabilities"].values()) - 1) < 1e-9, "O3: 0.45 against 0.40")
    seed0 = SEED
    try:
        SEED = 3
        x = o4_answer("choice", ["a", "b", "c"], "action", "case|main|1")
        y = o4_answer("choice", ["a", "b", "c"], "action", "case|main|1")
        SEED = 4
        z = o4_answer("choice", ["a", "b", "c"], "action", "case|main|1")
    finally:
        SEED = seed0
    check(x == y and x != z, "O4: the same seed gives the same answer, another seed another")

    # L3: a staged run with one's actions but another verdict (its sounds, say) differs
    def l3_fails(**staged) -> int:
        run = {"id": "case", "oracle": "O2", "seed": 0, "verdict": "pass",
               "acts": [{"action": "click", "target": "OK"}], "pendings": [], "chains": [],
               "outcomes": [{"decision": "act", "did": "click", "result": "done"}],
               "reads": [], "asks": [], "requests": []}
        runs = {("case", "O2", 0, m): {**run, "mode": m, **(staged if m == "staged" else {})}
                for m in L3_MODES}
        chk = Checks()
        with contextlib.redirect_stdout(io.StringIO()):
            eval_l3_runs(chk, runs, exact=False)
        return chk.fails["L3"]
    check(l3_fails() == 0, "L3: runs the same as one's: no failure")
    check(l3_fails(verdict="fail") == 1, "L3: a run with one's actions but another verdict fails")
    check(l3_fails(acts=[{"action": "click", "target": "Cancel"}]) == 1,
          "L3: a run with another action fails")

    # L3's parts at the default eps, L4's copies, L5's number too big for a float
    def fails_in(fn, check_name: str, out) -> int:
        chk = Checks()
        with contextlib.redirect_stdout(io.StringIO()):
            fn(chk, out)
        return chk.fails[check_name]
    part = {"same": 10, "worst": 1.05, "over_examples": [], "flip_examples": []}
    eps = {"eps": 0.05, "bound": 1 / 0.95, "n": 10, "parts": {"dead first": part}}
    random_part = {"n": 1, "kinds": {"later": {"same": 1}}, "eps": eps}
    check(fails_in(eval_l3p, "L3", random_part) == 0, "L3 at eps: within the bound, no failure")
    over = {**part, "over": 1, "worst": 1.07, "over_examples": [
        {"i": 0, "ratio": 1.07, "system_key": 0.5, "shortcut": 0.04, "ranked": {}}]}
    check(fails_in(eval_l3p, "L3", {**random_part, "eps": {**eps, "parts": {"dead x": over}}})
          == 1, "L3 at eps: a rescale over 5.8's bound fails")
    flip = {**part, "done_flips": 1, "flip_examples": [
        {"i": 0, "one": "done", "staged": "choose", "system_key": 0, "shortcut": 0.04,
         "ranked": {}}]}
    check(fails_in(eval_l3p, "L3", {**random_part, "eps": {**eps, "parts": {"done x": flip}}})
          == 1, "L3 at eps: done in one world only fails")
    check(fails_in(eval_l3p, "L3", {"n": 1, "kinds": {}}) == 1,
          "L3: the parts at the default eps missing fails")
    copies = {"n": 1, "kinds": {"later": {"requests": 1, "copies": 4, "examples": []}}}
    check(fails_in(eval_l4c, "L4", copies) == 0, "L4 copies: none wrong, no failure")
    copies["kinds"]["later"].update(problems=1, examples=["later request #0: copy.copy gave a "
                                                          "LocalAnswers, not a plain dict"])
    check(fails_in(eval_l4c, "L4", copies) == 1, "L4 copies: a wrong copy fails")

    def l5_fails(**rec) -> int:
        base = {"name": "risky too big a number on A", "kind": "A", "fault": "bigint",
                "id": "case", "at": 3, "verdict": "fail", "why": "", "outcomes": [
                    {"ask": 1, "decision": "stopped: not sure what to do"}],
                "base_outcomes": [], "asks": [{"ask": 1, "missing": ["action"]}],
                "requests": [{"send": 3, "kind": "A", "ask": 1, "status": 200,
                              "keys": ["action", "risky"], "bigint": "risky"}]}
        return fails_in(eval_l5, "L5", {"start": [], "runs": [{**base, **rec}]})
    check(l5_fails() == 0, "L5 bigint: the action left out, stopped: no failure")
    check(l5_fails(verdict="error", why="OverflowError: int too large to convert to float") == 1,
          "L5 bigint: an error reaching run_case fails")
    check(l5_fails(asks=[{"ask": 1, "missing": []}]) == 1,
          "L5 bigint: the action kept beside the too-big risky fails")
    print("selftest: " + ("PASS" if not fails else f"FAIL ({len(fails)})"))
    return 1 if fails else 0


# ================================================================ guard (T3)

def strip_local(main_node: ast.FunctionDef) -> tuple[ast.FunctionDef, int]:
    """main without its `if args.local:` blocks that import local_dm: (main, blocks taken out)."""
    taken = [0]

    class Strip(ast.NodeTransformer):
        def visit_If(self, node):
            t = node.test
            local = (isinstance(t, ast.Attribute) and t.attr == "local"
                     and isinstance(t.value, ast.Name) and t.value.id == "args")
            imports = any(isinstance(n, (ast.Import, ast.ImportFrom))
                          and any(a.name == "local_dm" for a in n.names)
                          for n in ast.walk(node))
            if local and imports and not node.orelse:
                taken[0] += 1
                return None
            return self.generic_visit(node)
    import copy
    return Strip().visit(copy.deepcopy(main_node)), taken[0]


def head_sha(path: str) -> str | None:
    """sha256 of a scenarios file up to its HELD_OUT line (awk; never read past it)."""
    if not os.path.isfile(path):
        return None
    p = subprocess.run(["awk", "/^HELD_OUT/{exit} {print}", path], capture_output=True)
    return sha(p.stdout) if p.returncode == 0 else None


def cmd_guard(args) -> int:
    tree, base = os.path.realpath(args.tree), os.path.realpath(args.base)
    bad = 0

    def say(ok: bool, msg: str) -> None:
        nonlocal bad
        bad += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {msg}")
    with open(os.path.join(tree, "agent.py")) as f:
        new = ast.parse(f.read())
    with open(os.path.join(base, "agent.py")) as f:
        old = ast.parse(f.read())
    tops_new = [n for n in new.body if not (isinstance(n, ast.FunctionDef) and n.name == "main")]
    tops_old = [n for n in old.body if not (isinstance(n, ast.FunctionDef) and n.name == "main")]
    dn, do = [ast.dump(n) for n in tops_new], [ast.dump(n) for n in tops_old]
    if dn == do:
        say(True, f"agent.py: its {len(dn)} top-level statements other than main are the same")
    else:
        i = next((j for j, (x, y) in enumerate(zip(dn, do)) if x != y), min(len(dn), len(do)))
        node = (tops_new + [None])[i] or (tops_old + [None])[i]
        say(False, f"agent.py: top-level statement {i + 1} differs (line "
                   f"{getattr(node, 'lineno', '?')}: {getattr(node, 'name', type(node).__name__)})")
    mains = [next((n for n in t.body if isinstance(n, ast.FunctionDef) and n.name == "main"), None)
             for t in (new, old)]
    if None in mains:
        say(False, "agent.py: no main() in " + ("the tree" if mains[0] is None else "the base"))
    else:
        m_new, taken = strip_local(mains[0])
        m_old, _ = strip_local(mains[1])
        same = ast.dump(m_new) == ast.dump(m_old)
        say(same and taken <= 1, f"agent.py main(): the same as the base's once its "
                                 f"{taken} `if args.local:` block importing local_dm is out"
                                 + ("" if same else " (it is not)"))
    for name in ("decide.py", "voice.py", "steplog.py", "mac_actions.py"):
        a, b = os.path.join(tree, name), os.path.join(base, name)
        ok = os.path.isfile(a) and os.path.isfile(b) and file_sha(a) == file_sha(b)
        say(ok, f"{name}: byte for byte the base's")
    sa, sb = (os.path.join(t, "tests", "scenarios.py") for t in (tree, base))
    ha, hb = head_sha(sa), head_sha(sb)
    fa = file_sha(sa) if os.path.isfile(sa) else None
    fb = file_sha(sb) if os.path.isfile(sb) else None
    say(ha is not None and ha == hb and fa == fb,
        "tests/scenarios.py: the same as the base's (sha256 up to HELD_OUT and of the whole "
        "file; not read past HELD_OUT)")
    allowed = ("local_dm.py", "README.md")
    found = []
    for dirpath, dirs, files in os.walk(tree):
        rel = os.path.relpath(dirpath, tree)
        dirs[:] = [d for d in dirs if d not in (".git", ".venv", "__pycache__", "logs")
                   and not os.path.islink(os.path.join(dirpath, d))]
        top = rel.split(os.sep)[0]
        if top in ("tests", "docs"):
            continue
        for fn in files:
            path = os.path.join(dirpath, fn)
            relf = os.path.normpath(os.path.join(rel, fn))
            if relf in allowed or os.path.islink(path):
                continue
            try:
                with open(path, "rb") as f:
                    data = f.read()
            except OSError:
                continue
            if b"\0" in data[:4096]:
                continue
            if LOCAL_PREFIX.encode() in data:
                found.append(relf)
    say(not found, "SKYDIVE_LOCAL_ only in local_dm.py, tests/, README.md and docs/"
                   + (f" (also in {', '.join(found)})" if found else ""))
    if not args.no_help:
        outs = []
        for t in (tree, base):
            p = subprocess.run([sys.executable, "-B", os.path.join(t, "agent.py"), "--help"],
                               cwd=t, capture_output=True, text=True, timeout=120,
                               env=clean_env(None))
            outs.append((p.returncode, p.stdout.replace(t, "<tree>")))
        say(outs[0] == outs[1], "agent.py --help: the same as the base's"
                                + ("" if outs[0] == outs[1] else f" (exit {outs[0][0]} vs "
                                   f"{outs[1][0]})"))
    print(f"guard: {'FAIL (' + str(bad) + ')' if bad else 'PASS'}")
    return 1 if bad else 0


def main(argv: list | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["_child"]:
        return child(argv[1:])
    if argv[:1] == ["_probe"]:
        return probe_child(argv[1:])
    if argv[:1] == ["_l3"]:
        return l3_child(argv[1:])
    if argv[:1] == ["_l3p"]:
        return l3p_child(argv[1:])
    if argv[:1] == ["_l4c"]:
        return l4c_child(argv[1:])
    if argv[:1] == ["_l2w"]:
        return l2w_child(argv[1:])
    if argv[:1] == ["_l5"]:
        return l5_child(argv[1:])
    if argv[:1] == ["_l6"]:
        return l6_child(argv[1:])
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record", help="record one tree's requests, offline")
    r.add_argument("tree")
    r.add_argument("out")
    r.add_argument("--config", choices=sorted(CONFIGS), default="default")
    r.add_argument("--only", nargs="+", help="scenario ids or groups")
    r.add_argument("--oracle", choices=ORACLES, default="O2")
    r.add_argument("--seed", type=int, default=0, help="O4's seed")
    r.add_argument("--variants", default="all",
                   help=f"all, or some of {','.join(VARIANTS)} (main is always run)")
    r.add_argument("--level-every", type=int, default=4,
                   help="the level sweep runs every n'th scenario (by id)")
    r.add_argument("--big", action="store_true", help="synthetic large screens (for sizes)")
    r.add_argument("--local-requests", choices=LOCAL_MODES,
                   help="SKYDIVE_LOCAL_REQUESTS for the recording and its probes")
    r.add_argument("--exact", action="store_true", help="SKYDIVE_LOCAL_EXACT=1")
    r.add_argument("--local-env", action="append", metavar="SKYDIVE_LOCAL_NAME=VALUE",
                   help="any other SKYDIVE_LOCAL_ setting (again for more)")
    r.add_argument("--no-latency", action="store_true", help=argparse.SUPPRESS)
    c = sub.add_parser("compare", help="exit 0 if two recordings are the same on the wire")
    c.add_argument("a")
    c.add_argument("b")
    c.add_argument("--cases", type=int, default=12, help="runs shown in detail")
    c.add_argument("--brief", type=int, default=60, help="runs then shown in one line")
    c.add_argument("--detail", type=int, default=6, help="body differences shown per run")
    c.add_argument("--skip", action="append", metavar="REGEX",
                   help="leave out the runs and probes whose key matches (again for more)")
    s = sub.add_parser("sizes", help="question counts and token sizes of a recording")
    s.add_argument("file")
    s.add_argument("--budget", type=int, default=8192)
    s.add_argument("--max-q", type=int, default=16)
    s.add_argument("--json", help="also write the summary here")
    lo = sub.add_parser("local", help="the --local request structure, offline (L1-L6)")
    lo.add_argument("tree")
    lo.add_argument("--exact", action="store_true", help="SKYDIVE_LOCAL_EXACT=1 throughout")
    lo.add_argument("--big", action="store_true", help="L2: synthetic big screens too")
    lo.add_argument("--seeds", type=int, default=20, help="O4 seeds in L3")
    lo.add_argument("--only", nargs="+", help="scenario ids or groups")
    lo.add_argument("--checks", default="L1,L2,L3,L4,L5,L6",
                    help="which of L1-L6 (L2 only with --big)")
    lo.add_argument("--out", help="folder for the recordings (a new one by default)")
    lo.add_argument("-j", type=int, default=4, help="recordings at a time")
    sub.add_parser("selftest", help="the pretend llama-server's rules, unit-tested")
    g = sub.add_parser("guard", help="the Jev path untouched (T3), offline")
    g.add_argument("tree")
    g.add_argument("base", help="the baseline tree")
    g.add_argument("--no-help", action="store_true", help="don't compare agent.py --help")
    args = ap.parse_args(argv)
    return {"record": cmd_record, "compare": cmd_compare, "sizes": cmd_sizes,
            "local": cmd_local, "guard": cmd_guard, "selftest": cmd_selftest}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
