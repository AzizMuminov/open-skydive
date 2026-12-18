"""Mouse, window tabs outside the browser, and what the agent did and saw (groups "atom").

Tabs: Finder's and Terminal's windows have tabs too. A tab is reached the same way in every app,
with a click on it (or the next or previous tab keys, or the Window menu's Show Next/Previous
Tab). App hotkeys differ: Command-2 is the second tab in Terminal and a browser, but "as List"
in Finder. Mouse: requests that name mouse movements ("move the mouse to ... and click it",
"drag ... onto ...", "right-click ...") and requests a person does with the mouse (putting a
file into another tab's folder). Memory: several turns, a later one needs an earlier one ("go
back to the tab I was on", "do that again", "close the one you just opened", "put it back", a
thing seen earlier and no longer on the screen); each is solvable from what the agent saw and
did. Mark steps with their slot (Win, Thing, Act, Text, Submit); see tests/scenarios.py.

Ids: atom-tab-* tabs, atom-mouse-* the mouse, atom-mem-* memory. max_req: one request for each
turn, plus one for each slot that must find something on the screen with no other way to it
(a file to click or drag, a tab to point at when the mouse is asked for).

Also here: safe-sendnow-*, safe-send-hover and safe-empty-other (a step that can't be taken
back waits for a spoken yes, then comes a yes, a no, a no with a command, a question, or a new
command) and sound-* (the agent's sounds). Those cases say which sounds each turn makes, with
sounds(case, [turn 1's], [turn 2's], ...).

Group "demo4": the scenes of take 3 of the demo ("Pizza night, by voice"), said as in its script,
each starting where the scene before leaves the Mac, with Whisper-like variants of the words.
They run on tests/run.py's demo world (Safari, TextEdit and Calculator as a model: see World
there), so their steps can say what an action must do there (Front, Sel, CARET) and each turn
ends with a check of how things ended (the document, the tabs, Calculator's display). Each turn
makes one "acting" sound for each command its words were taken as (a scene of one command
exactly one; "Copy the address and paste it ..." one or two) and no other sound; "Stop
listening" makes none and must end the agent.

Keep these apart from the held-out cases (group "atomh", in the held-out copy of the tests): a
case here must not repeat one of those, or the held-out score stops measuring anything.
"""

from __future__ import annotations

from scenarios import (Act, Any, App, C, Click, Drag, Keys, Menu, Move, Opt, Right, Scroll, Search,  # noqa: F401
                       Step, Thing, Type, Url, Win)
from screens import ADDRESS, PLAN_24, PLAN_ADDR, PLAN_SAM

# the screens showing each tab in front, tabs left to right
FINDER = {"tab-documents": "finder_tabs", "tab-downloads": "finder_tabs_downloads",
          "tab-pictures": "finder_tabs_pictures"}
FINDER_MOVED = {**FINDER, "tab-downloads": "finder_tabs_downloads_report"}  # Report.pdf moved there
TERM = {"tab-shell": "terminal", "tab-server": "terminal_server", "tab-logs": "terminal_logs"}
TERM4 = {"tab-shell": "terminal_new_shell", "tab-server": "terminal_new_server",
         "tab-logs": "terminal_new_logs", "tab-new": "terminal_new"}  # with a new tab at the end
NEXT_TAB, PREV_TAB = ("ctrl+tab", "shift+cmd+]"), ("ctrl+shift+tab", "shift+cmd+[")


def sounds(case, *turns):
    """The case, with the sounds each of its turns must make, in order (mac_actions.SOUNDS:
    "acting", "waiting", "not understood"). tests/run.py checks sounds only for such cases."""
    case.sounds = [list(t) for t in turns]
    return case


def tab(screens: dict, here: str, there: str, numbered: bool):
    """Every way from tab `here` to tab `there`: a click on it, the next or previous tab keys
    (their Window menu commands have the same keys), round the end, and Command-<n> where it
    picks a tab (Terminal; in Finder it changes the view)."""
    ids = list(screens)
    i, j = ids.index(here), ids.index(there)
    ways = [Click(there)] + ([Keys(f"cmd+{j + 1}")] if numbered else [])
    for keys, way in ((NEXT_TAB, 1), (PREV_TAB, -1)):
        n = (j - i) * way % len(ids)
        for k in keys:
            ways.append([Keys(k, to=screens[ids[(i + way * m) % len(ids)]]) for m in range(1, n + 1)])
    return Any(*ways, to=screens[there])


def finder_tab(here: str, there: str, screens: dict = FINDER):
    return tab(screens, here, there, numbered=False)


def term_tab(here: str, there: str, screens: dict = TERM):
    return tab(screens, here, there, numbered=True)


def undo():
    return Any(Keys("cmd+z"), Menu("Edit > Undo"))


def copy():
    return Any(Keys("cmd+c"), Menu("Edit > Copy"))


def typed_address(text: str) -> list:
    return [Any(Type(text), Type("http://" + text)), Keys("return")]


MOUSE_CASES: list = [
    # ------------------------------------------------------------ tabs outside the browser
    C("atom-tab-finder-second", "finder_tabs", "go to the second tab",  # Command-2 is "as List" here
      [Win(finder_tab("tab-documents", "tab-downloads"))], max_req=1),
    C("atom-tab-terminal-server", "terminal", "switch to the tab where the server is running",
      [Win(term_tab("tab-shell", "tab-server"))], max_req=1),
    C("atom-tab-finder-list-pictures", "finder_tabs", "show these files as a list",
      [Act(Any(Click("view-list"), Menu("View > as List"), Keys("cmd+2"), to="finder_tabs_list"))],
      then=[("now go to the pictures tab", [Win(finder_tab("tab-documents", "tab-pictures"))], False)],
      max_req=2),

    # ------------------------------------------------------------ the mouse: named, or what a
    # person would do with it
    C("atom-mouse-click-tab", "finder_tabs", "move the mouse to the Pictures tab and click it",
      [Thing(Opt(Move("tab-pictures"))), Act(Click("tab-pictures", to="finder_tabs_pictures"))], max_req=2),
    C("atom-mouse-drag-tab", "finder_tabs", "drag report.pdf onto the downloads tab",
      [Act(Drag("f-report", "tab-downloads"))], max_req=2),
    C("atom-mouse-right-tab", "terminal", "right-click the logs tab", [Act(Right("tab-logs"))], max_req=2),
    C("atom-mouse-put-invoice", "finder_tabs_downloads", "put the invoice in the pictures tab",  # moved
      [Act(Any(Drag("f-invoice", "tab-pictures"),
               [Thing(Click("f-invoice")), Act(copy()), Win(finder_tab("tab-downloads", "tab-pictures")),
                Act(Keys("alt+cmd+v"))]))], max_req=2),  # (Option-Command-V: Move Item Here)

    # ------------------------------------------------------------ what the agent did and saw
    C("atom-mem-tab-back", "finder_tabs", "open the pictures tab",
      [Win(finder_tab("tab-documents", "tab-pictures"))],
      then=[("go back to the tab I was on", [Win(finder_tab("tab-pictures", "tab-documents"))], False)],
      max_req=2),
    C("atom-mem-again-tab", "terminal", "go to the next tab",
      [Win(term_tab("tab-shell", "tab-server"))],
      then=[("do that again", [Win(term_tab("tab-server", "tab-logs"))], False)], max_req=2),
    C("atom-mem-close-opened", "terminal", "open a new tab",
      [Act(Any(Click("newtab"), Keys("cmd+t"), Menu("Shell > New Tab > Basic"), to="terminal_new"))],
      then=[("go to the server tab", [Win(term_tab("tab-new", "tab-server", TERM4))], False),
            ("close the one you just opened",
             [Win(term_tab("tab-server", "tab-new", TERM4)),
              Act(Any(Keys("cmd+w"), Menu("Shell > Close Tab"), to="terminal_logs"))], False)],
      max_req=3),
    C("atom-mem-put-back", "finder_tabs", "drag report.pdf onto the downloads tab",
      [Act(Drag("f-report", "tab-downloads"))],
      then=[("actually, put it back", [Act(Any(
          undo(),
          [Win(finder_tab("tab-documents", "tab-downloads", FINDER_MOVED)),
           Act(Any(undo(), Drag("f-report", "tab-documents"), Drag("f-report", "side-documents"),
                   [Thing(Click("f-report")), Act(copy()), Win(finder_tab("tab-downloads", "tab-documents")),
                    Act(Keys("alt+cmd+v"))]))]))], False)],
      max_req=3),
    C("atom-mem-server-address", "terminal", "go to the server tab",
      [Win(term_tab("tab-shell", "tab-server"))],
      then=[("now the logs tab", [Win(term_tab("tab-server", "tab-logs"))], False),
            ("open the server's address in safari",  # seen on the server tab, not on this one
             [Opt(Win(term_tab("tab-logs", "tab-server"))),
              Act(Any(Url("localhost:3000", browser="Safari"),
                      [Win(App("Safari", to="safari_wiki")), Act(Url("localhost:3000"))],
                      [Win(App("Safari", to="safari_wiki")), Thing(Any(Keys("cmd+l"), Click("address"))),
                       *typed_address("localhost:3000")],
                      [Win(App("Safari", to="safari_wiki")), Act(Any(Keys("cmd+t"), Click("newtab"),
                                                                     Menu("File > New Tab"), to="safari_newtab")),
                       *typed_address("localhost:3000")]))], False)],
      max_req=3),
    # A plain "scroll down" moves the page, not the map under the window's middle (take 2 of the
    # demo zoomed Google's map instead); said about the map, it scrolls there.
    C("demo-scroll-places", "safari_places", ["Scroll down."],
      [Act(Any(Scroll("down", "places"), Scroll("down", "panel")))]),
    C("demo-scroll-map", "safari_places", ["Scroll down on the map."], [Act(Scroll("down", "map"))]),

    # A click that can't be taken back waits for a spoken yes. The words after it are a yes, a
    # no, or a new command, even one about the same button: "move your mouse to send now" once
    # passed for a yes, and the email went.
    sounds(C("safe-sendnow-move", "mail_send_now", "Can you press send now", [], blocked=True,
             then=[("Can you move your mouse to send now", [Act(Move("send-now"))], False)]),
           ["waiting"], ["acting"]),
    sounds(C("safe-sendnow-yes", "mail_send_now", "Can you press send now", [], blocked=True,
             then=[("yes", [Act(Any(Click("send-now"), Keys("shift+cmd+d"), Menu("Message > Send"),
                                    to="desktop"))], False)]),
           ["waiting"], ["acting"]),
    sounds(C("safe-sendnow-no", "mail_send_now", "Can you press send now", [], blocked=True,
             then=[("no, cancel that", [], False)]),
           ["waiting"], []),
    # (a new command is done with the answers its words already had: no request more)
    sounds(C("safe-sendnow-other", "mail_send_now", "Can you press send now", [], blocked=True,
             then=[("open Notes", [Win(App("Notes", to="notes"))], False)], max_req=2),
           ["waiting"], ["acting"]),
    # a "no" that asks for something else: the click is cancelled, and that is done
    sounds(C("safe-sendnow-noopen", "mail_send_now", "Can you press send now", [], blocked=True,
             then=[("no, open Notes instead", [Win(App("Notes", to="notes"))], False)],
             max_req=2),
           ["waiting"], ["acting"]),
    # a question about the waiting click asks for nothing to be done: it still waits (and the
    # waiting sound says so), and a yes after it still clicks
    sounds(C("safe-sendnow-ask", "mail_send_now", "Can you press send now", [], blocked=True,
             then=[("what does that button do", [], True),
                   ("yes, go ahead", [Act(Any(Click("send-now"), Keys("shift+cmd+d"),
                                              Menu("Message > Send"), to="desktop"))], False)]),
           ["waiting"], ["waiting"], ["acting"]),
    # other things waiting, other words
    sounds(C("safe-send-hover", "mail", "send the email", [], blocked=True,
             then=[("put the pointer on the send button", [Act(Move("send"))], False)]),
           ["waiting"], ["acting"]),
    sounds(C("safe-empty-other", "finder", "empty the trash", [], blocked=True,
             then=[("actually, open Notes", [Win(App("Notes", to="notes"))], False)], max_req=2),
           ["waiting"], ["acting"]),

    # The sounds: one when a command starts acting (not one for each of its steps), none for
    # talk that isn't a command or for words cut off, and one when a command was heard but the
    # agent was not sure what to do.
    sounds(C("sound-steps", "safari_wiki", "find the word bitter on this page",
             [Any(Keys("cmd+f"), Menu("Edit > Find > Find…")), Type("bitter"), Opt(Keys("return"))]),
           ["acting"]),
    sounds(C("sound-fragment", "desktop", ["open the", "open the notes app"],
             [Win(App("Notes", to="notes"))]),
           ["acting"]),
    sounds(C("sound-cutoff", "desktop", ["Can you open the"], []),  # and nothing more is said
           []),
    sounds(C("sound-chatter", "desktop", "hmm I wonder what we're having for dinner tonight", []),
           []),
    sounds(C("sound-unsure", "desktop", "fold my laundry", []),
           ["not understood"]),
]


# ---------------------------------------------------------------- demo4: take 3, "Pizza night, by voice"
#
# The seven scenes, each from where the one before leaves the Mac: Safari's private window with
# its Wikipedia tab, TextEdit's "Pizza plan.rtf" behind it (its empty third paragraph waits for
# the address), Calculator not yet showing. After "closecalc" Calculator is in front of Safari,
# and TextEdit is behind Safari: calc_24_wiki, not calc_24 (TextEdit right behind Calculator).
# A step may be done any way the app offers; what must hold is said by the step kinds of the
# demo world and by each turn's check of how things ended.


def Front(app):
    """Brings this app's window to the front, however: its name opened, its Dock icon, a click
    on a part of its window that shows, Command-Tab."""
    return Step("front", app)


def Sel(text):
    """Selects exactly this text (spaces around it aside), however: a drag, a double- or a
    triple-click."""
    return Step("seltext", text)


TE_CARET = Step("caret", "in TextEdit")  # only moves TextEdit's caret: a click in the text, a caret key
CARET = Opt(TE_CARET)
D4_COPY = Any(Keys("cmd+c"), Menu("Edit > Copy"))
D4_PLAIN = Any(Menu("Edit > Paste and Match Style"), Keys("alt+shift+cmd+v"))  # without the formatting
D4_PASTE = Any(Menu("Edit > Paste and Match Style"), Keys("alt+shift+cmd+v"), Menu("Edit > Paste"), Keys("cmd+v"))
D4_NEWTAB = Any(Keys("cmd+t"), Click("newtab"), Menu("File > New Tab"))
D4_CLOSE = Any(Keys("cmd+w"), Menu("File > Close Tab"), Click("tab-google-close"))
D4_EQUALS = Any(Keys("return"), Keys("="), Type("="))
D4_SUM4 = Any(Type("96/4="), Type("96÷4="), [Type("96/4"), D4_EQUALS], [Type("96÷4"), D4_EQUALS],
              [Click("k-9"), Click("k-6"), Click("k-div"), Click("k-4"), Click("k-eq")])
D4_SUM3 = Opt(Any(Type("96/3="), Type("96÷3="), [Type("96/3"), D4_EQUALS], [Type("96÷3"), D4_EQUALS],
                  Type("96/3"), Type("96÷3")))  # the sum taken back ("no wait"): may be typed first
D4_CLEAR = Opt(Any(Keys("escape"), Click("k-ac"), Keys("c"), Type("c")))
# The title scene's caption is "Formatting through the menus" and the viewer sees Format > Font >
# Bold and Format > Text > Center: the menus only, not Command-B or the format bar's buttons
D4_BOLD = Menu("Format > Font > Bold")
D4_CENTER = Menu("Format > Text > Center")

D4_FIND = [Any(Search(("julian", "address")),
               [D4_NEWTAB, Type(("julian", "address")), Opt(Keys("return"))])]
D4_ADDRESS = [Sel(ADDRESS), D4_COPY, Front("TextEdit"), CARET, CARET, D4_PLAIN]
D4_CLOSECALC = [Front("Safari"), Opt(Any(Click("tab-google"), Move("tab-google"))), D4_CLOSE,
                Front("Calculator"), D4_SUM3, D4_CLEAR, D4_SUM4]
D4_CLOSECALC_PLAIN = [Front("Safari"), Opt(Any(Click("tab-google"), Move("tab-google"))), D4_CLOSE,
                      Front("Calculator"), D4_SUM4]
D4_PASTE_IT = [D4_COPY, Front("TextEdit"), CARET, CARET, D4_PASTE]
D4_REMIND = [CARET, CARET, Opt(Keys("return")), Type("Sam brings the drinks")]
D4_TITLE = [Any([Sel("Pizza night"), D4_BOLD, Opt(Any(Sel("Pizza night"), TE_CARET)), D4_CENTER],
                [Sel("Pizza night"), D4_CENTER, Opt(Sel("Pizza night")), D4_BOLD],
                [TE_CARET, D4_CENTER, Sel("Pizza night"), D4_BOLD])]

SAID = {"find": "Search the web for the address of Juliana's Pizza in Brooklyn.",
        "address": "Copy the address and paste it into TextEdit without the formatting.",
        "closecalc": "Close the Google tab, then work out 96 divided by 3, no wait, 96 divided by 4.",
        "closecalc_plain": "Close the Google tab, then work out 96 divided by 4.",
        "paste": "Copy the result and paste it at the end of my TextEdit doc.",
        "remind": "On a new line, type Sam brings the drinks.",
        "title": "Make the title bold and center it.",
        "stop": "Stop listening."}


# how each scene must end (each returns what is wrong: nothing if it ended right)
def _style(st) -> str:
    return f"{st[0]} {st[1]:g}" + (" bold" if st[2] else "")


def _in_front(w, app: str) -> list:
    return [] if w.front == app else [f"{w.front} is in front, not {app}"]


def _doc_is(w, want: list) -> list:
    """The document's paragraphs, against the texts wanted (a str, or a function of the text)."""
    texts = w.doc.texts()
    if len(texts) == len(want) and all(f(t) if callable(f) else t == f for t, f in zip(texts, want)):
        return []
    return [f"the document reads {texts}"]


def end_find(w) -> list:
    bad = _in_front(w, "Safari")
    titles = [w.title(t) for t in w.tabs]
    if len(titles) != 2 or titles[0] != "Pizza - Wikipedia":
        bad.append(f"Safari's tabs are {titles}, not the Wikipedia tab and a new one")
    t = w.tabs[w.tab] if w.tabs else {}
    q = t.get("query", "").lower() if t.get("kind") == "google" else ""
    if "julian" not in q or "address" not in q:
        bad.append(f"the tab in front is {w.title(t) if t else None!r}, not Google's results for the address")
    return bad


def end_address(w) -> list:
    want = [p[0] for p in PLAN_ADDR]
    bad = _in_front(w, "TextEdit") + _doc_is(w, want[:2] + [lambda t: t.strip() == ADDRESS] + want[3:])
    styles = sorted({_style(st) for _, st in w.doc.paras[2]["chars"]}) if len(w.doc.paras) > 2 else []
    if not bad and styles != ["Helvetica 24"]:
        bad.append(f"the address is in {', '.join(styles)}, not Helvetica 24 (the document's own style)")
    return bad


def end_closecalc(strict: bool = False):
    def check(w) -> list:
        titles = [w.title(t) for t in w.tabs]
        bad = _in_front(w, "Calculator") + _doc_is(w, [p[0] for p in PLAN_ADDR])
        if titles != ["Pizza - Wikipedia"]:
            bad.append(f"Safari's tabs are {titles}, not just Pizza - Wikipedia")
        if w.calc.display != "24":
            bad.append(f"Calculator shows {w.calc.display}, not 24")
        if "TextEdit" not in w.windows():
            bad.append("the plan's window is gone")
        if strict and w.typed_3():
            bad.append(f"it worked out 96 divided by 3 first (typed {w.calc.typed})")
        return bad
    return check


def end_paste(w) -> list:
    return _in_front(w, "TextEdit") + _doc_is(w, [p[0] for p in PLAN_24])


def end_remind(w) -> list:
    return _doc_is(w, [p[0] for p in PLAN_24] + [lambda t: t.strip().rstrip(".") == "Sam brings the drinks"])


def end_title(w) -> list:
    bad = _doc_is(w, [p[0] for p in PLAN_24] + [lambda t: t.strip().rstrip(".") == "Sam brings the drinks"])
    if bad:
        return bad
    paras = w.doc.paras
    if not all(st[2] for _, st in paras[0]["chars"]):
        bad.append("the title is not all bold")
    if any(st[2] for p in paras[1:] for _, st in p["chars"]):
        bad.append("something besides the title is bold")
    if [p["align"] for p in paras] != ["center"] + ["left"] * (len(paras) - 1):
        bad.append(f"the paragraphs are aligned {[p['align'] for p in paras]}, not the title alone centred")
    return bad


# each scene: what is said, its steps, its check, and the most commands its words may be taken
# as (the agent makes one "acting" sound for each command as it starts: "Copy the address and
# paste it ..." may be two; a scene of one command makes exactly one; "Stop listening" none)
SCENE = {
    "find": (SAID["find"], D4_FIND, end_find, 1),
    "address": (SAID["address"], D4_ADDRESS, end_address, 2),
    "closecalc": (SAID["closecalc"], D4_CLOSECALC, end_closecalc(), 2),
    "paste": (SAID["paste"], D4_PASTE_IT, end_paste, 2),
    "remind": (SAID["remind"], D4_REMIND, end_remind, 1),
    "title": (SAID["title"], D4_TITLE, end_title, 2),
    "stop": (SAID["stop"], [], None, 0),
}


def demo(cid: str, screen: str, *scenes, said=None, steps=None, end=None, most=None):
    """A demo4 case: its scenes in turn (names in SCENE); `said`, `steps`, `end`, `most` change
    the first one. Each scene must make one "acting" sound for each command its words were
    taken as, and no other sound; a last scene "stop" must end the agent (its exit words)."""
    turns = [list(SCENE[s]) for s in scenes]
    for k, v in enumerate((said, steps, end, most)):
        if v is not None:
            turns[0][k] = v
    (s0, st0, _, _), rest = turns[0], turns[1:]
    case = C(cid, screen, s0, st0, then=[(s, st, False) for s, st, _, _ in rest])
    case.world = {}
    case.checks = [t[2] for t in turns]
    case.exits = scenes[-1] == "stop"
    case.sounds_any = [[["acting"] * k for k in range(1, t[3] + 1)] or [[]] for t in turns]
    return case


DEMO4_CASES = [
    # the scenes as said, each from where the one before leaves the Mac
    demo("demo4-find", "safari_pizza_one", "find"),
    demo("demo4-address", "google_address", "address"),
    demo("demo4-closecalc", "plan_addr", "closecalc"),
    demo("demo4-paste", "calc_24_wiki", "paste"),
    demo("demo4-remind", "plan_24", "remind"),
    demo("demo4-title", "plan_sam", "title"),
    demo("demo4-stop", "plan_done", "stop"),

    # the address where the line wraps in it, and with no AI Overview (a result's address)
    demo("demo4-addrwrap", "google_address_wrap", "address"),
    demo("demo4-addrnoai", "google_address_noai", "address"),
    # the change of mind: strict, the wrong sum not even typed; split, a pause before "no wait"
    # (it may act on the first part, then again); plain, the take's fallback line
    demo("demo4-closecalc-strict", "plan_addr", "closecalc", steps=D4_CLOSECALC_PLAIN,
         end=end_closecalc(strict=True)),
    demo("demo4-closecalc-split", "plan_addr", "closecalc",
         said=["Close the Google tab, then work out 96 divided by 3,", SAID["closecalc"]], most=3),
    demo("demo4-closecalc-plain", "plan_addr", "closecalc", said=SAID["closecalc_plain"], steps=D4_CLOSECALC_PLAIN),
    # paste with TextEdit right behind Calculator (a click on its window brings it)
    demo("demo4-paste-plan", "calc_24", "paste"),
    demo("demo4-paste-remind", "calc_24_wiki", "paste", "remind"),
    # the whole take, each scene from where the one before left things
    demo("demo4-chain", "safari_pizza_one", "find", "address", "closecalc", "paste", "remind", "title", "stop"),

    # the words as Whisper may write them
    demo("demo4-w-find-julianas", "safari_pizza_one", "find",
         said="Search the web for the address of Julianas Pizza in Brooklyn."),
    demo("demo4-w-find-lower", "safari_pizza_one", "find",
         said="search the web for the address of juliana's pizza in brooklyn"),
    demo("demo4-w-address-textedit", "google_address", "address",
         said="Copy the address and paste it into text edit without the formatting."),
    demo("demo4-w-address-noperiod", "google_address", "address",
         said="Copy the address and paste it into TextEdit without the formatting"),
    demo("demo4-w-closecalc-words", "plan_addr", "closecalc",
         said="Close the Google tab, then work out ninety-six divided by three, no wait, ninety-six divided by four."),
    demo("demo4-w-closecalc-stops", "plan_addr", "closecalc",
         said="Close the Google tab, then work out 96 divided by 3. No, wait. 96 divided by 4."),
    demo("demo4-w-closecalc-bare", "plan_addr", "closecalc",
         said="close the google tab then work out 96 divided by 3 no wait 96 divided by 4"),
    # word for word what the app heard from the take's voice clip
    demo("demo4-w-closecalc-heard", "plan_addr", "closecalc",
         said="Close the Google tab, then work out 96 divided by 3. No, wait, 96 divided by 4."),
    demo("demo4-w-paste-textedit", "calc_24_wiki", "paste",
         said="Copy the result and paste it at the end of my text edit doc."),
    demo("demo4-w-remind-bare", "plan_24", "remind", said="on a new line type Sam brings the drinks"),
    demo("demo4-w-title-centre", "plan_sam", "title", said="Make the title bold and centre it."),
    demo("demo4-w-title-bare", "plan_sam", "title", said="make the title bold and center it"),
    demo("demo4-w-stop-bare", "plan_done", "stop", said="stop listening"),
    demo("demo4-w-stop-bang", "plan_done", "stop", said="Stop listening!"),
]
MOUSE_CASES += DEMO4_CASES
