"""Offline check that the menu list sent to the decision model leaves out your own things: the
pages browsers list in History and Bookmarks (recently closed and visited, bookmarked), the
window list at the end of Window, recent files and folders, and the Apple menu, in English and
on a Mac in another language. Builds menu bars like Chrome's, Safari 26's, Firefox's, TextEdit's
and Finder's, and runs the real mac_actions.menu_items() on them. Nothing of yours is read: only
AppKit's own translations of menu names.

    .venv/bin/python tests/check_menus.py
"""

from __future__ import annotations

import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mac_actions  # noqa: E402

# words only your own pages, files and windows have here, in English and German
PRIVATE = ("bank", "portal", "medical", "medizin", "secret", "geheim", "some page", "recipe",
           "rezept", "befund")


def item(title: str, keys: str = "", enabled: bool = True, kids: list | None = None) -> dict:
    """A menu item; keys like "cmd+y" or "shift+cmd+t"."""
    parts = keys.split("+") if keys else []
    mods = (1 if "shift" in parts else 0) | (2 if "alt" in parts else 0) | \
           (4 if "ctrl" in parts else 0) | (0 if "cmd" in parts else 8)
    return {"AXRole": "AXMenuItem", "AXTitle": title, "AXEnabled": enabled,
            "AXMenuItemCmdChar": parts[-1] if parts else None,
            "AXMenuItemCmdModifiers": mods if parts else None,
            "AXChildren": [{"AXRole": "AXMenu", "AXChildren": kids}] if kids else None}


SEP = item("", enabled=False)
APPLE = ("Apple", [item("About This Mac"), SEP, item("System Settings…"), SEP,
                   item("Recent Items", kids=[item("Secret Plan.pdf"), SEP, item("Clear Menu")]),
                   SEP, item("Restart…"), item("Shut Down…")])


def bar(*menus: tuple[str, list]) -> dict:
    """A menu bar: the Apple menu, then these."""
    return {"AXMenuBar": {"AXRole": "AXMenuBar", "AXChildren": [
        {"AXRole": "AXMenuBarItem", "AXTitle": t, "AXEnabled": True,
         "AXChildren": [{"AXRole": "AXMenu", "AXChildren": items}]}
        for t, items in (APPLE, *menus)]}}


WINDOW = ("Window", [item("Minimize", "cmd+m"), item("Zoom"), SEP, item("Bring All to Front"),
                     SEP, item("My Bank - Accounts"), item("Medical Portal - Results")])

CHROME = bar(
    ("Chrome", [item("Settings…", "cmd+,"), item("Services", kids=[item("Secret Service")]),
                item("Quit Google Chrome", "cmd+q")]),
    ("File", [item("New Tab", "cmd+t"), item("Open Recent", kids=[item("Secret Plan.pdf")])]),
    ("History", [item("Home", "shift+cmd+h"), item("Back", "cmd+["), item("Forward", "cmd+]"),
                 SEP, item("Recently Closed", enabled=False),
                 item("My Bank - Accounts", "shift+cmd+t"),
                 item("2 Tabs", kids=[item("Medical Portal"), item("Some page")]),
                 SEP, item("Recently Visited", enabled=False), item("Patient Portal - Results"),
                 item("Some page about a Recipe"), SEP, item("Show Full History", "cmd+y")]),
    ("Bookmarks", [item("Bookmark Manager", "alt+cmd+b"), item("Bookmark This Tab…", "cmd+d"),
                   item("Bookmark All Tabs…", "shift+cmd+d"), SEP,
                   item("Bookmarks Bar", kids=[item("Bank")]),
                   item("Private Folder", kids=[item("Secret Page")]), item("Recipe site")]),
    ("Profiles", [item("Secret Profile"), SEP, item("Add Profile…")]),
    WINDOW)

SAFARI = bar(  # Safari 26
    ("History", [item("Show History", "cmd+y"), SEP,
                 item("Back", "cmd+["), item("Forward", "cmd+]"), item("Home", "shift+cmd+h"),
                 item("Return to Search Results"), SEP,
                 item("Reopen Last Closed Window", "shift+cmd+t"),
                 item("Reopen All Windows from Last Session"), SEP,
                 item("My Bank – Accounts"), item("Patient Portal"),
                 item("Earlier Today", kids=[item("Some page")]),
                 item("Yesterday", kids=[item("Medical Portal")]), SEP, item("Clear History…")]),
    ("Bookmarks", [item("Show Start Page"), SEP,
                   item("Show Bookmarks", "alt+cmd+b"), item("Edit Bookmarks"), SEP,
                   item("Add Bookmark…", "cmd+d"), item("Add Bookmarks for These 3 Tabs…"),
                   item("Add Bookmark Folder"), SEP,
                   item("Add to Reading List…", "shift+cmd+d"), SEP,
                   item("Favorites", kids=[item("Bank")]), item("Recipe of the day")]),
    WINDOW)

FIREFOX = bar(
    ("History", [item("Show All History", "shift+cmd+h"),
                 item("Clear Recent History…", "shift+cmd+delete"), SEP,
                 item("Restore Previous Session"), item("Search History"), item("Search Tabs"),
                 item("Recently Closed Tabs", kids=[item("Bank")]),
                 item("Recently Closed Windows", kids=[item("Medical Portal")]), SEP,
                 item("Patient Portal"), item("Some page")]),
    ("Bookmarks", [item("Manage Bookmarks", "shift+cmd+o"), SEP,
                   item("Bookmark Current Tab…", "cmd+d"), item("Search Bookmarks"),
                   item("Bookmark All Tabs…", "shift+cmd+d"), SEP,
                   item("Bookmarks Toolbar", kids=[item("Bank")]),
                   item("Other Bookmarks", kids=[item("Secret Page")]), item("Recipe site")]),
    WINDOW)

SAFARI_DE = bar(  # Safari on a Mac in German: no English menu names to go by
    ("Safari", [item("Einstellungen …", "cmd+,"), item("Dienste", kids=[item("Geheimdienst")]),
                item("Safari beenden", "cmd+q")]),
    ("Verlauf", [item("Verlauf einblenden", "cmd+y"), SEP,
                 item("Zurück", "cmd+["), item("Vorwärts", "cmd+]"),
                 item("Startseite", "shift+cmd+h"), item("Zurück zu den Suchergebnissen"), SEP,
                 item("Zuletzt geschlossenes Fenster erneut öffnen", "shift+cmd+t"),
                 item("Alle Fenster der letzten Sitzung erneut öffnen"), SEP,
                 item("Meine Bank – Konten"), item("Patientenportal"),
                 item("Heute früher", kids=[item("Rezept der Woche")]), SEP,
                 item("Verlauf löschen …")]),
    ("Lesezeichen", [item("Startseite einblenden"), SEP,
                     item("Lesezeichen einblenden", "alt+cmd+b"),
                     item("Lesezeichen bearbeiten"), SEP,
                     item("Lesezeichen hinzufügen …", "cmd+d"), SEP,
                     item("Zur Leseliste hinzufügen …", "shift+cmd+d"), SEP,
                     item("Favoriten", kids=[item("Bank")]), item("Rezept des Tages")]),
    ("Fenster", [item("Im Dock ablegen", "cmd+m"), item("Zoomen"), SEP,
                 item("Alle nach vorne bringen"), SEP,
                 item("Meine Bank – Konten"), item("Medizinportal – Befunde")]))

TEXTEDIT_DE = bar(  # not a browser, in German
    ("TextEdit", [item("Dienste", kids=[item("Geheimdienst")]),
                  item("TextEdit beenden", "cmd+q")]),
    ("Ablage", [item("Neu", "cmd+n"), item("Öffnen …", "cmd+o"),
                item("Benutzte Dokumente", kids=[item("Geheimplan.rtf"), SEP,
                                                 item("Einträge löschen")]),
                item("Zuletzt verwendet", kids=[item("Bankauszug.rtf"), SEP,
                                                item("Einträge löschen")])]),
    ("Format", [item("Schrift", kids=[item("Fett", "cmd+b"), item("Kursiv", "cmd+i")])]),
    ("Fenster", [item("Im Dock ablegen", "cmd+m"), SEP, item("Alle nach vorne bringen"), SEP,
                 item("Geheimplan.rtf")]))

FINDER = bar(  # not a browser: its Go menu has Back and Forward too, and keeps its commands
    ("File", [item("New Finder Window", "cmd+n"), item("Rename"), item("Compress"),
              item("Duplicate", "cmd+d"), item("Quick Look", "cmd+y")]),
    ("Go", [item("Back", "cmd+["), item("Forward", "cmd+]"), item("Home", "shift+cmd+h"),
            item("Recent Folders", kids=[item("Secret Projects"), SEP, item("Clear Menu")]),
            item("Go to Folder…", "shift+cmd+g")]),
    WINDOW)

# (menu bar, is it a browser, commands that must be listed)
WANT = {
    "Chrome": (CHROME, True, [
        "Chrome > Settings…", "Chrome > Quit Google Chrome", "File > New Tab", "History > Home",
        "History > Back", "History > Forward", "History > Show Full History",
        "Bookmarks > Bookmark Manager", "Bookmarks > Bookmark This Tab…",
        "Bookmarks > Bookmark All Tabs…", "Window > Minimize", "Window > Bring All to Front"]),
    "Safari": (SAFARI, True, [
        "History > Show History", "History > Back", "History > Forward", "History > Home",
        "History > Return to Search Results", "History > Reopen Last Closed Window",
        "History > Reopen All Windows from Last Session", "History > Clear History…",
        "Bookmarks > Show Start Page", "Bookmarks > Show Bookmarks",
        "Bookmarks > Edit Bookmarks", "Bookmarks > Add Bookmark…",
        "Bookmarks > Add Bookmarks for These 3 Tabs…", "Bookmarks > Add Bookmark Folder",
        "Bookmarks > Add to Reading List…", "Window > Minimize", "Window > Zoom",
        "Window > Bring All to Front"]),
    "Firefox": (FIREFOX, True, [
        "History > Show All History", "History > Clear Recent History…",
        "History > Restore Previous Session", "History > Search History",
        "History > Search Tabs", "Bookmarks > Manage Bookmarks",
        "Bookmarks > Bookmark Current Tab…", "Bookmarks > Search Bookmarks",
        "Bookmarks > Bookmark All Tabs…"]),
    "Safari in German": (SAFARI_DE, True, [
        "Safari > Einstellungen …", "Safari > Safari beenden", "Verlauf > Verlauf einblenden",
        "Verlauf > Zurück", "Verlauf > Vorwärts", "Verlauf > Startseite",
        "Lesezeichen > Lesezeichen einblenden", "Lesezeichen > Lesezeichen hinzufügen …",
        "Lesezeichen > Zur Leseliste hinzufügen …", "Fenster > Im Dock ablegen",
        "Fenster > Zoomen", "Fenster > Alle nach vorne bringen"]),
    "TextEdit in German": (TEXTEDIT_DE, False, [
        "TextEdit > TextEdit beenden", "Ablage > Neu", "Ablage > Öffnen …",
        "Format > Schrift > Fett", "Format > Schrift > Kursiv", "Fenster > Im Dock ablegen",
        "Fenster > Alle nach vorne bringen"]),
    "Finder": (FINDER, False, [
        "File > New Finder Window", "File > Rename", "File > Compress", "File > Duplicate",
        "File > Quick Look", "Go > Back", "Go > Forward", "Go > Home", "Go > Go to Folder…",
        "Window > Minimize"]),
}
NEVER = ("Apple >", "Services", "Dienste", "Restart", "Shut Down", "Clear Menu",
         "Einträge löschen")


def main() -> int:
    mac_actions.front_pid = lambda: 1
    mac_actions._get = lambda el, name: el.get(name)
    mac_actions._attrs = lambda el, names: [el.get(n) for n in names]
    bad = 0
    for name, (app, browser, want) in WANT.items():
        mac_actions._menu_cache.clear()
        mac_actions.AX = types.SimpleNamespace(AXUIElementCreateApplication=lambda pid: app)
        mac_actions._is_browser = lambda pid, b=browser: b
        got = [m.path for m in mac_actions.menu_items()]
        leaked = [p for p in got if any(w in p.lower() for w in PRIVATE)
                  or any(n in p for n in NEVER)]
        missing = [p for p in want if p not in got]
        bad += bool(leaked or missing)
        print(f"{name}: {len(got)} commands" + (f"; LEAKED {leaked}" if leaked else "")
              + (f"; MISSING {missing}" if missing else ""))
    print("Menus look fine." if not bad else "Menu check failed.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
