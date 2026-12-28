<h1 align="center">
  <img src="docs/banner.png" alt="Open Skydive" width="640">
</h1>

<p align="center">
  <b>Agentic computer use for your Mac.</b><br>
  Give it a goal, by voice or in writing. It works in your own apps and browser, with the mouse and
  the keyboard, in front of you, until the goal is reached.
</p>

<p align="center">
  <a href="https://github.com/AzizMuminov/open-skydive/releases/download/v0.0.0/Open-Skydive-0.0.0.dmg"><img alt="Download for macOS, version 0.0.0" src="https://img.shields.io/badge/Download_for_macOS-0.0.0-2F6FEB?style=for-the-badge&logo=apple&logoColor=white"></a>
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
  <a href="#installation">Installation</a> · <a href="#what-it-can-do">What it can do</a> ·
  <a href="#how-it-works">How it works</a> · <a href="#single-commands">Single commands</a> ·
  <a href="#comparison">Comparison</a> · <a href="#local-decision-model">Local model</a>
</p>

<p align="center">
  <a href="docs/flights.mp4"><img src="docs/flights.gif" alt="Open Skydive on a real Mac: asked for the cheapest tickets from New York to Miami on January 2nd, it searches Google Flights, Kayak and Skyscanner, compares them and ends on the cheapest one after 50 seconds" width="800"></a>
  <br>
  <sub>Real time, no cuts. The voice is text-to-speech. <a href="docs/flights.mp4">Video with sound</a> (62 s).</sub>
</p>

- **Goals, not steps:** it works out the jobs, does them one after another and checks on the screen
  that the goal is reached.
- **Fast:** a decision model picks every step in about 0.1 s, and a language model only plans. Three
  flight sites take 50 seconds.
- **Cheap:** 1 to 5 US cents a goal, about US$0.003 a single command, up to 50 cents an hour of talk near the
  microphone. No subscription.
- **Learns:** what worked on a website becomes a recipe, a short text file. Next time one pick fills
  in the whole form. When the site changes, the recipe is repaired.
- **You stay in charge:** you see every move, "stop" stops it, and it asks before it sends, buys or
  deletes anything.
- **Local speech recognition:** Whisper runs on your Mac. The sound never leaves it, only the text does.

## Installation

You need a Mac with Apple silicon, macOS 14 or later and an [OpenRouter](https://openrouter.ai) API key.

### The app

[**Download Open Skydive 0.0.0**](https://github.com/AzizMuminov/open-skydive/releases/download/v0.0.0/Open-Skydive-0.0.0.dmg)
(176 MB, with everything inside)

1. Open the disk image and drag Open Skydive into Applications.
2. Open it from there. macOS says that it was not opened, as Apple couldn't check it: the app isn't registered with Apple.
   Click **Done**, not the blue "Move to Trash".
3. Go to System Settings > Privacy & Security, all the way down, and click **Open Anyway**. macOS warns once more: click
   **Open Anyway** again and confirm with your password.
4. The app's window guides you through the API key and the three permissions. Later versions keep them.

From then on it sits in the menu bar, as a pointer. Say what you want done, or choose "Type a Goal…".
[More about the app](app/README.md)

### From the source

This needs [uv](https://docs.astral.sh/uv/) (`brew install uv`).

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

Say a goal or a command and pause. "Stop listening" or Ctrl-C ends it. Without `--voice` you type
instead. The speech model (145 MB) downloads on first use. Use the ABC or U.S. input source. More
options: [docs/how-it-works.md](docs/how-it-works.md#run).

## What it can do

Say what should come out of it, not how:

| You say | What happens | Time |
|---|---|---|
| "Find the cheapest tickets from New York to Miami on January 2nd" | Searches Google Flights, Kayak and Skyscanner, compares hundreds of offers and ends on the cheapest one | 50 s |
| "Find the cheapest hotel in Austin for two people from April 9 to 11" | Does the same on Booking, Expedia and Kayak | 68 s |
| "Show me what there is to see in Prague" | Looks on Google Maps and writes a list of the best sights | 43 s |
| "What do people on Reddit say about standing desks" | Reads the comments under two posts and writes down what they say | 31 s |
| "Find a cafe near Union Square in San Francisco that is open now" | Looks on Google Maps and names the best one | 28 s |
| "Find the video on YouTube where Steve Jobs introduces the first iPhone" | Searches YouTube and opens the video | 18 s |
| "Prepare a post for X about our book club on Friday at seven" | Writes it in TextEdit for you to look at | 6 s |

It works in Finder, too:

<p align="center">
  <img src="docs/goal.png" alt="A Finder window with 24 loose files, and the same folder 35 seconds later: six new folders with the screenshots, photos, PDFs, text files, documents and installers" width="100%">
</p>

Where it has no recipe it goes step by step, and keeps what worked. It never signs in for you and leaves
"I'm not a robot" checks to you. [More examples](docs/commands.md#give-it-a-goal)

## How it works

<p align="center">
  <img src="docs/how.png" alt="How a goal runs. Plan: a language model names the jobs, such as searching Google Flights. Pick: a decision model picks the next step from what is there, such as filling in from, to and date. Do: mouse and keyboard do it, six moves from that one pick. Check: the next look says what came of it, and the next step is picked, 32 times in all. Of the 50 seconds, both models take 3, mouse and keyboard 18, reading the screen 25 and waiting 4" width="100%">
</p>

- **The language model only plans.** It names jobs, such as a search on one site, and never says what to
  click.
- **The decision model makes every move.** Its options come from the recipe and from what the Mac's
  accessibility API finds on the screen, so it only picks what is really there.
- **State instead of history.** Each goal, job and tab knows what is done and what came of it. A way
  already taken isn't offered again, and while one site loads, the next one is searched.

[Goals in detail](docs/how-it-works.md#goals) · [The design, and how to write a recipe](docs/goals-plan.md)

## Single commands

It takes plain commands, too, several in one sentence if you like. It starts acting 0.5 to 1.1 s after
you stop talking, and passes 96 to 97% of its 345 tests in Safari, Finder, Mail, TextEdit and more.

| You say | What happens | Done after |
|---|---|---|
| "Pause it and copy the title" | Clicks Pause, selects the title and copies it | 3.5 s |
| "Copy the mission dates into TextEdit" | Selects just "July 16–24, 1969" in the text, copies it and pastes it in TextEdit | 5.1 s |
| "Go back to YouTube, press play and make the video full screen" | Switches to the tab, clicks Play, then Full screen | 4.8 s |

[Video](docs/demo.mp4) (64 s) · [All commands](docs/commands.md)

**Teach it a task** once, by voice: "Let me show you how to take notes on Apollo 11." After that, "Take
notes on Voyager 1" does all of it by itself. [How](docs/commands.md#teach-it-something-new)

## Comparison

| Project | Picks each step | Speed | Cost | Platforms |
|---|---|---|---|---|
| **Open Skydive** | A decision model | First action 0.5 to 1.1 s after you stop talking; three flight sites compared in 50 s | About US$0.003 a command, 1 to 5 US cents a goal; commands are free with a local model | macOS (Apple silicon) |
| [Skydive](https://openai.com/index/meet-skydive/) (OpenAI, closed source) | OpenAI's models | About 2 min a task in the OSWorld 2.1 test | ChatGPT Pro or Business Premium, from US$100 a month | macOS 26+, Windows |
| [Freefall](https://github.com/walidboulanouar/freefall) | A language model | First action 2.1 to 2.5 s (simulated app) | US$0.0012 to 0.0023 a task; free with a local model | macOS (Apple silicon); Windows, Linux in preview |
| [Opensky](https://github.com/saadkamal/opensky) | A language or live speech model | First action 1.16 to 1.31 s (Gemini Live, simulated desktop); a shopping task in 73 s (ChatGPT) | About US$0.0008 (DeepSeek) to 0.17 (Gemini Live) a command, or a ChatGPT plan; free with a local model | macOS, Windows, Linux |
| [DeskDive](https://github.com/lymvista/DeskDive) | A language model | Not published | Free with a local model | Linux, macOS, Windows |
| [Valen-Team/open-skydive](https://github.com/Valen-Team/open-skydive) | A vision model | First click 0.88 s (one command, Linux) | Not published; free with a local model | macOS, Windows, Linux |

Each project's own figures, from its own machines and tasks. Sources and more projects:
[docs/comparison.md](docs/comparison.md)

## Decision models

Any decision model on OpenRouter works. We recommend Jev 1.14, the default. To use another one, run it from the source:

```bash
.venv/bin/python agent.py --voice --model google/gemini-decision-2
```

| Model on OpenRouter | Tests passed, of 345 | Cost of the 345 tests |
|---|---|---|
| Jev 1.14 (`typesafe/jev-1.14`) | 332 to 336 | US$0.33 |
| Gemini Decision 2 (`google/gemini-decision-2`) | 331 | US$0.50 |
| Jev 1.16 (`typesafe/jev-1.16`) | 326 to 330 | US$0.26 |
| Liquid d1.3 (`liquid/d1.3`) | 302 | US$0.09 |
| Microsoft Decision 1.1 (`microsoft/microsoft-decision-1.1`) | 268 | US$0.21 |

Only Jev can point at a spot in a screenshot, so with the others it can't click icons without a name.
[All nine tested models](docs/how-it-works.md#decision-models-compared). For goals, DeepSeek V4.1 Flash
makes the plan; `GOAL_MODEL` picks another language model.

## Local decision model

From the source, `--local` runs single commands on a decision model on your Mac instead of OpenRouter:
free, no API key, and nothing leaves the Mac. With [Ollama](https://ollama.com) and Liquid AI's d1-2B (3.9 GB):

```bash
ollama pull d1:2b
OLLAMA_CONTEXT_LENGTH=16384 ollama serve
```

Then, in another terminal: `.venv/bin/python agent.py --local --voice`. llama.cpp works too:
[setup](docs/how-it-works.md#local-models-in-detail).

## Privacy

- Speech is transcribed on the Mac. With `--local`, nothing leaves it.
- With a model on OpenRouter, each step sends what you said, your last few commands and the
  names of what is on screen and of what you taught it, plus a screenshot when a step needs one.
  While it listens, this also goes for talk nearby that isn't meant for it.
- While it works on a goal, both models get the words of the page or document in front, also what is
  out of view, and screenshots. The language model runs only at hosts that store nothing.
  [What is sent](docs/how-it-works.md#privacy)
- Screenshots and decisions are logged in `logs/` on the Mac; `AGENT_LOG=0` turns this off. The app
  keeps no log unless you switch it on.

## Limitations

- Apple silicon, the main display and English only.
- It answers on the screen; it doesn't speak.
- "Quit" alone ends Open Skydive; the app stays in the menu bar, off. To quit another one, name it: "quit Safari".
- macOS has one pointer, so yours moves with each click.
- [All known limits](docs/how-it-works.md#known-limits)

## Documentation

- [docs/commands.md](docs/commands.md): goals and commands, with what happens for each
- [docs/how-it-works.md](docs/how-it-works.md): the questions, settings, local models and tests
- [docs/goals-plan.md](docs/goals-plan.md): the design of goals, and how to write a recipe
- [docs/comparison.md](docs/comparison.md): similar projects, with sources

## License

The code is under the [MIT license](LICENSE).
