"""Expansion and contraction cases (group "atom").

Expansion: a request about something not in front first gets there ("close the second tab":
Command-2, then Command-W). Contraction: one action does what was said as several ("open Safari
and go to apple.com": the site, in Safari), or a part said is already done (the app named is in
front). Controls: requests that must not be expanded or contracted. Mark steps with their slot
(Win, Thing, Act, Text, Submit); see tests/scenarios.py.

Ids: atom-exp-* expansion, atom-con-* contraction, atom-ctl-* controls. max_req: one request for
each pause (each item of a spoken list; a typed line is one), since the first request answers
the slots of everything said by then, plus one for each slot that must find something on the
screen (a click on an item or field with no shortcut, or selecting text).

Keep these apart from the held-out cases (group "atomh", and "hold" in tests/scenarios.py): a
case here must not repeat one of those, or the held-out score stops measuring anything.
"""

from __future__ import annotations

from scenarios import (BACK, CLOSE, CLOSE_TAB, COPY, DOWNLOADS, FIELD, NEW_NOTE, NEW_TAB, OPEN_SELECTED,  # noqa: F401
                       Act, Any, App, C, Click, Double, Drag, Folder, Keys, Menu, Move, Nudge, Opt, Right,
                       Scroll, Search, Select, Submit, Sys, Text, Thing, Type, Url, Win)

# The shared steps in scenarios.py (COPY, NEW_TAB, NEW_NOTE...) are single objects: a slot mark
# or Opt on one changes it in every case that uses it. The cases here make their own.

TABS = {"Safari": {1: "safari_wiki", 2: "safari_youtube", 3: "safari_inbox"},
        "Google Chrome": {1: "chrome_wiki", 2: "chrome_youtube"}}  # no Chrome screen for tab 3
TAB_IDS = {1: "tab-flavour", 2: "tab-youtube", 3: "tab-inbox"}
NEXT_TAB = {"Safari": ["ctrl+tab", "shift+cmd+]"],
            "Google Chrome": ["ctrl+tab", "shift+cmd+]", "alt+cmd+right"]}
PREV_TAB = {"Safari": ["ctrl+shift+tab", "shift+cmd+["],
            "Google Chrome": ["ctrl+shift+tab", "shift+cmd+[", "alt+cmd+left"]}
ADDRESS = FIELD.format("Address and Search")


def tab(here: int, there: int, browser: str = "Safari"):
    """Every way from tab `here` to tab `there` of the three: Command-<n> (Command-9 is the
    last one), a click on the tab, or the next or previous tab keys, which wrap around."""
    screens = TABS[browser]
    ways = [Keys(f"cmd+{there}"), Click(TAB_IDS[there])] + ([Keys("cmd+9")] if there == 3 else [])
    for keys, way in ((NEXT_TAB[browser], 1), (PREV_TAB[browser], -1)):
        n = (there - here) * way % 3
        for k in keys:
            ways.append([Keys(k, to=screens.get((here - 1 + way * i) % 3 + 1)) for i in range(1, n + 1)])
    return Any(*ways, to=screens[there])


def new_tab():  # Safari's new tab has the cursor in its address bar
    return Any(Keys("cmd+t"), Click("newtab"), Menu("File > New Tab"), to="safari_newtab")


def chrome_new_tab():  # no Chrome new-tab screen: a blank page, the cursor in its address bar
    ways = [Keys("cmd+t"), Click("newtab"), Menu("File > New Tab")]
    for way in ways:
        way.focus = ADDRESS
    return Any(*ways, to="chrome_blank")


def address_bar():
    return Any(Keys("cmd+l"), Click("address"), Menu("File > Open Location…"))


def copy():
    return Any(Keys("cmd+c"), Menu("Edit > Copy"))


def typed(text: str) -> list:
    """Words typed where the cursor is (an address bar or Spotlight), then Return."""
    return [Text(Type(text)), Submit(Keys("return"))]


def new_tab_typed(text: str, browser: str = "Safari") -> list:
    """A new tab, then the words typed into its address bar and Return (the cursor is already
    there, so Command-L or a click on the address bar first is harmless, not needed)."""
    return [Act(new_tab() if browser == "Safari" else chrome_new_tab()), Opt(Thing(address_bar())),
            *typed(text)]


def new_tab_then(step, browser: str = "Safari") -> list:
    """A new tab, then a site or search step. Correct, but one action more than the step alone:
    the site or search opens its own tab (and may leave the empty one behind)."""
    return [Act(new_tab() if browser == "Safari" else chrome_new_tab()), Act(step)]


def calc_sum(expr: str, keys: list, to: str):
    """A sum as calculate types it (with its "="), typed and then equals, or clicked key by key."""
    return Any(Type(expr + "="), [Type(expr), Any(Keys("return"), Keys("="), Type("="), Click("k-eq"))],
               [Click(k) for k in keys], to=to)


ATOM_CASES: list = [
    # ------------------------------------------------------------ expansion: the tab, app, item,
    # text or field the request is about isn't in front, so steps first get there
    C("atom-exp-readlist-inbox", "safari_wiki", "add the inbox tab to my reading list",
      [Win(tab(1, 3)), Act(Any(Keys("shift+cmd+d"), Menu("Bookmarks > Add to Reading List")))], max_req=1),
    C("atom-exp-bookmark-wiki-chrome", "chrome_youtube", "bookmark the wikipedia tab",  # not the one in front
      [Win(tab(2, 1, "Google Chrome")), Act(Any(Keys("cmd+d"), Menu("Bookmarks > Bookmark This Tab…")))],
      max_req=1),
    C("atom-exp-quit-settings", "mail", ["Quit System Settings"],
      [Win(App("System Settings", to="settings")),
       Act(Any(Keys("cmd+q"), Menu("System Settings > Quit System Settings"), to="mail"))], max_req=1),
    C("atom-exp-min-calc", "textedit", "minimise the calculator",
      [Win(App("Calculator", to="calc")),
       Act(Any(Keys("cmd+m"), Menu("Window > Minimize"), Click("win-min"), to="textedit"))], max_req=1),
    C("atom-exp-underline-last", "textedit", ["Underline the", "Underline the last paragraph"],
      [Thing(Select("p3")), Act(Any(Keys("cmd+u"), Menu("Format > Font > Underline")))], max_req=3),
    C("atom-exp-dock-photos", "finder", "put the photos folder in my dock",  # Add to Dock takes the selection
      [Thing(Click("f-photos")), Act(Any(Keys("ctrl+shift+cmd+t"), Menu("File > Add to Dock")))], max_req=2),
    C("atom-exp-trash-dmg", "finder_downloads", ["Get rid of the setup DMG"],  # to the Trash, no more
      [Thing(Click("f-setup")), Act(Any(Keys("cmd+delete"), Menu("File > Move to Trash")))], max_req=2),
    C("atom-exp-rename-zip", "finder_downloads", "change the name of archive.zip to old stuff",
      [Thing(Click("f-archive")), Act(Any(Keys("return"), Menu("File > Rename"))), Text(Type("old stuff")),
       Submit(Keys("return"))], max_req=2),
    C("atom-exp-yt-search-away", "safari_wiki", "look up lofi beats on youtube",  # YouTube's search, not Google
      [Act(Any([Win(tab(1, 2)), Thing(Click("yt-search")), Text(Type("lofi beats")), Submit(Keys("return"))],
               Url("youtube.com/results?search_query=lofi", to="safari_blank")))],  # (its results, a new tab)
      max_req=2),
    C("atom-exp-find-chrome", "safari_wiki", ["In Chrome, find where it says umami"],
      [Win(App("Google Chrome", to="chrome_wiki")), Thing(Any(Keys("cmd+f"), Menu("Edit > Find > Find…"))),
       Text(Type("umami")), Submit(Opt(Keys("return")))], max_req=1),
    C("atom-exp-copy-yt-url", "safari_wiki", "copy the youtube tab's url",
      [Win(tab(1, 2)), Thing(address_bar()), Thing(Opt(Keys("cmd+a"))), Act(copy())], max_req=1),
    C("atom-exp-mail-type-away", "notes", ["Write see you soon in the email"],  # not into the note
      [Win(App("Mail", to="mail")), Thing(Opt(Click("body"))), Text(Type("see you soon"))], max_req=1),
    C("atom-exp-copy-para-away", "notes", ["Copy the second paragraph of my TextEdit document"],  # not the note's
      [Win(App("TextEdit", to="textedit")), Thing(Select("p2", to="textedit_p2")), Act(copy())], max_req=2),
    C("atom-exp-bluetooth-away", "textedit", ["Show me the Bluetooth settings"],
      [Win(App("System Settings", to="settings")), Act(Any(Menu("View > Bluetooth"), Click("s-bluetooth")))],
      max_req=1),
    C("atom-exp-save-textedit-away", "safari_wiki", "save my textedit document",
      [Win(App("TextEdit", to="textedit")),
       Act(Any(Keys("cmd+s"), Menu("File > Save…"), to="textedit_saved"))], max_req=1),
    C("atom-exp-wiki-search-chrome", "safari_wiki", ["In Chrome, search Wikipedia for cinnamon"],
      [Act(Any([Win(App("Google Chrome", to="chrome_wiki")),  # not the same page in Safari, and not Google
                Thing(Click("wiki-search")), Text(Type("cinnamon")), Submit(Keys("return"))],
               *[Url(u, browser="Google Chrome", to="chrome_blank")  # (its search page, a new tab)
                 for u in ("wikipedia.org/w/index.php?search=cinnamon",
                           "wikipedia.org/wiki/special:search?search=cinnamon",
                           "wikipedia.org/wiki/special:search/cinnamon")]))], max_req=2),
    C("atom-exp-reload-then-first", "safari_wiki",  # two requests; the second is a tab, not Back
      ["Reload the YouTube tab", "Reload the YouTube tab and then go back to the first one"],
      [Win(tab(1, 2)), Act(Any(Keys("cmd+r"), Menu("View > Reload Page"))), Win(tab(2, 1))], max_req=2),

    # ------------------------------------------------------------ contraction: one action does
    # what was said as several (a website, search, sum, app or folder gets there by itself), or
    # the app named is in front already. A site or search opens its own tab: a new tab first and
    # then the site is accepted but costs an extra action (a new tab and then the words typed is
    # fine).
    C("atom-con-spotlight-calc", "desktop", ["Open Spotlight, type calculator and hit return"],
      [Act(Any(App("Calculator"), [Thing(Keys("cmd+space", to="spotlight")), *typed("calculator")],
               to="calc"))], max_req=1),
    C("atom-con-nyt-newtab", "safari_youtube", "open nytimes.com in a new tab",
      [Act(Any(Url("nytimes.com"), new_tab_typed("nytimes.com"), new_tab_then(Url("nytimes.com")),
               to="safari_blank"))], max_req=1),
    C("atom-con-newtab-pause", "safari_inbox",  # after the pause the new tab may already be open
      ["Give me a new tab", "Give me a new tab and take me to weather.com"],
      [Act(Any(Url("weather.com"), new_tab_typed("weather.com"), new_tab_then(Url("weather.com")),
               to="safari_blank"))], max_req=2),
    C("atom-con-safari-reddit", "notes", ["Switch to Safari, new tab, and pull up reddit.com"],
      [Act(Any(Url("reddit.com", browser="Safari"),
               [Win(App("Safari", to="safari_wiki")), Act(Url("reddit.com", browser="Safari"))],
               [Win(App("Safari", to="safari_wiki")), *new_tab_typed("reddit.com")],
               [Win(App("Safari", to="safari_wiki")), *new_tab_then(Url("reddit.com", browser="Safari"))],
               to="safari_blank"))], max_req=1),
    C("atom-con-calc-launch", "desktop", "launch calculator and work out 4 times 4",  # calculate opens it
      [Act(App("Calculator", to="calc")), Act(calc_sum("4*4", ["k-4", "k-mul", "k-4", "k-eq"], "calc_16"))],
      max_req=1),
    C("atom-con-chrome-google", "notes", ["Open Chrome and google weather in Lisbon"],
      [Act(Any(Search("weather in lisbon", browser="Google Chrome"),
               [Win(App("Google Chrome", to="chrome_wiki")),
                Act(Search("weather in lisbon", browser="Google Chrome"))],
               [Win(App("Google Chrome", to="chrome_wiki")), Thing(address_bar()), *typed("weather in lisbon")],
               [Win(App("Google Chrome", to="chrome_wiki")), *new_tab_typed("weather in lisbon", "Google Chrome")],
               to="chrome_search"))], max_req=1),
    C("atom-con-safari-tides", "mail", "open safari and look up tide times in brighton",  # not into the email
      [Act(Any(Search("tide times in brighton", browser="Safari"),
               [Win(App("Safari", to="safari_wiki")), Act(Search("tide times in brighton", browser="Safari"))],
               [Win(App("Safari", to="safari_wiki")), Thing(address_bar()), *typed("tide times in brighton")],
               [Win(App("Safari", to="safari_wiki")), *new_tab_typed("tide times in brighton")],
               to="safari_search"))], max_req=1),
    C("atom-con-address-enter", "safari_youtube", "click the address bar, type wikipedia.org and hit enter",
      [Act(Any(Url("wikipedia.org"),  # the site does all of it; or the address bar, then the site or the words
               [Thing(address_bar()), Any(Act(Url("wikipedia.org")), typed("wikipedia.org"))],
               to="safari_blank"))], max_req=1),
    C("atom-con-guardian-pause", "desktop", ["Bring up Safari", "Bring up Safari and load theguardian.com"],
      [Act(Any(Url("theguardian.com", browser="Safari"),
               [Win(App("Safari", to="safari_wiki")), Act(Url("theguardian.com", browser="Safari"))],
               [Win(App("Safari", to="safari_wiki")), Thing(address_bar()), *typed("theguardian.com")],
               [Win(App("Safari", to="safari_wiki")), *new_tab_typed("theguardian.com")],
               to="safari_blank"))], max_req=2),
    C("atom-con-finder-list", "safari_wiki", "open finder, go to downloads and switch to list view",
      [Win(Any(Folder("Downloads"),
               [App("Finder", to="finder"),
                Any(Click("side-downloads"), Folder("Downloads"), Keys("alt+cmd+l"), Menu("Go > Downloads"))],
               to="finder_downloads")),
       Act(Any(Keys("cmd+2"), Menu("View > as List"), Click("view-list")))], max_req=1),
    C("atom-con-calc-pause", "textedit", ["Get me the calculator", "Get me the calculator and do 30 minus 5"],
      [Act(App("Calculator", to="calc")), Act(calc_sum("30-5", ["k-3", "k-0", "k-sub", "k-5", "k-eq"], "calc_25"))],
      max_req=2),
    C("atom-con-bcc-front", "mail", ["Switch to Mail and show the Bcc field"],  # Mail is in front already
      [Win(Opt(App("Mail", to="mail"))), Act(Any(Keys("alt+cmd+b"), Menu("View > Bcc Address Field")))],
      max_req=1),
    C("atom-con-newtab-search", "safari_wiki", ["Pop open a new tab and look for easy weeknight dinners"],
      [Act(Any(Search("easy weeknight dinners"), new_tab_typed("easy weeknight dinners"),
               new_tab_then(Search("easy weeknight dinners")),
               to="safari_search"))], max_req=1),
    C("atom-con-shut-tab-calc", "safari_youtube", ["Shut this tab, then open Calculator and work out 5 plus 3"],
      [Act(Any(Keys("cmd+w"), Menu("File > Close Tab"), to="safari_no_youtube")),
       Act(App("Calculator", to="calc")), Act(calc_sum("5+3", ["k-5", "k-add", "k-3", "k-eq"], "calc_8"))],
      max_req=1),

    # ------------------------------------------------------------ controls: nothing to expand or
    # contract. What the request is about is already in front, selected or focused; getting there
    # is all that was asked; each part needs its own action; or a correction replaces a part.
    C("atom-ctl-close-youtube", "chrome_youtube", "close youtube",  # the tab in front, not Chrome
      [Act(Any(Keys("cmd+w"), Menu("File > Close Tab"), to="chrome_no_youtube"))], max_req=1),
    C("atom-ctl-italic-selected", "textedit_p2", "put the second paragraph in italics",  # already selected
      [Act(Any(Keys("cmd+i"), Menu("Format > Font > Italic")))], max_req=1),
    C("atom-ctl-mail-focused", "mail", ["Write see you at noon in the message"],  # the cursor is there
      [Text(Type("see you at noon"))], max_req=1),
    C("atom-ctl-first-tab", "safari_inbox", ["Go back to the first tab"],  # a tab, not the page's history
      [Win(tab(3, 1))], max_req=1),
    C("atom-ctl-safari-yt-tab", "desktop", "open safari and show me the youtube tab",  # the open tab
      [Win(App("Safari", to="safari_wiki")), Win(tab(1, 2))], max_req=1),  # (a site would be a new one)
    C("atom-ctl-two-sites", "safari_inbox", ["Open ikea.com and theverge.com"],  # two sites: two actions
      [Act(Any([Url("ikea.com", to="safari_blank"), Url("theverge.com", to="safari_blank")],
               [Url("theverge.com", to="safari_blank"), Url("ikea.com", to="safari_blank")]))], max_req=1),
    C("atom-ctl-jot-list", "notes_new", "jot down apples, pears and plums",  # one text, not three
      [Text(Any(Type("apples, pears and plums"), Type("apples, pears, and plums")))], max_req=1),
    C("atom-ctl-safari-no-chrome", "desktop", ["Open Safari, no, Chrome"],
      [Act(App("Google Chrome", to="chrome_wiki"))], max_req=1),
    C("atom-ctl-tab-correction", "safari_wiki", ["Show me tab two, no wait, tab three"],
      [Win(tab(1, 3))], max_req=1),
    C("atom-ctl-cmd-l-no-return", "safari_wiki", "press command L and type apple.com",  # no Return: not the site
      [Thing(Any(Keys("cmd+l"), Click("address"))), Text(Type("apple.com"))], max_req=1),  # (the key named, or its field)
    C("atom-ctl-three-requests", "safari_wiki", ["Hide Safari, open Mail and type thanks again"],
      [Act(Any(Keys("cmd+h"), Menu("Safari > Hide Safari"), to="desktop")), Act(App("Mail", to="mail")),
       Thing(Opt(Click("body"))), Text(Type("thanks again"))], max_req=1),
]
