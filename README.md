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
  <a href="#installation">Installation</a> · <a href="#demo">Demo</a> ·
  <a href="#comparison">Comparison</a> · <a href="#how-it-works">How it works</a> ·
  <a href="#decision-models">Decision models</a> · <a href="docs/commands.md">All commands</a>
</p>

<p align="center">
  <a href="docs/demo.mp4"><img src="docs/demo.gif" alt="Open Skydive on a real Mac: asked by voice, it searches the web for a pizza place's address, then copies just the address into TextEdit" width="640"></a>
  <br>
  <sub>One take on a real Mac, 18 December 2026: text-to-speech commands, shortened pauses, actions
  at real speed. <a href="docs/demo.mp4">Full video with sound</a> (67 s).</sub>
</p>

- **Fast:** the first action starts 0.7 to 0.8 s after you stop talking, or 1.2 to 2.1 s when it
  must ask the model again first: for two commands in a sentence, or to see the screen (Jev 1.14,
  real Mac, one take).
- **Cheap:** an estimated US$0.0026 per command with Jev 1.14 on OpenRouter, less than paid
  realtime speech models, and no subscription, unlike Skydive ([comparison](#comparison)).
- **Any decision model:** we recommend Jev 1.14; [others work too](#decision-models).
- **On the Mac:** speech recognition with local ASR (Whisper); no audio leaves the Mac.

## Installation

You need a Mac with Apple silicon, [uv](https://docs.astral.sh/uv/) (`brew install uv`) and an
[OpenRouter](https://openrouter.ai) API key.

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

| Spoken command | Result | First action | Done |
|---|---|---|---|
| "Search the web for the address of Juliana's Pizza in Brooklyn." | Opened Google's results in a new Safari tab | 0.8 s | 1.5 s |
| "Copy the address and paste it into TextEdit without the formatting." | Selected the address in Google's answer, copied it, switched to TextEdit and pasted it as plain text | 1.7 s | 6.2 s |
| "Close the Google tab, then work out 96 divided by 3, no wait, 96 divided by 4." | Closed the tab, then computed 96 ÷ 4 in Calculator | 1.3 s | 6.2 s |
| "Copy the result and paste it at the end of my TextEdit doc." | Copied 24 from Calculator and pasted it at the end of the document | 1.2 s | 5.6 s |
| "On a new line, type Sam brings the drinks." | Started a new line and typed the text | 0.7 s | 1.7 s |
| "Make the title bold and center it." | Selected the title, then Format > Font > Bold and Format > Text > Center | 2.1 s | 4.4 s |
| "Stop listening." | Stopped | | 0.7 s |

Seconds after you stop talking. When a sentence holds two commands, or the first step must see the
screen, the first action waits for at least one more request to the model. "Done" includes pointer
movement, typing and app switching; Jev 1.14 took 0.19 s per step (median).

## Comparison

| Project | End of speech to first action | Cost | Local model | Platforms |
|---|---|---|---|---|
| Open Skydive | 0.7 to 0.8 s, or 1.2 to 2.1 s when it must ask the model again first (two commands in a sentence, or to see the screen); real Mac, one take. 0.71 s median on a simulated desktop (earlier code) | About US$0.0026 per command, estimated (Jev 1.14) | In progress | macOS (Apple silicon) |
| [Skydive](https://openai.com/index/meet-skydive/) (OpenAI, closed source) | Not published; often starts before you finish talking | ChatGPT Pro or Business Premium, from US$100 a month | No | macOS 26+, Windows |
| [Valen-Team/open-skydive](https://github.com/Valen-Team/open-skydive) | 0.88 s to a click for one command (Linux); with several in a sentence, it clicks before you finish | Not published | Yes | macOS (Apple silicon), Windows, Linux; desktop control on macOS and Windows is experimental |
| [Opensky](https://github.com/saadkamal/opensky) | 1.16 to 1.31 s from the end of the audio clip to an action handed to a simulated desktop (Gemini Live) | A ChatGPT plan, or about US$0.0008 (DeepSeek) to 0.10 (Gemini Live) per command of one action and a check, from its hourly estimates | Yes | macOS (Apple silicon), Windows, Linux |
| [Freefall](https://github.com/walidboulanouar/freefall) | 2.1 to 2.5 s hands-free, on a simulated app with the model's time as a fixed stand-in | US$0.0012 to 0.0023 per test task (estimate) | Yes | macOS (Apple silicon); Windows, Linux in preview |
| [DeskDive](https://github.com/lymvista/DeskDive) | Not published | US$0 with local models; not published for API models | Yes | Linux, macOS, Windows |

Each project measured on its own machines and tasks: rough guides only. Per command, Open Skydive
costs less than realtime speech models at paid rates (US$0.007 to 0.10 in Opensky's estimates);
some cloud setups cost about the same or less (US$0.0008 to 0.0023 a command or test task), and
local models nothing. More projects, and sources: [docs/comparison.md](docs/comparison.md)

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
"yes" before sending a message, deleting permanently or buying. [Details](docs/how-it-works.md)

## Example commands

| Command | Action |
|---|---|
| "Open Safari and go to youtube.com" | Opens Safari, then the site |
| "Open Finder, go to downloads and switch to list view" | Opens Finder, opens Downloads, clicks the list view button |
| "Drag report.pdf to the downloads folder" | Drags the file onto the folder in the sidebar |
| "Send the email" | Waits for a spoken "yes" first |

All commands: [docs/commands.md](docs/commands.md)

## Decision models

Any decision model on OpenRouter works; we recommend Jev 1.14, the default. To use another one:

```bash
.venv/bin/python agent.py --voice --model google/gemini-decision-2
```

| Model on OpenRouter | [Tests](#test-results) passed, of 345 (18 Dec 2026) | Cost of the 345 tests, per run |
|---|---|---|
| Jev 1.14 (`typesafe/jev-1.14`), the default | 336, 335 and 334 (3 runs) | US$0.32 to 0.33 |
| Gemini Decision 2 (`google/gemini-decision-2`) | 331 | US$0.50 |
| Jev 1.16 (`typesafe/jev-1.16`) | 326 and 330 (2 runs) | US$0.13 at half price (at TypeSafe until 31 Dec 2026), US$0.26 at full price |
| Liquid d1.3 (`liquid/d1.3`) | 302 | US$0.09 |
| Baseten groundhog-1 (`baseten/groundhog-1`) | 279, with 145 requests rate-limited and 1 over its 512-option limit | US$0.19 |
| Microsoft Decision 1.1 (`microsoft/microsoft-decision-1.1`) | 268 | US$0.21 |
| Baseten elephant-1 (`baseten/elephant-1`) | 235, with 1 request over its 512-option limit | US$0.18 |
| Respan span-02 (`respan/span-02`) | 208 | US$0.10 |
| Perplexity pplx-decider-flash v1.2 (`perplexity/pplx-decider-flash-v1.2`) | 176 | US$0.05 |

Jev 1.14 passed the most tests and all 7 demo commands offline (Jev 1.16: 5). Other models pick what
to click by name, as only Jev can point at a spot in a screenshot; unnamed icons can't be clicked.
Jev costs the same per token on OpenRouter as on TypeSafe's own API; OpenRouter adds 5.5% when you
buy credits by card.

**Local mode:** `--local` uses a decision model running on the Mac, such as Liquid AI's d1-2B:
free, and nothing leaves the Mac. Not yet tested with a real model; Ollama support is in progress.
[Setup](docs/how-it-works.md#local-models-in-detail)

## Test results

The offline tests render Mac screens (Safari, Finder, Mail and others) and ask the real model, while
a stand-in for the Mac checks every click and key. On 18 December 2026, Jev 1.14 passed 336, 335 and
334 of the 345 test cases in 3 runs (97%); on 17 December it passed 89% of runs on 131 commands
never used for tuning. [Details](docs/how-it-works.md#on-the-offline-tests)

## Privacy

- Speech is transcribed on the Mac; in local mode nothing leaves it.
- With a model on OpenRouter, each step sends the transcript, the last few commands and what is on
  screen by name to OpenRouter and the model's provider, plus a screenshot when a step needs one.
  [What is sent](docs/how-it-works.md#privacy)
- Screenshots and decisions are logged in `logs/` on the Mac; `AGENT_LOG=0` turns this off.

## Limitations

- Apple silicon, main display and English only; runs from a terminal.
- It acts; it doesn't speak or answer questions.
- "Quit" alone ends Open Skydive. To quit an app, name it: "quit Safari".
- macOS has one pointer, so yours moves with each click.
- Text copied from a coloured box, such as the demo's address card, can start with a space.
- [All known limits](docs/how-it-works.md#known-limits)

## Documentation

- [docs/commands.md](docs/commands.md): every supported command
- [docs/how-it-works.md](docs/how-it-works.md): the questions, measurements, settings and tests
- [docs/comparison.md](docs/comparison.md): similar projects, with sources
