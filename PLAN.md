# Plan: a voice agent that handles 90% of everyday Mac commands

Goal: at least 90% of the scenarios in `tests/scenarios.py` do exactly the right thing, with
Jev making every decision, nothing hidden in the background, and about one second from the
end of speech to the action.

## 1. What happens to one sentence

| Time | What happens |
|---|---|
| speech starts | Screenshot, on-screen text (macOS Vision) and the front app's Accessibility elements are read while you're still talking. The menu list is refreshed if it's more than 15 s old. |
| 0.5 s of quiet | Whisper transcribes everything so far (English, about 0.13 s). The full-stop Whisper adds at every pause is removed, so a cut-off sentence doesn't look finished. |
| | One Jev request asks every question at once (section 3). |
| | Not a command, not finished yet, or waiting for "yes": nothing happens and listening continues. |
| finished | The speech is split into commands where Jev says a new one starts. Each command runs: act, look again, ask again, until Jev says it's done or the predicted number of actions is reached. When Jev is sure the step it's taking finishes the command (`last_step`), it stops without looking again. |
| 1.2 s of quiet | End of speech: act on what was said even if Jev isn't sure it's finished. |
| up to 6 s after an action | A fragment ("paragraph") that completes or corrects the last command is joined to it, and the joined command runs again. |

## 2. What the agent sees

- **Screenshot**: the main display, sent to Jev at 1024 px.
- **Text on screen** (Vision, about 90 ms): each line with its position. Lines split at wide gaps
  ("Save   Cancel" becomes two).
- **Accessibility elements** of the front window (about 150 ms budget): buttons, links, tabs,
  text fields, checkboxes, pop-ups, sidebar and list items, with their role, label and exact
  frame. They cover icon-only buttons that have no text ("Back", "Share", "New Note").
  Chrome, Edge, Brave and Electron apps are asked once to build their accessibility tree
  (`AXManualAccessibility`), so web-page links and buttons show up there too.
- **Targets**: elements and text lines merged into one list. A text line inside an element with
  the same words is dropped. Names look like `Save (button)`, `Search (text field)`,
  `Downloads (item)`. A name used twice gets a place word (`top left`), and "blue" when it
  is blue text (a link next to a heading of the same name). At most 254.
- **Menus** of the front app, read through Accessibility and cached for each app. Left out:
  the Apple menu (Restart, Shut Down…), Services, Open Recent, and the history, bookmark and
  window lists, which hold your page and document names.
- **State**: what was said, steps already done, the last 5 commands, the app in front, what
  has keyboard focus, and a pending risky action if one is waiting for "yes".

## 3. Questions in every request (fan-out, answered in parallel)

| Name | Type | What it decides |
|---|---|---|
| action | choice | one of the actions in section 4 |
| steps_needed / command_done | score / noul | how many actions it takes (first step) / whether it's done (later steps) |
| last_step | noul | the action about to be taken finishes the command: no extra request after it |
| target | choice | which target to click, double-click, right-click or type into |
| target_box | box | where it is, when it isn't in the target list (icons); refined with a zoomed look when small |
| target_visible | noul | the thing is on screen at all |
| drop_target | choice | what to drop it on, when the step drags something |
| select_from, select_to | choice | first and last text line to select |
| text | choice | the exact words to type, search for or visit: phrases of what was said, plus sums written for Calculator |
| app | choice | installed and running apps, plus Finder |
| folder | choice | Desktop, Documents, Downloads, Home, Applications, Pictures, Music, Movies, iCloud Drive, Trash |
| shortcut | choice | 62 named keyboard commands; each shows the front app's menu command for the same keys ("in Finder: File > New Folder") |
| menu_0, menu_1… | choice | menu commands of the front app (`View > Show Sidebar`), 254 per question |
| system_key | choice | volume up/down, mute, play/pause, next, previous |
| times | choice | how often to press a key (1–10; "twice", "a lot") |
| scroll_direction, scroll_amount | choice / score | which way and how far |
| risky | noul | it would send, post, delete, buy, pay or submit |
| listening only: finished, has_command, split_N, continues_last, confirms | noul | see section 1 |

## 4. Actions

| Action | How it's done (all in front of you) |
|---|---|
| open_app | `open -a`, waits until the app is in front |
| open_folder | `open ~/Downloads` etc.: a Finder window comes to the front |
| go_to_website | `open -a <browser in front> URL`, or the default browser |
| web_search | the same with a Google search for the chosen words |
| click, double_click, right_click | the real pointer moves and clicks the centre of the chosen element or text, or Jev's box |
| drag | the pointer presses on the thing, moves slowly onto the drop target and lets go |
| type_text | typed into whatever has focus |
| calculate | opens Calculator if it isn't in front and types the whole sum and = |
| shortcut | key presses, repeated `times` |
| menu_command | the item's own keyboard shortcut if it has one, else the menu item is pressed through Accessibility |
| system_key | the media keys on the keyboard: volume, mute, play/pause, next, previous |
| scroll | scroll wheel over the target, or the middle of the screen |
| select_text | drag from the start of the first line to the end of the last |
| done, unclear | stop |

Risky steps (risky ≥ 0.65) aren't done. The agent asks you to say yes, and Jev decides whether
your reply confirms it (within 20 s).

## 5. Thresholds

finished 0.6 · has_command 0.5 · split 0.5 · continues_last 0.6 · confirms 0.7 · risky 0.65 ·
last_step 0.7 · target choice 0.45 · Jev's box below 0.3 sure: only a likely named thing it
touches, or a button-sized box · command_done 0.6 · steps_needed 0.6 · "done" before any step
0.8 · action below 0.15 = "not sure" · at most 6 actions per command.

## 6. How it's tested offline

1. `tests/screens.py` builds Mac-like screens as HTML: menu bar, windows, sidebars, toolbars
   with icon-only buttons, dialogs, forms, Calculator, Finder, a browser, Notes, TextEdit,
   Mail, System Settings, Spotlight.
2. `tests/render.py` renders them with WebKit at the display's scale (2880×1800 on a Retina
   display, as for the results below) and saves each
   element's frame. Elements marked as buttons, fields, tabs and so on also become fake
   Accessibility elements.
3. `tests/scenarios.py`: 202 cases in 13 groups (apps, browser, text, Finder, dialogs,
   menus, Calculator, system, windows, speech, icons, forms, safety) on 33 screens, and 49
   held-out cases (`--held-out`) written after tuning, to check the tuning carries over. Each
   case has a screen, the app in front, the focus, what was said, and the expected actions in
   order. Screens change when an action would change them (open Notes, then the Notes
   screen); typed words, a page's address and search results are drawn onto the screen.
4. `tests/run.py` runs every case through the real agent and real Jev. Clicks, keys and so on
   are recorded instead of done. A case passes only if every action matches and none is extra:
   the click lands inside the right element, the keys and typed text are right, the selection
   covers the right lines, and risky actions wait for yes. Each case logs annotated
   screenshots to `tests/out/` so failures can be looked at.
5. Tune wording, actions and thresholds until at least 90% pass; then run the real-app checks
   (read-only) and a live run with logging.

## Results (16 Dec 2026)

- Main suite, five runs of the final code: 202, 202, 201, 202 and 201 of 202 (1008 of 1010).
  The two misses: "click the tags button" clicked Finder's "Tags" heading instead of the
  "Edit Tags" button, and "allow it" pressed Return on an alert with no default button.
- Held-out set, first run before any tuning on it: 44 of 49 (90%). After fixing what those
  failures showed (number words like "a hundred", one-step web search, three cases that
  expected an action the screen showed was already done, and the fake screens drawing typed
  text and saved documents): 49 of 49 in each of the last eight runs. It is no longer held
  out, so 90% is the honest number for commands the agent wasn't tuned on.
- Speed: Jev answers in about 0.4 s (median 397 ms, 90th percentile 502 ms, one case at a
  time). A one-step command is one request: the "is there a command?" questions and the first
  step's questions go out together.
- Read-only check on real apps: menus of Finder, Notes and System Settings read in 0.1–0.4 s
  with their shortcuts. It found and fixed a loop: an app with no window open listed itself
  and its menu bar over and over (about 100 duplicate targets).
- Not tested offline: real screenshots, real timing of clicks and typing, Chrome's
  accessibility tree, and speech.

## 7. Known limits

- Drag and drop between windows, games, canvas apps (Figma, maps), and apps without
  Accessibility labels rely on Jev's box alone.
- Chrome hides web-page elements from Accessibility unless asked; the agent asks
  (`AXManualAccessibility`), but this is untested on a real Mac. On-screen text and boxes cover
  pages either way.
- Whisper base can mishear rare words; app names are given to it as hints.
- Keyboard shortcuts are sent as U.S. key positions, so they need the ABC or U.S. layout. On
  AZERTY, ⌘A would arrive as ⌘Q. Typed text is not affected (it is sent as characters).
