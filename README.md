# Open Skydive

Open Skydive is a voice-control agent for macOS. It transcribes speech on the Mac with Whisper,
asks a decision model typed questions about each step (is this a command, which app, which
element on screen, which menu command, what to type), and carries out the answers with the
mouse and keyboard in the foreground.

The default decision model is TypeSafe's Jev, through OpenRouter, at about US$0.003 per command.
An open model can run on the Mac with llama.cpp instead, with no API key and no cost per
command; this local mode has not been tested with a real model yet. Open Skydive is a
prototype.

[![Open Skydive on a real Mac: asked by voice, it searches the web for a pizza place's address, then copies just the address into TextEdit](docs/demo.gif)](docs/demo.mp4)

*Recorded in one take on a real Mac on 18 December 2026, with Jev: the real screen, apps and
decisions. The spoken commands are text-to-speech clips fed in as microphone audio. Pauses
between commands are shortened; actions play at real speed. Full video with sound (67 s):
[docs/demo.mp4](docs/demo.mp4).*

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

The times include pointer movement, clicks, typing and app switching. The model took a median
of 0.19 s per step.

## How it works

For each step, Open Skydive sends the decision model one request: a text description of the
current state (what was said, the last few commands, what is on screen) and a set of typed
questions (choice, yes/no, score). The options of each question come from the Mac itself: the
running and installed apps, the front app's menu commands, and the elements on screen, read
through the macOS accessibility API (buttons, links, lines of text). The agent can therefore
only pick targets that exist. A screenshot is added only when a step has to locate something
visually.

There is no chat model and no keyword matching. The only fixed phrases are the four that end
the session: "quit", "exit", "stop listening" and "goodbye".

```mermaid
flowchart LR
    A(["Speech"]) --> B["Whisper, on the Mac"]
    B --> C["Decision model answers typed questions:<br/>a command? which app? which element?<br/>which menu command?"]
    C --> D["Action in the foreground:<br/>a click, a menu command or typing"]
    D --> E{"Done?"}
    E -->|"no: read the screen again"| C
    E -->|"yes"| F(["Listen for the next command"])
```

The questions, the request flow and the timing: [docs/how-it-works.md](docs/how-it-works.md).

## Features

- Works with standard macOS apps through the accessibility API: Safari, Chrome, Finder, Mail,
  Notes, TextEdit, Calculator, System Settings and other apps with standard menus and
  controls. Nothing is installed in the apps.
- Acts in the foreground. A gold overlay pointer moves to each target before the click.
- Handles several commands in one utterance, corrections ("96 divided by 3, no wait, 96
  divided by 4") and references such as "this", "that" and "here". Filler such as "um, let me
  think" is ignored.
- Sends a first request after 0.2 s of silence and acts after 0.5 s. With Jev, the decision
  was ready by then on 5 of 6 recorded commands (median 0.51 s from the end of speech).
- Asks for a spoken "yes" before actions that can't be undone: sending a message, deleting
  permanently, buying.
- Gives sound cues instead of speech: a swoosh when it starts acting, a pop when it waits for
  a "yes", a thud when it can't act on what it heard.

## Comparison with similar projects

OpenAI's Skydive, in the ChatGPT desktop app since 14 December 2026, is closed source. Many
open-source projects with a similar aim have appeared;
[awesome-skydive-alternatives](https://github.com/manuelpaulo/awesome-skydive-alternatives)
indexes about 255 related repositories. The table covers projects that publish speed or cost
figures, chosen from the most-starred ones on 18 December 2026. Each project measured on its own
machines, tasks and clocks, and apart from airglide's test of itself against Freefall, no
benchmark has compared them, so the figures are rough guides only.

| Project | Decides with | Speed, as published | Cost, as published |
|---|---|---|---|
| Open Skydive | Jev: one request per step, and a second with a screenshot when a step needs one | 0.19 s per step (median, real Mac) | About US$0.003 per command |
| [Freefall](https://github.com/walidboulanouar/freefall) | A planner model with a screenshot; a decision model (OpenAI Luna, Jev or another) checks steps such as risky clicks; built-in commands use none | 1.2 s to first token (Gemini 3.1 Flash Lite), plus about 0.4 s for the safety check before a click | US$0.0012 to 0.0023 per test task (estimate) |
| [Opensky](https://github.com/saadkamal/opensky) | ChatGPT, Gemini or another model with a screenshot each round, or a local model | 1.2 to 1.3 s from end of speech to the first action (Gemini Live, simulated desktop); 3.5 s (ChatGPT, Linux) | A ChatGPT plan, or US$0 with the local model; US$0.02 to 3.08 an hour for 30 commands with API keys (estimate) |
| [DeskDive](https://github.com/lymvista/DeskDive) | DeepSeek or another API model with a screenshot, Gemini Live or Qwen Omni, or local models through Ollama; an optional decision model | 1.36 s to first token (DeepSeek, text-only prompt, Linux); local decision models 0.01 to 0.17 s (RTX 4090) | US$0 with local models; not published for API models |
| [airglide](https://github.com/castor639/airglide) | A model the user picks; built-in commands use none | 2.8 s per step, median (gpt-6-luna; 2.2 s at low effort); built-in commands 1.0 to 1.1 s after speech | Not published |
| [iCode Dive](https://github.com/icodehq/icode-dive) | A realtime speech model (Qwen Omni or Gemini Live) that also sees the active window | 6.1 s median for a one-click test task, from the start of the spoken request to the end of the turn (Gemini Live) | Not published |
| [Valen-Team/open-skydive](https://github.com/Valen-Team/open-skydive) | A model with a screenshot each step (OpenAI by default, or DeepSeek); Dual mode adds a decision model (Valen or Jev) | 0.50 s per action, median (DeepSeek, Linux); 0.10 to 0.23 s per decision, median (Valen, Linux) | Not published |
| [localdive](https://github.com/EschatiaLabs/localdive) | A local decision model through Ollama (Qwen 3.5) that scores actions read from the accessibility tree | Not published for Macs | US$0 (local) |

**Latency.** Jev's 0.19 s per step (median) is shorter than the 0.5 to 3.5 s the others report for
general-purpose models, though the clocks and machines differ. Decision models are as fast
elsewhere: Valen's take 0.10 to 0.23 s and DeskDive's local ones 0.01 to 0.17 s on an RTX 4090,
and Freefall and Valen can use Jev too. Projects that run common commands without a model are
faster for those (Opensky's built-in "scroll down" takes 0.27 s); Open Skydive sends every step
to the model, and acts only after 0.5 s of silence. Whole commands can't be compared from these
figures.

**Cost.** About US$0.003 per command. That is more than the cheapest cloud setups others
estimate (Freefall US$0.0012 to 0.0023 per test task; Opensky with DeepSeek about US$0.0008 per
command off-peak) and less than realtime speech models (about US$0.007 to 0.10 per command).
Opensky's per-command figures are its hourly estimates divided by its 30 commands an hour. Local
models cost nothing. Skydive is included in ChatGPT Pro (outside the EEA, UK and Switzerland) and
Business Premium plans.

## Example commands

| Command | Action |
|---|---|
| "Open Safari and go to youtube.com" | Opens Safari, then the site |
| "Close the second tab" | Clicks the second tab, then File > Close Tab |
| "Search wikipedia for vanilla" | Clicks the site's search field, types "vanilla", presses Return |
| "Copy the second paragraph", "make it bold", "undo that" | Selects and copies the paragraph; Format > Font > Bold; ⌘Z |
| "Open Finder, go to downloads and switch to list view" | Opens Finder, opens Downloads, clicks the list view button |
| "Drag report.pdf to the downloads folder" | Drags the file onto the folder in the sidebar |
| "Go to bluetooth", in System Settings | Clicks it |
| "What's 10,241 times 10,000" | Types `10241*10000=` into Calculator |
| "Pause the music", "turn the volume down three times" | Presses the media keys |
| "Move the mouse to report.pdf", then "double-click here" | Double-clicks report.pdf, under the gold pointer |
| "Send the email" | Waits for a spoken "yes" first |
| "Um, let me think" | Nothing: not a command |

All commands: [docs/commands.md](docs/commands.md)

## Installation

Requirements: a Mac with Apple silicon and [uv](https://docs.astral.sh/uv/) (`brew install uv`).

**1. Install** (Python 3.13). On first use, the speech model (about 145 MB) is downloaded from
Hugging Face.

```bash
git clone https://github.com/AzizMuminov/open-skydive.git && cd open-skydive
uv venv --python 3.13 .venv && uv pip install --python .venv/bin/python -r requirements.txt
```

**2. Permissions.** In System Settings > Privacy & Security, turn on **Screen Recording**,
**Accessibility** and **Microphone** for the terminal app it runs from (Terminal, iTerm…), then
quit and reopen that app.

**3. Choose a decision model.**

| | Jev (default) | Local |
|---|---|---|
| Requires | An [OpenRouter](https://openrouter.ai) API key, stored in the Keychain | [llama.cpp](https://github.com/ggml-org/llama.cpp) and Liquid AI's d1-2B, a 1.85 GB download ([Local mode](#local-mode)) |
| Start with | `.venv/bin/python agent.py --voice` | `.venv/bin/python agent.py --local --voice` |
| Cost | About US$0.003 per command | None |
| Sent off the Mac | The transcript, the last few commands and the on-screen elements by name; a screenshot when a step needs one | Nothing |
| Screen input | Element names, plus a screenshot when needed | Element names only |
| Tested | The offline test suite and the real-Mac demo | Against a stand-in server only |

To store the OpenRouter key (the command prompts for it, so the key is not written to a file or
to the shell history):

```bash
security add-generic-password -a "$USER" -s openrouter-api-key -w
```

**4. Run.** Say a command and pause. Each step is printed in the terminal. "Stop listening" or
Ctrl-C ends the session. Without `--voice`, commands are typed instead.

Keyboard shortcuts are sent as U.S. key positions, so use the ABC or U.S. input source while it
runs. Options, settings and the `mac-agent` launcher:
[docs/how-it-works.md](docs/how-it-works.md#run).

## Local mode

Local mode runs an open decision model on the Mac with llama.cpp: no account, no API key, no
cost per command, and nothing is sent off the Mac. The default model is
[d1-2B](https://huggingface.co/LiquidAI/d1-2B-GGUF) by Liquid AI (1.85 GB). It accepts up to
255 options per choice question, the same limit as Jev, and runs on the Mac's GPU.

Status: local mode has only been tested against a stand-in server, not a real model. Open
Skydive was tuned with Jev, so more misses are likely. It is probably slower too: a step asks
20 to 30 questions, about 10,000 tokens of text, which llama-server reads in passes of up to 16
questions; it has not been timed. Local models get no screenshots, so elements are clicked by
name, and a button that is only an icon can't be clicked. If the model rejects a request, the
agent stops and prints the reason.

Setup (Homebrew's llama.cpp was too old for d1-2B on 18 December 2026; the first start also
downloads d1-2B from Hugging Face):

```bash
cd ~
curl -LO https://github.com/ggml-org/llama.cpp/releases/download/b13467/llama-b13467-bin-macos-arm64.tar.gz
tar -xzf llama-b13467-bin-macos-arm64.tar.gz
./llama-b13467/llama-server -hf LiquidAI/d1-2B-GGUF:Q8_0 --no-mmproj \
  -ngl 99 -np 1 -c 8192 -b 8192 -ub 8192 --host 127.0.0.1 --port 8080
```

Then, in a second terminal:

```bash
cd open-skydive          # where it is installed
.venv/bin/python agent.py --local --voice
```

If a request is rejected as too large for llama.cpp's batch, restart llama-server with
`-c 16384 -b 16384 -ub 16384` (it then uses more memory).

Other open models on Hugging Face that accept lists of this length (none tested with Open
Skydive yet):

| Model | Download | Licence | Notes |
|---|---|---|---|
| [d1-2B](https://huggingface.co/LiquidAI/d1-2B-GGUF), Liquid AI | 1.85 GB | [LFM Open License](https://huggingface.co/LiquidAI/d1-2B-GGUF/blob/main/LICENSE): free, except for commercial use by organizations with US$10 million or more in yearly revenue | The default. About 0.3 s for a five-question request in [an independent test on an M3 Max](https://github.com/tak-bro/local-jev-bench) |
| [Jev-Style 2B v4](https://huggingface.co/chaoliangUNSW/Jev-Style-2B-Decision-v4-MLX), chaoliangUNSW | 3.8 GB (2.0 GB in 8-bit) | Apache 2.0; trained partly on Jev's answers, so check TypeSafe's terms for business use | About as accurate as d1-2B in that test, and somewhat slower. Runs with its own server |
| [H2O Lightning 4B](https://huggingface.co/h2oai/h2o-lightning-4b-gguf), H2O.ai | 4.5 GB | Apache 2.0 | 203 of 231 on JevBench with llama.cpp, according to its card. Runs on the same llama.cpp; not yet shown on a Mac's GPU |
| [d1 3B](https://huggingface.co/LiquidAI/d1-3B-GGUF), Liquid AI | 2.9 GB | LFM Open License | For [Ollaya](https://github.com/ollaya-dev/ollaya) (`d1:3b`). Slower: Ollaya reads the state again for every question |

Winnow, Credence, OpenJev and snap accept at most 64, 64, 52 and 26 options per question, and
every Open Skydive request has a longer list (the apps, the menu commands), so they are not
supported. Setup for each model:
[docs/how-it-works.md](docs/how-it-works.md#local-models-in-detail).

## Test results

The offline tests render Mac screens (Safari, Chrome, Finder, Notes, TextEdit, Mail,
Calculator, System Settings, Spotlight and dialogs) and query the real model, while a stand-in
for the Mac checks every click and key. Results with Jev on 17 December 2026 (commit f7d9ba3):

| | |
|---|---|
| 131 commands worded in ways it was never tuned on | 350 of 393 runs (89%) |
| Main suite, 301 cases | 889 of 903 runs (98.4%) |
| Model wait per command, median | 0.46 s |
| End of speech to decision, on recorded speech | 0.51 s on 5 of 6 recordings, of which 0.5 s is the pause it waits for; 1.37 s for a drag, which needs a screenshot |

The misses, and how to run the tests:
[docs/how-it-works.md](docs/how-it-works.md#how-fast-how-well).

## Privacy

- Speech recognition (Whisper) runs on the Mac. Only the transcript is sent, and only to the
  selected decision model.
- In local mode nothing leaves the Mac. The speech and decision models are downloaded from
  Hugging Face once.
- With Jev, each command sends the transcript, the last few commands and what is on screen by
  name (buttons, links, lines of text, the selected text, the apps' names, and a little of the
  apps or tabs used just before) to OpenRouter and TypeSafe. A screenshot is sent too when a
  step has to find something on screen, scrolls where no place was named, or can't decide
  without one. [Exactly what is sent](docs/how-it-works.md#privacy)
- Screenshots and decisions are saved in `logs/` on the Mac. `AGENT_LOG=0` turns this off.

## Limitations

- A prototype: Apple silicon only, runs from a terminal, English only.
- It acts; it does not speak or answer questions.
- "Quit" on its own ends Open Skydive. To quit an app, name it: "quit Safari".
- Main display only.
- macOS has one pointer, so the user's pointer moves with each click.
- When the words to select sit in a coloured box, as in Google's address card, the selection
  can include the space before them: the address pasted in the demo starts with a space.

[All known limits](docs/how-it-works.md#known-limits)

## Documentation

- [docs/commands.md](docs/commands.md): every supported command, from tabs and files to
  Calculator and the gold pointer
- [docs/how-it-works.md](docs/how-it-works.md): the questions, the measurements, the options and
  settings, the offline tests, and how the demo was recorded
