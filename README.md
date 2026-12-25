<h1 align="center">
  <img src="docs/banner.png" alt="Open Skydive" width="640">
</h1>

<p align="center">
  Control your Mac by voice. Say what you want done; Open Skydive clicks, types and switches
  apps for you, in front of you, with the mouse and keyboard.
</p>

<p align="center">
  <sub>An independent project, not affiliated with OpenAI or its Skydive.</sub>
</p>

<p align="center">
  <img alt="macOS on Apple silicon" src="https://img.shields.io/badge/macOS-Apple_silicon-000000?logo=apple&logoColor=white">
  <img alt="Python 3.13" src="https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white">
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-3DA639"></a>
</p>

<p align="center">
  <a href="#installation">Installation</a> · <a href="#local-decision-model">Local model</a> ·
  <a href="#demo">Demo</a> · <a href="#give-it-a-goal">Goals</a> · <a href="#teach-it">Teach it</a> ·
  <a href="#comparison">Comparison</a> · <a href="#how-it-works">How it works</a> ·
  <a href="docs/commands.md">All commands</a>
</p>

<p align="center">
  <a href="docs/demo.mp4"><img src="docs/demo.gif" alt="Open Skydive on a real Mac: asked by voice, it opens Apollo 11 on Wikipedia, then copies just the mission dates into TextEdit" width="640"></a>
  <br>
  <sub>Recorded on a real Mac. The voice is text-to-speech.
  <a href="docs/demo.mp4">Video with sound</a> (64 s).</sub>
</p>

- **Fast:** it starts acting 0.5 to 1.1 s after you stop talking.
- **Accurate:** passes 96 to 97% of its 345 tests, in Safari, Finder, Mail, TextEdit and more.
- **Cheap:** about US$0.003 a command with Jev 1.14 on OpenRouter, or free with a local model.
  No subscription.
- **Takes on goals:** say "find the cheapest tickets to Miami on January 2nd" and it searches the
  sites, compares the offers and shows you the best one.
- **Learns from you:** show it a task once, by voice, and it does it again with other details.
- **Private speech:** local ASR (Whisper); your voice never leaves the Mac.
- **Any decision model:** we recommend Jev 1.14; [others work too](#decision-models).

## Installation

You need a Mac with Apple silicon, [uv](https://docs.astral.sh/uv/) (`brew install uv`) and an
[OpenRouter](https://openrouter.ai) API key.

```bash
git clone https://github.com/AzizMuminov/open-skydive.git && cd open-skydive
uv venv --python 3.13 .venv && uv pip install --python .venv/bin/python -r requirements.txt
security add-generic-password -a "$USER" -s openrouter-api-key -w
```

The last command asks for the API key and keeps it in the Keychain, out of files and the shell
history. In System Settings > Privacy & Security, turn on **Screen Recording**,
**Accessibility** and **Microphone** for your terminal app, reopen it, then run:

```bash
.venv/bin/python agent.py --voice
```

Say a command and pause. "Stop listening" or Ctrl-C ends it. The speech model (145 MB)
downloads on first use. Use the ABC or U.S. input source. More options:
[docs/how-it-works.md](docs/how-it-works.md#run).

## Local decision model

`--local` runs on a decision model on your Mac instead of OpenRouter: free, no API key, and
nothing leaves the Mac. With [Ollama](https://ollama.com) and Liquid AI's d1-2B (3.9 GB):

```bash
ollama pull d1:2b
OLLAMA_CONTEXT_LENGTH=16384 ollama serve
```

Then, in another terminal: `.venv/bin/python agent.py --local --voice`. llama.cpp works too:
[setup](docs/how-it-works.md#local-models-in-detail).

## Demo

| Spoken command | Result | First action | Done |
|---|---|---|---|
| "Open YouTube and find NASA's Apollo 11 landing." | Opened YouTube and searched there | 0.8 s | 6.6 s |
| "Click on the first video." | Opened NASA's video | 0.7 s | 0.9 s |
| "Pause it and copy the title." | Clicked Pause, selected the title and copied it | 1.1 s | 3.5 s |
| "Open Apollo 11 on Wikipedia." | Searched for it and opened the Wikipedia article | 0.5 s | 3.1 s |
| "Copy the mission dates into TextEdit." | Selected just "July 16–24, 1969" in the first sentence, copied it, switched to TextEdit and pasted it | 0.9 s | 5.1 s |
| "Go back to YouTube, press play and make the video full screen." | Switched to the video's tab and clicked Play, then Full screen | 0.6 s | 4.8 s |
| "Stop listening." | Stopped | | 0.7 s |

Seconds after you stop talking.

## Give it a goal

Say what should come out of it, not how:

> "Find the cheapest tickets to Miami on January 2nd."<br>
> "Find the cheapest hotel in Denver for two, March 12 to 14."<br>
> "Find a cafe near Union Square in San Francisco that is open now."<br>
> "What do people on Reddit say about standing desks?"<br>
> "Prepare a post for X about our book club on Friday at seven."<br>
> "My desktop is a mess, sort it out."

A language model (DeepSeek V4.1 Flash) says which jobs that takes. The decision model makes every
click, in front of you. The Miami search goes through three flight sites, fills in their forms, sorts
and compares hundreds of offers and ends on the page with the cheapest one: 50 seconds, about one US
cent.

<p align="center">
  <img src="docs/goal.png" alt="Before: a Finder window with 25 loose files. After: only folders. In between, five jobs, such as 'Put all the screenshots into a folder called Screenshots'" width="100%">
</p>

**It learns websites by itself.** What worked on a site becomes a recipe, a short text file you can
read and change. Next time, one pick fills in the whole form. When a site changes, the recipe is
repaired. Recipes for flights, hotels, videos, comments and places on a map come with it.

"Stop" stops it. It asks before it deletes, sends or buys anything, and never signs in for you. Goals
need OpenRouter. [How goals work](docs/how-it-works.md#goals)

## Teach it

Show it a task once, by voice:

> "Let me show you how to take notes on Apollo 11."<br>
> "Search the web for Apollo 11 on Wikipedia." "Click the Wikipedia result." "Copy the first
> sentence." "Open TextEdit." "Paste it." "That's it."

Then ask for it with other details, and it does all of that by itself:

> "Take notes on Voyager 1."

It fills in the new details, asks for one you left out, and checks each step. What you teach is
kept in a folder on your Mac. [More examples](docs/commands.md#teach-it-something-new)

## Comparison

| Project | End of speech to first action | Cost | Local model | Platforms |
|---|---|---|---|---|
| **Open Skydive** | 0.5 to 1.1 s | About US$0.003 a command; free with a local model | Yes | macOS (Apple silicon) |
| [Skydive](https://openai.com/index/meet-skydive/) (OpenAI, closed source) | Not published | ChatGPT Pro or Business Premium, from US$100 a month | No | macOS 26+, Windows |
| [Valen-Team/open-skydive](https://github.com/Valen-Team/open-skydive) | 0.88 s to a click (one command, Linux) | Not published | Yes | macOS, Windows, Linux |
| [Opensky](https://github.com/saadkamal/opensky) | 1.16 to 1.31 s (Gemini Live, simulated desktop) | About US$0.0008 (DeepSeek) to 0.10 (Gemini Live) a command, or a ChatGPT plan | Yes | macOS, Windows, Linux |
| [Freefall](https://github.com/walidboulanouar/freefall) | 2.1 to 2.5 s (simulated app) | US$0.0012 to 0.0023 a task | Yes | macOS (Apple silicon); Windows, Linux in preview |
| [DeskDive](https://github.com/lymvista/DeskDive) | Not published | Free with local models | Yes | Linux, macOS, Windows |

Each project's own figures, from its own machines and tasks. Open Skydive costs less a command
than realtime speech models at paid rates. Sources and more projects:
[docs/comparison.md](docs/comparison.md)

## How it works

For each step, Open Skydive sends a decision model one request: what you said, your last few
commands and what is on screen, with typed questions (choice, yes/no, score). The options come
from the Mac's accessibility API (apps, menu commands, buttons, links, lines of text), so it
only picks targets that exist. A screenshot goes along only when a step has to find something
by sight.

<p align="center">
  <img src="docs/one-step.png" alt="One step from the tests: the command 'drag report.pdf to the downloads folder', a rendered Finder screen, and the decision model's answers to two requests, with how sure it was of each" width="100%">
</p>

It handles several commands in one sentence, corrections ("96 divided by 3, no wait, 96 divided
by 4") and words such as "this" and "here". It acts after 0.5 s of quiet, and waits for a spoken
"yes" before it sends a message, deletes something for good or buys anything.
[Details](docs/how-it-works.md)

## Decision models

Any decision model on OpenRouter works; Jev 1.14 is the default. To use another one:

```bash
.venv/bin/python agent.py --voice --model google/gemini-decision-2
```

| Model on OpenRouter | Tests passed, of 345 | Cost of the 345 tests |
|---|---|---|
| Jev 1.14 (`typesafe/jev-1.14`), the default | 332 to 336 | US$0.33 |
| Gemini Decision 2 (`google/gemini-decision-2`) | 331 | US$0.50 |
| Jev 1.16 (`typesafe/jev-1.16`) | 326 to 330 | US$0.26 |
| Liquid d1.3 (`liquid/d1.3`) | 302 | US$0.09 |
| Baseten groundhog-1 (`baseten/groundhog-1`) | 279 (rate-limited) | US$0.19 |
| Microsoft Decision 1.1 (`microsoft/microsoft-decision-1.1`) | 268 | US$0.21 |
| Baseten elephant-1 (`baseten/elephant-1`) | 235 | US$0.18 |
| Respan span-02 (`respan/span-02`) | 208 | US$0.10 |
| Perplexity pplx-decider-flash v1.2 (`perplexity/pplx-decider-flash-v1.2`) | 176 | US$0.05 |

Only Jev can point at a spot in a screenshot; with the others, icons without a name can't be
clicked.

## Privacy

- Speech is transcribed on the Mac. With `--local`, nothing leaves it.
- With a model on OpenRouter, each step sends what you said, your last few commands and the
  names of what is on screen and of what you taught it, plus a screenshot when a step needs one.
- While it works on a goal, the language model gets the words of the page or window in front, or a
  screenshot where they say too little, only at hosts that store nothing.
  [What is sent](docs/how-it-works.md#privacy)
- Screenshots and decisions are logged in `logs/` on the Mac; `AGENT_LOG=0` turns this off.

## Limitations

- Apple silicon, the main display and English only; runs from a terminal.
- It acts; it doesn't talk back or answer questions.
- "Quit" alone ends Open Skydive. To quit an app, name it: "quit Safari".
- macOS has one pointer, so yours moves with each click.
- [All known limits](docs/how-it-works.md#known-limits)

## Documentation

- [docs/commands.md](docs/commands.md): every supported command
- [docs/how-it-works.md](docs/how-it-works.md): the questions, settings, local models and tests
- [docs/goals-plan.md](docs/goals-plan.md): the design of goals, and how to write a recipe
- [docs/comparison.md](docs/comparison.md): similar projects, with sources

## License

The code is under the [MIT license](LICENSE).
