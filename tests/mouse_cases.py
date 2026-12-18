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

Keep these apart from the held-out cases (group "atomh", in the held-out copy of the tests): a
case here must not repeat one of those, or the held-out score stops measuring anything.
"""

from __future__ import annotations

from scenarios import Act, Any, App, C, Click, Drag, Keys, Menu, Move, Opt, Right, Thing, Type, Url, Win  # noqa: F401

# the screens showing each tab in front, tabs left to right
FINDER = {"tab-documents": "finder_tabs", "tab-downloads": "finder_tabs_downloads",
          "tab-pictures": "finder_tabs_pictures"}
FINDER_MOVED = {**FINDER, "tab-downloads": "finder_tabs_downloads_report"}  # Report.pdf moved there
TERM = {"tab-shell": "terminal", "tab-server": "terminal_server", "tab-logs": "terminal_logs"}
TERM4 = {"tab-shell": "terminal_new_shell", "tab-server": "terminal_new_server",
         "tab-logs": "terminal_new_logs", "tab-new": "terminal_new"}  # with a new tab at the end
NEXT_TAB, PREV_TAB = ("ctrl+tab", "shift+cmd+]"), ("ctrl+shift+tab", "shift+cmd+[")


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
]
