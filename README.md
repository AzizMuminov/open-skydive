# Open Skydive

Control your Mac by voice. A decision model picks every step, and you watch each one happen.

[![Open Skydive carrying out spoken commands on rendered test screens, with its gold pointer](docs/demo.gif)](docs/demo.mp4)

*Made from the offline tests of the previous version: rendered test screens and Jev's real
decisions, not a screen recording. The spoken commands were voiced by a text-to-speech model on
OpenRouter; Open Skydive itself never speaks. Click the picture for the video with sound (58
seconds).*

Open Skydive is a prototype voice agent for macOS on Apple silicon. You speak, Whisper writes
down what you said on your Mac, and a decision model decides what to do. Every decision is a
typed answer to a question: yes or no as a probability, one option from a list, a level on a
scale, or a box on the screenshot. There is no chat model and there are no hard-coded keyword
rules: the code lists the options, and the model picks one. The actions run in front of you,
mouse first, the way you would do them: it clicks tabs, buttons, links and files, picks commands
from the app's own menus, and types. It presses keys only where they mean the same in every app
(copy, paste, undo, Return, Escape) or across the system (Spotlight, screenshots). A big gold
pointer shows where the agent is working. It runs with TypeSafe's Jev on OpenRouter, or with an
open decision model on your own Mac.

[What you can say](#what-you-can-say) · [How it works](#how-it-works) ·
[How fast, how well](#how-fast-how-well) · [Cloud or local](#cloud-or-local) ·
[Setup](#setup) · [Run](#run) · [Settings](#settings) · [Offline tests](#offline-tests) ·
[Privacy](#privacy)

## What you can say

Every phrase below is a case in the offline tests, or a plain variant of one. You don't have to
use these words: on 131 test commands worded in ways it was never tuned on, it did the right
thing in 350 of 393 runs (89%). "File > New Tab" means it picks that command from
the app's menus: the gold pointer goes to the menu's name in the menu bar. ⌘ is Command, ⇧ Shift,
⌃ Control.

### Apps and websites

| You say | What happens |
|---|---|
| "open notes", "launch safari", "start spotify" | Opens the app, or brings it to the front |
| "switch to notes", "go back to safari" | Switches to that app |
| "open whats app", "open zoom" | Opens WhatsApp or zoom.us: it matches what it heard to the names of your apps |
| "Could you please open the Notes app for me?", "Hey computer, open Safari" | Opens the app |
| "quit textedit", "hide safari" | TextEdit > Quit TextEdit, Safari > Hide Safari |
| "go to youtube.com", "open wikipedia dot org" | Opens the site in the browser in front, or in your default browser |
| "search the web for best pizza near me", "google best pizza near me" | Opens Google's results for "best pizza near me" |

### In the browser

| You say | What happens |
|---|---|
| "open a new tab", "close this tab", "reload the page" | File > New Tab, File > Close Tab, View > Reload Page |
| "go back", "go forward" | History > Back, or clicks the back or forward button |
| "switch to the youtube tab", "next tab" | Clicks the tab |
| "bookmark this page", "zoom in", "open a new private window" | Bookmarks > Add Bookmark…, View > Zoom In, File > New Private Window |
| "go to the address bar" | Clicks the address bar |
| "click on references", "click the smell link in the first paragraph" | Clicks that link on the page |
| "click on the second result", "open tony's pizzeria" | Clicks that search result |
| "find the word flavorant on this page" | Edit > Find > Find…, then types "flavorant" |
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
| "make a new folder", "get info", "quick look at it" | File > New Folder, File > Get Info, Space |
| "move it to the trash" | File > Move to Trash, for the selected file |
| "show the files as a list", "sort the files by name", "show the path bar" | Clicks the view button, or picks the menu command |
| "rename it to final report" | Starts renaming the selected file (Return), types "final report", presses Return |
| "search for invoice" | Clicks the search field, types "invoice" |
| "press command shift G" | Go > Go to Folder…: the menu command those keys stand for |

### Text

| You say | What happens |
|---|---|
| "type hello world", "write call the dentist on monday" | Types the words where the cursor is |
| "select the second paragraph" | Drags across the paragraph to select it |
| "copy the second paragraph" | Selects it, then ⌘C |
| "select everything and copy it" | ⌘A, then ⌘C |
| "copy that", "make it bold", "delete it" | Acts on the selection: ⌘C, Format > Font > Bold, Delete |
| "make it upper case" | Edit > Transformations > Make Upper Case |
| "make a new note", "make a checklist", "make this line a heading" | In Notes: a new note, a checklist, a heading |
| "search my notes for budget" | Clicks the search field, types "budget" |
| "save the document", "undo that", "print this" | File > Save…, ⌘Z, File > Print… |
| "press enter twice", "press tab" | Return twice; Tab |
| "add bob@example.com to the cc field" | In Mail: clicks the Cc field, types "bob@example.com" |

### Windows, menus and dialogs

| You say | What happens |
|---|---|
| "minimize this window", "close the window", "make it full screen" | Window > Minimize, File > Close, View > Enter Full Screen |
| "switch to the next finder window" | Window > Cycle Through Windows |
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
| "clear it", "copy the result" | Clicks AC; ⌘C |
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
| "New tab. Go to apple.com." | Clicks the new-tab button, types apple.com, presses Return |
| "Open Calculator. What's 8 plus 5?" | Opens Calculator, types `8+5=` |
| "Scroll down and then go back" | Scrolls, then clicks the back button |
| "Type salt and pepper" | One command: types "salt and pepper" |
| "Select the third" (pause) "paragraph" | Waits for the rest, then selects the third paragraph |
| "Click on the" (pause) "references link" | Waits for the rest, then clicks the link |
| "Open the, uh, downloads folder" | Opens Downloads |

Where one command ends and the next begins is a question to the model too, so the "and" in
"salt and pepper" doesn't split it.

### One command, several actions

Some commands take more than one action. After each action the agent looks at the screen
again, tells the model what changed, and asks again, until the model says the command is done
(at most 6 actions). Two questions shape this: does the command first have to get to what it
acts on (another tab, an app, a file, some text, a field), and does one more action then do all
the rest. When the model has already picked that next action, the agent does it right after
looking, without asking again.

| You say | What happens |
|---|---|
| "close the second tab", with another tab in front | Clicks the second tab, then File > Close Tab |
| "add the inbox tab to my reading list" | Clicks the Inbox tab, then Bookmarks > Add to Reading List |
| "switch to the tab where the server is running" in Terminal, "go to the second tab" in Finder | Clicks that tab: tabs work in any app, not only the browser |
| "quit notes", "hide notes", with Safari in front | Switches to Notes, then Notes > Quit Notes or Notes > Hide Notes |
| "minimize notes", "close the notes window", with Safari in front | Switches to Notes, then clicks the window's minimize or close button |
| "move report.pdf to the trash", "get info on the budget file" | Clicks the file, then File > Move to Trash or File > Get Info |
| "rename notes.txt to todo" | Clicks notes.txt, File > Rename, types "todo", presses Return |
| "make the second paragraph bold", "delete the third paragraph" | Selects the paragraph, then Format > Font > Bold, or Delete |
| "copy the address of this page" | Clicks the address bar, then ⌘C |
| "search youtube for cats", on YouTube | Clicks YouTube's search box, types "cats", presses Return |
| "drag report.pdf onto the downloads tab" | Drags the file onto that Finder tab |
| "open finder, go to downloads and switch to list view" | Opens Finder, opens Downloads, clicks the list view button |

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
   where. A small target gets one more look, at a zoomed-in crop. In the tests, about one
   screenshot goes out for every 4 test commands.
4. **Acting, mouse first.** Tabs, buttons, links, files and fields are clicked, with the gold
   pointer gliding there first. An app's own commands are picked from its menus: the gold
   pointer goes to the menu's name in the menu bar, and the command is pressed through
   Accessibility, without the menu dropping down (only if the app refuses that, its keys are
   pressed). Words are typed. Keys are pressed only where they mean the same in every app (copy,
   paste, cut, undo, select all, Return, Escape, Tab, arrows), across the system (Spotlight,
   screenshots, Mission Control, lock screen), or when you name them; keys you name that stand
   for a menu command of the app in front pick that command. A step that can't be taken back
   waits for a spoken yes.
5. **Again, until done.** After a short wait (0.15 s, or 1 s after opening a website or a web
   search) it looks again, tells the model what changed, and asks again, until the model says
   the command is done, at most 6 actions. It doesn't ask again when the model said beforehand
   that this action finishes the command, or once it has taken as many actions as the model
   said the command needs, or when the first action only got somewhere and the model had
   already picked the action that follows.

![One step from the offline tests, on a rendered test screen](docs/one-step.png)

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
| `confirms` | noul | You said yes to a step that was waiting for it |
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
| `tests/` | The offline tests, and `check_voice.py`, which times the voice path |
| `tools/make_demo.py` | Makes the demo video, the GIF and `docs/one-step.png` from an offline test run (see [Offline tests](#offline-tests)) |
| `PLAN.md` | The plan and test results of the previous version, before it went mouse first |

## How fast, how well

Measured on 2026-12-17 with the real Jev (`typesafe/jev-1.14`) over OpenRouter, on the offline
tests. This version and the previous one (commit 19b1858) ran the main suite at the same time, so
both had the same network. Each case ran 3 times. A test command is one case: what you say, sometimes with
several commands in it.

| | Previous version | This version |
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
talking. A drag, which needs the screenshot, took 1.37 s. Sometimes an early request gets no
answer, and is asked again 2 s after the pause.

The misses in the main suite: typing into a field that already has text adds to it instead of
replacing it ("put lunch on friday in the subject"), "close the one you just opened" after a
new tab was opened in Terminal, and some commands that first go to another tab or browser
and then search or copy there. A request's time is measured on the Mac, from sending it to having its
answers, so it includes the network.

The held-out commands are the 49 in `tests/scenarios.py` (`--held-out`) and 82 more kept out
of this repository, so that nothing was tuned on them. Most of the misses are among the 43 kept
out for turning one command into several actions, or several commands into one: 97 of 129 runs
passed there.

## Cloud or local

| | Jev on OpenRouter (default) | Open model on your Mac (`--local`) |
|---|---|---|
| Setup | An OpenRouter key in the Keychain | [Ollaya](https://github.com/ollaya-dev/ollaya) and one model; no key |
| Model | `typesafe/jev-1.14` | `winnow:e4b` (4B-class; Ollaya lists it as needing an NVIDIA GPU, [more](#run-it-with-a-local-model)), or another with `--model` |
| What leaves your Mac | What you said, what is on screen by name, and a screenshot when a step needs one ([Privacy](#privacy)) | Nothing |
| Screenshots | Yes, with boxes for where to click | No: it picks what to click by name, so an icon-only button with no Accessibility name can't be clicked |
| Speed | Median 456 ms of waiting for Jev per test command; the first request 199 ms (2026-12-17) | Not timed on a Mac yet. Ollaya gives 113 ms for five questions on an RTX 5090, and 516 ms with `laya:multilingual` on a CPU |
| Accuracy on typed decisions, as Ollaya reports it | 0.738 (TypeSafe's figure) | 0.724 (`winnow:e4b`) |
| Tested | Offline tests: 889 of 903 runs, held-out 350 of 393 ([more](#how-fast-how-well)) | Only against a stand-in server that answers like Ollaya's documented API |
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
  516 ms with `laya:multilingual` on a CPU. Each Open Skydive request asks about 22. It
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
| `EARLY_S` | `0.2` | Seconds of quiet before Whisper writes down what you said and the first request goes out |
| `PAUSE_S` | `0.5` | Seconds of quiet before it acts |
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
.venv/bin/python tests/check_voice.py          # the voice path, timed, with a stand-in for Jev
.venv/bin/python tests/check_voice.py --jev -n 3   # the same with Jev, 3 rounds
```

The groups are `apps`, `web`, `text`, `finder`, `dlg`, `menu`, `calc`, `sys`, `win`, `mouse`,
`sp` (speech: pauses, several commands, chatter), `icon`, `form`, `safe`, `demo` (the demo's
commands), `exp` (first get to a tab, file, paragraph, app or field, then act on it) and `atom`
(54 cases of one command becoming several actions, several commands becoming one, tabs in
Finder and Terminal, and what the agent remembers). The 49 held-out cases (`hold-…`) run only
with `--held-out`. `--repeat N` runs each case N times; `--no-log` saves no screenshots or
answers.

`check_voice.py` plays speech made with `say -o` (written to a file, never played aloud) and
the recordings in `docs/demo/voice` to the agent in real time, on the stand-in Mac. It needs no
microphone and moves nothing on your screen.

With a local model, point them at it with the environment variables above (and fewer at a
time, `-j 2`):

```bash
DECISIONS_URL=http://127.0.0.1:11435/v1/decisions DECISIONS_MODEL=winnow:e4b .venv/bin/python tests/run.py -j 2
```

Screenshots and decisions for each case go to `tests/out/` (the last 3 runs are kept). The
screens render at your display's scale: 2880×1800 on a Retina display, which is what the
results above used.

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
- what the last 2 other apps or tabs you used showed: the app, the tab or window title, and up
  to 300 characters of their text;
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
- Menu commands are pressed through Accessibility: the gold pointer goes to the menu's name, but
  the menu doesn't drop down on screen.
- macOS has one pointer: yours jumps to each spot the agent clicks, and only the gold pointer
  glides there.
- Whisper base can mishear rare words, even with the hints.
- Shortcuts need the ABC or U.S. keyboard layout (see [Run](#run)).
- A local model gets no screenshot (see [Cloud or local](#cloud-or-local)).
- The offline tests don't cover real screenshots, the real timing of clicks and typing, or
  speech.
