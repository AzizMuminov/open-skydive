<h1 align="center">
  <img src="docs/banner.png" alt="Open Skydive" width="640">
</h1>

<p align="center">
  Voice control for macOS. A decision model answers typed questions about each step,
  and the agent acts with the mouse and keyboard, in front of you.
</p>

<p align="center">
  <img alt="macOS on Apple silicon" src="https://img.shields.io/badge/macOS-Apple_silicon-000000?logo=apple&logoColor=white">
  <img alt="Python 3.13" src="https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white">
  <img alt="Status: prototype" src="https://img.shields.io/badge/status-prototype-E8833A">
</p>

<p align="center">
  <a href="#installation">Installation</a> ·
  <a href="#demo">Demo</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#decision-models">Decision models</a> ·
  <a href="docs/commands.md">All commands</a>
</p>

<p align="center">
  <a href="docs/demo.mp4"><img src="docs/demo.gif" alt="Open Skydive on a real Mac: asked by voice, it searches the web for a pizza place's address, then copies just the address into TextEdit" width="640"></a>
  <br>
  <sub>One take on a real Mac, 18 December 2026. The spoken commands are text-to-speech clips; pauses
  between commands are shortened, actions run at real speed.
  <a href="docs/demo.mp4">Full video with sound</a> (67 s).</sub>
</p>

Open Skydive transcribes speech on the Mac with local ASR (Whisper), asks a decision model typed
questions about each step, and acts on the answers in the foreground. The decision model is your
choice: Jev 1.14 on OpenRouter by default (about US$0.003 per command), another model on
OpenRouter, or one running on the Mac for free.

## Installation

You need a Mac with Apple silicon, [uv](https://docs.astral.sh/uv/) (`brew install uv`) and an
[OpenRouter](https://openrouter.ai) API key, or a [model on the Mac](#local-mode).

```bash
git clone https://github.com/AzizMuminov/open-skydive.git && cd open-skydive
uv venv --python 3.13 .venv && uv pip install --python .venv/bin/python -r requirements.txt
security add-generic-password -a "$USER" -s openrouter-api-key -w
```

The last command stores the API key in the Keychain; it asks for the key, so the key stays out of
files and the shell history. In System Settings > Privacy & Security, turn on **Screen
Recording**, **Accessibility** and **Microphone** for your terminal app, reopen it, then run:

```bash
.venv/bin/python agent.py --voice
```

Say a command and pause. "Stop listening" or Ctrl-C ends the session. The speech model (145 MB)
downloads on first use. Use the ABC or U.S. input source, as shortcuts are sent as U.S. key
positions. Other options: [docs/how-it-works.md](docs/how-it-works.md#run).

## Demo

| Spoken command | Result | End of speech to last action |
|---|---|---|
| "Search the web for the address of Juliana's Pizza in Brooklyn." | Opened Google's results in a new Safari tab | 1.5 s |
| "Copy the address and paste it into TextEdit without the formatting." | Selected the address in Google's answer, copied it, switched to TextEdit and pasted it as plain text | 6.2 s |
| "Close the Google tab, then work out 96 divided by 3, no wait, 96 divided by 4." | Closed the tab, then computed 96 ÷ 4 in Calculator | 6.2 s |
| "Copy the result and paste it at the end of my TextEdit doc." | Copied 24 from Calculator and pasted it at the end of the document | 5.6 s |
| "On a new line, type Sam brings the drinks." | Started a new line and typed the text | 1.7 s |
| "Make the title bold and center it." | Selected the title, then Format > Font > Bold and Format > Text > Center | 4.4 s |
| "Stop listening." | Stopped | 0.7 s |

Times include pointer movement, typing and app switching. The decision model (Jev 1.14) took a
median of 0.19 s per step.

## How it works

For each step, Open Skydive sends the decision model one request: what was said, the last few
commands and what is on screen, with typed questions (choice, yes/no, score). The options come from
the Mac's accessibility API (apps, menu commands, buttons, links, lines of text), so it can only
pick targets that exist. A screenshot is added only when a step has to find something visually. No
chat model, no keyword matching.

<p align="center">
  <img src="docs/one-step.png" alt="One step from the offline tests: the command 'drag report.pdf to the downloads folder', a rendered Finder screen, and the decision model's answers to two requests, with how sure it was of each" width="100%">
</p>

It handles several commands in one sentence, corrections ("96 divided by 3, no wait, 96 divided
by 4") and words such as "this" and "here". It acts after 0.5 s of silence and asks for a spoken
"yes" before sending a message, deleting permanently or buying.
[Details](docs/how-it-works.md)

## Example commands

| Command | Action |
|---|---|
| "Open Safari and go to youtube.com" | Opens Safari, then the site |
| "Close the second tab" | Clicks the second tab, then File > Close Tab |
| "Search wikipedia for vanilla" | Clicks the site's search field, types "vanilla", presses Return |
| "Open Finder, go to downloads and switch to list view" | Opens Finder, opens Downloads, clicks the list view button |
| "Drag report.pdf to the downloads folder" | Drags the file onto the folder in the sidebar |
| "What's 10,241 times 10,000" | Types `10241*10000=` into Calculator |
| "Send the email" | Waits for a spoken "yes" first |

All commands: [docs/commands.md](docs/commands.md)

## Decision models

Jev 1.14 on OpenRouter is the default. To use another model on OpenRouter:

```bash
DECISIONS_PICTURES=0 .venv/bin/python agent.py --voice --model google/gemini-decision-2
```

Screenshot steps work only with Jev so far, so `DECISIONS_PICTURES=0` turns them off; a target with
no name, such as some icons, then can't be clicked.

### Local mode

`--local` uses a decision model running on the Mac, such as Liquid AI's d1-2B: free, and nothing
leaves the Mac. Not yet tested with a real model; Ollama support is in progress.
[Setup](docs/how-it-works.md#local-models-in-detail)

## Test results

The offline tests render Mac screens (Safari, Finder, TextEdit, Mail, System Settings and others)
and ask the real model, while a stand-in for the Mac checks every click and key. With Jev 1.14 on
17 December 2026: 889 of 903 runs (98.4%) on the main suite of 301 cases, and 350 of 393 runs (89%)
on 131 commands worded in ways it was never tuned on.
[Details](docs/how-it-works.md#how-fast-how-well)

## Privacy

- Speech is transcribed on the Mac.
- With a model on OpenRouter, each step sends the transcript, the last few commands and what is on
  screen by name to OpenRouter and the model's provider, plus a screenshot when a step needs one.
  [What is sent](docs/how-it-works.md#privacy)
- In local mode nothing leaves the Mac.
- Screenshots and decisions are logged in `logs/` on the Mac; `AGENT_LOG=0` turns this off.

## Limitations

- Apple silicon, main display and English only; runs from a terminal.
- It acts; it doesn't speak or answer questions.
- "Quit" alone ends Open Skydive. To quit an app, name it: "quit Safari".
- macOS has one pointer, so yours moves with each click.
- Text copied from a coloured box, as in Google's address card, can start with a space, as in the
  demo.

[All known limits](docs/how-it-works.md#known-limits)

## Documentation

- [docs/commands.md](docs/commands.md): every supported command
- [docs/how-it-works.md](docs/how-it-works.md): the questions, measurements, settings, offline
  tests and local models
- [docs/comparison.md](docs/comparison.md): speed and cost of similar open-source projects
