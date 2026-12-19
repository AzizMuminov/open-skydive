# How Open Skydive works

[Back to the README](../README.md) · [What you can say](commands.md)

This page is for the curious, and for anyone who wants to change the code: how a spoken
sentence becomes clicks, what the model is asked, how fast and how well it does, every option
and setting, the tests, and exactly what leaves your Mac.

## How a command is handled

The program asks; the model answers. Each request carries a description of the moment (what
you said, the app in front, what is on screen, what was done so far) and a set of questions,
each with a typed answer. Jev answers all the questions of a request in parallel. It keeps no
memory, so your last 5 commands go into every request.

```mermaid
flowchart TD
    A(["You speak"]) --> B["While you talk, the agent reads the screen"]
    B --> C["0.2 s of quiet: Whisper writes down what you said,<br/>and the first request goes to Jev, without the screenshot:<br/>about 22 questions, answered in parallel"]
    C --> K{"0.5 s of quiet:<br/>a finished command?"}
    K -->|"not yet"| B
    K -->|"yes"| E{"Must the step find something on screen<br/>that Jev can't name for sure, or is Jev unsure?"}
    E -->|"yes"| F["A second request, with the screenshot:<br/>which thing, and where"]
    E -->|"no"| G["Act in front of you, mouse first:<br/>click, menu command or typing, with the gold pointer"]
    F --> G
    G --> H{"Command done?"}
    H -->|"not yet"| I["Look again and ask again,<br/>told what changed"]
    I --> E
    H -->|"yes"| J(["Listen for the next command"])
```

1. **Listening.** Whisper base runs on your Mac (MLX). After 0.2 s of quiet it writes down
   everything said so far, and the first request goes out as soon as the screen has been read.
   At 0.5 s of quiet the agent acts on that answer, if the request would still be the same, or
   asks again. The names of your browsers and running apps, and words like tabs, folders and
   links, are given to Whisper as hints. While you talk, the agent already reads the screen.
2. **The first request** has no screenshot. It carries what you said; the app in front, its
   window title, selection and any dialog; the names of up to 150 things on screen; the app's
   menu commands; your last 5 commands (what was in front before and after, what was done,
   which tabs opened or closed); and what the last 2 other apps or tabs you used showed. Its
   questions: is this a command, is it finished, does a second command start somewhere, which
   action, which thing on screen (by name), which app, key, menu command or words, is it risky,
   must a first step get somewhere (a tab, an app, a file, some text, a field), and how many
   actions it takes. A one-step command like "open notes" is this one request and nothing more.
3. **The screenshot, only when needed.** If the step must find something on screen (click,
   double-click, right-click, drag, select text, move the mouse, or scroll in a part of the
   window you named, such as a sidebar) and the model couldn't name it for sure, or the answers
   are unsure, a second, shorter request sends a 768 px screenshot and asks which thing and
   where. A small target gets one more look, at a zoomed-in crop. A scroll where you didn't
   say where gets a short request of its own with the screenshot, asking where to scroll: the
   middle of a window can be a map, which would zoom instead. In the tests, about one
   screenshot goes out for every 4 test commands. When a command selects only some words of a
   line (an address inside a sentence), one more short request, without the screenshot, asks
   where those words start and end in the text read on screen. The drag then starts just
   before the first letter and ends just after the last one, never on a button.
4. **Acting, mouse first.** Tabs, buttons, links, files and fields are clicked, with the gold
   pointer gliding there first. An app's own commands are picked from its menus: the gold
   pointer goes to the menu's name in the menu bar, and the command is pressed through
   Accessibility, without the menu dropping down (only if the app refuses that, its keys are
   pressed). Words are typed. Keys are pressed only where they mean the same in every app (copy,
   paste, cut, undo, select all, Return, Escape, Tab, arrows), across the system (Spotlight,
   screenshots, Mission Control, lock screen), or when you name them; keys you name that stand
   for a menu command of the app in front pick that command. A step that can't be taken back
   waits for a spoken yes. A short, quiet sound tells you what is going on without looking: a
   soft swoosh when a command starts acting (`sounds/swoosh.wav`, made for Open Skydive), a
   hollow pop when a step waits for your yes (macOS's Bottle), and a low thud when it heard a
   command but couldn't act on it (Basso). `--no-sounds` turns them off.
5. **Again, until done.** After a short wait (0.15 s, or 1 s after opening a website or a web
   search) it looks again, tells the model what changed, and asks again, until the model says
   the command is done, at most 6 actions. It doesn't ask again when the model said beforehand
   that this action finishes the command, or once it has taken as many actions as the model
   said the command needs, or when the first action only got somewhere and the model had
   already picked the action that follows.

![One step from the offline tests, on a rendered test screen](one-step.png)

*One step of a command in the offline tests.*

One command from a test run on 2026-12-17, "close the second tab" in Safari with the first tab
in front, as the agent prints it:

```text
heard> close the second tab   [156 ms, finished 0.91]
  [156 ms] click (0.95), 2 actions needed
    -> Clicked at (0.310, 0.120).
  [0 ms] menu_command, chosen with the step before
    -> Chose File > Close Tab.
  done in 0.2s
```

One request without the screenshot took 156 ms. It found a finished command of 2 actions: first
click the second tab, which the model named among the things on screen, so no screenshot was
needed; then the menu command it had picked in the same answers, File > Close Tab. After the
click and a fresh look, the agent chose that command without a second request. The offline tests
don't wait for clicks; on a Mac the gold pointer's glide adds about 0.16 s to each.

### The questions

Each question has an answer type. `noul` is yes or no, as a probability from 0 to 1. `choice`
is one of up to 255 named options, with a confidence. `score` is a level on a scale whose
levels are described. `box` is a place in a picture. These are the main questions in
`agent.py`:

| Question | Answer | What it decides |
|---|---|---|
| **At each pause in speech** | | |
| `finished` | noul | You have finished the command, so it can act now |
| `has_command` | noul | What you said asks the computer to do something (not chatter, thinking aloud or a question) |
| `split_0`, `split_1`, … | noul | A second command starts at this word ("open Notes / and make a new note", but not "type salt / and pepper") |
| `corrects_0`, `corrects_1`, … | noul | The words after that break correct or take back the ones before ("open Notes, no, Mail" opens Mail only) |
| `continues_last` | noul | What you said finishes or corrects the command just done |
| `reply` | choice | To a step that waits for a yes: yes, no, a new command instead (the step is dropped), or unclear |
| **For each action** | | |
| `action` | choice | The next action, one of 19: open_app, open_folder, go_to_website, web_search, click, double_click, right_click, drag, move_mouse, nudge_mouse, type_text, calculate, shortcut, menu_command, system_key, scroll, select_text, done, unclear |
| `steps_needed` | choice | How many actions the command takes: 1, 2, 3, or 4 or more (asked before the first action) |
| `get_to` | choice | Must a first action get to what the command acts on: click another tab, switch to an app, click a file or item, select text, or click a field (or no: it acts on what is in front, or getting there is all you asked) |
| `one_more` | noul | After that first action, one more action (one menu command, key, or typing) does all the rest |
| `last_step` | noul | One action does all that is left, so there is no look after it |
| `command_done` | noul | The command is done (asked after an action) |
| `risky` | noul | The step can't be taken back, so it waits for a yes |
| **Details of the action** | | |
| `app` | choice | Which app to open, from your apps, running and installed (up to 254) |
| `folder` | choice | Which usual folder: Desktop, Documents, Downloads, Home, Applications, Pictures, Music, Movies, iCloud Drive or Trash |
| `shortcut` | choice | Which key: one of 42 that mean the same in every app or work across the system, or keys you said |
| `menu_0`, `menu_1`, … | choice | Which command from the menus of the app in front (up to 254 per question) |
| `text` | choice | The words to type, the website or the search, picked from the phrases in what you said; for Calculator, the sum in symbols |
| `browser` | choice | Which browser opens a website or search: the one you named, or else the one in front or your default |
| `target` | choice | Which thing on screen to click, drag, select or move to, by name (up to 253), or the spot under the pointer. Asked in every request: when the model is sure, no screenshot is needed |
| `select_from`, `select_to` | choice | Where a text selection starts and ends, by the lines of text on screen |
| `select_part` | noul | The selection is only some words of a line or paragraph (a name, a date, a place), not whole lines |
| `system_key` | choice | Which media key: volume up or down, mute, play or pause, next or previous track |
| `times` | choice | How many times to press the key, scroll or nudge: 1 to 10 |
| `scroll_direction` | choice | Which way to scroll, or to nudge the pointer |
| `scroll_amount` | score | How far to scroll, on 4 levels from a few lines to several screens |
| `scroll_part` | noul | You named one part of the window to scroll in, such as a sidebar |
| `at_pointer` | noul | "Here" or "there" means the spot under the gold pointer (asked after the agent moved it) |
| **With the screenshot** | | |
| `target`, `select_from`, `select_to` | choice | Asked again, now that the model sees the screen |
| `target_box` | box | Where that thing is in the screenshot |
| `target_visible` | noul | It can be seen on screen |
| `drop_target` | choice | Where to drop what it drags |
| `scroll_at` | box | Where to scroll when you didn't say where: a spot in the page, document or list you are looking at (a short request of its own) |
| **Some words of a line** | | |
| `select_start`, `select_end` | choice | Where the words you mean start and end, from the text read on those lines: a short request of its own, without the screenshot, when `select_part` says some words |

A model that takes no pictures gets `drop_target` in its text-only request too, and picks
everything by name. The thresholds that turn answers into actions are at the top of `agent.py`,
each with a comment.

### Files

| File | What it does |
|---|---|
| `agent.py` | The questions, the thresholds and the step loop |
| `decide.py` | The decision-model client: OpenRouter's `/api/v1/decisions` with `typesafe/jev-1.14` by default, or any server with the same API |
| `voice.py` | Speech to text on your Mac (Whisper base, MLX) |
| `mac_actions.py` | The actions (open an app, folder or website, click, drag, type, keys, menu commands, media keys, scroll), screenshots, on-screen text (Vision) and Accessibility. No AI. |
| `overlay.py` | The gold pointer |
| `steplog.py` | Saves each command's screenshots and answers in `logs/` |
| `tests/` | The offline tests; `check_voice.py`, which times the voice path; `check_select.py`, which checks where text selections start and end |
| `tools/record_demo.py` | Records the demo on a real Mac: feeds the spoken lines to the agent as microphone audio, records the screen, checks each scene, adds the captions and the music, and with `--tighten` shortens the still pauses between commands ([more](#the-demo-video)) |
| `tools/make_music.py`, `tools/add_music.py` | The demo's music, written from scratch for it, and its mix under the voice |
| `tools/make_sounds.py`, `sounds/swoosh.wav` | The soft swoosh a command makes when it starts acting, made from filtered noise (nothing recorded) |
| `tools/make_demo.py` | Made the previous demo, and `docs/one-step.png`, from an offline test run on rendered screens |
| `docs/demo/voice/` | The demo's spoken lines (text-to-speech clips), and recordings that `check_voice.py` plays |
| `PLAN.md` | The plan and test results of the previous version, before it went mouse first |

## How fast, how well

### On a real Mac

From the [demo](demo.mp4), recorded on 18 Dec 2026 on a MacBook with Jev over OpenRouter, in
one take. "First action" is from the end of your speech to the start of the agent's first action
for that line, and "Done" to the end of its last; most of "Done" is the clicking, typing and app
switching you watch, not waiting for the model. The model took 0.13 to 1.6 s per step, with a
median of 0.19 s. The answers to the early request are reused only when a sentence holds one
command (with several, they mix the commands up), so a sentence with two commands waits for at
least one more request before its first action; so does a first step that must see the screen,
as the screenshot goes in a second request.

| You say | Steps | First action | Done |
|---|---|---|---|
| "Search the web for the address of Juliana's Pizza in Brooklyn." | 1 | 0.8 s | 1.5 s |
| "Copy the address and paste it into TextEdit without the formatting." | 4 | 1.7 s | 6.2 s |
| "Close the Google tab, then work out 96 divided by 3, no wait, 96 divided by 4." | 3 | 1.3 s | 6.2 s |
| "Copy the result and paste it at the end of my TextEdit doc." | 4 | 1.2 s | 5.6 s |
| "On a new line, type Sam brings the drinks." | 2 | 0.7 s | 1.7 s |
| "Make the title bold and center it." | 3 | 2.1 s | 4.4 s |
| "Stop listening." | | | 0.7 s |

Replayed as offline tests, the same seven commands cost US$0.013 on OpenRouter, US$0.0019 a
command (US$0.016 before commit 5fabc2f, which stopped Jev from taking each screenshot about 31
times a request). Real screens hold more text: adding the US$0.0007 a command that the earlier
estimate of US$0.003 allowed for it gives about US$0.0026, an estimate, not a measurement. It
leaves out early requests that go unused, which are billed too (about US$0.0004 each on rendered
screens, about US$0.0006 on real ones). Jev costs the same per token on OpenRouter as on
TypeSafe's own API (Jev 1.14: US$0.042 per million input tokens; output is free, and screenshots
count as input tokens).

### On the offline tests

On 18 December 2026, with commit 5fabc2f, the main suite had 345 cases: Jev 1.14 passed 336, 335
and 334 of them in 3 runs (97%), and Gemini Decision 2 passed 331 in one run. The measurements
below are from 17 December, when the main suite had 301 cases.

Measured on 2026-12-17 with the real Jev (`typesafe/jev-1.14`) over OpenRouter, on the offline
tests, for the mouse-first version (commit f7d9ba3) and the version before it (commit 19b1858),
which ran the main suite at the same time, so both had the same network. Each case ran 3 times.
A test command is one case: what you say, sometimes with several commands in it.

| | Before (19b1858) | Mouse first (f7d9ba3) |
|---|---|---|
| Main suite: 301 cases | 819 of 903 runs passed (90.7%) | 889 of 903 (98.4%) |
| Held-out: 131 commands never used for tuning | 321 of 393 runs (81.7%) | 350 of 393 (89.1%) |
| Waiting for Jev per test command, median | 541 ms | 456 ms |
| Waiting for Jev per test command, 90th percentile | 1693 ms | 1591 ms |
| The first request, median | 178 ms | 199 ms |
| Requests per test command | 2.41 | 1.97 |
| Screenshots sent per test command | 0.68 | 0.28 |
| Mouse actions in all runs (clicks, drags, moves, scrolls) | 392 | 459 |
| Menu commands | 78 | 258 |
| Keyboard shortcuts of an app (⌘T, ⌘W, ⌃Tab, ⌘L…) | 237 | 0 |
| Keys that mean the same everywhere (Return, ⌘C, ⌘A, Escape, arrows…) | 144 | 158 |

From the end of speech to the decision, on recorded speech (`tests/check_voice.py --jev -n 3`):
a median of 0.51 s on 5 of 6 recordings, against 0.85 to 1.24 s without the first request at
0.2 s. As 0.5 s of that is the pause it waits for, the answer was ready when you stopped
talking. A drag, which needs the screenshot, took 1.37 s. In an earlier run of the same kind
(17 December, earlier code, 6 recordings 3 times each), the first action was handed to the
simulated desktop a median of 0.71 s after speech ended (0.51 to 0.94 s). Sometimes an early
request gets no answer, and is asked again 2 s after the pause.

The misses in the main suite: typing into a field that already has text adds to it instead of
replacing it ("put lunch on friday in the subject"), "close the one you just opened" after a
new tab was opened in Terminal, and some commands that first go to another tab or browser
and then search or copy there. A request's time is measured on the Mac, from sending it to having its
answers, so it includes the network.

The held-out commands are the 49 in `tests/scenarios.py` (`--held-out`) and 82 more kept out
of this repository, so that nothing was tuned on them. Most of the misses are among the 43 kept
out for turning one command into several actions, or several commands into one: 97 of 129 runs
passed there.

## The gold pointer is the agent's

When the agent clicks, moves the mouse or drags, a big gold arrow glides there, and a ring
ripples at each click (orange for a right click). The arrow is the agent's pointer: the model is
told where its tip is and what is under it, so "click here", "scroll down here" and "drag it
there" work right after a move ([examples](commands.md#the-gold-pointer)).

macOS has only one pointer, so yours moves along with each of the agent's actions; the arrow
just makes them easy to follow. If you then move your own mouse, the arrow stays where the agent
left it, and "here" still means the arrow. It never takes a click: clicks go through it to the
app underneath. Screenshots leave it out, so it never covers what the agent reads on screen (a
tooltip under it, say). `SKYDIVE_POINTER=off` hides it; "here" is then wherever your own pointer
is.

## What each app tells it

Before each decision the agent reads what the app in front says about itself, through
Accessibility (about 35 ms): the window title, the selected text (or the selected files, rows or
messages), and an open dialog with its buttons and which ones Return and Escape press. After
each step it tells the model what changed: a new window title or selection, and things that
appeared on screen or went away. That's how "copy that", "make this bold" or "don't save" are
decided without the screenshot, and how a step whose effect is hard to see isn't done twice.

## Run

```bash
mac-agent --voice                    # from any folder (launcher in ~/.local/bin)
.venv/bin/python agent.py --voice    # speak
.venv/bin/python agent.py            # type commands
.venv/bin/python agent.py "open notes"
.venv/bin/python agent.py --local --voice    # an open model on this Mac (below)
```

| Option | What it does |
|---|---|
| `--voice` | Speak commands instead of typing them |
| `--local` | Use an open decision model on this Mac: llama.cpp's `llama-server` at `http://127.0.0.1:8080/v1/systemone`, running Liquid AI's d1-2B ([set it up](#local-models-in-detail)). With `--url` and `--model`, another server or model, but only one on this Mac |
| `--url URL` | The full URL of another server's decisions endpoint, path included, such as `http://127.0.0.1:8765/v1/systemone`. Without `--local`, give `--model` too; then what you say and the names on your screen go to that server (unencrypted with `http://`) |
| `--model NAME` | The decision model's name |
| `--no-sounds` | No sound when a command starts acting, waits for a yes, or isn't understood |
| `--voice-input PATH` | Speech from a WAV file or a FIFO instead of the microphone, in real time (for tests and demos) |
| `"a command"` | Run one command and exit |

To run it as `mac-agent` from any folder, add a launcher (run this inside the project
folder):

```bash
mkdir -p ~/.local/bin && printf '#!/bin/zsh\ncd "%s" && exec .venv/bin/python agent.py "$@"\n' "$PWD" > ~/.local/bin/mac-agent && chmod +x ~/.local/bin/mac-agent
```

If the shell then says `command not found: mac-agent`, add that folder to your PATH and open a
new terminal window:

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc
```

The first `--voice` run downloads the Whisper speech model (about 145 MB). It acts when you
pause, and prints each step in the terminal. Say "quit", "exit", "stop listening" or "goodbye"
to stop, or press Ctrl-C.

**Keyboard layout:** shortcuts are sent as key positions on a U.S. keyboard. Use the ABC or
U.S. layout while the agent runs. On other layouts a shortcut can land on a different key: on
French AZERTY, ⌘A arrives as ⌘Q and quits the app.


## Local models in detail

Open Skydive works with any server that has Jev's decisions API. `--local` expects llama.cpp's
`llama-server` (free and open source, MIT licence) on this Mac, running Liquid AI's
[d1-2B](https://huggingface.co/LiquidAI/d1-2B-GGUF). What you say and what's on your screen
stay on your Mac, and no key is needed. Local mode hasn't been tried with a real model yet:
only with a stand-in server, and its requests checked offline against llama-server's rules.

Why d1-2B: Open Skydive asks with long lists (every app on your Mac, the menu commands of the
app in front, everything on screen by name), and d1-2B takes up to 255 options in a choice
question. At 1.85 GB it is the smallest download that does. It answers all three kinds of
question Open Skydive asks (yes or no, choice and score), with probabilities. Its licence, the
LFM Open License 1.0, is free except for commercial use by an organization with US$10 million
or more in yearly revenue (non-profits that qualify are exempt).

### Set it up

1. Download llama.cpp for Macs with Apple silicon (17.8 MB, from its GitHub releases) and
   unpack it in your home folder:

   ```bash
   cd ~
   curl -LO https://github.com/ggml-org/llama.cpp/releases/download/b13467/llama-b13467-bin-macos-arm64.tar.gz
   tar -xzf llama-b13467-bin-macos-arm64.tar.gz
   ```

   d1-2B needs llama.cpp b13377 or newer, and its files, updated on 17 December 2026, need a
   change merged on 16 December, so use b13467 (18 December) or newer. Homebrew's
   `llama.cpp` was b13368 on 18 December, too old. Download it with `curl` as above:
   llama.cpp's builds aren't notarized by Apple, so macOS blocks a copy downloaded with a web
   browser.

2. Start it, and leave it running. The first start downloads d1-2B (1.85 GB) from Hugging
   Face; later starts use the saved copy.

   ```bash
   ./llama-b13467/llama-server -hf LiquidAI/d1-2B-GGUF:Q8_0 --no-mmproj \
     -ngl 99 -np 1 -c 8192 -b 8192 -ub 8192 --host 127.0.0.1 --port 8080
   ```

   | Flag | What it's for |
   |---|---|
   | `-hf LiquidAI/d1-2B-GGUF:Q8_0` | The model, from Hugging Face. Liquid AI suggests this 8-bit file or a bigger one: the 4-bit file is less exact |
   | `--no-mmproj` | Leaves out the model's picture reader, which Open Skydive doesn't use with a local model |
   | `-ngl 99` | Runs the whole model on the Mac's graphics chip |
   | `-np 1` | One request at a time |
   | `-c 8192 -b 8192 -ub 8192` | How much text it reads in one go: the model card's setting (below) |
   | `--host 127.0.0.1 --port 8080` | Only this Mac can reach it, at the address `--local` uses (llama-server's defaults, written out) |

3. In a second Terminal window, from the open-skydive folder:

   ```bash
   .venv/bin/python agent.py --local --voice
   ```

   With the `mac-agent` launcher ([Run](#run)), `mac-agent --local --voice` does the same.

**How much it reads.** Each step, Open Skydive sends one request: the screen's text and 20 to
30 questions with their options. On the 342 test screens that came to 24 questions (median; 32
at most), about 1,500 characters of screen text (3,600 at most) and 31,000 characters in all
(42,000 at most): roughly 8,000 to 10,000 tokens, a token being a word or part of one.
llama-server gives d1-2B the screen's text followed by up to 16 questions at a time, and the
screen's text with each set must fit in `-ub` tokens; it is read again for each set, one set
after another. The screen's text and the first 16 questions came to about 21,500 characters
(median; 32,000 at most), roughly 5,500 to 7,000 tokens, so 8,192 fits most requests, though
a real Mac's menus can be longer than the test screens'. If llama-server turns a request down
as too long, Open Skydive stops with its message: start llama-server again with
`-c 16384 -b 16384 -ub 16384`, which takes more memory.

**Speed.** Nobody has timed d1-2B with requests this long. In an independent benchmark,
[local-jev-bench](https://github.com/tak-bro/local-jev-bench), it answered requests of five
questions on average in 0.3 s (median) on an M3 Max, with an earlier version of its files and
of llama.cpp. Open Skydive's requests are several times longer, so expect a few seconds a step,
and more on a Mac with fewer graphics cores. In the same benchmark it got 65% of typed
decisions right.

**On another computer.** Without `--local`, `--url` can point at a server on another computer:
then what you say and the names of what's on your screen go to that computer, unencrypted if
the address starts with `http://`. With `--local`, the server must be on this Mac.

### Other models

These also take Open Skydive's long lists (255 options). None has been tried with Open Skydive.

| Model | Download | Licence | Runs with | Notes |
|---|---|---|---|---|
| [Jev-Style 2B v4](https://huggingface.co/chaoliangUNSW/Jev-Style-2B-Decision-v4-MLX) (chaoliangUNSW) | 3.8 GB, or 2.0 GB in 8-bit | Apache-2.0 | Its own server, with MLX | Trained in part on Jev's answers; 66% of typed decisions in local-jev-bench, and 1.2 to 1.9 times as long as d1-2B there |
| [H2O Lightning 4B](https://huggingface.co/h2oai/h2o-lightning-4b-gguf) (H2O.ai) | 4.5 GB | Apache-2.0 | The same llama-server | 203 of 231 on JevBench with this file in llama.cpp, says its card; not yet shown on a Mac's graphics chip |
| [d1 3B](https://huggingface.co/LiquidAI/d1-3B-GGUF) (Liquid AI) | 2.9 GB | LFM Open License 1.0 | [Ollaya](https://github.com/ollaya-dev/ollaya) | 0.650 on Ollaya's typed-decision test; the slowest here, as Ollaya reads the screen's text again for every question |

**Jev-Style 2B v4.** Install its server with [uv](https://docs.astral.sh/uv/) (on Homebrew,
`brew install uv`), start it, and leave it running:

```bash
uv tool install --python 3.12 --with "mlx==0.32.2" "jev-style[mlx]==0.6.3"
jev-style serve --release 2b-v4
```

Then, in a second window, from the open-skydive folder:

```bash
.venv/bin/python agent.py --local --url http://127.0.0.1:8765/v1/systemone --voice
```

- `--release 2b-v4` matters: without it the server runs an older, smaller model (0.8b-v3).
- The first start downloads the model from Hugging Face (3.8 GB, or 2.0 GB with
  `--precision 8bit`, which was slower in every test its maker ran on an M1 Max) and runs the
  Python file that comes with it, `jev_style_decision_mlx.py`, so you are trusting its maker's
  code.
- It reads the screen's text once per request, and each question, with that text, may have up
  to 32,768 tokens. Its card gives about 1,400 tokens a second on an M1 Max, so a 13,000-token
  request would take about 9 s there.
- It learned in part from Jev's answers, taken through TypeSafe's public API: check TypeSafe's
  terms before you use it for work.

**H2O Lightning 4B** runs on the same llama-server, with the flags from its card. Start it
instead of d1-2B, and `--local` works as it is:

```bash
./llama-b13467/llama-server -hf h2oai/h2o-lightning-4b-gguf:Q8_0 --no-mmproj \
  -ngl 99 -np 1 -c 40960 --no-kv-unified --host 127.0.0.1 --port 8080
```

Its card covers only processors and NVIDIA graphics cards (its score is from an NVIDIA RTX PRO
6000), so it may run slowly on a Mac, or not on its graphics chip.

**d1 3B in Ollaya.** [Ollaya](https://github.com/ollaya-dev/ollaya) (open source, not part of
Ollama or TypeSafe) runs open decision models on Macs with Apple silicon and macOS 14 or
newer. Its install script gives you the `ollaya` command (its command-line tools aren't
notarized by Apple); `d1:3b` needs Ollaya 0.13.0 or newer. Then download the model once and
start the server:

```bash
curl -fsSL https://ollaya.dev/install.sh | sh
ollaya pull d1:3b
ollaya serve
```

Then, in a second window, from the open-skydive folder:

```bash
.venv/bin/python agent.py --local --url http://127.0.0.1:11435/v1/decisions --model d1:3b --voice
```

Ollaya listens on `127.0.0.1:11435`; if you change the port with `OLLAYA_HOST`, change it in
that URL too. It wants a key only if you set `OLLAYA_API_KEY`; then give Open Skydive the same
key with `DECISIONS_KEY`.

**Other servers.** Any server with the same API should work, given its full URL with `--url`,
for example Kev's server or the Llama app for macOS (whose built-in llama.cpp was too old for
d1-2B on 18 December 2026). None has been tried.

### Models left out

Looked at on 18 December 2026:

- **Winnow E4B, Credence v1, OpenJev and snap** take at most 64, 64, 52 and 26 options in a
  question, and every Open Skydive request has a longer list (93 apps on the test Mac; a
  median of 156 commands in a menu question). OpenJev is also a 27B-class model (19.4 GB at 4
  bits) under a non-commercial licence (CC BY-NC 4.0).
- **laya** reads only 512 to 1,024 tokens, less than most screens.
- **Intern-Decision 2B and 0.8B** scored best in local-jev-bench (79% and 76% of typed
  decisions), but come with only a Python script, no server Open Skydive can talk to.
- **Clef-flash** was the most accurate in local-jev-bench (71% of typed decisions), but it is
  a 9B model, took 1.1 to 2.2 s for small requests on an M3 Max, and may not work with stock
  llama.cpp.
- **Kev-4B** took about 2.4 times as long as d1-2B, is a 9.4 GB download, and had the weakest
  long-list result of the models ranked.
- **pplx-decider** and **Decision3-nano** run only on the processor on a Mac (3 to 10 s for
  small requests).
- **T-Decision-1** needs its makers' Python adapter, which reads the screen's text again for
  every question, and its card doesn't say whether it runs on a Mac's graphics chip.
- **Jev-Style 2B in Ollaya** (`jev-style:2b`) can't be downloaded from Ollaya yet, and is the
  older v3.

### What is different with a local model

- **No screenshot.** Open Skydive sends a local model text only, with no box questions: the
  names of what's on screen (buttons, fields, links, lines of text, read by Accessibility and
  macOS text recognition on your Mac), and the model picks what to click by name. An
  icon-only button that has no Accessibility name can't be clicked. If a server takes
  screenshots and box questions the way Jev does, set `DECISIONS_PICTURES=1`.
- **Long lists.** One question lists every app on your Mac (over 90 on the Mac Open Skydive
  was tested on), one the menu commands of the app in front (about 160 in a typical app, up
  to 254 in one question), and others everything on screen by name. Every list is kept to 255
  options, d1-2B's limit.
- **A request turned down stops it.** If the server turns a request down (llama-server answers
  400, Ollaya 422), Open Skydive stops and shows the server's message instead of guessing.
- **Tuned with Jev.** The wording and thresholds were tuned with Jev. Run the offline tests
  with your model to see how it does (below).
- **Licences differ by model.** Check a model's licence before you use it for work.


## Settings

| Environment variable | Default | What it does |
|---|---|---|
| `OPENROUTER_API_KEY` | not set | The OpenRouter key; when it isn't set, the key is read from the Keychain |
| `DECISIONS_MODEL` (or `JEV_MODEL`) | `typesafe/jev-1.14`; `d1-2b` with `--local` (llama-server ignores the name) | The decision model |
| `DECISIONS_URL` (or `JEV_URL`) | `https://openrouter.ai/api/v1/decisions`; `http://127.0.0.1:8080/v1/systemone` with `--local` | Another server with the same API (with `--local`, one on this Mac). OpenRouter is always reached over HTTPS |
| `DECISIONS_KEY` | not set | A key for a server other than OpenRouter, if it wants one |
| `DECISIONS_PICTURES` | `1` on OpenRouter, `0` elsewhere | Whether the model gets screenshots; of the models on OpenRouter, only Jev also gets box questions |
| `WHISPER_MODEL` | `mlx-community/whisper-base-mlx` | The speech model. `mlx-community/whisper-small-mlx` is more accurate but about 3x slower |
| `WHISPER_LANGUAGE` | `en` | The language to transcribe. Another code, such as `de`, transcribes that language |
| `EARLY_S` | `0.2` | Seconds of quiet before Whisper writes down what you said and the first request goes out |
| `PAUSE_S` | `0.5` | Seconds of quiet before it acts |
| `SKYDIVE_POINTER` | on | `off` hides the gold pointer |
| `SKYDIVE_SOUNDS` | on | `off` plays no sounds (the same as `--no-sounds`); `silent` prints the `(sound: …)` lines without playing them |
| `AGENT_LOG` | on | `0` saves nothing to `logs/` |

Thresholds are at the top of `agent.py`.

## Offline tests

The tests run the real agent and the real decision model on rendered Mac screens: Safari,
Chrome, Finder, Notes, TextEdit, Mail, Calculator, System Settings, Spotlight and dialogs. A
stand-in for the Mac checks each click and key instead of doing it, and shows the screen that
would follow. A case passes only if every action matches, in order, with nothing extra. With
Jev they need the API key but no permissions.

```bash
.venv/bin/python tests/render.py               # once, and after changing tests/screens.py
.venv/bin/python tests/run.py -j 8             # the main suite
.venv/bin/python tests/run.py web calc -j 8    # some groups or cases
.venv/bin/python tests/run.py --failed -j 8    # only what failed in the last run
.venv/bin/python tests/run.py --held-out -j 8  # commands never used for tuning
.venv/bin/python tests/run.py --check          # only check the scenarios
.venv/bin/python tests/check_menus.py          # history and bookmarks stay out of the menu list
.venv/bin/python tests/check_voice.py          # the voice path, timed, with a stand-in for Jev
.venv/bin/python tests/check_voice.py --jev -n 3   # the same with Jev, 3 rounds
.venv/bin/python tests/check_select.py         # where text selections start and end (no model)
.venv/bin/python tools/record_demo.py --selftest   # the demo recorder, on a stand-in screen
```

The groups are `apps`, `web`, `text`, `finder`, `dlg`, `menu`, `calc`, `sys`, `win`, `mouse`,
`sp` (speech: pauses, several commands, chatter), `icon`, `form`, `safe`, `sound` (which sound
a command makes), `demo` (an earlier demo's lines), `demo4` (the scenes of the demo in the
video), `exp` (first get to a tab, file, paragraph, app or field, then act on it) and `atom`
(54 cases of one command becoming several actions, several commands becoming one, tabs in
Finder and Terminal, and what the agent remembers). A name picks the cases that start with it,
so `demo` also runs `demo4`. The 49 held-out cases (`hold-…`) run only with `--held-out`. `--repeat N` runs each case N times; `--no-log` saves no screenshots or
answers.

`check_voice.py` plays speech made with `say -o` (written to a file, never played aloud) and
the recordings in `docs/demo/voice` to the agent in real time, on the stand-in Mac. It needs no
microphone and moves nothing on your screen.

With a local model, point them at it with the environment variables above (and fewer at a
time, `-j 2`):

```bash
DECISIONS_URL=http://127.0.0.1:8080/v1/systemone DECISIONS_MODEL=d1-2b .venv/bin/python tests/run.py -j 2
```

Screenshots and decisions for each case go to `tests/out/` (the last 3 runs are kept). The
screens render at your display's scale: 2880×1800 on a Retina display, which is what the
results above used.

## The demo video

The demo was recorded on a real Mac with `tools/record_demo.py`: the real screen, the real
agent and Jev's real decisions, in one take. The spoken lines are text-to-speech clips
(`docs/demo/voice/<scene>.wav`) fed to the agent as microphone audio, so nothing plays out
loud. The recorder sets the scene up (a sample document in TextEdit, Calculator, a Safari
window), hides other apps without quitting them, checks each scene's result, and stops at once
if a page could show something private. Afterwards it adds the captions and the music written
for the video and, with `--tighten`, cuts the still seconds between commands (never while the
agent works or its effects still move on screen; the video says so). It writes `demo.mp4` and
`demo.gif` to `out/` in its work folder (`/tmp/open-skydive-demo-<time>`, or the folder given
with `--out`), never over files already there unless you add `--overwrite`; copy them to
`docs/` yourself. It needs ffmpeg (`brew install ffmpeg`) and takes over the screen for a few
minutes, so run it only with nothing private open.

```bash
.venv/bin/python tools/record_demo.py                                  # the plan and the checks; does nothing
.venv/bin/python tools/record_demo.py --record --yes --tighten         # set the scene up and record
.venv/bin/python tools/record_demo.py --remake <its folder> --tighten   # the video again
```

The previous demo, made from rendered test screens instead of a recording, came from
`tools/make_demo.py`.

## Privacy

With Jev, requests go to OpenRouter, which passes them to TypeSafe. Each command starts with a
request without a screenshot. It holds:

- what you said, and your last 5 commands with what was done for them;
- what the last 2 other apps or tabs you used showed: the app, the tab or window title, the
  titles of its tabs (up to 8, 30 characters each), what was selected there (up to 60
  characters), and up to 300 characters of their text;
- the app in front, its window title, what has keyboard focus, and an open dialog's text and
  buttons;
- the selected text (up to 300 characters), or the selected files, rows or messages in any app
  (up to 12, 70 characters each);
- the names of up to 150 things on screen: buttons, links, fields, and lines of text read from
  the screen (up to 80 characters each);
- the front app's menu commands, but not the lists of your own things in them: recent files
  and folders, the pages in a browser's History and Bookmarks menus, and the window list.
  Chrome's Profiles menu, which lists your profile names, is left out only when Chrome runs
  in English;
- the names of your apps, running and installed (up to 254), to pick one to open;
- where the agent's pointer is and what is under it, and what changed after the last step.

A second request sends a screenshot of the main display, 768 px wide (wider on an ultra-wide
display, so its short side stays 288 px), with the names of up to 253
things on screen, when the step has to find something on screen (click, drag, select, move the
mouse, or scroll in a part of the window you named), or when the answers without it are unsure
or don't make a step. A scroll where you didn't say where sends the screenshot too, in a
short request of its own that asks where to scroll. When the thing to click is small, a
sharper crop around it (up to 1024 px) follows. Close anything private before giving a
command. TypeSafe says Jev's image
and box features aren't ready for production yet.

With a local model (`--local`), requests go only to the server on this Mac, and none of this
leaves it. The speech model is downloaded from Hugging Face on the first run, and llama-server
downloads d1-2B from there on its first start (when it starts again, it may check there for a
newer copy); what you say and what's on your screen never go there. Screenshots and decisions
are saved in `logs/` on your Mac (`AGENT_LOG=0` turns that off).

## Known limits

- It only acts. It doesn't talk and can't answer questions; it prints what it did in the
  terminal.
- Drag and drop between windows, games, canvas apps (Figma, maps) and apps without
  Accessibility labels rely on Jev's box alone.
- Chrome hides web-page elements from Accessibility unless asked. The agent asks, but this is
  untested on a real Mac; on-screen text and boxes cover pages either way.
- Screenshots cover the main display only.
- Menu commands are pressed through Accessibility: the gold pointer goes to the menu's name, but
  the menu doesn't drop down on screen.
- macOS has one pointer: yours jumps to each spot the agent clicks, and only the gold pointer
  glides there.
- Whisper base can mishear rare words, even with the hints.
- Shortcuts need the ABC or U.S. keyboard layout (see [Run](#run)).
- A local model gets no screenshot (see [Local models in detail](#local-models-in-detail)).
- When the words to select sit in a coloured box, as Google's answers draw an address, the
  selection can take the space before them: the demo's pasted address starts with one.
- The offline tests don't cover real screenshots, the real timing of clicks and typing, or
  speech.