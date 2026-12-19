<h1 align="center">
  <img src="docs/banner.png" alt="Open Skydive" width="640">
</h1>

<p align="center">
  Voice control for macOS. A decision model answers typed questions about each step,<br>
  and the agent acts with the mouse and keyboard, in front of you.
</p>

<p align="center">
  <img alt="macOS on Apple silicon" src="https://img.shields.io/badge/macOS-Apple_silicon-000000?logo=apple&logoColor=white">
  <img alt="Python 3.13" src="https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white">
  <a href="https://openrouter.ai/typesafe/jev-1.14"><img alt="Decision model: Jev 1.14" src="https://img.shields.io/badge/decision_model-Jev_1.14-C9A227"></a>
  <a href="#local-mode"><img alt="Local mode: llama.cpp" src="https://img.shields.io/badge/local_mode-llama.cpp-4B5563"></a>
  <img alt="Status: prototype" src="https://img.shields.io/badge/status-prototype-E8833A">
</p>

<p align="center">
  <a href="#installation">Installation</a> ·
  <a href="#demo">Demo</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#comparison-with-similar-projects">Comparison</a> ·
  <a href="#local-mode">Local mode</a> ·
  <a href="docs/commands.md">All commands</a>
</p>

<p align="center">
  <a href="docs/demo.mp4"><img src="docs/demo.gif" alt="Open Skydive on a real Mac: asked by voice, it searches the web for a pizza place's address, then copies just the address into TextEdit" width="640"></a>
  <br>
  <sub>One take on a real Mac with Jev, 18 December 2026. The spoken commands are text-to-speech clips fed in as
  microphone audio; pauses between commands are shortened, actions play at real speed.
  <a href="docs/demo.mp4">Full video with sound</a> (67 s).</sub>
</p>

Open Skydive transcribes speech on the Mac with Whisper, asks a decision model typed questions
about each step (is this a command, which app, which element on screen, what to type), and
carries out the answers in the foreground. The default decision model is TypeSafe's Jev, through
OpenRouter, at about US$0.003 per command. A model running on the Mac can be used instead, with no
API key and no cost; that mode has not been tested with a real model yet.

## Installation

You need a Mac with Apple silicon, [uv](https://docs.astral.sh/uv/) (`brew install uv`) and an
[OpenRouter](https://openrouter.ai) API key.

```bash
git clone https://github.com/AzizMuminov/open-skydive.git && cd open-skydive
uv venv --python 3.13 .venv && uv pip install --python .venv/bin/python -r requirements.txt
```

Store the API key in the Keychain. The command asks for the key, so it stays out of files and the
shell history:

```bash
security add-generic-password -a "$USER" -s openrouter-api-key -w
```

In System Settings > Privacy & Security, turn on **Screen Recording**, **Accessibility** and
**Microphone** for your terminal app, then quit and reopen it. Then run:

```bash
.venv/bin/python agent.py --voice
```

Say a command and pause. "Stop listening" or Ctrl-C ends the session; without `--voice`, you type
the commands. The speech model (about 145 MB) downloads on first use. Shortcuts are sent as U.S.
key positions, so use the ABC or U.S. input source. To run without an API key, see
[Local mode](#local-mode); for other options, [docs/how-it-works.md](docs/how-it-works.md#run).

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

The times include pointer movement, clicks, typing and app switching. The model took a median of
0.19 s per step.

## How it works

For each step, Open Skydive sends the decision model one request: a text description of the
moment (what was said, the last few commands, what is on screen) and typed questions (choice,
yes/no, score). The options come from the Mac itself, through the accessibility API: the apps, the
front app's menu commands, and the buttons, links and lines of text on screen. So it can only pick
targets that exist. A screenshot is added only when a step has to find something visually. There
is no chat model and no keyword matching.

<p align="center">
  <img src="docs/one-step.png" alt="One step from the offline tests: the command 'drag report.pdf to the downloads folder', a rendered Finder screen, and Jev's answers to two requests, with how sure it was of each" width="100%">
</p>

It handles several commands in one sentence, corrections ("96 divided by 3, no wait, 96 divided
by 4") and words such as "this" and "here". It acts after 0.5 s of silence, plays a swoosh when it
starts, and asks for a spoken "yes" before sending a message, deleting permanently or buying.
Details: [docs/how-it-works.md](docs/how-it-works.md).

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

## Comparison with similar projects

OpenAI's Skydive, in the ChatGPT desktop app since 14 December 2026, is closed source.
[awesome-skydive-alternatives](https://github.com/manuelpaulo/awesome-skydive-alternatives)
indexes about 255 related open-source repositories. The table shows the most-starred projects that
publish speed or cost figures, as of 18 December 2026. Each measured on its own machines and
tasks, so the figures are rough guides only.

| Project | Speed, as published | Cost, as published |
|---|---|---|
| Open Skydive | 0.19 s per step, median (Jev, real Mac) | About US$0.003 per command |
| [Freefall](https://github.com/walidboulanouar/freefall) | 1.2 s to first token (Gemini 3.1 Flash Lite), plus about 0.4 s for a safety check before a click | US$0.0012 to 0.0023 per test task (estimate) |
| [Opensky](https://github.com/saadkamal/opensky) | 1.2 to 1.3 s from end of speech to the first action (Gemini Live, simulated desktop); 3.5 s (ChatGPT, Linux) | A ChatGPT plan, US$0 with its local model, or US$0.02 to 3.08 an hour with API keys (estimate) |
| [DeskDive](https://github.com/lymvista/DeskDive) | 1.36 s to first token (DeepSeek, Linux); local decision models 0.01 to 0.17 s (RTX 4090) | US$0 with local models |
| [airglide](https://github.com/castor639/airglide) | 2.8 s per step, median (gpt-6-luna) | Not published |
| [iCode Dive](https://github.com/icodehq/icode-dive) | 6.1 s for a one-click test task, whole turn, median (Gemini Live) | Not published |
| [Valen-Team/open-skydive](https://github.com/Valen-Team/open-skydive) | 0.33 to 0.50 s per action, median (DeepSeek, Linux); 0.10 to 0.23 s per decision (its decision model) | Not published |
| [localdive](https://github.com/EschatiaLabs/localdive) | Not published for Macs | US$0 (local) |

Jev's 0.19 s per step is shorter than the 0.33 to 3.5 s reported for general-purpose models, but
decision models are as fast elsewhere, and Freefall and Valen can use Jev too. Open Skydive also
waits for 0.5 s of silence before it acts. US$0.003 per command is more than the cheapest cloud
setups (US$0.0008 to 0.0023: Freefall, and Opensky with DeepSeek) and less than realtime speech
models (US$0.007 to 0.10 per command in Opensky's estimates). Local models cost nothing.

## Local mode

Local mode runs an open decision model on the Mac with
[llama.cpp](https://github.com/ggml-org/llama.cpp): no API key, no cost per command, and nothing
leaves the Mac. The default model is Liquid AI's [d1-2B](https://huggingface.co/LiquidAI/d1-2B-GGUF)
(1.85 GB). It has only been tested against a stand-in server, not the real model, so expect more
misses and slower steps than with Jev. Local models get no screenshots, so a button that is only
an icon can't be clicked.

```bash
cd ~
curl -LO https://github.com/ggml-org/llama.cpp/releases/download/b13467/llama-b13467-bin-macos-arm64.tar.gz
tar -xzf llama-b13467-bin-macos-arm64.tar.gz
./llama-b13467/llama-server -hf LiquidAI/d1-2B-GGUF:Q8_0 --no-mmproj \
  -ngl 99 -np 1 -c 8192 -b 8192 -ub 8192 --host 127.0.0.1 --port 8080
```

Then, in a second terminal, in the open-skydive folder: `.venv/bin/python agent.py --local --voice`.
If a request is too large for llama.cpp's batch, restart llama-server with
`-c 16384 -b 16384 -ub 16384`.

<details>
<summary>Other local models</summary>

These accept lists this long but have not been tested with Open Skydive yet:
[Jev-Style 2B v4](https://huggingface.co/chaoliangUNSW/Jev-Style-2B-Decision-v4-MLX),
[H2O Lightning 4B](https://huggingface.co/h2oai/h2o-lightning-4b-gguf) and
[d1 3B](https://huggingface.co/LiquidAI/d1-3B-GGUF). Setup for each:
[docs/how-it-works.md](docs/how-it-works.md#local-models-in-detail).

</details>

## Test results

The offline tests render Mac screens (Safari, Finder, TextEdit, Mail, System Settings and others)
and ask the real model, while a stand-in for the Mac checks every click and key. With Jev on 17
December 2026: 889 of 903 runs (98.4%) on the main suite of 301 cases, and 350 of 393 runs (89%)
on 131 commands worded in ways it was never tuned on.
[The misses, and how to run the tests](docs/how-it-works.md#how-fast-how-well)

## Privacy

- Speech recognition runs on the Mac. With Jev, each command sends the transcript, the last few
  commands and what is on screen by name (buttons, links, lines of text, the selected text, the
  apps, and a little about the apps or tabs used just before) to OpenRouter and TypeSafe, plus a
  screenshot when a step needs one. [Exactly what is sent](docs/how-it-works.md#privacy)
- In local mode nothing leaves the Mac.
- Screenshots and decisions are saved in `logs/` on the Mac; `AGENT_LOG=0` turns this off.

## Limitations

- Apple silicon only, main display only, English only; runs from a terminal.
- It acts; it does not speak or answer questions.
- "Quit" on its own ends Open Skydive. To quit an app, name it: "quit Safari".
- macOS has one pointer, so your pointer moves with each click.
- Text selected inside a coloured box, as in Google's address card, can include the space before
  it: the address pasted in the demo starts with a space.

[All known limits](docs/how-it-works.md#known-limits)

## Documentation

- [docs/commands.md](docs/commands.md): every supported command
- [docs/how-it-works.md](docs/how-it-works.md): the questions, measurements, settings, offline
  tests and local models
