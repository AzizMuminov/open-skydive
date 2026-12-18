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
            "anyresults": RESULTS_ANY, "videos": VIDEOS % (svg("search"),), "webmail": WEBMAIL}[content]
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

def mail() -> str:
    bar = (f'<div class="bar">{LIGHTS}{btn("send", "Send", "send")}<div class="grow"></div>'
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
