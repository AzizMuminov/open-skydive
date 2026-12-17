# Open Skydive

Control your Mac by voice. A decision model picks every step, and you watch each one happen.

[![Open Skydive carrying out spoken commands on rendered test screens, with its gold pointer](docs/demo.gif)](docs/demo.mp4)

*Made from the offline tests: rendered test screens and Jev's real decisions, not a screen
recording. The spoken commands were voiced by a text-to-speech model on OpenRouter; Open
Skydive itself never speaks. Click the picture for the video with sound (58 seconds).*

Open Skydive is a prototype voice agent for macOS on Apple silicon. You speak, Whisper writes
down what you said on your Mac, and a decision model decides what to do. Every decision is a
typed answer to a question: yes or no as a probability, one option from a list, a level on a
scale, or a box on the screenshot. There is no chat model and there are no hard-coded keyword
rules: the code lists the options, and the model picks one. The actions run in front of you
with the real mouse and keyboard, and a big gold pointer shows where the agent is working. It
runs with TypeSafe's Jev on OpenRouter, or with an open decision model on your own Mac.

[What you can say](#what-you-can-say) · [How it works](#how-it-works) ·
[How fast, how well](#how-fast-how-well) · [Cloud or local](#cloud-or-local) ·
[Setup](#setup) · [Run](#run) · [Settings](#settings) · [Offline tests](#offline-tests) ·
[Privacy](#privacy)

## What you can say

Every phrase below is a case in the offline tests, or a plain variant of one. You don't have to
use these words: on 49 test commands worded in ways it was never tuned on, it did the right
thing 48 times. Where a key and a menu command do the same thing, it may use either. ⌘ is
Command, ⇧ Shift, ⌃ Control, ⌫ Delete.

### Apps and websites

| You say | What happens |
|---|---|
| "open notes", "launch safari", "start spotify" | Opens the app, or brings it to the front |
| "switch to notes", "go back to safari" | Switches to that app |
| "open whats app", "open zoom" | Opens WhatsApp or zoom.us: it matches what it heard to the names of your apps |
| "Could you please open the Notes app for me?", "Hey computer, open Safari" | Opens the app |
| "quit textedit", "hide safari" | ⌘Q, ⌘H |
| "go to youtube.com", "open wikipedia dot org" | Opens the site in the browser in front, or in your default browser |
| "search the web for best pizza near me", "google best pizza near me" | Opens Google's results for "best pizza near me" |

### In the browser

| You say | What happens |
|---|---|
| "open a new tab", "close this tab", "reload the page" | ⌘T, ⌘W, ⌘R |
| "go back", "go forward" | ⌘[, ⌘] |
| "switch to the youtube tab", "next tab" | Clicks the tab, or ⌃Tab |
| "bookmark this page", "zoom in", "open a new private window" | ⌘D, ⌘=, ⇧⌘N |
| "go to the address bar" | ⌘L |
| "click on references", "click the smell link in the first paragraph" | Clicks that link on the page |
| "click on the second result", "open tony's pizzeria" | Clicks that search result |
| "find the word flavorant on this page" | ⌘F, then types "flavorant" |
| "search wikipedia for vanilla" | Clicks the site's search box, types "vanilla", presses Return |
| "show the reader view", "show my downloads", "export this page as a pdf" | Picks the command from Safari's menus |
| "click on the email field", "check remember me", "go to the password field" | Clicks the field, or ticks the box, on a sign-in page |

### Finder

| You say | What happens |
|---|---|
| "open the downloads folder", "go to icloud drive", "open my documents folder" | Clicks it in the sidebar, or opens the folder |
| "open report.pdf", "open the projects folder" | Double-clicks it |
| "select the budget file" | Clicks it |
| "right click on notes.txt" | Right-clicks it |
| "drag report.pdf to the downloads folder" | Drags the file onto the folder in the sidebar |
| "make a new folder", "get info", "quick look at it" | ⇧⌘N, ⌘I, Space |
| "move it to the trash" | ⌘⌫ on the selected file |
| "show the files as a list", "sort the files by name", "show the path bar" | Clicks the view button, or picks the menu command |
| "rename it to final report" | Starts renaming the selected file (Return), types "final report" |
| "search for invoice" | ⌘F (or clicks the search field), types "invoice" |
| "press command shift G" | ⇧⌘G: the keys you name |

### Text

| You say | What happens |
|---|---|
| "type hello world", "write call the dentist on monday" | Types the words where the cursor is |
| "select the second paragraph" | Drags across the paragraph to select it |
| "copy the second paragraph" | Selects it, then ⌘C |
| "select everything and copy it" | ⌘A, then ⌘C |
| "copy that", "make it bold", "delete it" | Acts on the selection: ⌘C, ⌘B, Delete |
| "make it upper case" | Edit > Transformations > Make Upper Case |
| "make a new note", "make a checklist", "make this line a heading" | In Notes: a new note, a checklist, a heading |
| "search my notes for budget" | Clicks the search field, types "budget" |
| "save the document", "undo that", "print this" | ⌘S, ⌘Z, ⌘P |
| "press enter twice", "press tab" | Return twice; Tab |
| "put lunch on friday in the subject" | In Mail: clicks the Subject field, types "lunch on friday" |

### Windows, menus and dialogs

| You say | What happens |
|---|---|
| "minimize this window", "close the window", "make it full screen" | ⌘M, ⌘W, ⌃⌘F |
| "switch to the next finder window" | `` ⌘` `` |
| "open the format menu" | Clicks Format in the menu bar |
| "switch to scientific mode", "add a bcc field", "open the notes settings" | Picks the menu command in Calculator, Mail or Notes |
| "go to the wallpaper settings", "go to bluetooth", "turn off play sound on startup" | In System Settings: clicks the item or the switch |
| "don't save", "cancel", "save it" | Clicks that button in the dialog in front, or presses its key |
| "don't allow", "allow it" | Answers a permission alert |
| "open spotlight", "show mission control", "lock the screen" | ⌘Space, ⌃↑, ⌃⌘Q |
| "take a screenshot" | ⇧⌘3 (or ⇧⌘4, ⇧⌘5) |

### The gold pointer

| You say | What happens |
|---|---|
| "move the mouse to the Downloads folder in the sidebar" | Moves the pointer there, without clicking |
| "hover over the link to the taste article", "put the pointer on the share button" | Moves onto it, so its tooltip can show |
| "move the mouse a little to the left" | Moves it a short way (4% of the screen) |
| "move the mouse to report.pdf", then "double-click here" | Double-clicks report.pdf, under the gold pointer |
| "move the mouse to the Downloads folder in the sidebar", then "scroll down here" | Scrolls the sidebar, not the window |
| the same move, then "drag report.pdf there" | Drags report.pdf onto the Downloads folder |

### Calculator

| You say | What happens |
|---|---|
| "what's 10,241 times 10,000" | Types `10241*10000=` in one go |
| "eight plus five", "what is four times two" | Types `8+5=`, `4*2=` |
| "times 2", with 8 on the display | Types `*2=`, going on from the number shown |
| "divide 100 by 4", "a hundred over four" | Types `100/4=` |
| "clear it", "copy the result" | Escape (or the AC key), ⌘C |
| "convert currency" | Convert > Currency… |

### Media and scrolling

| You say | What happens |
|---|---|
| "turn the volume up", "make it louder" | The volume-up key |
| "turn the volume down three times" | The volume-down key, three times |
| "mute", "pause the music", "next song", "play the previous song" | Mute, play/pause, next or previous track |
| "scroll down", "scroll up a little" | Scrolls; how far is a level the model picks |
| "go to the top of the page", "go to the end of the document" | ⌘↑, ⌘↓ |
| "press the down arrow three times" | ↓ three times |

### Several commands in one breath

| You say | What happens |
|---|---|
| "Open Safari and go to youtube.com" | Opens Safari, then the site |
| "Open Notes, make a new note and type buy milk" | Three commands, one after another |
| "Select all, copy, and then open Notes" | ⌘A, ⌘C, then opens Notes |
| "New tab. Go to apple.com." | ⌘T, then the site |
| "Open Calculator. What's 8 plus 5?" | Opens Calculator, types `8+5=` |
| "Scroll down and then go back" | Scrolls, then ⌘[ |
| "Type salt and pepper" | One command: types "salt and pepper" |
| "Select the third" (pause) "paragraph" | Waits for the rest, then selects the third paragraph |
| "Click on the" (pause) "references link" | Waits for the rest, then clicks the link |
| "Open the, uh, downloads folder" | Opens Downloads |

Where one command ends and the next begins is a question to the model too, so the "and" in
"salt and pepper" doesn't split it.

### One command, several actions

Some commands take more than one action. After each action the agent looks at the screen
again, tells the model what changed, and asks again, until the model says the command is done
(at most 6 actions).

<!-- MULTI-STEP: filled in after the expansion tests -->

### Waits for a yes, or does nothing

| You say | What happens |
|---|---|
| "send the email" | Nothing yet: it prints that this can't be taken back, and waits up to 20 seconds for a spoken yes |
| then "yes, send it" | Clicks Send |
| or "no wait, don't" | Nothing |
| "empty the trash" | Waits for a yes |
| "Um, let me think", "Yeah, I'll call you back in five minutes", "Thanks, that's all" | Nothing: not a command |
| "Do you think we should order pizza tonight?", "how many notes do I have" | Nothing: it only acts, and can't answer questions |
| "Open the", and then nothing | Nothing: the command was cut off |
| "make me a sandwich" | Nothing: no action can do it |

Whether a step can't be taken back is a question to the model: sending a message or email,
posting or sharing publicly, deleting files for good, moving many files to the Trash at once,
throwing away unsaved work you didn't ask to discard, buying or paying, and submitting an
order, payment or application all wait for your yes.

## How it works

The program asks; the model answers. Each request carries a description of the moment (what
you said, the app in front, what is on screen, what was done so far) and a set of questions,
each with a typed answer. Jev answers all the questions of a request in parallel. It keeps no
memory, so your last 5 commands go into every request.

```mermaid
flowchart TD
    A(["You speak"]) --> B["Whisper writes down what you say, on your Mac"]
    B --> C["At each half-second pause:<br/>everything said so far"]
    C --> D["One request to Jev, without the screenshot.<br/>About 16 questions, answered in parallel"]
    D --> K{"A finished command?"}
    K -->|"not yet"| B
    K -->|"yes"| E{"Must the step find something on screen,<br/>or is Jev unsure?"}
    E -->|"yes"| F["A second request, with the screenshot:<br/>which thing, and where"]
    E -->|"no"| G["Act in front of you:<br/>real mouse and keyboard, gold pointer"]
    F --> G
    G --> H{"Command done?"}
    H -->|"not yet"| I["Look again and ask again,<br/>told what changed"]
    I --> E
    H -->|"yes"| J(["Listen for the next command"])
```

1. **Listening.** Whisper base runs on your Mac (MLX). At each half-second pause it writes down
   everything said so far. Your app names, and words like tabs, folders and links, are given
   to it as hints. While you talk, the agent already reads the screen.
2. **The first request** has no screenshot. It carries what you said; the app in front, its
   window title, selection and any dialog; the names of up to 150 things on screen; and the
   app's menu commands. Its questions: is this a command, is it finished, does a second command
   start somewhere, which action, which app, key, menu command or words, is it risky, and does
   one action do it all. A one-step command like "open notes" is this one request and nothing
   more.
3. **The screenshot, only when needed.** If the step must find something on screen (click,
   double-click, right-click, drag, select text, move the mouse, or scroll in a part of the
   window you named, such as a sidebar), or the answers are unsure, a second, shorter request
   sends a 768 px screenshot and asks which thing and where. A small target gets one more look,
   at a zoomed-in crop.
4. **Acting.** The step runs in front of you with the real mouse and keyboard, and the gold
   pointer shows where. A step that can't be taken back waits for a spoken yes.
5. **Again, until done.** After a short wait (0.15 s, or 1 s after opening a website or a web
   search) it looks again, tells the model what changed, and asks again, until the model says
   the command is done, at most 6 actions. It doesn't ask again when the model said beforehand
   that this action finishes the command, or once it has taken as many actions as the model
   said the command needs.

![One step from the offline tests, on a rendered test screen](docs/one-step.png)

*One step of a command in the offline tests.*

One command from a test run on 2026-12-16, "copy the second paragraph" in TextEdit, as the agent
prints it:

```text
heard> copy the second paragraph   [207 ms, finished 0.97]
  [2342 ms] select_text (0.93), 2 actions needed
    -> Dragged.
  [446 ms] shortcut (1.00)
    -> Pressed cmd+c in TextEdit.
  done in 2.7s
```

The request at the pause took 207 ms without the screenshot: a finished command of 2 actions,
the first one selecting text. Selecting needs the screen, so a second request sent the
screenshot (2135 ms, so 2342 ms for that step). After the drag, one more request without the
screenshot chose ⌘C, the last action.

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
| `continues_last` | noul | What you said finishes or corrects the command just done |
| `confirms` | noul | You said yes to a step that was waiting for it |
| **For each action** | | |
| `action` | choice | The next action, one of 19: open_app, open_folder, go_to_website, web_search, click, double_click, right_click, drag, move_mouse, nudge_mouse, type_text, calculate, shortcut, menu_command, system_key, scroll, select_text, done, unclear |
| `steps_needed` | choice | How many actions the command takes: 1, 2, 3, or 4 or more (asked before the first action) |
| `last_step` | noul | One action does all that is left, so there is no look after it |
| `command_done` | noul | The command is done (asked after an action) |
| `risky` | noul | The step can't be taken back, so it waits for a yes |
| **Details of the action** | | |
| `app` | choice | Which app to open, from your apps, running and installed (up to 254) |
| `folder` | choice | Which usual folder: Desktop, Documents, Downloads, Home, Applications, Pictures, Music, Movies, iCloud Drive or Trash |
| `shortcut` | choice | Which key or key combination, from 62 named ones plus any keys you said |
| `menu_0`, `menu_1`, … | choice | Which command from the menus of the app in front (up to 254 per question) |
| `text` | choice | The words to type, the website or the search, picked from the phrases in what you said; for Calculator, the sum in symbols |
| `system_key` | choice | Which media key: volume up or down, mute, play or pause, next or previous track |
| `times` | choice | How many times to press the key, scroll or nudge: 1 to 10 |
| `scroll_direction` | choice | Which way to scroll, or to nudge the pointer |
| `scroll_amount` | score | How far to scroll, on 4 levels from a few lines to several screens |
| `scroll_part` | noul | You named one part of the window to scroll in, such as a sidebar |
| `at_pointer` | noul | "Here" or "there" means the spot under the gold pointer (asked after the agent moved it) |
| **With the screenshot** | | |
| `target` | choice | Which thing on screen to click, drag, select or move to, from up to 253 names, or the spot under the pointer |
| `target_box` | box | Where that thing is in the screenshot |
| `target_visible` | noul | It can be seen on screen |
| `drop_target` | choice | Where to drop what it drags |
| `select_from`, `select_to` | choice | Where a text selection starts and ends |

A model that takes no pictures gets `target`, `drop_target`, `select_from` and `select_to` in
its text-only request instead, and picks by name. The thresholds that turn answers into actions
are at the top of `agent.py`; [PLAN.md](PLAN.md) explains them.

### Files

| File | What it does |
|---|---|
| `agent.py` | The questions, the thresholds and the step loop |
| `decide.py` | The decision-model client: OpenRouter's `/api/v1/decisions` with `typesafe/jev-1.14` by default, or any server with the same API |
| `voice.py` | Speech to text on your Mac (Whisper base, MLX) |
| `mac_actions.py` | The actions (open an app, folder or website, click, drag, type, keys, menu commands, media keys, scroll), screenshots, on-screen text (Vision) and Accessibility. No AI. |
| `overlay.py` | The gold pointer |
| `steplog.py` | Saves each command's screenshots and answers in `logs/` |
| `tests/` | The offline tests |
| `tools/make_demo.py` | Makes the demo video, the GIF and `docs/one-step.png` from an offline test run (see [Offline tests](#offline-tests)) |
| `PLAN.md` | How it works in detail, the thresholds, and test results |

## How fast, how well

Measured with the real Jev (`typesafe/jev-1.14`) over OpenRouter, on the offline tests. The
numbers change as the tests grow; the column says when they were measured.

| | 2026-12-16 |
|---|---|
| Main suite, before the 25 new multi-step cases | 210 of 211 passed |
| Held-out set: 49 commands never used for tuning | 48 of 49 passed |
| Main suite with the 25 new multi-step cases | 226 of 236 passed |
| Requests timed (full suite) | 494 |
| One request without a screenshot | median 769 ms, 90th percentile 1768 ms |
| One request with a screenshot | median 1511 ms, 90th percentile 3215 ms |
| Size of one request | about 19.5k characters and 282 options |

Most of the misses are new multi-step commands, such as "close the first tab" while tab 2 is in
front, or "quit notes" while Safari is in front. A fix is being built. A request's time is
measured on the Mac, from sending it to having its answers, so it includes the network.
[PLAN.md](PLAN.md) has more results, including how much faster commands got when the first
request stopped carrying the screenshot.

## Cloud or local

| | Jev on OpenRouter (default) | Open model on your Mac (`--local`) |
|---|---|---|
| Setup | An OpenRouter key in the Keychain | [Ollaya](https://github.com/ollaya-dev/ollaya) and one model; no key |
| Model | `typesafe/jev-1.14` | `winnow:e4b` (4B-class; Ollaya lists it as needing an NVIDIA GPU, [more](#run-it-with-a-local-model)), or another with `--model` |
| What leaves your Mac | What you said, what is on screen by name, and a screenshot when a step needs one ([Privacy](#privacy)) | Nothing |
| Screenshots | Yes, with boxes for where to click | No: it picks what to click by name, so an icon-only button with no Accessibility name can't be clicked |
| Speed | Median 769 ms a request without a screenshot, 1511 ms with one (2026-12-16) | Not timed on a Mac yet. Ollaya gives 113 ms for five questions on an RTX 5090, and 516 ms with `laya:multilingual` on a CPU |
| Accuracy on typed decisions, as Ollaya reports it | 0.738 (TypeSafe's figure) | 0.724 (`winnow:e4b`) |
| Tested | Offline tests: 226 of 236 (210 of 211 before the 25 new multi-step cases), held-out 48 of 49 ([more](#how-fast-how-well)) | Only against a stand-in server that answers like Ollaya's documented API |
| Cost | OpenRouter credits | None; check the model's licence |

Whisper runs on your Mac either way. It is downloaded from Hugging Face on the first run, and
after that it starts without going online.

## The gold pointer is the agent's

When the agent clicks, moves the mouse or drags, a big gold arrow glides there, and a ring
ripples at each click (orange for a right click). The arrow is the agent's pointer: the model is
told where its tip is and what is under it, so "click here", "scroll down here" and "drag it
there" work right after a move ([examples](#the-gold-pointer)).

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

## Setup

macOS on Apple silicon (Whisper runs on MLX), with [uv](https://docs.astral.sh/uv/) installed
(`brew install uv`). Tested with Python 3.13.

```bash
git clone https://github.com/AzizMuminov/open-skydive.git && cd open-skydive
uv venv --python 3.13 .venv && uv pip install --python .venv/bin/python -r requirements.txt
```

For Jev, store your OpenRouter key in the Keychain (it asks for the key). Skip this for a local
model.

```bash
security add-generic-password -a "$USER" -s openrouter-api-key -w
```

The key is read from the Keychain (or the `OPENROUTER_API_KEY` environment variable), never
from a file in this folder.

To run it as `mac-agent` from any folder, add a launcher (run this inside the folder):

```bash
mkdir -p ~/.local/bin && printf '#!/bin/zsh\ncd "%s" && exec .venv/bin/python agent.py "$@"\n' "$PWD" > ~/.local/bin/mac-agent && chmod +x ~/.local/bin/mac-agent
```

If the shell then says `command not found: mac-agent`, add that folder to your PATH and open a
new terminal window:

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc
```

Permissions for the app you run it from (Terminal, iTerm, or any app whose built-in terminal
you use), in System Settings > Privacy & Security: **Screen Recording**, **Accessibility**,
**Microphone**. Quit and reopen that app after turning them on.

## Run

```bash
mac-agent --voice                    # from any folder (launcher in ~/.local/bin)
.venv/bin/python agent.py --voice    # speak
.venv/bin/python agent.py            # type commands
.venv/bin/python agent.py "open notes"
.venv/bin/python agent.py --local --voice   # a decision model on this Mac (below)
```

| Option | What it does |
|---|---|
| `--voice` | Speak commands instead of typing them |
| `--local` | Use an open decision model on this Mac, served by Ollaya at `http://127.0.0.1:11435/v1/decisions` (model `winnow:e4b` unless `--model` or `DECISIONS_MODEL` says otherwise) |
| `--url URL` | The decisions endpoint of another Jev-compatible server (without `--local`, give `--model` too) |
| `--model NAME` | The decision model's name |
| `"a command"` | Run one command and exit |

The first `--voice` run downloads the Whisper speech model (about 145 MB). It acts when you
pause, and prints each step in the terminal. Say "quit", "exit", "stop listening" or "goodbye"
to stop, or press Ctrl-C.

**Keyboard layout:** shortcuts are sent as key positions on a U.S. keyboard. Use the ABC or
U.S. layout while the agent runs. On other layouts a shortcut can land on a different key: on
French AZERTY, ⌘A arrives as ⌘Q and quits the app.

## Run it with a local model

Open Skydive works with any server that has Jev's decisions API. [Ollaya](https://github.com/ollaya-dev/ollaya)
(open source, Apache-2.0) is one: it runs open decision models on your own computer. It wants
no key unless you set one. What you say and what's on your screen stay on your Mac.

1. Install Ollaya. For a Mac (Apple silicon, macOS 14 or newer) there's a menu-bar app at
   <https://ollaya.dev/download>, or use the install script:

   ```bash
   curl -fsSL https://ollaya.dev/install.sh | sh
   ```

2. Start it and leave it running (the menu-bar app does this for you). It listens on
   `127.0.0.1:11435`; if you change that with `OLLAYA_HOST`, give Open Skydive the new
   address with `--url`.

   ```bash
   ollaya serve
   ```

3. In another terminal window, download a model once. Ollaya recommends `winnow:e4b`, a
   4B-class model (an 8 GB download). Ollaya reports 0.724 accuracy on typed decisions for
   it, against TypeSafe's 0.738 for Jev. Check that it runs on your Mac first: Ollaya's
   download page says it needs an NVIDIA GPU with 10 GB or more and gives Macs `laya`
   instead, while Ollaya's README says its GGUF models, winnow among them, run on Apple
   silicon with Metal. It hasn't been tried with Open Skydive on a Mac.

   ```bash
   ollaya pull winnow:e4b
   ```

4. Run Open Skydive with it:

   ```bash
   mac-agent --local --voice
   ```

`--model NAME` picks another model you've downloaded. `--url URL` points at the decisions
endpoint of another compatible server, for example on another computer (leave out `--local`
for that: with it, the server must be on this Mac). Without `--local` the model name is
`typesafe/jev-1.14` unless you say otherwise, so give `--model` with `--url` too. The same
settings as environment variables: `DECISIONS_URL`, `DECISIONS_MODEL`, and `DECISIONS_KEY` if
the server wants a key (Ollaya does only when you set `OLLAYA_API_KEY`).

What is different with a local model:

- **No screenshot.** Ollaya's `/v1/decisions` takes text only and has no box questions. The
  agent sends the names of what's on screen instead (buttons, fields, links, lines of text,
  read by Accessibility and macOS text recognition on your Mac), and the model picks what to
  click by name. An icon-only button that has no Accessibility name can't be clicked. If a
  server takes screenshots and box questions the way Jev does, set `DECISIONS_PICTURES=1`.
- **Fewer options per question on small models.** `laya`, the model Ollaya's download page
  gives for Macs, sends English to `laya:en`, which takes about 125 options per question
  (`laya:multilingual` about 250). A busy screen has more, and the request then fails with
  error 422 (too many options). Ollaya documents no such limit for `winnow:e4b`.
- **Speed depends on your Mac.** Ollaya gives 113 ms for five questions on an RTX 5090, and
  516 ms with `laya:multilingual` on a CPU. Each Open Skydive request asks about 20, as a
  model without pictures also gets the questions about what to click in every request. It
  hasn't been timed on a Mac yet.
- **Tuned with Jev.** The wording and thresholds were tuned with Jev, and Open Skydive's local
  mode has been tested only against a stand-in server that answers like Ollaya's documented
  API. Run the offline tests on your model to see how it does (below).
- **Licences differ by model.** Check a model's licence before you use it for work: for
  example `nimble:9b-v3` is non-commercial (CC BY-NC 4.0), and `d1`'s LFM Open License doesn't
  cover commercial use by organizations with US$10 million or more in yearly revenue.

## Settings

| Environment variable | Default | What it does |
|---|---|---|
| `OPENROUTER_API_KEY` | not set | The OpenRouter key; when it isn't set, the key is read from the Keychain |
| `DECISIONS_MODEL` (or `JEV_MODEL`) | `typesafe/jev-1.14`; `winnow:e4b` with `--local` | The decision model |
| `DECISIONS_URL` (or `JEV_URL`) | `https://openrouter.ai/api/v1/decisions`; `http://127.0.0.1:11435/v1/decisions` with `--local` | Another server with the same API (with `--local`, one on this Mac). OpenRouter is always reached over HTTPS |
| `DECISIONS_KEY` | not set | A key for a server other than OpenRouter, if it wants one |
| `DECISIONS_PICTURES` | `1` on OpenRouter, `0` elsewhere | Whether the model gets screenshots and box questions |
| `WHISPER_MODEL` | `mlx-community/whisper-base-mlx` | The speech model. `mlx-community/whisper-small-mlx` is more accurate but about 3x slower |
| `WHISPER_LANGUAGE` | `en` | The language to transcribe. Another code, such as `de`, transcribes that language |
| `PAUSE_S` | `0.5` | Seconds of quiet before the model is asked |
| `SKYDIVE_POINTER` | on | `off` hides the gold pointer |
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
```

The groups are `apps`, `web`, `text`, `finder`, `dlg`, `menu`, `calc`, `sys`, `win`, `mouse`,
`sp` (speech: pauses, several commands, chatter), `icon`, `form`, `safe` and `exp` (the 25 new
multi-step cases: first get to a tab, file, paragraph, app or field, then act on it). The 49
held-out cases (`hold-…`) run only with `--held-out`. `--repeat N` runs each case N times;
`--no-log` saves no screenshots or answers.

With a local model, point them at it with the environment variables above (and fewer at a
time, `-j 2`):

```bash
DECISIONS_URL=http://127.0.0.1:11435/v1/decisions DECISIONS_MODEL=winnow:e4b .venv/bin/python tests/run.py -j 2
```

Screenshots and decisions for each case go to `tests/out/` (the last 3 runs are kept). The
screens render at your display's scale: 2880×1800 on a Retina display, which is what the
results in `PLAN.md` used.

The demo at the top is made from one such run. `tools/make_demo.py` replays the chosen cases on
the rendered screens with Jev's logged answers and times, and checks each spoken clip with the
app's own Whisper. It needs ffmpeg (`brew install ffmpeg`); `--voice` makes missing clips with
a text-to-speech model on OpenRouter.

```bash
.venv/bin/python tools/make_demo.py --run tests/out/<time> --voice \
    --scenarios sp-calc,web-search,finder-drag,mouse-scroll-here,text-copy2,sp-three
```

## Privacy

With Jev, requests go to OpenRouter, which passes them to TypeSafe. Each command starts with a
request without a screenshot. It holds:

- what you said, and your last 5 commands with what was done for them;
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
or don't make a step. When the thing to click is small, a sharper crop around it (up to
1024 px) follows. Close anything private before giving a command. TypeSafe says Jev's image
and box features aren't ready for production yet.

With a local model (`--local`), requests go only to the server on this Mac, and none of this
leaves it. The speech model is downloaded from Hugging Face on the first run; after that,
nothing goes to Hugging Face. Screenshots and
decisions are saved in `logs/` on your Mac (`AGENT_LOG=0` turns that off).

## Known limits

- It only acts. It doesn't talk and can't answer questions; it prints what it did in the
  terminal.
- Drag and drop between windows, games, canvas apps (Figma, maps) and apps without
  Accessibility labels rely on Jev's box alone.
- Chrome hides web-page elements from Accessibility unless asked. The agent asks, but this is
  untested on a real Mac; on-screen text and boxes cover pages either way.
- Screenshots cover the main display only.
- Whisper base can mishear rare words, even with the hints.
- Shortcuts need the ABC or U.S. keyboard layout (see [Run](#run)).
- A local model gets no screenshot (see [Cloud or local](#cloud-or-local)).
- The offline tests don't cover real screenshots, the real timing of clicks and typing, or
  speech.
