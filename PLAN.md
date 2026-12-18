# Plan: a voice agent that handles 90% of everyday Mac commands

> This plan and its results are for the previous version (commit 19b1858), before the agent
> went mouse first. For how it works now, see [How it works](docs/how-it-works.md); the
> thresholds are at the top of `agent.py`, each with a comment.

Goal: at least 90% of the scenarios in `tests/scenarios.py` do exactly the right thing, with
a decision model (Jev, or an open model behind the same API) making every decision, nothing
hidden in the background, and about one second from the end of speech to the action.

## 1. What happens to one sentence

| Time | What happens |
|---|---|
| speech starts | Screenshot, on-screen text (macOS Vision), the front app's Accessibility elements and what the app says of itself (window title, selection, open dialog) are read while you're still talking. The menu list is refreshed if it's more than 15 s old. |
| 0.5 s of quiet | Whisper transcribes everything so far (English, about 0.13 s). The full-stop Whisper adds at every pause is removed, so a cut-off sentence doesn't look finished. |
| | One request asks every question at once (section 3), without the screenshot: the names of what is on screen go in as text. |
| | Not a command, not finished yet, or waiting for "yes": nothing happens and listening continues. |
| finished | The speech is split into commands where the model says a new one starts. If the next step must find something on screen (click, drag, select text, move the mouse), the model isn't sure what the step is, or the answers don't make a step that can be done, a second request sends the screenshot with the "where" questions only. Each command runs: act, look again, ask again (told what changed after the last step), until the model says it's done or the predicted number of actions is reached. When it is sure the step it's taking finishes the command (`last_step`), it stops without looking again. |
| 1.2 s of quiet | End of speech: act on what was said even if Jev isn't sure it's finished. |
| up to 6 s after an action | A fragment ("paragraph") that completes or corrects the last command is joined to it, and the joined command runs again. |

## 2. What the agent sees

- **Screenshot**: the main display, sent at 768 px (JPEG, about 20 KB; a display wider than
  about 2.7:1 gets a longer side, so the short side stays at 288 px, above Jev's 280). It goes
  in a second request when the step must find something on screen, or when the answers
  without it are unsure or don't make a step that can be done. A small target gets a sharper
  crop around it at up to 1024 px. A local model (section 7) never gets either.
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
  is blue text (a link next to a heading of the same name). A tab says where it is in its
  row and whether it is the one in front, `Inbox (tab 2 of 3, in front)`, so "close the second
  tab" can tell that tab from the one a shortcut would close. At most 253. Requests without
  the screenshot carry the first 150 names as `things_on_screen`.
- **What the app says of itself** (Accessibility, about 35 ms): the window title; the selected
  text, or the selected files or rows; and an open dialog or sheet with its buttons and which
  one Return and Escape press. "Copy that", "delete it" and "don't save" are decided from it.
- **The agent's own pointer**: a big gold arrow (`overlay.py`) at the spot its last click,
  move or drag went to. Screenshots leave it out (`NSWindowSharingNone`), so it never covers
  text the agent reads or a tooltip. The model is told where its tip is and what is under it,
  so "click here", "scroll here" or "drag it there" right after "move the mouse to Save" use
  that spot: after a click, move or drag, each request also asks whether the user means it. `SKYDIVE_POINTER=off` hides the arrow; the real pointer is then the agent's.
- **Menus** of the front app, read through Accessibility and cached for each app. Left out,
  whatever the Mac's language: the Apple menu (Recent Items, Restart, Shut Down…), Services,
  lists of recent files and folders (Open Recent, Recent Folders: known by AppKit's own name
  for them in each language, or by the Clear Menu item they end with), the window list at the
  end of Window (found by its ⌘M), and every page and folder in a browser's History and
  Bookmarks. Those two are found by their shortcuts (⌘Y, ⌘[, ⌘D...), not their names; only
  their commands with a shortcut are kept, plus a few without one that are known in English
  (Clear History…, Edit Bookmarks...), and never a submenu. Chrome's Profiles menu is left out
  by its English name only. `tests/check_menus.py` checks this on menus like Chrome's,
  Safari 26's (in English and German), Firefox's, TextEdit's (German) and Finder's.
- **State**: what was said, steps already done, the last 5 commands, the app in front, what
  has keyboard focus, what changed after the last step (a new window title or selection,
  things that appeared or went), and a pending risky action if one is waiting for "yes".

## 3. Questions (fan-out, answered in parallel)

The request without the screenshot asks everything except the questions marked "look". The
request with it asks the "look" questions, the "again" ones, and the details of each action the
first request gave at least 0.15 (which key, menu command, app or words: seeing the screen can
change them). The other answers are kept from the first request.

| Name | Type | Asked | What it decides |
|---|---|---|---|
| action | choice | again | one of the actions in section 4 |
| steps_needed / command_done | choice / noul | again | how many actions it takes (first step) / whether it's done (later steps) |
| last_step | noul | again | the action about to be taken finishes the command: no extra request after it |
| target | choice | look | which target to click, double-click, right-click, type into or move the mouse to; or the spot under the agent's pointer ("click here", "scroll here") |
| target_box | box | look | where it is, when it isn't in the target list (icons); refined with a zoomed look when small |
| target_visible | noul | look | the thing is on screen at all |
| drop_target | choice | look | what to drop it on, when the step drags something; or the spot under the agent's pointer ("drag it there") |
| select_from, select_to | choice | look | first and last text line to select |
| scroll_part | noul | first only | the user named a part of the screen to scroll in (a sidebar, a list) |
| at_pointer | noul | first only | after a click, move or drag: the user means the spot under the agent's pointer ("scroll down here", "drag it there") |
| text | choice | detail | the exact words to type, search for or visit: phrases of what was said, plus sums written for Calculator |
| app | choice | detail | installed and running apps, plus Finder |
| folder | choice | detail | Desktop, Documents, Downloads, Home, Applications, Pictures, Music, Movies, iCloud Drive, Trash |
| shortcut | choice | detail | 62 named keyboard commands; each shows the front app's menu command for the same keys ("in Finder: File > New Folder") |
| menu_0, menu_1… | choice | detail | menu commands of the front app (`View > Show Sidebar`), 254 per question |
| system_key | choice | detail | volume up/down, mute, play/pause, next, previous |
| times | choice | again | how often to press a key or move the mouse a short way (1–10; "twice", "a lot") |
| scroll_direction, scroll_amount | choice / score | again | which way to scroll or move the mouse a short way, and how far to scroll |
| risky | noul | again | it would send, post, delete, buy, pay or submit |
| listening only: finished, has_command, split_N, continues_last, confirms | noul | first only | see section 1 |

## 4. Actions

| Action | How it's done (all in front of you) |
|---|---|
| open_app | `open -a`, waits until the app is in front |
| open_folder | `open ~/Downloads` etc.: a Finder window comes to the front |
| go_to_website | `open -a <browser in front> URL`, or the default browser |
| web_search | the same with a Google search for the chosen words |
| click, double_click, right_click | the real pointer moves and clicks the centre of the chosen element or text, Jev's box, or the spot under the agent's pointer; the gold arrow follows and ripples at each click |
| move_mouse | the pointer moves onto the chosen thing without clicking ("move the mouse to Save") |
| nudge_mouse | the pointer moves a short way up, down, left or right: 4% of the screen, `times` over |
| drag | the pointer presses on the thing, moves slowly onto the drop target (or the spot under the agent's pointer) and lets go |
| type_text | typed into whatever has focus |
| calculate | opens Calculator if it isn't in front and types the whole sum and = |
| shortcut | key presses, repeated `times` |
| menu_command | the item's own keyboard shortcut if it has one, else the menu item is pressed through Accessibility |
| system_key | the media keys on the keyboard: volume, mute, play/pause, next, previous |
| scroll | scroll wheel over the target, the spot under the agent's pointer ("scroll here"), or the middle of the screen |
| select_text | drag from the start of the first line to the end of the last |
| done, unclear | stop |

Risky steps (risky ≥ 0.65) aren't done. The agent asks you to say yes, and Jev decides whether
your reply confirms it (within 20 s).

## 5. Thresholds

finished 0.6 · has_command 0.5 · split 0.5 · continues_last 0.6 · confirms 0.7 · risky 0.65 ·
last_step 0.7 · target choice 0.45 · the pointer's spot as target or drop target 0.3 · at_pointer 0.5 · Jev's box below
0.3 sure: only a likely named thing it touches, or a button-sized box · command_done 0.6 ·
steps_needed 0.6 · "done" before any step 0.8 · action below 0.15 = "not sure" · an action's
details asked again with the screenshot from 0.15 · at most 6 actions per command.

## 6. How it's tested offline

1. `tests/screens.py` builds Mac-like screens as HTML: menu bar, windows, sidebars, toolbars
   with icon-only buttons, dialogs, forms, Calculator, Finder, a browser, Notes, TextEdit,
   Mail, System Settings, Spotlight.
2. `tests/render.py` renders them with WebKit at the display's scale (2880×1800 on a Retina
   display, as for the results below) and saves each
   element's frame. Elements marked as buttons, fields, tabs and so on also become fake
   Accessibility elements.
3. `tests/scenarios.py`: 209 cases in 14 groups (apps, browser, text, Finder, dialogs,
   menus, Calculator, system, windows, speech, icons, forms, safety, mouse) on 33 screens, and 49
   held-out cases (`--held-out`) written after tuning, to check the tuning carries over. Each
   case has a screen, the app in front, the focus, what was said, and the expected actions in
   order. Screens change when an action would change them (open Notes, then the Notes
   screen); typed words, a page's address and search results are drawn onto the screen. The
   fake Mac also answers what the app says of itself: the window title, the selection (drawn
   or made by an earlier step) and the open dialog with its default and cancel buttons.
4. `tests/run.py` runs every case through the real agent and real Jev. Clicks, keys and so on
   are recorded instead of done. A case passes only if every action matches and none is extra:
   the click lands inside the right element, the keys and typed text are right, the selection
   covers the right lines, and risky actions wait for yes. Each case logs annotated
   screenshots to `tests/out/` so failures can be looked at.
5. Tune wording, actions and thresholds until at least 90% pass; then run the real-app checks
   (read-only) and a live run with logging.

## Results (16 Dec 2026)

### Text-first version (branch `fix/fast-requests`)

- Main suite: 206 of 207. The miss is the earlier one: "click the tags button" clicked
  Finder's "Tags" heading instead of the "Edit Tags" button.
- With the two cases from the live run added and the wording change below (209 cases): 206
  of 209. Besides "tags", two cases that usually pass missed once: "type buy eggs and bread"
  clicked into the note first (the list on screen already has Eggs and Bread, and Jev leaned
  0.45 to "nothing to do"), and "open the photo browser" clicked a second button after the
  right one. Five more runs of each: 4 of 5 and 4 of 5 with the earlier wording, 5 of 5 and
  4 of 5 with the new, so the change didn't cause them.
- Held-out set: 48 of 49. The miss: "highlight the first paragraph" selected it and then also
  opened Format > Font > Show Colors.
- Speed, the same 52 cases run one at a time, in the order old, new, new, old:

  | | Earlier version | Text-first |
  |---|---|---|
  | Time to the first action, median | 3235 ms | 1543 ms |
  | Time to the first action, 90th percentile | 5380 ms | 3554 ms |
  | Whole command, median | 4.34 s | 2.03 s |
  | Whole command, 90th percentile | 7.85 s | 4.18 s |
  | One request, median | 3131 ms | 898 ms |
  | Requests with a screenshot | 148 of 148 | 59 of 204 (29%) |
  | Passed | 103 of 104 | 104 of 104 |

  The text-first version reached the first action sooner in 46 of 51 commands (median 0.51
  of the time). Its requests without a screenshot took a median of 741 ms (16 questions),
  with one 1374 ms (13 questions); the earlier version's, always with a screenshot and 21
  questions, 3131 ms.
- Why the earlier version got slow: every pause in speech sent a 1024 px screenshot with up
  to 21 questions, and another program on the Mac was uploading about 1 MB/s on the same
  link, so a request took 2 to 9 s instead of 0.2 to 0.5 s.
- From a live run: "Open Firefox. Close the tab" closed two tabs, because the first command
  reused the answers about the whole sentence; each command of a split is now asked on its
  own. "Can you close the tab" right after was joined onto the last command; `continues_last`
  now says a request said again is a new one, and the `done` option says it asks for it
  again. Cases `sp-open-close` and `sp-again` cover both: 3 of 3 each, with no screenshot.

### Earlier version (every request with a 1024 px screenshot)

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
- Whisper base can mishear rare words; app names and words for things on screen (tabs,
  windows, folders...) are given to it as hints, after "close the tab" was heard as "close
  the step".
- Keyboard shortcuts are sent as U.S. key positions, so they need the ABC or U.S. layout. On
  AZERTY, ⌘A would arrive as ⌘Q. Typed text is not affected (it is sent as characters).
- A local model (`--local`) gets no screenshot and no box questions: it picks what to click by
  name from `things_on_screen`, so icon-only buttons without an Accessibility name can't be
  clicked, and nothing checks a step's effect by looking. The tests were tuned with Jev, and
  the local mode has only been run against a stand-in server. `--local` takes
  `DECISIONS_URL` and `DECISIONS_MODEL` too (or their old names, `JEV_URL` and `JEV_MODEL`),
  but refuses a URL that isn't on this Mac (localhost, 127.x or ::1), so nothing leaves it.
  Since 2026-12-18 the default is llama.cpp's `llama-server` (b13377 or newer; the docs give
  b13467, as Homebrew's b13368 is too old for d1-2B's regenerated files) at
  `http://127.0.0.1:8080/v1/systemone`, running Liquid AI's d1-2B (Q8_0, 1.85 GB, LFM Open
  License 1.0). It takes 255 options per choice question, and the agent's lists are capped to
  fit (253 targets plus pointer and none, 254 menu commands plus none, 254 apps plus none).
  The earlier default, Ollaya's `winnow:e4b`, takes 2 to 64 options (`credence:e4b` up to 64),
  and every request in the real-Mac logs had a longer question (`app` lists every app, 93 on
  the test Mac; a `menu_` question has a median of 157 options, that is 156 commands and
  none), so it would have turned nearly every request down with Ollaya's TOO_MANY_OPTIONS.
  Every request the 342 public scenarios make, captured offline, has the shapes llama-server
  checks (choice criteria an object of at most 255, score criteria a list of 2 to 10 levels,
  the state an object). llama-server reads d1-2B's questions in sets of up to 16 after the
  state, each set within `-ub` tokens, re-reading the state for each set, one set after
  another. Offline sizes on those scenarios: 24 questions per request (median; 32 at most),
  a state of 1,539 characters (median; 3,623 at most), state plus all questions 31,228
  (median; 42,107 at most), state plus the first 16 questions 21,521 (median; 31,815 at
  most). So the docs give the card's `-c 8192 -b 8192 -ub 8192`, and 16384 if a request is
  turned down; llama-server's 400 gets a hint saying so (`decide.LOCAL_ERRORS`). Not timed
  on a Mac: local-jev-bench gives d1-2B 0.3 s (median) for five-question requests on an M3
  Max, and Open Skydive's are several times longer. A request turned down still stops the
  agent (`DecisionError`, then `SystemExit`). Alternatives in the docs: Jev-Style 2B v4
  (Apache-2.0, `jev-style serve`), H2O Lightning 4B (same llama-server; Metal not shown) and
  d1 3B in Ollaya (`d1:3b`, re-reads the state per question).
