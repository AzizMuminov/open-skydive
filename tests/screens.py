"""Mac-like test screens as HTML, rendered by render.py (2880x1800 on a Retina display).

Marking an element:
    id="save"                   the tests can check that a click landed on it
    data-ax="button|Save"       it also shows up as an Accessibility element (role|label),
                                as the agent would read it from a real app
Menu-bar titles are marked automatically. Window buttons (red/yellow/green) are not, as in
real apps, where they have no label.
"""

from __future__ import annotations

import html
import re

CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body { width: 1440px; height: 900px; overflow: hidden; }
body { font: 13px -apple-system, "Helvetica Neue", sans-serif; color: #1d1d1f;
  -webkit-font-smoothing: antialiased; position: relative;
  background: linear-gradient(160deg, #2b5fc4 0%, #6b4fc9 45%, #d7708a 80%, #f0a868 100%); }
.menubar { position: absolute; top: 0; left: 0; right: 0; height: 25px; z-index: 50;
  background: rgba(240,240,244,.86); display: flex; align-items: center; padding: 0 8px; }
.menubar .m { padding: 0 9px; line-height: 25px; }
.menubar .app { font-weight: 700; }
.menubar .apple { font-size: 16px; padding: 0 12px 0 8px; }
.menubar .right { margin-left: auto; display: flex; gap: 16px; align-items: center; padding-right: 8px; }
.menubar svg { width: 17px; height: 17px; stroke: #222; fill: none; stroke-width: 1.6; }
.win { position: absolute; background: #fff; border-radius: 11px; overflow: hidden;
  box-shadow: 0 0 0 .5px rgba(0,0,0,.3), 0 22px 60px rgba(0,0,0,.4); display: flex; flex-direction: column; }
.bar { height: 52px; flex: none; display: flex; align-items: center; gap: 6px; padding: 0 12px;
  background: #f4f4f6; border-bottom: 1px solid #dcdcdf; }
.lights { display: flex; gap: 8px; padding: 0 14px 0 4px; }
.lights i { width: 12px; height: 12px; border-radius: 50%; display: block; }
.lights i:nth-child(1) { background: #ff5f57; } .lights i:nth-child(2) { background: #febc2e; }
.lights i:nth-child(3) { background: #28c840; }
.btn { width: 30px; height: 28px; display: grid; place-items: center; border-radius: 6px; color: #4a4a50; flex: none; }
.btn svg, .ic svg { width: 18px; height: 18px; stroke: currentColor; fill: none; stroke-width: 1.7;
  stroke-linecap: round; stroke-linejoin: round; }
.title { font-weight: 700; font-size: 15px; padding: 0 10px; }
.grow { flex: 1; }
.side { background: #ececf0; border-right: 1px solid #dcdcdf; padding: 10px 8px; flex: none; overflow: hidden; }
.side h6 { font-size: 11px; color: #8a8a90; font-weight: 600; padding: 10px 8px 4px; }
.side .it { display: flex; align-items: center; gap: 8px; padding: 5px 8px; border-radius: 6px; font-size: 13px; }
.side .it.on { background: #d8d8de; }
.side .it svg { width: 16px; height: 16px; stroke: #2f7cf6; fill: none; stroke-width: 1.7; }
.field { height: 30px; border-radius: 8px; background: #fff; border: 1px solid #cfcfd4; display: flex;
  align-items: center; padding: 0 10px; gap: 6px; color: #8a8a90; }
.field.dark { background: #e4e4e8; border-color: transparent; }
.field svg { width: 14px; height: 14px; stroke: #8a8a90; fill: none; stroke-width: 1.8; }
.pbtn { padding: 5px 16px; border-radius: 7px; background: #fff; border: 1px solid #c8c8cd; font-size: 13px; }
.pbtn.blue { background: #2f7cf6; border-color: #2f7cf6; color: #fff; }
.sel { background: #b4d5fe; }
p { line-height: 1.55; }
a { color: #0b57d0; text-decoration: none; }
"""

I = {  # simple line icons, 20x20
    "back": '<path d="M12 4 6 10l6 6"/>',
    "forward": '<path d="m8 4 6 6-6 6"/>',
    "share": '<path d="M10 3v10M6.5 6.5 10 3l3.5 3.5"/><path d="M7 9H5v8h10V9h-2"/>',
    "plus": '<path d="M10 4v12M4 10h12"/>',
    "trash": '<path d="M4 6h12M8 6V4h4v2M5.5 6l1 11h7l1-11M8.5 9v5M11.5 9v5"/>',
    "search": '<circle cx="8.5" cy="8.5" r="5"/><path d="m12.5 12.5 4 4"/>',
    "compose": '<path d="M9 4H4v12h12v-5"/><path d="M14.5 3.5l2 2L10 12H8v-2z"/>',
    "sidebar": '<rect x="3" y="4" width="14" height="12" rx="2"/><path d="M8 4v12"/>',
    "grid": '<rect x="3" y="3" width="6" height="6" rx="1"/><rect x="11" y="3" width="6" height="6" rx="1"/><rect x="3" y="11" width="6" height="6" rx="1"/><rect x="11" y="11" width="6" height="6" rx="1"/>',
    "list": '<path d="M7 5h10M7 10h10M7 15h10M3 5h.5M3 10h.5M3 15h.5"/>',
    "gear": '<circle cx="10" cy="10" r="3"/><path d="M10 2v3M10 15v3M2 10h3M15 10h3M4.3 4.3l2.1 2.1M13.6 13.6l2.1 2.1M4.3 15.7l2.1-2.1M13.6 6.4l2.1-2.1"/>',
    "send": '<path d="M3 9.5 17 3l-5 14-2.5-5.5z"/><path d="M9.5 11.5 17 3"/>',
    "clip": '<path d="M13 7v6.5a3 3 0 0 1-6 0V5.5a2 2 0 0 1 4 0V13a1 1 0 0 1-2 0V7"/>',
    "check": '<circle cx="5" cy="6" r="1.6"/><circle cx="5" cy="14" r="1.6"/><path d="M9 6h8M9 14h8"/>',
    "table": '<rect x="3" y="4" width="14" height="12" rx="1.5"/><path d="M3 8h14M3 12h14M8 4v12M12.5 4v12"/>',
    "tabs": '<rect x="3" y="6" width="10" height="10" rx="1.5"/><path d="M7 3h8.5A1.5 1.5 0 0 1 17 4.5V13"/>',
    "tag": '<path d="M3 3h7l7 7-7 7-7-7z"/><circle cx="7" cy="7" r="1"/>',
    "more": '<circle cx="10" cy="10" r="7"/><path d="M6.5 10h.1M10 10h.1M13.5 10h.1"/>',
    "lock": '<rect x="5" y="9" width="10" height="8" rx="1.5"/><path d="M7 9V6.5a3 3 0 0 1 6 0V9"/>',
    "photo": '<rect x="3" y="4" width="14" height="12" rx="1.5"/><circle cx="7.5" cy="8" r="1.5"/><path d="m3 14 4-4 4 4 2-2 4 4"/>',
    "wifi": '<path d="M3 8a10 10 0 0 1 14 0M5.5 11a6.5 6.5 0 0 1 9 0M8 14a3 3 0 0 1 4 0"/>',
    "battery": '<rect x="2" y="6" width="14" height="8" rx="2"/><path d="M18 9v2"/><rect x="4" y="8" width="8" height="4" fill="#222" stroke="none"/>',
    "toggles": '<rect x="3" y="4" width="14" height="5" rx="2.5"/><rect x="3" y="11" width="14" height="5" rx="2.5"/><circle cx="13" cy="6.5" r="1.3"/><circle cx="7" cy="13.5" r="1.3"/>',
    "clock": '<circle cx="10" cy="10" r="7"/><path d="M10 6v4l3 2"/>',
    "app": '<path d="M4 4h5v5H4zM11 4h5v5h-5zM4 11h5v5H4zM11 11h5v5h-5z"/>',
    "desktop": '<rect x="3" y="4" width="14" height="10" rx="1.5"/><path d="M7 17h6M10 14v3"/>',
    "doc": '<path d="M5 3h7l3 3v11H5z"/><path d="M12 3v3h3"/>',
    "download": '<circle cx="10" cy="10" r="7"/><path d="M10 6v7M7 10.5l3 3 3-3"/>',
    "cloud": '<path d="M6 15h8.5a3.5 3.5 0 0 0 .5-7 5 5 0 0 0-9.5 1A3 3 0 0 0 6 15z"/>',
    "airdrop": '<circle cx="10" cy="10" r="2"/><path d="M6 14a6 6 0 1 1 8 0M3.5 16.5a9.5 9.5 0 1 1 13 0"/>',
    "folder": '<path d="M3 6a1 1 0 0 1 1-1h4l2 2h6a1 1 0 0 1 1 1v7a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z"/>',
    "aa": '<path d="M3 15 7 5l4 10M4.5 11.5h5M13 11a2.5 2.5 0 1 1 0 4 2.5 2.5 0 0 1 0-4zM15.5 10v5"/>',
    "bold": '<path d="M6 4h5a3 3 0 0 1 0 6H6zM6 10h6a3 3 0 0 1 0 6H6z"/>',
}


def svg(name: str) -> str:
    return f'<svg viewBox="0 0 20 20">{I[name]}</svg>'


def btn(icon: str, label: str, id_: str = "") -> str:
    """Icon-only toolbar button, with an Accessibility label as in real apps."""
    i = f' id="{id_}"' if id_ else ""
    return f'<div class="btn"{i} data-ax="button|{label}">{svg(icon)}</div>'


def menubar(app: str, menus: list[str]) -> str:
    ms = "".join(f'<span class="m" data-ax="menu|{m}">{m}</span>' for m in menus)
    return (f'<div class="menubar"><span class="m apple"></span>'
            f'<span class="m app" data-ax="menu|{app}">{app}</span>{ms}'
            f'<div class="right">{svg("battery")}{svg("wifi")}{svg("search")}{svg("toggles")}'
            f'<span>Wed 16 Dec&nbsp; 10:41</span></div></div>')


def window(x: int, y: int, w: int, h: int, inner: str, extra: str = "") -> str:
    return f'<div class="win" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;{extra}">{inner}</div>'


LIGHTS = ('<div class="lights"><i id="win-close" data-ax="button|close button"></i>'
          '<i id="win-min" data-ax="button|minimize button"></i>'
          '<i id="win-zoom" data-ax="button|full screen button"></i></div>')


def page(body: str) -> str:
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>{CSS}</style></head>'
            f'<body>{body}</body></html>')


# ---------------------------------------------------------------- Finder

FILES = {
    "Documents": [("Projects", "folder", "f-projects"), ("Photos", "folder", "f-photos"),
                  ("Budget 2026.xlsx", "xlsx", "f-budget"), ("Report.pdf", "pdf", "f-report"),
                  ("Notes.txt", "txt", "f-notes"), ("Vacation.jpg", "jpg", "f-vacation")],
    "Downloads": [("Invoice March.pdf", "pdf", "f-invoice"), ("setup.dmg", "dmg", "f-setup"),
                  ("IMG_2041.HEIC", "heic", "f-img"), ("Archive.zip", "zip", "f-archive")],
    "Pictures": [("Family", "folder", "f-family"), ("Beach.jpg", "jpg", "f-beach"),
                 ("Birthday.mov", "mov", "f-birthday"), ("Cat.png", "png", "f-cat")],
}
KINDS = {"folder": "Folder", "pdf": "PDF document", "xlsx": "Microsoft Excel workbook", "txt": "Plain Text",
         "jpg": "JPEG image", "heic": "HEIF image", "png": "PNG image", "mov": "QuickTime movie",
         "zip": "ZIP archive", "dmg": "Disk Image"}


FILE_COLORS = {"pdf": "#e5534b", "xlsx": "#2e9e5b", "jpg": "#8a63d2", "heic": "#8a63d2", "zip": "#8a8a90",
               "dmg": "#6d6d75", "txt": "#5b5b60", "png": "#8a63d2", "mov": "#d6455d"}


def file_icon(kind: str) -> str:
    if kind == "folder":
        return ('<svg viewBox="0 0 64 52" width="64" height="52"><path d="M2 8a4 4 0 0 1 4-4h16l6 6h30a4 4 0 0 1 4 4v32a4 4 0 0 1-4 4H6a4 4 0 0 1-4-4z" fill="#5fb0f5"/>'
                '<path d="M2 16h60v30a4 4 0 0 1-4 4H6a4 4 0 0 1-4-4z" fill="#7cc2fa"/></svg>')
    color = FILE_COLORS.get(kind, "#5b5b60")
    return (f'<svg viewBox="0 0 48 60" width="48" height="60"><path d="M4 2h28l12 12v42a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z" fill="#fff" stroke="#c9c9ce"/>'
            f'<path d="M32 2v12h12" fill="#ececf0" stroke="#c9c9ce"/>'
            f'<rect x="6" y="40" width="36" height="12" rx="3" fill="{color}"/>'
            f'<text x="24" y="49.5" font-size="8" font-weight="700" fill="#fff" text-anchor="middle" font-family="-apple-system">{kind.upper()}</text></svg>')


def mini_icon(kind: str) -> str:
    """A file's icon in a list row."""
    if kind == "folder":
        return ('<svg viewBox="0 0 20 16" width="18" height="15"><path d="M1 3a1 1 0 0 1 1-1h5l2 2h9a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H2a1 1 0 0 1-1-1z" fill="#6cb8f7"/></svg>')
    return (f'<svg viewBox="0 0 14 18" width="13" height="17"><path d="M1 1h8l4 4v12H1z" fill="#fff" stroke="#b9b9be"/>'
            f'<rect x="2" y="11" width="10" height="4" rx="1" fill="{FILE_COLORS.get(kind, "#5b5b60")}"/></svg>')


def file_list(entries: list, selected: str = "") -> str:
    """Finder's list view: one row per file, with its date, size and kind."""
    dates = ["Today at 09:12", "Yesterday at 17:40", "14 Dec 2026 at 11:05", "12 Dec 2026 at 16:22",
             "9 Dec 2026 at 08:47", "2 Dec 2026 at 19:30"]
    head = ('<div style="display:flex;height:26px;align-items:center;padding:0 16px;font-size:12px;color:#6e6e73;border-bottom:1px solid #e3e3e6">'
            '<span style="flex:none;width:290px">Name</span><span style="flex:none;width:175px">Date Modified</span>'
            '<span style="flex:none;width:70px;text-align:right">Size</span><span style="padding-left:28px">Kind</span></div>')
    rows = "".join(
        f'<div id="{fid}" data-ax="item|{name}" style="display:flex;height:26px;align-items:center;padding:0 16px;font-size:13px;white-space:nowrap;'
        f'{"background:#2f7cf6;color:#fff" if fid == selected else "background:#f4f4f6" if k % 2 else ""}">'
        f'<span style="flex:none;width:290px;display:flex;align-items:center;gap:8px">{mini_icon(kind)}{name}</span>'
        f'<span style="flex:none;width:175px;color:#6e6e73">{dates[k % len(dates)]}</span>'
        f'<span style="flex:none;width:70px;text-align:right;color:#6e6e73">{"--" if kind == "folder" else f"{(k * 337 + 48) % 900 + 12} KB"}</span>'
        f'<span style="padding-left:28px;color:#6e6e73">{KINDS.get(kind, "Document")}</span></div>'
        for k, (name, kind, fid) in enumerate(entries))
    return f'<div style="padding:4px 0">{head}{rows}</div>'


def tab_bar(tabs: list, front: str) -> str:
    """macOS window tabs (Finder, Terminal): equal widths across the window, the one in front
    lighter, then the New Tab button."""
    cells = "".join(
        f'<div id="{tid}" data-ax="tab|{t}"{' data-state="in front"' if tid == front else ''} style="flex:1;min-width:0;height:28px;'
        f'display:flex;align-items:center;justify-content:center;font-size:12px;border-right:1px solid #c9c9ce;'
        f'{"background:#f6f6f8;color:#1d1d1f;font-weight:600" if tid == front else "color:#5b5b60"}">{t}</div>'
        for tid, t in tabs)
    return ('<div style="display:flex;flex:none;height:29px;background:#dcdce1;border-top:1px solid #c9c9ce;border-bottom:1px solid #c9c9ce">'
            f'{cells}<div id="newtab" data-ax="button|New Tab" style="width:34px;display:grid;place-items:center;color:#5b5b60">'
            f'<svg viewBox="0 0 20 20" style="width:15px;height:15px;stroke:currentColor;fill:none;stroke-width:1.8">{I["plus"]}</svg></div></div>')


def finder(folder: str = "Documents", selected: str = "", new: bool = False, tabs: list = (),
           view: str = "icons", moved_in: list = ()) -> str:
    """A Finder window on `folder`. tabs: the folders open in its tabs (`folder` in front);
    view: "icons" or "list"; moved_in: ids of files from other folders now in this one."""
    side = [("AirDrop", "airdrop"), ("Recents", "clock"), ("Applications", "app"),
            ("Desktop", "desktop"), ("Documents", "doc"), ("Downloads", "download")]
    items = "".join(
        f'<div class="it{" on" if n == folder else ""}" id="side-{n.lower()}" data-ax="item|{n}">{svg(i)}{n}</div>'
        for n, i in side)
    items += '<h6>iCloud</h6>' + f'<div class="it" id="side-icloud" data-ax="item|iCloud Drive">{svg("cloud")}iCloud Drive</div>'
    items += '<h6>Tags</h6><div class="it"><i style="width:10px;height:10px;border-radius:50%;background:#ff5f57;display:block"></i>Red</div>'
    renaming = ('background:#fff;color:#1d1d1f;outline:3px solid #a9cdfb;border-radius:3px'
                '"><span style="background:#b3d7ff')  # a new folder's name, selected for typing
    entries = (FILES[folder] + [e for f in FILES.values() for e in f if e[2] in moved_in]
               + ([("untitled folder", "folder", "f-untitled")] if new else []))
    files = "".join(
        f'<div id="{fid}" data-ax="item|{name}" style="width:120px;display:flex;flex-direction:column;align-items:center;gap:6px;padding:8px 0">'
        f'<div style="height:64px;display:flex;align-items:end;{"background:#dcdce2;border-radius:6px;padding:2px 6px" if fid in (selected, "f-untitled") else ""}">{file_icon(kind)}</div>'
        f'<span style="font-size:12px;text-align:center;padding:1px 5px;border-radius:4px;{renaming if fid == "f-untitled" else "background:#2f7cf6;color:#fff" if fid == selected else ""}">{name}</span>'
        f'{"</span>" if fid == "f-untitled" else ""}</div>'
        for name, kind, fid in entries)
    bar = (f'<div class="bar" style="background:#f6f6f8">{btn("back", "Back", "back")}{btn("forward", "Forward", "forward")}'
           f'<span class="title">{folder}</span><div class="grow"></div>'
           f'{btn("grid", "View as Icons", "view-icons")}{btn("list", "View as List", "view-list")}'
           f'{btn("share", "Share", "share")}{btn("tag", "Edit Tags", "tags")}{btn("more", "Action", "action")}'
           f'{btn("search", "Search", "search")}</div>')
    if tabs:
        bar += tab_bar([(f"tab-{t.lower()}", t) for t in tabs], f"tab-{folder.lower()}")
    content = (file_list(entries, selected) if view == "list" else
               f'<div style="display:flex;flex-wrap:wrap;align-content:flex-start;gap:10px 18px;padding:20px 24px">{files}</div>')
    inner = (f'<div style="display:flex;flex:1;min-height:0"><div class="side" style="width:190px;padding-top:18px">'
             f'{LIGHTS}<h6 style="padding-top:22px">Favourites</h6>{items}</div>'
             f'<div style="flex:1;display:flex;flex-direction:column">{bar}'
             f'{content}</div></div>')
    return page(menubar("Finder", ["File", "Edit", "View", "Go", "Window", "Help"])
                + window(190, 80, 980, 600, inner))


# ---------------------------------------------------------------- browser

TABS = [("tab-flavour", "Flavour – Wikipedia"), ("tab-youtube", "YouTube"),
        ("tab-inbox", "Inbox (3) – Mail")]

WIKI = """
<div style="display:flex;align-items:center;gap:18px;padding:12px 28px;border-bottom:1px solid #e3e3e6">
  <b style="font:22px Georgia,serif">WikipediA</b>
  <div class="field" id="wiki-search" data-ax="search field|Search Wikipedia" style="width:380px">%s Search Wikipedia</div>
  <div class="grow"></div><a id="donate">Donate</a><a id="create">Create account</a><a id="login" data-ax="link|Log in">Log in</a>
</div>
<div style="display:flex;gap:36px;padding:18px 28px">
  <div style="width:170px;flex:none;font-size:13px;line-height:2">
    <b>Contents</b><br><a id="toc-top">(Top)</a><br><a id="toc-etym" data-ax="link|Etymology">Etymology</a><br>
    <a id="toc-flavorants" data-ax="link|Flavorants">Flavorants</a><br><a id="toc-taste" data-ax="link|Taste">Taste</a><br>
    <a id="toc-smell" data-ax="link|Smell">Smell</a><br><a id="toc-refs" data-ax="link|References">References</a>
  </div>
  <div style="flex:1;font-size:15px">
    <h1 style="font:28px Georgia,serif;border-bottom:1px solid #a2a9b1;padding-bottom:6px;margin-bottom:12px">Flavour</h1>
    <p id="p1" style="margin-bottom:14px%s">Flavour or flavor is the perceptual impression of food or other substances, and is determined primarily by the chemical senses of the <a id="link-taste" data-ax="link|taste">taste</a> and <a id="link-smell" data-ax="link|smell">smell</a> systems.</p>
    <p id="p2" style="margin-bottom:14px%s">The trigeminal senses, which detect chemical irritants in the mouth and throat, as well as temperature and texture, are also important to the overall perception of flavour.</p>
    <p id="p3" style="margin-bottom:14px%s">The flavour of food can be changed with natural or artificial flavorants, which affect these senses. A flavorant is defined as a substance that gives another substance taste.</p>
    <h2 style="font:22px Georgia,serif;border-bottom:1px solid #a2a9b1;margin:18px 0 10px">Etymology</h2>
    <p id="p4">The word comes from Old French flaor, meaning smell or odour, and was first used in English in the fourteenth century.</p>
  </div>
</div>"""

RESULTS = """
<div style="display:flex;align-items:center;gap:22px;padding:18px 40px 8px">
  <b style="font-size:26px;color:#4285f4">Search</b>
  <div class="field" id="g-search" data-ax="search field|Search" style="width:560px;height:44px;border-radius:22px;color:#1d1d1f;font-size:16px">best pizza near me</div>
</div>
<div style="display:flex;gap:26px;padding:4px 170px 10px;border-bottom:1px solid #e3e3e6;font-size:14px;color:#555">
  <span id="g-all" style="color:#1a73e8;font-weight:600">All</span><a id="g-images" style="color:#555">Images</a><a id="g-maps" style="color:#555">Maps</a><a id="g-news" style="color:#555">News</a><a id="g-shopping" style="color:#555">Shopping</a>
</div>
<div style="padding:18px 170px;width:900px">
  <div style="margin-bottom:26px"><div style="font-size:13px;color:#4d5156">pizzaguide.example › best-near-you</div>
    <a id="r1" data-ax="link|The 10 Best Pizza Places Near You – Pizza Guide" style="font-size:20px;color:#1a0dab">The 10 Best Pizza Places Near You – Pizza Guide</a>
    <p style="font-size:14px;color:#4d5156">Our editors tried 40 pizzerias this year. These ten stood out for crust, sauce and service.</p></div>
  <div style="margin-bottom:26px"><div style="font-size:13px;color:#4d5156">tonyspizzeria.example</div>
    <a id="r2" data-ax="link|Tony's Pizzeria – Order Online" style="font-size:20px;color:#1a0dab">Tony's Pizzeria – Order Online</a>
    <p style="font-size:14px;color:#4d5156">Wood-fired pizza since 1987. Open until 11 pm. Delivery and pick-up.</p></div>
  <div style="margin-bottom:26px"><div style="font-size:13px;color:#4d5156">citybites.example › pizza</div>
    <a id="r3" data-ax="link|Best Pizza in Town: Our Top Picks" style="font-size:20px;color:#1a0dab">Best Pizza in Town: Our Top Picks</a>
    <p style="font-size:14px;color:#4d5156">From thin crust to deep dish, here is where locals go for a slice.</p></div>
</div>"""

# places found by a search: a list, a map in the middle (under the window's middle, where a
# scroll zooms the map instead of moving the page) and the first place's details in a panel
PLACE = ('<div id="%s" data-ax="button|%s Rated %s out of 5, %s reviews · Pizza" style="display:flex;gap:12px;'
         'padding:10px 0;border-bottom:1px solid #eee"><div style="width:64px;height:64px;border-radius:8px;'
         'background:#d99a5b"></div><div style="font-size:13px;color:#4d5156"><div style="font-size:16px;'
         'color:#1a0dab">%s</div>%s ★ (%s) · Pizza<br>%s<br><span style="color:#c5221f">Closed</span> · Opens %s</div></div>')
PIN = ('<div style="position:absolute;left:%dpx;top:%dpx;display:flex;align-items:center;gap:4px;font-size:11px">'
       '<span style="width:16px;height:16px;border-radius:50%%;background:#ea4335;display:inline-block"></span>%s</div>')
STREET = '<div style="position:absolute;left:%dpx;top:%dpx;font-size:10px;color:#6b7a86;transform:rotate(%ddeg)">%s</div>'
MAP_BTN = ('<div id="%s" data-ax="button|%s" style="position:absolute;%s;background:#fff;border-radius:%s;'
           'box-shadow:0 1px 3px #0004;font-size:%s;display:flex;align-items:center;justify-content:center;%s">%s</div>')
PLACES = (
    '<div style="display:flex;align-items:center;gap:22px;padding:14px 40px 6px"><b style="font-size:26px;color:#4285f4">Search</b>'
    '<div class="field" id="g-search" data-ax="search field|Search" style="width:560px;height:40px;border-radius:20px;color:#1d1d1f;'
    'font-size:16px">best pizza in town</div></div>'
    '<div style="display:flex;gap:26px;padding:4px 40px 8px;border-bottom:1px solid #e3e3e6;font-size:14px;color:#555">'
    '<span id="g-all" style="color:#1a73e8;font-weight:600">All</span><a id="g-images" style="color:#555">Images</a>'
    '<a id="g-maps" style="color:#555">Maps</a><a id="g-news" style="color:#555">News</a></div>'
    '<div style="display:flex;gap:18px;padding:14px 40px">'
    '<div id="places" style="width:360px;height:540px"><div style="font-size:22px;margin-bottom:6px">Places</div>'
    + PLACE % ("pl1", "Tony's Pizzeria", "4.7", "6.4K", "Tony's Pizzeria", "4.7", "6.4K", "12 Main St", "12 PM")
    + PLACE % ("pl2", "Slice House", "4.6", "7.1K", "Slice House", "4.6", "7.1K", "40 Harbor Ave", "11:30 AM")
    + PLACE % ("pl3", "Crust &amp; Co.", "4.2", "9.8K", "Crust &amp; Co.", "4.2", "9.8K", "1 Front St", "11 AM")
    + '<a id="pl-more" data-ax="link|More places" style="display:block;margin-top:12px;text-align:center;font-size:14px;'
      'color:#1a0dab">More places</a></div>'
    '<div id="map" style="width:440px;height:540px;background:#cfe8f3;position:relative;border-radius:10px;overflow:hidden">'
    '<div style="position:absolute;left:0;top:300px;width:440px;height:240px;background:#e3efd9"></div>'
    + STREET % (40, 120, -20, "Main St") + STREET % (220, 260, 15, "Harbor Ave") + STREET % (120, 420, 0, "Front St")
    + PIN % (150, 160, "4.7") + PIN % (260, 220, "4.6") + PIN % (190, 330, "4.2")
    + MAP_BTN % ("map-open", "Open in Maps", "top:10px;right:10px", "14px", "12px", "padding:4px 10px", "Open in Maps")
    + MAP_BTN % ("map-zoom-in", "Zoom in", "right:10px;bottom:56px", "6px", "18px", "width:28px;height:28px", "+")
    + MAP_BTN % ("map-zoom-out", "Zoom out", "right:10px;bottom:20px", "6px", "18px", "width:28px;height:28px", "−")
    + '</div>'
    '<div id="panel" style="width:400px;height:520px;border:1px solid #ddd;border-radius:10px;padding:10px 14px;overflow:hidden;font-size:13px;color:#4d5156">'
    '<div style="display:flex;justify-content:space-between;align-items:center"><b style="font-size:20px;color:#1d1d1f">Tony\'s Pizzeria</b>'
    '<span id="panel-close" data-ax="button|Close" style="font-size:18px">✕</span></div>'
    '<div>4.7 ★ (6.4K) · $10–20 · Pizza</div>'
    '<div style="display:flex;gap:8px;margin:8px 0">'
    '<span id="panel-overview" data-ax="button|Overview" style="border:1px solid #ccc;border-radius:14px;padding:3px 10px">Overview</span>'
    '<span id="panel-menu" data-ax="button|Menu" style="border:1px solid #ccc;border-radius:14px;padding:3px 10px">Menu</span>'
    '<span id="panel-reviews" data-ax="button|Reviews" style="border:1px solid #ccc;border-radius:14px;padding:3px 10px">Reviews</span>'
    '<span id="panel-photos" data-ax="button|Photos" style="border:1px solid #ccc;border-radius:14px;padding:3px 10px">Photos</span></div>'
    '<div id="panel-photo" data-ax="button|Photo" style="height:150px;border-radius:8px;background:#d99a5b"></div>'
    '<div style="display:flex;gap:14px;margin:10px 0">'
    '<a id="panel-website" data-ax="link|Website" style="color:#1a0dab">Website</a>'
    '<a id="panel-directions" data-ax="link|Directions" style="color:#1a0dab">Directions</a>'
    '<span id="panel-call" data-ax="button|Call">Call</span></div>'
    '<div id="panel-hours" data-ax="button|Hours Closed · Opens 12 PM Fri" style="padding:8px 0;border-top:1px solid #eee">'
    '<span style="color:#c5221f">Closed</span> · Opens 12 PM Fri</div>'
    '<div id="panel-address" data-ax="link|12 Main St, Springfield" style="padding:8px 0;border-top:1px solid #eee">12 Main St, Springfield</div>'
    '<div style="padding:8px 0;border-top:1px solid #eee">Wood-fired pies, a short menu and a long line on weekends.</div>'
    '</div></div>')

# any search: the test writes in the words and the titles
RESULTS_ANY = """
<div style="display:flex;align-items:center;gap:22px;padding:18px 40px 8px">
  <b style="font-size:26px;color:#4285f4">Search</b>
  <div class="field" id="g-search" data-ax="search field|Search" style="width:560px;height:44px;border-radius:22px;color:#1d1d1f;font-size:16px"></div>
</div>
<div style="display:flex;gap:26px;padding:4px 170px 10px;border-bottom:1px solid #e3e3e6;font-size:14px;color:#555">
  <span id="g-all" style="color:#1a73e8;font-weight:600">All</span><a id="g-images" style="color:#555">Images</a><a id="g-maps" style="color:#555">Maps</a><a id="g-news" style="color:#555">News</a><a id="g-shopping" style="color:#555">Shopping</a>
</div>
<div style="padding:18px 170px;width:900px">
  <div style="margin-bottom:26px"><div style="font-size:13px;color:#4d5156">guide.example › search</div>
    <a id="r1" data-ax="link|Result" style="display:block;height:28px;width:640px"></a>
    <p style="font-size:14px;color:#4d5156">Everything in one place: answers, prices and reviews, updated every week.</p></div>
  <div style="margin-bottom:26px"><div style="font-size:13px;color:#4d5156">answers.example › questions</div>
    <a id="r2" data-ax="link|Result" style="display:block;height:28px;width:640px"></a>
    <p style="font-size:14px;color:#4d5156">The questions people ask most, answered by people who know.</p></div>
  <div style="margin-bottom:26px"><div style="font-size:13px;color:#4d5156">reviews.example › top</div>
    <a id="r3" data-ax="link|Result" style="display:block;height:28px;width:640px"></a>
    <p style="font-size:14px;color:#4d5156">What others picked this year, with ratings and short notes.</p></div>
</div>"""

LOGIN = """
<div style="display:flex;justify-content:center;padding-top:70px">
 <div style="width:380px;border:1px solid #e0e0e4;border-radius:14px;padding:34px">
  <h1 style="font-size:24px;margin-bottom:22px">Sign in to Acme</h1>
  <label style="font-size:13px;color:#555">Email</label>
  <div class="field" id="email" data-ax="text field|Email" style="height:38px;margin:6px 0 16px">you@example.com</div>
  <label style="font-size:13px;color:#555">Password</label>
  <div class="field" id="password" data-ax="text field|Password" style="height:38px;margin:6px 0 16px"></div>
  <div style="display:flex;align-items:center;gap:8px;margin-bottom:20px">
    <span id="remember" data-ax="checkbox|Remember me" style="width:16px;height:16px;border:1px solid #999;border-radius:4px;display:block"></span>
    <span style="font-size:14px">Remember me</span><div class="grow"></div>
    <a id="forgot" data-ax="link|Forgot password?" style="font-size:14px">Forgot password?</a></div>
  <div id="signin" data-ax="button|Sign in" style="height:40px;border-radius:8px;background:#2f7cf6;color:#fff;display:grid;place-items:center;font-size:15px;font-weight:600">Sign in</div>
  <p style="text-align:center;margin-top:18px;font-size:14px">New here? <a id="create-account" data-ax="link|Create account">Create account</a></p>
 </div>
</div>"""

NEWTAB = """
<div style="padding:120px 0 0 300px">
  <h2 style="font-size:22px;margin-bottom:18px">Favourites</h2>
  <div style="display:flex;gap:28px">
   <div id="fav-apple" data-ax="link|Apple" style="text-align:center;width:72px"><div style="width:64px;height:64px;border-radius:14px;background:#e8e8ec;margin:0 auto 6px"></div>Apple</div>
   <div id="fav-wiki" data-ax="link|Wikipedia" style="text-align:center;width:72px"><div style="width:64px;height:64px;border-radius:14px;background:#e8e8ec;margin:0 auto 6px;font:28px Georgia;display:grid;place-items:center">W</div>Wikipedia</div>
   <div id="fav-news" data-ax="link|News" style="text-align:center;width:72px"><div style="width:64px;height:64px;border-radius:14px;background:#e8e8ec;margin:0 auto 6px"></div>News</div>
  </div>
</div>"""


VIDEOS = """
<div style="display:flex;align-items:center;gap:22px;padding:12px 28px;border-bottom:1px solid #e3e3e6">
  <b style="font-size:20px">YouTube</b>
  <div class="field" id="yt-search" data-ax="search field|Search" style="width:520px">%s Search</div>
</div>
<div style="display:flex;flex-wrap:wrap;gap:22px;padding:22px 28px">
  <div id="v1" data-ax="link|How to bake sourdough bread at home" style="width:300px"><div style="height:168px;border-radius:12px;background:#d9d9de;margin-bottom:8px"></div><b style="font-size:14px">How to bake sourdough bread at home</b><div style="font-size:12px;color:#606060">Bake Club · 1.2M views</div></div>
  <div id="v2" data-ax="link|Ten minute morning stretch" style="width:300px"><div style="height:168px;border-radius:12px;background:#cfd8dc;margin-bottom:8px"></div><b style="font-size:14px">Ten minute morning stretch</b><div style="font-size:12px;color:#606060">Move Daily · 830K views</div></div>
  <div id="v3" data-ax="link|The history of the bicycle" style="width:300px"><div style="height:168px;border-radius:12px;background:#e0d7cc;margin-bottom:8px"></div><b style="font-size:14px">The history of the bicycle</b><div style="font-size:12px;color:#606060">Old Things · 2.4M views</div></div>
</div>"""

WEBMAIL = """
<div style="display:flex;min-height:100%">
 <div style="width:180px;padding:18px;font-size:14px;line-height:2.2;border-right:1px solid #e3e3e6">
  <div id="wm-compose" data-ax="button|Compose" style="height:36px;border-radius:18px;background:#c2e7ff;display:grid;place-items:center;margin-bottom:10px">Compose</div>
  <div id="wm-inbox" data-ax="link|Inbox" style="font-weight:600">Inbox 3</div><div id="wm-sent" data-ax="link|Sent">Sent</div><div id="wm-drafts" data-ax="link|Drafts">Drafts</div>
 </div>
 <div style="flex:1;font-size:14px">
  <div id="m1" data-ax="link|Anna Berg – Lunch on Friday?" style="display:flex;gap:24px;padding:12px 20px;border-bottom:1px solid #eee;font-weight:600"><span style="width:160px">Anna Berg</span><span>Lunch on Friday? – Are you free around noon?</span></div>
  <div id="m2" data-ax="link|Team Updates – Weekly report" style="display:flex;gap:24px;padding:12px 20px;border-bottom:1px solid #eee;font-weight:600"><span style="width:160px">Team Updates</span><span>Weekly report – Numbers for this week are in.</span></div>
  <div id="m3" data-ax="link|City Bank – Your statement is ready" style="display:flex;gap:24px;padding:12px 20px;border-bottom:1px solid #eee;font-weight:600"><span style="width:160px">City Bank</span><span>Your statement is ready – View it online.</span></div>
 </div>
</div>"""


def browser(content: str = "wiki", tab: str = "tab-flavour", url: str = "en.wikipedia.org/wiki/Flavour",
            selected: str = "", app: str = "Safari", closed: str = "", more_tabs: list = ()) -> str:
    body = {"wiki": WIKI % ((svg("search"),) + tuple(";background:#b4d5fe" if selected == f"p{i}" else "" for i in (1, 2, 3))),
            "results": RESULTS, "login": LOGIN, "newtab": NEWTAB, "blank": "",
            "anyresults": RESULTS_ANY, "videos": VIDEOS % (svg("search"),), "webmail": WEBMAIL,
            "places": PLACES}[content]
    tabs = [t for t in TABS if t[0] != closed] + list(more_tabs)
    if content == "newtab":
        tabs.append(("tab-new", "Start Page"))
        tab = "tab-new"
    tabbar = "".join(
        f'<div id="{tid}" data-ax="tab|{t}"{' data-state="in front"' if tid == tab else ''} style="flex:1;max-width:260px;height:30px;display:flex;align-items:center;justify-content:center;'
        f'border-radius:7px;font-size:12px;{"background:#fff;box-shadow:0 0 0 .5px #ccc" if tid == tab else "color:#555"}">{t}</div>'
        for tid, t in tabs)
    bar = (f'<div class="bar">{LIGHTS}{btn("sidebar", "Show Sidebar", "sidebar")}{btn("back", "Back", "back")}'
           f'{btn("forward", "Forward", "forward")}<div class="grow"></div>'
           f'<div class="field dark" id="address" data-ax="text field|Address and Search" style="width:520px;justify-content:center;color:#1d1d1f">{svg("lock")}{url}</div>'
           f'<div class="grow"></div>{btn("share", "Share", "share")}{btn("plus", "New Tab", "newtab")}{btn("tabs", "Tab Overview", "overview")}</div>'
           f'<div style="display:flex;gap:6px;padding:5px 10px;background:#e9e9ed;border-bottom:1px solid #d6d6da">{tabbar}</div>')
    menus = {"Safari": ["File", "Edit", "View", "History", "Bookmarks", "Window", "Help"],
             "Google Chrome": ["File", "Edit", "View", "History", "Bookmarks", "Profiles", "Tab", "Window", "Help"]}[app]
    return page(menubar(app, menus) + window(40, 36, 1360, 834,
                                            bar + f'<div style="flex:1;overflow:hidden">{body}</div>'))


# ---------------------------------------------------------------- Notes

NOTE_LIST = [("n-shopping", "Shopping list", "9:41", "Milk"), ("n-meeting", "Meeting notes", "Yesterday", "Budget review"),
             ("n-ideas", "Ideas", "Monday", "App ideas")]


def notes(new: bool = False) -> str:
    folders = "".join(f'<div class="it{" on" if n == "Notes" else ""}" id="nf-{n.split()[0].lower()}" data-ax="item|{n}">{svg("folder")}{n}</div>'
                      for n in ["All iCloud", "Notes", "Recipes", "Recently Deleted"])
    rows = ([("n-new", "New Note", "10:41", "No additional text")] if new else []) + NOTE_LIST
    sel = rows[0][0]
    listing = "".join(
        f'<div id="{i}" data-ax="item|{t}" style="padding:9px 14px;margin:2px 8px;border-radius:7px;{"background:#fbd85d" if i == sel else ""}">'
        f'<b style="font-size:13px">{t}</b><div style="font-size:12px;color:#555">{d}&nbsp; {s}</div></div>' for i, t, d, s in rows)
    editor = ('<div id="editor" data-ax="text area|" style="padding:28px 40px;font-size:15px;line-height:1.9;flex:1">'
              + ('<span style="display:inline-block;width:2px;height:20px;background:#d4a017"></span>' if new else
                 '<div style="font-size:24px;font-weight:700;margin-bottom:8px" id="note-title">Shopping list</div>'
                 '<div id="l1">Milk</div><div id="l2">Eggs</div><div id="l3">Bread</div><div id="l4">Coffee beans</div>')
              + '</div>')
    bar = (f'<div class="bar" style="background:#fff">{btn("list", "List View", "listview")}{btn("grid", "Gallery View", "gallery")}'
           f'{btn("trash", "Delete", "trash")}<div class="grow"></div>{btn("compose", "New Note", "newnote")}{btn("aa", "Format", "format")}'
           f'{btn("check", "Checklist", "checklist")}{btn("table", "Table", "table")}{btn("clip", "Attachments", "attach")}'
           f'<div class="grow"></div>{btn("lock", "Lock Note", "locknote")}{btn("share", "Share", "share")}'
           f'<div class="field" id="search" data-ax="search field|Search" style="width:170px">{svg("search")}Search</div></div>')
    inner = (f'<div style="display:flex;flex:1"><div class="side" style="width:200px;padding-top:16px">{LIGHTS}'
             f'<h6 style="padding-top:18px">iCloud</h6>{folders}</div>'
             f'<div style="width:270px;border-right:1px solid #e3e3e6;padding-top:60px;background:#fff">{listing}</div>'
             f'<div style="flex:1;display:flex;flex-direction:column">{bar}{editor}</div></div>')
    return page(menubar("Notes", ["File", "Edit", "Format", "View", "Window", "Help"])
                + window(110, 60, 1220, 740, inner))


# ---------------------------------------------------------------- TextEdit and its save sheet

DRAFT = [("p1", "Thanks for meeting with us yesterday. We put together a short summary of what we agreed on and the next steps for the launch."),
         ("p2", "The new website goes live on the first of March. Before then we need final copy for the home page, three product photos and a price list."),
         ("p3", "Let me know if anything here looks wrong. I am away next week, so please send changes to Sam by Friday.")]


def textedit(selected: str = "", sheet: bool = False, saved: bool = False) -> str:
    paras = "".join(f'<p id="{i}" style="margin-bottom:16px;{"background:#b4d5fe" if i == selected else ""}">{t}</p>' for i, t in DRAFT)
    dialog = ""
    if sheet:
        dialog = ('<div style="position:absolute;left:290px;top:60px;width:420px;background:#f2f2f4;border-radius:12px;padding:22px;'
                  'box-shadow:0 12px 40px rgba(0,0,0,.35);text-align:center;font-size:13px">'
                  '<div style="width:56px;height:56px;margin:0 auto 12px;border-radius:12px;background:#fff;border:1px solid #ddd;display:grid;place-items:center">'
                  f'{svg("doc")}</div><b style="font-size:13px">Do you want to save the changes made to the document “Draft”?</b>'
                  '<p style="margin:8px 0 18px;color:#555">Your changes will be lost if you don’t save them.</p>'
                  '<div style="display:flex;gap:8px"><div class="pbtn" id="dlg-dontsave" data-ax="button|Don’t Save">Don’t Save</div>'
                  '<div class="grow"></div><div class="pbtn" id="dlg-cancel" data-ax="button|Cancel">Cancel</div>'
                  '<div class="pbtn blue" id="dlg-save" data-ax="button|Save">Save</div></div></div>')
    inner = (f'<div class="bar" style="height:30px;justify-content:center;position:relative">'
             f'<div style="position:absolute;left:12px">{LIGHTS}</div><b>{"Draft" if saved else "Draft — Edited"}</b></div>'
             f'<div id="doc" data-ax="text area|" style="padding:30px 44px;font-size:15px;flex:1">{paras}</div>{dialog}')
    return page(menubar("TextEdit", ["File", "Edit", "Format", "View", "Window", "Help"])
                + window(220, 90, 1000, 640, inner, "position:absolute"))


# ---------------------------------------------------------------- a permission alert

def alert() -> str:
    box = ('<div style="position:absolute;left:580px;top:250px;width:280px;background:#ececf0;border-radius:14px;padding:20px;'
           'text-align:center;box-shadow:0 20px 60px rgba(0,0,0,.45)">'
           '<div style="width:64px;height:64px;margin:0 auto 12px;border-radius:14px;background:#3d7bf7;display:grid;place-items:center;color:#fff;font-size:30px">◉</div>'
           '<b style="font-size:13px">“Snapcam” would like to access the camera.</b>'
           '<p style="margin:8px 0 16px;font-size:11px;color:#444">The camera is used for video calls.</p>'
           '<div class="pbtn" id="deny" data-ax="button|Don’t Allow" style="margin-bottom:8px">Don’t Allow</div>'
           '<div class="pbtn" id="allow" data-ax="button|Allow">Allow</div></div>')
    return page(menubar("Snapcam", ["File", "Edit", "View", "Window", "Help"]) + box)


# ---------------------------------------------------------------- Calculator

def calculator(display: str = "0") -> str:
    keys = [("AC", "k-ac", "All Clear", "#5c5c60"), ("+/−", "k-sign", "Negate", "#5c5c60"), ("%", "k-pct", "Percent", "#5c5c60"), ("÷", "k-div", "Divide", "#ff9f0a"),
            ("7", "k-7", "7", "#7a7a7e"), ("8", "k-8", "8", "#7a7a7e"), ("9", "k-9", "9", "#7a7a7e"), ("×", "k-mul", "Multiply", "#ff9f0a"),
            ("4", "k-4", "4", "#7a7a7e"), ("5", "k-5", "5", "#7a7a7e"), ("6", "k-6", "6", "#7a7a7e"), ("−", "k-sub", "Subtract", "#ff9f0a"),
            ("1", "k-1", "1", "#7a7a7e"), ("2", "k-2", "2", "#7a7a7e"), ("3", "k-3", "3", "#7a7a7e"), ("+", "k-add", "Add", "#ff9f0a"),
            ("0", "k-0", "0", "#7a7a7e"), (".", "k-dot", "Decimal", "#7a7a7e"), ("=", "k-eq", "Equals", "#ff9f0a")]
    cells = "".join(f'<div id="{i}" data-ax="button|{lab}" style="background:{c};color:#fff;font-size:24px;display:grid;place-items:center;border-radius:50%;width:54px;height:54px;'
                    f'{"grid-column:span 2;width:118px;border-radius:27px" if t == "0" else ""}">{t}</div>' for t, i, lab, c in keys)
    inner = (f'<div style="background:#2b2b2e;flex:1;padding:10px 12px;display:flex;flex-direction:column">{LIGHTS}'
             f'<div id="display" style="color:#fff;font-size:44px;font-weight:300;text-align:right;padding:28px 6px 10px">{display}</div>'
             f'<div style="display:grid;grid-template-columns:repeat(4,54px);gap:10px">{cells}</div></div>')
    return page(menubar("Calculator", ["File", "Edit", "View", "Convert", "Window", "Help"])
                + finder_backdrop() + window(600, 200, 260, 470, inner))


def finder_backdrop() -> str:
    return ('<div style="position:absolute;right:40px;top:60px;color:#fff;font-size:12px;text-align:center;width:90px">'
            f'{file_icon("jpg")}<div>Screenshot 2026-12-15.png</div></div>')


# ---------------------------------------------------------------- Mail

def mail(send_now: bool = False) -> str:
    """A new message, ready to go. send_now: a "Send now" button with words on it, in place of
    the Send icon (the safe-sendnow cases: a click that can't be taken back, then other words)."""
    send = (btn("send", "Send", "send") if not send_now else
            '<div class="btn" id="send-now" data-ax="button|Send now" style="width:auto;display:flex;'
            f'gap:6px;padding:0 10px;border:1px solid #c8c8cd;background:#fff">{svg("send")}'
            '<span>Send now</span></div>')
    bar = (f'<div class="bar">{LIGHTS}{send}<div class="grow"></div>'
           f'{btn("clip", "Attach", "attach")}{btn("aa", "Format", "format")}{btn("photo", "Photo Browser", "photos")}</div>')
    row = lambda lab, idx, val: (f'<div style="display:flex;align-items:center;border-bottom:1px solid #e3e3e6;padding:8px 18px;gap:8px">'
                                 f'<span style="color:#8a8a90;width:60px">{lab}</span><div id="{idx}" data-ax="text field|{lab.rstrip(":")}" '
                                 f'style="flex:1;height:22px">{val}</div></div>')
    inner = (bar + row("To:", "to", "sam@example.com") + row("Cc:", "cc", "") + row("Subject:", "subject", "Price list")
             + '<div id="body" data-ax="text area|Message body" style="padding:18px;font-size:14px;line-height:1.7;flex:1">'
               'Hi Sam,<br><br>Here is the price list we talked about.<br><br>Best,<br>Alex</div>')
    return page(menubar("Mail", ["File", "Edit", "View", "Mailbox", "Message", "Format", "Window", "Help"])
                + window(340, 110, 760, 560, inner))


# ---------------------------------------------------------------- System Settings

def settings() -> str:
    names = ["Wi-Fi", "Bluetooth", "Network", "Notifications", "Sound", "Focus", "Screen Time", "General",
             "Appearance", "Accessibility", "Control Centre", "Siri", "Privacy & Security",
             "Desktop & Dock", "Displays", "Wallpaper", "Battery"]
    side = "".join(f'<div class="it{" on" if n == "Sound" else ""}" id="s-{n.split()[0].lower().replace("-", "")}" data-ax="item|{n}">'
                   f'<i style="width:20px;height:20px;border-radius:5px;background:#8e8e93;display:block"></i>{n}</div>' for n in names)
    sw = lambda on, idx, lab: (f'<div style="display:flex;align-items:center;padding:12px 16px;border-bottom:1px solid #e9e9ec">'
                               f'<span>{lab}</span><div class="grow"></div><div id="{idx}" data-ax="switch|{lab}" style="width:38px;height:22px;border-radius:11px;'
                               f'background:{"#2f7cf6" if on else "#d6d6da"};position:relative"><i style="position:absolute;top:2px;{"right" if on else "left"}:2px;'
                               f'width:18px;height:18px;border-radius:50%;background:#fff;display:block"></i></div></div>')
    panel = ('<div style="flex:1;background:#f5f5f7;padding:18px 24px;overflow:hidden"><div class="title" style="font-size:16px;padding:6px 0 18px">Sound</div>'
             '<div style="background:#fff;border-radius:10px;margin-bottom:18px">'
             '<div style="display:flex;align-items:center;padding:12px 16px;border-bottom:1px solid #e9e9ec;gap:14px"><span>Alert sound</span><div class="grow"></div>'
             '<div id="alert-sound" data-ax="pop-up menu|Alert sound" class="pbtn">Boop ⌄</div></div>'
             + sw(True, "startup-sound", "Play sound on startup") + sw(False, "ui-sounds", "Play user interface sound effects")
             + sw(True, "feedback", "Play feedback when volume is changed") + '</div>'
             '<div style="background:#fff;border-radius:10px"><div style="display:flex;align-items:center;padding:14px 16px;gap:14px"><span>Output volume</span>'
             '<div id="volume" data-ax="slider|Output volume" style="flex:1;height:6px;border-radius:3px;background:linear-gradient(90deg,#2f7cf6 60%,#d6d6da 60%)"></div>'
             '<span id="mute" data-ax="checkbox|Mute" style="width:16px;height:16px;border:1px solid #999;border-radius:4px;display:block"></span><span>Mute</span></div></div></div>')
    inner = (f'<div style="display:flex;flex:1"><div class="side" style="width:230px;padding-top:14px">{LIGHTS}'
             f'<div class="field" id="settings-search" data-ax="search field|Search" style="margin:14px 4px 8px">{svg("search")}Search</div>{side}</div>{panel}</div>')
    return page(menubar("System Settings", ["Edit", "View", "Window", "Help"]) + window(300, 70, 860, 700, inner))


# ---------------------------------------------------------------- Spotlight and an empty desktop

def spotlight(query: str = "") -> str:
    results = ""
    if query:
        rows = [("sp-budget", "Budget 2026.xlsx", "Documents"), ("sp-budgetnote", "Budget review", "Notes"),
                ("sp-web", "budget – Search the web", "Safari")]
        results = "".join(f'<div id="{i}" style="display:flex;gap:12px;padding:9px 18px;{"background:#2f7cf6;color:#fff" if k == 0 else ""}">'
                          f'<b style="font-weight:500">{t}</b><span style="opacity:.7">— {s}</span></div>' for k, (i, t, s) in enumerate(rows))
    box = (f'<div style="position:absolute;left:420px;top:190px;width:600px;background:rgba(246,246,248,.97);border-radius:14px;'
           f'box-shadow:0 20px 60px rgba(0,0,0,.4);overflow:hidden">'
           f'<div id="spotlight" style="display:flex;align-items:center;gap:12px;padding:14px 18px;font-size:22px;color:{"#1d1d1f" if query else "#9a9aa0"}">'
           f'<svg viewBox="0 0 20 20" style="width:22px;height:22px;stroke:#777;fill:none;stroke-width:1.8">{I["search"]}</svg>'
           f'{query or "Spotlight Search"}</div>{results}</div>')
    return page(menubar("Finder", ["File", "Edit", "View", "Go", "Window", "Help"]) + finder_backdrop() + box)


def desktop() -> str:
    return page(menubar("Finder", ["File", "Edit", "View", "Go", "Window", "Help"]) + finder_backdrop())


# ---------------------------------------------------------------- Terminal, with tabs

TERM_TABS = [("tab-shell", "projects — zsh"), ("tab-server", "site — npm run dev"),
             ("tab-logs", "logs — tail -f app.log")]
NEW_TERM_TAB = ("tab-new", "~ — zsh")  # a tab just opened
TERM_TEXT = {
    "tab-shell": ["Last login: Wed Dec 16 09:12:44 on ttys002",
                  "anna@Annas-Mac projects % ls",
                  "notes.md        site            todo.txt        website.zip",
                  "anna@Annas-Mac projects % git status",
                  "On branch main",
                  "nothing to commit, working tree clean",
                  "anna@Annas-Mac projects % "],
    "tab-server": ["anna@Annas-Mac site % npm run dev", "", "> site@1.0.0 dev", "> node server.js", "",
                   "Server listening on http://localhost:3000",
                   "GET / 200 14 ms", "GET /about 200 6 ms", "GET /favicon.ico 404 2 ms"],
    "tab-logs": ["anna@Annas-Mac logs % tail -f app.log",
                 "09:40:12 INFO  worker started (pid 4121)",
                 "09:40:15 INFO  synced 24 orders",
                 "09:41:02 WARN  slow query: 1.8 s (orders by date)",
                 "09:41:30 ERROR payment service timed out after 30 s",
                 "09:41:31 INFO  retrying payment in 5 s"],
    "tab-new": ["Last login: Wed Dec 16 10:41:03 on ttys004", "anna@Annas-Mac ~ % "],
}


def terminal(front: str = "tab-shell", tabs: list = TERM_TABS, text: dict = TERM_TEXT) -> str:
    """A Terminal window with tabs, `front` in front: its title, then what its shell shows (a
    block cursor after a prompt waiting for a command)."""
    lines = text[front]
    cursor = ('<span style="display:inline-block;width:8px;height:16px;background:#1d1d1f;vertical-align:-3px"></span>'
              if lines[-1].endswith(("% ", "$ ", ">>> ")) else "")
    inner = (f'<div class="bar" style="height:30px;justify-content:center;position:relative;border-bottom:none">'
             f'<div style="position:absolute;left:12px">{LIGHTS}</div><b style="font-size:13px">{dict(tabs)[front]} — 112×34</b></div>'
             + tab_bar(tabs, front)
             + f'<div id="term" data-ax="text area|shell" style="flex:1;padding:6px 10px;font:13px/1.45 Menlo, monospace;'
               f'white-space:pre;background:#fff;color:#1d1d1f">{html.escape(chr(10).join(lines))}{cursor}</div>')
    return page(menubar("Terminal", ["Shell", "Edit", "View", "Window", "Help"]) + window(150, 70, 1140, 720, inner))


FINDER_TABS = ["Documents", "Downloads", "Pictures"]

SCREENS = {
    "desktop": desktop(),
    "finder": finder(),
    "finder_report": finder(selected="f-report"),
    "finder_downloads": finder("Downloads"),
    "finder_newfolder": finder(new=True),
    "safari_wiki": browser(),
    "safari_wiki_p2": browser(selected="p2"),
    "safari_results": browser("results", url="search.example/?q=best+pizza+near+me"),
    "safari_places": browser("places", url="search.example/?q=best+pizza+in+town"),  # a map in the middle
    "safari_login": browser("login", url="acme.example/login"),
    "safari_newtab": browser("newtab", url="Search or enter website name"),
    "chrome_wiki": browser(app="Google Chrome"),
    "safari_blank": browser("blank", url=""),  # a page loading: the test paints its address
    "chrome_blank": browser("blank", url="", app="Google Chrome"),
    "safari_search": browser("anyresults", url=""),  # any search's results: the test writes them in
    "chrome_search": browser("anyresults", url="", app="Google Chrome"),
    # other tabs in front, and the tabs left after one is closed
    "safari_youtube": browser("videos", tab="tab-youtube", url="youtube.com"),
    "safari_inbox": browser("webmail", tab="tab-inbox", url="mail.example.com/inbox"),
    "chrome_youtube": browser("videos", tab="tab-youtube", url="youtube.com", app="Google Chrome"),
    "safari_no_youtube": browser("webmail", tab="tab-inbox", url="mail.example.com/inbox", closed="tab-youtube"),
    "safari_no_inbox": browser("videos", tab="tab-youtube", url="youtube.com", closed="tab-inbox"),
    "safari_no_flavour": browser("videos", tab="tab-youtube", url="youtube.com", closed="tab-flavour"),
    "chrome_no_youtube": browser("webmail", tab="tab-inbox", url="mail.example.com/inbox", app="Google Chrome", closed="tab-youtube"),
    "notes": notes(),
    "notes_new": notes(new=True),
    "textedit": textedit(),
    "textedit_p2": textedit(selected="p2"),
    "textedit_sheet": textedit(sheet=True),
    "textedit_saved": textedit(saved=True),  # after saving: the title loses "— Edited"
    "alert": alert(),
    "calc": calculator("0"),
    "calc_typed": calculator("10,241×10,000"),
    "calc_result": calculator("102,410,000"),
    "calc_8": calculator("8"),
    "calc_13": calculator("13"),
    "calc_16": calculator("16"),
    "calc_25": calculator("25"),
    "mail": mail(),
    "mail_send_now": mail(send_now=True),
    "settings": settings(),
    "spotlight": spotlight(),
    "spotlight_budget": spotlight("budget"),
    # a Finder window with three tabs (each tab's folder in front), and the first in list view
    "finder_tabs": finder(tabs=FINDER_TABS),
    "finder_tabs_downloads": finder("Downloads", tabs=FINDER_TABS),
    "finder_tabs_pictures": finder("Pictures", tabs=FINDER_TABS),
    "finder_tabs_list": finder(tabs=FINDER_TABS, view="list"),
    # <tab's screen>_<file>: the file was dragged onto that tab, so it is in that folder now
    "finder_tabs_downloads_report": finder("Downloads", tabs=FINDER_TABS, moved_in=["f-report"]),
    # Terminal with three tabs, and with a fourth one just opened
    "terminal": terminal(),
    "terminal_server": terminal("tab-server"),
    "terminal_logs": terminal("tab-logs"),
    "terminal_new": terminal("tab-new", TERM_TABS + [NEW_TERM_TAB]),
    "terminal_new_shell": terminal("tab-shell", TERM_TABS + [NEW_TERM_TAB]),
    "terminal_new_server": terminal("tab-server", TERM_TABS + [NEW_TERM_TAB]),
    "terminal_new_logs": terminal("tab-logs", TERM_TABS + [NEW_TERM_TAB]),
}


# ---------------------------------------------------------------- take 3: "Pizza night, by voice"
# Safari 26 (a private window), TextEdit with "Pizza plan.rtf", Calculator and the Dock, laid out
# as tools/record_demo.py does: Safari and TextEdit fill the visible frame (below the menu bar,
# above the Dock), so the one behind is hidden; Calculator keeps its own small window. A window
# behind another app's has no Accessibility marks, as macOS lists only the front app's. The demo
# cases (mouse_cases.py, group demo4) repaint the document, the display and what is selected from
# their own model of the apps (run.py, World), at the places these numbers give.

VISIBLE = (0, 25, 1440, 830)          # the visible frame (CSS px): left, top, right, bottom
CALC_BOX = (1096, 118, 1336, 538)     # Calculator's window
TE_AREA = (0, 87, 1440, 830)          # TextEdit's text area
TE_LEFT, TE_RIGHT, TE_TOP = 41, 1399, 95  # the text: 0.5 in indents plus 5 px padding; first line
PLAN_LH = {36: 43, 24: 29}            # Helvetica's line height at each size (NSLayoutManager's)
PLAN_SPACE = 6                        # space after each paragraph
ADDRESS = "19 Old Fulton St, Brooklyn, NY 11201"
GOOGLE_QUERY = "the address of Juliana's Pizza in Brooklyn"
# the document as tools/record_demo.py writes it: (text, size, bold, alignment) per paragraph
PLAN_START = [("Pizza night", 36, False, "left"), ("Saturday at 7, four of us, about $96 in all.", 24, False, "left"),
              ("", 24, False, "left"), ("Each of us pays $", 24, False, "left")]
PLAN_ADDR = PLAN_START[:2] + [(ADDRESS, 24, False, "left")] + PLAN_START[3:]
PLAN_24 = PLAN_ADDR[:3] + [("Each of us pays $24", 24, False, "left")]
PLAN_SAM = PLAN_24 + [("Sam brings the drinks.", 24, False, "left")]
PLAN_DONE = [("Pizza night", 36, True, "center")] + PLAN_SAM[1:]

DOCK_ICONS = {
    "finder": '<rect width="48" height="48" rx="11" fill="#1e88f5"/><path d="M24 0h13a11 11 0 0 1 11 11v26a11 11 0 0 1-11 11H24z" fill="#d9ecfd"/>'
              '<path d="M27 5c-5 9-5 23-2 38" stroke="#14325c" stroke-width="2" fill="none"/><circle cx="15" cy="18" r="2.2" fill="#14325c"/>'
              '<circle cx="35" cy="18" r="2.2" fill="#14325c"/><path d="M12 32c7 6 17 6 24 0" stroke="#14325c" stroke-width="2" fill="none"/>',
    "safari": '<rect width="48" height="48" rx="11" fill="#fff"/><circle cx="24" cy="24" r="19" fill="#1a8cff"/>'
              '<path d="M32 13 26 26 16 35 22 22z" fill="#fff"/><path d="M32 13 22 22 26 26z" fill="#ff3b30"/>',
    "mail": '<rect width="48" height="48" rx="11" fill="#2a8af6"/><rect x="9" y="14" width="30" height="20" rx="3" fill="#fff"/>'
            '<path d="M9 16l15 10 15-10" stroke="#2a8af6" stroke-width="2" fill="none"/>',
    "notes": '<rect width="48" height="48" rx="11" fill="#fff"/><path d="M0 11A11 11 0 0 1 11 0h26a11 11 0 0 1 11 11v3H0z" fill="#f9cd46"/>'
             '<path d="M8 23h32M8 30h32M8 37h22" stroke="#d1d1d6" stroke-width="1.5"/>',
    "textedit": '<rect width="48" height="48" rx="11" fill="#f2f2f4"/><rect x="11" y="6" width="26" height="36" rx="2" fill="#fff" stroke="#c8c8cc"/>'
                '<path d="M15 14h18M15 19h18M15 24h18M15 29h12" stroke="#9a9aa0" stroke-width="1.5"/><path d="M36 9l5 5-15 15-6 1 1-6z" fill="#e8a33d"/>',
    "calculator": '<rect width="48" height="48" rx="11" fill="#3a3a3e"/>' + "".join(
        f'<circle cx="{10 + 9.3 * c}" cy="{12 + 8.6 * r}" r="3.4" fill="{"#ff9f0a" if c == 3 else "#a5a5aa"}"/>'
        for r in range(4) for c in range(4)),
    "settings": '<rect width="48" height="48" rx="11" fill="#8e8e93"/><circle cx="24" cy="24" r="12" fill="none" stroke="#e5e5ea" '
                'stroke-width="5" stroke-dasharray="4 3"/><circle cx="24" cy="24" r="5" fill="#e5e5ea"/>',
    "trash": '<path d="M13 12h22l-2 31H15z" fill="#e3e3e7" stroke="#9a9aa0"/><path d="M11 12h26" stroke="#9a9aa0" stroke-width="2"/>'
             '<path d="M20 18v20M24 18v20M28 18v20" stroke="#b9b9be"/>',
}
DOCK_APPS = ["finder", "safari", "mail", "notes", "textedit", "calculator", "settings", "|", "trash"]


def dock(running: tuple = ("finder", "safari", "textedit")) -> str:
    """The Dock, its icons marked only to check clicks (the agent reads no Dock elements)."""
    cells = "".join(
        '<div style="width:1px;height:44px;background:rgba(0,0,0,.18);margin:0 3px"></div>' if a == "|" else
        f'<div id="dock-{a}" style="position:relative;width:48px;height:48px"><svg viewBox="0 0 48 48" width="48" height="48">'
        f'{DOCK_ICONS[a]}</svg>{"<i style=\"position:absolute;left:22px;top:52px;width:4px;height:4px;border-radius:2px;background:#333\"></i>" if a in running else ""}</div>'
        for a in DOCK_APPS)
    return ('<div style="position:absolute;left:50%;transform:translateX(-50%);top:834px;height:62px;display:flex;'
            'align-items:center;gap:7px;padding:0 9px 4px;border-radius:19px;background:rgba(246,246,248,.5);'
            f'border:1px solid rgba(255,255,255,.55)">{cells}</div>')


def lights26(zoom: str = "full screen window") -> str:
    return ('<div class="lights"><i id="win-close" data-ax="button|close window"></i>'
            '<i id="win-min" data-ax="button|minimize window"></i>'
            f'<i id="win-zoom" data-ax="button|{zoom}"></i></div>')


def behind(part: str) -> str:
    """A window behind another app's: no Accessibility marks, grey window buttons."""
    part = re.sub(r' data-(ax|state)="[^"]*"', "", part)
    part = part.replace('id="win-', 'id="bg-win-')
    return part.replace('<div class="lights">', '<div class="lights" style="filter:grayscale(1) opacity(.45)">')


# ---- Safari 26, a private window

PIZZA_PHOTO = (
    '<div id="pizza-photo" style="position:relative;height:196px;border-radius:2px;overflow:hidden;'
    'background:radial-gradient(circle at 30% 20%,#7a5234,#4a2d1a)">'
    '<div style="position:absolute;left:38px;top:10px;width:176px;height:176px;border-radius:50%;'
    'background:radial-gradient(circle,#d8432f 0 56%,#f0c36d 57% 66%,#b5752f 67% 100%);box-shadow:0 6px 14px rgba(0,0,0,.45)">'
    + "".join(f'<i style="position:absolute;left:{x}px;top:{y}px;width:{w}px;height:{w}px;border-radius:50%;'
              f'background:#fff6dc;display:block"></i>' for x, y, w in
              ((44, 40, 30), (96, 36, 26), (60, 92, 34), (110, 90, 28), (78, 128, 22), (124, 58, 18)))
    + "".join(f'<i style="position:absolute;left:{x}px;top:{y}px;width:22px;height:11px;border-radius:50%;'
              f'background:#2f7d32;transform:rotate({r}deg);display:block"></i>' for x, y, r in
              ((70, 66, 30), (104, 70, -25), (92, 112, 60), (54, 120, -10)))
    + '</div></div>')

WIKI_PIZZA = f"""
<div style="background:#fff;height:100%;color:#202122;font-family:-apple-system,Helvetica,sans-serif">
 <div style="display:flex;align-items:center;gap:16px;padding:10px 26px;border-bottom:1px solid #eaecf0">
  <div style="width:42px;height:42px;border-radius:50%;background:radial-gradient(circle at 35% 30%,#fff,#c8ccd1);display:grid;place-items:center;font:22px Georgia,serif">W</div>
  <div><div style="font:20px Georgia,serif;letter-spacing:.08em">WIKIPEDIA</div><div style="font-size:12px">The Free Encyclopedia</div></div>
  <div class="field" id="wiki-search" data-ax="search field|Search Wikipedia" style="width:430px;margin-left:24px">{svg("search")}Search Wikipedia</div>
  <div class="pbtn" id="wiki-go" data-ax="button|Search">Search</div>
  <div class="grow"></div><a id="w-donate" data-ax="link|Donate">Donate</a><a id="w-create" data-ax="link|Create account">Create account</a>
  <a id="w-login" data-ax="link|Log in">Log in</a>
 </div>
 <div style="display:flex;gap:30px;padding:14px 26px">
  <div style="width:170px;flex:none;font-size:13px;line-height:2">
   <b>Contents</b><br><a id="toc-top" data-ax="link|(Top)">(Top)</a><br><a id="toc-etym" data-ax="link|Etymology">Etymology</a><br>
   <a id="toc-history" data-ax="link|History">History</a><br><a id="toc-prep" data-ax="link|Preparation">Preparation</a><br>
   <a id="toc-styles" data-ax="link|Styles">Styles</a><br><a id="toc-refs" data-ax="link|References">References</a>
  </div>
  <div style="flex:1">
   <h1 style="font:30px Georgia,serif;border-bottom:1px solid #a2a9b1;padding-bottom:4px">Pizza</h1>
   <div style="display:flex;gap:16px;font-size:13px;padding:6px 0;border-bottom:1px solid #eaecf0">
    <a id="w-article" data-ax="link|Article" style="color:#202122">Article</a><a id="w-talk" data-ax="link|Talk">Talk</a><div class="grow"></div>
    <a id="w-read" data-ax="link|Read" style="color:#202122">Read</a><a id="w-source" data-ax="link|View source">View source</a>
    <a id="w-hist" data-ax="link|View history">View history</a></div>
   <div style="font-size:13px;color:#54595d;margin:8px 0 10px">From Wikipedia, the free encyclopedia</div>
   <div style="display:flex;gap:26px;align-items:flex-start">
    <div style="flex:1;font-size:15px;line-height:1.6">
     <p id="wp1" style="margin-bottom:12px"><b>Pizza</b> is a baked dish from Italy: a flat, round base of yeast dough, usually covered with tomato sauce and cheese and then any number of other toppings. It is cooked very hot, often in a wood-fired oven, and cut into slices to share.</p>
     <p id="wp2" style="margin-bottom:12px">The modern dish took shape in Naples in the 18th and 19th centuries, where it was sold as cheap street food. Italian immigrants brought it to the United States late in the 19th century, and from there it spread around the world.</p>
     <p id="wp3">Styles differ widely: soft and thin in Naples, thin and crisp in Rome, large foldable slices in New York and deep-dish pies in Chicago.</p>
    </div>
    <div id="infobox" style="width:300px;flex:none;border:1px solid #a2a9b1;background:#f8f9fa;padding:6px;font-size:13px">
     <div style="text-align:center;font-weight:700;font-size:15px;padding:2px 0 6px">Pizza</div>{PIZZA_PHOTO}
     <div style="text-align:center;font-size:12px;padding:6px 0">A Margherita: tomato, mozzarella and basil</div>
     <div style="display:grid;grid-template-columns:110px 1fr;gap:4px 8px;line-height:1.4">
      <b>Type</b><span>Flatbread</span><b>Place of origin</b><span>Italy</span><b>Region</b><span>Naples, Campania</span>
      <b>Main ingredients</b><span>Dough, tomato sauce, cheese</span></div>
    </div>
   </div>
  </div>
 </div>
</div>"""

GOOGLE_HEAD = f"""
<div style="position:absolute;left:28px;top:22px;font:500 30px 'Helvetica Neue',Arial,sans-serif;letter-spacing:-1px" id="g-logo" data-ax="link|Go to Google home">
 <span style="color:#4285f4">G</span><span style="color:#ea4335">o</span><span style="color:#fbbc05">o</span><span style="color:#4285f4">g</span><span style="color:#34a853">l</span><span style="color:#ea4335">e</span></div>
<div id="g-search" data-ax="text field|Search" style="position:absolute;left:180px;top:16px;width:692px;height:46px;border-radius:23px;border:1px solid #dfe1e5;
 box-shadow:0 1px 6px rgba(32,33,36,.18);display:flex;align-items:center;padding:0 14px 0 22px;font-size:16px;color:#1f1f1f">
 <span id="g-query" style="width:520px;white-space:nowrap;overflow:hidden">{html.escape(GOOGLE_QUERY)}</span><div class="grow"></div>
 <span id="g-clear" data-ax="button|Clear" style="font-size:20px;color:#70757a;padding:0 10px">×</span>
 <span style="width:1px;height:26px;background:#dadce0"></span>
 <span id="g-voice" data-ax="button|Search by voice" style="width:22px;height:22px;margin-left:12px;border-radius:11px 11px 4px 4px;border:3px solid #4285f4;display:block"></span>
 <span id="g-lens" data-ax="button|Search by image" style="width:22px;height:22px;margin-left:12px;border-radius:6px;border:3px solid #34a853;display:block"></span></div>
<div style="position:absolute;right:30px;top:22px;display:flex;align-items:center;gap:18px">
 <span id="g-settings" data-ax="button|Settings" class="btn">{svg("gear")}</span><span id="g-apps" data-ax="button|Google apps" class="btn">{svg("app")}</span>
 <span id="g-signin" data-ax="link|Sign in" style="background:#0b57d0;color:#fff;border-radius:20px;padding:9px 22px;font:500 14px Arial">Sign in</span></div>
<div style="position:absolute;left:180px;top:80px;display:flex;gap:26px;font:14px Arial;color:#5f6368">
 <a id="g-aimode" data-ax="link|AI Mode" style="color:#5f6368">AI Mode</a>
 <span id="g-all" data-ax="link|All" style="color:#1f1f1f;font-weight:600;border-bottom:3px solid #1f1f1f;padding-bottom:9px">All</span>
 <a id="g-images" data-ax="link|Images" style="color:#5f6368">Images</a><a id="g-shorts" data-ax="link|Short videos" style="color:#5f6368">Short videos</a>
 <a id="g-maps" data-ax="link|Maps" style="color:#5f6368">Maps</a><a id="g-videos" data-ax="link|Videos" style="color:#5f6368">Videos</a>
 <a id="g-shopping" data-ax="link|Shopping" style="color:#5f6368">Shopping</a><span id="g-more" data-ax="button|More filters">More ▾</span>
 <span id="g-tools" data-ax="button|Tools" style="margin-left:60px">Tools ▾</span></div>
<div style="position:absolute;left:0;right:0;top:113px;height:1px;background:#ebebeb"></div>"""

AI_LINE = {"one": "Juliana's Pizza is located at ",
           "wrap": "Juliana's Pizza, the coal-oven pizzeria near the waterfront, is located at "}


def google_ai(variant: str) -> str:
    """The AI Overview: its first sentence names the address, bold and highlighted (a mark, not a
    link). variant "one": the address in the middle of the first line; "wrap": across two lines."""
    return (f'<div id="ai" style="position:absolute;left:180px;top:134px;width:652px;font-family:Arial,sans-serif">'
            '<div style="display:flex;align-items:center;gap:8px;font:600 15px Arial;color:#1f1f1f">'
            '<svg viewBox="0 0 20 20" width="18" height="18"><path d="M10 1c1 5 4 8 9 9-5 1-8 4-9 9-1-5-4-8-9-9 5-1 8-4 9-9z" fill="#4285f4"/></svg>AI Overview</div>'
            f'<p id="ai-p1" style="font-size:16px;line-height:26px;color:#1f1f1f;margin-top:12px">{html.escape(AI_LINE[variant])}'
            f'<mark id="ai-addr" style="background:#d3e3fd;color:#040c28"><strong>{ADDRESS}</strong></mark>'
            ' (in DUMBO, under the Brooklyn Bridge). The pizzeria bakes its pies in a coal-fired brick oven, so the crust comes out thin, '
            'blistered and crisp.</p>'
            '<ul style="font-size:16px;line-height:26px;color:#1f1f1f;margin:10px 0 0 22px">'
            '<li><b>Getting there:</b> a short walk from the waterfront in Brooklyn Bridge Park.</li>'
            '<li><b>Good to know:</b> walk-in only, and the line is longest on weekend evenings.</li></ul>'
            '<div id="ai-more" data-ax="button|Show more" style="margin-top:12px;width:652px;height:38px;border-radius:19px;'
            'background:#f1f3f4;display:grid;place-items:center;font:500 14px Arial;color:#1f1f1f">Show more ⌄</div></div>')


def g_result(top: int, rid: str, site: str, url: str, title: str, snippet: str, fav: str) -> str:
    return (f'<div style="position:absolute;left:180px;top:{top}px;width:652px;font-family:Arial,sans-serif">'
            f'<div style="display:flex;align-items:center;gap:10px"><span style="width:26px;height:26px;border-radius:50%;'
            f'background:#f1f3f4;display:grid;place-items:center;font:700 12px Arial;color:{fav[1]}">{fav[0]}</span>'
            f'<div><div style="font-size:14px;color:#1f1f1f">{site}</div><div style="font-size:12px;color:#4d5156">{url}</div></div></div>'
            f'<a id="{rid}" data-ax="link|{html.escape(title)}" style="display:inline-block;font-size:20px;line-height:28px;'
            f'color:#1a0dab;margin-top:4px">{html.escape(title)}</a>'
            f'<div style="font-size:14px;line-height:22px;color:#474747">{snippet}</div></div>')


def google_page(variant: str = "one") -> str:
    """Google's results for the address of Juliana's Pizza. variant: "one" (the AI Overview's first
    line has the whole address), "wrap" (the address wraps onto its second line), "noai" (no AI
    Overview: the address is in the panel, where it is a link, and in a Yelp snippet)."""
    order = g_result(0, "g-order", "Juliana's Pizza", "https://www.julianaspizza.com › order", "Order Online | Juliana's",
                     "Order coal-fired pies from Juliana's for pick-up in Brooklyn. See the menu, prices and today's hours.",
                     ("J", "#c5221f"))
    yelp = g_result(0, "g-yelp", "Yelp", "https://www.yelp.com › biz › julianas-brooklyn", "Juliana's - Brooklyn, NY - Yelp",
                    f'Juliana\'s · <b id="yelp-addr">{ADDRESS}</b> · Coal-fired pizza a short walk from the bridge. '
                    'Reviewers praise the margherita and warn about the line on weekends.', ("y", "#d32323"))
    guide = g_result(0, "g-guide", "Brooklyn Eats", "https://brooklyneats.example › dumbo", "Where to Eat in DUMBO: Our Picks",
                     "From coal-oven pizza by the river to coffee under the Manhattan Bridge, the places we keep going back to.",
                     ("B", "#1a73e8"))
    shift = lambda part, top: part.replace("top:0px", f"top:{top}px", 1)
    body = (google_ai(variant) + shift(order, 398 if variant == "one" else 424) + shift(yelp, 520 if variant == "one" else 546)
            if variant != "noai" else shift(order, 134) + shift(yelp, 256) + shift(guide, 378))
    panel = ('<div id="g-panel" style="position:absolute;left:900px;top:134px;width:380px;font-family:Arial,sans-serif;color:#1f1f1f">'
             '<div id="gp-photos" data-ax="button|See photos" style="display:grid;grid-template-columns:2fr 1fr;grid-template-rows:76px 76px;gap:3px;border-radius:14px;overflow:hidden">'
             '<div style="grid-row:span 2;background:radial-gradient(circle at 45% 55%,#d8432f 0 30%,#f0c36d 31% 40%,#b5752f 41% 48%,#5b3a22 49%)"></div>'
             '<div style="background:linear-gradient(135deg,#8c5a3c,#3e2a1e)"></div><div style="background:linear-gradient(135deg,#c79a6b,#6d4a2f)"></div></div>'
             '<div style="font-size:28px;margin-top:14px">Juliana\'s</div>'
             '<div style="font-size:14px;color:#4d5156;margin-top:4px">4.6 <span style="color:#fbbc04">★★★★★</span> (7K) · $20–30 · Pizza</div>'
             '<div style="display:flex;gap:8px;margin-top:14px;font:500 14px Arial">'
             '<a id="gp-website" data-ax="link|Website" style="border:1px solid #dadce0;border-radius:18px;padding:8px 16px;color:#0b57d0">Website</a>'
             '<a id="gp-directions" data-ax="link|Directions" style="border:1px solid #dadce0;border-radius:18px;padding:8px 16px;color:#0b57d0">Directions</a>'
             '<span id="gp-more" data-ax="button|More options" style="border:1px solid #dadce0;border-radius:18px;padding:8px 14px;color:#0b57d0">+4</span></div>'
             '<div style="border-top:1px solid #ebebeb;margin-top:16px;padding-top:12px;font-size:14px;line-height:22px">'
             '<b>Address:</b> <a id="gp-addr" data-ax="link|' + ADDRESS + '" style="color:#1f1f1f">' + ADDRESS + '</a></div>'
             '<div id="gp-hours" data-ax="button|Hours Open · Closes 10 PM" style="font-size:14px;line-height:22px;margin-top:6px">'
             '<b>Hours:</b> <span style="color:#188038">Open</span> · Closes 10 PM ⌄</div>'
             '<div style="font-size:14px;line-height:22px;margin-top:6px"><b>Menu:</b> <a id="gp-menu" data-ax="link|julianaspizza.com" style="color:#1a0dab">julianaspizza.com</a></div></div>')
    return (f'<div id="g-page" style="position:relative;height:100%;background:#fff;overflow:hidden">'
            f'{GOOGLE_HEAD}{body}{panel}</div>')


SAFARI_TAB = {"wiki": ("Pizza - Wikipedia", "W"), "google": (f"{GOOGLE_QUERY} - Google Search", "G"),
              "new": ("Start Page", "")}
SAFARI_HOST = {"wiki": "en.wikipedia.org", "google": "google.com", "new": ""}
SAFARI_MENUS = ["File", "Edit", "View", "History", "Bookmarks", "Window", "Help"]


def safari26_window(tabs: list, front: str, variant: str = "one") -> str:
    """A private Safari 26 window filling the visible frame: the toolbar (its search field dark,
    as in a private window), with two or more tabs a tab row, then the page. Each tab's close
    button (tab-<tab>-close) shows only under the pointer, as in Safari: the test paints it."""
    host = SAFARI_HOST[front]
    focus = ";outline:3px solid #8ab4f8" if front == "new" else ""
    field = (f'<div id="address" data-ax="text field|smart search field in a private window" style="width:560px;height:34px;'
             f'border-radius:10px;background:#3a3a3d;display:flex;align-items:center;justify-content:center;gap:6px;'
             f'font-size:14px;color:{"#fff" if host else "#a1a1a6"}{focus}">'
             f'<span id="addr-text">{host or "Search or enter website name"}</span></div>')
    bar = (f'<div class="bar" style="height:52px">{lights26()}{btn("sidebar", "show sidebar", "sidebar")}'
           f'{btn("back", "Go back", "back")}{btn("forward", "Go forward", "forward")}<div class="grow"></div>{field}'
           f'<div class="grow"></div>{btn("share", "Share", "share")}{btn("plus", "New Tab", "newtab")}'
           f'{btn("tabs", "Tab Overview", "overview")}</div>')
    row = ""
    if len(tabs) > 1:
        cells = []
        for t in tabs:
            title, fav = SAFARI_TAB[t]
            on = t == front
            icon = (f'<span style="width:16px;height:16px;border-radius:3px;flex:none;display:grid;place-items:center;'
                    f'background:#fff;border:1px solid #d0d0d4;font:700 10px Georgia;color:{"#4285f4" if fav == "G" else "#222"}">{fav}</span>'
                    if fav else "")
            cells.append(
                f'<div id="tab-{t}" data-ax="tab|{html.escape(title)}"{" data-state=\"in front\"" if on else ""} style="flex:1;min-width:0;'
                f'height:28px;position:relative;display:flex;align-items:center;justify-content:center;gap:7px;padding:0 30px;'
                f'border-radius:8px;font-size:12px;{"background:#fbfbfd;box-shadow:0 0 0 .5px #c4c4c8;color:#1d1d1f" if on else "color:#4a4a50"}">'
                f'<span id="tab-{t}-close" style="position:absolute;left:6px;top:6px;width:16px;height:16px;border-radius:4px"></span>'
                f'{icon}<span id="tab-{t}-title" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{html.escape(title)}</span></div>')
        row = ('<div style="display:flex;gap:4px;height:34px;padding:3px 6px;background:#e3e3e7;border-bottom:1px solid #d0d0d4">'
               + "".join(cells) + '</div>')
    page_html = {"wiki": WIKI_PIZZA, "google": google_page(variant), "new": NEWTAB_PRIVATE}[front]
    left, top, right, bottom = VISIBLE
    return window(left, top, right - left, bottom - top,
                  bar + row + f'<div style="flex:1;overflow:hidden;position:relative">{page_html}</div>', "border-radius:10px")


NEWTAB_PRIVATE = """
<div style="background:#f5f5f7;height:100%;padding:90px 0 0 330px">
 <div style="width:640px;border-radius:14px;background:#fff;padding:20px 24px;font-size:14px;color:#3a3a3c;line-height:1.5">
  <b style="font-size:16px;color:#1d1d1f">Private Browsing</b><br>
  This window does not keep the pages you visit, your searches or AutoFill details once you close it.</div>
 <h2 style="font-size:20px;margin:30px 0 14px">Favorites</h2>
 <div style="display:flex;gap:26px">
  <div id="fav-apple" data-ax="link|Apple" style="text-align:center;width:72px"><div style="width:64px;height:64px;border-radius:14px;background:#e8e8ec;margin:0 auto 6px"></div>Apple</div>
  <div id="fav-wiki" data-ax="link|Wikipedia" style="text-align:center;width:72px"><div style="width:64px;height:64px;border-radius:14px;background:#e8e8ec;margin:0 auto 6px;font:28px Georgia;display:grid;place-items:center">W</div>Wikipedia</div>
  <div id="fav-maps" data-ax="link|Maps" style="text-align:center;width:72px"><div style="width:64px;height:64px;border-radius:14px;background:#e8e8ec;margin:0 auto 6px"></div>Maps</div>
 </div>
</div>"""


def safari26(tabs: list, front: str, variant: str = "one") -> str:
    return page(menubar("Safari", SAFARI_MENUS) + safari26_window(tabs, front, variant) + dock())


# ---- TextEdit with "Pizza plan.rtf"

def plan_paras(paras: list) -> list:
    """Each paragraph's top and line height (CSS px): one line each."""
    out, y = [], TE_TOP
    for text, size, bold, align in paras:
        out.append((y, PLAN_LH[size]))
        y += PLAN_LH[size] + PLAN_SPACE
    return out


def te_window(paras: list, caret: tuple | None = None, sel: tuple | None = None) -> str:
    """TextEdit's window on "Pizza plan.rtf", filling the visible frame: the title bar, the format
    bar, the text. caret: (paragraph, character) where the insertion point shows; sel:
    (paragraph, first character, end) drawn selected."""
    fmt = lambda i, label, inner, w=28, state="off": (
        f'<div id="{i}" data-ax="checkbox|{label}" data-state="{state}" style="width:{w}px;height:24px;border-radius:6px;'
        f'display:grid;place-items:center;font-size:14px;{"background:#d9d9de" if state == "on" else ""}">{inner}</div>')
    pop = lambda i, role, label, text, w: (
        f'<div id="{i}" data-ax="{role}|{label}" style="width:{w}px;height:24px;border-radius:6px;background:#fff;'
        f'border:1px solid #d0d0d4;display:flex;align-items:center;justify-content:space-between;padding:0 8px;font-size:12px">'
        f'<span>{text}</span><span style="color:#8a8a90">⌄</span></div>')
    align0 = paras[caret[0]][3] if caret else "left"
    bold0 = bool(caret) and paras[caret[0]][2]
    bar = ('<div style="height:34px;flex:none;display:flex;align-items:center;gap:6px;padding:0 12px;background:#f6f6f8;'
           'border-bottom:1px solid #dcdcdf">'
           + pop("fmt-para", "menu button", "paragraph style", "¶", 46) + pop("fmt-font", "pop-up menu", "typeface", "Helvetica", 128)
           + pop("fmt-style", "pop-up menu", "style", "Regular", 92)
           + '<div id="fmt-size" data-ax="text field|font size" style="width:40px;height:24px;border-radius:6px;background:#fff;'
             'border:1px solid #d0d0d4;font-size:12px;display:grid;place-items:center">24</div>'
           + '<div id="fmt-stepper" data-ax="button|font size" style="width:14px;height:24px;font-size:9px;line-height:11px;color:#6e6e73">▲<br>▼</div>'
           + '<div style="width:1px;height:20px;background:#d0d0d4;margin:0 4px"></div>'
           + fmt("fmt-highlight", "highlight", '<span style="background:#ffe066;padding:0 3px">A</span>')
           + pop("fmt-hlcolor", "menu button", "highlight color", "", 30)
           + fmt("fmt-bold", "bold", "<b>B</b>", state="on" if bold0 else "off") + fmt("fmt-italic", "italic", "<i>I</i>")
           + fmt("fmt-underline", "underline", "<u>U</u>") + fmt("fmt-strike", "strikethrough", "<s>S</s>")
           + '<div style="width:1px;height:20px;background:#d0d0d4;margin:0 4px"></div>'
           + "".join(fmt(f"fmt-{a}", label, f'<svg viewBox="0 0 20 20" width="16" height="16" style="stroke:#3a3a3c;stroke-width:1.6">{lines}</svg>',
                         state="on" if a == align0 else "off")
                     for a, label, lines in (("left", "align left", '<path d="M3 5h14M3 9h9M3 13h14M3 17h9"/>'),
                                             ("center", "align center", '<path d="M3 5h14M6 9h8M3 13h14M6 17h8"/>'),
                                             ("right", "align right", '<path d="M3 5h14M8 9h9M3 13h14M8 17h9"/>'),
                                             ("justify", "fully justify", '<path d="M3 5h14M3 9h14M3 13h14M3 17h14"/>')))
           + pop("fmt-spacing", "pop-up menu", "line spacing", "1.0", 54) + pop("fmt-list", "menu button", "list style", "•", 46)
           + '</div>')
    title = ('<div class="bar" style="height:28px;justify-content:center;position:relative;border-bottom:none;background:#f6f6f8">'
             f'<div style="position:absolute;left:12px">{lights26()}</div>'
             '<div style="display:flex;align-items:center;gap:6px;font-size:13px;font-weight:600">'
             f'<span id="te-icon" data-ax="icon|Pizza plan.rtf" style="display:flex">{svg("doc")}</span>Pizza plan.rtf'
             '<span id="te-actions" data-ax="menu button|document actions" style="color:#8a8a90;font-weight:400">⌄</span></div></div>')
    lines = []
    for k, ((text, size, bold, align), (y, lh)) in enumerate(zip(paras, plan_paras(paras))):
        t = html.escape(text)
        if sel and sel[0] == k:
            t = (html.escape(text[:sel[1]]) + f'<span style="background:#b4d5fe">{html.escape(text[sel[1]:sel[2]])}</span>'
                 + html.escape(text[sel[2]:]))
        if caret and caret[0] == k:
            bar_ = f'<span style="display:inline-block;width:1px;height:{lh - 6}px;background:#000;vertical-align:-{int(0.23 * size) + 1}px"></span>'
            t = html.escape(text[:caret[1]]) + bar_ + html.escape(text[caret[1]:])
        lines.append(f'<div id="doc-p{k + 1}" style="position:absolute;left:{TE_LEFT}px;width:{TE_RIGHT - TE_LEFT}px;top:{y}px;'
                     f'height:{lh}px;line-height:{lh}px;font:{"700 " if bold else ""}{size}px Helvetica;white-space:pre;'
                     f'text-align:{align}">{t}</div>')
    l, t_, r, b = TE_AREA
    text_area = (f'<div id="doc" data-ax="text area|" style="position:absolute;left:{l}px;top:{t_}px;width:{r - l}px;'
                 f'height:{b - t_}px;background:#fff"></div>' + "".join(lines))
    left, top, right, bottom = VISIBLE
    return window(left, top, right - left, bottom - top, title + bar, "border-radius:10px") + text_area


TEXTEDIT_MENUS = ["File", "Edit", "Format", "View", "Window", "Help"]


def plan(paras: list, caret: tuple | None = None, sel: tuple | None = None) -> str:
    """TextEdit in front with the plan; Safari behind it, hidden."""
    return page(menubar("TextEdit", TEXTEDIT_MENUS) + te_window(paras, caret, sel) + dock())


# ---- Calculator (macOS 26: Basic, no history), in front of TextEdit or Safari

CALC_KEYS = [("⌫", "k-del", "Delete", "g"), ("AC", "k-ac", "All Clear", "g"), ("%", "k-pct", "Percent", "g"), ("÷", "k-div", "Divide", "o"),
             ("7", "k-7", "7", "d"), ("8", "k-8", "8", "d"), ("9", "k-9", "9", "d"), ("×", "k-mul", "Multiply", "o"),
             ("4", "k-4", "4", "d"), ("5", "k-5", "5", "d"), ("6", "k-6", "6", "d"), ("−", "k-sub", "Subtract", "o"),
             ("1", "k-1", "1", "d"), ("2", "k-2", "2", "d"), ("3", "k-3", "3", "d"), ("+", "k-add", "Add", "o"),
             ("+/−", "k-sign", "Change Sign", "d"), ("0", "k-0", "0", "d"), (".", "k-dot", "Point", "d"), ("=", "k-eq", "Equals", "o")]
CALC_COLORS = {"g": "#5a5a5e", "d": "#3a3a3c", "o": "#ff9f0a"}


def calc26(display: str = "0", expr: str = "") -> str:
    """Calculator's window. Its display (id display) shows the last sum small above the number."""
    l, t, r, b = CALC_BOX
    keys = "".join(f'<div id="{i}" data-ax="button|{lab}" style="width:48px;height:48px;border-radius:50%;background:{CALC_COLORS[c]};'
                   f'color:#fff;display:grid;place-items:center;font-size:{20 if len(s) < 3 else 15}px">{s}</div>'
                   for s, i, lab, c in CALC_KEYS)
    inner = (f'<div style="background:#262628;flex:1;display:flex;flex-direction:column;padding:0 12px 12px">'
             f'<div style="height:40px;display:flex;align-items:center">{lights26("zoom window")}<div class="grow"></div>'
             f'<span id="calc-sidebar" data-ax="button|Show Sidebar" class="btn" style="color:#b0b0b5">{svg("sidebar")}</span>'
             f'<span id="calc-mode" data-ax="button|Mode" class="btn" style="color:#b0b0b5">{svg("grid")}</span></div>'
             f'<div id="display" style="height:96px;display:flex;flex-direction:column;justify-content:flex-end;align-items:flex-end;padding:0 6px 8px;'
             f'color:#fff;font-family:\'Helvetica Neue\'"><div id="display-expr" style="font-size:17px;color:#98989d;height:22px">{expr}</div>'
             f'<div id="display-num" style="font-size:46px;font-weight:300;line-height:52px">{display}</div></div>'
             f'<div style="display:grid;grid-template-columns:repeat(4,48px);gap:8px;justify-content:center">{keys}</div></div>')
    return window(l, t, r - l, b - t, inner, "border-radius:16px")


CALC_MENUS = ["Edit", "View", "Window", "Help"]


def calc_over(display: str, expr: str, under: str) -> str:
    """Calculator in front, showing `display`; under: "plan" (TextEdit with the address pasted in
    behind it) or "wiki" (Safari's one tab, Wikipedia, behind it)."""
    back = te_window(PLAN_ADDR) if under == "plan" else safari26_window(["wiki"], "wiki")
    return page(menubar("Calculator", CALC_MENUS) + behind(back) + calc26(display, expr)
                + dock(("finder", "safari", "textedit", "calculator")))


SCREENS.update({
    # Safari: the private window with its one tab, then with Google's results in a second tab
    "safari_pizza_one": safari26(["wiki"], "wiki"),
    "pizza_two_wiki": safari26(["wiki", "google"], "wiki"),
    "pizza_newtab": safari26(["wiki", "new"], "new"),
    "google_address": safari26(["wiki", "google"], "google"),
    "google_address_wrap": safari26(["wiki", "google"], "google", "wrap"),
    "google_address_noai": safari26(["wiki", "google"], "google", "noai"),
    # TextEdit: the plan at the start of each scene (the caret where the scene before left it)
    "plan_start": plan(PLAN_START, caret=(2, 0)),
    "plan_addr": plan(PLAN_ADDR, caret=(2, len(ADDRESS))),
    "plan_24": plan(PLAN_24, caret=(3, len(PLAN_24[3][0]))),
    "plan_sam": plan(PLAN_SAM, caret=(4, len(PLAN_SAM[4][0]))),
    "plan_title_sel": plan(PLAN_SAM, sel=(0, 0, len("Pizza night"))),
    "plan_done": plan(PLAN_DONE, caret=(4, len(PLAN_DONE[4][0]))),
    # Calculator in front of the plan, and in front of Safari's Wikipedia tab
    "calc_24": calc_over("24", "96÷4", "plan"),
    "calc_32": calc_over("32", "96÷3", "plan"),
    "calc_24_wiki": calc_over("24", "96÷4", "wiki"),
    "calc_32_wiki": calc_over("32", "96÷3", "wiki"),
})
