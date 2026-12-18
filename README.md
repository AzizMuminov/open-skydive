# Open Skydive

**Talk to your Mac. Watch it do the work.**

Say what you want in plain words, and Open Skydive does it in the apps you already use, right
in front of you: it clicks, picks menu commands and types, with a big gold pointer so you can
follow every step. Run it with TypeSafe's Jev in the cloud for about a cent a command, or try
it **free and private** with an open decision model on your own Mac (that part is new:
[what to expect](#run-it-free-on-your-mac)).

[![Open Skydive on a real Mac: asked by voice, it searches the web for a pizza place's address, then copies just the address into TextEdit](docs/demo.gif)](docs/demo.mp4)

*Recorded on a real Mac in one take on 18 December 2026: the real screen, real apps, and the
agent's real decisions (with Jev). The spoken lines are text-to-speech clips fed in as
microphone audio. Still pauses between commands are shortened; every action plays at real
speed. Click the picture for the full 67-second video with sound.*

## In the video

| You say | Open Skydive | Done after you stop talking |
|---|---|---|
| "Search the web for the address of Juliana's Pizza in Brooklyn." | Opens Google's results in a new Safari tab | 1.5 s |
| "Copy the address and paste it into TextEdit without the formatting." | Selects just the address in Google's answer, copies it, switches to TextEdit and pastes it as plain text | 6.2 s |
| "Close the Google tab, then work out 96 divided by 3, no wait, 96 divided by 4." | Closes the tab, then works out 96 ÷ 4 in Calculator: it caught the change of mind | 6.2 s |
| "Copy the result and paste it at the end of my TextEdit doc." | Copies 24 from Calculator and pastes it at the end of the document | 5.6 s |
| "On a new line, type Sam brings the drinks." | Starts a new line and types it | 1.7 s |
| "Make the title bold and center it." | Selects the title, then Format > Font > Bold and Format > Text > Center | 4.4 s |
| "Stop listening." | Stops | 0.7 s |

The times run to the last click or keystroke, so they include the moving, clicking and typing
you watch. The model's own answers took a median of 0.19 s each. All seven commands together
cost about 8 US cents on OpenRouter.

## Why you'll like it

- **It works in the apps you already use.** Safari, Chrome, Finder, Mail, Notes, TextEdit,
  Calculator, System Settings and other apps with standard menus and buttons. It reads them
  the way a screen reader does, so there is nothing to install in them.
- **You see every step.** Nothing happens behind your back: it clicks, picks menu commands
  and types in front of you, and the gold pointer glides to each spot first.
- **Talk the way you talk.** Several commands in one breath, a change of mind halfway ("no
  wait, 96 divided by 4"), "this", "that" and "here". It ignores chatter like "um, let me
  think".
- **Quick.** It reads the screen while you talk and asks the model at your first short
  pause. With Jev, it acts about half a second after you stop.
- **It asks before anything it can't undo.** Sending a message, deleting files for good,
  buying something: it waits for your spoken "yes".
- **Little sounds, no chatter.** A soft swoosh when it starts acting, a pop when it waits
  for your yes, a thud when it can't act on what it heard. It never talks back.
- **Free and private, if you like.** With an open decision model on your Mac there is no
  account, no key and no bill, and nothing you say or see leaves your computer. Speech
  recognition runs on your Mac either way. Local mode is new and hasn't been tried with a
  real model yet: [what to expect](#run-it-free-on-your-mac).

## How it's different

Most AI assistants either chat with you or work out of sight. Open Skydive asks a *decision
model* a handful of quick multiple-choice questions for each step (is this a command? which
app? which button on screen? which menu command?), and every app, button and menu command it
can pick comes from your own screen, menus and apps. So it can only pick things that are
really there, and Jev answers in a fraction of a second. The same questions can go to an open
model on your own computer instead. There is no chat model and there are no keyword rules:
the only words it knows by heart are the four that end it ("quit", "exit", "stop
listening", "goodbye").

```mermaid
flowchart LR
    A(["You speak"]) --> B["Whisper writes it down,<br/>on your Mac"]
    B --> C["The decision model answers quick<br/>multiple-choice questions: which app,<br/>which button, which menu command"]
    C --> D["Open Skydive acts in front of you:<br/>a click, a menu command or typing"]
    D --> E{"Done?"}
    E -->|"not yet: look again"| C
    E -->|"yes"| F(["Listens for the next command"])
```

## Things you can say

| You say | Open Skydive |
|---|---|
| "Open Safari and go to youtube.com" | Opens Safari, then the site |
| "Close the second tab" | Clicks the second tab, then File > Close Tab |
| "Search wikipedia for vanilla" | Clicks the site's search box, types "vanilla", presses Return |
| "Copy the second paragraph", "make it bold", "undo that" | Selects the paragraph and copies it; Format > Font > Bold; ⌘Z |
| "Open Finder, go to downloads and switch to list view" | Opens Finder, opens Downloads, clicks the list view button |
| "Drag report.pdf to the downloads folder" | Drags the file onto the folder in the sidebar |
| "Go to bluetooth", in System Settings | Clicks it |
| "What's 10,241 times 10,000" | Types `10241*10000=` into Calculator |
| "Pause the music", "turn the volume down three times" | The media keys |
| "Move the mouse to report.pdf", then "double-click here" | Double-clicks report.pdf, under the gold pointer |
| "Send the email" | Waits for your "yes" first |
| "Um, let me think" | Nothing: that's not a command |

[Everything you can say](docs/commands.md)

## Get started

You need a Mac with Apple silicon and [uv](https://docs.astral.sh/uv/) (`brew install uv`).

**1. Install it** (Python 3.13). The first time you speak to it, it also downloads the speech
model from Hugging Face, about 145 MB.

```bash
git clone https://github.com/AzizMuminov/open-skydive.git && cd open-skydive
uv venv --python 3.13 .venv && uv pip install --python .venv/bin/python -r requirements.txt
```

**2. Let it see and use your Mac.** In System Settings > Privacy & Security, turn on **Screen
Recording**, **Accessibility** and **Microphone** for the app you run it from (Terminal,
iTerm…), then quit and reopen that app, and go back to the project: `cd open-skydive`.

**3. Pick a decision model:** free on your Mac, or Jev in the cloud.

| | Free, on your Mac | Jev, in the cloud |
|---|---|---|
| What you need | [llama.cpp](https://github.com/ggml-org/llama.cpp) and Liquid AI's open d1-2B model, about a 1.9 GB download ([how](#run-it-free-on-your-mac)) | An [OpenRouter](https://openrouter.ai) key, kept in your Keychain |
| Start it with | `.venv/bin/python agent.py --local --voice` | `.venv/bin/python agent.py --voice` |
| Cost | Nothing | About a cent a command (8 cents for the demo's seven) |
| What leaves your Mac | Nothing | What you said, and what's on screen by name; a screenshot when a step needs one |
| Sees the screen as | Text: the names of buttons, links and lines, so it clicks things by name | Text, plus a screenshot when it must find something or isn't sure without one |
| Tested | Not with a real model yet, only a stand-in server | The offline tests, and the demo on a real Mac |

For Jev, store your key once (it asks for the key, so it never sits in a file or in your
shell history):

```bash
security add-generic-password -a "$USER" -s openrouter-api-key -w
```

**4. Talk.** Say a command and pause. Open Skydive acts about half a second later (with Jev),
with a soft swoosh, and prints each step in the terminal. Say "stop listening", or press
Ctrl-C, when you are done. To type commands instead, leave out `--voice`.

Keyboard shortcuts are sent as key positions on a U.S. keyboard, so use the ABC or U.S.
layout while it runs. More options, settings and a `mac-agent` launcher:
[How it works](docs/how-it-works.md#run).

## Run it free on your Mac

With an open decision model on your own Mac, Open Skydive needs no account, no key and no
bill, and nothing you say or see leaves your computer. We suggest
[d1-2B](https://huggingface.co/LiquidAI/d1-2B-GGUF) by Liquid AI: a 1.85 GB model that takes
lists as long as Open Skydive's, up to 255 choices in one question. It runs on your Mac's
graphics chip with [llama.cpp](https://github.com/ggml-org/llama.cpp), which is free and open
source.

**Still early.** Local mode has only been tried against a stand-in server, not a real model,
and Open Skydive was tuned with Jev, so expect more misses. Expect it to be slower too: a step
asks 20 to 30 questions, about 10,000 tokens of text (a token is a word or part of one), which
probably takes a few seconds or more, depending on your Mac; nobody has timed it yet. Local
models get no screenshots, so Open Skydive clicks things by their names, and a button that is
only an icon can't be clicked. If the model turns a request down, Open Skydive stops and says
why.

In Terminal, download llama.cpp and start it (Homebrew's llama.cpp was still too old for d1-2B
on 18 December 2026). The first start also downloads d1-2B from Hugging Face:

```bash
cd ~
curl -LO https://github.com/ggml-org/llama.cpp/releases/download/b13467/llama-b13467-bin-macos-arm64.tar.gz
tar -xzf llama-b13467-bin-macos-arm64.tar.gz
./llama-b13467/llama-server -hf LiquidAI/d1-2B-GGUF:Q8_0 --no-mmproj \
  -ngl 99 -np 1 -c 8192 -b 8192 -ub 8192 --host 127.0.0.1 --port 8080
```

Leave that running. In a second Terminal window:

```bash
cd open-skydive          # where you installed it
.venv/bin/python agent.py --local --voice
```

If Open Skydive stops because a request is too big for llama.cpp's batch, start llama-server
again with `-c 16384 -b 16384 -ub 16384` (it then needs more memory).

Open models that take Open Skydive's long lists, all from Hugging Face (none tried with Open
Skydive yet):

| Model | Download | Licence | Notes |
|---|---|---|---|
| [d1-2B](https://huggingface.co/LiquidAI/d1-2B-GGUF), Liquid AI | 1.85 GB | [LFM Open License](https://huggingface.co/LiquidAI/d1-2B-GGUF/blob/main/LICENSE): free, except for commercial use by organizations with US$10 million or more in yearly revenue | The default. About 0.3 s for a five-question request in [an independent test on an M3 Max](https://github.com/tak-bro/local-jev-bench) |
| [Jev-Style 2B v4](https://huggingface.co/chaoliangUNSW/Jev-Style-2B-Decision-v4-MLX), chaoliangUNSW | 3.8 GB (2.0 GB in 8-bit) | Apache 2.0; trained partly on Jev's answers, so check TypeSafe's terms for business use | About as accurate as d1-2B in that test, and somewhat slower. Runs with its own server |
| [H2O Lightning 4B](https://huggingface.co/h2oai/h2o-lightning-4b-gguf), H2O.ai | 4.5 GB | Apache 2.0 | 203 of 231 on JevBench with llama.cpp, says its card. Runs on the same llama.cpp, but nobody has shown it on a Mac's graphics chip yet |
| [d1 3B](https://huggingface.co/LiquidAI/d1-3B-GGUF), Liquid AI | 2.9 GB | LFM Open License | For [Ollaya](https://github.com/ollaya-dev/ollaya) users (`d1:3b`). Slower: Ollaya reads the screen again for every question |

Winnow, Credence, OpenJev and snap take at most 64, 64, 52 and 26 choices in a question, and
every Open Skydive request has a longer list (your apps, the menu commands), so they can't be
used yet. How to run each model, and the details:
[Local models in detail](docs/how-it-works.md#local-models-in-detail).

## How well it works

Open Skydive is tested on rendered Mac screens (Safari, Chrome, Finder, Notes, TextEdit,
Mail, Calculator, System Settings, Spotlight and dialogs) with the real model answering, while
a stand-in for the Mac checks every click and key. With Jev, on 17 December 2026 (commit
f7d9ba3):

| | |
|---|---|
| 131 commands worded in ways it was never tuned on | Right in 350 of 393 runs (89%) |
| The main test suite, 301 cases | 889 of 903 runs (98.4%) |
| Waiting for the model, per command | 0.46 s (median) |
| From the end of your speech to its decision, on recorded speech | 0.51 s on 5 of 6 recorded commands (0.5 s of it is the pause it waits for); 1.37 s for a drag, which needs a screenshot |

The [demo](docs/demo.mp4) shows it on a real Mac. The misses, and how to run the tests
yourself: [How it works](docs/how-it-works.md#how-fast-how-well).

## Privacy

- **Your voice stays on your Mac.** Speech recognition (Whisper) runs on it; at most the
  words you said are sent, and only to the model you chose.
- **With a local model, nothing you say or see leaves your Mac.** The speech model and the
  decision model are downloaded from Hugging Face once.
- **With Jev**, each command sends what you said, your last few commands, and what is on
  screen by name (buttons, links, lines of text, the selected text, your apps' names, and a
  little of the apps or tabs you just used) to OpenRouter and TypeSafe. A screenshot goes too
  when a step has to find something on screen, scrolls where you didn't say, or isn't sure
  without one. Close anything private before you give a command.
  [Exactly what is sent](docs/how-it-works.md#privacy)
- Screenshots and decisions are saved in `logs/` on your Mac, so you can see why it did
  something. `AGENT_LOG=0` turns that off.

## Good to know

Open Skydive is a prototype, made to show what a decision model can do with a Mac.

- It needs a Mac with Apple silicon, runs from a terminal window, and listens for English.
- It acts: it doesn't talk, and it can't answer questions.
- Saying just "quit" ends Open Skydive itself. To quit an app, name it: "quit Safari".
- It sees the main display only.
- macOS has one pointer, so yours jumps along with each of its clicks; the gold pointer
  makes them easy to follow.
- When the words to select sit in a coloured box, as Google draws an address, the selection
  can take the space before them: in the demo, the pasted address starts with one.

[All known limits](docs/how-it-works.md#known-limits)

## Learn more

- [Everything you can say](docs/commands.md), from tabs and files to Calculator and the gold
  pointer
- [How it works](docs/how-it-works.md): the questions it asks, the numbers, every option and
  setting, the offline tests, and how the demo was recorded
