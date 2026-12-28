#!/usr/bin/env python3
"""Record Open Skydive's demo on this Mac: the real screen, the real agent, Jev's real decisions.

The spoken commands are text-to-speech clips, one per scene: docs/demo/voice/<scene>.wav
(16 kHz mono; other formats are converted). By default they go to the agent as microphone
audio through a FIFO (agent.py --voice-input), so nothing plays out loud; with --speakers they
are played out loud with afplay for the real microphone instead.

    .venv/bin/python tools/record_demo.py                 # the plan and the checks; does nothing
    .venv/bin/python tools/record_demo.py --record --yes  # set the scene up and record (3-5 min)
    .venv/bin/python tools/record_demo.py --remake /tmp/open-skydive-demo-<time>  # video again
    .venv/bin/python tools/record_demo.py --selftest      # offline: no screen, mic or speakers

What --record --yes does:
  1. checks the clips, ffmpeg, the OpenRouter key (never shown), the permissions and the
     agent's Python, and stops if something is missing
  2. sets the scene up without touching your files: your clipboard is kept in memory (never
     shown or written) and "Open Skydive demo" put on it; it is put back when the run ends,
     however it ends. A new folder /tmp/open-skydive-demo-<time> (only your account can open
     it) with "Apollo 11 notes.rtf" open in TextEdit, the caret after its "Mission dates: " (it
     stops if TextEdit has another window open); a new Safari private window with one tab
     (NASA's Moon page) in front (it stops if Safari shows its Favorites bar or
     sidebar); every other app hidden (never quit). YouTube's search for the video and
     Wikipedia's Apollo 11 article are opened once each the way the agent opens pages, to
     check that they land in the private window and that YouTube asks for no consent,
     sign-in or robot check; those tabs are closed again. It stops if a window of another app
     (Picture in Picture, a floating panel) would show over the private window. It reads
     Safari's View menu through Accessibility (no menu opens) and never changes it; File >
     New Private Window is pressed on Safari's own menu
  3. records the main display (ffmpeg avfoundation, 30 fps, wall-clock timestamps), then
     starts the agent: .venv/bin/python agent.py --voice --voice-input <fifo>
  4. feeds each clip as microphone audio in real time (silence in between), waits until the
     agent prints "Listening..." again, holds a moment, goes on; the last clip is "Stop
     listening." After each scene it reads the result (yes/no and counts only; never page
     text, window names or the clipboard). Meanwhile it reads the private window every 0.5 s
     and watches for windows of other apps: if a page or tab may show something private (a
     page outside the private window, a tab with no web page such as a new tab's Start Page,
     the agent pressing keys that show the Start Page, the address field's list or your
     bookmarks, or scrolling Google, whose foot shows your location), the recording stops at
     once, before the voice and the agent are stopped
  5. stops the agent and the recording, closes the private window (the video stops with
     it), shows the hidden apps again and puts your clipboard back; TextEdit and the finished
     document stay open
  6. makes demo.mp4 (1280 px, H.264 + AAC 48 kHz stereo, under 8 MB), draft_nomusic.mp4
     (the same without the music), demo.gif (900 px, under 3 MB, the first scenes, no sound:
     a sharp close-up of the top of the Safari window, its address field and tab bar, above
     the whole screen with the captions) and demo/timings.json in a new folder (--out); a run
     stopped for privacy, or with another app's window during the video, is not made into a
     video. The video: a 1.5 s title card ("Open Skydive", "Your Mac, by voice"), the
     recording, a 2.5 s end card (the name, "Open source · runs on a decision model", the
     GitHub address); the recording and its sound come exactly 45 frames later than without
     the title card. Under the screen, each spoken line while its clip plays (then dimmed),
     the scene's caption, and "done X.X s after you stopped talking · N steps" when the agent
     finished its last action (N: its action results, less those that waited, were
     cancelled, dropped, stopped or failed; all from the agent's own output). The sound: the
     voice as it was fed; with --agent-sounds, the agent's own sounds (a soft swoosh when it
     acts, Bottle when a step waits for a yes, Basso when it did not understand) at the
     moments it printed "(sound: ...)", 6 dB under the voice's peaks (the agent plays them as
     usual; they are not recorded but decoded from their files, sounds/swoosh.wav and
     /System/Library/Sounds); and music from
     tools/make_music.py, 20 dB under the voice between commands (--music-db), made for the
     video's length with its hook kept off the speech and its last chord on the last scene's
     done time, as the final script has it: the agent's exit after "Stop listening."
     (--music-hit end: on the end card's first frame), mixed under the voice and ducked
     while it speaks with tools/add_music.py's mix_arrays; the agent's sounds go in after the
     ducking, so the music does not dip for them

Exit status: 0 done, 1 not recorded (a check failed or the setup stopped), 2 recorded but a
scene failed or timed out, 3 stopped or held back for privacy (no video is made: a page or tab
may have shown something private, or a window of another app showed during the video), 130
interrupted. Check every frame for private details before publishing.
"""

from __future__ import annotations

import argparse
import ast
import datetime
import errno
import fcntl
import getpass
import json
import math
import os
import pwd
import queue
import re
import unicodedata
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import wave

THIS = os.path.abspath(__file__)
HERE = os.path.dirname(THIS)
FFMPEG = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
FFPROBE = shutil.which("ffprobe") or "/opt/homebrew/bin/ffprobe"

# Take 5, "Apollo 11, by voice" (agreed 19 Dec): id, what is said (the clip), the caption (the
# video's band)
SCENES = [
    # Scene 1 stops at YouTube's results; the next line opens the video. "find", not "play":
    # "play" can open the video, and the next line's click would then pause it
    ("youtube", "Open YouTube and find NASA's Apollo 11 landing.", "Finds the video"),
    ("click", "Click on the first video.", "Clicks the first video"),
    ("pause", "Pause it and copy the title.", "Two commands in one sentence"),
    ("wiki", "Open Apollo 11 on Wikipedia.", "Straight to the article"),
    # "into my TextEdit notes" came out of Whisper as "text edit": this line is heard exactly
    ("notes", "Copy the mission dates into TextEdit.", "Web page to TextEdit"),
    ("fullscreen", "Go back to YouTube, press play and make the video full screen.",
     "Back to the video, full screen"),
    ("stop", "Stop listening.", "Hands off"),
]
# What the viewer should see (the plan prints it)
SEES = {
    "youtube": "a new Safari tab opens YouTube; its search box gets the search; the results show",
    "click": "the top result opens and plays (not one under an ad)",
    "pause": "a click on the player's Pause button; the title is selected and copied (Command-C)",
    "wiki": "Google is searched for it with \"Wikipedia\", and its article opens from the results",
    "notes": "the mission dates (July 16–24, 1969) are selected and copied; TextEdit "
             "comes forward; "
             "they are pasted after 'Mission dates:'",
    "fullscreen": "Safari comes forward; the YouTube tab; clicks on the player's Play and Full screen buttons",
    "stop": "the agent stops",
}
# Fallback lines, used only if a test shows the main line is unreliable (--alt <scene>): the
# scene keeps its id and its checks, and takes this clip (<clip>.wav), line and caption. Take 5
# has none
ALT_LINES: dict = {}
SAID = {sid: said for sid, said, _ in SCENES}
SCENE_CAPTION = {sid: caption for sid, _, caption in SCENES}  # the band's words
EXIT_WORDS = {"quit", "exit", "stop listening", "goodbye"}  # agent.py
RATE, BLOCK, BLOCK_S = 16_000, 800, 0.05  # voice.py: 16 kHz, 50 ms blocks
LOUD = 0.01                               # voice.py: speech above this RMS (its floor)
PAUSE_S = float(os.environ.get("PAUSE_S", 0.5))

W, BAND, FPS, GIF_W = 1280, 116, 30, 900   # the video: the screen, and a band under it
MP4_LIMIT, GIF_LIMIT = 8_000_000, 3_000_000
INK, EDGE, TEXT, DIM, GOLD, RED = "#0e1116", "#262b33", "#f3f4f6", "#8b94a1", "#ffd23f", "#f87171"
LABEL = {
    "fifo": "Recorded on a real Mac. The voice is text-to-speech.",
    "speakers": "Recorded on a real Mac. The voice is text-to-speech, played out loud.",
    "selftest": "SELFTEST: a synthetic screen and a fake agent, not a recording. Do not publish.",
}
# Pages load, a document is read: a little longer before the next line (the final script)
HOLD_EXTRA = {"youtube": 2.0, "click": 2.0, "pause": 1.0, "wiki": 1.5, "notes": 1.5, "fullscreen": 3.0}

# Around the recording (the final script): a title card before the first scene and an end card
# after the last scene's hold, whole frames at FPS. Everything after the title card, picture
# and sound, comes exactly TITLE_FRAMES / FPS later than in the recording's own part
TITLE_FRAMES, END_FRAMES = 45, 75  # 1.5 s and 2.5 s
TITLE_CARD = ("Open Skydive", "Your Mac, by voice")
END_CARD = ("Open Skydive", "Open source · runs on a decision model",
            "github.com/AzizMuminov/open-skydive")
SOFT = "#c9ced6"  # the end card's middle line
# The agent's gold pointer (overlay.ARROW: its tip at 0,0, y down), clicking on both cards
ARROW = [(0, 0), (0, 25.5), (6.2, 19.8), (10.6, 29.8), (15.2, 27.8), (10.9, 18.1), (19, 18.1)]

# The video's sound, 48 kHz stereo: the voice as it was fed, the agent's own sounds where it
# played them, and music made for the video by tools/make_music.py, mixed under them with
# tools/add_music.py's functions. agent.py prints "    (sound: KIND)" when it plays one; the
# same files as mac_actions.SOUNDS, decoded with ffmpeg (nothing is played): "acting" is the
# project's swoosh (tools/make_sounds.py), or Tink without it
AV_RATE = 48_000
SWOOSH = os.path.join(os.path.dirname(HERE), "sounds", "swoosh.wav")
CUE_FILES = {"acting": SWOOSH if os.path.isfile(SWOOSH) else "/System/Library/Sounds/Tink.aiff",
             "waiting": "/System/Library/Sounds/Bottle.aiff",
             "not understood": "/System/Library/Sounds/Basso.aiff"}
CUE_DB = -6.0          # each sound's loudest 50 ms, this far under the voice's peaks (the 99th
#                        percentile of the voice's 50 ms levels while it speaks)...
CUE_AUDIBLE_DB = 10.0  # clearly audible: this far over the music in its loudest third octave;
CUE_MAX_DB = -3.0      # where the music under a sound is louder, the sound goes up to this
#                        (never closer to the voice's peaks)
# The sounds go in after the music's ducking, before the limiter. Measured on take 3's voice
# clips with a 58 s piece from make_music (18 Dec; "acting" was then Tink, not the swoosh):
# after the ducking, each Tink stood 14-25 dB over the music in its loudest third octave
# (Bottle 10-17, Basso 12-21) and the music kept its level between commands; before it (as
# part of the voice), the music also ducked 12 dB around every sound (13 ducked stretches
# instead of 7) and its bed moved by 0.4 dB
CUES_MIXED = "after the music's ducking, before the limiter"
# Where the music's last chord lands (--music-hit): on the last scene's done time (the default,
# as the final script has it; in take 3 the agent's exit after "Stop listening.", then the
# recording's tail and the end card while the chord rings out), or on the end card's first
# frame
MUSIC_HITS = {"done": "the last scene's done time", "end": "the end card's first frame"}
# The music between commands, this far under the voice's loudness (add_music.mix_arrays' bed_db;
# its own default is -6 dB, and -12 was still too loud); --music-db
MUSIC_BED_DB = -20.0
# The agent's sounds are left out of the video unless --agent-sounds (take 4's viewer found the
# clicks annoying in a demo: 18 Dec); the agent still plays them while it is recorded
# --tighten (with --remake, or after recording): the still seconds between the scenes are cut.
# After each scene that was done, the video keeps TIGHT_KEEP s from the screen's last change
# before the next line (TIGHT_PIXELS or more pixels of the recording, at 1/4 size and grey,
# moved more than TIGHT_LEVEL from the frame before; a blinking text cursor moves fewer), then
# goes on TIGHT_PRE s before the next line's clip starts; stretches under TIGHT_MIN s stay. The
# agent's own times are not touched: nothing is cut between a line and the agent's last action,
# or while its effects still move on the screen
TIGHT_KEEP, TIGHT_PRE, TIGHT_MIN = 1.1, 0.4, 0.3
TIGHT_LEVEL, TIGHT_PIXELS = 24, 20
OUT_FILES = ("demo.mp4", "draft_nomusic.mp4", "demo.gif", os.path.join("demo", "timings.json"))
# A step: an action the agent did, from its own "    -> result" lines; these did nothing
NOT_DONE = ("waiting", "cancelled", "canceled", "dropped", "stopped", "failed", "interrupted")

SAFARI, TEXTEDIT, CALCULATOR = "com.apple.Safari", "com.apple.TextEdit", "com.apple.calculator"
DOCK = "com.apple.dock"
# The private window's one tab as the recording starts: NASA's Moon page, from its planetary
# data archive (a static page: no pop-up, no cookie question). Not a Wikipedia page: the agent
# took a Wikipedia start tab for "look it up on Wikipedia" and stopped there. The
# scenes open YouTube and Wikipedia's Apollo 11 article in tabs of their own
START_URL = "https://nssdc.gsfc.nasa.gov/planetary/planets/moonpage.html"
START_NAME = "Moon"   # in the tab's name ("The Moon") once it has loaded
PIZZA_URL = START_URL  # take 3's name for the start tab, kept for the code and tests shared with it
GOOGLE_WARM = "https://www.google.com/search?q=apollo+11"   # google_check: not used in take 5
GOOGLE_WARM2 = "https://www.google.com/search?q=saturn+v"
YOUTUBE_SEARCH = "https://www.youtube.com/results?search_query=NASA+Apollo+11+landing"
WIKI_URL = "https://en.wikipedia.org/wiki/Apollo_11?banner=none"
# Before recording, each site the scenes open is opened once the way the agent opens pages, to
# see that it lands in the private window (Safari can send a site to a profile's window), then
# its tab is closed; YouTube's search is read too (probe_take5): a consent, sign-in or robot
# question, or no results, stops the run before recording
PROBE_URLS = [("youtube.com", YOUTUBE_SEARCH), ("wikipedia.org", WIKI_URL)]
SAFARI_SCENES = ("youtube", "click", "pause", "wiki", "notes", "fullscreen")
# Google's results are never meant to be open in take 5 (the wiki scene's change of mind). A
# scroll while the guard's last reading had a Google page as the current tab still stops the
# recording (line_privacy: the foot of Google's results shows your approximate location)
GOOGLE_SCENES: tuple = ()
# The private window's tabs: the Moon page, YouTube, Wikipedia, and up to three more (Google is a
# way in: a search or two, each a tab of its own): a tab past these is a stop
MAX_TABS = 6
# What the checks look for (read only; logged as yes/no and counts)
VIDEO_WORDS = ("apollo",)                         # in the video's title (its tab's name)
WIKI_PAGE = "/wiki/Apollo_11"                     # the article's path on en.wikipedia.org
# how Wikipedia writes the mission dates, in the article's first line (the landing date is only
# "July 20 at 20:17 UTC" there)
MISSION_DATES = ("July 16–24, 1969", "July 16-24, 1969", "16–24 July 1969", "16-24 July 1969")
# Take 3's find scene (not used in take 5; kept for the functions shared with it)
# The find scene's query as agent.py's phrases() offers it from the spoken line, and what the
# answer should show; the probe opens agent.search_url(FIND_QUERY) once before recording
FIND_QUERY = "the address of Juliana's Pizza in Brooklyn"
ADDRESS = "19 Old Fulton St, Brooklyn, NY 11201"
ADDRESS_KEY = "Old Fulton"
OCR_PART = 0.6   # the address must show in the top 60% of the window, with no scrolling
GUARD_S = 0.5    # how often the private window and the screen's windows are read
BLANK_GRACE_MAX = 3.0  # the longest the guard lets a tab go without a web address (blank_grace)
# How long a Safari window without tabs may be in front of the private window while neither
# fills the screen: Safari going in or out of full screen (front_window_problem)
FRONT_GRACE = 2.0
# Safari keys that show your own things: a new tab or window (the Start Page), the address
# field (its Favorites list), the sidebar, the Favorites bar, bookmarks, history
SAFARI_PRIVATE_KEYS = {"cmd+t", "cmd+n", "shift+cmd+n", "cmd+l", "shift+cmd+l", "shift+cmd+b",
                       "alt+cmd+b", "cmd+y", "cmd+d", "ctrl+cmd+1", "ctrl+cmd+2", "ctrl+cmd+3"}
# ...and Safari's menu commands that do (for those chosen without keys; English titles)
SAFARI_PRIVATE_MENUS = ("New Tab", "New Window", "New Private Window", "Open Location",
                        "Start Page", "History", "Bookmark", "Favorites", "Sidebar",
                        "Reading List", "iCloud Tabs", "Shared with You")
NOT_PRIVATE = ("Safari did not open the page as a new tab of the private window, so the agent's "
               "pages would not be private either. In Safari Settings > Tabs, 'Open pages in tabs "
               "instead of windows' should be 'Automatically' or 'Always'. With Safari profiles, "
               "links from other apps go to a profile's window, and a site can be set to open in "
               "a profile (Settings > Profiles, or the site's 'Open Links With Profile'): close "
               "other Safari windows or remove that setting. If none of this applies, this "
               "Safari sends pages from other apps to a normal window, and the demo cannot be "
               "recorded in a private window this way")
# What only the person at the Mac can do or check (the plan prints it; the script checks what it
# can, read only, and stops if it is not so)
BEFORE_YOU_RECORD = [
    "Put the take 5 clips in the clips folder, one voice for all: youtube, pause, wiki, notes, "
    "fullscreen and stop (.wav), with no pause of "
    f"{PAUSE_S - 0.05:.2f} s or more inside a line (the agent acts at a {PAUSE_S:.1f} s pause)",
    "Your clipboard is replaced by \"Open Skydive demo\" while the script runs and put back at "
    "the end (kept in memory only). A password manager's copied password is not kept: it is "
    "cleared, as the password manager would clear it",
    "Close every TextEdit window (save what you need): the script opens its own document and "
    "stops if TextEdit has another window open. TextEdit and the finished document stay open "
    "afterwards; close them yourself",
    "Quit writing helpers that draw over text fields (Grammarly and the like), and keep the "
    "appearance (light or dark) as it is for every take",
    "Safari, View menu: Hide Favorites Bar and Hide Sidebar (it should offer 'Show Favorites "
    "Bar' and 'Show Sidebar'); open the menu once and close it. The script stops if either "
    "shows; it never changes them",
    "Safari Settings > General: new windows and new tabs open with 'Empty Page'. On the Start "
    "Page (its settings button, bottom right) turn off Favorites, Frequently Visited, Shared "
    "with You, Privacy Report, Siri Suggestions, Reading List, iCloud Tabs and Recently Closed "
    "Tabs. Settings > Search: turn 'Show Favorites' off. A new tab then shows nothing of "
    "yours; the script still stops the recording if one opens",
    "Safari Settings > Tabs: 'Open pages in tabs instead of windows' is 'Automatically' or "
    "'Always'; with Safari profiles, no site is set to open in a profile",
    "Turn on Do Not Disturb (Control Center > Focus): the script cannot see it, and a "
    "notification would hold the video back",
    "Close Picture in Picture, floating windows and panels; turn Stage Manager off; check what "
    "your menu bar items show (the menu bar and the Dock are recorded)",
    "Plug in power. Safari and TextEdit are used; every other app is hidden, never quit",
    "The video plays its sound from the Mac's speakers (the recording itself has no sound); "
    "the script closes its private window as soon as the recording ends, which stops it",
    "If macOS asks whether this app may control Safari or TextEdit, or record the screen, allow "
    "it straight away",
    "If YouTube asks for consent, a sign-in or a robot check in the private window, the script "
    "stops before recording: Safari keeps private tabs apart, so the scene would show it too",
    "Hands off the mouse and keyboard until it says it is done (3-5 minutes); Ctrl-C stops and "
    "cleans up",
    "If it says a View menu could not be read: open that menu, check it yourself, and run again "
    "with --menus-checked",
    "Afterwards, watch every frame before publishing. If it stopped or held the video back for "
    "privacy, screen.mkv in the work folder (only your account can open it) may show what it "
    "stopped for: look at it, then move it to the Trash",
]
COLOR_TAGS = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
              "-color_range", "tv"]
# The sample document, work/Apollo 11 notes.rtf: Helvetica throughout, left and right indents of
# 720 twips (0.5 in), a little space after each paragraph (\sa120, 6 pt). 1: the title, 36 pt,
# bold; 2: "Mission dates: " at 24 pt, with no paragraph break after it: the caret goes at its
# end, where the notes scene pastes the date
PLAN_NAME = "Apollo 11 notes"
PLAN_PARAS = ("Apollo 11 notes", "Mission dates: ")
PLAN_SIZES = (36, 24)
PLAN_FONT = "Helvetica"
PLAN_INDENT, PLAN_SPACE_AFTER = 720, 120  # twips


def plan_rtf(width_pt: float | None = None) -> str:
    """The sample document's RTF. width_pt: the TextEdit window's width in points. Cocoa's RTF
    reader (TextEdit's) measures a right indent (\\ri) from the page's left edge: on a Letter
    page, the text would wrap at 5.5 in in a wide window, and the centred title would sit in
    that column. So the page is made as wide as the window, with no page margins: the right
    indent is then 0.5 in from the window's right edge. Without width_pt: a Letter page."""
    page = "" if not width_pt else rf"\paperw{int(round(width_pt * 20))}\margl0\margr0" "\n"
    return (r"{\rtf1\ansi\ansicpg1252\deff0{\fonttbl{\f0\fswiss\fcharset0 Helvetica;}}" "\n"
            + page +
            r"\pard\li720\ri720\sa120\ql\f0\b\fs72 Apollo 11 notes\par" "\n"
            r"\b0\fs48 Mission dates: }" "\n")


# The caret: the end of the document, after "Mission dates: " (UTF-16 units; the text is ASCII)
CARET_AT = len(PLAN_PARAS[0]) + 1 + len(PLAN_PARAS[1])
PAYS = "Each of us pays $24"
REMIND = "Sam brings the drinks"

_LIVE = False  # True only in --record --yes: every real-Mac action checks it


class SetupError(Exception):
    """The scene could not be set up, or a run had to stop: says why, in plain words."""


def require_live() -> None:
    if not _LIVE:
        raise RuntimeError("internal error: a real-Mac action outside --record --yes")


def say(msg: str = "") -> None:
    print(msg, flush=True)


# ---------------------------------------------------------------- privacy: what goes in files

_SCRUB: list | None = None


def scrub(s: str) -> str:
    """Takes the home folder, login name, full name and computer name out of text for files."""
    global _SCRUB
    if _SCRUB is None:
        pats, names = [], set()
        home = os.path.expanduser("~")
        if home and home != "/":
            pats.append((re.compile(re.escape(home)), "~"))
        for n in (os.environ.get("USER"), os.environ.get("LOGNAME")):
            if n:
                names.add(n)
        try:
            names.add(getpass.getuser())
        except Exception:
            pass
        try:
            gecos = pwd.getpwuid(os.getuid()).pw_gecos.strip()
            if gecos:
                names.add(gecos)
                names.update(p for p in re.split(r"[\s,]+", gecos) if p)
        except Exception:
            pass
        try:
            names.add(socket.gethostname().split(".")[0])
        except Exception:
            pass
        for n in sorted((n for n in names if n and len(n) >= 3), key=len, reverse=True):
            pats.append((re.compile(r"(?<![A-Za-z0-9])" + re.escape(n) + r"(?![A-Za-z0-9])",
                                    re.I), "<private>"))
        _SCRUB = pats
    for p, r in _SCRUB:
        s = p.sub(r, s)
    return s


def short(path: str) -> str:
    return scrub(os.path.abspath(path))


# ---------------------------------------------------------------- small helpers

def ffmpeg(*args: str, timeout: float = 1800) -> None:
    r = subprocess.run([FFMPEG, "-v", "error", "-y", *args], capture_output=True, text=True,
                       timeout=timeout)
    if r.returncode:
        raise RuntimeError("ffmpeg failed: " + scrub(r.stderr.strip())[-800:])


def probe(path: str) -> dict:
    r = subprocess.run([FFPROBE, "-v", "error", "-show_entries",
                        "format=duration,size,start_time:stream=codec_type,codec_name,width,"
                        "height,sample_rate,channels,duration,nb_frames",
                        "-of", "json", path], capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise RuntimeError(f"ffprobe could not read {os.path.basename(path)}")
    return json.loads(r.stdout)


def packet_times(path: str) -> list[float]:
    r = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "packet=pts_time", "-of", "csv=p=0", path],
                       capture_output=True, text=True, timeout=600)
    out = []
    for x in r.stdout.split():
        try:
            out.append(float(x.strip(",")))
        except ValueError:
            pass
    return sorted(out)


def stop_process(proc: subprocess.Popen | None, first: int = signal.SIGINT,
                 waits: tuple = (5.0, 3.0, 2.0)) -> int | None:
    """Stops a child started in its own session: `first`, then SIGTERM, then SIGKILL."""
    if proc is None or proc.poll() is not None:
        return None if proc is None else proc.returncode
    for sig, wait in zip((first, signal.SIGTERM, signal.SIGKILL), waits):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            break
        except PermissionError:
            proc.send_signal(sig)
        try:
            return proc.wait(wait)
        except subprocess.TimeoutExpired:
            continue
    return proc.poll()


def new_folder(path: str) -> str:
    """Makes a new folder at path, or at path-2, path-3... if it is taken; never reuses one.
    Only your account can open it (0700): the screen recording goes in it."""
    base, n = path, 1
    while True:
        try:
            os.makedirs(path, mode=0o700)
            os.chmod(path, 0o700)  # whatever the umask
            return path
        except FileExistsError:
            n += 1
            path = f"{base}-{n}"


def parent_pid(pid: int) -> int | None:
    try:
        r = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True,
                           timeout=5)
        return int(r.stdout.strip())
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def descends_from(pid: int, root: int, parent_of=parent_pid, depth: int = 6) -> bool:
    """Is pid root, or a child, grandchild... of root (up to `depth` parents)?"""
    p = pid
    for _ in range(depth + 1):
        if p == root:
            return True
        p = parent_of(p)
        if not p or p <= 1:
            return False
    return False


# ---------------------------------------------------------------- privacy rules
# Pure functions: the selftest checks each with made-up input.

def no_address(url: str | None) -> bool:
    """A tab without a web address: a new tab (Safari's Start Page), or a page not yet loading."""
    u = (url or "").strip()
    return not u or u.lower() == "about:blank"


def parse_windows(text: str) -> list | None:
    """Safari's windows as RealMac.safari_state reads them, front to back: "id tabs l,t,r,b;"
    each -> [(id, tabs, (left, top, right, bottom) or None)]. tabs is -1 for a window without
    tabs: not a browser window, such as the toolbar Safari shows at the top of a full-screen
    window, or the window a video goes full screen in. None if text is a plain count (the
    older answer)."""
    t = text.strip()
    if t.lstrip("-").isdigit():
        return None
    out = []
    for part in t.split(";"):
        bits = part.split()
        if len(bits) < 2:
            continue
        box = None
        if len(bits) > 2:
            try:
                box = tuple(float(v) for v in bits[2].split(","))
            except ValueError:
                box = None
            if box is not None and len(box) != 4:
                box = None
        out.append((int(bits[0]), int(bits[1]), box))
    return out


def parse_docked(text: str) -> set:
    """The ids of the windows in parse_windows' text that are in the Dock (minimized): their
    entry ends with " m"."""
    return {int(b[0]) for b in (p.split() for p in text.split(";"))
            if len(b) >= 3 and b[-1] == "m" and b[0].lstrip("-").isdigit()}


def parse_safari_state(out: str) -> dict:
    """RealMac.safari_state's AppleScript answer -> {"front", "wins", "windows", "tabs",
    "current", "urls"}: a line each for front, Safari's windows (parse_windows; "windows" is how
    many of them have tabs), tabs and current, then a line for each tab's web address ("" for
    none). osa() strips the answer, which takes the empty lines of the last tabs without an
    address with it: they are put back, so that "urls" has an entry for every tab (a new tab's
    Start Page has no address, and it is mostly the last tab). A plain count of windows in the
    second line (the older answer) is "windows", with no "wins"."""
    if out.strip() == "not running":
        return {"running": False, "front": None, "windows": 0, "tabs": 0, "current": 0,
                "urls": []}
    lines = out.split("\n")
    tabs = int(lines[2])
    urls = [u.strip() for u in lines[4:]]
    urls += [""] * (tabs - len(urls))
    st = {"front": int(lines[0]), "tabs": tabs, "current": int(lines[3]), "urls": urls}
    wins = parse_windows(lines[1])
    if wins is None:
        st["windows"] = int(lines[1])
    else:
        st["wins"] = wins
        st["windows"] = sum(1 for _, k, _ in wins if k > 0)
        st["docked"] = parse_docked(lines[1])
    return st


def reading_summary(st: dict | None, window: int | None) -> dict:
    """What a privacy stop keeps of the guard's reading: ids, counts and window frames only,
    never a page's address."""
    st = st or {}
    return {"front": st.get("front"), "window": window, "windows": st.get("windows"),
            "wins": st.get("wins"), "tabs": st.get("tabs"), "current": st.get("current"),
            "screen": st.get("screen")}


def is_google(url: str | None) -> bool:
    """A Google page, on any of its domains: google.TLD, google.co.TLD or google.com.TLD, and
    their subdomains (www.google.de, consent.google.com, www.google.co.uk); not a name that
    only has "google" in it (notgoogle.example, google.example.com)."""
    host = (urllib.parse.urlsplit((url or "").strip()).hostname or "").rstrip(".")
    labels = host.split(".")
    if "google" not in labels[:-1]:
        return False
    rest = labels[labels.index("google") + 1:]
    return len(rest) == 1 or (len(rest) == 2 and rest[0] in ("co", "com"))


def is_start(url: str | None) -> bool:
    """NASA's Moon page (START_URL, whatever its query)."""
    want, got = urllib.parse.urlsplit(START_URL), urllib.parse.urlsplit((url or "").strip())
    return bool(got.hostname) and got.hostname == want.hostname and got.path == want.path


is_pizza = is_start  # take 3's name, in the tests shared with it


def is_watch(url: str | None) -> bool:
    """A YouTube video's page (www.youtube.com/watch?v=...), not its search or a Short."""
    parts = urllib.parse.urlsplit((url or "").strip())
    host = (parts.hostname or "").rstrip(".")
    return (host == "youtube.com" or host.endswith(".youtube.com")) and parts.path == "/watch" \
        and "v=" in parts.query


def is_youtube(url: str | None) -> bool:
    """A page of YouTube (its consent page included)."""
    host = (urllib.parse.urlsplit((url or "").strip()).hostname or "").rstrip(".")
    return host == "youtube.com" or host.endswith(".youtube.com")


def is_wiki(url: str | None) -> bool:
    """A page of Wikipedia (any language)."""
    host = (urllib.parse.urlsplit((url or "").strip()).hostname or "").rstrip(".")
    return host == "wikipedia.org" or host.endswith(".wikipedia.org")


def opened_google(lines) -> bool:
    """Did the agent open a Google page itself (its "-> Opened https://www.google...." lines)?"""
    for s in lines or []:
        x = (s if isinstance(s, str) else s[1]).strip()
        if x.startswith("-> Opened ") and is_google(x[len("-> Opened "):].split(" in ")[0]):
            return True
    return False


def same_title(copied: str, title: str) -> bool:
    """Is what was copied the video's title (its tab's name without " - YouTube")? Case and
    spacing aside; a selection that missed a few letters at an end still counts (at least 80%
    of the title, inside it)."""
    norm = lambda s: " ".join((s or "").split()).casefold()  # noqa: E731
    c, t = norm(copied), norm(title)
    if not c or not t:
        return False
    return c == t or (c in t and len(c) >= 0.8 * len(t)) or (t in c and len(t) >= 0.8 * len(c))


def google_current(st: dict | None) -> bool:
    """Does a reading of the private window (RealMac.safari_state) have a Google page as its
    current tab?"""
    st = st or {}
    urls, i = st.get("urls") or [], st.get("current") or 0
    return 0 < i <= len(urls) and is_google(urls[i - 1])


def start_window_problem(st: dict | None) -> str | None:
    """Is the private window as the recording starts it: one tab, NASA's Moon page, the
    current one? None if so; else what is not, in plain words (never a page's address)."""
    st = st or {}
    if st.get("running") is False:
        return "Safari is not running"
    tabs, urls = st.get("tabs"), st.get("urls") or []
    if tabs != 1:
        return (f"it has {tabs} tabs, not only the Moon page (a test page may have stayed "
                "open)")
    if st.get("current") != 1:
        return "its one tab is not the current one"
    if not is_start(urls[0] if urls else ""):
        return "its tab does not show NASA's Moon page"
    return None


def wait_start_window(read, wait_s: float = 5.0, sleep=time.sleep) -> str | None:
    """Reads the private window (read(): a safari_state) every 0.5 s until start_window_problem
    finds nothing (None), for up to wait_s (a tab still closing, a page still loading); else
    the last problem."""
    end = time.time() + wait_s
    while True:
        why = start_window_problem(read())
        if not why or time.time() >= end:
            return why
        sleep(0.5)


def blank_grace(seen_s: float) -> float:
    """How long the guard lets a tab go without a web address before it takes it for a new
    tab's Start Page: GUARD_S, plus twice the longest that a page opened the agent's way went
    without one in the tests before recording (seen_s; Safari may give a page's address only
    once it starts to load), up to BLANK_GRACE_MAX."""
    return round(min(BLANK_GRACE_MAX, GUARD_S + 2 * max(0.0, seen_s)), 2)


def covers_screen(box, screen) -> bool:
    """A window's bounds (left, top, right, bottom) fill the screen (width, height): it is
    full screen."""
    if not box or not screen:
        return False
    left, top, right, bottom = box
    return (abs(left) <= 2 and abs(top) <= 2 and abs(right - screen[0]) <= 2
            and abs(bottom - screen[1]) <= 2)


def front_window_problem(st: dict, window: int | None, blank: dict, now: float,
                         seen: dict) -> str | None:
    """Safari's front window is not the private window: why that is a stop, or None. Fine if
    the front window has no tabs (not a browser window: the toolbar Safari shows at the top of
    a full-screen window, or the window a video goes full screen in) and it or the private
    window fills the screen; while neither does (Safari going in or out of full screen), for
    up to FRONT_GRACE s from when it was first seen (blank["front"], kept in seen["front"]).
    A window with tabs in front, or a reading without the windows (no "wins"), is a stop."""
    outside = "a page or window opened outside the private window"
    wins = st.get("wins")
    if wins is None:
        return outside
    by_id = {i: (k, box) for i, k, box in wins}
    if st.get("front") not in by_id:
        return outside
    tabs, box = by_id[st.get("front")]
    if st.get("front") in (st.get("docked") or ()):
        # in the Dock, so not on screen: while the private window goes full screen (to a
        # space of its own), Safari calls your next window its front one
        return None
    if tabs > 0:
        return outside
    screen = st.get("screen")
    if covers_screen(box, screen) or covers_screen(by_id.get(window, (0, None))[1], screen):
        return None
    t0 = blank.get("front", now)
    seen["front"] = t0
    if now - t0 >= FRONT_GRACE:
        return (f"a Safari window without tabs stayed in front of the private window for "
                f"{now - t0:.1f} s, and neither is full screen")
    return None


def safari_privacy(st: dict, window: int | None, windows: int, blank: dict,
                   now: float | None = None, grace: float = GUARD_S) -> tuple:
    """Does a reading of the private window (RealMac.safari_state) mean that something private
    may be on screen? Returns (why, kind, blank): why is None if all is well; kind is "window"
    (a page or window outside the private window) or "tab" (a tab showing one of Safari's own
    pages, such as the Start Page with your Favorites); blank: {tab: when it was first seen
    without a web address}, for the next reading. A tab still without one `grace` s later
    (now: the time of this reading) is a new tab, not a page that is starting to load; with
    grace 0, every tab without an address is. Another window in front: front_window_problem
    (a window without tabs while Safari is full screen is fine); windows counts only Safari's
    windows with tabs."""
    now = time.time() if now is None else now
    if st.get("running") is False:  # the next page the agent opens would start Safari anew
        return "Safari quit, and the private window with it", "window", {}
    seen: dict = {}
    if st.get("front") != window:
        why = front_window_problem(st, window, blank, now, seen)
        if why:
            return why, "window", {}
    if st.get("windows", 0) > windows:
        return "a page or window opened outside the private window", "window", {}
    if st.get("tabs", 0) > MAX_TABS:
        return (f"the private window has {st['tabs']} tabs, more than the scenes open "
                f"({MAX_TABS}): a new tab shows Safari's Start Page", "tab", {})
    for i, u in enumerate(st.get("urls") or [], 1):
        u = (u or "").strip()
        scheme = urllib.parse.urlsplit(u).scheme.lower() if u else ""
        if scheme in ("http", "https"):
            continue
        if no_address(u):
            seen[i] = blank.get(i, now)
            continue
        return (f"tab {i} shows one of Safari's own pages ({scheme}:), such as its Start Page",
                "tab", {})
    late = sorted(i for i, t0 in seen.items() if isinstance(i, int) and now - t0 >= grace)
    if late:
        waited = now - seen[late[0]]
        return (f"tab {late[0]} had no web address" + (f" for {waited:.1f} s" if grace > 0 else "")
                + ": a new tab, which shows Safari's Start Page", "tab", seen)
    return None, "", seen


_MOD_NAMES = {"ctrl": "ctrl", "control": "ctrl", "alt": "alt", "opt": "alt", "option": "alt",
              "shift": "shift", "cmd": "cmd", "command": "cmd", "fn": "fn"}  # mac_actions'
_MOD_ORDER = ["fn", "ctrl", "alt", "shift", "cmd"]


def key_combos(text: str) -> list[str]:
    """Key combinations written in text, as the agent writes them: 'shift+cmd+n'."""
    out = []
    for tok in text.split():
        parts = tok.strip("().,;:'\"").lower().split("+")
        if len(parts) < 2 or not parts[-1] or any(p not in _MOD_NAMES for p in parts[:-1]):
            continue
        mods = sorted({_MOD_NAMES[p] for p in parts[:-1]}, key=_MOD_ORDER.index)
        out.append("+".join(mods + [parts[-1]]))
    return out


def scroll_presses(keys: str) -> list[str]:
    """The key presses in press_keys' text ('down down return', 'fn+down') that scroll a web
    page down: Space, Page Down, End, the down arrow, with any modifier (Shift-Space scrolls up),
    and Fn-Right (End)."""
    out = []
    for combo in keys.lower().split():
        *mods, key = combo.strip("().,;:'\"").split("+")
        down = key in ("pagedown", "end", "down") or key == "space" and "shift" not in mods
        if down or key == "right" and "fn" in mods:
            out.append(combo)
    return out


def line_privacy(line: str, sid: str | None, google_open: bool = False,
                 typed_in_page: bool | None = None) -> tuple[str, str] | None:
    """Does a line of the agent's output report an action after which Safari may show your own
    things? (why, kind) or None. Its action results ("    -> Pressed cmd+t in Safari.") name
    the app: a new tab or window by keyboard shows the Start Page; the address field lists
    Favorites, bookmarks and history; typing in Safari goes there or into a page ("tab"). A menu
    command ("Chose File > New Tab (cmd+t).") counts in the scenes that use Safari. In the
    scenes with Google's results in the current tab (GOOGLE_SCENES), and in any scene while
    the guard's last reading had a Google page as the private window's current tab
    (google_open), a scroll ("-> Scrolled down 8 lines at ...", which names no app) or a key
    that scrolls a page, pressed in Safari, is a stop too ("page"): the foot of Google's
    results shows your approximate location. Typing in Safari is a stop unless typed_in_page
    is True: Safari's keyboard focus, read when the line came, was in the page (YouTube's or
    Wikipedia's search box), not the address field."""
    s = line.strip()
    if not s.startswith("-> "):
        return None
    x = s[3:].strip()
    end = x.rstrip(". ")
    if sid in GOOGLE_SCENES or google_open:
        if x.startswith("Scrolled "):
            return ("the agent scrolled while Google's results were open: the foot of the "
                    "results shows your approximate location", "page")
        if x.startswith("Pressed ") and end.endswith(" in Safari"):
            hit = scroll_presses(end[len("Pressed "):-len(" in Safari")])
            if hit:
                return (f"the agent pressed {hit[0]} in Safari while Google's results were open: "
                        "the foot of the results shows your approximate location", "page")
    if not (end.endswith((" in Safari", " into Safari")) or
            (sid in SAFARI_SCENES and x.startswith("Chose "))):
        return None
    if x.startswith("Typed "):
        if typed_in_page is True:
            return None
        return ("the agent typed in Safari, and not into the page: its address field lists your "
                "bookmarks and history that match", "tab")
    hit = [k for k in key_combos(x) if k in SAFARI_PRIVATE_KEYS]
    if hit:
        return (f"the agent pressed {hit[0]} in Safari: a new tab or window shows Safari's Start "
                "Page, and the address field, sidebar and bookmarks show your own things", "tab")
    if x.startswith("Chose "):
        path = x[6:].split(" (")[0]
        words = [w for w in SAFARI_PRIVATE_MENUS if w.lower() in path.lower()]
        if words:
            return (f"the agent chose a Safari menu command ({words[0]}) that may show your own "
                    "things: the Start Page, bookmarks or history", "tab")
    return None


def visible_strangers(wins: list, allowed, frame: tuple) -> list[str]:
    """Owner names (never window titles) of the windows that would show in the recording and
    are not allowed(owner pid, owner name). wins: CGWindowListCopyWindowInfo, front to back;
    frame: the main display's visible frame, below the menu bar (x, y, w, h, top-left origin).
    Desktop-level windows (layer < 0) are behind every window, and nothing behind the first
    allowed window that covers the frame (the private window, Pizza plan) shows. Tiny or
    transparent windows, and windows wholly in the menu bar or the Dock, are left out."""
    fx, fy, fw, fh = frame
    out: list[str] = []
    for w in wins:
        try:
            layer = int(w.get("kCGWindowLayer", 0) or 0)
            b = w.get("kCGWindowBounds") or {}
            x, y = float(b.get("X", 0)), float(b.get("Y", 0))
            ww, hh = float(b.get("Width", 0)), float(b.get("Height", 0))
            alpha = float(w.get("kCGWindowAlpha", 1) or 0)
        except (TypeError, ValueError):
            continue
        if layer < 0:
            continue
        name, pid = str(w.get("kCGWindowOwnerName") or "?"), w.get("kCGWindowOwnerPID")
        if allowed(pid, name):
            if layer == 0 and x <= fx + 4 and y <= fy + 4 and x + ww >= fx + fw - 4 and \
                    y + hh >= fy + fh - 4:
                break  # covers the frame: what is behind it does not show
            continue
        if alpha == 0 or ww < 20 or hh < 20:
            continue
        if min(x + ww, fx + fw) - max(x, fx) <= 2 or min(y + hh, fy + fh) - max(y, fy) <= 2:
            continue  # not in the visible frame: the menu bar, the Dock, another display
        if name not in out:
            out.append(name)
    return out


# ---------------------------------------------------------------- take 3: scenes, trouble, checks
# Pure as well. The checks log yes/no and counts only: never page text, window names or the
# clipboard.

def plan_scenes(alts=()) -> list[dict]:
    """The scenes to record, in order: {"id", "said", "caption", "clip"} (clip: the clip's
    name, <clip>.wav). alts: scenes (their ids or their fallback clips' names; repeated or
    comma-separated) whose fallback line (ALT_LINES) is used instead: the scene keeps its id
    and its checks, and takes that clip, line and caption. ValueError for one without one."""
    want = set()
    for a in alts or ():
        for name in str(a).replace(",", " ").split():
            sid = next((k for k, v in ALT_LINES.items() if name in (k, v[0])), None)
            if sid is None:
                raise ValueError(f"no fallback line for {name!r} (there is one for: "
                                 + ", ".join(sorted(ALT_LINES)) + ")")
            want.add(sid)
    out = []
    for sid, said, caption in SCENES:
        clip = sid
        if sid in want:
            clip, said, caption = ALT_LINES[sid]
        out.append({"id": sid, "said": said, "caption": caption, "clip": clip})
    return out


# Lines of the agent's output that make a scene trouble (agent.py's own words). A hold, a step
# waiting for a yes, stops the take: the scenes have no "yes" line
TROUBLE_WORDS = ("Not sure what to do", "Too many steps", "can't be taken back", "waiting for yes",
                 "Stopped; the rest", "stopped:", "Not confirmed", "Cancelled",
                 "(sound: waiting)", "(sound: not understood)", "still waiting to")
HOLD_WORDS = ("can't be taken back", "waiting for yes", "(sound: waiting)", "still waiting to")
_PY_STR = r"""(?:'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")"""  # a Python repr of a string
_AFTER_SAID = re.compile(r"…\s*\[[^\]]*\]\s*" + _PY_STR + r":(.*)$")


def scene_trouble(lines) -> tuple[list[str], bool]:
    """The lines of a scene's output that make it trouble (stripped, each once), and whether
    one is a hold. What the user said is not looked at: "heard>" lines are skipped, and of a
    "… [ms] 'said': ..." line only what follows the words. lines: strings or (t, string)."""
    out, hold = [], False
    for s in lines:
        x = (s if isinstance(s, str) else s[1]).strip()
        if not x or x.startswith("heard>"):
            continue
        m = _AFTER_SAID.match(x)
        look = m.group(1) if m else x
        hit = [k for k in TROUBLE_WORDS if k in look]
        if not hit:
            continue
        hold = hold or any(k in HOLD_WORDS for k in hit)
        if x not in out:
            out.append(x)
    return out, hold


def typed_sums(lines) -> list[list[float]]:
    """The numbers of each sum the agent typed, in order, from its results ("-> Typed '96/4='
    into Calculator."); a text with two sums ('96/3=96/4=') gives two."""
    out = []
    for s in lines:
        x = (s if isinstance(s, str) else s[1]).strip()
        m = re.match(r"-> Typed (" + _PY_STR + r") into ", x)
        if not m:
            continue
        try:
            text = str(ast.literal_eval(m.group(1)))
        except (ValueError, SyntaxError):
            continue
        for part in text.split("="):
            if re.search(r"\d\s*[-+*/x×÷]\s*\d", part):
                out.append([float(n) for n in re.findall(r"\d+(?:\.\d+)?", part)])
    return out


def sum_with_3_first(lines) -> bool:
    """Did a step of the scene work out a sum with 3 in it (the line's "96 divided by 3")
    before the right one (96 / 4)? Logged yes/no; not a failure."""
    for nums in typed_sums(lines):
        if nums == [96.0, 4.0]:
            return False
        if 3.0 in nums:
            return True
    return False


DOC_RS, DOC_US = "\u241e", "\u241f"  # between paragraphs, and between a paragraph's fields


def parse_doc(out: str) -> list[dict] | None:
    """RealMac.textedit_doc's answer -> the document's paragraphs, [{"text", "fonts",
    "sizes"}] (a font and a size for each character), or None if there is no document. Each
    paragraph's line break is taken off, with its font and size; empty paragraphs at the end
    are left out."""
    parts = (out or "").split(DOC_RS)
    if len(parts) < 2 or parts[0].strip() != "doc":
        return None
    paras = []
    for chunk in parts[2:]:
        text, _, rest = chunk.partition(DOC_US)
        fonts_s, _, sizes_s = rest.partition(DOC_US)
        text = text.rstrip("\r\n\u2028\u2029")
        fonts = [f for f in fonts_s.strip().split("|")] if fonts_s.strip() else []
        sizes = []
        for z in sizes_s.strip().split("|") if sizes_s.strip() else []:
            try:
                sizes.append(float(z.strip().replace(",", ".")))
            except ValueError:
                sizes.append(-1.0)
        if len(fonts) == len(text) + 1:
            fonts = fonts[:-1]  # the line break's
        if len(sizes) == len(text) + 1:
            sizes = sizes[:-1]
        paras.append({"text": text, "fonts": fonts, "sizes": sizes})
    while paras and not paras[-1]["text"].strip():
        paras.pop()
    return paras


def ocr_norm(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())


def ocr_address(lines, screen: tuple, window: tuple, part: float = OCR_PART) -> dict:
    """Where text recognition read the address. lines: mac_actions.read_text's (text, and
    edges in fractions of the screen from its top-left); screen: the shot's (x, y, w, h) in
    points; window: the private window's AppleScript bounds (left, top, right, bottom).
    {"hits": the lines with "Old Fulton" inside the window's top `part`, "one_line": one of
    them holds the whole address}. Counts and yes/no only: no text is kept."""
    sx, sy, sw, sh = screen
    left, top, right, bottom = window
    limit = top + part * (bottom - top)
    key, whole = ocr_norm(ADDRESS_KEY), ocr_norm(ADDRESS)
    hits, one = 0, False
    for ln in lines:
        x0, x1 = sx + ln.left * sw, sx + ln.right * sw
        y0, y1 = sy + ln.top * sh, sy + ln.bottom * sh
        if x0 < left - 2 or x1 > right + 2 or y0 < top - 2 or y1 > limit:
            continue
        t = ocr_norm(ln.text)
        if key in t:
            hits += 1
            one = one or whole in t
    return {"hits": hits, "one_line": one}


def is_centred(alignment: bool | None, char_x: float | None, area_x: float | None,
               area_w: float | None) -> bool | None:
    """Is the title centred? alignment: its paragraph reads centre (True), another alignment
    (False) or could not be read (None); or its first character's x (AXBoundsForRange) is
    beyond a quarter of the text area's width (area_x, area_w: the text area's left and width).
    None: neither could be read."""
    by_x = None
    if None not in (char_x, area_x, area_w) and area_w > 0:
        by_x = (char_x - area_x) > area_w / 4
    if alignment is True or by_x is True:
        return True
    if alignment is None and by_x is None:
        return None
    return False


def _all_font(p: dict, font: str, size: float) -> bool:
    fonts, sizes = p.get("fonts") or [], p.get("sizes") or []
    return bool(fonts) and len(fonts) == len(sizes) and all(f == font for f in fonts) and \
        all(abs(z - size) < 0.01 for z in sizes)


def _bold(p: dict) -> tuple[bool, bool]:
    """(every character of the paragraph bold, any)."""
    b = ["bold" in f.lower() for f in p.get("fonts") or []]
    return bool(b) and all(b), any(b)


# A scene whose check cannot be done at all (an error while reading) stops the run: none in
# take 5 (each check reads only what its scene changed)
CHECK_ABORTS: tuple = ()


def check_failed(sid: str, e: BaseException) -> dict:
    """The check's result when reading the scene's state broke: the scene fails (no text of the
    error is kept: its type only); the run stops only after a scene in CHECK_ABORTS."""
    return {"ok": False, "abort": sid in CHECK_ABORTS,
            "why": f"could not check ({type(e).__name__})"}


def video_title(name: str | None) -> str:
    """A YouTube tab's name without " - YouTube" (and a leading "(3) ", its count of
    notifications)."""
    t = re.sub(r"^\(\d+\)\s*", "", (name or "").strip())
    return re.sub(r"\s*[-\u2013\u2014]\s*YouTube\s*$", "", t).strip()


TOP_RESULT_Y = 340  # points: a click on the first card of YouTube's results is above this


def by_key(lines: list) -> bool:
    """Did a key or a media key work the player, instead of a click on its button?"""
    return any(re.search(r"-> Pressed (space|play pause|mute|k|f)\b", x) for x in lines)


def video_window(st: dict) -> bool:
    """Is Safari's front window one without tabs that fills the screen: a video's own full
    screen, not the browser window's?"""
    by_id = {i: (k, box) for i, k, box in st.get("wins") or []}
    tabs, box = by_id.get(st.get("front"), (1, None))
    return tabs <= 0 and covers_screen(box, st.get("screen"))


def scene_verdict(sid: str, f: dict) -> dict:
    """Did the scene do what the final script says? f: what was read after it (RealMac.check):
    "safari" (safari_state), "name" (the current tab's name), "names" (every tab's name),
    "clip" (the clipboard's text: compared here, never logged), "front" (the app in front,
    bundle id), "doc" (parse_doc), "fullscreen" (the private window is full screen), "lines"
    (the agent's output for the scene), "exited" (the agent has exited). Returns {"ok",
    "why", yes/no and counts}; "abort": the run cannot go on. Nothing of a page's text, a
    tab's name or the clipboard is in what it returns."""
    lines = [s if isinstance(s, str) else s[1] for s in f.get("lines") or []]
    st = f.get("safari") or {}
    urls = st.get("urls") or []
    cur_i = st.get("current") or 0
    cur = urls[cur_i - 1] if 0 < cur_i <= len(urls) else ""
    name = (f.get("name") or "").lower()
    doc = f.get("doc")
    texts = None if doc is None else [p["text"].strip() for p in doc]
    n = None if texts is None else len(texts)
    out: dict = {}
    bad: list[str] = []
    watch = is_watch(cur)
    about = any(w in name for w in VIDEO_WORDS)
    if sid == "youtube":
        parts = urllib.parse.urlsplit(cur)
        results = is_youtube(cur) and parts.path == "/results" and about
        out.update(tabs=st.get("tabs"), results=results, video_page=watch, apollo_title=about)
        if not (results or (watch and about)):
            bad.append("the current tab is neither YouTube's results for the search nor a "
                       "video about Apollo")
    elif sid == "click":
        ys = [int(y) for x in lines for y in re.findall(r"Clicked at \(\d+, (\d+)\)", x)]
        out.update(tabs=st.get("tabs"), video_page=watch, apollo_title=about,
                   top_result=not ys or ys[-1] <= TOP_RESULT_Y)
        if not out["top_result"]:
            bad.append("the video clicked was not the top result (an ad was above it)")
        if not watch:
            bad.append("the current tab is not a YouTube video")
        elif not about:
            bad.append("the video's title does not say Apollo")
    elif sid == "pause":
        clip = f.get("clip")
        copied = isinstance(clip, str) and clip.strip() not in ("", PLACEHOLDER)
        title_ok = copied and same_title(clip, video_title(f.get("name")))
        out.update(video_page=watch, copied=copied, title_copied=title_ok, by_key=by_key(lines),
                   copied_chars=len(clip.strip()) if copied else 0)
        if not watch:
            bad.append("the current tab is not the video any more")
        if out["by_key"]:
            bad.append("a key paused it, not a click on the player's button")
        if not copied:
            bad.append("nothing new was copied")
        elif not title_ok:
            bad.append("what was copied is not the video's title")
    elif sid == "wiki":
        google = opened_google(lines) or any(is_google(u) for u in urls)
        article = urllib.parse.urlsplit(cur).path == WIKI_PAGE
        out.update(tabs=st.get("tabs"), wikipedia=is_wiki(cur), apollo_page=about or
                   "apollo" in cur.lower(), article=article, google_opened=google,
                   searches_named=all("wikipedia" in x.lower() for x in lines
                                      if "google.com/search" in x))
        if not out["wikipedia"]:
            bad.append("the current tab is not Wikipedia")
        elif not article:
            bad.append("the Wikipedia page is not the Apollo 11 article")
        if not out["searches_named"]:
            bad.append("the web was searched without the word Wikipedia")
    elif sid == "notes":
        p2 = texts[1] if texts and len(texts) >= 2 else ""
        rest = p2[len(PLAN_PARAS[1].strip()):].strip()  # the dates, in brackets or not, and no more
        date_ok = p2.startswith(PLAN_PARAS[1].strip()) and rest in {
            x for d in MISSION_DATES for x in (d, f"({d})")}
        extra = bool(texts) and any(t for t in texts[2:])
        out.update(front=f.get("front") == TEXTEDIT, paragraphs=n, date_pasted=date_ok,
                   title_kept=bool(texts) and texts[0] == PLAN_PARAS[0], more_text=extra,
                   style_matched=bool(doc) and len(doc) >= 2 and _all_font(doc[1], PLAN_FONT,
                                                                             PLAN_SIZES[1]))
        if doc is None:
            bad.append(f"could not read the {PLAN_NAME} document")
        else:
            if not out["front"]:
                bad.append("TextEdit is not in front")
            if not date_ok:
                bad.append("the mission dates are not after 'Mission dates:'")
            if not out["title_kept"]:
                bad.append("the title changed")
            if extra:
                bad.append("more than the date was pasted")
    elif sid == "fullscreen":
        fs = f.get("fullscreen")
        out.update(front=f.get("front") == SAFARI, video_page=watch, apollo_title=about,
                   fullscreen=fs, by_key=by_key(lines), video_window=video_window(st),
                   by_menu=any("Enter Full Screen" in x for x in lines))
        if not out["front"]:
            bad.append("Safari is not in front")
        if not (watch and about):
            bad.append("the current tab is not the video")
        if out["by_menu"]:
            bad.append("the browser window went full screen, not the video")
        elif fs is not True and not out["video_window"]:
            bad.append("nothing is full screen" if fs is False else
                       "full screen could not be read")
        if out["by_key"]:
            bad.append("a key was used, not the player's buttons")
    elif sid == "stop":
        out.update(exited=f.get("exited"))
        if f.get("exited") is not True:
            bad.append("the agent did not exit")
    else:
        return {"ok": None, "why": f"no check for {sid}"}
    return {"ok": not bad, "why": "; ".join(bad), **out}


# The clipboard while the demo runs
PLACEHOLDER = "Open Skydive demo"
CONCEALED_TYPES = ("org.nspasteboard.ConcealedType", "org.nspasteboard.TransientType")
PLAIN_TEXT = "public.utf8-plain-text"


class ClipboardKeeper:
    """The user's clipboard, kept in memory only while the demo runs (never logged, shown or
    written anywhere), with PLACEHOLDER on it instead: a copy that fails then cannot paste the
    user's own clipboard into the video. restore() puts back every item with every type; it is
    safe to call more than once. A clipboard marked concealed or transient (a password
    manager's) is not kept or read: the placeholder replaces it, and it is cleared at the end,
    as the password manager would clear it. pasteboard: NSPasteboard.generalPasteboard() (or
    a fake with its methods); new_item: makes an empty NSPasteboardItem."""

    RETRY_PAUSES = (0.2, 0.5, 1.0)  # s before the 2nd, 3rd and 4th write of one restore()

    def __init__(self, pasteboard, new_item, placeholder: str = PLACEHOLDER):
        self.pb, self.new_item, self.placeholder = pasteboard, new_item, placeholder
        self.saved: list | None = None  # [[(type, data), ...] for each item]
        self.skipped = False
        self.replaced = False
        self.restored = False
        self.no_data = 0  # items none of whose types gave data (a promise whose app has quit)
        self.writes = 0   # writes tried by restore(), refused ones included

    @classmethod
    def live(cls) -> "ClipboardKeeper":
        require_live()
        import AppKit
        return cls(AppKit.NSPasteboard.generalPasteboard(),
                   lambda: AppKit.NSPasteboardItem.alloc().init())

    def save_and_replace(self) -> str:
        """Keeps the clipboard and puts the placeholder on it. One line to show: counts only.
        The types of every item are looked at before any data is read. An item none of whose
        types gives data is not kept: written back empty, it could make macOS refuse the whole
        clipboard."""
        found = list(self.pb.pasteboardItems() or [])
        types = {str(t) for t in (self.pb.types() or [])}
        for it in found:
            types.update(str(t) for t in (it.types() or []))
        if types & set(CONCEALED_TYPES):
            self.skipped, self.saved = True, []
        else:
            items = []
            for it in found:
                pairs = []
                for t in it.types() or []:
                    d = it.dataForType_(t)
                    if d is not None:
                        pairs.append((str(t), d))
                if pairs:
                    items.append(pairs)
                else:
                    self.no_data += 1
            self.saved = items
        self.replaced = True  # from here on the clipboard is changed: restore() puts it back
        self.pb.clearContents()
        self.pb.setString_forType_(self.placeholder, PLAIN_TEXT)
        if self.skipped:
            return ("Clipboard: it held a concealed or transient item (a password manager's), so "
                    f"it is not kept; \"{self.placeholder}\" is on it now and it is cleared at "
                    "the end")
        n = len(self.saved)
        return (f"Clipboard: kept in memory ({n} item{'s' * (n != 1)}, never shown"
                + self._no_data_note() + f"); \"{self.placeholder}\" is on it until the end")

    def _no_data_note(self) -> str:
        n = self.no_data
        return "" if not n else (f"; {n} more gave no data (a copied file whose app has quit, "
                                 "say), so it cannot be put back")

    def restore(self, final: bool = False) -> str | None:
        """Puts the kept clipboard back (once). macOS may refuse a write (writeObjects_ answers
        NO; another app taking the clipboard at that moment, say): it is tried again at once
        with new items, up to 2 writes (4 with final, the run's last chance). Still refused,
        or an error: the clipboard stays kept and a later call tries again. One line to show,
        counts only; None if there was nothing to do."""
        if not self.replaced or self.restored:
            return None
        saved = self.saved or []
        if self.skipped or not saved:
            self.pb.clearContents()
            self.restored, self.saved = True, None
            if self.skipped:
                return "Clipboard: cleared (its concealed item was not kept)"
            if self.no_data:
                n = self.no_data
                return (f"Clipboard: cleared: its {n} item{'s' * (n != 1)} gave no data, so "
                        "nothing could be kept")
            return "Clipboard: put back (it was empty)"
        pauses = (0.0,) + self.RETRY_PAUSES[:3 if final else 1]
        for pause in pauses:
            time.sleep(pause)
            self.writes += 1
            self.pb.clearContents()
            objs = []
            for pairs in saved:  # new items each time: an item belongs to one write only
                item = self.new_item()
                for t, d in pairs:
                    item.setData_forType_(d, t)
                objs.append(item)
            if self.pb.writeObjects_(objs):
                self.restored, self.saved = True, None  # not kept in memory any longer
                return ("Clipboard: put back" + (f" (on write {self.writes})" if self.writes > 1
                                                 else "") + self._no_data_note())
        if final:
            return (f"Clipboard: NOT put back: macOS refused it {self.writes} times. What you had "
                    "copied is gone (it was kept in memory only); copy it again where it came "
                    "from")
        return (f"Clipboard: not put back yet: macOS refused it ({self.writes} writes); still "
                "kept in memory, tried again as the run ends")


def restore_clipboard(keeper: ClipboardKeeper | None, final: bool = False) -> None:
    """keeper.restore(final), with Ctrl-C, SIGTERM and SIGHUP ignored meanwhile (it runs while
    the run ends); says what was done, never what the clipboard holds. final: the run's last
    call (the finally): restore() tries more often."""
    if keeper is None:
        return
    old = {}
    try:
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            old[sig] = signal.signal(sig, signal.SIG_IGN)
    except ValueError:  # not the main thread: as it is
        pass
    try:
        msg = keeper.restore(final=final)
    except Exception as e:  # noqa: BLE001 - said without the contents; tried again later
        msg = (f"Clipboard: NOT put back ({type(e).__name__}): what you had copied is gone (it "
               "was kept in memory only)" if final else
               f"Clipboard: could not be put back yet ({type(e).__name__}); tried again as the "
               "run ends")
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)
    if msg:
        say("  " + msg)


def mask_px(mask: dict | None, width: int, height: int) -> tuple[int, int, int, int] | None:
    """--mask-right's band (mask_box, in points) in the recording's pixels (x, y, w, h), even
    numbers, reaching the right edge; None if there is none."""
    if not mask:
        return None
    sw, sh = mask["screen"]
    x, y, w, h = mask["box"]
    if w <= 0 or h <= 0 or sw <= 0 or sh <= 0:
        return None
    px0 = max(0, int(x * width / sw) // 2 * 2)
    py0 = max(0, int(y * height / sh) // 2 * 2)
    py1 = min(height, -(-int((y + h) * height / sh + 0.999) // 2) * 2)
    if px0 >= width or py1 <= py0:
        return None
    return px0, py0, width - px0, py1 - py0


CLOSEUP_PT = 100  # the close-up's height: Safari's toolbar and tab bar
CLOSEUP_GAP = 4   # px of the band's colour between the close-up and the whole screen


def gif_box(x: float, y: float, w: float, h: float) -> list[float]:
    """The GIF's close-up, in points, from the private window's frame (x, y, w, h): the top of
    the window (the address field and the tab bar), its right two thirds. A new tab opens at
    the right end of the tab bar, and Safari shows the site or the search in the middle of the
    address field: both are in it. Shown above the whole screen in the 900 px GIF, at about
    twice the whole screen's scale (about 12 px for 13 pt text on a 1440 pt wide screen)."""
    left = x + w / 3
    return [float(left), float(y), float(x + w - left), float(min(h, CLOSEUP_PT))]


def crop_px(gc: dict | None, rec_w: int, rec_h: int) -> tuple[int, int, int, int] | None:
    """gif_box in the recording's pixels: (w, h, x, y), even; None: the whole screen."""
    try:
        sw, sh = (float(v) for v in gc["screen"])
        x, y, w, h = (float(v) for v in gc["box"])
    except (TypeError, KeyError, ValueError):
        return None
    if sw <= 0 or sh <= 0:
        return None
    kx, ky = rec_w / sw, rec_h / sh
    cx, cy = int(round(x * kx)) // 2 * 2, int(round(y * ky)) // 2 * 2
    cw = min(int(round(w * kx)), rec_w - cx) // 2 * 2
    ch = min(int(round(h * ky)), rec_h - cy) // 2 * 2
    if cw < 64 or ch < 64:
        return None
    return cw, ch, cx, cy


def video_span(run: dict, lead: float, tail: float) -> tuple[float, float] | None:
    """The wall-clock times of the video's first and last moments; None: nothing was played."""
    rec = run["recording"]
    scenes = [s for s in run["scenes"] if s.get("clip_start") is not None]
    if not scenes:
        return None
    v0 = max(rec["first"] + 0.05, scenes[0]["clip_start"] - lead)
    ends = [s.get("done") or s["speech_end"] + 2.5 for s in scenes] + [scenes[-1]["clip_end"]]
    agent_exit = (run.get("agent") or {}).get("exit")
    v1 = max(x for x in ends if x) + tail
    if agent_exit and agent_exit < v1 + 5:
        v1 = max(v1, agent_exit + tail)
    return v0, min(v1, rec["last"])


def windows_in_video(run: dict, lead: float, tail: float, allow=()) -> tuple[list, list]:
    """The windows of other apps (window watcher) seen while the video's part was recorded:
    (not allowed, allowed with --allow-window), each with its video seconds and its seconds in
    the screen recording."""
    span = video_span(run, lead, tail)
    if span is None:
        return [], []
    v0, v1 = span
    first = run["recording"]["first"]
    held, ok = [], []
    for name, (a, b) in sorted((run.get("windows_seen") or {}).items(), key=lambda kv: kv[1][0]):
        if b < v0 - GUARD_S or a > v1 + GUARD_S:
            continue
        w = {"app": name, "from": round(max(a, v0) - v0, 1), "to": round(min(b, v1) - v0, 1),
             "in_recording": round(a - first, 1)}
        (ok if name in allow else held).append(w)
    return held, ok


def video_held(run: dict, lead: float, tail: float, allow=()) -> tuple[str, object] | None:
    """Why no video is made of a run: ("privacy", the stop) if it was stopped for privacy,
    ("windows", [...]) if windows of other apps showed during the video's part; else None."""
    stop = run.get("privacy_stop") or next(
        ((sc.get("check") or {}) for sc in run.get("scenes", [])
         if (sc.get("check") or {}).get("privacy")), None)
    if stop:
        return "privacy", stop
    held, _ = windows_in_video(run, lead, tail, allow)
    return ("windows", held) if held else None


def privacy_words(kind: str) -> str:
    """What a recording stopped for privacy may show, in plain words."""
    if kind == "tab":
        return ("Its last seconds may show Safari's Start Page or the address field's list: your "
                "Favorites, Frequently Visited sites, Reading List, bookmarks or history")
    if kind == "page":
        return ("Its last seconds may show the foot of Google's results, which shows your "
                "approximate location")
    return ("Its last seconds may show your normal Safari window: its tabs, its Favorites bar and "
            "the page in it")


class PrivacyStop:
    """The run's privacy stop. The first reason wins: the screen recording is stopped at once
    (in a thread of its own, so whoever noticed is not held up), then the scenes stop, the
    voice and the agent; no video is made."""

    def __init__(self):
        self.event = threading.Event()
        self.reason: str | None = None
        self.kind = ""
        self.at: float | None = None
        self.detail: dict | None = None  # the guard's reading (reading_summary), if it stopped
        self.recorder = None
        self.wakers: list = []  # called after the recording is told to stop: the voice ends...
        self.closed = False  # the recording has ended: nothing more can be recorded
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def close(self) -> None:
        with self._lock:
            self.closed = True

    def trigger(self, why: str, kind: str = "window", detail: dict | None = None) -> None:
        with self._lock:
            if self.reason is not None or self.closed:
                return
            self.reason, self.kind, self.at, self.detail = why, kind, time.time(), detail
            rec = self.recorder
            if rec is not None:
                try:  # first, here and now: the recorder is told to stop
                    rec.request_stop()
                except Exception:  # noqa: BLE001 - stop() below tries again
                    pass
                # then it is waited for (and made to stop) in a thread of its own
                self._thread = threading.Thread(target=rec.stop, name="privacy-stop", daemon=True)
                self._thread.start()
            self.event.set()
        for wake in list(self.wakers):
            try:
                wake()
            except Exception:  # noqa: BLE001 - the stop itself has happened
                pass
        say(f"\n  PRIVACY STOP: {why}. The recording stops now.")
        if detail:
            say(f"  (the guard's reading: {detail})")

    def finish(self, timeout: float = 30.0) -> None:
        """Waits until the recording has stopped."""
        if self._thread is not None:
            self._thread.join(timeout)

    def info(self) -> dict | None:
        if self.reason is None:
            return None
        out = {"why": self.reason, "kind": self.kind, "at": self.at, "privacy": True}
        if self.detail:
            out["reading"] = self.detail
        return out


TYPE_STEP = re.compile(r"^\[\d+ ms\] type_text\b")


def typed_where(before: str | None, after: str | None, line: str) -> bool:
    """Did the agent's typing go into the page (a search box), from Safari's keyboard focus
    (RealMac.safari_focus: "page", "address", "other" or None) read as its type_text step was
    printed (before it typed) and as its result came (after)? Typing ending in Return moves
    the focus to the page even from the address field, so then only the first reading
    counts; without it, no."""
    if before is not None:
        return before == "page" and after != "address"
    return after == "page" and "\\n" not in line


def privacy_line_hook(stopper: PrivacyStop, director, google_open=None, focus=None):
    """For Agent.on_line: each line of the agent's output, the moment it comes. google_open():
    whether the guard's last reading had a Google page as the private window's current tab
    (RealMac.google_now): a scroll is a stop then, whatever the scene. focus(): where Safari's
    keyboard focus is (RealMac.safari_focus), read at each type_text step and each "Typed"
    result: typing is a stop unless it went into the page."""
    seen = {"before": None}

    def on_line(t: float, s: str) -> None:
        x = s.strip()
        if focus is not None and TYPE_STEP.match(x):
            seen["before"] = focus()
            return
        typed_in_page = None
        if x.startswith("-> Typed ") and x.rstrip(". ").endswith(" into Safari"):
            after = focus() if focus is not None else None
            typed_in_page = typed_where(seen["before"], after, x)
            seen["before"] = None
        hit = line_privacy(s, director.current, bool(google_open is not None and google_open()),
                           typed_in_page)
        if hit:
            stopper.trigger(*hit)
    return on_line


def wind_down(voice, agent, rec, stopper: PrivacyStop, tail: float) -> dict:
    """After the scenes. After a privacy stop: the recording first (it is already stopping),
    then the voice and the agent, at once. Otherwise: the agent's audio ends, it gets a moment
    to exit, the tail is recorded, and the recording stops. Returns when each happened."""
    t = {}
    if stopper.reason is None:
        voice.end()
        if not agent.wait_exit(time.time() + 5):
            agent.stop()
        if not stopper.event.wait(tail):  # the tail; a privacy stop cuts it short
            t["tail_end"] = time.time()
    if stopper.reason is not None:
        stopper.finish()
    rec.stop()
    stopper.close()  # what comes after the recording is not in it
    t["recording_stopped"] = time.time()
    voice.close_now()
    if agent.proc.poll() is None and not agent.wait_exit(time.time() + 3, halt=False):
        agent.stop()
    t["agent_stopped"] = time.time()
    return t


# ---------------------------------------------------------------- reading other apps' menus
# Read only, through Accessibility. Titles are matched in every language with the apps' own
# strings; items are also found by their keys (Safari: Shift-Command-B is the Favorites bar,
# Shift-Command-L the sidebar; Calculator: Command-1 is Basic).

def app_strings(folders: list[str], keys: list[str]) -> dict[str, set]:
    """{key: the key's text in every language} from the apps' Localizable tables."""
    import glob
    import plistlib
    found = {k: {k} for k in keys}
    for base in folders:
        tables = []
        try:
            with open(os.path.join(base, "Localizable.loctable"), "rb") as fh:
                tables += [v for v in plistlib.load(fh).values() if isinstance(v, dict)]
        except Exception:  # noqa: BLE001 - not there, or not a plist
            pass
        for p in glob.glob(os.path.join(base, "*.lproj", "Localizable.strings")):
            try:
                with open(p, "rb") as fh:
                    d = plistlib.load(fh)
                if isinstance(d, dict):
                    tables.append(d)
            except Exception:  # noqa: BLE001 - a text .strings file: English is known anyway
                continue
        for t in tables:
            for k in keys:
                v = t.get(k)
                if isinstance(v, str) and v.strip():
                    found[k].add(v.strip())
    return found


_SAFARI_BARS = {"favorites": ["Favorites Bar"],
                "sidebar": ["Sidebar", "Bookmarks Sidebar", "Reading List Sidebar"]}
_SAFARI_BAR_KEYS = {"favorites": ("b", 1), "sidebar": ("l", 1)}  # kAXMenuItemModifierShift = 1


def safari_strings() -> dict[str, set]:
    return app_strings(["/System/Library/PrivateFrameworks/Safari.framework/Resources",
                        "/Applications/Safari.app/Contents/Resources"],
                       [f"{w} {n}" for ns in _SAFARI_BARS.values() for n in ns
                        for w in ("Hide", "Show")])


_CALC_MODES = {"basic": ["Basic", "Basic_Menu"], "scientific": ["Scientific", "Scientific_Menu"],
               "programmer": ["Programmer", "Programmer_Menu"],
               "math notes": ["Math Notes", "Math_Menu"]}
_CALC_KEYS = {"1": "basic", "2": "scientific", "3": "programmer"}  # Command-1 to 3


def calculator_strings() -> dict[str, set]:
    return app_strings(["/System/Applications/Calculator.app/Contents/Resources",
                        "/Applications/Calculator.app/Contents/Resources"],
                       [k for ks in _CALC_MODES.values() for k in ks] +
                       ["Hide History", "Show History"])


def safari_bars(items: list[dict], strings: dict[str, set]) -> dict[str, str | None]:
    """From Safari's menu items (title, char, mods): is the Favorites bar or the sidebar
    "shown", "hidden", or can it not be told (None)? A menu offering 'Hide ...' means it is
    shown."""
    out: dict[str, str | None] = {}
    for what, names in _SAFARI_BARS.items():
        hide = set().union(*(strings.get("Hide " + n, {"Hide " + n}) for n in names))
        show = set().union(*(strings.get("Show " + n, {"Show " + n}) for n in names))
        state = None
        for it in items:
            t = str(it.get("title") or "").strip()
            if t in hide:
                state = "shown"
                break
            if t in show:
                state = "hidden"
        out[what] = state
    return out


def calculator_state(items: list[dict], strings: dict[str, set]) -> dict:
    """From Calculator's menu items: its mode (the ticked one of Basic, Scientific, Programmer
    and Math Notes, known by their titles in any language or by Command-1 to 3; None if it
    cannot be told) and whether its History (before macOS 15: its Paper Tape) shows:
    "shown", "hidden" or None."""
    titles = {m: set().union(*(strings.get(k, {k}) for k in ks)) for m, ks in _CALC_MODES.items()}

    def mode_of(it: dict) -> str | None:
        t = str(it.get("title") or "").strip()
        for m, names in titles.items():
            if t in names:
                return m
        return _CALC_KEYS.get(it.get("char", "")) if it.get("mods") == 0 else None
    ticked = {mode_of(it) for it in items if it.get("mark")} - {None}
    mode = ticked.pop() if len(ticked) == 1 else None
    hide = strings.get("Hide History", set()) | {"Hide History", "Hide Paper Tape"}
    show = strings.get("Show History", set()) | {"Show History", "Show Paper Tape"}
    seen = {str(it.get("title") or "").strip() for it in items}
    history = "shown" if seen & hide else "hidden" if seen & show else None
    return {"mode": mode, "history": history}


def _ax_ok(AS, v):
    """Missing attributes come back as an AXValue holding an error: None."""
    if v is not None and type(v).__name__ == "AXValueRef":
        try:
            if AS.AXValueGetType(v) == AS.kAXValueAXErrorType:
                return None
        except Exception:  # noqa: BLE001
            return None
    return v


def ax_get(AS, el, name: str):
    if el is None:
        return None
    try:
        err, v = AS.AXUIElementCopyAttributeValue(el, name, None)
    except Exception:  # noqa: BLE001
        return None
    return None if err else _ax_ok(AS, v)


def ax_menu_items(AS, pid: int, menus=None) -> list[dict]:
    """The items of an app's menus (not their submenus), read through Accessibility, without
    opening a menu: menu (its place in the menu bar), title, char and mods (its keys: mods 0 is
    Command alone, 1 adds Shift), mark (its check mark) and el (the item). menus: the places
    to read (the default: all). Titles stay in memory: never printed or saved."""
    app = AS.AXUIElementCreateApplication(pid)
    out: list[dict] = []
    for mi, top in enumerate(ax_get(AS, ax_get(AS, app, "AXMenuBar"), "AXChildren") or []):
        if menus is not None and mi not in menus:
            continue
        for menu in ax_get(AS, top, "AXChildren") or []:
            for it in ax_get(AS, menu, "AXChildren") or []:
                try:
                    err, vals = AS.AXUIElementCopyMultipleAttributeValues(
                        it, ["AXTitle", "AXMenuItemCmdChar", "AXMenuItemCmdModifiers",
                             "AXMenuItemMarkChar"], 0, None)
                except Exception:  # noqa: BLE001
                    err, vals = 1, None
                title, char, mods, mark = [None] * 4 if err or vals is None else \
                    [_ax_ok(AS, v) for v in vals]
                try:
                    mods = int(mods or 0)
                except (TypeError, ValueError):
                    mods = 0
                out.append({"menu": mi, "title": str(title or "").strip(),
                            "char": str(char or "").strip().lower(), "mods": mods,
                            "mark": str(mark or "").strip(), "el": it})
    return out


# ---------------------------------------------------------------- clips

class Clip:
    """One scene's voice: 16 kHz mono 16-bit samples, and where the speech is in it."""

    def __init__(self, sid: str, path: str, samples, note: str = "", name: str | None = None):
        import numpy as np
        self.sid, self.path, self.note = sid, path, note
        self.name = name or sid  # the clip's file name without its extension (--alt: another)
        self.samples = np.ascontiguousarray(samples, dtype="<i2")
        self.n = len(self.samples)
        self.dur = self.n / RATE
        x = self.samples.astype(np.float32) / 32768
        win = 160  # 10 ms
        k = len(x) // win
        rms = np.sqrt(np.mean(x[:k * win].reshape(k, win) ** 2, axis=1)) if k else np.zeros(0)
        loud = np.flatnonzero(rms > LOUD)
        if len(loud):
            self.speech = (loud[0] * 0.01, (loud[-1] + 1) * 0.01)
            gaps = np.diff(loud) - 1
            self.longest_gap = float(gaps.max() * 0.01) if len(gaps) else 0.0
        else:
            self.speech, self.longest_gap = None, 0.0


def read_audio(path: str):
    """16 kHz mono 16-bit samples of an audio file (converted with ffmpeg if need be)."""
    import numpy as np
    try:
        with wave.open(path, "rb") as w:
            if (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getcomptype()) == \
                    (1, 2, RATE, "NONE"):
                return np.frombuffer(w.readframes(w.getnframes()), "<i2").copy(), ""
    except (wave.Error, EOFError, OSError):
        pass
    r = subprocess.run([FFMPEG, "-v", "error", "-i", path, "-ac", "1", "-ar", str(RATE),
                        "-f", "s16le", "-"], capture_output=True, timeout=120)
    if r.returncode:
        raise ValueError(f"ffmpeg could not read {os.path.basename(path)}")
    return np.frombuffer(r.stdout, "<i2").copy(), \
        f"converted from {os.path.splitext(path)[1] or 'its format'} to 16 kHz mono"


def write_wav(path: str, samples) -> None:
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.astype("<i2").tobytes())


def find_clips(folder: str, ids: list[str], names: dict | None = None) -> tuple[dict, list]:
    """The clip of each scene id in folder: {id: Clip}, and the problems found. names: {id:
    the clip's name} where it is not the id (a fallback line, --alt)."""
    clips, problems = {}, []
    for sid in ids:
        name = (names or {}).get(sid) or sid
        path = next((os.path.join(folder, name + ext) for ext in
                     (".wav", ".m4a", ".aiff", ".aif", ".caf", ".mp3", ".flac")
                     if os.path.isfile(os.path.join(folder, name + ext))), None)
        if not path:
            problems.append(f"{name}: no clip ({name}.wav)")
            continue
        try:
            samples, note = read_audio(path)
        except (ValueError, subprocess.TimeoutExpired) as e:
            problems.append(f"{name}: {e}")
            continue
        clip = Clip(sid, path, samples, note, name=name)
        if not clip.speech:
            problems.append(f"{name}: the clip is silent (nothing above the agent's speech floor)")
            continue
        clips[sid] = clip
    return clips, problems


# ---------------------------------------------------------------- child processes

class Children:
    """The processes this script starts, and a watchdog that stops them if the script dies."""

    def __init__(self):
        self.procs: list[tuple[str, subprocess.Popen]] = []
        self.files: list[str] = []
        self.watchdog: subprocess.Popen | None = None

    def start_watchdog(self, log_path: str | None = None) -> None:
        err = open(log_path, "ab") if log_path else subprocess.DEVNULL
        self.watchdog = subprocess.Popen([sys.executable, THIS, "--watchdog"],
                                         stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                         stderr=err, start_new_session=True, text=True)
        if log_path:
            err.close()

    def _tell(self, line: str) -> None:
        if self.watchdog and self.watchdog.stdin:
            try:
                self.watchdog.stdin.write(line + "\n")
                self.watchdog.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                pass

    def add(self, name: str, proc: subprocess.Popen) -> subprocess.Popen:
        self.procs.append((name, proc))
        self._tell(f"pgid {proc.pid}")
        return proc

    def add_file(self, path: str) -> None:
        self.files.append(path)
        self._tell(f"file {path}")

    def add_unhide(self, pid: int) -> None:
        self._tell(f"unhide {pid}")

    def add_undock(self, wid: int) -> None:
        self._tell(f"undock {wid}")

    def pids(self) -> dict:
        return {name: p.pid for name, p in self.procs}

    def stop_all(self) -> None:
        for name, p in reversed(self.procs):
            if p.poll() is None:
                stop_process(p, signal.SIGINT, (4.0, 2.0, 2.0))
        for f in self.files:
            try:
                os.unlink(f)
            except FileNotFoundError:
                pass
            except OSError as e:
                say(f"  could not remove {short(f)}: {e.strerror}")

    def finish(self) -> None:
        """Everything is stopped: the watchdog can go."""
        self._tell("done")
        if self.watchdog:
            try:
                self.watchdog.stdin.close()
            except (BrokenPipeError, OSError):
                pass
            try:
                self.watchdog.wait(3)
            except subprocess.TimeoutExpired:
                stop_process(self.watchdog, signal.SIGTERM, (1.0, 1.0, 1.0))


def undock_script(wid: int) -> str:
    """AppleScript: Safari's window `wid` out of the Dock, if it is still there."""
    return (f'if application "Safari" is running then\ntell application "Safari"\n'
            f'if (exists window id {int(wid)}) then set miniaturized of window id {int(wid)} '
            f'to false\nend tell\nend if')


def watchdog_main() -> None:
    """Started by the script with a pipe; if the pipe closes before "done" (the script died),
    stops the script's children, removes its FIFO and shows the apps it hid again."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    groups, files, unhide, undock, done = [], [], [], [], False
    for line in sys.stdin:
        cmd, _, arg = line.strip().partition(" ")
        try:
            if cmd == "pgid":
                groups.append(int(arg))
            elif cmd == "file":
                files.append(arg)
            elif cmd == "unhide":
                unhide.append(int(arg))
            elif cmd == "undock":
                undock.append(int(arg))
            elif cmd == "done":
                done = True
        except ValueError:
            pass
    if done:
        return

    def alive(g):
        try:
            os.killpg(g, 0)
            return True
        except (ProcessLookupError, PermissionError):
            return False

    for sig, wait in ((signal.SIGINT, 4.0), (signal.SIGTERM, 2.0), (signal.SIGKILL, 0.5)):
        left = [g for g in groups if alive(g)]
        for g in left:
            try:
                os.killpg(g, sig)
            except (ProcessLookupError, PermissionError):
                pass
        end = time.time() + wait
        while time.time() < end and any(alive(g) for g in left):
            time.sleep(0.1)
    for f in files:
        try:
            os.unlink(f)
        except OSError:
            pass
    for wid in undock:  # the recorder is stopped (above): your Safari windows out of the Dock
        try:
            subprocess.run(["osascript", "-e", undock_script(wid)], capture_output=True,
                           timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass
    if unhide:
        try:
            import AppKit
            import Foundation
            apps = []
            for pid in unhide:
                app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
                if app:
                    app.unhide()
                    apps.append(app)
            end = time.time() + 3.0  # the run loop must turn for the requests to go out
            while apps and time.time() < end:
                Foundation.NSRunLoop.currentRunLoop().runUntilDate_(
                    Foundation.NSDate.dateWithTimeIntervalSinceNow_(0.2))
                apps = [a for a in apps if a.isHidden() and not a.isTerminated()]
        except Exception:
            pass


# ---------------------------------------------------------------- the voice: FIFO or speakers

class ClipMark:
    """When a clip reached the agent: the wall-clock time each 50 ms block was delivered (FIFO)
    or when afplay started (speakers)."""

    def __init__(self, clip: Clip):
        self.clip = clip
        self.block_times: list[float] = []
        self.t_spawn: float | None = None
        self.started, self.written = threading.Event(), threading.Event()
        self.stalled = 0.0

    def at(self, offset: float, end: bool = False) -> float | None:
        """Wall-clock time of a moment in the clip (offset s from its start): a block's audio
        happened during the 50 ms before it was delivered, as with a microphone. end=True: a
        moment that ends a stretch (a block boundary counts for the block before it)."""
        if self.t_spawn is not None:
            return self.t_spawn + offset
        if not self.block_times:
            return None
        k = math.ceil(offset / BLOCK_S - 1e-9) - 1 if end else int(offset / BLOCK_S + 1e-9)
        k = max(0, min(k, len(self.block_times) - 1))
        return self.block_times[k] - BLOCK_S + (offset - k * BLOCK_S)


class Feeder:
    """Writes 16 kHz mono s16le audio to a FIFO in real time, like a microphone: one 50 ms block
    every 50 ms, silence when there is no clip. Never sends ahead of time; if a write is held
    up for more than 0.1 s it is noted as a stall and the clock starts again (no catching up
    in a burst)."""

    def __init__(self, path: str, open_timeout: float = 600.0):
        self.path, self.open_timeout = path, open_timeout
        self.items: queue.Queue = queue.Queue()
        self.opened, self.finished = threading.Event(), threading.Event()
        self.stop_now = threading.Event()
        self.writes: list[tuple[int, float, float]] = []  # (block, wall time written, late s)
        self.stalls: list[tuple[float, float]] = []
        self.error: str | None = None
        self.k = 0
        self.t_open: float | None = None
        self.t_close: float | None = None  # when close_now was first called
        self.thread = threading.Thread(target=self._run, name="feeder", daemon=True)

    def start(self) -> "Feeder":
        self.thread.start()
        return self

    def play(self, clip: Clip) -> ClipMark:
        mark = ClipMark(clip)
        if self.finished.is_set():  # the agent's end is closed: nothing will be sent
            mark.started.set()
            mark.written.set()
        else:
            self.items.put(mark)
        return mark

    def end(self) -> None:
        """Close the FIFO after what is queued: the agent's audio input ends."""
        self.items.put(None)

    def close_now(self) -> None:
        """Close the FIFO now (what is queued is dropped)."""
        if self.t_close is None:
            self.t_close = time.time()
        self.stop_now.set()
        self.items.put(None)

    def _open(self) -> int | None:
        end = time.monotonic() + self.open_timeout
        while not self.stop_now.is_set() and time.monotonic() < end:
            try:  # succeeds once the agent has opened its end (it waits in open() for us)
                return os.open(self.path, os.O_WRONLY | os.O_NONBLOCK)
            except OSError as e:
                if e.errno != errno.ENXIO:
                    raise
            time.sleep(0.01)
        return None

    def _run(self) -> None:
        import numpy as np
        fd, cur, pos = None, None, 0
        zeros = bytes(2 * BLOCK)
        try:
            fd = self._open()
            if fd is None:
                self.error = "the agent never opened its audio input"
                return
            fcntl.fcntl(fd, fcntl.F_SETFL, fcntl.fcntl(fd, fcntl.F_GETFL) & ~os.O_NONBLOCK)
            self.t_open = time.time()
            self.opened.set()
            anchor_m, anchor_k = time.monotonic(), 0
            while not self.stop_now.is_set():
                if cur is None:
                    try:
                        item = self.items.get_nowait()
                    except queue.Empty:
                        item = False
                    if item is None:
                        break
                    if item:
                        cur, pos = item, 0
                if cur is not None:
                    chunk = cur.clip.samples[pos:pos + BLOCK]
                    pos += BLOCK
                    data = chunk.tobytes()
                    if len(chunk) < BLOCK:
                        data += bytes(2 * (BLOCK - len(chunk)))
                else:
                    data = zeros
                due = anchor_m + (self.k - anchor_k + 1) * BLOCK_S
                wait = due - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                view = memoryview(data)
                while view:
                    n = os.write(fd, view)
                    view = view[n:]
                done_m, now = time.monotonic(), time.time()
                late = done_m - due
                self.writes.append((self.k, now, late))
                if late > 0.1:  # held up: note it, and don't catch up in a burst
                    self.stalls.append((now, late))
                    anchor_m, anchor_k = done_m, self.k + 1
                    if cur is not None:
                        cur.stalled += late
                if cur is not None:
                    cur.block_times.append(now)
                    if len(cur.block_times) == 1:
                        cur.started.set()
                    if pos >= cur.clip.n:
                        cur.written.set()
                        cur = None
                self.k += 1
        except BrokenPipeError:
            self.error = "the agent closed its audio input"
        except Exception as e:  # noqa: BLE001 - reported, and the run stops
            self.error = f"{type(e).__name__}: {e}"
        finally:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            if cur is not None:
                cur.written.set()
            while True:  # wake anyone waiting for a clip that will not be sent now
                try:
                    item = self.items.get_nowait()
                except queue.Empty:
                    break
                if item:
                    item.started.set()
                    item.written.set()
            self.finished.set()

    def stats(self) -> dict:
        if len(self.writes) < 3:
            return {"blocks": len(self.writes)}
        ts = [t for _, t, _ in self.writes]
        gaps = [b - a for a, b in zip(ts, ts[1:])]
        lates = sorted(late for _, _, late in self.writes)
        span = ts[-1] - ts[0]
        return {"blocks": len(self.writes), "seconds_of_audio": round(len(self.writes) * BLOCK_S, 3),
                "wall_seconds": round(span + BLOCK_S, 3),
                "mean_interval_ms": round(1000 * span / (len(ts) - 1), 3),
                "min_interval_ms": round(1000 * min(gaps), 1),
                "max_interval_ms": round(1000 * max(gaps), 1),
                "late_ms_p50": round(1000 * lates[len(lates) // 2], 2),
                "late_ms_p99": round(1000 * lates[int(len(lates) * 0.99)], 2),
                "late_ms_max": round(1000 * lates[-1], 2),
                "stalls": [{"at": t, "seconds": round(s, 3)} for t, s in self.stalls]}


class Speaker:
    """--speakers: plays each clip out loud with afplay, for the real microphone."""

    def __init__(self, children: Children):
        self.children = children
        self.playing: list[subprocess.Popen] = []
        self.closed = False

    def play(self, clip: Clip) -> ClipMark:
        require_live()
        mark = ClipMark(clip)
        if self.closed:  # after a stop: nothing more is played
            mark.started.set()
            mark.written.set()
            return mark
        p = self.children.add("afplay", subprocess.Popen(
            ["afplay", clip.path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True))
        self.playing.append(p)
        mark.t_spawn = time.time()
        mark.started.set()

        def done():
            p.wait()
            mark.written.set()
        threading.Thread(target=done, daemon=True).start()
        return mark

    def end(self) -> None:
        pass

    def close_now(self) -> None:
        self.closed = True
        for p in self.playing:
            if p.poll() is None:
                try:
                    p.terminate()
                except OSError:
                    pass

    def stats(self) -> dict:
        return {"mode": "speakers (afplay): clip times are when afplay started, about ±0.2 s"}


# ---------------------------------------------------------------- the agent

class Agent:
    """agent.py (or the selftest's fake): its output, line by line, with the time each came.
    halt: an Event that ends every wait at once (a privacy stop); on_line(t, s): called with
    each line as it comes."""

    def __init__(self, cmd: list[str], cwd: str, children: Children, log_path: str,
                 halt: threading.Event | None = None, on_line=None):
        env = dict(os.environ, PYTHONUNBUFFERED="1")
        self.lines: list[tuple[float, str]] = []
        self.cond = threading.Condition()
        self.exit_t: float | None = None
        self.halt, self.on_line = halt, on_line
        self.t0 = time.time()
        self.log = open(log_path, "a", encoding="utf-8")
        self.proc = children.add("agent", subprocess.Popen(
            cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, start_new_session=True))
        self.thread = threading.Thread(target=self._read, name="agent-output", daemon=True)
        self.thread.start()

    def halted(self) -> bool:
        return self.halt is not None and self.halt.is_set()

    def wake(self) -> None:
        """Wakes whoever waits, to look at halt again."""
        with self.cond:
            self.cond.notify_all()

    def _read(self) -> None:
        for raw in iter(self.proc.stdout.readline, b""):
            t = time.time()
            s = raw.decode("utf-8", "replace").rstrip("\r\n")
            with self.cond:
                self.lines.append((t, s))
                self.cond.notify_all()
            if self.on_line is not None:
                try:
                    self.on_line(t, s)
                except Exception as e:  # noqa: BLE001 - a check must not stop the reading
                    say(f"  (line check failed: {type(e).__name__})")
            try:
                self.log.write(f"{t - self.t0:9.3f}  {scrub(s)}\n")
                self.log.flush()
            except ValueError:
                pass
            say(f"    agent | {s}")
        self.proc.wait()
        with self.cond:
            self.exit_t = time.time()
            self.cond.notify_all()
        try:
            self.log.close()
        except ValueError:
            pass

    @property
    def exited(self) -> bool:
        return self.exit_t is not None

    def wait_line(self, pred, until: float, stop_on_exit: bool = True):
        """The first line (t, s) for which pred(t, s) holds, waiting until `until` (wall time);
        None if it doesn't come (or the agent exits first, with stop_on_exit, or halt is set)."""
        i = 0
        with self.cond:
            while True:
                while i < len(self.lines):
                    t, s = self.lines[i]
                    i += 1
                    if pred(t, s):
                        return t, s
                if stop_on_exit and self.exit_t is not None:
                    return None
                left = until - time.time()
                if left <= 0 or self.halted():
                    return None
                self.cond.wait(min(left, 0.1))

    def wait_exit(self, until: float, halt: bool = True) -> bool:
        """True once the agent has exited; False at `until` (or when halt is set, with halt)."""
        with self.cond:
            while self.exit_t is None:
                left = until - time.time()
                if left <= 0 or (halt and self.halted()):
                    return False
                self.cond.wait(min(left, 0.1))
            return True

    def last_line_t(self, default: float) -> float:
        with self.cond:
            return self.lines[-1][0] if self.lines else default

    def between(self, a: float, b: float) -> list[tuple[float, str]]:
        with self.cond:
            return [(t, s) for t, s in self.lines if a <= t <= b]

    def stop(self) -> int | None:
        return stop_process(self.proc, signal.SIGINT, (5.0, 3.0, 2.0))


# ---------------------------------------------------------------- the screen recording

class Recorder:
    """ffmpeg writing Matroska whose timestamps are wall-clock times (Unix seconds,
    -use_wallclock_as_timestamps with -copyts), so frames line up with the agent's output and
    the voice. `source` is the input part of the command (avfoundation for the real screen)."""

    def __init__(self, children: Children, path: str, source: list[str], encoder: list[str],
                 stdin=None, feeder_proc: subprocess.Popen | None = None):
        self.path, self.feeder_proc = path, feeder_proc
        self.frames, self.errors = 0, []
        self.cmd = [FFMPEG, "-hide_banner", "-loglevel", "warning", "-nostats", *source,
                    "-copyts", *encoder, "-an", "-progress", "pipe:1", "-stats_period", "0.5",
                    "-f", "matroska", "-y", path]
        self.own_stdin = stdin is None
        self.proc = children.add("recorder", subprocess.Popen(
            self.cmd, stdin=subprocess.PIPE if stdin is None else stdin, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, start_new_session=True))
        self.t_start = time.time()
        self.t_stop: float | None = None  # when it was told to stop
        self._stop_lock, self._req_lock = threading.Lock(), threading.Lock()
        threading.Thread(target=self._progress, daemon=True).start()
        threading.Thread(target=self._stderr, daemon=True).start()

    def _progress(self) -> None:
        for line in iter(self.proc.stdout.readline, b""):
            if line.startswith(b"frame="):
                try:
                    self.frames = int(line.split(b"=", 1)[1])
                except ValueError:
                    pass

    def _stderr(self) -> None:
        for line in iter(self.proc.stderr.readline, b""):
            self.errors = (self.errors + [line.decode("utf-8", "replace").rstrip()])[-40:]

    def wait_frames(self, n: int = 5, timeout: float = 10.0) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if self.frames >= n:
                return True
            if self.proc.poll() is not None:
                return False
            time.sleep(0.1)
        return False

    def request_stop(self) -> None:
        """Tells the recording to stop, at once and without waiting (stop() waits for it)."""
        with self._req_lock:
            if self.t_stop is not None:
                return
            self.t_stop = time.time()
            if self.feeder_proc is not None:  # selftest: the frames come from a pipe
                try:
                    os.killpg(self.feeder_proc.pid, signal.SIGTERM)
                except (ProcessLookupError, PermissionError):
                    pass
            elif self.own_stdin and self.proc.poll() is None:
                try:
                    self.proc.stdin.write(b"q")
                    self.proc.stdin.flush()
                except (BrokenPipeError, OSError, ValueError):
                    pass

    def stop(self) -> int | None:
        """Stops the recording; any thread, any number of times (the others wait for it)."""
        self.request_stop()
        with self._stop_lock:
            if self.feeder_proc is not None:  # told by request_stop: give it a moment first
                try:
                    self.feeder_proc.wait(2.0)
                except subprocess.TimeoutExpired:
                    stop_process(self.feeder_proc, signal.SIGTERM, (2.0, 1.0, 1.0))
            try:
                return self.proc.wait(15)
            except subprocess.TimeoutExpired:
                return stop_process(self.proc, signal.SIGINT, (10.0, 3.0, 2.0))

    def info(self) -> dict:
        """First and last frame (wall-clock time), frame count and size of the recording."""
        p = probe(self.path)
        v = next(s for s in p["streams"] if s.get("codec_type") == "video")
        pts = packet_times(self.path)
        if not pts:
            raise RuntimeError("the screen recording has no frames")
        return {"file": os.path.basename(self.path), "first": pts[0], "last": pts[-1],
                "frames": len(pts), "width": int(v["width"]), "height": int(v["height"]),
                "codec": v.get("codec_name"),
                "sync": "wall-clock timestamps (ffmpeg -use_wallclock_as_timestamps -copyts)"}


class ScreencaptureRecorder:
    """--recorder screencapture: macOS's own recorder. Its first frame's time is estimated
    from when it stopped and its length (about ±0.3 s)."""

    def __init__(self, children: Children, path: str, max_s: int):
        require_live()
        self.path = path
        self.proc = children.add("recorder", subprocess.Popen(
            ["screencapture", "-v", "-x", "-C", "-D", "1", f"-V{max_s}", path],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            start_new_session=True))
        self.t_start, self.t_stop, self.errors = time.time(), None, []
        self._stop_lock, self._req_lock = threading.Lock(), threading.Lock()

    def wait_frames(self, n: int = 5, timeout: float = 10.0) -> bool:
        time.sleep(2.0)  # it gives no progress; give it a moment, and check it still runs
        return self.proc.poll() is None

    def request_stop(self) -> None:
        with self._req_lock:
            if self.t_stop is not None:
                return
            self.t_stop = time.time()
            if self.proc.poll() is None:
                try:
                    self.proc.stdin.write(b"x\n")
                    self.proc.stdin.flush()
                except (BrokenPipeError, OSError, ValueError):
                    pass

    def stop(self) -> int | None:
        self.request_stop()
        with self._stop_lock:
            try:
                return self.proc.wait(20)
            except subprocess.TimeoutExpired:
                return stop_process(self.proc, signal.SIGINT, (10.0, 3.0, 2.0))

    def info(self) -> dict:
        p = probe(self.path)
        v = next(s for s in p["streams"] if s.get("codec_type") == "video")
        dur = float(p["format"]["duration"])
        first = (self.t_stop or time.time()) - dur
        return {"file": os.path.basename(self.path), "first": first, "last": first + dur,
                "frames": int(v.get("nb_frames") or 0), "width": int(v["width"]),
                "height": int(v["height"]), "codec": v.get("codec_name"),
                "sync": "approximate: first frame = stop time - length (about ±0.3 s)"}


def encoders() -> set[str]:
    r = subprocess.run([FFMPEG, "-hide_banner", "-encoders"], capture_output=True, text=True,
                       timeout=30)
    return {m.group(1) for m in re.finditer(r"^\s*[VAS][\w.]{5}\s+(\S+)", r.stdout, re.M)}


def capture_encoder(have: set[str], software: bool = False) -> list[str]:
    if "h264_videotoolbox" in have and not software:
        return ["-c:v", "h264_videotoolbox", "-realtime", "1", "-b:v", "20M", "-bf", "0",
                "-g", "60", "-pix_fmt", "nv12", *COLOR_TAGS]
    return ["-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-crf", "20",
            "-bf", "0", "-g", "60", "-pix_fmt", "yuv420p", *COLOR_TAGS]


def start_recorder(children: Children, path: str, source: list[str], stdin=None,
                   feeder_proc=None, have: set[str] | None = None) -> Recorder:
    """Starts ffmpeg with the hardware encoder; if it fails at once, with libx264 instead."""
    have = encoders() if have is None else have
    rec = Recorder(children, path, source, capture_encoder(have), stdin, feeder_proc)
    if rec.wait_frames(3, 12):
        return rec
    if rec.proc.poll() is not None and feeder_proc is None and \
            "h264_videotoolbox" in " ".join(rec.cmd):
        say("  The hardware encoder did not start; trying libx264.")
        rec = Recorder(children, path, source, capture_encoder(have, software=True), stdin)
        if rec.wait_frames(3, 12):
            return rec
    stop_process(rec.proc)
    raise SetupError("The screen recording did not start: " +
                     scrub(" | ".join(rec.errors[-4:]) or "ffmpeg wrote no frames") +
                     ("" if feeder_proc is not None else ". If Screen Recording is allowed for "
                      "the app running this, try --recorder screencapture"))


# ---------------------------------------------------------------- the real Mac (live only)

class RealMac:
    """The scene setup, the checks after each scene, hiding other apps, and watching for
    windows that should not be there. Only after --record --yes: every action checks _LIVE."""

    CMD, SHIFT = 1 << 20, 1 << 17  # kCGEventFlagMaskCommand, kCGEventFlagMaskShift

    def __init__(self, work: str, children: Children, project: str | None = None):
        require_live()
        import AppKit
        import ApplicationServices
        import Quartz
        self.AppKit, self.Quartz, self.AS = AppKit, Quartz, ApplicationServices
        self.work, self.children = work, children
        self.project = project or os.path.dirname(HERE)  # the app's folder: agent, mac_actions
        self.probe_info: dict = {}  # what the find probe saw (yes/no and counts only)
        self.hidden: list[int] = []
        self.docked: list[int] = []  # your Safari windows put in the Dock for the take (dock)
        self.window: int | None = None  # the Safari private window (AppleScript id)
        self.safari_windows = 0  # Safari's windows with tabs before recording (safari_state)
        self.screen_pt: tuple | None = None  # the main screen's size in points (full screen)
        self.agent_pid: int | None = None
        self.seen: dict[str, list[float]] = {}
        self.gif_crop: dict | None = None  # the GIF's close-up, in points (gif_box)
        self.menus: dict = {}  # what the menus said (states only, never titles)
        # the longest a page opened the agent's way went without a web address in the probes,
        # and so how long the guard lets a tab go without one (blank_grace)
        self.blank_seen = 0.0
        self.blank_grace = blank_grace(0.0)
        # the guard's last reading had a Google page as the private window's current tab
        # (google_now): a scroll is then a privacy stop in any scene (line_privacy)
        self._google_now = False
        self._watch_stop = threading.Event()
        self._watch: threading.Thread | None = None
        self._guard: threading.Thread | None = None
        self._lineage: dict[int, bool] = {}  # pid -> the agent's (its overlay) or not
        self._own_pids: set[int] = set()
        self._frame = (0.0, 0.0, 0.0, 0.0)  # the visible frame, below the menu bar
        # --mask-right: points at the right edge, below the menu bar, covered in the video (a
        # floating strip that cannot be hidden); the demo's windows leave them free
        self.mask_right = 0.0

    # -- basics
    def osa(self, script: str, timeout: float = 120.0) -> str:
        require_live()
        try:
            r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True,
                               timeout=timeout)
        except subprocess.TimeoutExpired:
            raise SetupError("AppleScript did not answer in time. If macOS is asking whether "
                             "this app may control Safari or TextEdit, answer it and run again.")
        if r.returncode:
            err = r.stderr.strip()
            if "-1743" in err or "Not authorized" in err or "not allowed" in err:
                raise SetupError("macOS did not let this app control Safari or TextEdit. Allow "
                                 "it in System Settings > Privacy & Security > Automation, then "
                                 "run again.")
            raise SetupError("AppleScript failed: " + scrub(err)[-300:])
        return r.stdout.strip()

    @staticmethod
    def _lsappinfo(*args: str) -> str:
        try:
            return subprocess.run(["lsappinfo", *args], capture_output=True, text=True,
                                  timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""

    def pid_of(self, bid: str) -> int | None:
        """The app's pid as the system has it now. Two processes can carry one bundle id (a
        browser's helper was seen with TextEdit's): lsappinfo then answers nothing, so the
        ordinary app (a Dock icon) is taken, the newest; the Dock itself has none."""
        try:
            Regular = self.AppKit.NSApplicationActivationPolicyRegular
            apps = [a for a in (self.AppKit.NSRunningApplication
                                .runningApplicationsWithBundleIdentifier_(bid) or [])
                    if not a.isTerminated()]
            regular = [a for a in apps if a.activationPolicy() == Regular]
            pick = regular or (apps if len(apps) == 1 else [])
            if pick:
                a = max(pick, key=lambda a: a.launchDate().timeIntervalSince1970()
                        if a.launchDate() else 0.0)
                return int(a.processIdentifier())
        except Exception:  # noqa: BLE001 - lsappinfo instead
            pass
        m = re.search(r'"pid"\s*=\s*(\d+)', self._lsappinfo("info", "-only", "pid", "-app", bid))
        return int(m.group(1)) if m else None

    def app(self, bid: str):
        """The running app (NSRunningApplication), found by its pid as the system has it now."""
        pid = self.pid_of(bid)
        return None if pid is None else \
            self.AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)

    def front(self) -> str:
        """The bundle id of the app in front, asked of the system each time (as the agent
        does: NSWorkspace's answer goes stale in a process without a run loop)."""
        asn = self._lsappinfo("front")
        m = re.search(r'"CFBundleIdentifier"\s*=\s*"([^"]*)"',
                      self._lsappinfo("info", "-only", "bundleid", asn) if asn else "")
        return m.group(1) if m else ""

    def pump(self) -> None:
        """Lets AppKit catch up with which apps run and which are hidden."""
        import Foundation
        Foundation.NSRunLoop.currentRunLoop().runUntilDate_(
            Foundation.NSDate.dateWithTimeIntervalSinceNow_(0.2))

    def wait_front(self, bid: str, timeout: float) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if self.front() == bid:
                return True
            time.sleep(0.1)
        return False

    def open(self, bid: str, *paths: str) -> None:
        require_live()
        r = subprocess.run(["open", "-b", bid, *paths], capture_output=True, text=True,
                           timeout=60)
        if r.returncode:
            raise SetupError(f"Could not open {bid}: {scrub(r.stderr.strip())}")

    def key(self, code: int, flags: int, bid: str) -> None:
        """A key press for one app only: posted to its process (never to whatever is in front),
        and only while it is in front (checked right before)."""
        require_live()
        Q = self.Quartz
        pid = self.pid_of(bid)
        if pid is None:
            raise SetupError(f"{bid} is not running.")
        if not self.wait_front(bid, 5):
            raise SetupError(f"{bid} did not stay in front (a macOS question?), so no key was "
                             "pressed. Answer what macOS asks, then run again.")
        src = Q.CGEventSourceCreate(Q.kCGEventSourceStateHIDSystemState)
        for down in (True, False):
            e = Q.CGEventCreateKeyboardEvent(src, code, down)
            Q.CGEventSetFlags(e, flags)
            Q.CGEventPostToPid(pid, e)
            time.sleep(0.03)

    def menu_items(self, bid: str, menus=None) -> list[dict]:
        """The app's menu items, read through Accessibility (read only: no menu opens)."""
        require_live()
        pid = self.pid_of(bid)
        if pid is None:
            return []
        try:  # a busy app does not hold the setup up (2 s per question at most)
            self.AS.AXUIElementSetMessagingTimeout(self.AS.AXUIElementCreateSystemWide(), 2.0)
            return ax_menu_items(self.AS, pid, menus)
        except Exception:  # noqa: BLE001 - reported as "could not be read"
            return []

    def bounds(self) -> tuple[int, int, int, int]:
        """The main display's visible frame, as AppleScript bounds (left, top, right, bottom),
        without the band --mask-right covers."""
        scr = self.AppKit.NSScreen.screens()[0]
        f, v = scr.frame(), scr.visibleFrame()
        left = int(v.origin.x)
        top = int(f.size.height - (v.origin.y + v.size.height))
        return left, top, int(left + v.size.width - self.mask_right), int(top + v.size.height)

    def mask_box(self) -> dict | None:
        """The band --mask-right covers in the video, in points: right of the demo's windows,
        from below the menu bar to the bottom of the visible frame."""
        if self.mask_right <= 0:
            return None
        left, top, right, bottom = self.bounds()
        sf = self.AppKit.NSScreen.screens()[0].frame()
        return {"screen": [float(sf.size.width), float(sf.size.height)],
                "box": [float(right), float(top), float(sf.size.width) - right,
                        float(bottom - top)]}

    def project_module(self, name: str):
        """One of the app's own modules (agent, mac_actions), imported from its folder: the
        probe and the checks use its own search URL, screenshot and text recognition."""
        import importlib
        if self.project not in sys.path:
            sys.path.insert(0, self.project)
        return importlib.import_module(name)

    # -- setup
    def make_plan(self) -> str:
        """work/Apollo 11 notes.rtf, the sample document (plan_rtf), its page as wide as the window
        TextEdit gets (bounds), so that its right indent is 0.5 in from the window's edge."""
        left, _, right, _ = self.bounds()
        path = os.path.join(self.work, PLAN_NAME + ".rtf")
        with open(path, "w", encoding="ascii") as fh:
            fh.write(plan_rtf(right - left))
        return path

    def setup_calculator(self, menus_checked: bool = False) -> None:
        """Calculator in front, its display cleared (Escape twice, sent to Calculator only), then
        hidden. It must be in View > Basic without History: Calculator opens as it was left,
        and in Math Notes or with its History the agent's keys would go into your notes, or
        your sums would show. Read from its View menu; nothing is changed."""
        require_live()
        self.open(CALCULATOR)
        if not self.wait_front(CALCULATOR, 10):
            raise SetupError("Calculator did not come to the front.")
        time.sleep(0.5)
        st = calculator_state(self.menu_items(CALCULATOR), calculator_strings())
        self.menus["calculator"] = st
        fix = ("In Calculator choose View > Basic" + (" and View > Hide History"
               if st["history"] != "hidden" else "") + ", then run again. The script does not "
               "change it for you")
        if st["mode"] not in ("basic", None) or st["history"] == "shown":
            what = f"is in {st['mode'].title()}" if st["mode"] not in ("basic", None) else \
                "shows its History"
            raise SetupError(f"Calculator {what}: the demo would show it. {fix}.")
        if (st["mode"] is None or st["history"] is None) and not menus_checked:
            raise SetupError("Calculator's View menu could not be read, so it is not known "
                             f"whether it is in Basic without History. {fix}; once you have "
                             "checked it yourself, add --menus-checked.")
        for _ in range(2):
            self.key(53, 0, CALCULATOR)  # Escape: clears the display
            time.sleep(0.1)
        a = self.app(CALCULATOR)
        if a:
            a.hide()

    def textedit_windows(self) -> int:
        """How many titled windows TextEdit has open (a count only: never their names); 0 if it
        is not running (it is not started for this). Untitled helper windows macOS puts in the
        app (seen: a 53 x 48 pt one at the screen's left edge, not closeable) are not counted:
        nothing can be typed into them, and the guard still sees anything that shows. Windows
        that do not show are not counted either (such as an empty Untitled window TextEdit
        kept hidden after its document was closed, which AppleScript could not close)."""
        out = self.osa('if application "TextEdit" is not running then return "0"\n'
                       'tell application "TextEdit" to return (count of (every window whose '
                       'titled is true and visible is true)) as text',
                       timeout=20)
        return int(out or 0)

    def plan_windows(self) -> int:
        """How many TextEdit windows show the Pizza plan; 0 if TextEdit is not running."""
        out = self.osa('if application "TextEdit" is not running then return "0"\n'
                       'tell application "TextEdit" to return (count of (every window whose name '
                       f'starts with "{PLAN_NAME}")) as text', timeout=20)
        return int(out or 0)

    def setup_textedit(self, path: str) -> None:
        """TextEdit with the Pizza plan in the demo's window place, and the caret at the start
        of its empty third paragraph. It stops if TextEdit has any other window open: the demo
        would show it, and the agent could type into it."""
        require_live()
        others = self.textedit_windows()
        if others:
            raise SetupError(
                f"TextEdit has {others} window{'s' * (others != 1)} open. Close every TextEdit "
                f"window (save what you need; a {PLAN_NAME} left open by an earlier take too), "
                "then run again: the demo opens its own document, and the agent must not type "
                "into yours.")
        self.open(TEXTEDIT, path)
        for _ in range(60):
            if self.plan_windows():
                break
            time.sleep(0.25)
        else:
            raise SetupError(f"TextEdit did not open {PLAN_NAME}.rtf.")
        total = self.textedit_windows()
        if total != 1:
            raise SetupError(f"TextEdit has {total} windows open, not only {PLAN_NAME}. Close "
                             "the others, then run again.")
        left, top, right, bottom = self.bounds()
        self.osa('tell application "TextEdit" to set bounds of (first window whose name starts '
                 f'with "{PLAN_NAME}") to {{{left}, {top}, {right}, {bottom}}}')
        self.place_caret()

    # Accessibility on the Pizza plan's text (read, and the caret set once at setup)
    def _ax_type(self, *names: str) -> int:
        for n in names:
            v = getattr(self.AS, n, None)
            if v is not None:
                return int(v)
        raise SetupError(f"Accessibility's {names[0]} is missing from this Python's pyobjc.")

    def _ax_range(self, location: int, length: int):
        kind = self._ax_type("kAXValueCFRangeType", "kAXValueTypeCFRange")
        try:
            return self.AS.AXValueCreate(kind, (location, length))
        except Exception:  # noqa: BLE001 - a CFRange of its own instead of a tuple
            import CoreFoundation
            return self.AS.AXValueCreate(kind, CoreFoundation.CFRangeMake(location, length))

    def _ax_value(self, value, *names: str):
        """An AXValue's struct (CFRange, CGRect, CGPoint, CGSize), or None."""
        if value is None:
            return None
        try:
            ok, v = self.AS.AXValueGetValue(value, self._ax_type(*names), None)
        except Exception:  # noqa: BLE001
            return None
        return v if ok else None

    @staticmethod
    def _range_pair(r) -> tuple[int, int] | None:
        if r is None:
            return None
        loc, length = getattr(r, "location", None), getattr(r, "length", None)
        if loc is None or length is None:
            loc, length = r[0], r[1]
        return int(loc), int(length)

    def _find_role(self, el, role: str, depth: int = 0):
        if el is None or depth > 10:
            return None
        if ax_get(self.AS, el, "AXRole") == role:
            return el
        for kid in ax_get(self.AS, el, "AXChildren") or []:
            found = self._find_role(kid, role, depth + 1)
            if found is not None:
                return found
        return None

    def plan_text_area(self):
        """The Pizza plan window's text area (AXTextArea), or None. Window titles are only
        compared here, never kept or shown."""
        pid = self.pid_of(TEXTEDIT)
        if pid is None:
            return None
        app = self.AS.AXUIElementCreateApplication(pid)
        for w in ax_get(self.AS, app, "AXWindows") or []:
            title = ax_get(self.AS, w, "AXTitle")
            if isinstance(title, str) and title.startswith(PLAN_NAME):
                return self._find_role(w, "AXTextArea")
        return None

    def place_caret(self) -> None:
        """The caret after the notes' "Mission dates: " (CARET_AT), set through Accessibility
        (AXSelectedTextRange) and read back. Stops if it is not there: the date would be
        pasted in the wrong place."""
        require_live()
        area = None
        for _ in range(20):
            area = self.plan_text_area()
            if area is not None:
                break
            time.sleep(0.25)
        if area is None:
            raise SetupError(f"The text of TextEdit's {PLAN_NAME} window could not be found "
                             "through Accessibility. Allow this app in System Settings > Privacy "
                             "& Security > Accessibility, then run again.")
        value = ax_get(self.AS, area, "AXValue")
        if not isinstance(value, str) or value.rstrip("\n") != "\n".join(PLAN_PARAS):
            raise SetupError(f"TextEdit's {PLAN_NAME} window does not hold the sample text, so "
                             "the caret was not placed. Close TextEdit's windows, then run again.")
        want = (CARET_AT, 0)
        try:
            err = self.AS.AXUIElementSetAttributeValue(area, "AXSelectedTextRange",
                                                       self._ax_range(*want))
        except Exception as e:  # noqa: BLE001 - said below
            err = type(e).__name__
        time.sleep(0.2)
        got = self._range_pair(self._ax_value(ax_get(self.AS, area, "AXSelectedTextRange"),
                                              "kAXValueCFRangeType", "kAXValueTypeCFRange"))
        if err != 0 or got != want:
            raise SetupError(
                f"The caret could not be put after {PLAN_NAME}'s 'Mission dates: ' "
                f"through Accessibility (set: {'done' if err == 0 else err}; read back: "
                f"{'nothing' if got is None else 'another place'}), so the date would be "
                "pasted in the wrong place. Check that this app is allowed in System Settings > "
                "Privacy & Security > Accessibility, then run again.")
        say(f"  {PLAN_NAME}: the caret is after 'Mission dates: ' (read back)")

    def safari_ids(self) -> list[int]:
        return [int(x) for x in re.findall(r"\d+", self.osa(
            'tell application "Safari" to get id of every window'))]

    def new_private_window(self, before: set) -> str:
        """File > New Private Window, chosen through Accessibility on Safari's own menu (found
        by its keys, Shift-Command-N, in any language); if that cannot be done, Shift-Command-N
        sent to Safari only. Never a key to whatever app is in front. before: Safari's window
        ids until now (a press that answers late may still have opened the window)."""
        if not self.wait_front(SAFARI, 10):
            raise SetupError("Safari did not stay in front (a macOS question?). Answer what "
                             "macOS asks, then run again.")
        items = self.menu_items(SAFARI, menus=range(1, 4))  # File is the third menu
        item = next((it for it in items if it["char"] == "n" and it["mods"] == 1), None)
        if item is not None and self.front() == SAFARI:
            try:
                err = self.AS.AXUIElementPerformAction(item["el"], "AXPress")
            except Exception:  # noqa: BLE001 - the keys below instead
                err = -1
            if err == 0:
                return "File menu"
            end = time.time() + 3.0  # e.g. no answer within 2 s: it may come all the same
            while time.time() < end:
                time.sleep(0.2)
                if set(self.safari_ids()) - before:
                    return "File menu"
        self.key(45, self.CMD | self.SHIFT, SAFARI)  # Shift-Command-N
        return "Shift-Command-N"

    def setup_safari(self, normal: bool = False) -> None:
        """normal (--normal-window, only with your leave): a new NORMAL window instead of a
        private one. It has your cookies and history: Google may show your account, so every
        frame is checked for it before anything is published."""
        require_live()
        self.open(SAFARI)
        if not self.wait_front(SAFARI, 20):
            raise SetupError("Safari did not come to the front.")
        time.sleep(1.0)
        # The first AppleScript question: if macOS asks whether this app may control Safari,
        # it asks now, before any key or menu command, and Safari is brought back after
        before = set(self.safari_ids())
        self.open(SAFARI)
        if normal:  # a new window of its own, with the page: AppleScript makes it
            self.osa(f'tell application "Safari" to make new document with properties '
                     f'{{URL:"{START_URL}"}}')
            how = "Safari's 'make new document'"
        else:
            how = self.new_private_window(before)
        new: list[int] = []
        for _ in range(80):
            time.sleep(0.15)
            new = [i for i in self.safari_ids() if i not in before]
            if new:
                break
        if not new:
            raise SetupError(f"{how} did not open a new window in Safari." if normal else
                             f"{how} did not open a private window in Safari (is Private "
                             "Browsing turned off, for example by Screen Time?).")
        self.window = new[0]
        left, top, right, bottom = self.bounds()
        sf = self.AppKit.NSScreen.screens()[0].frame()
        self.screen_pt = (float(sf.size.width), float(sf.size.height))
        self.gif_crop = {"screen": [float(sf.size.width), float(sf.size.height)],
                         "box": gif_box(left, top, right - left, bottom - top)}
        self.osa(f'''tell application "Safari"
    set w to window id {self.window}
    set URL of current tab of w to "{START_URL}"
    set bounds of w to {{{left}, {top}, {right}, {bottom}}}
    set index of w to 1
end tell''')
        time.sleep(0.5)
        if not normal and self.private_locked((left, top, right, bottom)):
            raise SetupError(
                "Safari's Private Browsing is locked (Safari locks its private windows when the "
                "Mac locks), so the private window shows 'Private Browsing Is Locked' instead of "
                "a page. Unlock it yourself in Safari (Touch ID or your password), then run "
                "again.")
        self._safari_pid = self.pid_of(SAFARI)
        if not self._wait_tab(1, lambda u, n: START_NAME.lower() in n.lower(), 25):
            say("  The Moon page did not finish loading; going on.")

    def private_locked(self, box) -> bool:
        """Whether Safari's front window, if it has the private window's frame (box: left, top,
        right, bottom), is locked: it then shows 'Private Browsing Is Locked' with a password
        field (a secure text field) in place of the page. Read through Accessibility only:
        nothing is typed or pressed. False when it cannot be read."""
        AS = self.AS
        pid = self.pid_of(SAFARI)
        if pid is None:
            return False
        wins = ax_get(AS, AS.AXUIElementCreateApplication(pid), "AXWindows") or []
        if not wins:
            return False
        w = wins[0]
        try:
            p = AS.AXValueGetValue(ax_get(AS, w, "AXPosition"), AS.kAXValueCGPointType, None)[1]
            s = AS.AXValueGetValue(ax_get(AS, w, "AXSize"), AS.kAXValueCGSizeType, None)[1]
            frame = (p.x, p.y, p.x + s.width, p.y + s.height)
        except Exception:  # noqa: BLE001 - not read: no claim
            return False
        if any(abs(a - b) > 2 for a, b in zip(frame, box)):
            return False

        def secure(el, depth=0) -> bool:
            if el is None or depth > 16:
                return False
            if ax_get(AS, el, "AXSubrole") == "AXSecureTextField":
                return True
            return any(secure(k, depth + 1) for k in ax_get(AS, el, "AXChildren") or [])
        return secure(w)

    def check_safari_bars(self, menus_checked: bool = False) -> None:
        """Private windows show the same Favorites bar as your other windows, and the sidebar
        shows your bookmarks and Reading List. Read from Safari's View menu, with the private
        window in front (read only: nothing is shown, hidden or toggled)."""
        require_live()
        self.front_safari()
        items = []
        for idx in (4, 3, 5, 2):  # View is the fifth menu (Apple, Safari, File, Edit, View)
            got = self.menu_items(SAFARI, menus=[idx])
            if any((it["char"], it["mods"]) in _SAFARI_BAR_KEYS.values() for it in got):
                items = got
                break
        st = safari_bars(items, safari_strings())
        self.menus["safari"] = st
        shown = [{"favorites": "the Favorites bar", "sidebar": "the sidebar"}[k]
                 for k, v in st.items() if v == "shown"]
        if shown:
            raise SetupError(
                f"Safari shows {' and '.join(shown)} in the private window, with your own "
                "bookmarks. Hide it yourself (View > Hide Favorites Bar, View > Hide Sidebar), "
                "then run again; the script does not change it.")
        unknown = [k for k, v in st.items() if v is None]
        if unknown and not menus_checked:
            raise SetupError(
                "Safari's View menu could not be read (" + ", ".join(unknown) + "), so it is "
                "not known whether the private window shows the Favorites bar or the sidebar. "
                "Open Safari's View menu: it should offer 'Show Favorites Bar' and 'Show "
                "Sidebar'. Once you have checked, run again with --menus-checked.")

    def probe_sites(self) -> list[str]:
        """Opens each site the scenes open once, the way the agent opens pages (open -a Safari
        URL), checks that it lands in the private window, and closes the tab. Stops otherwise.
        Only with --no-google-check: google_check's own probe is the same test."""
        require_live()
        done = []
        for name, url in PROBE_URLS:
            idx = None
            try:
                idx = self.probe(url)
                done.append(name)
            finally:
                self.close_probe_tabs([idx])
        return done

    def probe_take5(self) -> list[str]:
        """Before recording: opens YouTube's search for the video and Wikipedia's Apollo 11
        article once each, the way the agent opens pages (probe: each must land in the private
        window), waits for it to load, and closes its tab again. YouTube asking for consent, a
        sign-in or a robot check stops the run: Safari keeps private tabs apart, so the scene
        would show it too. Returns what it saw, for run.json's notes (no page text)."""
        require_live()
        seen = []
        for name, url in PROBE_URLS:
            idx = None
            try:
                idx = self.probe(url)
                loaded = self._wait_tab(idx, lambda u, n: bool(n) and not no_address(u), 25)
                time.sleep(1.0)
                u, _ = self.tab(idx)
                parts = urllib.parse.urlsplit(u)
                host = parts.hostname or ""
                if name.startswith("youtube"):
                    if host.startswith("consent.") or not is_youtube(u):
                        raise SetupError(
                            "YouTube shows a consent page (or sent the page elsewhere) in the "
                            "private window: Safari keeps private tabs apart, so the first "
                            "scene would show it too.")
                    if parts.path != "/results":
                        raise SetupError("YouTube's search did not show its results in the "
                                         "private window (a sign-in or robot check?).")
                focus = self.safari_focus()
                seen.append(f"{name}: {'loaded' if loaded else 'still loading after 25 s'}, "
                            f"keyboard focus: {focus or 'not read'}")
            finally:
                self.close_probe_tabs([idx])
        return seen

    def close_probe_tabs(self, opened) -> None:
        """After a probe: closes the tabs it opened (their indexes in the private window,
        highest first) that show a Google page (www.google.de, consent.google.com...) or no
        address yet, never the window's first tab or another site's; then makes tab 1 the
        current tab. check_start_window looks at the result before recording. It runs in the
        probes' finally: an error here never hides the probe's own."""
        w = self.window
        for i in sorted({i for i in opened if i is not None}, reverse=True):
            if i <= 1:
                continue  # the window's own tab (the Moon page): a probe never opens it
            try:
                u, _ = self.tab(i)
                if no_address(u) or is_google(u) or is_youtube(u) or is_wiki(u):
                    self.osa(f'tell application "Safari" to close tab {i} of window id {w}')
            except Exception:  # noqa: BLE001 - gone already, or not read: check_start_window
                pass
        try:
            self.osa(f'tell application "Safari" to set current tab of window id {w} to '
                     f'tab 1 of window id {w}')
        except Exception:  # noqa: BLE001 - as above
            pass

    def check_start_window(self, wait_s: float = 5.0) -> None:
        """Before recording: the private window has its one tab, NASA's Moon page, as
        its current tab (a probe's tab that stayed open would be in the video, and would count
        against MAX_TABS). Read again for up to wait_s (a tab that is still
        closing, a page still loading); stops otherwise."""
        require_live()
        why = wait_start_window(lambda: self.safari_state(timeout=20), wait_s)
        if why:
            raise SetupError(f"The Safari private window is not ready to record: {why}. Close "
                             "any other tab in it, make sure it shows the Moon page, and run "
                             "again.")

    def tab(self, index) -> tuple[str, str]:
        out = self.osa(f'''tell application "Safari"
    set t to tab {index} of window id {self.window}
    set u to ""
    set n to ""
    try
        set u to URL of t
        if u is missing value then set u to ""
    end try
    try
        set n to name of t
        if n is missing value then set n to ""
    end try
    return u & linefeed & n
end tell''')
        u, _, n = out.partition("\n")
        return u.strip(), n.strip()

    def _wait_tab(self, index, ok, timeout: float) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            u, n = self.tab(index)
            if u and ok(u, n):
                return True
            time.sleep(0.5)
        return False

    CONSENT = ("before you continue to google", "bevor sie zu google weitergehen",
               "avant d'accéder à google", "antes de ir a google", "antes de continuar a google",
               "prima di continuare su google", "voordat je verdergaat naar google",
               "zanim przejdziesz do google", "innan du fortsätter till google")
    ACCEPT = ("accept all", "alle akzeptieren", "tout accepter", "aceptar todo", "accetta tutto",
              "alles accepteren", "zaakceptuj wszystko", "godkänn alla", "aceitar tudo")
    REJECT = ("reject all", "alle ablehnen", "tout refuser", "rechazar todo", "rifiuta tutto",
              "alles afwijzen", "odrzuć wszystko", "avvisa alla", "rejeitar tudo")

    @classmethod
    def google_state(cls, url: str, name: str, text: str = "") -> str:
        """What a Google tab shows: results, consent, sign-in, robot check, loading or other.
        Google's consent question can be a page of its own or a dialog over the results, so
        the tab's text is read too (Safari gives it without JavaScript)."""
        if not url or not name:
            return "loading"
        parts = urllib.parse.urlsplit(url)
        host, low = parts.hostname or "", text.lower()
        if host.startswith("consent.") or any(c in low for c in cls.CONSENT) or (
                any(a in low for a in cls.ACCEPT) and any(r in low for r in cls.REJECT)):
            return "consent"
        if "/sorry/" in parts.path or "unusual traffic" in low:
            return "robot check"
        if host.startswith("accounts.") or "stay signed out" in low:
            return "sign-in"
        if "google." in host and parts.path.startswith("/search"):
            return "results"
        return "other"

    def tab_text(self, index) -> str:
        try:
            return self.osa(f'tell application "Safari" to get text of tab {index} of window id '
                            f'{self.window}', timeout=20)
        except SetupError:
            return ""

    def google_tab(self, index) -> str:
        u, n = self.tab(index)
        return self.google_state(u, n, self.tab_text(index) if u and n else "")

    def probe(self, url: str) -> int:
        """Opens url the way the agent opens pages (open -a Safari URL, with the private window
        in front) and returns the new tab's index in that window. If Safari put the page
        anywhere else, closes what it opened and stops: the agent's pages would go there too."""
        require_live()
        self.front_safari()
        before = self.safari_state()
        ids = set(self.safari_ids())
        r = subprocess.run(["open", "-a", "Safari", url], capture_output=True, text=True,
                           timeout=30)
        if r.returncode:
            raise SetupError("Could not open a page in Safari: " + scrub(r.stderr.strip()))
        end = time.time() + 15
        while time.time() < end:
            time.sleep(0.3)
            new = [i for i in self.safari_ids() if i not in ids]
            if new:
                for i in new:  # windows this probe opened: they hold only its page
                    self.osa(f'tell application "Safari" to close window id {i}')
                raise SetupError(NOT_PRIVATE + " (it opened a new window).")
            st = self.safari_state()
            if st["tabs"] > before["tabs"]:
                old = before["urls"]
                idx = next((i + 1 for i, u in enumerate(st["urls"])
                            if i >= len(old) or u != old[i]), st["tabs"])
                self._time_blank(idx, st["urls"][idx - 1] if idx <= len(st["urls"]) else "")
                return idx
            if st["front"] != self.window:
                mine = urllib.parse.urlsplit(url).query.split("&")[0]
                if mine in self.osa('tell application "Safari" to get URL of current tab of '
                                    'front window'):
                    self.osa('tell application "Safari" to close current tab of front window')
                raise SetupError(NOT_PRIVATE + " (it opened in another window).")
        raise SetupError("Safari did not open the test page within 15 s.")

    def _time_blank(self, idx: int, url: str) -> None:
        """How long the page just opened (the agent's way) went without a web address in its
        new tab: Safari may give the address only once the page starts to load. The guard
        then lets a tab go that long, and more (blank_grace), before it takes it for a new
        tab's Start Page, so that the agent's own pages do not stop the recording."""
        t0, was_blank = time.time(), no_address(url)
        while no_address(url) and time.time() - t0 < 5.0:
            time.sleep(0.1)
            try:
                urls = self.safari_state(timeout=5)["urls"]
            except (SetupError, ValueError, IndexError, subprocess.SubprocessError):
                return
            url = urls[idx - 1] if idx <= len(urls) else "(closed)"
        if was_blank:
            self.blank_seen = max(self.blank_seen, round(time.time() - t0, 2))
            self.blank_grace = blank_grace(self.blank_seen)

    def _wait_google(self, index, timeout: float = 25.0) -> str:
        state, end = "loading", time.time() + timeout
        while time.time() < end:
            state = self.google_tab(index)
            if state not in ("loading", "other"):
                break
            time.sleep(0.5)
        return state

    def google_check(self, wait_s: float) -> str:
        """Before recording: opens a Google search the way the agent will, so a page that
        lands outside the private window is caught now. If Google asks for consent, sign-in or
        a robot check, shows it and waits for you to answer it there, then checks that another
        new tab gets results straight away. Closes its tabs. Returns what it saw."""
        require_live()
        w, opened = self.window, []
        try:
            idx = self.probe(GOOGLE_WARM)
            opened.append(idx)
            state = found = self._wait_google(idx)
            if state == "results":
                return "results straight away"
            if state not in ("consent", "sign-in", "robot check"):
                raise SetupError(f"The Google test page did not load (it shows: {state}).")
            self.osa(f'tell application "Safari" to set current tab of window id {w} to '
                     f'tab {idx} of window id {w}')
            say(f"\n  Google shows a {state} page in the private window. Answer it there "
                f"yourself (for consent, 'Reject all' is fine); waiting up to {wait_s:.0f} s...")
            end = time.time() + wait_s
            while time.time() < end and state != "results":
                time.sleep(1.0)
                state = self.google_tab(idx)
            if state != "results":
                raise SetupError(f"Google still shows a {state} page.")
            say("  Thanks. Checking that a new tab gets results straight away...")
            idx2 = self.probe(GOOGLE_WARM2)
            opened.append(idx2)
            state = self._wait_google(idx2)
            if state != "results":
                raise SetupError(
                    f"Google asks again in each new private tab ({state}): Safari keeps private "
                    "tabs apart, so the search scene would show it too. Recording where Google "
                    "asks nothing, or answering it on camera, are the ways round this.")
            return f"{found}, answered before recording"
        finally:
            self.close_probe_tabs(opened)

    def window_bounds(self) -> tuple[int, int, int, int]:
        """The private window's place, AppleScript bounds (left, top, right, bottom), points."""
        out = self.osa(f'tell application "Safari" to get bounds of window id {self.window}',
                       timeout=20)
        nums = [int(float(x)) for x in re.findall(r"-?\d+(?:\.\d+)?", out)]
        if len(nums) != 4:
            raise SetupError("The private window's place could not be read.")
        return nums[0], nums[1], nums[2], nums[3]

    def read_address(self) -> dict:
        """Text recognition of the screen as it is now, with mac_actions' own screenshot and
        read_text: ocr_address for the private window (counts and yes/no; nothing is kept)."""
        mac_actions = self.project_module("mac_actions")
        shot = mac_actions.screenshot()
        return ocr_address(mac_actions.read_text(shot.full), shot.bounds, self.window_bounds())

    def probe_find(self) -> dict:
        """Before recording: the find scene's own search, agent.search_url(FIND_QUERY) (the URL
        the agent builds), opened once in the private window the way the agent opens pages.
        Checks that "Old Fulton" is in the tab's text, and that text recognition reads it in
        the window's top 60% with nothing scrolled; says whether the whole address is on one
        line (yes/no only). Tries once more if a check fails, then stops. Its tab is closed
        again, so the window starts with its one tab. Google is never scrolled."""
        require_live()
        url = self.project_module("agent").search_url(FIND_QUERY)
        w, last = self.window, ""
        for attempt in (1, 2):
            idx = None
            try:
                idx = self.probe(url)
                state = self._wait_google(idx)
                if state != "results":
                    last = f"Google showed: {state}"
                    say(f"  Find probe {attempt}: {last}")
                    continue
                in_text, end = False, time.time() + 15
                while time.time() < end:
                    if ADDRESS_KEY.lower() in self.tab_text(idx).lower():
                        in_text = True
                        break
                    time.sleep(1.0)
                time.sleep(1.5)  # the answer at the top can come in after the page
                self.osa(f'tell application "Safari" to set current tab of window id {w} to '
                         f'tab {idx} of window id {w}')
                self.front_safari()
                time.sleep(0.8)
                ocr = self.read_address()
                self.probe_info = {"attempt": attempt, "address_in_text": in_text,
                                   "ocr_hits": ocr["hits"], "one_line": ocr["one_line"]}
                yes = {True: "yes", False: "no"}
                say(f"  Find probe {attempt}: the address in the page's text: {yes[in_text]}; "
                    f"read in the window's top {OCR_PART:.0%}: {yes[ocr['hits'] > 0]}; the "
                    f"whole address on one line: {yes[bool(ocr['one_line'])]}")
                if in_text and ocr["hits"]:
                    return self.probe_info
                last = "the address was not " + ("read near the top of the window" if in_text
                                                 else "in the page's text")
            finally:
                self.close_probe_tabs([idx])
        raise SetupError(
            f"The find scene's search did not show the address near the top twice running "
            f"({last}). Google's answer changes from load to load: run again in a minute, or "
            "check the search yourself in a private window.")

    def hide_others(self) -> None:
        require_live()
        self.pump()
        ws = self.AppKit.NSWorkspace.sharedWorkspace()
        for a in ws.runningApplications():
            if a.activationPolicy() != self.AppKit.NSApplicationActivationPolicyRegular:
                continue
            if (a.bundleIdentifier() or "") in (SAFARI, TEXTEDIT) or a.isHidden():
                continue
            if a.processIdentifier() == os.getpid():
                continue
            a.hide()  # its answer says nothing: it can be NO for an app that hides
            self.hidden.append(int(a.processIdentifier()))
            self.children.add_unhide(int(a.processIdentifier()))

    def unhide(self) -> None:
        if self.hidden:
            self.pump()
        apps = []
        for pid in self.hidden:
            a = self.AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
            if a:
                a.unhide()
                apps.append(a)
        # unhide() is only a request: the run loop has to turn for it to reach the apps (a
        # process that exits straight after it leaves them hidden)
        end = time.time() + 3.0
        while apps and time.time() < end:
            self.pump()
            apps = [a for a in apps if a.isHidden() and not a.isTerminated()]
        self.hidden = []

    def dock_safari(self) -> None:
        """Puts Safari's other windows (yours) in the Dock for the take: going full screen
        moves the private window to a space of its own, and on the way Safari calls your
        window its front one, and the screen may show it. undock() brings them back after the
        recording; the watchdog does, if the script dies."""
        require_live()
        out = self.osa(f'''tell application "Safari"
    set out to ""
    repeat with x in windows
        try
            if (id of x) is not {self.window} and visible of x and not miniaturized of x then
                set miniaturized of x to true
                set out to out & ((id of x) as text) & " "
            end if
        end try
    end repeat
    return out
end tell''')
        for v in out.split():
            self.docked.append(int(v))
            self.children.add_undock(int(v))
        if self.docked:
            time.sleep(0.8)  # the windows' way to the Dock, before the recording starts

    def undock(self) -> None:
        """Your Safari windows out of the Dock again (dock_safari), after the recording."""
        for wid in self.docked:
            try:
                self.osa(undock_script(wid), timeout=10)
            except Exception:  # noqa: BLE001 - it stays in the Dock: a click brings it back
                say("  (a Safari window of yours is still in the Dock: click it there)")
        self.docked = []

    def front_safari(self) -> None:
        require_live()
        self.osa(f'''tell application "Safari"
    activate
    set index of window id {self.window} to 1
end tell''')
        if not self.wait_front(SAFARI, 10):
            raise SetupError("Safari did not stay in front.")
        time.sleep(0.5)
        state = self.safari_state()
        if state["front"] != self.window:
            raise SetupError("The Safari private window is not in front.")
        self.safari_windows = state["windows"]

    def keep_front(self) -> None:
        """The private window in front again, if the agent's start took the focus."""
        require_live()
        if self.front() != SAFARI:
            self.front_safari()

    # -- checks (read only)
    def safari_state(self, timeout: float = 120.0) -> dict:
        """The private window, read: front (the id of Safari's front window), wins (Safari's
        windows front to back: id, number of tabs or -1 for a window without tabs, bounds;
        parse_windows), windows (how many have tabs), tabs, current (the index of its current
        tab), urls, and screen (the screen's size, to tell a full-screen window). Safari is
        never started for it: if it is not running, {"running": False} with no window."""
        out = self.osa(f'''if application "Safari" is not running then return "not running"
tell application "Safari"
    set w to window id {self.window}
    set f to 0
    try
        set f to id of front window
    end try
    set winfo to ""
    repeat with x in windows
        set i to 0
        set k to -1
        set b to ""
        set m to ""
        try
            set i to id of x
        end try
        try
            if miniaturized of x then set m to " m"
        end try
        try
            set k to count of tabs of x
        end try
        try
            set bb to bounds of x
            set b to ((item 1 of bb) as text) & "," & ((item 2 of bb) as text) & "," & ((item 3 of bb) as text) & "," & ((item 4 of bb) as text)
        end try
        set winfo to winfo & (i as text) & " " & (k as text) & " " & b & m & ";"
    end repeat
    set out to (f as text) & linefeed & winfo
    set out to out & linefeed & ((count of tabs of w) as text) & linefeed & ((index of current tab of w) as text)
    repeat with t in tabs of w
        set u to ""
        try
            set u to URL of t
            if u is missing value then set u to ""
        end try
        set out to out & linefeed & u
    end repeat
    return out
end tell''', timeout=timeout)
        st = parse_safari_state(out)
        if st.get("wins") is not None and getattr(self, "screen_pt", None):
            st["screen"] = self.screen_pt
        return st

    def google_now(self) -> bool:
        """For the line check (privacy_line_hook): did the guard's last reading have a Google
        page as the private window's current tab?"""
        return self._google_now

    def guard_start(self, stopper: PrivacyStop) -> None:
        """While recording: reads the private window every GUARD_S s, and stops the recording
        (stopper) at once if a page or tab may show something private (safari_privacy): a
        page outside the private window, a new tab's Start Page (a tab without a web address
        for longer than blank_grace), more tabs than the scenes open. If the window cannot be
        read twice running, looks at Safari's front window. Each reading also says whether
        Google is the current tab (google_now). An unexpected error counts as a reading that
        failed: the guard keeps going."""
        def run():
            blank: dict = {}
            fails = address = 0
            while not self._watch_stop.wait(GUARD_S):
                if stopper.event.is_set():
                    return
                try:
                    st = self.safari_state(timeout=5)
                    self._google_now = google_current(st)
                    why, kind, blank = safari_privacy(st, self.window, self.safari_windows,
                                                      blank, now=time.time(),
                                                      grace=self.blank_grace)
                    fails = 0
                except Exception:  # noqa: BLE001 - a reading that failed; never a dead guard
                    fails += 1
                    if fails >= 2:
                        try:  # the private window may be gone: what is in front now? Its
                            # id and number of tabs (Safari not running counts as a window with
                            # tabs: the next page would open in a new, not private, window)
                            front, ftabs = (int(v) for v in self.osa(
                                'if application "Safari" is not running then return "0 1"\n'
                                'tell application "Safari"\nset k to -1\ntry\n'
                                'set k to count of tabs of front window\nend try\n'
                                'return ((id of front window) as text) & " " & (k as text)\n'
                                'end tell', timeout=5).split())
                        except Exception:  # noqa: BLE001 - not known: read again
                            continue
                        # a window without tabs in front (full screen's toolbar, a video's
                        # full-screen window) is no page: read again
                        if front != self.window and ftabs > 0:
                            stopper.trigger("the private window is no longer Safari's front "
                                            "window", "window", {"front": front,
                                                                 "front_tabs": ftabs,
                                                                 "window": self.window})
                            return
                    continue
                if why:
                    stopper.trigger(why, kind, reading_summary(st, self.window))
                    return
                # two readings running (not a page opening from another app for a moment)
                address = address + 1 if self.safari_focus() == "address" else 0
                if address >= 2:
                    stopper.trigger("Safari's address field kept the keyboard focus: its list "
                                    "shows your Favorites, bookmarks and history", "tab")
                    return
        self._guard = threading.Thread(target=run, daemon=True, name="safari-guard")
        self._guard.start()

    @staticmethod
    def where(url: str) -> str:
        p = urllib.parse.urlsplit(url or "")
        return f"{p.hostname or ''}{p.path}"

    def textedit_doc(self) -> list[dict] | None:
        """The Pizza plan's paragraphs with each character's font and size (parse_doc), read
        through AppleScript; None if TextEdit is not running (it is not started for this) or
        the document is not open. Read only; nothing of it is logged."""
        out = self.osa(f'''if application "TextEdit" is not running then return "none"
tell application "TextEdit"
    set ds to (every document whose name starts with "{PLAN_NAME}")
    if (count of ds) is 0 then return "none"
    set d to item 1 of ds
    set RS to character id {ord(DOC_RS)}
    set US to character id {ord(DOC_US)}
    set AppleScript's text item delimiters to "|"
    set n to count of paragraphs of text of d
    set out to "doc" & RS & (n as text)
    repeat with i from 1 to n
        set p to ""
        set f to ""
        set z to ""
        try
            set p to (paragraph i of text of d) as text
        end try
        try
            set f to (font of every character of paragraph i of text of d) as text
        end try
        try
            set z to (size of every character of paragraph i of text of d) as text
        end try
        set out to out & RS & p & US & f & US & z
    end repeat
    set AppleScript's text item delimiters to ""
    return out
end tell''', timeout=30)
        return parse_doc(out)

    def textedit_centred(self) -> bool | None:
        """Is the title centred (is_centred)? Read up to three times, half a second apart,
        while neither way below can be read (TextEdit can be busy just after a menu command)."""
        got = None
        for _ in range(3):
            got = self._centred_once()
            if got is not None:
                return got
            time.sleep(0.5)
        return got

    def _centred_once(self) -> bool | None:
        """Is the title centred (is_centred)? Its paragraph's alignment, as Accessibility gives
        it (AXATextAlignmentValue: 2 centred, 0 left, as read from TextEdit), or its first
        character's x (AXBoundsForRange) against the text area's place and width. None: neither
        could be read."""
        AS = self.AS
        area = self.plan_text_area()
        if area is None:
            return None
        alignment = char_x = area_x = area_w = None
        try:
            rng = self._ax_range(0, 1)
        except Exception:  # noqa: BLE001 - nothing to measure with
            return None
        try:
            err, attr = AS.AXUIElementCopyParameterizedAttributeValue(
                area, "AXAttributedStringForRange", rng, None)
            if err == 0 and attr is not None and attr.length():
                attrs, _ = attr.attributesAtIndex_effectiveRange_(0, None)
                for k, v in dict(attrs or {}).items():
                    if str(k) == "AXATextAlignmentValue" and isinstance(v, int):
                        alignment = int(v) == 2
                        break
                    if hasattr(v, "alignment"):
                        alignment = int(v.alignment()) == int(self.AppKit.NSTextAlignmentCenter)
                        break
        except Exception:  # noqa: BLE001 - the x below instead
            alignment = None
        try:
            err, b = AS.AXUIElementCopyParameterizedAttributeValue(area, "AXBoundsForRange",
                                                                   rng, None)
            rect = self._ax_value(b if err == 0 else None, "kAXValueCGRectType",
                                  "kAXValueTypeCGRect")
            pos = self._ax_value(ax_get(AS, area, "AXPosition"), "kAXValueCGPointType",
                                 "kAXValueTypeCGPoint")
            size = self._ax_value(ax_get(AS, area, "AXSize"), "kAXValueCGSizeType",
                                  "kAXValueTypeCGSize")
            if rect is not None and pos is not None and size is not None:
                char_x, area_x, area_w = float(rect.origin.x), float(pos.x), float(size.width)
        except Exception:  # noqa: BLE001 - not known
            pass
        return is_centred(alignment, char_x, area_x, area_w)

    def check(self, sid: str, scene: dict | None = None) -> dict:
        """Did the scene do what the final script says (scene_verdict)? Read only; it logs
        yes/no and counts only. After every scene the private window is read first: something
        private on screen stops the run (abort, privacy). scene: the Director's record (its
        lines, and whether the agent exited). Any error while reading fails the scene
        (check_failed: the run stops after a scene in CHECK_ABORTS); it never ends the run
        with a traceback while the recording goes on."""
        scene = scene or {}
        facts: dict = {"lines": [x[1] if isinstance(x, (list, tuple)) else x
                                 for x in scene.get("lines") or []]}
        try:
            st = self.safari_state(timeout=20)
        except Exception:  # noqa: BLE001 - not read: said below for Safari's scenes
            st = None
        if st is not None:
            # after the scene, a tab without a web address is a new tab: no second look
            why, kind, _ = safari_privacy(st, self.window, self.safari_windows, {}, grace=0.0)
            if why:
                return {"ok": False, "abort": True, "privacy": True, "kind": kind,
                        "tabs": st.get("tabs"), "why": why,
                        "reading": reading_summary(st, self.window)}
        facts["safari"] = st or {}
        try:
            urls, cur_i = (st or {}).get("urls") or [], (st or {}).get("current") or 0
            if sid in ("youtube", "click", "pause", "wiki", "fullscreen") and \
                    0 < cur_i <= len(urls):
                facts["name"] = self.tab(cur_i)[1]
            if sid == "pause":
                facts["clip"] = self.clipboard_text()
            if sid in ("notes", "fullscreen"):
                facts["front"] = self.front()
            if sid == "notes":
                facts["doc"] = self.textedit_doc()
            if sid == "fullscreen":
                facts["fullscreen"] = self.window_fullscreen()
            if sid == "stop":
                facts["exited"] = bool(scene.get("exited"))
            v = scene_verdict(sid, facts)
        except Exception as e:  # noqa: BLE001 - the scene fails; its type only is said
            return check_failed(sid, e)
        if st is None and sid in SAFARI_SCENES:
            v.update(ok=False, why="; ".join(x for x in (v.get("why"), "the private window "
                                                         "could not be read") if x))
        return v

    def calculator_shows(self, value: str) -> bool | None:
        try:
            import ApplicationServices as AS
        except ImportError:
            return None
        a = self.app(CALCULATOR)
        if not a:
            return False
        found = [False]

        def walk(el, depth):
            if depth > 14 or found[0]:
                return
            for attr in ("AXValue", "AXTitle", "AXDescription"):
                err, v = AS.AXUIElementCopyAttributeValue(el, attr, None)
                if err == 0 and isinstance(v, str) and \
                        "".join(ch for ch in re.sub(r"[\s,  ]", "", v)
                                if unicodedata.category(ch) != "Cf") == value:
                    found[0] = True
                    return
            err, kids = AS.AXUIElementCopyAttributeValue(el, "AXChildren", None)
            if err == 0 and kids:
                for k in kids:
                    walk(k, depth + 1)
        try:
            walk(AS.AXUIElementCreateApplication(a.processIdentifier()), 0)
        except Exception:  # noqa: BLE001 - best effort
            return None
        return found[0]

    # -- watching for windows that should not be there (names of apps only, never titles)
    def safari_focus(self) -> str | None:
        """Where the keyboard focus is while Safari is the app in front: "page" (in a web page:
        a search box, the page itself), "address" (a text field outside the page: the address
        field), "other" (a button, the tab bar) or None (another app in front, or not read).
        Read through Accessibility only; any thread."""
        try:
            AS = self.AS
            app = ax_get(AS, AS.AXUIElementCreateSystemWide(), "AXFocusedApplication")
            if app is None:
                return None
            err, pid = AS.AXUIElementGetPid(app, None)
            want = getattr(self, "_safari_pid", None) or self.pid_of(SAFARI)
            if err != 0 or not want or int(pid) != int(want):
                return None
            el = first = ax_get(AS, app, "AXFocusedUIElement")
            if el is None:
                return "other"
            for _ in range(80):
                if el is None:
                    break
                if ax_get(AS, el, "AXRole") == "AXWebArea":
                    return "page"
                el = ax_get(AS, el, "AXParent")
            return "address" if ax_get(AS, first, "AXRole") in (
                "AXTextField", "AXComboBox", "AXSearchField", "AXTextArea") else "other"
        except Exception:  # noqa: BLE001 - not read
            return None

    def window_fullscreen(self) -> bool | None:
        """Is Safari's focused window full screen (the private window, or the window a video
        goes full screen in)? Its AXFullScreen; else its frame against the screen's. None if
        not read."""
        try:
            AS = self.AS
            pid = self.pid_of(SAFARI)
            if not pid:
                return None
            app = AS.AXUIElementCreateApplication(pid)
            w = ax_get(AS, app, "AXFocusedWindow") or ax_get(AS, app, "AXMainWindow")
            if w is None:
                return None
            fs = ax_get(AS, w, "AXFullScreen")
            if fs is not None:
                return bool(fs)
            p = AS.AXValueGetValue(ax_get(AS, w, "AXPosition"), AS.kAXValueCGPointType, None)[1]
            s = AS.AXValueGetValue(ax_get(AS, w, "AXSize"), AS.kAXValueCGSizeType, None)[1]
            sf = self.AppKit.NSScreen.screens()[0].frame()
            return (abs(p.x) < 2 and abs(p.y) < 2 and abs(s.width - sf.size.width) < 2
                    and abs(s.height - sf.size.height) < 2)
        except Exception:  # noqa: BLE001 - not read
            return None

    def clipboard_text(self) -> str | None:
        """The clipboard's plain text, compared with the video's title by scene_verdict (never
        logged or kept); None if it has none."""
        try:
            s = self.AppKit.NSPasteboard.generalPasteboard().stringForType_(PLAIN_TEXT)
            return None if s is None else str(s)
        except Exception:  # noqa: BLE001 - not read
            return None

    def close_window(self) -> bool:
        """After the recording: closes the window this run opened (its video stops; full screen
        ends with it). Nothing else is closed."""
        if self.window is None or getattr(self, "window_closed", False):
            return False
        try:
            self.osa(f'tell application "Safari" to close window id {self.window}', timeout=20)
            self.window_closed = True
        except Exception:  # noqa: BLE001 - left open: said at the end
            return False
        return True

    def own_pids(self) -> set[int]:
        """The processes whose windows belong in the video: Safari, TextEdit, the Dock, the
        Window Server (the pointer) and this script."""
        pids = {os.getpid()}
        for bid in (SAFARI, TEXTEDIT, DOCK):
            pid = self.pid_of(bid)
            if pid:
                pids.add(pid)
        try:
            r = subprocess.run(["pgrep", "-x", "WindowServer"], capture_output=True, text=True,
                               timeout=5)
            pids |= {int(x) for x in r.stdout.split()}
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
        return pids

    def allowed(self, pid, name: str) -> bool:
        """A window that belongs: one of own_pids (found again if an app restarts), or one of
        the agent's processes (its gold pointer, overlay.py, is a child of agent.py)."""
        try:
            pid = int(pid)
        except (TypeError, ValueError):
            return name == "Window Server"
        if pid in self._own_pids or name == "Window Server":
            return True
        if pid not in self._lineage:
            mine = bool(self.agent_pid) and descends_from(pid, self.agent_pid, parent_pid)
            if not mine:  # or a process started from the project's overlay.py (paths may
                try:      # have spaces: "Application Support")
                    args = subprocess.run(["ps", "-o", "args=", "-p", str(pid)],
                                          capture_output=True, text=True, timeout=5).stdout
                    mine = re.search(r"(^|/)overlay\.py(\s|$)", args.strip()) is not None
                except (OSError, subprocess.SubprocessError):
                    pass
            self._lineage[pid] = mine
            if not mine:  # an app may have restarted: look again
                self._own_pids = self.own_pids()
                if pid in self._own_pids:
                    self._lineage.pop(pid, None)
                    return True
        return self._lineage[pid]

    def windows_now(self) -> list[str]:
        """Apps (names only) with a window that would show in the recording now, over the
        private window or around it (visible_strangers)."""
        Q = self.Quartz
        wins = Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly |
                                            Q.kCGWindowListExcludeDesktopElements,
                                            Q.kCGNullWindowID) or []
        return visible_strangers(list(wins), self.allowed, self._frame)

    def _set_frame(self) -> None:
        left, top, right, bottom = self.bounds()  # on the main thread (AppKit)
        self._frame = (left, top, right - left, bottom - top)

    def check_screen_clear(self) -> None:
        """Before recording: no window of another app over the private window (Picture in
        Picture, floating panels, a notification...). hide_others hides only ordinary apps."""
        require_live()
        self._own_pids = self.own_pids()
        self._set_frame()
        names: list[str] = []
        for _ in range(3):  # a notification goes away: look three times, 1 s apart
            names = self.windows_now()
            if not names:
                return
            time.sleep(1.0)
        raise SetupError("These apps show a window over the screen that would be recorded: "
                         + ", ".join(names) + ". Close it (Picture in Picture, a floating "
                         "panel, a notification), then run again.")

    def watch_start(self) -> None:
        """While recording: every GUARD_S s, notes each app with a window that shows in the
        recording and should not (windows there from the start included), with when it was
        first and last seen. A window during the video's part holds the video back."""
        self._own_pids = self.own_pids()
        self._set_frame()

        def run():
            while not self._watch_stop.wait(GUARD_S):
                now = time.time()
                try:
                    names = self.windows_now()
                except Exception:  # noqa: BLE001 - one missed look
                    continue
                for owner in names:
                    span = self.seen.setdefault(owner, [now, now])
                    span[1] = now
        self._watch = threading.Thread(target=run, daemon=True, name="window-watch")
        self._watch.start()

    def watch_stop(self) -> None:
        self._watch_stop.set()


# ---------------------------------------------------------------- running the scenes

class Director:
    """Feeds each scene's clip, waits until the agent has finished, holds, goes on."""

    stop_early = False  # --stop-early: the first scene that fails ends the run

    def __init__(self, agent: Agent, voice, clips: dict, ids: list[str], hold: float,
                 timeout: float, idle: float, check=None, hold_extra: dict | None = None,
                 stop_wait: float = 10.0, stopper: PrivacyStop | None = None,
                 said: dict | None = None, captions: dict | None = None):
        self.agent, self.voice, self.clips, self.ids = agent, voice, clips, ids
        self.hold, self.timeout, self.idle, self.check = hold, timeout, idle, check
        # each scene's line and caption (plan_scenes: --alt changes them); else SCENES'
        self.said = {**SAID, **(said or {})}
        self.captions = {**SCENE_CAPTION, **(captions or {})}
        self.stop_wait = stop_wait
        self.hold_extra = HOLD_EXTRA if hold_extra is None else hold_extra
        self.stopper = stopper
        self.current: str | None = None  # the scene being run
        self.results: list[dict] = []
        self.aborted: str | None = None
        self.privacy = False

    def halted(self) -> bool:
        return self.stopper is not None and self.stopper.event.is_set()

    def _wait(self, ev: threading.Event, timeout: float) -> bool:
        """ev.wait(timeout), cut short by a privacy stop."""
        end = time.time() + timeout
        while not ev.is_set() and not self.halted():
            left = end - time.time()
            if left <= 0:
                break
            ev.wait(min(left, 0.1))
        return ev.is_set()

    def _stopped(self, r: dict) -> dict:
        s = self.stopper
        return {**r, "status": "stopped", "abort": True, "privacy": True,
                "why": "privacy stop: " + (s.reason or "") if s else "stopped"}

    def wait_ready(self, timeout: float) -> float:
        got = self.agent.wait_line(lambda t, s: s.strip() == "Listening...", time.time() + timeout)
        if not got and self.halted():  # a privacy stop while it started: run() ends at once
            return time.time()
        if not got:
            tail = " | ".join(s for _, s in self.agent.lines[-6:])
            raise SetupError("The agent did not start listening" +
                             (" (it stopped)" if self.agent.exited else " in time") +
                             (f": {scrub(tail)}" if tail else "."))
        return got[0]

    def run(self) -> list[dict]:
        for sid in self.ids:
            if self.halted():
                break
            self.current = sid
            r = self.scene(sid)
            self.results.append(r)
            say(f"  [{sid}] {r['status']}" + (f": done {r['done_after']:.1f} s after the speech "
                                               "ended" if r.get("done_after") is not None else "")
                + (f" ({r['why']})" if r.get("why") else ""))
            if r.get("privacy"):
                self.privacy = True
            if r.get("abort"):
                self.aborted = r.get("why") or r["status"]
                break
            if self.stop_early and r["status"] == "failed":
                self.aborted = f"stopped early: {sid} failed"
                break
        if self.halted():
            self.privacy = True
            self.aborted = "privacy stop: " + (self.stopper.reason or "")
        return self.results

    def scene(self, sid: str) -> dict:
        clip, agent = self.clips[sid], self.agent
        r: dict = {"id": sid, "said": self.said.get(sid, sid),
                   "caption_text": self.captions.get(sid, ""), "clip_s": round(clip.dur, 3),
                   "speech_s": [round(x, 3) for x in clip.speech],
                   "clip_file": getattr(clip, "name", clip.sid) + ".wav"}
        if agent.exited:
            return {**r, "status": "not run", "why": "the agent had stopped", "abort": True}
        say(f"\n  [{sid}] “{r['said']}”")
        mark = self.voice.play(clip)
        self._wait(mark.started, 10)
        self._wait(mark.written, clip.dur + 15)
        if self.halted():
            if mark.block_times or mark.t_spawn is not None:
                r.update(clip_start=mark.at(0), clip_end=mark.at(clip.dur, end=True))
            return self._stopped(r)
        if not mark.block_times and mark.t_spawn is None:
            return {**r, "status": "not run", "abort": True,
                    "why": getattr(self.voice, "error", None) or "the clip was not sent"}
        r.update(clip_start=mark.at(0), clip_end=mark.at(clip.dur, end=True),
                 speech_start=mark.at(clip.speech[0]), speech_end=mark.at(clip.speech[1], end=True))
        if mark.stalled:
            r["stalled_s"] = round(mark.stalled, 3)
        t_end = r["speech_end"]
        if r["said"].lower().strip(" .!?") in EXIT_WORDS:
            if agent.wait_exit(t_end + self.stop_wait):
                r["done"], r["status"] = agent.exit_t, "ok"
            elif self.halted():
                return self._stopped(r)
            else:  # end its audio: an agent that missed the words stops now
                self.voice.end()
                ended = agent.wait_exit(time.time() + 8)
                r["status"] = "failed"
                r["why"] = "the agent did not stop when told" + (
                    "; it stopped when its audio input ended" if ended else "")
            self._finish(r, time.time(), mark)
            return r
        deadline = t_end + self.timeout
        after, status = t_end, None
        while status is None:
            busy = max(agent.last_line_t(t_end), t_end)
            got = agent.wait_line(lambda t, s, a=after: t > a and s.strip() == "Listening...",
                                  min(deadline, busy + self.idle))
            if got:
                t_l = got[0]
                more = agent.wait_line(lambda t, s, a=t_l: t > a and s.strip() != "",
                                       t_l + self.hold + self.hold_extra.get(sid, 0.0))
                if more:  # it went on: wait for it to be done again
                    after = more[0]
                    continue
                status = "stopped" if self.halted() else "listening"
            elif self.halted():
                status = "stopped"
            elif agent.exited:
                status, r["why"] = "agent stopped", "the agent stopped"
            elif time.time() >= deadline:
                status, r["why"] = "timeout", f"not done {self.timeout:.0f} s after the speech"
            elif time.time() >= max(agent.last_line_t(t_end), t_end) + self.idle:
                status, r["why"] = "no response", f"no output for {self.idle:.0f} s"
        r["status"] = status
        if status == "stopped":
            r.update({k: v for k, v in self._stopped(r).items() if k != "status"})
        self._finish(r, time.time(), mark)
        if status in ("timeout", "agent stopped", "no response") or r.get("waiting_for_yes"):
            r["abort"] = True
        return r

    def _finish(self, r: dict, t_end: float, mark: ClipMark) -> None:
        lines = self.agent.between(r["clip_start"] - 0.2, max(t_end, time.time()))
        r["lines"] = [[round(t, 3), scrub(s)] for t, s in lines]
        heard = [scrub(m.group(1)) for _, s in lines
                 if (m := re.match(r"heard> (.*?)\s{3}\[", s))]
        results = [(t, s.strip()[3:]) for t, s in lines if s.startswith("    -> ")]
        bad = [(t, x) for t, x in results
               if x.lower().startswith(("failed", "stopped", "waiting"))]
        good = [(t, x) for t, x in results if (t, x) not in bad]
        # agent.py's words for a scene in trouble (scene_trouble); a hold stops the take
        trouble, hold = scene_trouble(s for _, s in lines)
        r["heard"] = heard
        r["results"] = [[round(t, 3), scrub(x)] for t, x in results]
        r["steps"] = step_count(lines)
        r["exited"] = bool(self.agent.exited)
        if trouble:
            r["trouble"] = len(trouble)
        if "done" not in r:  # the stop scene sets it: the agent's exit
            r["done"] = good[-1][0] if good else None
        if hold:
            r["waiting_for_yes"] = True
        if r["status"] == "listening":
            if bad or trouble or not good:
                r["status"] = "failed"
                why = [x for _, x in bad] + [scrub(s) for s in trouble if not s.startswith("->")]
                r["why"] = "; ".join(dict.fromkeys(why)) or "no action"
            else:
                r["status"] = "ok"
        if r.get("done") is not None:
            r["done_after"] = round(r["done"] - r["speech_end"], 3)
        if self.check and not self.halted():  # whatever the status: privacy stops all
            t_check = time.time()
            try:
                c = self.check(r["id"], r)
            except Exception as e:  # noqa: BLE001 - the scene fails; the run goes on or stops
                c = check_failed(r["id"], e)
            # how long the check took (it runs after the hold, before the next scene)
            r["check_s"] = round(time.time() - t_check, 2)
            if c:
                r["check"] = c
                if c.get("ok") is False and r["status"] == "ok":
                    r["status"], r["why"] = "failed", c.get("why", "check failed")
                if c.get("abort"):
                    r["abort"] = True
                if c.get("privacy"):
                    self.privacy = r["privacy"] = True
                    if self.stopper is not None:  # the recording stops first
                        self.stopper.trigger(c.get("why") or "privacy", c.get("kind", "window"))


# ---------------------------------------------------------------- drawing (from make_demo.py)

FONTS: dict = {}


def rgb(hexstr: str, alpha: float = 1.0):
    import Quartz
    r, g, b = (int(hexstr[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return Quartz.CGColorCreateSRGB(r, g, b, alpha)


class Canvas:
    """A transparent picture to draw on, y going down; png() writes it."""

    def __init__(self, w: int, h: int):
        import Quartz
        self.Q = Quartz
        self.w, self.h = w, h
        self.buf = bytearray(w * h * 4)
        cs = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
        self.ctx = Quartz.CGBitmapContextCreate(self.buf, w, h, 8, w * 4, cs,
                                                Quartz.kCGImageAlphaPremultipliedLast)

    def rect(self, x, y, w, h, fill, alpha=1.0) -> None:
        Q = self.Q
        Q.CGContextSetFillColorWithColor(self.ctx, rgb(fill, alpha))
        Q.CGContextFillRect(self.ctx, Q.CGRectMake(x, self.h - y - h, w, h))

    def _line(self, s, size, color, weight):
        import AppKit
        import CoreText
        import Foundation
        key = (size, weight)
        if key not in FONTS:
            FONTS[key] = AppKit.NSFont.systemFontOfSize_weight_(
                size, getattr(AppKit, f"NSFontWeight{weight.title()}"))
        attrs = {CoreText.kCTFontAttributeName: FONTS[key],
                 CoreText.kCTForegroundColorAttributeName: rgb(color)}
        return CoreText.CTLineCreateWithAttributedString(
            Foundation.NSAttributedString.alloc().initWithString_attributes_(s, attrs))

    def width(self, s, size, weight="regular") -> float:
        """How wide s is at this size, unshrunk."""
        import CoreText
        return CoreText.CTLineGetTypographicBounds(self._line(s, size, TEXT, weight),
                                                   None, None, None)[0]

    def text(self, s, x, y, size, color=TEXT, weight="regular", max_w=None,
             align="left") -> float:
        """Writes s with the top of its line at y, from x (align left), around it (center) or
        up to it (right); shrinks it (then cuts it with …) to max_w. Returns its width."""
        import CoreText
        line = self._line(s, size, color, weight)
        w, asc, desc, _ = CoreText.CTLineGetTypographicBounds(line, None, None, None)
        while max_w and w > max_w and size > 12:
            size -= 1
            line = self._line(s, size, color, weight)
            w, asc, desc, _ = CoreText.CTLineGetTypographicBounds(line, None, None, None)
        if max_w and w > max_w:
            line = CoreText.CTLineCreateTruncatedLine(line, max_w, CoreText.kCTLineTruncationEnd,
                                                      self._line("…", size, color, weight))
            w = CoreText.CTLineGetTypographicBounds(line, None, None, None)[0]
        x -= {"left": 0.0, "center": w / 2, "right": w}[align]
        self.Q.CGContextSetTextPosition(self.ctx, x, self.h - (y + asc))
        CoreText.CTLineDraw(line, self.ctx)
        return w

    def pointer(self, x, y, scale) -> None:
        """The gold pointer (ARROW) with its tip at (x, y), and the ring of its click."""
        Q, ctx, r = self.Q, self.ctx, 8.5 * scale
        Q.CGContextSetLineWidth(ctx, 1.1 * scale)
        Q.CGContextSetStrokeColorWithColor(ctx, rgb(GOLD, 0.6))
        Q.CGContextStrokeEllipseInRect(ctx, Q.CGRectMake(x - r, self.h - y - r, 2 * r, 2 * r))
        points = [(x + a * scale, self.h - y - b * scale) for a, b in ARROW]
        Q.CGContextMoveToPoint(ctx, *points[0])
        for p in points[1:]:
            Q.CGContextAddLineToPoint(ctx, *p)
        Q.CGContextClosePath(ctx)
        Q.CGContextSetLineJoin(ctx, Q.kCGLineJoinRound)
        Q.CGContextSetFillColorWithColor(ctx, rgb(GOLD))
        Q.CGContextSetStrokeColorWithColor(ctx, rgb("#4a3000"))
        Q.CGContextDrawPath(ctx, Q.kCGPathFillStroke)

    def png(self, path: str) -> None:
        import Foundation
        Q = self.Q
        img = Q.CGBitmapContextCreateImage(self.ctx)
        dest = Q.CGImageDestinationCreateWithURL(Foundation.NSURL.fileURLWithPath_(path),
                                                 "public.png", 1, None)
        Q.CGImageDestinationAddImage(dest, img, None)
        Q.CGImageDestinationFinalize(dest)


# The band: the spoken line on top (CAPTION: bright while its clip plays, then dim); under it
# on the left the note ("done X.X s after you stopped talking", gold, from the done time) with
# the scene's steps ("· N steps"), and on the right the scene's caption (SCENE_CAP, from its
# clip on); the label at the foot, always
CAPTION = dict(x=36, y=14, size=30, weight="semibold")
NOTE = dict(x=36, y=58, size=20, weight="medium")
SCENE_CAP = dict(right=W - 36, y=58, size=20, weight="semibold")
LABEL_POS = dict(x=36, y=BAND - 30, size=14)
NOTE_MAX = "stopped 99.9 s after you stopped talking  ·  9 steps"  # the widest note
ROW_GAP = 40  # px at least between the note and the caption


def steps_text(n: int | None) -> str:
    return "" if not n else f"{n} step" + ("s" if n != 1 else "")


def caption_room(cv: Canvas) -> float:
    """The widest a caption may be: the row under the spoken line, less the widest note."""
    return SCENE_CAP["right"] - NOTE["x"] - cv.width(NOTE_MAX, NOTE["size"],
                                                     NOTE["weight"]) - ROW_GAP


def band_pngs(scenes: list[dict], label: str, folder: str, duration: float) -> list:
    """The band under the screen: (png, from, to) in seconds of the recording's part of the
    video; None: always shown."""
    os.makedirs(folder, exist_ok=True)
    out = []
    cv = Canvas(W, BAND)
    cv.rect(0, 0, W, BAND, INK)
    cv.rect(0, 0, W, 1, EDGE)
    cv.text(label, LABEL_POS["x"], LABEL_POS["y"], LABEL_POS["size"], DIM, max_w=W - 72)
    path = os.path.join(folder, "band.png")
    cv.png(path)
    out.append((path, None, None))
    room = caption_room(cv)
    for i, s in enumerate(scenes):
        nxt = scenes[i + 1]["v_clip_start"] if i + 1 < len(scenes) else duration
        said = f"“{s['said']}”"
        for kind, color, a, b in (("said", TEXT, s["v_clip_start"], s["v_clip_end"]),
                                  ("dim", DIM, s["v_clip_end"], nxt)):
            if b - a < 0.02:
                continue
            cv = Canvas(W, BAND)
            cv.text(said, CAPTION["x"], CAPTION["y"], CAPTION["size"], color, CAPTION["weight"],
                    max_w=W - 72)
            path = os.path.join(folder, f"{s['id']}-{kind}.png")
            cv.png(path)
            # a frame is shown from its own time to the next; drawn on frames a <= t < b
            out.append((path, a, b - 0.001))
        cap = s.get("caption_text")
        if cap and nxt - s["v_clip_start"] > 0.02:
            cv = Canvas(W, BAND)
            cv.text(cap, SCENE_CAP["right"], SCENE_CAP["y"], SCENE_CAP["size"], TEXT,
                    SCENE_CAP["weight"], max_w=room, align="right")
            path = os.path.join(folder, f"{s['id']}-caption.png")
            cv.png(path)
            out.append((path, s["v_clip_start"], nxt - 0.001))
        note, color = s.get("note"), s.get("note_color", GOLD)
        if note and s.get("v_note") is not None and nxt - s["v_note"] > 0.02:
            cv = Canvas(W, BAND)
            steps = steps_text(s.get("steps"))
            w = cv.text(note, NOTE["x"], NOTE["y"], NOTE["size"], color, NOTE["weight"],
                        max_w=W - 72 - room - ROW_GAP)
            if steps:
                cv.text(f"  ·  {steps}", NOTE["x"] + w, NOTE["y"], NOTE["size"], TEXT,
                        NOTE["weight"])
            path = os.path.join(folder, f"{s['id']}-note.png")
            cv.png(path)
            out.append((path, s["v_note"], nxt - 0.001))
    return out


def card_pngs(folder: str, h: int) -> tuple[str, str]:
    """The title card and the end card, the size of the video's frames (W x h): the band's INK,
    the name, a short GOLD rule and their lines (TITLE_CARD, END_CARD), and the gold pointer
    clicking the name, then the address."""
    os.makedirs(folder, exist_ok=True)
    paths = []
    for name in ("title", "end"):
        cv = Canvas(W, h)
        cv.rect(0, 0, W, h, INK)
        if name == "title":
            y = h / 2 - 110
            w = cv.text(TITLE_CARD[0], W / 2, y, 96, TEXT, "bold", max_w=W - 120, align="center")
            cv.rect((W - 80) / 2, y + 132, 80, 5, GOLD)
            cv.text(TITLE_CARD[1], W / 2, y + 160, 44, GOLD, "medium", max_w=W - 120,
                    align="center")
            cv.pointer(W / 2 + w / 2 + 4, y + 78, 2.7)
        else:
            y = h / 2 - 130
            cv.text(END_CARD[0], W / 2, y, 84, TEXT, "bold", max_w=W - 120, align="center")
            cv.rect((W - 80) / 2, y + 118, 80, 5, GOLD)
            cv.text(END_CARD[1], W / 2, y + 146, 34, SOFT, "medium", max_w=W - 120,
                    align="center")
            w = cv.text(END_CARD[2], W / 2, y + 206, 34, GOLD, "semibold", max_w=W - 120,
                        align="center")
            cv.pointer(W / 2 + w / 2 + 2, y + 232, 1.9)
        path = os.path.join(folder, name + ".png")
        cv.png(path)
        paths.append(path)
    return paths[0], paths[1]


# ---------------------------------------------------------------- making the video

def frame_at(t: float) -> float:
    """The first frame time at or after t (frames are at k/FPS)."""
    return math.ceil(t * FPS - 1e-6) / FPS


def sound_kind(s: str) -> str | None:
    """The kind of sound in an agent line "    (sound: KIND)" (agent.py prints one when it
    plays a sound); None for any other line."""
    x = s.strip()
    if x.startswith("(sound: ") and x.endswith(")"):
        return x[len("(sound: "):-1].strip() or None
    return None


def step_count(lines) -> int:
    """A scene's steps: the agent's action results ("    -> RESULT" lines, as text or (t, s)),
    less those that did nothing (NOT_DONE: waiting for a yes, cancelled, dropped, stopped,
    failed)."""
    n = 0
    for x in lines:
        s = x if isinstance(x, str) else x[1]
        if s.startswith("    -> "):
            r = s[len("    -> "):].strip().lower()
            n += bool(r) and not r.startswith(NOT_DONE)
    return n


def agent_sounds(lines) -> list[list]:
    """[[time, kind], ...]: when the agent played its sounds, from its "(sound: KIND)" lines
    and the times the recorder read them."""
    return [[round(t, 3), k] for t, s in lines if (k := sound_kind(s))]


def run_sounds(run: dict) -> list[list]:
    """The agent's sounds in a run: run["sounds"] (from all of its output), else (a run.json
    from before there were sounds) those in the scenes' own lines."""
    if run.get("sounds") is not None:
        return sorted([float(t), k] for t, k in run["sounds"])
    seen = set()
    for s in run.get("scenes") or []:
        for t, x in s.get("lines") or []:
            k = sound_kind(x)
            if k:
                seen.add((float(t), k))
    return [list(x) for x in sorted(seen)]


def music_modules():
    """tools/add_music.py (with make_music.py's limiter and loudness meter). Another program
    may be rewriting them while this runs: a failed import is tried again for a while."""
    import importlib
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    last: Exception | None = None
    for wait in (0, 5, 10, 20):
        time.sleep(wait)
        try:
            importlib.invalidate_caches()
            if last is not None:
                for name in ("add_music", "make_music"):
                    sys.modules.pop(name, None)
            import add_music
            return add_music
        except Exception as e:  # noqa: BLE001 - a half-written file: SyntaxError and the like
            last = e
    raise RuntimeError(f"can't load tools/add_music.py: {type(last).__name__}: {last}")


def write_wav48(path: str, pcm) -> None:
    """16-bit PCM at AV_RATE, mono (n,) or stereo (n, 2)."""
    import numpy as np
    pcm = np.ascontiguousarray(pcm, dtype="<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(1 if pcm.ndim == 1 else pcm.shape[1])
        w.setsampwidth(2)
        w.setframerate(AV_RATE)
        w.writeframes(pcm.tobytes())


def levels_50ms(x):
    """dBFS of every 50 ms of x (RMS over its channels), in 10 ms steps."""
    import numpy as np
    x = np.asarray(x, dtype=np.float64)
    p = (x * x).mean(axis=1) if x.ndim == 2 else x * x
    w, hop = AV_RATE // 20, AV_RATE // 100
    if len(p) < w:
        return np.array([10 * math.log10(float(p.mean()) + 1e-20)]) if len(p) else np.array([])
    c = np.concatenate(([0.0], np.cumsum(p)))
    starts = np.arange(0, len(p) - w + 1, hop)
    return 10 * np.log10((c[starts + w] - c[starts]) / w + 1e-20)


def voice_peak_db(voice) -> float:
    """The voice's peaks: the 99th percentile of its 50 ms levels where it speaks (within 40 dB
    of its loudest 50 ms), dBFS."""
    import numpy as np
    lv = levels_50ms(voice)
    if not len(lv) or lv.max() < -90:
        return -math.inf
    return float(np.percentile(lv[lv > lv.max() - 40], 99))


THIRDS = [1000.0 * 2 ** (k / 3) for k in range(-10, 14)]  # third octaves, 100 Hz to 16 kHz


def cue_margins(cue, music, at: int) -> dict:
    """How far a sound stands over the music under it, at its loudest moment: in 50 ms frames
    (Hann, 10 ms steps, from 20 ms before it to 300 ms in), the frame where the sound is
    loudest; there, its loudest third octave against the music's in that band, and its level
    against the music's over all. cue: float (n, 2) as mixed; music: the music as mixed (the
    whole video), the sound starting at sample `at`."""
    import numpy as np
    w, hop, pre = AV_RATE // 20, AV_RATE // 100, AV_RATE // 50
    span = min(len(cue), int(0.3 * AV_RATE))
    c = np.zeros((pre + span + w, 2))
    c[pre:pre + span] = cue[:span]
    m = np.zeros_like(c)
    a = max(0, at - pre)
    seg = np.asarray(music[a:at + span + w], dtype=np.float64)
    m[a - (at - pre):a - (at - pre) + len(seg)] = seg
    win = np.hanning(w)[:, None]
    f = np.fft.rfftfreq(w, 1 / AV_RATE)
    sel = [(f >= fc * 2 ** (-1 / 6)) & (f < fc * 2 ** (1 / 6)) for fc in THIRDS]
    best = None
    for i in range(0, pre + span, hop):
        pc = (np.abs(np.fft.rfft(c[i:i + w] * win, axis=0)) ** 2).sum(axis=1)
        if best is None or pc.sum() > best[0].sum():
            pm = (np.abs(np.fft.rfft(m[i:i + w] * win, axis=0)) ** 2).sum(axis=1)
            best = (pc, pm)
    pc, pm = best
    bc = np.array([pc[x].sum() for x in sel])
    bm = np.array([pm[x].sum() for x in sel])
    k = int(np.argmax(bc))
    return {"band_hz": int(round(THIRDS[k])),
            "margin_db": round(10 * math.log10((bc[k] + 1e-30) / (bm[k] + 1e-30)), 1),
            "broadband_margin_db": round(10 * math.log10((pc.sum() + 1e-30) /
                                                         (pm.sum() + 1e-30)), 1)}


def music_hit(hit: str, vs: list, frames: int, T: float, total: float) -> float:
    """Where the music's last chord lands, in video seconds: on the end card's first frame
    ("end"), or on the last scene's done time ("done"; the end card's first frame when it
    has none), at least make_music's 1.2 s before the end."""
    end = (TITLE_FRAMES + frames) / FPS
    if hit == "end":
        return end
    if hit != "done":
        raise ValueError(f"--music-hit: one of {', '.join(MUSIC_HITS)}")
    done = [v["v_done"] for v in vs if v.get("v_done") is not None]
    t = done[-1] + T if done else end
    return round(min(max(t, 1.0), total - 1.2), 6)


def make_music_wav(path: str, seconds: float, hit_at: float, avoid: list) -> dict:
    """tools/make_music.py's music for the video: `seconds` long, its last chord at hit_at, its
    hook and high notes out of `avoid` (the speech, [start, end] in seconds). Run as a program,
    as by hand; another program may be rewriting it: tried again for a while."""
    speech = os.path.join(os.path.dirname(path), "speech.json")
    with open(speech, "w", encoding="utf-8") as fh:
        json.dump([[round(a, 3), round(b, 3)] for a, b in avoid], fh)
    args = ["--seconds", f"{seconds:.6f}", "--hit-at", f"{hit_at:.6f}", "--avoid", speech]
    last = ""
    for wait in (0, 10, 20):
        time.sleep(wait)
        if os.path.exists(path):
            os.remove(path)
        try:
            r = subprocess.run([sys.executable, os.path.join(HERE, "make_music.py"), path,
                                *args], capture_output=True, text=True, timeout=900)
        except subprocess.TimeoutExpired:
            last = "it took over 15 minutes"
            continue
        if r.returncode == 0 and os.path.exists(path):
            return {"command": "tools/make_music.py music.wav " + " ".join(args[:4]) +
                    " --avoid speech.json", "description": scrub(r.stdout.strip())}
        last = scrub((r.stderr or r.stdout).strip())[-400:]
    raise RuntimeError(f"tools/make_music.py failed: {last}")


def video_sound(am, work: str, scenes: list, sounds: list, v0: float, T: float, n: int,
                hit_at: float, vdir: str, bed_db: float = MUSIC_BED_DB) -> tuple:
    """The video's sound, n samples at AV_RATE from its first frame (the title card's):
    each clip at the moment it was fed, each of the agent's sounds at the moment it printed
    the line (CUE_DB under the voice's peaks; none if `sounds` is empty), and music made for
    the video (make_music, its last chord at hit_at) under them, bed_db under the voice between
    commands, set and ducked by add_music.mix_arrays. The sounds go
    in after the ducking (CUES_MIXED). Returns (with music, without) as float (n, 2), at most
    -1 dBTP, and a report; writes voice.wav, music.wav, speech.json and mix.json in vdir."""
    import numpy as np
    from scipy import signal as sps
    voice = np.zeros(n)
    avoid = []
    for s in scenes:
        samples, _ = read_audio(os.path.join(work, "clips", s["clip_file"]))
        g = math.gcd(AV_RATE, RATE)  # (a linear-phase filter: nothing is delayed)
        x = sps.resample_poly(samples.astype(np.float64) / 32768, AV_RATE // g, RATE // g)
        at = int(round((s["clip_start"] - v0 + T) * AV_RATE))
        a, b = max(at, 0), min(at + len(x), n)
        if b > a:
            voice[a:b] += x[a - at:b - at]
        a0 = s.get("speech_start") or s["clip_start"]
        avoid.append([a0 - v0 + T, (s.get("speech_end") or s["clip_end"]) - v0 + T])
    write_wav48(os.path.join(vdir, "voice.wav"), am.pcm16(voice))
    music_wav = os.path.join(vdir, "music.wav")
    say(f"  making the music ({n / AV_RATE:.1f} s, its last chord at {hit_at:.2f} s)...")
    made = make_music_wav(music_wav, n / AV_RATE, hit_at, avoid)
    music = am.decode(music_wav, 2)
    parts: dict = {}
    _, rep = am.mix_arrays(voice, music, bed_db=bed_db, parts=parts)
    v, bed = parts["voice"], parts["music"]

    # the agent's sounds, where it played them
    peak = voice_peak_db(voice)
    decoded = {}
    cues = np.zeros((n, 2))
    report_cues, skipped = [], []
    speech = [(a, b) for a, b in rep["speech"]]
    for t, kind in sounds:
        at = int(round((t - v0 + T) * AV_RATE))
        if kind not in CUE_FILES or not os.path.exists(CUE_FILES[kind]):
            skipped.append({"kind": kind, "at": round(t - v0 + T, 3), "why": "no such sound"})
            continue
        if not T * AV_RATE <= at < n - END_FRAMES * AV_RATE // FPS:
            skipped.append({"kind": kind, "at": round(t - v0 + T, 3),
                            "why": "outside the recording's part"})
            continue
        if kind not in decoded:
            x = am.decode(CUE_FILES[kind], 2).astype(np.float64)
            decoded[kind] = (x, float(levels_50ms(x).max()))
        x, own = decoded[kind]
        x = x[:n - at]
        gain = peak + CUE_DB - own
        margins = cue_margins(x * 10 ** (gain / 20), bed, at)
        lift = min(max(0.0, CUE_AUDIBLE_DB - margins["margin_db"]), CUE_MAX_DB - CUE_DB)
        if lift > 0:  # the margins move with the gain, the music being the same
            gain += lift
            margins = cue_margins(x * 10 ** (gain / 20), bed, at)
        cues[at:at + len(x)] += x * 10 ** (gain / 20)
        a_s, b_s = at / AV_RATE, (at + len(x)) / AV_RATE
        report_cues.append({"kind": kind, "at": round(a_s, 3), "wall": round(t, 3),
                            "gain_db": round(gain, 1), "lifted_db": round(lift, 1),
                            "level_dbfs": round(own + gain, 1), **margins,
                            "over_speech": any(a < b_s and a_s < b for a, b in speech)})
    full, took = am.limiter(v + bed + cues, am.CEILING_DBTP)
    dry, took_dry = am.limiter(v + cues, am.CEILING_DBTP)
    warnings = list(rep.get("warnings") or [])
    for c in report_cues:
        if c["margin_db"] < CUE_AUDIBLE_DB:
            warnings.append(f"the {c['kind']} sound at {c['at']:.1f} s is only "
                            f"{c['margin_db']:.1f} dB over the music in its loudest band")
        if c["over_speech"]:
            warnings.append(f"the {c['kind']} sound at {c['at']:.1f} s comes while the voice "
                            "speaks")
    report = {"rate": AV_RATE, "channels": 2,
              "voice": {"peak_dbfs_p99_50ms": round(peak, 1), "lufs": rep["voice_lufs"]},
              "cues": report_cues, "cues_skipped": skipped, "cue_db": CUE_DB,
              "cue_audible_db": CUE_AUDIBLE_DB, "cue_max_db": CUE_MAX_DB,
              "cues_mixed": CUES_MIXED,
              "cue_files": {k: os.path.basename(p) for k, p in CUE_FILES.items()},
              "music": {"hit_at": round(hit_at, 6), **made},
              "mix": {**{k: x for k, x in rep.items() if k != "warnings"},
                      "limiter_db": round(took, 2), "limiter_db_nomusic": round(took_dry, 2),
                      "true_peak_dbtp": round(am.true_peak_db(full), 2),
                      "lufs": round(am.lufs(full), 2)},
              "warnings": warnings}
    with open(os.path.join(vdir, "mix.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1, ensure_ascii=False)
    return full, dry, report


def encode_final(inter: str, dry, full, draft: str, mp4: str, total: float, codec: str,
                 akbps: int, limit: int, vdir: str, start_kbps: int | None = None) -> dict:
    """draft_nomusic.mp4: the picture (inter) in two-pass H.264 with `dry` (no music) as its
    sound; demo.mp4: the same picture, copied, with `full` (add_music.encode). Both AAC at
    akbps, 48 kHz stereo. If either file is `limit` bytes or more, the picture again at a lower
    bit rate; at the last try, add_music.encode may lower the sound's rate instead. dry, full:
    int16 (n, 2) at AV_RATE."""
    am = music_modules()
    wav = os.path.join(vdir, "nomusic.wav")
    write_wav48(wav, dry)
    budget = limit * 0.925 * 8 / total - akbps * 1000 - 8_000
    kbps = int(start_kbps or max(100, min(2500, budget / 1000)))
    log = os.path.join(vdir, "x264")
    tries: list[dict] = []
    warnings: list[str] = []
    last = 5
    for attempt in range(1, last + 1):
        say(f"  encoding the picture at {kbps} kb/s (two passes), the sound at {akbps} kb/s "
            f"({codec})...")
        common = ["-c:v", "libx264", "-preset", "slow", "-profile:v", "high", "-b:v", f"{kbps}k",
                  "-maxrate", f"{kbps * 2}k", "-bufsize", f"{kbps * 4}k", "-g", "120",
                  "-pix_fmt", "yuv420p", "-passlogfile", log]
        ffmpeg("-i", inter, *common, "-pass", "1", "-an", "-f", "mp4", os.devnull)
        ffmpeg("-i", inter, "-i", wav, "-map", "0:v", "-map", "1:a", *common, "-pass", "2",
               "-c:a", codec, "-b:a", f"{akbps}k", "-ar", str(AV_RATE), "-ac", "2",
               *COLOR_TAGS[:6], "-movflags", "+faststart", "-t", f"{total:.6f}", draft)
        try:  # the sound's rate may go down only at the last try
            used, warns = am.encode(draft, full, mp4, total, codec, akbps,
                                    limit - 1 if attempt == last else 0)
        except am.MixError as e:
            raise RuntimeError(str(e)) from e
        size, dsize = os.path.getsize(mp4), os.path.getsize(draft)
        tries.append({"video_kbps": kbps, "audio_kbps": used, "bytes": size,
                      "draft_bytes": dsize})
        warnings = warns
        if size < limit and dsize < limit:
            break
        if attempt < last:
            sound = akbps * 1000 * total / 8
            ratio = (limit * 0.92 - sound) / max(1.0, max(size, dsize) - sound)
            kbps = max(50, int(kbps * min(0.9, ratio)))
    over = tries[-1]["bytes"] >= limit or tries[-1]["draft_bytes"] >= limit
    if over:
        warnings.append(f"over {limit:,} bytes after {len(tries)} tries")
    return {"codec": codec, "audio_kbps": tries[-1]["audio_kbps"],
            "video_kbps": tries[-1]["video_kbps"], "tries": tries, "over_limit": over,
            "warnings": warnings}


def screen_changes(work: str, run: dict) -> list[tuple[float, int]]:
    """[(wall time, pixels), ...]: for each frame of the run's screen recording after its first,
    how many of its pixels, at 1/4 size and grey, moved more than TIGHT_LEVEL from the frame
    before, outside the video's mask (--mask-right)."""
    import numpy as np
    rec = run["recording"]
    path = os.path.join(work, rec["file"])
    w4, h4 = rec["width"] // 4, rec["height"] // 4
    pts = packet_times(path)
    seen = np.ones((h4, w4), bool)
    mk = mask_px(run.get("mask"), rec["width"], rec["height"])
    if mk is not None:
        x, y, w, h = mk
        seen[y // 4:-(-(y + h) // 4), x // 4:-(-(x + w) // 4)] = False
    p = subprocess.Popen([FFMPEG, "-v", "error", "-i", path, "-fps_mode", "passthrough", "-vf",
                          f"scale={w4}:{h4}:flags=area,format=gray", "-f", "rawvideo", "-"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    out, prev, i, size = [], None, 0, w4 * h4
    try:
        while True:
            b = p.stdout.read(size)
            if len(b) < size:
                break
            f = np.frombuffer(b, np.uint8).reshape(h4, w4).astype(np.int16)
            if prev is not None and i < len(pts):
                out.append((pts[i], int(((np.abs(f - prev) > TIGHT_LEVEL) & seen).sum())))
            prev, i = f, i + 1
    finally:
        p.stdout.close()
        p.wait(timeout=60)
    if p.returncode or abs(i - len(pts)) > 1:
        raise RuntimeError(f"could not read the screen recording's frames ({i} of {len(pts)})")
    return out


def idle_cuts(run: dict, changes: list, keep: float = TIGHT_KEEP, pre: float = TIGHT_PRE,
              least: float = TIGHT_MIN) -> list[list[float]]:
    """The still stretches between the scenes, [[from, to], ...] in wall time: after each
    scene that was done (status ok), from the latest of its done time, its clip's end and the
    screen's last change (TIGHT_PIXELS or more) before the next line, plus `keep`, to the next
    line's clip start less `pre`; those of `least` s or more."""
    scenes = [s for s in run["scenes"] if s.get("clip_start") is not None]
    cuts = []
    for s, nxt in zip(scenes, scenes[1:]):
        if s.get("status") != "ok" or s.get("done") is None:
            continue
        end = nxt["clip_start"]
        moved = [t for t, n in changes if s["done"] <= t < end and n >= TIGHT_PIXELS]
        a = max([s["done"], s["clip_end"], *moved]) + keep
        b = end - pre
        if b - a >= least:
            cuts.append([round(a, 3), round(b, 3)])
    return cuts


def cut_time(x: float, cuts: list) -> float:
    """A wall time on the tightened recording's clock: less the cuts before it; in a cut, its
    start's."""
    off = 0.0
    for a, b in cuts:
        if x >= b:
            off += b - a
        elif x > a:
            return a - off
        else:
            break
    return x - off


def frame_cuts(times: list[float], cuts: list) -> tuple[list, list]:
    """The cuts on whole frames: for each [a, b] (seconds on the recording's clock, as are
    times, its frames' sorted), [first frame cut, first frame kept after it], so the kept frame
    takes the cut frame's place and the frames keep their pace; and the filter's edges, halfway
    between frames. A cut with no frame in it, or none kept after it, is dropped."""
    import bisect
    rel, edges = [], []
    for a, b in cuts:
        i, j = bisect.bisect_left(times, a), bisect.bisect_right(times, b)
        if i == 0 or i >= j or j >= len(times):
            continue
        rel.append([times[i], times[j]])
        edges.append(((times[i - 1] + times[i]) / 2, (times[j - 1] + times[j]) / 2))
    return rel, edges


def tightened_run(run: dict, cuts: list) -> dict:
    """A copy of run with every wall time in it (any number within a day of the recording's
    first frame) on the tightened recording's clock (cut_time)."""
    first = run["recording"]["first"]

    def walk(x):
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items()}
        if isinstance(x, list):
            return [walk(v) for v in x]
        if isinstance(x, (int, float)) and not isinstance(x, bool) and abs(x - first) < 86400:
            return round(cut_time(x, cuts), 6)
        return x
    return walk(run)


def tighten_work(work: str, run: dict, keep: float = TIGHT_KEEP,
                 pre: float = TIGHT_PRE) -> tuple[str, dict]:
    """--tighten: a new work folder beside `work` (WORK-tight) with the screen recording less
    the still stretches between the scenes (idle_cuts; nothing moved in them, so the frames on
    both sides of a cut are alike), its run.json on the new recording's clock (tightened_run)
    and the clips. Returns (folder, run)."""
    say("Finding the still seconds between the scenes...")
    changes = screen_changes(work, run)
    rec = run["recording"]
    src = os.path.join(work, rec["file"])
    frames = packet_times(src)
    if not frames:
        raise RuntimeError("the screen recording has no frames")
    first = frames[0]
    rel, edges = frame_cuts([t - first for t in frames], [(a - first, b - first)
                                                          for a, b in idle_cuts(run, changes,
                                                                                keep, pre)])
    cuts = [[first + a, first + b] for a, b in rel]
    new = new_folder(work.rstrip(os.sep) + "-tight")
    shutil.copytree(os.path.join(work, "clips"), os.path.join(new, "clips"))
    vf = "setpts=PTS-STARTPTS"
    if rel:  # the filter's edges lie halfway between frames, so rounding cannot move them
        vf += (",select='not(" + "+".join(f"between(t,{lo:.6f},{hi:.6f})" for lo, hi in edges)
               + ")',setpts='PTS-(" + "+".join(f"gte(T,{hi:.6f})*{b - a:.6f}"
                                                for (a, b), (lo, hi) in zip(rel, edges))
               + ")/TB'")
    removed = sum(b - a for a, b in rel)
    say(f"  cutting {removed:.1f} s in {len(rel)} places: "
        + ", ".join(f"{b - a:.1f} s at {a:.1f} s" for a, b in rel))
    dst = os.path.join(new, rec["file"])
    ffmpeg("-i", src, "-vf", vf, "-fps_mode", "passthrough",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "10", "-pix_fmt", "yuv420p",
           *COLOR_TAGS, "-an", dst)
    t = tightened_run(run, cuts)
    pts = packet_times(dst)
    if not pts:
        raise RuntimeError("the shortened screen recording has no frames")
    t["recording"].update(first=first, last=round(first + pts[-1] - pts[0], 3),
                          frames=len(pts))
    t["tightened"] = {"from": os.path.basename(work.rstrip(os.sep)), "keep_s": keep,
                      "pre_s": pre, "least_s": TIGHT_MIN, "level": TIGHT_LEVEL,
                      "pixels": TIGHT_PIXELS, "removed_s": round(removed, 3),
                      "cuts_in_recording_s": [[round(a, 3), round(b, 3)] for a, b in rel]}
    with open(os.path.join(new, "run.json"), "w", encoding="utf-8") as fh:
        json.dump(t, fh, indent=1)
    say(f"  the shortened recording: {short(dst)}")
    return new, t


def make_outputs(work: str, run: dict, out: str, gif_ids: list[str], lead: float,
                 tail: float, hit: str = "done", limit: int = MP4_LIMIT,
                 music_db: float = MUSIC_BED_DB, cues: bool = True) -> dict:
    """demo.mp4, draft_nomusic.mp4 (the same without the music), demo.gif and
    demo/timings.json in out, from the recording and run.json. The video: the title card
    (TITLE_FRAMES), the recording with its band, the end card (END_FRAMES), all at FPS; the
    recording and its sound come exactly TITLE_FRAMES later than in the recording's own time.
    hit: where the music's last chord lands (MUSIC_HITS); music_db: the music between
    commands, under the voice (MUSIC_BED_DB); cues: the agent's sounds in the sound (the
    program leaves them out unless --agent-sounds)."""
    am = music_modules()
    try:
        return _make_outputs(am, work, run, out, gif_ids, lead, tail, hit, limit, music_db,
                             cues)
    except am.MixError as e:
        raise RuntimeError(f"the sound: {e}") from e


def _make_outputs(am, work: str, run: dict, out: str, gif_ids: list[str], lead: float,
                  tail: float, hit: str, limit: int, music_db: float = MUSIC_BED_DB,
                  cues: bool = True) -> dict:
    codecs = am.check_ffmpeg()
    if hit not in MUSIC_HITS:
        raise ValueError(f"--music-hit: one of {', '.join(MUSIC_HITS)}")
    rec = run["recording"]
    scenes = [s for s in run["scenes"] if s.get("clip_start") is not None]
    span = video_span(run, lead, tail)
    if not scenes or span is None:
        raise RuntimeError("no scene was played: nothing to make a video of")
    vdir = new_folder(os.path.join(work, "video"))
    v0, v1 = span
    frames = int(round((v1 - v0) * FPS))
    dur = frames / FPS  # the recording's part
    T = TITLE_FRAMES / FPS  # where it starts in the video
    total_frames = TITLE_FRAMES + frames + END_FRAMES
    total = total_frames / FPS
    sh = int(round(W * rec["height"] / rec["width"] / 2)) * 2
    h = sh + BAND

    # times in the recording's part of the video, notes, steps
    vs = []
    for s in scenes:
        v = dict(s)
        for k in ("clip_start", "clip_end", "speech_start", "speech_end", "done"):
            v["v_" + k] = None if s.get(k) is None else round(s[k] - v0, 3)
        if s.get("done_after") is not None and s["status"] == "ok":
            word = "stopped" if s["said"].lower().strip(" .!?") in EXIT_WORDS else "done"
            v["note"] = f"{word} {s['done_after']:.1f} s after you stopped talking"
            v["v_note"] = frame_at(v["v_done"])
        else:
            v["note"] = {"timeout": "timed out", "no response": "no response",
                         "agent stopped": "the agent stopped"}.get(s["status"], "not done")
            v["note_color"] = RED
            v["v_note"] = frame_at(min(v["v_speech_end"] + 2.0, dur))
        v["steps"] = s["steps"] if s.get("steps") is not None else \
            step_count(s.get("lines") or [])
        v.setdefault("caption_text", SCENE_CAPTION.get(s["id"]))
        vs.append(v)

    # the band, the screen, the cards, everything at 30 fps
    pngs = band_pngs(vs, run["label"], os.path.join(vdir, "band"), dur)
    title_png, end_png = card_pngs(os.path.join(vdir, "cards"), h)
    skip = v0 - rec["first"]
    inputs = ["-i", os.path.join(work, rec["file"])]
    # the screen is BT.709 video range (as recorded); the band and the cards are drawn in RGB:
    # put them together in RGB and convert once
    # the GIF's close-up (gif_box): cut from the full-size recording in the same pass, so
    # that it is sharp and frame for frame with the rest
    cp = crop_px(run.get("gif_crop"), rec["width"], rec["height"])
    split = ",split[raw0][raw1];[raw0]" if cp else ","
    mk = mask_px(run.get("mask"), rec["width"], rec["height"])
    cover = "" if mk is None else \
        ",drawbox=x={}:y={}:w={}:h={}:color=0x0e1116@1:t=fill".format(*mk)
    # the recording's part: exactly `frames` frames (its last one held if the recording
    # ended a moment early), so that the end card comes exactly where it should
    graph = [f"[0:v]setpts=PTS-STARTPTS-{skip:.4f}/TB,fps={FPS}:start_time=0{cover},"
             f"tpad=stop_mode=clone:stop_duration=1,trim=end_frame={frames}{split}"
             f"scale={W}:{sh}:flags=lanczos:in_color_matrix=bt709:in_range=tv,format=gbrp,"
             f"pad={W}:{h}:0:0:color=0x0e1116,setsar=1[v0]"]
    for i, (path, a, b) in enumerate(pngs, 1):
        inputs += ["-i", path]
        enable = "" if a is None else f":enable='between(t,{a - 0.0005:.4f},{b:.4f})'"
        graph.append(f"[v{i - 1}][{i}:v]overlay=0:{sh}:format=gbrp{enable}[v{i}]")
    ti = len(pngs) + 1
    for png, n_fr in ((title_png, TITLE_FRAMES), (end_png, END_FRAMES)):
        inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{n_fr / FPS + 1:.3f}",
                   "-i", png]
    graph.append(f"[{ti}:v]format=gbrp,trim=end_frame={TITLE_FRAMES},setsar=1[title]")
    graph.append(f"[{ti + 1}:v]format=gbrp,trim=end_frame={END_FRAMES},setsar=1[end]")
    # frame k of the video at exactly k / FPS
    graph.append(f"[title][v{len(pngs)}][end]concat=n=3:v=1:a=0,settb=1/{FPS},setpts=N,"
                 "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
                 "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv"
                 "[vout]")
    inter = os.path.join(vdir, "composed.mkv")
    closeup, strip = None, None
    more: list[str] = []
    if cp:
        cw, ch, cx, cy = cp
        gh = max(2, int(round(GIF_W * ch / cw / 2)) * 2)
        graph.append(f"[raw1]crop={cw}:{ch}:{cx}:{cy},scale={GIF_W}:{gh}:flags=lanczos,"
                     f"pad={GIF_W}:{gh + CLOSEUP_GAP}:0:0:color=0x0e1116[strip]")
        strip = os.path.join(vdir, "closeup.mkv")
        more = ["-map", "[strip]", "-frames:v", str(frames), "-c:v", "libx264", "-preset",
                "veryfast", "-crf", "12", "-g", "30", "-pix_fmt", "yuv420p", *COLOR_TAGS, "-an",
                strip]
        closeup = {"box_pt": run["gif_crop"]["box"], "crop_px": [cw, ch, cx, cy],
                   "height": gh + CLOSEUP_GAP, "picture_height": gh}
    say(f"  composing {total:.1f} s of video ({W}x{h}): a {T:.1f} s title card, "
        f"{dur:.1f} s recorded, a {END_FRAMES / FPS:.1f} s end card...")
    ffmpeg(*inputs, "-filter_complex", ";".join(graph), "-map", "[vout]", "-frames:v",
           str(total_frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-g", "30",
           "-pix_fmt", "yuv420p", *COLOR_TAGS, "-an", inter, *more)

    # the sound: the voice at the moments it was fed, the agent's sounds, the music
    n = total_frames * AV_RATE // FPS
    hit_at = music_hit(hit, vs, frames, T, total)
    full, dry, sound = video_sound(am, work, scenes, run_sounds(run) if cues else [], v0, T,
                                   n, hit_at, vdir, bed_db=music_db)
    sound["agent_sounds"] = "mixed in" if cues else \
        f"left out ({len(run_sounds(run))} played while it was recorded)"
    sound["music"].update(hit=hit, lands_on=MUSIC_HITS[hit],
                          hit_frame=round(hit_at * FPS, 3))

    os.makedirs(os.path.join(out, "demo"), exist_ok=True)
    mp4 = os.path.join(out, "demo.mp4")
    draft = os.path.join(out, "draft_nomusic.mp4")
    codec = codecs[0]
    enc = encode_final(inter, am.pcm16(dry, seed=1), am.pcm16(full), draft, mp4, total,
                       codec, am.KBPS[codec], limit, vdir)
    sound["encoding"] = enc
    sound["warnings"] += enc["warnings"]

    # the GIF: the first scenes, no sound; the close-up above the whole screen
    chosen = [v for v in vs if v["id"] in gif_ids] or vs[:2]
    gif = os.path.join(out, "demo.gif")
    gif_info = make_gif(inter, gif, vs, chosen, dur, h, strip, offset=T)
    if closeup and not gif_info.get("over_limit"):
        gif_info["closeup"] = closeup

    timings = make_timings(run, vs, v0, dur, mp4, gif_info, h, T=T, total=total,
                           sound=sound, draft=draft)
    with open(os.path.join(out, "demo", "timings.json"), "w", encoding="utf-8") as fh:
        json.dump(timings, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    return timings


def make_gif(inter: str, gif: str, vs: list, chosen: list, dur: float, h: int,
             strip: str | None = None, offset: float = 0.0) -> dict:
    """demo.gif: the chosen scenes, GIF_W wide, under GIF_LIMIT, no sound. vs, dur: in the
    recording's part, which starts `offset` s into inter (after the title card). With strip
    (the close-up of the private window's top, made with the video, from the recording's
    part only), it goes above the whole screen. Its from and to: video seconds."""
    tries = [(10, 256), (8, 192), (6, 128), (5, 96)]
    rgb = f"scale={GIF_W}:-2:flags=lanczos:in_color_matrix=bt709:in_range=tv,format=bgra"
    for n_scenes in range(len(chosen), 0, -1):
        part = chosen[:n_scenes]
        a = max(0.0, part[0]["v_clip_start"] - 0.6)
        last = part[-1]
        i = vs.index(last)
        b = vs[i + 1]["v_clip_start"] - 0.1 if i + 1 < len(vs) else dur
        if last.get("v_done") is not None:
            b = min(b, last["v_done"] + 2.0)
        else:
            b = min(b, last["v_clip_end"] + 3.0)
        b = max(b, a + 1.0)
        for fps, colors in tries:
            pal = (f"split[s0][s1];[s0]palettegen=max_colors={colors}:stats_mode=diff[p];"
                   "[s1][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle")
            cut = ["-ss", f"{a + offset:.3f}", "-t", f"{b - a:.3f}"]
            if strip:
                ffmpeg(*cut, "-i", inter, "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", strip,
                       "-filter_complex", f"[0:v]fps={fps},{rgb}[full];[1:v]fps={fps},{rgb}[top];"
                       f"[top][full]vstack=inputs=2,{pal}", "-an", "-loop", "0", gif)
            else:
                ffmpeg(*cut, "-i", inter, "-vf", f"fps={fps},{rgb},{pal}", "-an", "-loop", "0",
                       gif)
            size = os.path.getsize(gif)
            if size < GIF_LIMIT:
                return {"file": "demo.gif", "from": round(a + offset, 3),
                        "to": round(b + offset, 3), "fps": fps, "colors": colors,
                        "scenes": [s["id"] for s in part], "bytes": size, "width": GIF_W}
    return {"file": "demo.gif", "bytes": os.path.getsize(gif), "over_limit": True}


def size_problems(mp4_bytes: int, draft_bytes: int | None, gif_info: dict | None) -> list[str]:
    """The files over their size limits (MP4_LIMIT for demo.mp4 and draft_nomusic.mp4,
    GIF_LIMIT for demo.gif), in plain words; [] if none. A file over its limit is not a take
    to use: timings.json's "ok" is false then."""
    over = []
    for name, n in (("demo.mp4", mp4_bytes), ("draft_nomusic.mp4", draft_bytes)):
        if n is not None and n >= MP4_LIMIT:
            over.append(f"{name} is {n / 1e6:.1f} MB (the limit: {MP4_LIMIT / 1e6:.0f} MB)")
    if (gif_info or {}).get("over_limit"):
        over.append(f"demo.gif is {(gif_info.get('bytes') or 0) / 1e6:.1f} MB (the limit: "
                    f"{GIF_LIMIT / 1e6:.0f} MB)")
    return over


def make_timings(run: dict, vs: list, v0: float, dur: float, mp4: str, gif_info: dict,
                 height: int, T: float = 0.0, total: float | None = None,
                 sound: dict | None = None, draft: str | None = None) -> dict:
    """timings.json: every time in video seconds (0: the title card's first frame); v0, dur:
    the recording's part (its first frame's wall time, its length), which starts T s in."""
    total = dur if total is None else total

    def rel(x):
        return None if x is None else round(x - v0 + T, 3)

    def at(x):
        return None if x is None else round(x + T, 3)

    scenes = []
    for v in vs:
        scenes.append({
            "id": v["id"], "said": v["said"], "status": v["status"],
            "why": v.get("why"), "heard": v.get("heard"),
            "clip": v.get("clip_file"), "clip_s": v.get("clip_s"),
            "speech_in_clip_s": v.get("speech_s"),
            "clip_start": at(v["v_clip_start"]), "clip_end": at(v["v_clip_end"]),
            "speech_end": at(v["v_speech_end"]), "done": at(v["v_done"]),
            "done_after_speech_end_s": v.get("done_after"),
            "done_after_clip_end_s": None if v.get("done") is None else
            round(v["done"] - v["clip_end"], 3),
            "caption": [at(v["v_clip_start"]), at(v["v_clip_end"])],
            "scene_caption": v.get("caption_text"), "note": v.get("note"),
            "note_at": at(v.get("v_note")), "steps": v.get("steps"),
            "agent": [[rel(t), scrub(s)] for t, s in v.get("lines", [])],
            "check": v.get("check"), "check_s": v.get("check_s"),
            "stalled_s": v.get("stalled_s"),
        })
    p = probe(mp4)
    a = next((s for s in p["streams"] if s.get("codec_type") == "audio"), {})
    vstream = next((s for s in p["streams"] if s.get("codec_type") == "video"), {})
    feeder = run.get("feeder") or {}
    for st in feeder.get("stalls", []) or []:
        st["at"] = rel(st.get("at"))
    allow = set(run.get("allowed_windows") or [])
    watch = [{"app": k, "from": rel(x[0]), "to": rel(x[1]), "allowed": k in allow,
              "in_video": not (x[1] < v0 - GUARD_S or x[0] > v0 + dur + GUARD_S)}
             for k, x in (run.get("windows_seen") or {}).items()]
    video = {"file": "demo.mp4", "seconds": round(total, 3), "bytes": os.path.getsize(mp4),
             "frames": int(round(total * FPS)), "fps": FPS,
             "width": vstream.get("width"), "height": vstream.get("height"),
             "video_codec": vstream.get("codec_name"), "audio_codec": a.get("codec_name"),
             "audio_channels": a.get("channels"), "audio_rate": a.get("sample_rate"),
             "starts_at_wall": round(v0 - T, 3),
             "title_card": [0.0, round(T, 3)], "recording": [round(T, 3), round(T + dur, 3)],
             "end_card": [round(T + dur, 3), round(total, 3)],
             "recording_starts_at_wall": round(v0, 3)}
    if draft:
        video["draft_nomusic"] = {"file": os.path.basename(draft),
                                  "bytes": os.path.getsize(draft),
                                  "what": "the same video without the music (the voice and "
                                          "the agent's sounds only)"}
    over = size_problems(video["bytes"], (video.get("draft_nomusic") or {}).get("bytes"),
                         gif_info)
    return {
        "label": run["label"],
        "tightened": run.get("tightened"),
        "recorded": run.get("recorded"),
        "mode": run["mode"],
        "selftest": run.get("selftest", False),
        "times": "seconds in the video (0 = its first frame, the title card's; the recording "
                 "starts at video.recording[0]: its wall time minus video.starts_at_wall); "
                 "done_after: from the end of the speech in the clip (the last 10 ms above "
                 "the agent's speech floor) to the agent's last action result line "
                 "(\"    -> ...\") for that scene; the stop scene: to the agent's exit; steps: "
                 "the scene's action results, less those that waited, were cancelled, "
                 "dropped, stopped or failed",
        "video": video,
        "sound": sound,
        "gif": gif_info,
        "recording": {k: run["recording"].get(k) for k in
                      ("frames", "width", "height", "codec", "sync", "recorder")},
        "agent": {k: (scrub(x) if isinstance(x, str) else x) for k, x in
                  (run.get("agent") or {}).items() if k not in ("start", "exit", "ready")},
        "voice_input": feeder,
        "scenes": scenes,
        "ok": all(s["status"] == "ok" for s in vs) and not run.get("aborted") and
        not run.get("privacy_stop") and not any(w["in_video"] and not w["allowed"]
                                                for w in watch) and not over,
        "over_limit": over,
        "aborted": run.get("aborted"),
        "unexpected_windows": watch,
        "notes": run.get("notes", []),
    }


# ---------------------------------------------------------------- checks before recording

def whisper_downloaded() -> bool:
    model = os.environ.get("WHISPER_MODEL", "mlx-community/whisper-base-mlx")
    if os.path.isdir(model):
        return True
    home = os.environ.get("HF_HOME") or os.path.join(
        os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "huggingface")
    snaps = os.path.join(os.environ.get("HF_HUB_CACHE") or os.path.join(home, "hub"),
                         "models--" + model.replace("/", "--"), "snapshots")
    try:
        return any(os.path.exists(os.path.join(snaps, s, "config.json")) for s in os.listdir(snaps))
    except OSError:
        return False


def check_key(project: str) -> tuple[bool, str]:
    """Is there an OpenRouter key? Asked the app's own way; the key itself is never kept,
    shown or written anywhere."""
    sys.path.insert(0, project)
    try:
        import decide
        try:
            ok = bool(decide.api_key())
        except decide.DecisionError:
            return False, "the stored key looks malformed (decide.DecisionError)"
        return ok, "found (not shown)" if ok else \
            "not found: store it in the Keychain, as agent.py's own message says"
    except Exception as e:  # noqa: BLE001
        return False, f"could not check ({type(e).__name__})"
    finally:
        sys.path.remove(project)


def preflight(args, project: str, clips_dir: str, out: str | None) -> tuple[list, dict]:
    """[(level, what, detail)] with level ok / warn / FAIL, and the clips found."""
    checks: list[tuple[str, str, str]] = []

    def add(level, what, detail):
        checks.append((level, what, detail))

    # the script's own Python (drawing needs pyobjc)
    try:
        import numpy  # noqa: F401
        import AppKit  # noqa: F401
        import CoreText  # noqa: F401
        import Quartz  # noqa: F401
        add("ok", "this script's Python", f"{sys.version.split()[0]} with numpy and pyobjc")
    except ImportError as e:
        add("FAIL", "this script's Python", f"missing {e.name}: run it with the project's "
            ".venv/bin/python")
        return checks, {}

    # clips: each scene's, or its fallback line's (--alt)
    plan = plan_scenes(getattr(args, "alt", None) or ())
    ids = [sc["id"] for sc in plan]
    names = {sc["id"]: sc["clip"] for sc in plan if sc["clip"] != sc["id"]}
    clips, problems = find_clips(clips_dir, ids, names) if os.path.isdir(clips_dir) else \
        ({}, [f"no folder {short(clips_dir)}"])
    if problems:
        add("FAIL", "voice clips", "; ".join(problems))
    if clips:
        conv = [c.name for c in clips.values() if c.note]
        speech = sum(c.speech[1] - c.speech[0] for c in clips.values())
        add("ok" if not problems else "warn", "voice clips",
            f"{len(clips)} of {len(ids)} in {short(clips_dir)}, {speech:.1f} s of speech"
            + (f" (converted: {', '.join(conv)})" if conv else "")
            + (f"; fallback lines: {', '.join(names.values())}" if names else ""))
        gaps = [f"{c.name} {c.longest_gap:.2f} s" for c in clips.values()
                if c.longest_gap >= PAUSE_S - 0.05]
        if gaps:
            add("warn", "pauses inside clips", "the agent may act before the end: "
                + ", ".join(gaps))
        late = [c.name for c in clips.values() if c.speech[0] > 0.6]
        if late:
            add("warn", "clips start late", ", ".join(late))

    # ffmpeg
    if not (os.path.exists(FFMPEG) and os.path.exists(FFPROBE)):
        add("FAIL", "ffmpeg", "ffmpeg and ffprobe are needed (brew install ffmpeg)")
    else:
        have = encoders()
        devs = subprocess.run([FFMPEG, "-hide_banner", "-devices"], capture_output=True,
                              text=True, timeout=30).stdout
        filt = subprocess.run([FFMPEG, "-hide_banner", "-filters"], capture_output=True,
                              text=True, timeout=30).stdout
        need = [e for e in ("libx264", "aac", "gif") if e not in have]
        nf = [f for f in ("overlay", "palettegen", "paletteuse", "fps", "pad", "scale")
              if not re.search(rf"^\s*\S+\s+{f}\s", filt, re.M)]
        if need or nf:
            add("FAIL", "ffmpeg", "missing " + ", ".join(need + nf))
        elif args.recorder == "ffmpeg" and "avfoundation" not in devs:
            add("FAIL", "ffmpeg", "this ffmpeg has no avfoundation input: use --recorder "
                "screencapture")
        else:
            ver = subprocess.run([FFMPEG, "-version"], capture_output=True, text=True,
                                 timeout=30).stdout.split("\n")[0].split()[2:3]
            add("ok", "ffmpeg", f"{' '.join(ver)}: avfoundation, "
                + ("h264_videotoolbox" if "h264_videotoolbox" in have else
                   "libx264 (no hardware encoder: the recording costs more CPU)")
                + ", libx264, aac, gif")
    if args.recorder == "screencapture":
        add("warn", "recorder", "screencapture: its timing is estimated (about ±0.3 s)")
    if args.speakers and not shutil.which("afplay"):
        add("FAIL", "afplay", "--speakers needs afplay")

    # the project and its Python
    for f in ("agent.py", "voice.py", "decide.py", "mac_actions.py"):
        if not os.path.isfile(os.path.join(project, f)):
            add("FAIL", "project", f"no {f} in {short(project)}")
            return checks, clips
    vpy = os.path.join(project, ".venv", "bin", "python")
    if not os.path.exists(vpy):
        add("FAIL", "agent's Python", f"no {short(vpy)}")
    else:
        r = subprocess.run([vpy, "-c", "import sys, numpy, Quartz, AppKit, ApplicationServices; "
                            "import importlib.util as u; m = [x for x in ('mlx_whisper', "
                            "'sounddevice') if not u.find_spec(x)]; "
                            "print(sys.version.split()[0], *m)"],
                           capture_output=True, text=True, timeout=120)
        parts = r.stdout.split()
        if r.returncode or not parts:
            add("FAIL", "agent's Python", "it does not run: " + scrub(r.stderr.strip())[-200:])
        elif parts[1:]:
            add("FAIL", "agent's Python", "missing " + ", ".join(parts[1:]))
        else:
            add("ok", "agent's Python", f".venv/bin/python {parts[0]} (numpy, pyobjc, "
                "mlx_whisper, sounddevice)")
    src = open(os.path.join(project, "agent.py"), encoding="utf-8").read()
    vsrc = open(os.path.join(project, "voice.py"), encoding="utf-8").read()
    takes = '"--voice-input"' in src and re.search(r"def __init__\(self, source", vsrc)
    if takes:
        add("ok", "voice input", "agent.py takes --voice-input: the clips go in as microphone "
            "audio and nothing plays out loud" if not args.speakers else
            "--speakers: clips play out loud for the real microphone")
    elif args.speakers:
        add("ok", "voice input", "--speakers: clips play out loud for the real microphone "
            "(this agent.py has no --voice-input)")
    else:
        add("FAIL", "voice input", "this agent.py has no --voice-input (the pause change adds "
            "it): integrate that first, or use --speakers to play the clips out loud")
    add("ok" if whisper_downloaded() else "warn", "Whisper model",
        "downloaded" if whisper_downloaded() else
        "not downloaded yet: the agent downloads about 145 MB when it starts")
    ok, detail = check_key(project)
    add("ok" if ok else "FAIL", "OpenRouter key", detail)

    # permissions and apps (questions only: nothing is asked or changed)
    try:
        import ApplicationServices
        import AppKit
        import Quartz
        sr = bool(Quartz.CGPreflightScreenCaptureAccess())
        ax = bool(ApplicationServices.AXIsProcessTrusted())
        missing = [n for n, v in (("Screen Recording", sr), ("Accessibility", ax)) if not v]
        add("FAIL" if missing else "ok", "permissions",
            "missing " + " and ".join(missing) + " for the app running this (System Settings > "
            "Privacy & Security), then quit and reopen that app" if missing else
            "Screen Recording and Accessibility are allowed for the app running this")
        ws = AppKit.NSWorkspace.sharedWorkspace()
        gone = [n for n, b in (("Safari", SAFARI), ("TextEdit", TEXTEDIT))
                if ws.URLForApplicationWithBundleIdentifier_(b) is None]
        add("FAIL" if gone else "ok", "apps", "missing " + ", ".join(gone) if gone else
            "Safari and TextEdit are installed")
        locked = (Quartz.CGSessionCopyCurrentDictionary() or {}).get("CGSSessionScreenIsLocked")
        if locked:
            add("FAIL", "screen", "the screen is locked: unlock the Mac first (and stay at it: "
                "Google may ask something that only you should answer)")
        try:
            sm = subprocess.run(["defaults", "read", "com.apple.WindowManager",
                                 "GloballyEnabled"], capture_output=True, text=True,
                                timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            sm = ""
        if sm == "1":
            add("warn", "Stage Manager", "it is on: its strip shows pictures of other windows. "
                "Turn it off in Control Center for the recording")
        n = Quartz.CGGetActiveDisplayList(16, None, None)[2]
        b = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
        add("ok" if n == 1 else "warn", "displays",
            f"records the main display ({int(b.size.width)}x{int(b.size.height)} points)"
            + (f"; {n} displays: the others are not recorded" if n > 1 else ""))
    except Exception as e:  # noqa: BLE001
        add("FAIL", "permissions", f"could not check ({type(e).__name__})")

    free = shutil.disk_usage("/tmp").free
    add("ok" if free > 4e9 else "FAIL", "disk", f"{free / 1e9:.0f} GB free in /tmp")
    try:
        batt = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True,
                              timeout=10).stdout
        on_ac = "AC Power" in batt.split("\n")[0]
        add("ok" if on_ac else "warn", "power", "on power" if on_ac else
            "on battery: plug in power")
    except (OSError, subprocess.SubprocessError):
        pass
    try:  # the video's sound: the music, the mix, the agent's sounds (nothing is played)
        am = music_modules()
        enc = am.check_ffmpeg()
        add("ok", "music", f"tools/make_music.py and tools/add_music.py; the sound in {enc[0]} "
            f"at {am.KBPS[enc[0]]} kb/s")
    except Exception as e:  # noqa: BLE001 - any reason is told
        add("FAIL", "music", f"the video's music can't be made: {e}")
    gone = [os.path.basename(f) for f in CUE_FILES.values() if not os.path.isfile(f)]
    add("warn" if gone else "ok", "sounds", f"{', '.join(gone)} missing: those sounds are left "
        "out of the video" if gone else "the agent's sounds (" + ", ".join(
            os.path.splitext(os.path.basename(f))[0] for f in CUE_FILES.values())
        + ") go into the video where it printed '(sound: ...)'")
    snd = os.environ.get("SKYDIVE_SOUNDS", "").strip().lower()
    if snd in ("off", "0", "no"):
        add("FAIL", "sounds", f"SKYDIVE_SOUNDS={snd}: the agent makes no sounds and prints no "
            "'(sound: ...)' lines; unset it (the sounds stay on)")
    elif snd == "silent":
        add("warn", "sounds", "SKYDIVE_SOUNDS=silent: the sounds go into the video but are not "
            "heard while recording")
    if out:
        taken = [f for f in OUT_FILES if os.path.exists(os.path.join(out, f))]
        if taken and not args.overwrite:
            add("FAIL", "output", f"{short(out)} already has {', '.join(taken)}: choose a new "
                "--out, or add --overwrite")
    return checks, clips


def print_plan(args, project: str, clips_dir: str, checks: list) -> None:
    mode = "speakers" if args.speakers else "fifo"
    plan = plan_scenes(getattr(args, "alt", None) or ())
    say("Open Skydive demo recording: the plan (take 5, \"Apollo 11, by voice\")\n")
    say(f"  project: {short(project)}")
    say(f"  clips:   {short(clips_dir)}")
    say(f"  work:    {args.work or '/tmp/open-skydive-demo-<time>'} (a new folder)")
    say(f"  output:  {short(args.out) if args.out else '<work>/out'}: demo.mp4, demo.gif, "
        "demo/timings.json")
    say("\nChecks")
    for level, what, detail in checks:
        say(f"  {level:<5} {what}: {detail}")
    say("\nWhat --record --yes does")
    say(f"  1. a {args.countdown} s countdown; from then on, hands off the mouse and keyboard")
    say(f"  2. the scene: your clipboard kept in memory (never shown or written) with "
        f"\"{PLACEHOLDER}\" on it, put back when the run ends however it ends; a new folder "
        f"with '{PLAN_NAME}.rtf' (its title and 'Mission dates: ') open in TextEdit, the caret "
        "after 'Mission dates: ' (it stops if TextEdit has another window open); a new Safari "
        "PRIVATE window (File > New Private Window, pressed through Accessibility) with one "
        "tab, NASA's Moon page; it stops if the Favorites bar or the sidebar shows (it "
        "reads Safari's View menu, never changes it); " + " and ".join(
            n for n, _ in PROBE_URLS) + " opened once there, in a tab it closes again, to "
        "check that the agent's pages land in the private window and that YouTube asks for no "
        "consent, sign-in or robot check; every other app hidden, never quit; it stops if a "
        "window of another app (a floating window, Picture in Picture...) would still show; "
        "your files and windows are not touched")
    rec = "ffmpeg (avfoundation, 30 fps)" if args.recorder == "ffmpeg" else "screencapture -v"
    say(f"  3. records the main display with {rec}, then starts the agent: "
        ".venv/bin/python agent.py --voice" + ("" if args.speakers else " --voice-input <fifo>"))
    say(f"     every {GUARD_S:.1f} s it reads the private window's tabs: a tab with no web "
        "page (a Start Page, Favorites; a tab without a web address for longer than pages "
        f"took to get one in the tests before recording, at least {GUARD_S:.1f} s), more than "
        f"{MAX_TABS} tabs or another Safari window in front stops the recording at once, and "
        "no video is made; so do typing in Safari anywhere but the page, the address field "
        "keeping the keyboard focus, scrolling Google's results (their foot shows your "
        "location) and a window of another app during the video")
    say("  4. the scenes, each clip " + ("played out loud with afplay" if args.speakers else
                                         "fed to the agent as microphone audio (nothing "
                                         "plays out loud)") + ":")
    for i, sc in enumerate(plan, 1):
        alt = f" ({sc['clip']}.wav, the fallback line)" if sc["clip"] != sc["id"] else ""
        say(f"       {i}. {sc['id']:<9} “{sc['said']}”{alt}")
        say(f"          caption: {sc['caption']}; you should see: {SEES.get(sc['id'], '')}")
    for sid, (clip, said, _) in ALT_LINES.items():
        if all(sc["clip"] != clip for sc in plan):
            say(f"     --alt {sid}: the fallback line instead, {clip}.wav “{said}”")
    say(f"     it waits for the agent to say 'Listening...' again (up to "
        f"{args.scene_timeout:.0f} s), holds {args.hold:.1f} s (longer after "
        + ", ".join(f"{k} +{v:.1f} s" for k, v in HOLD_EXTRA.items()) + "), checks the result "
        "(yes/no and counts only: never page text, window names or the clipboard) and goes "
        "on; a step that waits for a spoken yes, or a line the agent did not understand, "
        "stops the take")
    say("  5. stops the agent and the recording, closes the private window (the video stops "
        "with it), shows the hidden apps again and puts your clipboard back; TextEdit and the "
        f"finished {PLAN_NAME} stay open for you to close")
    hit = getattr(args, "music_hit", None) or "done"
    say(f"  6. makes the video: a {TITLE_FRAMES / FPS:.1f} s title card (“{TITLE_CARD[0]}”, "
        f"“{TITLE_CARD[1]}”), the recording with its band (the spoken line, the scene's "
        "caption, 'done X.X s after you stopped talking · N steps'), then a "
        f"{END_FRAMES / FPS:.1f} s end card; labelled: “{LABEL[mode].rstrip('.')}”. The sound: "
        "the voice "
        "as it was fed, the agent's own sounds where it played them (from its '(sound: ...)' "
        "lines; nothing is played), and music from tools/make_music.py, its last chord on "
        f"{MUSIC_HITS[hit]} (--music-hit), mixed under them. demo.mp4 (under 8 MB), "
        "draft_nomusic.mp4 (the same without the music), demo.gif (no sound, under 3 MB)")
    say("\nBefore you record")
    for line in BEFORE_YOU_RECORD:
        say("  - " + line)


# ---------------------------------------------------------------- recording

def build_run(mode: str, label: str, rec_info: dict, results: list, agent: dict, voice_stats,
              aborted, windows: dict | None, notes: list, selftest: bool = False) -> dict:
    return {"version": 1, "mode": mode, "label": label, "selftest": selftest,
            "recorded": datetime.datetime.now().isoformat(timespec="seconds"),
            "recording": rec_info, "scenes": results, "agent": agent, "feeder": voice_stats,
            "aborted": aborted, "windows_seen": windows or {}, "notes": notes}


def save_clips(work: str, clips: dict) -> None:
    """Copies the clips as 16 kHz WAV into work/clips: what is fed (or played) is kept."""
    folder = os.path.join(work, "clips")
    os.makedirs(folder, exist_ok=True)
    for c in clips.values():
        dst = os.path.join(folder, getattr(c, "name", c.sid) + ".wav")
        write_wav(dst, c.samples)
        c.path = dst


def install_signals() -> None:
    def stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)


def move_to_trash(path: str) -> bool:
    """To the Trash (it can be put back from there), as the Finder does."""
    try:
        import AppKit
        import Foundation
        ok, _, _ = AppKit.NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
            Foundation.NSURL.fileURLWithPath_(path), None, None)
        return bool(ok)
    except Exception:  # noqa: BLE001
        return False


def held_lines(held: tuple, run: dict, work: str, rec_name: str) -> list[str]:
    """What to say when no video is made of a run (video_held), in plain words."""
    kind, what = held
    first = run["recording"]["first"]
    if kind == "privacy":
        at, stopped = what.get("at"), what.get("recording_stopped")
        lines = [f"STOPPED FOR PRIVACY: {what.get('why', 'privacy')}. No video is made."]
        if at and stopped:
            lines.append(f"The screen recording stopped {max(0.0, stopped - at):.1f} s after "
                         f"that, {at - first:.1f} s into {rec_name}.")
        lines.append(f"{rec_name} shows the screen until it stopped. "
                     + privacy_words(what.get("kind", "window")) + ".")
    else:
        lines = ["VIDEO HELD BACK: windows of other apps showed during the part that would be "
                 "the video, so no video is made:"]
        lines += [f"  {w['app']}: {w['from']:.1f}-{w['to']:.1f} s into the video "
                  f"({w['in_recording']:.1f} s into {rec_name})" for w in what]
        apps = " ".join(f"--allow-window {json.dumps(w['app'])}" for w in what)
        lines.append(f"{rec_name} shows them as they were (a notification's text, a floating "
                     "window...). Watch it there; if nothing private shows, make the video "
                     f"with: --remake {work} {apps}")
    lines.append(f"Only your account can open the folder it is in: {work}")
    return lines


def tell_held(held: tuple, run: dict, work: str, path: str, ask: bool | None = None) -> None:
    """Says why no video is made and what the screen recording shows; asks whether to move
    it to the Trash (only when someone can answer here)."""
    name = os.path.basename(path)
    say("")
    for line in held_lines(held, run, work, name):
        say(line)
    ask = sys.stdin.isatty() if ask is None else ask
    if not os.path.exists(path):
        return
    if ask:
        try:
            yes = input(f"Move {name} to the Trash now? [y/N] ").strip().lower() in ("y", "yes")
        except EOFError:
            yes = False
        if yes:
            say("Moved to the Trash." if move_to_trash(path) else
                f"It could not be moved; it is still at {path}")
            return
    say(f"Kept: {path}. Delete it, or move it to the Trash, once you have checked it.")


def record(args, project: str, clips: dict) -> int:
    global _LIVE
    _LIVE = True
    install_signals()
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    work = new_folder(args.work or f"/tmp/open-skydive-demo-{stamp}")
    out = args.out or os.path.join(work, "out")
    mode = "speakers" if args.speakers else "fifo"
    children = Children()
    children.start_watchdog(os.path.join(work, "watchdog.log"))
    try:  # keeps the display awake while this runs (and ends with it); changes no setting
        children.add("caffeinate", subprocess.Popen(
            ["caffeinate", "-d", "-i", "-w", str(os.getpid())], stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True))
    except OSError:
        say("  (caffeinate did not start: the display may sleep if this takes long)")
    mac, rec, agent, voice, director, keeper = None, None, None, None, None, None
    results, aborted, code, rec_info = [], None, 1, None
    stopper = PrivacyStop()
    plan = plan_scenes(getattr(args, "alt", None) or ())
    notes = ["Before recording, " + " and ".join(n for n, _ in PROBE_URLS) + " was opened once "
             "in the private window, in a tab that was then closed, to check that the agent's "
             "pages land there" + ("." if args.no_google_check else
                                   "; Google was checked for consent or sign-in pages.")]
    alts = [sc["clip"] for sc in plan if sc["clip"] != sc["id"]]
    if alts:
        notes.append("Fallback lines used: " + ", ".join(alts) + ".")
    say(f"Working in {work}")
    try:
        save_clips(work, clips)
        say(f"\nStarting in {args.countdown} s. Hands off the mouse and keyboard until it says "
            "it is done; Ctrl-C stops and cleans up.")
        for i in range(args.countdown, 0, -1):
            say(f"  {i}...")
            time.sleep(1)
        mac = RealMac(work, children, project)
        mac.mask_right = max(0.0, float(getattr(args, "mask_right", 0.0) or 0.0))
        say("Setting the scene up...")
        try:  # kept in memory only; put back however the run ends (restore_clipboard)
            keeper = ClipboardKeeper.live()
            say("  " + keeper.save_and_replace())
        except Exception as e:  # noqa: BLE001 - not started without it
            raise SetupError(f"The clipboard could not be kept ({type(e).__name__}), so nothing "
                             "was recorded: a copy that fails could paste it into the video.")
        plan_path = mac.make_plan()
        mac.setup_textedit(plan_path)
        if getattr(args, "normal_window", False):
            mac.setup_safari(normal=True)
            notes.append("Recorded in a NORMAL Safari window (--normal-window): check every "
                         "frame for the account, history or suggestions before publishing.")
        else:
            mac.setup_safari()
        mac.check_safari_bars(args.menus_checked)
        for seen in mac.probe_take5():
            notes.append(f"Opened once before recording and closed: {seen}.")
        if not args.no_google_check:  # the wiki scene may go through Google's results
            found = mac.google_check(args.google_wait)
            notes.append(f"Google's first page in the private window: {found}.")
        if mac.blank_seen:
            say(f"  (A page opened from another app went {mac.blank_seen:.1f} s without its web "
                f"address in its new tab: the guard allows {mac.blank_grace:.1f} s.)")
        mac.hide_others()
        mac.dock_safari()
        mac.front_safari()
        mac.check_start_window()  # one tab, the Moon page: no probe's tab left over
        mac.check_screen_clear()

        say("Recording the screen...")
        path = os.path.join(work, "screen.mkv" if args.recorder == "ffmpeg" else "screen.mov")
        if args.recorder == "ffmpeg":
            rec = start_recorder(children, path, [
                "-f", "avfoundation", "-capture_cursor", "1", "-capture_mouse_clicks", "0",
                "-framerate", str(FPS), "-pixel_format", "nv12", "-thread_queue_size", "1024",
                "-use_wallclock_as_timestamps", "1", "-t", str(args.max_minutes * 60),
                "-i", "Capture screen 0:none"])
        else:
            rec = ScreencaptureRecorder(children, path, args.max_minutes * 60)
            if not rec.wait_frames():
                raise SetupError("screencapture did not start: " + scrub(
                    (rec.proc.stderr.read() or b"").decode("utf-8", "replace"))[-300:])
        stopper.recorder = rec  # from now on a privacy stop stops the recording first
        mac.watch_start()
        mac.guard_start(stopper)

        vpy = os.path.join(project, ".venv", "bin", "python")
        if args.speakers:
            voice = Speaker(children)
            cmd = [vpy, "agent.py", "--voice"]
        else:
            fifo = os.path.join(work, "voice.fifo")
            os.mkfifo(fifo)
            children.add_file(fifo)
            voice = Feeder(fifo).start()
            cmd = [vpy, "agent.py", "--voice", "--voice-input", fifo]
        say("Starting the agent: " + " ".join(["agent.py", *cmd[2:]]))
        agent = Agent(cmd, project, children, os.path.join(work, "agent.log"),
                      halt=stopper.event)
        mac.agent_pid = agent.proc.pid
        director = Director(agent, voice, clips, [sc["id"] for sc in plan], args.hold,
                            args.scene_timeout, args.idle, check=mac.check, stopper=stopper,
                            said={sc["id"]: sc["said"] for sc in plan},
                            captions={sc["id"]: sc["caption"] for sc in plan})
        director.stop_early = args.stop_early
        agent.on_line = privacy_line_hook(stopper, director, mac.google_now, mac.safari_focus)
        stopper.wakers += [voice.close_now, agent.wake]
        t_ready = director.wait_ready(args.startup_timeout)
        if not stopper.event.is_set():
            mac.keep_front()  # in case the agent's start took the focus
            stopper.event.wait(args.lead)
        results = director.run()
        aborted = director.aborted
        ends = wind_down(voice, agent, rec, stopper, args.tail)
        mac.watch_stop()
        mac.close_window()  # the recording has stopped: the video and its sound stop too
        mac.unhide()
        mac.undock()
        restore_clipboard(keeper)  # the agent has stopped: nothing copies any more
        rec_info = rec.info()
        rec_info["recorder"] = args.recorder
        run = build_run(mode, LABEL[mode], rec_info, results,
                        {"command": "agent.py " + " ".join(cmd[2:]), "ready": t_ready,
                         "exit": agent.exit_t, "exit_code": agent.proc.returncode,
                         "pause_s": PAUSE_S}, voice.stats(), aborted, mac.seen, notes)
        run["privacy_stop"] = stopper.info()
        if run["privacy_stop"]:  # the recording's last frame
            run["privacy_stop"]["recording_stopped"] = rec_info["last"]
        run["wind_down"] = ends
        run["sounds"] = agent_sounds(agent.between(-math.inf, math.inf))  # mixed in later
        run["gif_crop"] = mac.gif_crop
        run["mask"] = mac.mask_box()
        run["menus"] = mac.menus
        run["guard"] = {"every_s": GUARD_S, "blank_after_open_s": mac.blank_seen,
                        "blank_grace_s": mac.blank_grace}
        run["plan"] = plan
        run["find_probe"] = mac.probe_info  # yes/no and counts only
        run["clipboard"] = {"concealed_not_kept": keeper.skipped, "put_back": keeper.restored,
                            "writes": keeper.writes, "items_without_data": keeper.no_data}
        with open(os.path.join(work, "run.json"), "w", encoding="utf-8") as fh:
            json.dump(run, fh, indent=1)
        held = video_held(run, args.lead, args.tail)  # --allow-window: only after watching it
        if held:
            code = 3
            tell_held(held, run, work, path)
            return 3
        if args.stop_early and aborted:
            say(f"\n{aborted[0].upper()}{aborted[1:]}. No video is made: record again.")
            code = 2
            return 2
        say("\nMaking the video...")
        out = prepare_out(out, args.overwrite)
        try:
            v_work, v_run = tighten_work(work, run) if args.tighten else (work, run)
            t = make_outputs(v_work, v_run, out, args.gif_scenes.split(","), args.lead,
                             args.tail, hit=args.music_hit, music_db=args.music_db,
                             cues=args.agent_sounds)
        except Exception as e:  # noqa: BLE001 - the recording is kept: --remake goes on
            say(f"\nThe recording is done, but making the video failed: {outputs_error(e)}\n"
                f"Try again without recording: {sys.argv[0]} --remake {work}")
            return 2
        code = 0 if t["ok"] else 2
        safe_report(t, out, work)
        return code
    except SetupError as e:
        say(f"\nStopped: {e}")
        return 1
    except KeyboardInterrupt:
        say("\nInterrupted: cleaning up.")
        return 130
    finally:
        try:
            if rec is not None and rec.proc.poll() is None:  # Ctrl-C, an error: the recording
                rec.stop()                                   # first
            if voice is not None:
                voice.close_now()
            if agent is not None and agent.proc.poll() is None:
                agent.stop()
            if mac is not None:
                mac.watch_stop()
                try:
                    mac.close_window()
                except Exception:  # noqa: BLE001
                    pass
                try:
                    mac.unhide()
                except Exception:  # noqa: BLE001
                    pass
                try:
                    mac.undock()
                except Exception:  # noqa: BLE001
                    pass
        finally:  # every outcome, even a second Ctrl-C meanwhile: an error, Ctrl-C, SIGTERM
            # (done once; Ctrl-C and SIGTERM are ignored meanwhile; the last chance: retries)
            restore_clipboard(keeper, final=True)
        children.stop_all()
        children.finish()
        if mac is not None and mac.window is not None:
            say(f"Left open for you to close: '{PLAN_NAME}' in TextEdit (the finished "
                "document; the file is in the work folder)" + (
                    "" if getattr(mac, "window_closed", False) else
                    " and the Safari private window") + ".")
        if code not in (0, 2):
            say(f"Files so far: {work}")


def prepare_out(out: str, overwrite: bool) -> str:
    if os.path.isdir(out):
        taken = [f for f in OUT_FILES if os.path.exists(os.path.join(out, f))]
        if taken and not overwrite:
            out = new_folder(out)
            say(f"  {', '.join(taken)} already in the output folder: writing to {out} instead")
    else:
        os.makedirs(out)
    return out


def outputs_error(e: BaseException) -> str:
    """What to say when making the video failed: the error's own words for the errors it
    expects (a tool that failed, a file); its type too for any other (a fault in this script),
    so that the message is never empty. Scrubbed (scrub)."""
    msg = scrub(str(e)).strip()
    if isinstance(e, (RuntimeError, OSError, subprocess.SubprocessError)) and msg:
        return msg
    return f"{type(e).__name__}" + (f": {msg}" if msg else "")


def safe_report(t: dict, out: str, work: str) -> None:
    """report(), which only prints: if it breaks, says so and where timings.json is; the run's
    result (its exit code) does not change."""
    try:
        report(t, out, work)
    except Exception as e:  # noqa: BLE001 - the files are made; only the summary is missing
        say(f"\n  (the summary could not be printed: {type(e).__name__}; see "
            f"{os.path.join(out, 'demo', 'timings.json')})")


def check_lines(scenes: list[dict]) -> list[str]:
    """What report() says about the checks after the scenes: how long they took (they run
    after each scene's hold, before the next scene: a long one is a long pause in the video)."""
    out = []
    took = [f"{s['id']} {s['check_s']:.1f} s" for s in scenes if s.get("check_s") is not None]
    if took:
        out.append("  checks after the scenes took: " + ", ".join(took))
    return out


def report(t: dict, out: str, work: str) -> None:
    say("\nScenes")
    for s in t["scenes"]:
        da = s.get("done_after_speech_end_s")
        steps = f", {steps_text(s.get('steps'))}" if s.get("steps") else ""
        say(f"  {s['id']:<9} {s['status']:<11} " + (f"done {da:.2f} s after the speech ended"
                                                     f"{steps}" if da is not None else
                                                     (s.get("why") or "")))
    for line in check_lines(t["scenes"]):
        say(line)
    v, snd = t["video"], t.get("sound") or {}
    enc = snd.get("encoding") or {}
    say(f"\n  {os.path.join(out, 'demo.mp4')}: {v['seconds']:.1f} s (a "
        f"{v['title_card'][1]:.1f} s title card, {v['recording'][1] - v['recording'][0]:.1f} s "
        f"recorded, a {v['end_card'][1] - v['end_card'][0]:.1f} s end card), "
        f"{v['bytes'] / 1e6:.2f} MB, {v['width']}x{v['height']}, music and sounds, "
        f"{enc.get('codec')} {enc.get('audio_kbps')} kb/s"
        + (" (OVER 8 MB)" if v["bytes"] >= MP4_LIMIT else ""))
    if v.get("draft_nomusic"):
        say(f"  {os.path.join(out, v['draft_nomusic']['file'])}: the same without the music, "
            f"{v['draft_nomusic']['bytes'] / 1e6:.2f} MB")
    mus = snd.get("music") or {}
    if mus:
        say(f"  the music's last chord at {mus['hit_at']:.2f} s ({mus.get('lands_on')}), "
            f"{(snd.get('mix') or {}).get('bed_db', MUSIC_BED_DB):g} dB under the voice; the "
            f"agent's sounds: {snd.get('agent_sounds') or 'mixed in'}")
    tight = t.get("tightened")
    if tight:
        say(f"  {tight['removed_s']:.1f} s of still screen cut between the scenes "
            f"({len(tight['cuts_in_recording_s'])} places)")
    for w in snd.get("warnings") or []:
        say(f"  sound: {w}")
    g = t["gif"]
    say(f"  {os.path.join(out, 'demo.gif')}: {g['bytes'] / 1e6:.2f} MB"
        + (f", scenes {', '.join(g.get('scenes', []))}" if g.get("scenes") else "")
        + (" (OVER 3 MB)" if g.get("over_limit") else ""))
    say(f"  {os.path.join(out, 'demo', 'timings.json')}")
    say(f"  the raw recording, agent log and clips: {work}")
    if t.get("unexpected_windows"):
        say("  WINDOWS THAT SHOULD NOT BE THERE: " + ", ".join(
            f"{w['app']} at {w['from']:.1f}-{w['to']:.1f} s" + (
                " (allowed with --allow-window)" if w.get("allowed") else
                "" if w.get("in_video", True) else " (before or after the video)")
            for w in t["unexpected_windows"]))
    for x in t.get("over_limit") or []:
        say(f"  OVER THE SIZE LIMIT: {x}. Not a take to use as it is; make it again "
            "(--remake) or record again.")
    scenes_ok = all(s["status"] == "ok" for s in t["scenes"]) and not t.get("aborted")
    if not t["ok"] and not (scenes_ok and t.get("over_limit")):
        say("  NOT EVERY SCENE WORKED: see the statuses above and timings.json; record again.")
    say("\nBefore publishing, watch it frame by frame for anything private (menu bar, Dock, "
        "notifications, page contents).")


# ---------------------------------------------------------------- the selftest's stand-ins

def fake_agent_main(argv: list[str]) -> None:
    """A stand-in for agent.py --voice --voice-input FIFO: reads the FIFO as voice.Mic does
    (16 kHz s16le, 50 ms blocks, room noise first), finds pauses the same way, and prints what
    agent.py prints, with known delays, from a plan. Logs what it saw for the selftest."""
    import numpy as np
    p = argparse.ArgumentParser()
    p.add_argument("--fake-agent", action="store_true")
    p.add_argument("--voice", action="store_true")
    p.add_argument("--voice-input", required=True)
    p.add_argument("--fake-plan", required=True)
    p.add_argument("--fake-log", required=True)
    a = p.parse_args(argv)
    plan = json.load(open(a.fake_plan, encoding="utf-8"))
    events = open(a.fake_log, "a", encoding="utf-8", buffering=1)
    arrivals: list[float] = []

    def ev(kind, **kw):
        events.write(json.dumps({"t": time.time(), "kind": kind, **kw}) + "\n")

    def out(s):
        print(s, flush=True)

    def dump():
        with open(a.fake_log + ".blocks.json", "w", encoding="utf-8") as fh:
            json.dump({"arrivals": arrivals}, fh)

    try:
        out("Loading the speech model (the first run downloads it: about 145 MB)...")
        time.sleep(plan.get("startup_s", 0.4))
        out(f"Taking the audio from {a.voice_input} instead of the microphone.")
        f = open(a.voice_input, "rb")  # waits for the writer, as voice.Mic does
        q: queue.Queue = queue.Queue()

        def reader():
            first = True
            while True:
                data = f.read(4) + f.read(2 * BLOCK - 4) if first else f.read(2 * BLOCK)
                first = False
                if len(data) < 2 * BLOCK:
                    break
                t = time.time()
                arrivals.append(t)
                q.put((t, np.frombuffer(data, "<i2").astype(np.float32) / 32768))
            q.put(None)
        threading.Thread(target=reader, daemon=True).start()

        def rms(b):
            return float(np.sqrt(np.mean(b ** 2)))
        room = []
        while len(room) < 10:
            item = q.get()
            if item is None:
                break
            room.append(rms(item[1]))
        thr = max(3.0 * (sum(room) / len(room) if room else 0.0), LOUD)
        out(f"Speak; it acts when you pause ({PAUSE_S}s). Say 'quit' to exit; Ctrl-C also exits.")
        out("Listening...")
        scenes = list(plan["scenes"])
        speech = asked = False
        loud_s = quiet = 0.0
        last_loud = None
        while True:
            item = q.get()
            if item is None:
                out("The voice input ended.")
                break
            t, b = item
            loud = rms(b) > thr
            if not speech:
                if loud:
                    speech, loud_s, quiet, asked, last_loud = True, BLOCK_S, 0.0, False, t
                continue
            if loud:
                loud_s, quiet, last_loud = round(loud_s + BLOCK_S, 3), 0.0, t
            else:
                quiet = round(quiet + BLOCK_S, 3)
            if loud_s < 0.3:
                if quiet >= 1.2:
                    speech = False
                continue
            sc = scenes[0] if scenes else {"id": "?", "said": "", "jev_ms": 300, "actions": []}
            final = asked and quiet >= 1.2
            if quiet >= PAUSE_S and not asked:
                asked = True
                ev("pause", scene=sc["id"], last_loud=last_loud)
                if sc.get("not_finished"):
                    time.sleep(sc["jev_ms"] / 1000)
                    out(f"  … [{sc['jev_ms']} ms] {sc['said']!r}: not finished (0.31), listening")
                    continue
            elif not final:
                continue
            ev("act_start", scene=sc["id"], final=final)
            scenes.pop(0)
            said = sc["said"]
            if said.lower().strip(" .!?") in EXIT_WORDS:
                ev("exit", scene=sc["id"])
                break
            t0 = time.time()
            time.sleep(sc["jev_ms"] / 1000)
            out(f"heard> {said}   [{sc['jev_ms']} ms, finished 0.97]")
            for k, (label, look_ms, act_ms, result) in enumerate(sc["actions"]):
                time.sleep(look_ms / 1000)
                out(f"  [{look_ms or sc['jev_ms']} ms] {label} (0.94)")
                if k == 0:  # as agent.py: one sound a command, as its first step starts
                    ev("sound", scene=sc["id"], sound="acting")
                    out("    (sound: acting)")
                time.sleep(act_ms / 1000)
                ev("act", scene=sc["id"], result=result)
                out(f"    -> {result}")
            time.sleep(0.25)
            out("  [250 ms] done (command_done 0.97)")
            out(f"  done in {time.time() - t0:.1f}s")
            out("Listening...")
            speech = asked = False
            loud_s = quiet = 0.0
    except KeyboardInterrupt:
        out("\nStopped.")
    finally:
        dump()


def fake_screen_main(argv: list[str]) -> None:
    """Gray frames for the selftest's recording, at real-time pace on stdout: a moving bar, a
    16-bit time code (tenths of a second since base), a white square for 0.3 s after each
    action of the fake agent and another, to its right, for 0.3 s after each of its sounds
    (from its event log)."""
    import numpy as np
    w, h, fps = int(argv[0]), int(argv[1]), int(argv[2])
    events, base = argv[3], float(argv[4])
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    img = np.empty((h, w), np.uint8)
    pos, rest, acts, sounds = 0, b"", [], []
    outf = sys.stdout.buffer
    t0, k = time.time(), 0
    try:
        while True:
            wait = t0 + k / fps - time.time()
            if wait > 0:
                time.sleep(wait)
            now = time.time()
            try:
                with open(events, "rb") as fh:
                    fh.seek(pos)
                    data = fh.read()
                pos += len(data)
                rest += data
                *done, rest = rest.split(b"\n")
                for line in done:
                    e = json.loads(line)
                    if e.get("kind") == "act":
                        acts.append(e["t"])
                    elif e.get("kind") == "sound":
                        sounds.append(e["t"])
            except FileNotFoundError:
                pass
            img.fill(48)
            x = (k * 12) % (w - 40)
            img[h - 120:h - 40, x:x + 40] = 200
            code = int(round((now - base) * 10)) & 0xFFFF
            for i in range(16):
                img[40:80, 40 + i * 60:80 + i * 60] = 255 if (code >> (15 - i)) & 1 else 0
            if any(t <= now < t + 0.3 for t in acts[-4:]):
                img[300:600, 570:870] = 255
            if any(t <= now < t + 0.3 for t in sounds[-4:]):
                img[SOUND_FLASH[0]:SOUND_FLASH[1], SOUND_FLASH[2]:SOUND_FLASH[3]] = 255
            outf.write(img.tobytes())
            outf.flush()  # all of it now: the frame's time is when ffmpeg has it
            k += 1
    except (BrokenPipeError, KeyboardInterrupt, SystemExit):
        pass


# ---------------------------------------------------------------- the selftest

SOUND_FLASH = (300, 450, 1000, 1150)  # the fake screen's square for a sound: y0, y1, x0, x1
FAKE_FIND_URL = "https://www.google.com/search?q=the+address+of+Juliana%27s+Pizza+in+Brooklyn"
FAKE_WIKI_URL = "https://en.wikipedia.org/wiki/Special:Search?search=Apollo+11"
FAKE = {  # per scene: Jev's first answer (ms), then actions (label, look ms, act ms, result),
    # with mac_actions' own result lines. Actions are 0.4 s or more apart: the fake screen
    # shows each for 0.3 s, and the selftest counts them on the recording
    "youtube": (400, [("open_url https://www.youtube.com/", 0, 650,
                       "Opened https://www.youtube.com/ in Safari."),
                      ("click 'Search'", 700, 200, "Clicked at (640, 96)."),
                      ("type_text 'NASA Apollo 11 landing'", 0, 500,
                       "Typed 'NASA Apollo 11 landing\\n' into Safari.")]),
    "click": (370, [("click 'the first video'", 900, 200, "Clicked at (420, 300).")]),
    "pause": (350, [("press_keys k", 0, 450, "Pressed k in Safari."),
                    ("drag 'the title'", 900, 300, "Dragged from (300, 660) to (980, 660)."),
                    ("press_keys cmd+c", 250, 200, "Pressed cmd+c in Safari.")]),
    "wiki": (380, [(f"open_url {FAKE_WIKI_URL}", 0, 650, f"Opened {FAKE_WIKI_URL} in Safari.")]),
    "notes": (360, [("drag 'July 16–24, 1969'", 900, 300, "Dragged from (812, 402) to (930, 402)."),
                    ("press_keys cmd+c", 250, 200, "Pressed cmd+c in Safari."),
                    ("open_app TextEdit", 0, 600, "TextEdit is open and in front."),
                    ("menu Edit > Paste and Match Style", 300, 250,
                     "Chose Edit > Paste and Match Style (alt+shift+cmd+v).")]),
    "fullscreen": (390, [("open_app Safari", 0, 600, "Safari is open and in front."),
                         ("click 'the YouTube tab'", 700, 200, "Clicked at (520, 52)."),
                         ("press_keys k", 0, 450, "Pressed k in Safari."),
                         ("press_keys f", 0, 450, "Pressed f in Safari.")]),
    "stop": (300, []),
}


def selftest_clips(folder: str) -> dict:
    """The scenes' lines as 16 kHz WAV files made with `say -o` (to a file: nothing plays)."""
    import numpy as np
    os.makedirs(folder, exist_ok=True)
    lines = [(sid, said) for sid, said, _ in SCENES] + \
        [(clip, said) for clip, said, _ in ALT_LINES.values()]
    for sid, said in lines:
        path = os.path.join(folder, sid + ".wav")
        r = subprocess.run(["say", "-o", path, "--file-format=WAVE",
                            "--data-format=LEI16@16000", said], capture_output=True, timeout=60)
        if r.returncode or not os.path.exists(path):  # no voices: speech-like bursts instead
            n = int((0.25 + 0.065 * len(said)) * RATE)
            t = np.arange(n) / RATE
            env = (np.sin(2 * np.pi * 4 * t) > -0.3) * (t > 0.15) * (t < n / RATE - 0.15)
            noise = np.random.default_rng(len(said)).normal(0, 0.12, n)
            write_wav(path, (np.clip(noise * env, -1, 1) * 32767).astype(np.int16))
    clips, problems = find_clips(folder, [s for s, _, _ in SCENES])
    if problems:
        raise RuntimeError("selftest clips: " + "; ".join(problems))
    return clips


class Results:
    def __init__(self):
        self.rows: list[tuple[bool, str, str]] = []

    def add(self, ok: bool, what: str, detail: str = "") -> bool:
        self.rows.append((bool(ok), what, detail))
        say(f"  {'PASS' if ok else 'FAIL'}  {what}" + (f": {detail}" if detail else ""))
        return bool(ok)

    @property
    def ok(self) -> bool:
        return all(ok for ok, _, _ in self.rows)


def selftest_run(work: str, clips: dict, hold: float = 1.0, ready_line: bool = False,
                 children: Children | None = None, ids: list[str] | None = None,
                 fake: dict | None = None, stopper: PrivacyStop | None = None,
                 alts=(), focus=lambda: "page") -> dict:
    """Steps 4 and 6's inputs, offline: a synthetic screen recorded by ffmpeg with wall-clock
    timestamps, the FIFO feeder, and the fake agent, run by the same Director, with the same
    privacy stop (stopper: its line check on the agent's output) and the same ending. alts:
    as --alt (clips: keyed by scene id, as find_clips gives them). focus: stands in for
    RealMac.safari_focus (typing into the page is allowed)."""
    children = children or Children()
    own = not children.watchdog
    if own:
        children.start_watchdog()
    scenes = {s["id"]: s for s in plan_scenes(alts)}
    ids = ids or list(scenes)
    fake = fake or FAKE
    stopper = stopper or PrivacyStop()
    plan = {"startup_s": 0.4, "scenes": [
        {"id": sid, "said": scenes[sid]["said"], "jev_ms": fake[sid][0], "actions": fake[sid][1],
         "not_finished": sid == "wiki"} for sid in ids]}
    plan_path = os.path.join(work, "fake-plan.json")
    with open(plan_path, "w", encoding="utf-8") as fh:
        json.dump(plan, fh)
    events = os.path.join(work, "fake-events.jsonl")
    open(events, "w").close()
    base = time.time()
    rec = screen = agent = feeder = None
    try:
        screen = children.add("fake-screen", subprocess.Popen(
            [sys.executable, THIS, "--fake-screen", "1440", "900", str(FPS), events, repr(base)],
            stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, start_new_session=True))
        rec = start_recorder(children, os.path.join(work, "screen.mkv"), [
            "-f", "rawvideo", "-pix_fmt", "gray", "-video_size", "1440x900",
            "-framerate", str(FPS), "-thread_queue_size", "1024",
            "-use_wallclock_as_timestamps", "1", "-t", "600", "-i", "pipe:0"],
            stdin=screen.stdout, feeder_proc=screen)
        screen.stdout.close()
        fifo = os.path.join(work, "voice.fifo")
        os.mkfifo(fifo)
        children.add_file(fifo)
        feeder = Feeder(fifo, open_timeout=60).start()
        stopper.recorder = rec
        agent = Agent([sys.executable, THIS, "--fake-agent", "--voice", "--voice-input", fifo,
                       "--fake-plan", plan_path, "--fake-log", events], work, children,
                      os.path.join(work, "agent.log"), halt=stopper.event)
        director = Director(agent, feeder, clips, ids, hold, 20.0, 8.0,
                            hold_extra={k: 0.5 for k in HOLD_EXTRA}, stopper=stopper,
                            said={k: v["said"] for k, v in scenes.items()},
                            captions={k: v["caption"] for k, v in scenes.items()})
        agent.on_line = privacy_line_hook(stopper, director, None, focus)
        stopper.wakers += [feeder.close_now, agent.wake]
        t_ready = director.wait_ready(60)
        if ready_line:
            say("READY " + json.dumps({"pids": children.pids(), "fifo": fifo,
                                       "watchdog": children.watchdog.pid}))
        stopper.event.wait(1.2)
        results = director.run()
        ends = wind_down(feeder, agent, rec, stopper, 1.5)
        info = rec.info()
        info["recorder"] = "selftest: fake screen piped to ffmpeg"
        run = build_run("fifo", LABEL["selftest"], info, results,
                        {"command": "fake agent", "ready": t_ready, "exit": agent.exit_t,
                         "exit_code": agent.proc.returncode, "pause_s": PAUSE_S},
                        feeder.stats(), director.aborted, {}, ["selftest"], selftest=True)
        run["privacy_stop"] = stopper.info()
        if run["privacy_stop"]:
            run["privacy_stop"]["recording_stopped"] = info["last"]
        run["wind_down"] = dict(ends, recorder_told=rec.t_stop, voice_closed=feeder.t_close,
                                agent_exit=agent.exit_t)
        run["gif_crop"] = {"screen": [1440, 900], "box": gif_box(0, 0, 1440, 900)}
        run["fake"] = {"base": base, "events": events}
        run["sounds"] = agent_sounds(agent.between(-math.inf, math.inf))
        with open(os.path.join(work, "run.json"), "w", encoding="utf-8") as fh:
            json.dump(run, fh, indent=1)
        return run
    finally:
        if feeder is not None:
            feeder.close_now()
        if agent is not None and agent.proc.poll() is None:
            agent.stop()
        if rec is not None and rec.proc.poll() is None:
            rec.stop()
        children.stop_all()
        if own:
            children.finish()


def decode_frames(path: str, w: int, h: int):
    """The frames of a video as RGB arrays (w x h), one at a time."""
    import numpy as np
    p = subprocess.Popen([FFMPEG, "-v", "error", "-i", path, "-vf",
                          f"scale={w}:{h}:flags=area:in_color_matrix=bt709:in_range=tv",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    size = w * h * 3
    try:
        while True:
            buf = p.stdout.read(size)
            if len(buf) < size:
                break
            yield np.frombuffer(buf, np.uint8).reshape(h, w, 3)
    finally:
        p.stdout.close()
        p.wait()


def runs_of(flags: list[bool]) -> list[tuple[int, int]]:
    out, start = [], None
    for i, f in enumerate(flags + [False]):
        if f and start is None:
            start = i
        elif not f and start is not None:
            out.append((start, i - 1))
            start = None
    return out


def selftest_verify(work: str, out: str, run: dict, res: Results) -> None:
    import numpy as np
    t = json.load(open(os.path.join(out, "demo", "timings.json"), encoding="utf-8"))
    fake = [json.loads(x) for x in open(run["fake"]["events"], encoding="utf-8") if x.strip()]
    blocks = json.load(open(run["fake"]["events"] + ".blocks.json", encoding="utf-8"))["arrivals"]
    v0 = t["video"]["starts_at_wall"]
    scenes = {s["id"]: s for s in t["scenes"]}
    raw = {s["id"]: s for s in run["scenes"]}

    res.add(len(scenes) == len(SCENES) and all(s["status"] == "ok" for s in scenes.values()),
            "every scene ran and finished",
            ", ".join(f"{k}:{s['status']}" for k, s in scenes.items()))
    res.add(t.get("ok") is True and t.get("over_limit") == [] and
            all("check_s" in s for s in t["scenes"]),
            "timings.json: ok, no file over its size limit, each check's time (none here)",
            f"ok {t.get('ok')}, over the limits: {t.get('over_limit')}")
    res.add(raw["wiki"]["lines"] and
            any("not finished" in s for _, s in raw["wiki"]["lines"]),
            "a 'not finished' pause was waited out (wiki)")
    res.add(all(s.get("check") is None and "trouble" not in s and s.get("exited") is
                (s["id"] == "stop") and s.get("caption_text") == SCENE_CAPTION[s["id"]] and
                s.get("clip_file") == s["id"] + ".wav" for s in run["scenes"]),
            "each scene's record: its caption and clip, no trouble lines, the agent out only "
            "after 'Stop listening'", ", ".join(f"{s['id']}:{s.get('clip_file')}"
                                                for s in run["scenes"]))

    # the agent's own view: pauses found 0.5 s after the speech, and done times
    acts = {}
    for e in fake:
        if e["kind"] == "act":
            acts[e["scene"]] = e["t"]
    pauses = {e["scene"]: e for e in fake if e["kind"] == "pause"}
    worst_done = max(abs(raw[k]["done"] - acts[k]) for k in acts)
    res.add(worst_done < 0.05, "done times = the agent's last action",
            f"worst {worst_done * 1000:.0f} ms")
    worst_end = max(abs(raw[k]["speech_end"] - (p["last_loud"])) for k, p in pauses.items())
    res.add(worst_end < 0.1, "speech end (from the feeder) = the agent's last loud block",
            f"worst {worst_end * 1000:.0f} ms")
    pause_gap = [p["t"] - p["last_loud"] for p in pauses.values()]
    res.add(all(abs(g - PAUSE_S) < 0.06 for g in pause_gap),
            f"the agent found each pause {PAUSE_S} s after the speech (real-time audio)",
            ", ".join(f"{g:.3f}" for g in pause_gap))
    expect = {k: round(acts[k] - raw[k]["speech_end"], 3) for k in acts}
    worst = max(abs(scenes[k]["done_after_speech_end_s"] - expect[k]) for k in acts)
    res.add(worst < 0.05, "timings.json done_after matches the agent's log",
            ", ".join(f"{k} {scenes[k]['done_after_speech_end_s']:.2f}" for k in acts))

    # FIFO pacing, from both ends
    st = run["feeder"]
    res.add(abs(st["mean_interval_ms"] - 50) < 0.5 and not st["stalls"] and
            st["late_ms_p99"] < 15, "the feeder keeps real-time pace",
            f"mean {st['mean_interval_ms']} ms, p99 late {st['late_ms_p99']} ms, "
            f"max late {st['late_ms_max']} ms, min gap {st['min_interval_ms']} ms, "
            f"stalls {len(st['stalls'])}")
    gaps = np.diff(np.array(blocks))
    span = blocks[-1] - blocks[0]
    drift = span - (len(blocks) - 1) * BLOCK_S
    res.add(len(blocks) > 100 and abs(drift) < 0.01 * span and gaps.min() > 0.02,
            "the agent got the audio in real time",
            f"{len(blocks)} blocks over {span:.2f} s (drift {drift * 1000:+.0f} ms), gaps "
            f"{gaps.min() * 1000:.0f}-{gaps.max() * 1000:.0f} ms, mean {gaps.mean() * 1000:.2f}")

    # the files
    mp4, gif = os.path.join(out, "demo.mp4"), os.path.join(out, "demo.gif")
    draft = os.path.join(out, "draft_nomusic.mp4")
    p = probe(mp4)
    v = next(s for s in p["streams"] if s["codec_type"] == "video")
    a = next((s for s in p["streams"] if s["codec_type"] == "audio"), None)
    size = os.path.getsize(mp4)
    dur = float(p["format"]["duration"])
    res.add(v["codec_name"] == "h264" and a and a["codec_name"] == "aac" and v["width"] == W
            and int(a.get("channels") or 0) == 2 and a.get("sample_rate") == str(AV_RATE)
            and size < MP4_LIMIT and abs(dur - t["video"]["seconds"]) < 0.1 and
            os.path.isfile(draft) and os.path.getsize(draft) < MP4_LIMIT,
            "demo.mp4: H.264 + AAC 48 kHz stereo, 1280 wide, under 8 MB; draft_nomusic.mp4 too",
            f"{v['width']}x{v['height']}, {dur:.2f} s, {size / 1e6:.2f} MB, "
            f"{t['sound']['encoding']['codec']} {t['sound']['encoding']['audio_kbps']} kb/s; "
            f"the draft {os.path.getsize(draft) / 1e6:.2f} MB")
    g = probe(gif)
    gv = g["streams"][0]
    cu = t["gif"].get("closeup") or {}
    gh = int(cu.get("height") or 0)
    full_h = int(round(GIF_W * v["height"] / (W * 2))) * 2  # scale=900:-2 of the video
    res.add(gv["codec_name"] == "gif" and gv["width"] == GIF_W and len(g["streams"]) == 1
            and gh > 0 and gv["height"] == gh + full_h and os.path.getsize(gif) < GIF_LIMIT,
            "demo.gif: 900 wide, a close-up above the whole screen, under 3 MB, no sound",
            f"{gv['width']}x{gv['height']} (close-up {gh} px), "
            f"{os.path.getsize(gif) / 1e6:.2f} MB, {t['gif'].get('fps')} fps, scenes "
            f"{', '.join(t['gif'].get('scenes', []))}")
    # the close-up shows the right place, frame for frame with the whole screen: the time
    # code's last 8 squares (bits 8-15, x 520-980 on the 1440 x 900 screen) are in the box
    cp = crop_px(run.get("gif_crop"), 1440, 900)
    if gh and cp:
        cw, ch, cx, cy = cp
        ph = int(cu.get("picture_height") or gh)
        kx, ky = GIF_W / cw, ph / ch
        same, n_gif, lows, gap = 0, 0, set(), 0.0
        for fr in decode_frames(gif, GIF_W, int(gv["height"])):
            n_gif += 1
            gap = max(gap, float(fr[ph:gh].mean()) if gh > ph else 255.0)
            top = [fr[int((60 - cy) * ky) - 2:int((60 - cy) * ky) + 3,
                      int((60 + i * 60 - cx) * kx) - 2:int((60 + i * 60 - cx) * kx) + 3].mean()
                   > 128 for i in range(8, 16)]
            fy = gh + int(60 * 0.625)
            full = [fr[fy - 2:fy + 3, int((60 + i * 60) * 0.625) - 2:
                       int((60 + i * 60) * 0.625) + 3].mean() > 128 for i in range(8, 16)]
            same += top == full
            lows.add(tuple(top))
        res.add(n_gif > 10 and same == n_gif and len(lows) > 10 and gap < 35,
                "the GIF's close-up: the box at its place, in step with the whole screen, "
                "a dark line under it", f"{same} of {n_gif} frames agree, {len(lows)} different "
                f"time codes, line {gap:.0f}/255")
    else:
        res.add(False, "the GIF's close-up", "no close-up was made")
    res.add(not re.search(re.escape(os.path.expanduser("~")), json.dumps(t)),
            "timings.json has no home-folder paths")

    # the picture, frame by frame (half size): the cards, then the recording 45 frames later
    hw, hh = W // 2, v["height"] // 2
    sh = v["height"] - BAND
    k = (W / 1440) / 2
    rec_from = int(round(t["video"]["recording"][0] * FPS))
    rec_to = int(round(t["video"]["recording"][1] * FPS))
    cards = {}
    for name in ("title", "end"):
        r = subprocess.run([FFMPEG, "-v", "error", "-i", os.path.join(work, "video", "cards",
                                                                     name + ".png"),
                            "-vf", f"scale={hw}:{hh}:flags=area", "-f", "rawvideo", "-pix_fmt",
                            "rgb24", "-"], capture_output=True, timeout=60)
        cards[name] = np.frombuffer(r.stdout, np.uint8).reshape(hh, hw, 3).astype(np.int16)
    caption, note, white, marker, beep, codes, is_card, right = [], [], [], [], [], [], [], []
    sy, sx = (int((SOUND_FLASH[0] + SOUND_FLASH[1]) / 2 * k),
              int((SOUND_FLASH[2] + SOUND_FLASH[3]) / 2 * k))
    my, mx = int(450 * k), int(720 * k)  # the action's square
    card_d = []
    for i, fr in enumerate(decode_frames(mp4, hw, hh)):
        on_rec = rec_from <= i < rec_to
        band = fr[(sh + CAPTION["y"]) // 2:(sh + CAPTION["y"] + 36) // 2, 10:hw - 10]
        gray = band.mean(axis=2)
        caption.append((int((gray > 190).sum()), int(((gray > 95) & (gray < 170)).sum())))
        nb = fr[(sh + NOTE["y"]) // 2:(sh + NOTE["y"] + 24) // 2, 10:hw // 2].astype(int)
        note.append(int(((nb[..., 0] > 170) & (nb[..., 1] > 140) & (nb[..., 2] < 120)).sum()))
        white.append(int((nb.min(axis=2) > 200).sum()))  # "· N steps"
        rb = fr[(sh + SCENE_CAP["y"]) // 2:(sh + SCENE_CAP["y"] + 24) // 2, hw // 2:hw - 4]
        cols = np.flatnonzero((rb.min(axis=2) > 200).any(axis=0))
        # the caption's width: from its right edge (SCENE_CAP's) to its leftmost white column
        right.append((SCENE_CAP["right"] // 2 - hw // 2 - int(cols[0])) * 2 if len(cols) else 0)
        marker.append(on_rec and float(fr[my - 6:my + 6, mx - 6:mx + 6].mean()) > 160)
        beep.append(on_rec and float(fr[sy - 6:sy + 6, sx - 6:sx + 6].mean()) > 160)
        f16 = fr.astype(np.int16)
        d = (float(np.abs(f16 - cards["title"]).mean()), float(np.abs(f16 - cards["end"]).mean()))
        card_d.append(d)
        is_card.append("title" if d[0] < 8 else "end" if d[1] < 8 else "")
        y = int(60 * k)  # the time code's squares: 40 px at (40 + 60 i, 40) on the 1440 screen
        bits = [fr[y - 2:y + 3, int((60 + i * 60) * k) - 2:int((60 + i * 60) * k) + 3].mean() > 128
                for i in range(16)]
        codes.append(int("".join("1" if b else "0" for b in bits), 2))
    n = len(caption)
    res.add(n == t["video"]["frames"] and abs(n - round(t["video"]["seconds"] * FPS)) <= 0,
            "frame count", f"{n} frames")
    titles = runs_of([c == "title" for c in is_card])
    ends = runs_of([c == "end" for c in is_card])
    res.add(rec_from == TITLE_FRAMES and titles == [(0, TITLE_FRAMES - 1)] and
            ends == [(rec_to, n - 1)] and n - rec_to == END_FRAMES,
            "the title card on the first 45 frames, the end card on the last 75",
            f"title {titles}, end {ends}, the recording on frames {rec_from}-{rec_to - 1}; off "
            f"the PNGs by {max(d[0] for d in card_d[:rec_from]):.2f} and "
            f"{max(d[1] for d in card_d[rec_to:]):.2f} at most, the nearest other frame "
            f"{min(min(d) for d in card_d[rec_from:rec_to]):.1f}")

    # captions: bright exactly while each clip plays
    bright = [c[0] > 40 for c in caption]
    spans = runs_of(bright)
    want = [(s["caption"][0], s["caption"][1]) for s in t["scenes"]]
    errs = []
    for (a0, b0) in want:
        f0, f1 = math.ceil(a0 * FPS - 1e-6), math.ceil(b0 * FPS - 1e-6) - 1
        best = min(spans, key=lambda r: abs(r[0] - f0)) if spans else (-99, -99)
        errs.append(max(abs(best[0] - f0), abs(best[1] - f1)))
    res.add(len(spans) == len(want) and max(errs) <= 1,
            "captions shown while each clip plays", f"{len(spans)} spans, worst {max(errs)} frames")
    # notes: gold from the done time on, with the scene's steps after them in white
    gold = runs_of([x > 15 for x in note])
    errs, steps_ok = [], []
    for s in t["scenes"]:
        f0 = round(s["note_at"] * FPS)
        best = min(gold, key=lambda r: abs(r[0] - f0)) if gold else (-99, -99)
        errs.append(abs(best[0] - f0))
        px = white[min(n - 1, f0 + 3)]
        steps_ok.append((px > 15) == bool(s["steps"]))
    res.add(len(gold) == len(t["scenes"]) and max(errs) <= 1,
            "'done X.X s after you stopped talking' appears at the done time",
            f"{len(gold)} notes, worst {max(errs)} frames")
    fake_steps = {sid: len(FAKE[sid][1]) for sid in FAKE}
    res.add(all(s["steps"] == fake_steps[s["id"]] for s in t["scenes"]) and
            all(s.get("steps") == fake_steps[s["id"]] for s in run["scenes"]) and all(steps_ok),
            "'N steps': the agent's action results, shown after the note (none for 'Stop')",
            ", ".join(f"{s['id']} {s['steps']}" for s in t["scenes"]))
    # the scene's caption, on the right from its clip on: its width says which it is
    cv = Canvas(W, BAND)
    errs = []
    for i, s in enumerate(t["scenes"]):
        nxt = t["scenes"][i + 1]["clip_start"] if i + 1 < len(t["scenes"]) else rec_to / FPS
        mid = int((s["clip_start"] + nxt) / 2 * FPS)
        errs.append(abs(right[mid] - cv.width(s["scene_caption"], SCENE_CAP["size"],
                                              SCENE_CAP["weight"])))
    res.add(max(errs) <= 8 and right[rec_from - 1] == 0 and right[rec_to] == 0,
            "each scene's caption on the right, right-aligned, while its scene runs",
            f"widths within {max(errs):.0f} px of the caption's")
    # the screen: the fake agent's action shows when the note says it is done
    on = runs_of(marker)
    act_times = [e["t"] for e in fake if e["kind"] == "act"]
    errs = []
    for ta in act_times:
        f0 = (ta - v0) * FPS
        best = min(on, key=lambda r: abs(r[0] - f0)) if on else (-99, -99)
        errs.append(abs(best[0] - f0))
    res.add(len(on) == len(act_times) and max(errs) <= 2.5,
            "screen in sync: each action shows on the recording at its time",
            f"{len(on)} flashes for {len(act_times)} actions, worst {max(errs):.1f} frames")
    base = run["fake"]["base"]
    off = []
    for i in range(rec_from + 5, rec_to - 5):
        expect_ds = (v0 + i / FPS - base) * 10
        d = (codes[i] - expect_ds + 32768) % 65536 - 32768
        off.append(d)
    off = np.array(off)
    res.add(np.abs(off).max() <= 1.5, "timeline: every frame's time code = its video time",
            f"{len(off)} frames, offset {off.mean() / 10:+.3f} s, worst {np.abs(off).max() / 10:.2f} s")

    # the agent's sounds: in the picture (the fake screen's square) and in the sound, where
    # its "(sound: ...)" lines came
    am = music_modules()
    tpl = cue_templates(am)
    lines = run_sounds(run)
    flashes = runs_of(beep)
    sound_ev = [e["t"] for e in fake if e["kind"] == "sound"]
    # the fake screen draws a square from the sound's event on, in the first frame drawn after
    # it; its frames reach the recorder `lag` frames late (its time codes say how late)
    lag = -float(off.mean()) / 10 * FPS
    errs = []
    for tl, _ in lines:
        f0 = (tl - v0) * FPS + lag
        best = min(flashes, key=lambda r: abs(r[0] - f0)) if flashes else (-99, -99)
        errs.append(best[0] - f0)
    res.add(len(lines) == len(sound_ev) == len(flashes) == sum(1 for x in FAKE.values() if x[1])
            and all(-0.7 <= e <= 1.7 for e in errs) and all(kd == "acting" for _, kd in lines),
            "the agent's sounds: one a command, each line in step with the screen's square",
            f"{len(lines)} lines, {len(flashes)} squares; after the screen's own "
            f"{lag:.1f}-frame delay, {min(errs):+.1f} to {max(errs):+.1f} frames")
    tracks = {"draft_nomusic.mp4": decode_sound(draft), "demo.mp4": decode_sound(mp4)}
    for name, x in tracks.items():
        errs, kinds = [], []
        for tl, kd in lines:
            got, at, _ = find_sound(x, tpl, tl - v0)
            errs.append(abs(at - (tl - v0)) if at is not None else 9.9)
            kinds.append(got == kd)
        res.add(max(errs) <= 0.010 and all(kinds) and
                len(t["sound"]["cues"]) == len(lines),
                f"{name}: each sound within 10 ms of its line, the right one",
                f"worst {max(errs) * 1000:.1f} ms over {len(errs)}")
    cues = t["sound"]["cues"]
    res.add(all(c["margin_db"] >= CUE_AUDIBLE_DB and not c["over_speech"] for c in cues),
            f"each sound at least {CUE_AUDIBLE_DB:.0f} dB over the music in its loudest band, "
            "none over the voice", f"{min(c['margin_db'] for c in cues):.1f} dB at the least, "
                                   f"{max(c['lifted_db'] for c in cues):.1f} dB lifted at most")
    mus = t["sound"]["music"]
    music = am.decode(os.path.join(work, "video", "music.wav"), 2)
    on_music = onset_near(music, mus["hit_at"])
    off_mix, corr = music_offset(music, tracks["demo.mp4"], mus["hit_at"])
    last_done = t["scenes"][-1]["done"]
    res.add(mus["hit"] == "done" and abs(mus["hit_at"] - last_done) < 1e-3 and
            len(music) == t["video"]["frames"] * AV_RATE // FPS and
            abs(on_music - mus["hit_at"]) <= 0.5 / FPS and abs(off_mix) <= 0.001 and
            corr > 0.7,
            "the music (by default): the video's length, its last chord on the last scene's "
            "done time ('Stop listening.'; its onset within half a frame), in demo.mp4 too",
            f"done at {last_done:.3f} s, the chord asked at {mus['hit_at']:.3f} s; its onset "
            f"{(on_music - mus['hit_at']) * 1000:+.1f} ms; the music in demo.mp4 "
            f"{off_mix * 1000:+.1f} ms (correlation {corr:.2f})")
    same = video_md5(draft) == video_md5(mp4) != ""
    res.add(same, "draft_nomusic.mp4 has demo.mp4's picture, untouched")

    # the voice where the captions say, silence between (the copy without music; the
    # agent's sounds where they are)
    r = subprocess.run([FFMPEG, "-v", "error", "-i", draft, "-vn", "-ac", "1", "-ar", str(RATE),
                        "-f", "s16le", "-"], capture_output=True, timeout=120)
    x = np.frombuffer(r.stdout, "<i2").astype(np.float32) / 32768
    m = len(x) // 160
    rms = np.sqrt(np.mean(x[:m * 160].reshape(m, 160) ** 2, axis=1))
    errs, quiet_ok = [], True
    for s in t["scenes"]:
        onset = s["clip_start"] + s["speech_in_clip_s"][0]
        i0 = max(0, int((onset - 0.3) * 100))
        loud = np.flatnonzero(rms[i0:i0 + 80] > LOUD)
        errs.append(abs((i0 + loud[0]) / 100 - onset) if len(loud) else 9.9)
    spans = [(s["clip_start"] - 0.1, s["clip_end"] + 0.1) for s in t["scenes"]] + \
        [(c["at"] - 0.01, c["at"] + 0.8) for c in cues]
    for i in range(m):
        tt = i / 100
        if not any(a0 <= tt <= b0 for a0, b0 in spans) and rms[i] > 0.003:
            quiet_ok = False
            break
    res.add(max(errs) < 0.05 and quiet_ok, "voice in the video at the fed times, silence between",
            f"worst onset {max(errs) * 1000:.0f} ms")


def decode_sound(path: str):
    """A file's sound as mono float at AV_RATE (ffmpeg: the MP4's edit list is applied, so
    sample 0 is the video's first frame)."""
    import numpy as np
    r = subprocess.run([FFMPEG, "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar",
                        str(AV_RATE), "-f", "f32le", "-"], capture_output=True, timeout=300)
    if r.returncode:
        raise RuntimeError(f"ffmpeg could not decode {os.path.basename(path)}")
    return np.frombuffer(r.stdout, "<f4").astype(np.float64)


def cue_templates(am) -> dict:
    """The agent's sounds, mono, their first 250 ms: what find_sound looks for."""
    return {k: am.decode(p, 2).astype("float64").mean(axis=1)[:AV_RATE // 4]
            for k, p in CUE_FILES.items() if os.path.exists(p)}


def find_sound(x, templates: dict, expect: float, search: float = 0.1):
    """Which of templates ({name: mono float}) starts in x near `expect` seconds, and when:
    (name, seconds, score), the best normalized cross-correlation within `search` s."""
    import numpy as np
    from scipy import signal as sps
    best = (None, None, -1.0)
    a = max(0, int(round((expect - search) * AV_RATE)))
    for name, tpl in templates.items():
        seg = x[a:a + int(2 * search * AV_RATE) + len(tpl)]
        if len(seg) < len(tpl):
            continue
        c = sps.correlate(seg, tpl, mode="valid", method="fft")
        e = np.sqrt(np.maximum(np.convolve(seg * seg, np.ones(len(tpl)), mode="valid"), 1e-20))
        r = c / (e * np.linalg.norm(tpl) + 1e-20)
        i = int(np.argmax(r))
        if r[i] > best[2]:
            best = (name, (a + i) / AV_RATE, float(r[i]))
    return best


def onset_near(x, expect: float, search: float = 0.1) -> float:
    """When x's level jumps most near `expect` seconds: 1 ms steps, the energy of the next
    8 ms against that of the 30 ms before (dB); the time of the biggest jump."""
    import numpy as np
    hop = AV_RATE // 1000
    a = max(0, int((expect - search - 0.05) * AV_RATE))
    seg = np.asarray(x[a:a + int((2 * search + 0.1) * AV_RATE)], dtype=np.float64)
    if seg.ndim == 2:
        seg = seg.mean(axis=1)
    m = len(seg) // hop
    e = (seg[:m * hop].reshape(m, hop) ** 2).sum(axis=1)
    c = np.concatenate(([0.0], np.cumsum(e)))
    best, at = -1e9, expect
    for i in range(30, m - 8):
        t = (a + i * hop) / AV_RATE
        if abs(t - expect) > search:
            continue
        jump = 10 * math.log10((c[i + 8] - c[i]) / 8 + 1e-20) - \
            10 * math.log10((c[i] - c[i - 30]) / 30 + 1e-20)
        if jump > best:
            best, at = jump, t
    return at


def music_offset(music, x, at: float):
    """Where the music (float (n, 2), as made) sits in a decoded mix x (mono) around `at`
    seconds: (its offset from where it was put, s; the correlation), over 1 kHz: add_music's
    crossover (250 Hz) shifts the phase of the lows, and the AAC encoder smears a chord's
    onset by a few ms, not its waveform."""
    import numpy as np
    from scipy import signal as sps
    sos = sps.butter(4, 1000, "highpass", fs=AV_RATE, output="sos")
    a, b = int(round((at - 0.5) * AV_RATE)), int(round((at + 0.5) * AV_RATE))
    m = sps.sosfiltfilt(sos, np.asarray(music, dtype=np.float64).mean(axis=1)[a:b])
    y = sps.sosfiltfilt(sos, np.asarray(x[a:b], dtype=np.float64))
    i = int(0.45 * AV_RATE)  # from 50 ms before `at`, 300 ms of it
    _, got, score = find_sound(y, {"music": m[i:i + int(0.3 * AV_RATE)]}, 0.45, search=0.05)
    return (got - 0.45 if got is not None else 9.9), score


def video_md5(path: str) -> str:
    r = subprocess.run([FFMPEG, "-v", "error", "-i", path, "-map", "0:v:0", "-c", "copy",
                        "-f", "md5", "-"], capture_output=True, text=True, timeout=120)
    return r.stdout.strip()


def selftest_steps(res: Results) -> None:
    """Steps from made-up agent lines, as agent.py prints them."""
    lines = ["heard> Copy the result and paste it   [340 ms, finished 0.97]",
             "  [340 ms] press_keys cmd+c (0.94)", "    (sound: acting)",
             "    -> Pressed cmd+c in Calculator.",
             "  [0 ms] open_app TextEdit, chosen with the step before",
             "    -> TextEdit is open and in front.",
             "    -> waiting for yes: empty the trash", "    (sound: waiting)",
             "    -> stopped: not sure what to do", "    (sound: not understood)",
             "    -> failed: no such menu", "    -> Cancelled: not confirmed",
             "    -> dropped: close the window", "    Cancelled. Not confirmed, so I didn't quit.",
             "  … [300 ms] 'and then': not finished (0.31), listening",
             "    -> Chose Format > Font > Bold (cmd+b).", "Listening..."]
    timed = [(1000.0 + i / 8, x) for i, x in enumerate(lines)]  # (exact in binary)
    sounds = agent_sounds(timed)
    old_run = {"scenes": [{"lines": [[t, x] for t, x in timed[:8]]},
                          {"lines": [[t, x] for t, x in timed[6:]]}]}
    res.add(step_count(lines) == 3 and step_count(timed) == 3 and step_count([]) == 0 and
            steps_text(3) == "3 steps" and steps_text(1) == "1 step" and steps_text(0) == "" and
            [k for _, k in sounds] == ["acting", "waiting", "not understood"] and
            sounds[0][0] == 1000.25 and sound_kind("(sound: waiting)") == "waiting" and
            sound_kind("    -> (sound: acting) typed") is None and
            run_sounds(old_run) == [[t, k] for t, k in sounds] and
            run_sounds({"sounds": [[2.0, "acting"]], "scenes": old_run["scenes"]}) ==
            [[2.0, "acting"]],
            "steps: the agent's action results, less waiting, cancelled, dropped, stopped and "
            "failed ones; its sounds from its '(sound: ...)' lines",
            f"{step_count(lines)} steps in {len(lines)} lines, sounds "
            + ", ".join(f"{k} at {t - 1000:.3f}" for t, k in sounds))


def selftest_band_fits(res: Results) -> None:
    """Every spoken line, caption and the widest note fit the band at 1280 px, unshrunk."""
    cv = Canvas(W, BAND)
    room = caption_room(cv)
    said = [s for _, s, _ in SCENES] + [s for _, s, _ in ALT_LINES.values()]
    caps = [c for _, _, c in SCENES] + [c for _, _, c in ALT_LINES.values()]
    w_said = max(cv.width(f"“{s}”", CAPTION["size"], CAPTION["weight"]) for s in said)
    w_caps = {c: cv.width(c, SCENE_CAP["size"], SCENE_CAP["weight"]) for c in caps}
    widest = max(w_caps, key=w_caps.get)
    key = widest  # the longest caption, beside the widest note
    w_note = cv.width(NOTE_MAX, NOTE["size"], NOTE["weight"])
    res.add(w_said <= W - 72 and max(w_caps.values()) <= room and key in w_caps and
            NOTE["x"] + w_note + ROW_GAP + w_caps[key] <= SCENE_CAP["right"],
            "the band's text fits at 1280 px without shrinking",
            f"spoken lines up to {w_said:.0f} of {W - 72} px; captions up to "
            f"{w_caps[widest]:.0f} px (“{widest}”; “{key}” {w_caps[key]:.0f}) of {room:.0f} px "
            f"beside the widest note ({w_note:.0f} px)")


def selftest_tighten(root: str, res: Results) -> None:
    """--tighten and the sound's defaults: the still stretches between the scenes (idle_cuts),
    the clock after the cuts (cut_time, tightened_run), tighten_work on a made-up 8 s
    recording whose still seconds are known, the flags' defaults (no agent sounds, the music
    MUSIC_BED_DB under the voice) and the longer label in the band, unshrunk."""
    import numpy as np
    near = lambda x, y, tol=1e-6: abs(x - y) <= tol  # noqa: E731
    # Made-up scenes: a-b cut after the last big change (14.0), not the small one (15.0); b-c
    # cut (a change under TIGHT_PIXELS); c failed, so no cut; d-e too short to cut (0.2 s)
    sc = [{"id": "a", "clip_start": 10.0, "clip_end": 12.0, "done": 13.0, "status": "ok"},
          {"id": "b", "clip_start": 20.0, "clip_end": 22.0, "done": 23.5, "status": "ok"},
          {"id": "c", "clip_start": 30.0, "clip_end": 31.0, "done": None, "status": "failed"},
          {"id": "d", "clip_start": 40.0, "clip_end": 41.0, "done": 41.5, "status": "ok"},
          {"id": "e", "clip_start": 43.2, "clip_end": 44.0, "done": 44.5, "status": "ok"}]
    ch = [(13.2, 500), (14.0, TIGHT_PIXELS), (15.0, TIGHT_PIXELS - 1), (24.0, 5)]
    cuts = idle_cuts({"scenes": sc}, ch)
    want = [[15.1, 19.6], [24.6, 29.6]]
    times = [(10.0, 10.0), (17.0, 15.1), (19.6, 15.1), (20.0, 15.5), (30.0, 20.5)]
    res.add(len(cuts) == len(want) and
            all(near(x, y) for c, w in zip(cuts, want) for x, y in zip(c, w)) and
            all(near(cut_time(x, want), y) for x, y in times),
            "--tighten: the still stretches between done scenes, after the screen's last change, "
            "and the clock after them, without gaps",
            f"cuts {cuts}; " + ", ".join(f"{x} s → {cut_time(x, want):.1f} s" for x, _ in times))
    first = 1700000000.0
    run = {"recording": {"first": first, "width": 2940, "frames": 2391}, "selftest": True,
           "scenes": [{"clip_start": first + 20, "done": first + 23.5, "done_s": 1.5,
                       "lines": [[first + 21, "heard> x"]]}]}
    t = tightened_run(run, [[first + 15.1, first + 19.6]])
    s = t["scenes"][0]
    res.add(near(s["clip_start"], first + 15.5, 1e-3) and near(s["done"], first + 19.0, 1e-3)
            and near(s["lines"][0][0], first + 16.5, 1e-3) and s["lines"][0][1] == "heard> x"
            and s["done_s"] == 1.5 and t["recording"]["width"] == 2940 and
            t["recording"]["frames"] == 2391 and t["selftest"] is True and
            run["scenes"][0]["clip_start"] == first + 20,
            "--tighten: the run's wall times move to the shortened clock; sizes, counts, "
            "seconds and yes/no stay as they were, and the run itself is unchanged",
            f"a line 20 s in → {s['clip_start'] - first:.1f} s")
    # tighten_work on a made-up recording: gray, a white square for 1.0-1.5 s and 5.0-5.5 s,
    # on wall-clock timestamps like the recorder's
    work = new_folder(os.path.join(root, "tighten"))
    os.makedirs(os.path.join(work, "clips"))
    src = os.path.join(work, "screen.mkv")
    ffmpeg("-f", "lavfi", "-i", "color=c=0x303030:s=320x240:r=30:d=8,drawbox=x=120:y=80:w=80:"
           "h=80:color=white:t=fill:enable='between(t,1,1.5)+between(t,5,5.5)'",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "10", "-pix_fmt", "yuv420p",
           "-output_ts_offset", f"{first:.0f}", src)
    pts = packet_times(src)
    p0 = pts[0] if pts else first
    run = {"version": 1, "label": LABEL["fifo"], "mask": None,
           "recording": {"file": "screen.mkv", "first": p0, "last": pts[-1] if pts else p0,
                         "frames": len(pts), "width": 320, "height": 240},
           "scenes": [{"id": "youtube", "clip_start": p0 + 0.2, "clip_end": p0 + 0.8,
                       "done": p0 + 1.0, "status": "ok"},
                      {"id": "pause", "clip_start": p0 + 4.6, "clip_end": p0 + 4.9,
                       "done": p0 + 5.0, "status": "ok"}]}

    def frames(path, n_px=320 * 240):
        r = subprocess.run([FFMPEG, "-v", "error", "-i", path, "-fps_mode", "passthrough",
                            "-vf", "format=gray", "-f", "rawvideo", "-"],
                           capture_output=True, timeout=120)
        return np.frombuffer(r.stdout, np.uint8).reshape(-1, 240, 320)
    try:
        new, t = tighten_work(work, run)
        out_pts = packet_times(os.path.join(new, "screen.mkv"))
        f_in, f_out = frames(src), frames(os.path.join(new, "screen.mkv"))
        rel = t["tightened"]["cuts_in_recording_s"]
        # (the cut: its first frame up to the first frame kept after it; edges to 1 ms)
        kept = [p - p0 for p in pts if not any(a - 1e-4 <= p - p0 < b - 1e-4 for a, b in rel)]
        box = lambda f: (f[:, 100:140, 140:180].mean(axis=(1, 2)) > 150).sum()  # noqa: E731
        steps = np.diff(out_pts) if len(out_pts) > 1 else np.array([1.0])
        at = len([p for p in kept if p < rel[0][0]]) if rel else 0  # first frame after the cut
        jump = float(np.abs(f_out[at].astype(int) - f_out[at - 1]).mean()) if rel else 99.0
        addr = t["scenes"][1]["clip_start"] - p0
        removed = t["tightened"]["removed_s"]
        a0, b0 = 1.0 + 16 / 30 + TIGHT_KEEP, 4.6 - TIGHT_PRE  # the still stretch, unsnapped
        res.add(len(rel) == 1 and a0 - 1e-3 <= rel[0][0] <= a0 + 1 / 30 + 1e-3 and
                b0 < rel[0][1] <= b0 + 1 / 30 + 1e-3 and abs(len(out_pts) - len(kept)) <= 1 and
                len(f_out) == len(out_pts) and box(f_in) == box(f_out) == 32 and
                float(steps.max()) <= 1.5 / 30 and jump < 1.0 and
                near(addr, 4.6 - removed, 0.01) and t["recording"]["frames"] == len(out_pts) and
                near(t["recording"]["last"] - t["recording"]["first"],
                     out_pts[-1] - out_pts[0], 1e-3) and
                t["label"] == run["label"] and t["tightened"]["from"] == "tighten",
                "--tighten on a made-up recording: the still seconds between the scenes are gone, "
                "the frames that move are all kept, no jump at the cut, the scenes on the new "
                "clock",
                f"cut {rel} s (recording); {len(pts)} → {len(out_pts)} frames "
                f"(expected {len(kept)}); white-square frames {box(f_in)} → {box(f_out)}; "
                f"largest frame step {float(steps.max()) * 1000:.0f} ms; change at the cut "
                f"{jump:.2f}; the second line at {addr:.2f} s")
        none, t2 = tighten_work(work, run, keep=3.0)
        res.add(t2["tightened"]["cuts_in_recording_s"] == [] and
                len(packet_times(os.path.join(none, "screen.mkv"))) == len(pts) and
                near(t2["scenes"][1]["clip_start"], p0 + 4.6, 1e-3),
                "--tighten with nothing still enough to cut: every frame kept, the clock unchanged",
                f"{len(pts)} frames")
    except (RuntimeError, OSError, ValueError, IndexError, KeyError) as e:
        res.add(False, "--tighten on a made-up recording", f"failed: {e}")
    a = build_parser().parse_args(["--remake", "x"])
    cv = Canvas(W, BAND)
    w_lab = max(cv.width(LABEL[m], LABEL_POS["size"]) for m in ("fifo", "speakers"))
    res.add(a.agent_sounds is False and a.tighten is False and a.music_db == MUSIC_BED_DB == -20.0
            and w_lab <= W - 72,
            "the video's defaults: the agent's sounds left out, the music 20 dB under the voice, "
            "no cuts unless --tighten; the label fits the band unshrunk",
            f"label {w_lab:.0f} of {W - 72} px")


def selftest_av(root: str, res: Results) -> None:
    """The video's cards, picture and sound, frame-exact, on a short made-up run: a gray
    screen with a white square on known frames, the agent's three sounds at those frames'
    times, two scenes' voices; the music's last chord on the end card's first frame; the size
    guard; the no-music copy; the GIF."""
    import numpy as np
    from scipy import signal as sps
    am = music_modules()
    work = new_folder(os.path.join(root, "av"))
    first = 1000.0  # the recording's first frame (wall time)
    marks = {"acting": 105, "waiting": 126, "not understood": 200}  # frames of the recording
    enable = "+".join(f"between(n,{k},{k + 2})" for k in marks.values())
    ffmpeg("-f", "lavfi", "-i", f"color=c=0x303030:s=640x400:r={FPS}:d=12,drawbox=x=200:y=100:"
           f"w=240:h=200:color=white:t=fill:enable='{enable}'", "-c:v", "libx264", "-preset",
           "veryfast", "-crf", "12", "-pix_fmt", "yuv420p", *COLOR_TAGS,
           os.path.join(work, "screen.mkv"))
    rng = np.random.default_rng(7)

    def burst(seconds):  # speech-like: syllables four times a second, over room noise
        n = int(seconds * RATE)
        t = np.arange(n) / RATE
        env = np.maximum(np.sin(2 * np.pi * 4 * t), 0) ** 2 * (t > 0.15) * (t < seconds - 0.15)
        x = rng.normal(0, 0.2, n) * env + rng.normal(0, 0.0005, n)
        return (np.clip(x, -1, 1) * 32767).astype(np.int16)
    os.makedirs(os.path.join(work, "clips"))
    voices = {"a.wav": burst(1.5), "b.wav": burst(1.2)}
    for name, x in voices.items():
        write_wav(os.path.join(work, "clips", name), x)
    sounds = [[round(first + k / FPS, 4), kind] for kind, k in marks.items()]
    t_s = {k: t for t, k in sounds}

    def scene(sid, clip, start, length, speech, done, lines):
        return {"id": sid, "said": SAID[sid], "caption_text": SCENE_CAPTION[sid],
                "clip_file": clip, "clip_s": length, "speech_s": [speech[0] - start,
                                                                  speech[1] - start],
                "clip_start": start, "clip_end": start + length, "speech_start": speech[0],
                "speech_end": speech[1], "status": "ok", "done": done,
                "done_after": round(done - speech[1], 3), "heard": [SAID[sid]],
                "lines": lines, "results": []}
    a_lines = [[1003.0, "heard> " + SAID["youtube"]], [1003.45, "  [300 ms] open_url x (0.94)"],
               [t_s["acting"], "    (sound: acting)"], [1003.9, "    -> Opened x in Safari."],
               [1004.0, "  [200 ms] press_keys cmd+c (0.94)"],
               [1004.1, "    -> Pressed cmd+c in Safari."],
               [1004.15, "    -> waiting for yes: empty the trash"],
               [t_s["waiting"], "    (sound: waiting)"],
               [1004.3, "    -> stopped: not sure what to do"], [1004.4, "    -> failed: no"]]
    run = {"version": 1, "mode": "fifo", "label": LABEL["selftest"], "selftest": True,
           "recording": {"file": "screen.mkv", "first": first, "last": first + 12.0,
                         "width": 640, "height": 400, "frames": 360},
           "scenes": [scene("youtube", "a.wav", 1001.6, 1.5, (1001.75, 1002.95), 1004.1,
                            a_lines),
                      scene("stop", "b.wav", 1005.3, 1.2, (1005.4, 1006.3), 1007.0,
                            [[t_s["not understood"], "    (sound: not understood)"]])],
           "agent": {"exit": 1007.0}, "sounds": sounds, "feeder": {}, "windows_seen": {},
           "notes": ["selftest"]}
    out = os.path.join(work, "out")
    os.makedirs(out)
    t0 = time.time()
    t = make_outputs(work, run, out, ["youtube"], 1.2, 1.5, hit="end")
    made_s = time.time() - t0
    v0 = 1000.4  # max(first + 0.05, the first clip - lead)
    skip = int(round((v0 - first) * FPS))  # 12 frames of the recording before the video's part
    frames = int(round((1007.0 + 1.5 - v0) * FPS))  # to the agent's exit + tail: 243
    total = TITLE_FRAMES + frames + END_FRAMES
    vid = t["video"]
    res.add(vid["frames"] == total and vid["title_card"] == [0.0, TITLE_FRAMES / FPS] and
            abs(vid["recording"][1] - (TITLE_FRAMES + frames) / FPS) < 1e-6 and
            abs(vid["seconds"] - total / FPS) < 1e-6,
            "a short made-up run: title card, recording and end card add up",
            f"{TITLE_FRAMES} + {frames} + {END_FRAMES} frames, made in {made_s:.1f} s")

    # the picture: the cards on exactly their frames; each white square TITLE_FRAMES later
    mp4, draft = os.path.join(out, "demo.mp4"), os.path.join(out, "draft_nomusic.mp4")
    qw, qh = W // 4, int(vid["height"]) // 4
    cards = {}
    for name in ("title", "end"):
        r = subprocess.run([FFMPEG, "-v", "error", "-i", os.path.join(work, "video", "cards",
                                                                     name + ".png"),
                            "-vf", f"scale={qw}:{qh}:flags=area", "-f", "rawvideo", "-pix_fmt",
                            "rgb24", "-"], capture_output=True, timeout=60)
        cards[name] = np.frombuffer(r.stdout, np.uint8).reshape(qh, qw, 3).astype(int)
    is_title, is_end, square, diffs = [], [], [], []
    for fr in decode_frames(mp4, qw, qh):
        f = fr.astype(int)
        d_title, d_end = (float(np.abs(f - cards[k]).mean()) for k in ("title", "end"))
        diffs.append((d_title, d_end))
        is_title.append(d_title < 8)
        is_end.append(d_end < 8)
        # the square's middle, (640, 400) / 4, on the recording's frames
        square.append(not (is_title[-1] or is_end[-1]) and float(f[90:110, 150:170].mean()) > 160)
    n = len(square)
    want_sq = [TITLE_FRAMES + k - skip for k in marks.values()]
    got_sq = runs_of(square)
    res.add(n == total and runs_of(is_title) == [(0, TITLE_FRAMES - 1)] and
            runs_of(is_end) == [(TITLE_FRAMES + frames, total - 1)],
            "the title card on frames 0-44 only, the end card on the last 75 only",
            f"{n} frames; title {runs_of(is_title)}, end {runs_of(is_end)}; off the PNGs by "
            f"{max(d[0] for d in diffs[:TITLE_FRAMES]):.2f} and "
            f"{max(d[1] for d in diffs[-END_FRAMES:]):.2f} at most, the nearest other frame "
            f"{min(min(d) for d in diffs[TITLE_FRAMES:-END_FRAMES]):.1f}")
    res.add([a for a, _ in got_sq] == want_sq and all(b - a == 2 for a, b in got_sq),
            "the picture: a square drawn on recording frame k shows on video frame "
            f"{TITLE_FRAMES} + k - {skip}, exactly",
            f"squares on {[a for a, _ in got_sq]}, expected {want_sq}")

    # the sound: each of the agent's sounds where its line came, the right one; the voice
    tpl = cue_templates(am)
    tracks = {"draft_nomusic.mp4": decode_sound(draft), "demo.mp4": decode_sound(mp4)}
    for name, x in tracks.items():
        errs, kinds = [], []
        for kind, k in marks.items():
            want = (TITLE_FRAMES + k - skip) / FPS
            got, at, score = find_sound(x, tpl, want)
            errs.append(abs(at - want) if at is not None else 9.9)
            kinds.append(got == kind)
        res.add(len(tpl) == 3 and max(errs) <= 0.010 and all(kinds),
                f"{name}: each sound at its line's time (the square's frame), the right one",
                ", ".join(f"{k} {e * 1000:+.1f} ms" for k, e in zip(marks, errs)))
    x = tracks["draft_nomusic.mp4"]
    errs = []
    for s in run["scenes"]:
        v = sps.resample_poly(voices[s["clip_file"]].astype(np.float64) / 32768, 3, 1)
        want = s["clip_start"] - v0 + TITLE_FRAMES / FPS
        _, at, _ = find_sound(x, {"voice": v[:AV_RATE // 2]}, want)
        errs.append(abs(at - want))
    res.add(max(errs) <= 0.010, "the voice where it was fed, after the title card",
            ", ".join(f"{e * 1000:.1f} ms" for e in errs))

    # the music: made for the video, its last chord on the end card's first frame
    mus = t["sound"]["music"]
    hit_t = (TITLE_FRAMES + frames) / FPS
    music = am.decode(os.path.join(work, "video", "music.wav"), 2)
    on_music = onset_near(music, hit_t)
    off_mix, corr = music_offset(music, tracks["demo.mp4"], hit_t)
    vs = [{"v_done": 1004.1 - v0}, {"v_done": 1007.0 - v0}]
    done_t = music_hit("done", vs, frames, TITLE_FRAMES / FPS, total / FPS)
    res.add(mus["hit"] == "end" and abs(mus["hit_at"] - hit_t) < 1e-6 and
            len(music) == total * AV_RATE // FPS and abs(on_music - hit_t) <= 0.010 and
            abs(off_mix) <= 0.001 and corr > 0.7 and abs(done_t - (1007.0 - v0 + 1.5)) < 1e-6,
            "the music: the video's length, its last chord on the end card's first frame "
            "(--music-hit end), there in demo.mp4 too; the default, done: the last scene's "
            "done time",
            f"asked {hit_t:.3f} s (frame {TITLE_FRAMES + frames}); the chord's onset in "
            f"music.wav {(on_music - hit_t) * 1000:+.1f} ms; the music in demo.mp4 "
            f"{off_mix * 1000:+.1f} ms (correlation {corr:.2f}); done: {done_t:.3f} s")
    cues = t["sound"]["cues"]
    res.add(len(cues) == 3 and all(c["margin_db"] >= CUE_AUDIBLE_DB and not c["over_speech"]
                                   for c in cues),
            f"each sound at least {CUE_AUDIBLE_DB:.0f} dB over the music in its loudest band, "
            "none over the voice", ", ".join(f"{c['kind']} +{c['margin_db']:.1f} dB at "
                                             f"{c['band_hz']} Hz" for c in cues))

    # the copy without music: the same picture; silent where only the music plays
    quiet = slice(int(0.2 * AV_RATE), int(1.2 * AV_RATE))  # the title card
    rms = {k: float(np.sqrt(np.mean(x[quiet] ** 2))) for k, x in tracks.items()}
    same = video_md5(draft) == video_md5(mp4) != ""
    res.add(same and rms["draft_nomusic.mp4"] < 1e-4 and rms["demo.mp4"] > 3e-3 and
            os.path.getsize(draft) < MP4_LIMIT,
            "draft_nomusic.mp4: the same picture, no music",
            f"picture {'identical' if same else 'DIFFERENT'}; under the title card "
            f"{rms['draft_nomusic.mp4']:.5f} without, {rms['demo.mp4']:.4f} with")

    # the streams, the steps, the GIF
    p = probe(mp4)
    a = next((s for s in p["streams"] if s["codec_type"] == "audio"), {})
    g = probe(os.path.join(out, "demo.gif"))
    scn = {s["id"]: s for s in t["scenes"]}
    res.add(a.get("codec_name") == "aac" and int(a.get("channels") or 0) == 2 and
            a.get("sample_rate") == str(AV_RATE) and scn["youtube"]["steps"] == 2 and
            scn["stop"]["steps"] == 0 and len(g["streams"]) == 1 and
            g["streams"][0]["codec_name"] == "gif" and
            os.path.getsize(os.path.join(out, "demo.gif")) < GIF_LIMIT,
            "AAC stereo 48 kHz; steps per scene; the GIF silent and under 3 MB",
            f"{t['sound']['encoding']['codec']} {t['sound']['encoding']['audio_kbps']} kb/s; "
            f"steps youtube {scn['youtube']['steps']}, stop {scn['stop']['steps']}; GIF "
            f"{os.path.getsize(os.path.join(out, 'demo.gif')) / 1e6:.2f} MB")

    # the size guard: a picture too big for the limit is made again, smaller
    noise = os.path.join(work, "noise.mkv")
    ffmpeg("-f", "lavfi", "-i", f"nullsrc=s=320x240:r={FPS}:d=2,geq=random(1)*255:128:128",
           "-frames:v", str(2 * FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "12",
           "-pix_fmt", "yuv420p", noise)
    sil = np.zeros((2 * AV_RATE, 2), np.int16)
    codec = am.check_ffmpeg()[0]
    limit = 150_000
    gdir = os.path.join(work, "guard")
    os.makedirs(gdir)
    enc = encode_final(noise, sil, sil, os.path.join(gdir, "draft_nomusic.mp4"),
                       os.path.join(gdir, "demo.mp4"), 2.0, codec, am.KBPS[codec], limit, gdir,
                       start_kbps=2000)
    sizes = [x["bytes"] for x in enc["tries"]]
    res.add(len(sizes) > 1 and sizes[0] >= limit and sizes[-1] < limit and
            not enc["over_limit"] and enc["audio_kbps"] == am.KBPS[codec] and
            os.path.getsize(os.path.join(gdir, "demo.mp4")) < limit,
            "the size guard: over the limit, the picture is made again at a lower bit rate",
            " -> ".join(f"{x['video_kbps']} kb/s {x['bytes']:,} B" for x in enc["tries"])
            + f" (limit {limit:,})")


def selftest_cleanup(clips_dir: str, root: str, res: Results, kill: int) -> None:
    """Starts a child run, stops it with `kill` once the agent listens, and checks that its
    processes and FIFO are gone."""
    name = "SIGINT" if kill == signal.SIGINT else "SIGKILL"
    work = new_folder(os.path.join(root, f"cleanup-{name.lower()}"))
    p = subprocess.Popen([sys.executable, THIS, "--selftest-child", work, "--clips", clips_dir],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    info, end = None, time.time() + 90
    log = []
    while time.time() < end:
        line = p.stdout.readline()
        if not line:
            break
        log.append(line)
        if line.startswith("READY "):
            info = json.loads(line[6:])
            break
    if not info:
        res.add(False, f"cleanup after {name}", "the child run did not start: "
                + "".join(log[-5:]).strip())
        p.kill()
        p.wait()
        return
    threading.Thread(target=lambda: [log.append(x) for x in p.stdout], daemon=True).start()
    time.sleep(2.5)
    p.send_signal(kill)
    try:
        p.wait(20)
    except subprocess.TimeoutExpired:
        p.kill()

    def alive(pid):
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
    pids = dict(info["pids"], watchdog=info["watchdog"])
    end = time.time() + 15
    while time.time() < end and (any(alive(x) for x in pids.values()) or
                                 os.path.exists(info["fifo"])):
        time.sleep(0.2)
    left = [k for k, x in pids.items() if alive(x)]
    res.add(not left and not os.path.exists(info["fifo"]),
            f"after {name}: agent, recorder and FIFO cleaned up" +
            (" (by the watchdog)" if kill == signal.SIGKILL else ""),
            f"stopped {', '.join(pids)}" + (f"; STILL RUNNING: {left}" if left else "")
            + ("; FIFO left" if os.path.exists(info["fifo"]) else ""))


def selftest_rules(root: str, res: Results) -> None:
    """The privacy rules, the menu readings and the close-up's box, with made-up input."""
    # the work folders: only this account can open them
    sub = new_folder(os.path.join(root, "mode-check"))
    modes = {p: stat.S_IMODE(os.stat(p).st_mode) for p in (root, sub)}
    res.add(all(m == 0o700 for m in modes.values()), "work folders are 0700",
            ", ".join(oct(m) for m in modes.values()))

    # the private window's readings: the start page, and a Google page
    W1 = 7
    G = "https://www.google.com/search?q=x"
    ok_st = {"front": W1, "windows": 2, "tabs": 2, "current": 2, "urls": [PIZZA_URL, G]}
    T = 1000.0  # the time of the reading; blank: {tab: first seen without an address}
    g_slow = blank_grace(0.6)  # a Mac whose Safari took 0.6 s to give a new page's address
    cases = [
        ("all web pages", ok_st, {}, GUARD_S, None),
        ("only the start tab", dict(ok_st, tabs=1, current=1, urls=[START_URL]), {}, GUARD_S,
         None),
        ("favorites:// tab", dict(ok_st, urls=[PIZZA_URL, "favorites://"]), {}, GUARD_S, "tab"),
        ("blank tab, first look", dict(ok_st, urls=[PIZZA_URL, ""]), {}, GUARD_S, None),
        ("blank tab, 0.6 s on", dict(ok_st, urls=[PIZZA_URL, ""]), {2: T - 0.6}, GUARD_S,
         "tab"),
        ("about:blank, 0.6 s on", dict(ok_st, urls=["about:blank", PIZZA_URL]), {1: T - 0.6},
         GUARD_S, "tab"),
        ("blank 0.6 s, slow Safari", dict(ok_st, urls=[PIZZA_URL, ""]), {2: T - 0.6}, g_slow,
         None),
        ("blank 1.8 s, slow Safari", dict(ok_st, urls=[PIZZA_URL, ""]), {2: T - 1.8}, g_slow,
         "tab"),
        ("blank after the scene", dict(ok_st, urls=[PIZZA_URL, ""]), {}, 0.0, "tab"),
        (f"{MAX_TABS} tabs", dict(ok_st, tabs=MAX_TABS, urls=ok_st["urls"] + [G] * (
            MAX_TABS - 2)), {}, GUARD_S, None),
        (f"{MAX_TABS + 1} tabs", dict(ok_st, tabs=MAX_TABS + 1, urls=ok_st["urls"] + [G] * (
            MAX_TABS - 1)), {}, GUARD_S, "tab"),
        ("another window in front", dict(ok_st, front=W1 + 1), {}, GUARD_S, "window"),
        ("a new window", dict(ok_st, windows=3), {}, GUARD_S, "window"),
        ("Safari quit", {"running": False, "front": None, "windows": 0, "tabs": 0,
                         "current": 0, "urls": []}, {}, GUARD_S, "window"),
    ]
    # the windows read (wins: id, tabs or -1, bounds), with the screen: full screen
    SCR, FULL, BOX = (1470.0, 956.0), (0.0, 0.0, 1470.0, 956.0), (100.0, 50.0, 1300.0, 900.0)
    BAR, ME = (0.0, 0.0, 1470.0, 52.0), 3  # full screen's toolbar; your own Safari window

    def wst(front, wins, **kw):
        return dict(ok_st, front=front, wins=wins, screen=SCR,
                    windows=sum(1 for _, k, _ in wins if k > 0), **kw)
    cases += [
        ("full screen, its toolbar in front", wst(90, [(90, -1, BAR), (W1, 2, FULL),
                                                       (ME, 1, BOX)]), {}, GUARD_S, None),
        ("full screen, the window in front", wst(W1, [(W1, 2, FULL), (90, -1, BAR),
                                                      (ME, 1, BOX)]), {}, GUARD_S, None),
        ("a video full screen", wst(91, [(91, -1, FULL), (W1, 2, BOX), (ME, 1, BOX)]), {},
         GUARD_S, None),
        ("a video full screen, after the scene", wst(91, [(91, -1, FULL), (W1, 2, BOX),
                                                          (ME, 1, BOX)]), {}, 0.0, None),
        ("going full screen, 1 s", wst(90, [(90, -1, BAR), (W1, 2, BOX), (ME, 1, BOX)]),
         {"front": T - 1.0}, GUARD_S, None),
        ("no tabs in front, 2.5 s", wst(90, [(90, -1, BOX), (W1, 2, BOX), (ME, 1, BOX)]),
         {"front": T - 2.5}, GUARD_S, "window"),
        ("your window in front, full screen", wst(ME, [(ME, 1, FULL), (W1, 2, FULL)]), {},
         GUARD_S, "window"),
        ("your window in front", wst(ME, [(ME, 1, BOX), (W1, 2, BOX)]), {}, GUARD_S,
         "window"),
        ("your window in front, in the Dock", wst(ME, [(ME, 1, BOX), (W1, 2, BOX)],
                                                  docked={ME}), {}, GUARD_S, None),
        ("another window in the Dock, yours in front", wst(ME, [(ME, 1, BOX), (W1, 2, BOX)],
                                                           docked={95}), {}, GUARD_S,
         "window"),
        ("a new window behind, full screen", wst(W1, [(W1, 2, FULL), (ME, 1, BOX),
                                                      (95, 1, BOX)]), {}, GUARD_S, "window"),
        ("front window not read", wst(99, [(W1, 2, FULL), (ME, 1, BOX)]), {}, GUARD_S,
         "window"),
        ("no screen size", dict(wst(90, [(90, -1, FULL), (W1, 2, FULL), (ME, 1, BOX)]),
                                screen=None), {"front": T - 2.5}, GUARD_S, "window"),
        ("full screen, a blank tab 0.6 s", wst(90, [(90, -1, BAR), (W1, 2, FULL),
                                                    (ME, 1, BOX)], urls=[PIZZA_URL, ""]),
         {2: T - 0.6}, GUARD_S, "tab"),
    ]
    got = {name: safari_privacy(st, W1, 2, blank, now=T, grace=g)[1] or None
           for name, st, blank, g, _ in cases}
    kept_front = safari_privacy(wst(90, [(90, -1, BOX), (W1, 2, BOX), (ME, 1, BOX)]), W1, 2,
                                {"front": T - 0.5}, now=T)[2]
    kept = safari_privacy(dict(ok_st, urls=[PIZZA_URL, ""]), W1, 2, {2: T - 0.2},
                          now=T)[2]  # the first time it was seen is kept for the next look
    res.add(all(got[name] == want for name, _, _, _, want in cases) and kept == {2: T - 0.2}
            and kept_front == {"front": T - 0.5} and FRONT_GRACE == 2.0
            and blank_grace(0.0) == GUARD_S and g_slow == 1.7 and blank_grace(9) == 3.0,
            "privacy rules for the private window's tabs and windows",
            ", ".join(f"{n}: {got[n] or 'ok'}" for n, _, _, _, _ in cases)
            + f"; grace {GUARD_S}-{g_slow}-{blank_grace(9)} s")

    # the agent's output lines
    lines = [("    -> Pressed cmd+t in Safari.", "youtube", True),
             ("    -> Pressed shift+cmd+n in Safari.", "wiki", True),
             ("    -> Pressed command+L in Safari.", "fullscreen", True),
             ("    -> Pressed cmd+w in Safari.", "wiki", False),
             ("    -> Pressed cmd+c in Safari.", "pause", False),
             ("    -> Pressed k in Safari.", "pause", False),
             ("    -> Pressed f in Safari.", "fullscreen", False),
             ("    -> Pressed cmd+t in TextEdit.", "notes", False),
             ("    -> Typed 'apollo' into Safari.", "youtube", True),
             ("    -> Typed 'x' into TextEdit.", "notes", False),
             ("    -> Chose File > New Tab (cmd+t).", "wiki", True),
             ("    -> Chose Format > Font > Bold (cmd+b).", "notes", False),
             ("    -> Chose History > Show Start Page.", "youtube", True),
             ("    -> Chose Edit > Paste and Match Style (alt+shift+cmd+v).", "notes", False),
             ("    -> Chose View > Zoom In (cmd+=).", "wiki", False),
             ("    -> Clicked at (420, 88).", "youtube", False),
             (f"    -> Opened {FAKE_WIKI_URL} in Safari.", "wiki", False),
             ("heard> Pressed cmd+t in Safari.", "youtube", False)]
    hits = [(s, sid, bool(line_privacy(s, sid))) for s, sid, _ in lines]
    res.add(all(h == want for (_, _, h), (_, _, want) in zip(hits, lines)),
            "privacy rules for the agent's actions (keys, typing, menus in Safari)",
            "; ".join(f"{s.strip()[3:][:26]}: {'stop' if h else 'ok'}" for s, _, h in hits))
    # typing in Safari: only into the page, from where the keyboard focus was
    t_line = "    -> Typed 'apollo' into Safari."
    typed = [bool(line_privacy(t_line, "youtube", False, x)) for x in (True, False, None)]
    wheres = [typed_where("page", "page", "-> Typed 'a' into Safari."),
              typed_where("page", None, "-> Typed 'a\\n' into Safari."),
              typed_where("page", "address", "-> Typed 'a' into Safari."),
              typed_where("address", "page", "-> Typed 'a\\n' into Safari."),
              typed_where(None, "page", "-> Typed 'a' into Safari."),
              typed_where(None, "page", "-> Typed 'a\\n' into Safari."),
              typed_where(None, None, "-> Typed 'a' into Safari."),
              typed_where("other", "page", "-> Typed 'a' into Safari.")]
    focus_now, f_hits = ["page"], []

    class _FStop:
        def trigger(self, why, kind):
            f_hits.append(kind)
    fh = privacy_line_hook(_FStop(), argparse.Namespace(current="youtube"), None,
                           lambda: focus_now[0])
    fh(0.0, "  [300 ms] type_text (0.94)")
    fh(0.1, "    -> Typed 'NASA Apollo 11 landing\\n' into Safari.")
    focus_now[0] = "address"
    fh(0.2, "  [0 ms] type_text, chosen with the step before")
    focus_now[0] = "page"  # Return took the focus to the page: the first reading counts
    fh(0.3, "    -> Typed 'apollo 11\\n' into Safari.")
    fh(0.4, "    -> Typed 'x' into TextEdit.")
    no_reader = []
    privacy_line_hook(type("S", (), {"trigger": lambda self, w, k: no_reader.append(k)})(),
                      argparse.Namespace(current="youtube"))(0.5, t_line)
    res.add(typed == [False, True, True] and
            wheres == [True, True, False, False, True, False, False, False] and
            f_hits == ["tab"] and no_reader == ["tab"],
            "typing in Safari: into the page goes on; the address field, or a place not read, "
            "stops the recording (the focus read before it typed counts)",
            f"line {typed}, where {wheres}, hook {f_hits}, no reader {no_reader}")
    res.add(key_combos("Pressed Command+Shift+N and (cmd+t), fn+f, x+y, cmd+") ==
            ["shift+cmd+n", "cmd+t", "fn+f"], "key names are read as the agent writes them",
            ", ".join(key_combos("Pressed Command+Shift+N and (cmd+t), fn+f, x+y, cmd+")))
    # Google's results are never scrolled: their foot shows your approximate location
    sc = "    -> Scrolled down 8 lines at (720, 450)."
    # take 5 never means to open Google: a scroll is a stop only while Google was current
    scrolls = [(sc, "youtube", None), (sc, "wiki", None), (sc, "notes", None),
               ("    -> Pressed space in Safari.", "pause", None),
               ("    -> Pressed down in TextEdit.", "notes", None)]
    kinds = [(line_privacy(s, sid) or (None, None))[1] for s, sid, _ in scrolls]
    # any scene, while the guard's last reading had Google as the current tab
    g_scrolls = [(sc, "wiki", True, "page"), (sc, "notes", True, "page"),
                 ("    -> Pressed space in Safari.", "youtube", True, "page"),
                 ("    -> Pressed shift+space in Safari.", "wiki", True, None),
                 ("    -> Pressed pagedown in Safari.", "wiki", True, "page"),
                 ("    -> Pressed down down return in Safari.", "wiki", True, "page"),
                 ("    -> Pressed cmd+down in Safari.", "wiki", True, "page"),
                 ("    -> Pressed fn+right in Safari.", "wiki", True, "page"),
                 ("    -> Pressed end in Safari.", "wiki", True, "page"),
                 ("    -> Pressed up in Safari.", "wiki", True, None),
                 ("    -> Pressed cmd+c in Safari.", "wiki", True, None),
                 ("    -> Pressed down in TextEdit.", "notes", True, None),
                 (sc, "notes", False, None), (sc, None, False, None)]
    g_kinds = [(line_privacy(s, sid, g) or (None, None))[1] for s, sid, g, _ in g_scrolls]
    g_kinds = [(line_privacy(s, sid, g) or (None, None))[1] for s, sid, g, _ in g_scrolls]
    st_g = {"front": 1, "windows": 2, "tabs": 2, "current": 2,
            "urls": [PIZZA_URL, "https://www.google.de/search?q=x"]}
    g_reads = [google_current(st_g), google_current(dict(st_g, current=1)),
               google_current(dict(st_g, urls=[PIZZA_URL, "https://consent.google.com/m"])),
               google_current(dict(st_g, urls=[PIZZA_URL, "https://notgoogle.example/"])),
               google_current(dict(st_g, current=3)), google_current({"running": False})]
    g_hosts = [is_google(u) for u in (
        "https://www.google.com/search?q=x", "https://google.co.uk/",
        "https://www.google.com.au/", "https://accounts.google.com/x",
        "https://google.example.com/", "https://googleusercontent.com/", "https://www.google/",
        "https://example.com/?u=www.google.com", "", None)]
    hook_hits: list = []

    class _Stop:
        def trigger(self, why, kind):
            hook_hits.append(kind)
    seen_now = [True]
    hook = privacy_line_hook(_Stop(), argparse.Namespace(current="notes"), lambda: seen_now[0])
    hook(0.0, sc)
    seen_now[0] = False
    hook(0.1, sc)
    privacy_line_hook(_Stop(), argparse.Namespace(current="pause"))(0.2, sc)  # no reader
    res.add(kinds == [want for _, _, want in scrolls] and
            g_kinds == [want for _, _, _, want in g_scrolls] and
            g_reads == [True, False, True, False, False, False] and hook_hits == ["page"] and
            g_hosts == [True] * 4 + [False] * 6 and
            privacy_words("page") != privacy_words("tab"),
            "Google's results are never scrolled (any scene while the guard last saw Google as "
            "the current tab): a scroll or a key that scrolls stops the recording", ", ".join(f"{sid} {s.strip()[3:20]}: {k or 'ok'}"
                                             for (s, sid, _), k in zip(scrolls, kinds))
            + "; with Google current: " + ", ".join(
                f"{sid} {s.strip()[3:20]}: {k or 'ok'}" for (s, sid, g, _), k in
                zip(g_scrolls, g_kinds) if g) + f"; readings {g_reads}; hook {hook_hits}")

    # windows of other apps: names only, and only those that would show
    frame = (0.0, 25.0, 1440.0, 800.0)
    own = {100, 200}

    def win(pid, name, x, y, w, h, layer=0, alpha=1.0):
        return {"kCGWindowOwnerPID": pid, "kCGWindowOwnerName": name, "kCGWindowLayer": layer,
                "kCGWindowAlpha": alpha,
                "kCGWindowBounds": {"X": x, "Y": y, "Width": w, "Height": h}}
    wins = [win(300, "Control Center", 1300, 0, 40, 24, layer=25),     # in the menu bar
            win(400, "Picture in Picture", 1000, 500, 400, 225, layer=20),
            win(500, "Overlay", 0, 0, 1440, 900, layer=1000),              # the gold pointer
            win(600, "Tiny", 10, 30, 8, 8, layer=3),
            win(700, "Clear", 10, 30, 300, 300, layer=3, alpha=0.0),
            win(100, "Safari", 0, 25, 1440, 800),                         # covers the frame
            win(800, "Notes", 100, 100, 500, 500),                        # behind Safari
            win(900, "Desktop", 0, 0, 1440, 900, layer=-2147483624)]
    names = visible_strangers(wins, lambda pid, name: pid in own or pid == 500, frame)
    res.add(names == ["Picture in Picture"], "windows of other apps over the recording",
            ", ".join(names) or "none")

    # the agent's processes (its overlay) are allowed: by its process tree
    tree = {11: 10, 12: 11, 13: 1, 10: 1}
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
    try:
        real = descends_from(p.pid, os.getpid())
    finally:
        p.kill()
        p.wait()
    res.add(descends_from(12, 10, tree.get) and not descends_from(13, 10, tree.get) and real
            and not descends_from(os.getpid(), p.pid), "the agent's own windows are allowed by "
            "its process tree", "grandchild yes, stranger no, a real child yes")

    # held back: a window during the video; not before it; allowed by name
    rec = {"first": 1000.0, "last": 1060.0}
    sc = [{"id": "youtube", "clip_start": 1005.0, "clip_end": 1008.0, "speech_end": 1007.5,
           "done": 1010.0}]
    run = {"recording": rec, "scenes": sc, "agent": {},
           "windows_seen": {"Messages": [1009.0, 1011.0], "Early": [1000.5, 1001.0]}}
    held, allowed = windows_in_video(run, 1.2, 1.5)
    held2, allowed2 = windows_in_video(run, 1.2, 1.5, ["Messages"])
    stopped = dict(run, windows_seen={}, privacy_stop={"why": "x", "kind": "tab", "at": 1009.0,
                                                       "recording_stopped": 1009.3})
    hs = held_lines(video_held(stopped, 1.2, 1.5), stopped, "/tmp/w", "screen.mkv")
    res.add([w["app"] for w in held] == ["Messages"] and not held2 and len(allowed2) == 1 and
            video_held(run, 1.2, 1.5)[0] == "windows" and
            video_held(run, 1.2, 1.5, ["Messages"]) is None and
            video_held(stopped, 1.2, 1.5, ["Messages"])[0] == "privacy" and
            any("0.3 s after" in x for x in hs) and any("Start Page" in x for x in hs),
            "no video with another app's window in it, or after a privacy stop",
            f"held {[w['app'] for w in held]} at {held[0]['from'] if held else '-'} s; "
            f"'{hs[1] if len(hs) > 1 else ''}'")

    # what is said then (quietly here), and the plan's text: printed only, nothing is run
    import contextlib
    import io
    hw = held_lines(video_held(run, 1.2, 1.5), run, "/tmp/w", "screen.mkv")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        tell_held(video_held(run, 1.2, 1.5), run, "/tmp/w",
                  os.path.join(root, "no-such-recording.mkv"), ask=False)
        for skip in (False, True):
            print_plan(argparse.Namespace(speakers=False, work=None, out=None, countdown=5,
                                          recorder="ffmpeg", no_google_check=skip,
                                          scene_timeout=45.0, hold=1.8, alt=[]),
                       root, root, [("ok", "a check", "fine")])
    said = buf.getvalue()
    res.add(any('--allow-window "Messages"' in x and "--remake /tmp/w" in x for x in hw) and
            any("Messages: 5.2-7.2 s into the video (9.0 s into screen.mkv)" in x for x in hw)
            and "VIDEO HELD BACK" in said and
            "Move screen" not in said and all(x in said for x in BEFORE_YOU_RECORD) and
            said.count("youtube.com and wikipedia.org opened once there") == 2 and
            "Google checked" not in said and "--alt" not in said and
            all(said.count(f"“{x}”") == 2 for x in SAID.values()) and
            all(said.count(f"you should see: {SEES[sid]}") == 2 for sid in SAID) and
            not any(x in said for x in ("apple.com", "goapple", "Maps", "Trip notes", "Pizza",
                                        "Calculator")) and
            PLAN_NAME in said and PLACEHOLDER in said and "closes the private window" in said,
            "what it says when a video is held back, and the plan's text (take 5)",
            f"{len(hw)} lines; the plan: {said.count(chr(10))} lines, "
            f"{len(BEFORE_YOU_RECORD)} things to do before recording")

    # the menus: titles in any language, or the keys
    # the menus: titles in any language, or the keys
    S, C = safari_strings(), calculator_strings()
    fav = lambda t: {"title": t, "char": "b", "mods": 1, "mark": ""}  # noqa: E731
    side = lambda t: {"title": t, "char": "l", "mods": 1, "mark": ""}  # noqa: E731
    cases = [([fav("Show Favorites Bar"), side("Show Sidebar")], ("hidden", "hidden")),
             ([fav("Hide Favorites Bar"), side("Show Sidebar")], ("shown", "hidden")),
             ([fav("Show Favorites Bar"), side("Hide Sidebar")], ("hidden", "shown")),
             ([fav("???"), side("")], (None, None))]
    de = "Favoritenleiste ausblenden" in S.get("Hide Favorites Bar", set())
    if de:
        cases.append(([fav("Favoritenleiste ausblenden"), side("Seitenleiste ausblenden")],
                      ("shown", "shown")))
    got = [tuple(safari_bars(items, S).values()) for items, _ in cases]
    res.add(got == [want for _, want in cases], "Safari's Favorites bar and sidebar, from its "
            "View menu's titles" + (" (also in German)" if de else ""),
            ", ".join("/".join(str(x) for x in g) for g in got))
    item = lambda t, c, mark="": {"title": t, "char": c, "mods": 0, "mark": mark}  # noqa: E731
    ccases = [([item("Basic", "1", "✓"), item("Scientific", "2"), item("Show History", "")],
               {"mode": "basic", "history": "hidden"}),
              ([item("Basic", "1"), item("Scientific", "2", "✓"), item("Hide History", "")],
               {"mode": "scientific", "history": "shown"}),
              ([item("x", "1", "✓"), item("y", "2")], {"mode": "basic", "history": None}),
              ([item("Math Notes", "", "✓")], {"mode": "math notes", "history": None}),
              ([item("Show Paper Tape", "")], {"mode": None, "history": "hidden"})]
    if "Verlauf ausblenden" in C.get("Hide History", set()):
        ccases.append(([item("Mathematische Notizen", "", "✓"), item("Verlauf ausblenden", "")],
                       {"mode": "math notes", "history": "shown"}))
    got = [calculator_state(items, C) for items, _ in ccases]
    res.add(got == [want for _, want in ccases], "Calculator's mode and History, from its "
            "View menu", ", ".join(f"{g['mode']}/{g['history']}" for g in got))

    # the close-up's box
    box = gif_box(0, 25, 1440, 800)
    px = crop_px({"screen": [1440, 900], "box": box}, 2880, 1800)
    res.add(box == [480.0, 25.0, 960.0, 100.0] and px == (1920, 200, 960, 50) and
            crop_px(None, 2880, 1800) is None and
            crop_px({"screen": [1440, 900], "box": [0, 0, 10, 10]}, 1440, 900) is None,
            "the GIF's close-up box: the top of the window, its right two thirds",
            f"{box} pt -> {px} px on a 2880 x 1800 recording")

    # the privacy stop: the recording is told to stop first, then the rest, once
    order: list[str] = []

    class FakeRec:
        t_stop = None

        def request_stop(self):
            if self.t_stop is None:
                self.t_stop = time.time()
                order.append("recorder")

        def stop(self):
            self.request_stop()
    stop = PrivacyStop()
    stop.recorder = FakeRec()
    stop.wakers += [lambda: order.append("voice"), lambda: order.append("agent")]
    stop.trigger("first reason", "tab")
    stop.trigger("second reason", "window")
    stop.finish(5)
    late = PrivacyStop()
    late.close()  # after the recording has ended
    late.trigger("too late", "tab")
    res.add(order == ["recorder", "voice", "agent"] and stop.reason == "first reason" and
            stop.event.is_set() and late.reason is None and not late.event.is_set(),
            "a privacy stop: the recording first, then the voice and the agent, once; none "
            "after the recording has ended", " > ".join(order))


def selftest_privacy_run(root: str, clips: dict, res: Results) -> None:
    """A run in which the agent presses Command-T in Safari: the recording must stop at once,
    before the voice and the agent are stopped, the scenes must stop, and no video be made."""
    work = new_folder(os.path.join(root, "privacy-run"))
    fake = dict(FAKE, youtube=(380, [("key cmd+t", 0, 120, "Pressed cmd+t in Safari."),
                                     ("type 'apollo'", 600, 200, "Typed 'apollo' into Safari.")]))
    stopper = PrivacyStop()
    run = selftest_run(work, clips, ids=["youtube", "pause", "stop"], fake=fake,
                       stopper=stopper)
    wd, ps = run.get("wind_down") or {}, run.get("privacy_stop") or {}
    told, closed, at = wd.get("recorder_told"), wd.get("voice_closed"), ps.get("at")
    exit_t, last = wd.get("agent_exit"), ps.get("recording_stopped")
    statuses = [s["status"] for s in run["scenes"]]
    res.add(bool(ps) and "cmd+t" in ps.get("why", "") and ps.get("kind") == "tab",
            "the agent's Command-T in Safari stops the run", ps.get("why", "no stop")[:60])
    res.add(bool(told and closed and at) and at <= told <= closed and
            (exit_t is None or told <= exit_t) and told - at < 0.05 and
            last is not None and last - at < 1.0,
            "the recording stops first: before the voice ends and the agent stops",
            (f"told {1000 * (told - at):.0f} ms after the stop, voice closed "
             f"{1000 * (closed - at):.0f} ms, agent out {1000 * ((exit_t or at) - at):.0f} ms, "
             f"last frame {1000 * (last - at):.0f} ms") if told and closed and at and last
            else str(wd))
    res.add(statuses == ["stopped"] and run["aborted"] and "privacy" in run["aborted"],
            "no scene runs after a privacy stop", ", ".join(statuses))
    held = video_held(run, 1.2, 1.5)
    res.add(bool(held) and held[0] == "privacy", "no video is made of it",
            held_lines(held, run, work, "screen.mkv")[0][:70] if held else "a video would be "
            "made")


def selftest_recorder_lavfi(root: str, res: Results) -> None:
    """The recorder with ffmpeg's own test source (lavfi testsrc2): starts, keeps time, stops."""
    children = Children()
    path = os.path.join(root, "lavfi.mkv")
    t0 = time.time()
    rec = start_recorder(children, path, ["-f", "lavfi", "-use_wallclock_as_timestamps", "1",
                                          "-t", "60", "-i", "testsrc2=size=640x400:rate=30,realtime"])
    time.sleep(3.0)
    t1 = time.time()
    rec.stop()
    info = rec.info()
    children.stop_all()
    span = info["last"] - info["first"]
    res.add(abs(info["first"] - t0) < 1.5 and abs(info["last"] - t1) < 0.8 and  # (it looks for a key every half second)
            abs(info["frames"] / max(span, 0.01) - FPS) < 2,
            "recorder with lavfi testsrc2: wall-clock frames, stops on 'q'",
            f"{info['frames']} frames in {span:.2f} s, first {info['first'] - t0:+.2f} s after "
            f"start, last {info['last'] - t1:+.2f} s from stop")


def rtf_read(rtf: str) -> dict:
    """A small RTF reader for the selftest, enough for the sample document: groups, control
    words and symbols, the font table. {"paras": [{"text", "sizes" (pt, one per character),
    "fonts" (names), "fmt" (li, ri, sa, align at its end), "size" (pt at its end), "par" (it
    ends with \\par)}], "page": {paperw, margl, margr}}."""
    tok = re.compile(r"\\([a-z]+)(-?\d+)? ?|\\([^a-z])|([{}])|([^\\{}]+)", re.S)
    names: dict = {}
    page: dict = {}
    fmt: dict = {}
    st = {"f": 0, "fs": 24, "dest": None}
    stack: list = []
    paras: list = []
    cur: dict = {"text": "", "sizes": [], "fonts": []}
    for m in tok.finditer(rtf):
        word, num, sym, brace, text = m.groups()
        if brace == "{":
            stack.append(dict(st))
            continue
        if brace == "}":
            st = stack.pop() if stack else st
            continue
        if word:
            n = int(num) if num is not None else None
            if word == "fonttbl":
                st["dest"] = "fonttbl"
            elif word in ("f", "fs"):
                st[word] = n
            elif word in ("paperw", "margl", "margr"):
                page[word] = n
            elif word == "pard":
                fmt = {}
            elif word in ("li", "ri", "sa"):
                fmt[word] = n
            elif word in ("ql", "qc", "qr", "qj"):
                fmt["align"] = word
            elif word == "par":
                paras.append(dict(cur, fmt=dict(fmt), size=st["fs"] / 2, par=True))
                cur = {"text": "", "sizes": [], "fonts": []}
            continue
        text = text if text is not None else (sym if sym in "\\{}" else "")
        text = text.replace("\r", "").replace("\n", "")
        if st["dest"] == "fonttbl":
            if text.strip(" ;"):
                names[st["f"]] = text.strip(" ;")
            continue
        for ch in text:
            cur["text"] += ch
            cur["sizes"].append(st["fs"] / 2)
            cur["fonts"].append(st["f"])
    if cur["text"]:
        paras.append(dict(cur, fmt=dict(fmt), size=cur["sizes"][-1], par=False))
    for p in paras:
        p["fonts"] = [names.get(f, f"f{f}") for f in p["fonts"]]
    return {"paras": paras, "page": page}


class _FakeItem:
    """A pasteboard item for the selftest (NSPasteboardItem's methods); counts data reads."""

    def __init__(self, data: dict | None = None):
        self.data, self.reads = dict(data or {}), 0

    def types(self):
        return list(self.data)

    def dataForType_(self, t):
        self.reads += 1
        return self.data.get(t)

    def setData_forType_(self, d, t):
        self.data[t] = d
        return True


class _FakePasteboard:
    """NSPasteboard's methods that ClipboardKeeper uses, in memory: the real clipboard is
    never touched by the selftest. fail_writes: writeObjects_ answers NO (False) that many
    times, as macOS does when it refuses a write; raise_writes: it raises that many times
    first. A write with an item that has no data is refused, as macOS refuses it. writes:
    the writes tried."""

    def __init__(self, items: list, fail_writes: int = 0, raise_writes: int = 0):
        self.items = [_FakeItem(x) for x in items]
        self.fail_writes, self.raise_writes, self.writes = fail_writes, raise_writes, 0

    def types(self):
        return list(dict.fromkeys(t for it in self.items for t in it.types()))

    def pasteboardItems(self):
        return list(self.items)

    def clearContents(self):
        self.items = []
        return 1

    def setString_forType_(self, s, t):
        self.items = [_FakeItem({t: s.encode("utf-8")})]
        return True

    def writeObjects_(self, objs):
        self.writes += 1
        if self.raise_writes:
            self.raise_writes -= 1
            raise RuntimeError("the pasteboard server is busy")
        if self.fail_writes:
            self.fail_writes -= 1
            return False
        if any(not it.types() for it in objs):
            return False
        self.items = list(objs)
        return True

    def contents(self) -> list:
        return [dict(it.data) for it in self.items]


class _StubMac(RealMac):
    """RealMac for the selftest: every reading answered from made-up values, every AppleScript
    only written down (osa_calls), never run. RealMac.__init__ (which needs --record --yes)
    is not used, and nothing here calls require_live: check() and close_probe_tabs() only.
    tabs: {index: (url, name)} for tab(); fail: {method: exception} that method raises."""

    def __init__(self, st=None, tabs=None, google="results", ocr=None, front=TEXTEDIT,
                 doc=None, calc=True, plan=1, centred=True, fail=None, clip=None,
                 fullscreen=True):
        self.window, self.safari_windows = 7, 1
        self.clip, self.fullscreen = clip, fullscreen
        self.st, self.tabs = st, dict(tabs or {})
        self.google, self.ocr, self.front_app, self.doc = google, ocr, front, doc
        self.calc, self.plan, self.centred = calc, plan, centred
        self.fail = dict(fail or {})
        self.osa_calls: list[str] = []
        self._google_now = False

    def _read(self, name: str, value):
        if name in self.fail:
            raise self.fail[name]
        return value

    def osa(self, script: str, timeout: float = 120.0) -> str:
        self.osa_calls.append(script)
        m = re.search(r"close tab (\d+) of window", script)
        if m:
            self.tabs.pop(int(m.group(1)), None)
        return ""

    def safari_state(self, timeout: float = 120.0) -> dict:
        return self._read("safari_state", json.loads(json.dumps(self.st)))

    def tab(self, index) -> tuple[str, str]:
        if int(index) not in self.tabs:  # AppleScript fails for a tab that is not there
            raise SetupError("AppleScript failed: no such tab")
        return self._read("tab", self.tabs[int(index)])

    def google_tab(self, index) -> str:
        return self._read("google_tab", self.google)

    def read_address(self) -> dict:
        return self._read("read_address", self.ocr)

    def front(self) -> str:
        return self._read("front", self.front_app)

    def textedit_doc(self):
        return self._read("textedit_doc", self.doc)

    def calculator_shows(self, value: str):
        return self._read("calculator_shows", self.calc)

    def plan_windows(self) -> int:
        return self._read("plan_windows", self.plan)

    def textedit_centred(self):
        return self._read("textedit_centred", self.centred)

    def clipboard_text(self):
        return self._read("clipboard_text", self.clip)

    def window_fullscreen(self):
        return self._read("window_fullscreen", self.fullscreen)


def selftest_take5(root: str, res: Results) -> None:
    """Take 5's own parts, with made-up input: the scenes, the sample document (its RTF read
    back by a small reader and by AppKit's, which TextEdit uses, and laid out), the pages it
    tells apart (a YouTube video, Wikipedia, Google), the checks after each scene (pass and
    fail), the trouble words, and the clipboard kept and put back (a fake pasteboard).
    RealMac's check after a scene and the probes' tab closing run on a stand-in (_StubMac)
    whose AppleScript is only written down. Nothing here touches the real Mac."""
    import contextlib
    import inspect
    import io
    import types as pytypes

    # -- the scenes: as the final script has them
    script = [
        ("youtube", "Open YouTube and find NASA's Apollo 11 landing.", "Finds the video"),
        ("click", "Click on the first video.", "Clicks the first video"),
        ("pause", "Pause it and copy the title.", "Two commands in one sentence"),
        ("wiki", "Open Apollo 11 on Wikipedia.", "Straight to the article"),
        ("notes", "Copy the mission dates into TextEdit.", "Web page to TextEdit"),
        ("fullscreen", "Go back to YouTube, press play and make the video full screen.",
         "Back to the video, full screen"),
        ("stop", "Stop listening.", "Hands off"),
    ]
    ids = [sid for sid, _, _ in script]
    base = plan_scenes()
    refused = []
    for bad in (["youtube"], ["nope"]):
        try:
            plan_scenes(bad)
            refused.append(False)
        except ValueError:
            refused.append(True)
    res.add(SCENES == script and set(HOLD_EXTRA) <= set(ids) and ALT_LINES == {} and
            SAFARI_SCENES == ("youtube", "click", "pause", "wiki", "notes", "fullscreen") and
            GOOGLE_SCENES == () and MAX_TABS == 6 and CHECK_ABORTS == () and
            is_start(START_URL) and START_NAME == "Moon" and
            [h for h, _ in PROBE_URLS] == ["youtube.com", "wikipedia.org"] and
            all(urllib.parse.urlsplit(u).hostname.endswith(h) for h, u in PROBE_URLS) and
            set(SEES) == set(ids) == set(FAKE) and
            [s["id"] for s in base] == ids and all(s["clip"] == s["id"] for s in base) and
            [(s["said"], s["caption"]) for s in base] == [(x, c) for _, x, c in script] and
            all(refused),
            "take 5: the seven scenes, their lines, captions and holds, as the final script has "
            "them; no fallback lines (--alt refused)", " > ".join(ids))

    # -- the sample document, written as make_plan writes it and read back
    folder = new_folder(os.path.join(root, "notes-doc"))
    width = 1440.0
    stub = pytypes.SimpleNamespace(work=folder, bounds=lambda: (0, 25, int(width), 900))
    path = RealMac.make_plan(stub)
    raw = open(path, "rb").read()
    mine = rtf_read(raw.decode("ascii"))
    paras = mine["paras"]
    res.add(os.path.basename(path) == PLAN_NAME + ".rtf" and raw.startswith(b"{\\rtf1") and
            raw.decode("ascii") == plan_rtf(width) and
            [p["text"] for p in paras] == list(PLAN_PARAS) and
            all(all(z == PLAN_SIZES[i] for z in p["sizes"]) for i, p in enumerate(paras)) and
            all(f == PLAN_FONT for p in paras for f in p["fonts"]) and
            all(p["fmt"] == {"li": PLAN_INDENT, "ri": PLAN_INDENT, "sa": PLAN_SPACE_AFTER,
                             "align": "ql"} for p in paras) and
            [p["par"] for p in paras] == [True, False] and
            mine["page"] == {"paperw": int(width * 20), "margl": 0, "margr": 0},
            f"{PLAN_NAME}.rtf, read back: the title, then 'Mission dates: ', 36/24 pt, 0.5 in "
            "indents, space after, nothing after the last paragraph",
            " | ".join(f"{p['text']!r} {p['size']:g} pt" for p in paras))
    try:
        import AppKit
        import Foundation

        def appkit(data: bytes):
            ns = Foundation.NSData.dataWithBytes_length_(data, len(data))
            return AppKit.NSAttributedString.alloc().initWithRTF_documentAttributes_(ns, None)[0]

        def attr(s, name, i):
            return s.attribute_atIndex_effectiveRange_(name, i, None)[0]

        def lay(s, w):
            """The line count with s laid out in a w-wide container."""
            ts = AppKit.NSTextStorage.alloc().initWithAttributedString_(s)
            lm = AppKit.NSLayoutManager.alloc().init()
            tc = AppKit.NSTextContainer.alloc().initWithContainerSize_((w, 1e7))
            lm.addTextContainer_(tc)
            ts.addLayoutManager_(lm)
            lm.ensureLayoutForTextContainer_(tc)
            n, i, lines = lm.numberOfGlyphs(), 0, 0
            while i < n:
                _, rng = lm.lineFragmentRectForGlyphAtIndex_effectiveRange_(i, None)
                lines += 1
                i = rng.location + rng.length
            return lines

        s = appkit(raw)
        text = str(s.string())
        bad = []
        for i in range(len(text)):
            f = attr(s, AppKit.NSFontAttributeName, i)
            ps = attr(s, AppKit.NSParagraphStyleAttributeName, i)
            k = text[:i].count("\n")
            want = PLAN_FONT + "-Bold" if k == 0 else PLAN_FONT
            if str(f.fontName()) != want or float(f.pointSize()) != PLAN_SIZES[k] or \
                    int(ps.alignment()) != int(AppKit.NSTextAlignmentLeft) or \
                    float(ps.headIndent()) != 36 or float(ps.firstLineHeadIndent()) != 36 or \
                    abs(float(ps.tailIndent()) - (width - 36)) > 0.5 or \
                    float(ps.paragraphSpacing()) != 6:
                bad.append(i)
        lines = lay(s, width)
        ok = (text == "\n".join(PLAN_PARAS) and not bad and CARET_AT == len(text) and
              text.endswith(PLAN_PARAS[1]) and lines == 2)
        detail = (f"{len(text)} characters, {len(bad)} unlike the script; {lines} lines in a "
                  f"{width:.0f} pt window; caret at {CARET_AT}, the end")
    except Exception as e:  # noqa: BLE001 - a FAIL with the reason
        ok, detail = False, f"AppKit could not read it ({type(e).__name__}: {e})"
    res.add(ok, f"{PLAN_NAME}.rtf as TextEdit reads it (AppKit): the text, a bold 36 pt "
            "Helvetica title, 24 pt after it, left-aligned, the right indent 0.5 in from the "
            "window's edge, no line wraps, the caret after 'Mission dates: '", detail)

    # -- the pages told apart: a YouTube video, Wikipedia, Google; the video's title
    W = "https://www.youtube.com/watch?v=abc123"
    T = "NASA's Apollo 11 Moon Landing"
    pages = [is_watch(u) for u in (
        W, "https://m.youtube.com/watch?v=x&t=3", "https://www.youtube.com/watch",
        YOUTUBE_SEARCH, "https://www.youtube.com/shorts/abc",
        "https://youtube.com.example.com/watch?v=x", "", None)]
    tubes = [is_youtube(u) for u in (
        W, YOUTUBE_SEARCH, "https://consent.youtube.com/m", "https://notyoutube.com/",
        "https://example.com/?u=youtube.com", None)]
    wikis = [is_wiki(u) for u in (
        WIKI_URL, "https://en.wikipedia.org/wiki/Moon?banner=none",
        "https://de.wikipedia.org/wiki/Apollo_11",
        "https://en.m.wikipedia.org/wiki/Apollo_11", "https://wikipedia.org.example.com/",
        "https://www.google.com/search?q=wikipedia", None, START_URL)]
    titles = [video_title(x) for x in (T + " - YouTube", "(3) " + T + " – YouTube", T,
                                       None, "YouTube")]
    sames = [same_title(c, T) for c in (T, "  nasa's apollo 11\n moon  landing ", T[1:],
                                        "Apollo", "", T + " - YouTube")] + \
        [same_title(T, "")]
    googles = [opened_google(x) for x in (
        ["    -> Opened https://www.google.com/search?q=apollo+11 in Safari."],
        [(1.0, "    -> Opened https://www.google.de/ in Safari.")],
        [f"    -> Opened {WIKI_URL} in Safari."], ["heard> Look it up on Google"],
        ["  [300 ms] open_url https://www.google.com/ (0.94)"], [], None)]
    res.add(pages == [True, True] + [False] * 6 and tubes == [True] * 3 + [False] * 3 and
            wikis == [True] * 4 + [False] * 4 and
            titles == [T, T, T, "", "YouTube"] and
            sames == [True, True, True, False, False, False, False] and
            googles == [True, True] + [False] * 5,
            "the pages told apart (a video, YouTube, Wikipedia, Google opened by the agent) "
            "and the copied title compared with the video's (case, spacing, a letter short)",
            f"video {pages.count(True)}/{len(pages)}, YouTube {tubes.count(True)}/{len(tubes)}"
            f", Wikipedia {wikis.count(True)}/{len(wikis)}, same title {sames}")

    # -- the checks after each scene, on made-up readings: pass and fail
    def para(text, font=PLAN_FONT, size=24.0):
        return {"text": text, "fonts": [font] * len(text), "sizes": [size] * len(text)}

    st1 = {"front": 7, "windows": 1, "tabs": 1, "current": 1, "urls": [START_URL]}
    st_w = {"front": 7, "windows": 1, "tabs": 2, "current": 2, "urls": [START_URL, W]}
    st_s = dict(st_w, urls=[START_URL, YOUTUBE_SEARCH])
    st_k = {"front": 7, "windows": 1, "tabs": 3, "current": 3,
            "urls": [START_URL, W, WIKI_URL]}
    st_b = dict(st_k, current=2)  # back on the video
    title_p = para(PLAN_PARAS[0], PLAN_FONT + "-Bold", 36.0)
    doc_n = [title_p, para(PLAN_PARAS[1] + "July 16–24, 1969")]
    yd = {"safari": st_w, "name": T + " - YouTube"}
    pd_ = dict(yd, clip=T)
    kd = {"safari": st_k, "name": "Apollo 11 - Wikipedia",
          "lines": [(1.0, f"    -> Opened {FAKE_WIKI_URL} in Safari.")]}
    nd = {"front": TEXTEDIT, "doc": doc_n}
    fd = {"safari": st_b, "name": T + " - YouTube", "front": SAFARI, "fullscreen": True}
    g_line = (2.0, "    -> Opened https://www.google.com/search?q=Apollo+11+on+Wikipedia in Safari.")
    other_font = {"text": PLAN_PARAS[1] + "July 16–24, 1969",
                  "fonts": [PLAN_FONT] * 15 + ["Georgia"] * 16,
                  "sizes": [24.0] * 15 + [16.0] * 16}
    cases = [  # name, scene, readings, ok
        ("youtube", "youtube", yd, True),
        ("youtube, the search page", "youtube", dict(
            yd, safari=st_s, name="NASA Apollo 11 landing - YouTube"), True),
        ("youtube, another search", "youtube", dict(yd, safari=dict(st_w, urls=[
            START_URL, "https://www.youtube.com/results?search_query=moon+hoax"]),
            name="moon hoax - YouTube"), False),
        ("youtube, its home page", "youtube", dict(yd, safari=dict(st_w, urls=[
            START_URL, "https://www.youtube.com/"]), name="YouTube"), False),
        ("youtube, another video", "youtube", dict(yd, name="Moon hoax? - YouTube"), False),
        ("youtube, a Short", "youtube", dict(yd, safari=dict(st_w, urls=[
            START_URL, "https://www.youtube.com/shorts/abc"])), False),
        ("youtube, on Google's results", "youtube", dict(yd, safari=dict(st_w, urls=[
            START_URL, "https://www.google.com/search?q=apollo+11"]),
            name="NASA Apollo 11 landing - Google Search"), False),
        ("youtube, Google on something else", "youtube", dict(yd, safari=dict(st_w, urls=[
            START_URL, "https://www.google.com/search?q=x"]), name="x - Google Search"), False),
        ("youtube, unread", "youtube", {"safari": {}}, False),
        ("click", "click", yd, True),
        ("click, the top result", "click", dict(yd, lines=["    -> Clicked at (907, 248)."]), True),
        ("click, under an ad", "click", dict(yd, lines=["    -> Clicked at (907, 544)."]), False),
        ("click, the search page", "click", dict(
            yd, safari=st_s, name="NASA Apollo 11 landing - YouTube"), False),
        ("click, another video", "click", dict(yd, name="Moon hoax? - YouTube"), False),
        ("click, a Short", "click", dict(yd, safari=dict(st_w, urls=[
            START_URL, "https://www.youtube.com/shorts/abc"])), False),
        ("pause", "pause", pd_, True),
        ("pause, by a key", "pause", dict(pd_, lines=["    -> Pressed play pause."]), False),
        ("pause, by a click", "pause", dict(pd_, lines=["    -> Clicked at (48, 720)."]), True),
        ("pause, a letter short", "pause", dict(pd_, clip=T[1:]), True),
        ("pause, the placeholder", "pause", dict(pd_, clip=PLACEHOLDER), False),
        ("pause, nothing copied", "pause", dict(pd_, clip=None), False),
        ("pause, another text", "pause", dict(pd_, clip="1.2M views"), False),
        ("pause, off the video", "pause", dict(pd_, safari=st_s), False),
        ("wiki", "wiki", kd, True),
        ("wiki, search results", "wiki", dict(kd, safari=dict(st_k, urls=[
            START_URL, W, FAKE_WIKI_URL]), name="Search results for Apollo 11"), False),
        ("wiki, googled without its name", "wiki", dict(kd, lines=kd["lines"] + [
            (2.0, "    -> Opened https://www.google.com/search?q=Apollo+11 in Safari.")]), False),
        ("wiki, Google opened", "wiki", dict(kd, lines=kd["lines"] + [g_line]), True),
        ("wiki, a Google tab", "wiki", dict(kd, safari=dict(st_k, tabs=4, urls=st_k["urls"] + [
            "https://www.google.com/search?q=x"])), True),
        ("wiki, left on Google", "wiki", dict(kd, safari=dict(st_k, urls=[
            START_URL, W, "https://www.google.com/search?q=apollo+11"]),
            name="apollo 11 - Google Search", lines=kd["lines"] + [g_line]), False),
        ("wiki, still on YouTube", "wiki", dict(kd, safari=st_w, name=T + " - YouTube"),
         False),
        ("wiki, another article", "wiki", dict(kd, safari=dict(st_k, urls=[
            START_URL, W, "https://en.wikipedia.org/wiki/Moon_landing"]),
            name="Moon landing - Wikipedia"), False),
        ("notes", "notes", nd, True),
        ("notes, the other date order", "notes", dict(nd, doc=[
            title_p, para(PLAN_PARAS[1] + "16–24 July 1969")]), True),
        ("notes, in brackets", "notes", dict(nd, doc=[
            title_p, para(PLAN_PARAS[1] + "(July 16–24, 1969)")]), True),
        ("notes, half a sentence", "notes", dict(nd, doc=[title_p, para(
            PLAN_PARAS[1] + "(July 16–24, 1969) was the American spaceflight that")]), False),
        ("notes, its formatting", "notes", dict(nd, doc=[title_p, other_font]), True),
        ("notes, half a bracket", "notes", dict(nd, doc=[
            title_p, para(PLAN_PARAS[1] + "July 16–24, 1969)")]), False),
        ("notes, no date", "notes", dict(nd, doc=[title_p, para(PLAN_PARAS[1])]), False),
        ("notes, on a line of its own", "notes", dict(nd, doc=[
            title_p, para(PLAN_PARAS[1]), para("July 16–24, 1969")]), False),
        ("notes, pasted twice", "notes", dict(nd, doc=doc_n + [para("July 16–24, 1969")]),
         False),
        ("notes, into the title", "notes", dict(nd, doc=[
            para("July 16–24, 1969" + PLAN_PARAS[0], size=36.0), para(PLAN_PARAS[1])]), False),
        ("notes, Safari in front", "notes", dict(nd, front=SAFARI), False),
        ("notes, no document", "notes", dict(nd, doc=None), False),
        ("fullscreen", "fullscreen", fd, True),
        ("fullscreen, not full screen", "fullscreen", dict(fd, fullscreen=False), False),
        ("fullscreen, the video's own window", "fullscreen", dict(fd, fullscreen=False, safari=dict(
            st_b, front=90, screen=(1470.0, 956.0), wins=[
                (90, -1, (0.0, 0.0, 1470.0, 956.0)), (7, 3, (0.0, 0.0, 1470.0, 900.0))])), True),
        ("fullscreen, the browser window", "fullscreen", dict(fd, lines=[
            "    -> Chose View > Enter Full Screen."]), False),
        ("fullscreen, by a key", "fullscreen", dict(fd, lines=["    -> Pressed play pause."]), False),
        ("fullscreen, unread", "fullscreen", dict(fd, fullscreen=None), False),
        ("fullscreen, on Wikipedia", "fullscreen", dict(
            fd, safari=st_k, name="Apollo 11 - Wikipedia"), False),
        ("fullscreen, TextEdit in front", "fullscreen", dict(fd, front=TEXTEDIT), False),
        ("stop", "stop", {"exited": True}, True),
        ("stop, still running", "stop", {"exited": False}, False),
    ]
    wrong, leaks = [], []
    verdicts = {}
    for name, sid, facts, want_ok in cases:
        v = scene_verdict(sid, facts)
        verdicts[name] = v
        if v.get("ok") is not want_ok or v.get("abort") or (not want_ok and not v.get("why")):
            wrong.append(f"{name}: {v.get('ok')} ({v.get('why')})")
        kept = {k: x for k, x in v.items() if k != "why"}
        if any(not isinstance(x, (bool, int, type(None))) for x in kept.values()) or \
                any(w in json.dumps(v) for w in ("NASA", "1969", "views", "hoax", "q=",
                                                 "Georgia", "Search results")):
            leaks.append(name)
    res.add(not wrong and not leaks and verdicts["wiki"]["article"] is True and
            verdicts["wiki, search results"]["article"] is False and
            verdicts["wiki, Google opened"]["google_opened"] is True and
            verdicts["notes"]["style_matched"] is True and
            verdicts["notes, its formatting"]["style_matched"] is False and
            verdicts["pause"]["copied_chars"] == len(T) and
            scene_verdict("nope", {})["ok"] is None,
            "the checks after each scene, on made-up readings: they pass as planned (scene 1 on "
            "the results too) and fail on another video, a Short, one under an ad, a key instead of "
            "a click, nothing copied, Google's results left open, the date on a "
            "line of its own, no full screen and the rest; yes/no and counts only",
            f"{len(cases) - len(wrong)} of {len(cases)} as expected"
            + (f"; WRONG {wrong}" if wrong else "") + (f"; TEXT IN {leaks}" if leaks else ""))

    # -- TextEdit's answer (textedit_doc) parsed: breaks, decimal commas, empty paragraphs
    def answer(rows, brk="\n"):
        parts = ["doc", str(len(rows))]
        for i, (txt, font, size) in enumerate(rows):
            b = brk if i < len(rows) - 1 else ""
            n = len(txt) + len(b)
            parts.append(txt + b + DOC_US + "|".join([font] * n) + DOC_US + "|".join([size] * n))
        return DOC_RS.join(parts)
    dated = PLAN_PARAS[1] + "July 16–24, 1969"
    end_doc = [(PLAN_PARAS[0], PLAN_FONT + "-Bold", "36"), (dated, PLAN_FONT, "24,0"),
               ("", PLAN_FONT, "24.0"), ("", PLAN_FONT, "24")]
    pd = parse_doc(answer(end_doc))
    pd_r = parse_doc(answer(end_doc, "\r"))
    pd_pipe = parse_doc(answer([("a|b", PLAN_FONT, "24")]))
    one = parse_doc("doc" + DOC_RS + "1" + DOC_RS + "x" + DOC_US + PLAN_FONT + DOC_US + "oops")
    res.add(pd is not None and [p["text"] for p in pd] == [PLAN_PARAS[0], dated] and
            pd == pd_r and pd[1]["sizes"] == [24.0] * len(dated) and
            len(pd[0]["fonts"]) == len(PLAN_PARAS[0]) and
            scene_verdict("notes", {"doc": pd, "front": TEXTEDIT})["ok"] is True and
            scene_verdict("notes", {"doc": pd, "front": TEXTEDIT})["style_matched"] is True and
            pd_pipe == [{"text": "a|b", "fonts": [PLAN_FONT] * 3, "sizes": [24.0] * 3}] and
            one == [{"text": "x", "fonts": [PLAN_FONT], "sizes": [-1.0]}] and
            parse_doc("none") is None and parse_doc("") is None and
            DOC_RS.strip() == DOC_RS and DOC_US.strip() == DOC_US,
            "TextEdit's answer read: line breaks taken off with their fonts, decimal commas, "
            "empty paragraphs at the end left out", f"{len(pd or [])} paragraphs")

    # -- text recognition: the address in the window's top 60%
    def line(txt, x0, y0, x1, y1, sw=1440.0, sh=900.0):
        return pytypes.SimpleNamespace(text=txt, left=x0 / sw, top=y0 / sh, right=x1 / sw,
                                       bottom=y1 / sh, words=[])
    screen, win = (0.0, 0.0, 1440.0, 900.0), (0, 25, 1440, 900)  # top 60%: down to y 550
    whole = "Juliana's Pizza is located at 19 Old Fulton St, Brooklyn, NY 11201 (in DUMBO"
    ocr = [
        ocr_address([line(whole, 200, 300, 1000, 322)], screen, win),
        ocr_address([line("is located at 19 Old Fulton", 200, 300, 600, 322),
                     line("St, Brooklyn, NY 11201", 200, 324, 500, 346)], screen, win),
        ocr_address([line(whole, 200, 560, 1000, 582)], screen, win),
        ocr_address([line("19 OLD FULTON ST., BROOKLYN, NY 11201", 200, 300, 700, 322)],
                    screen, win),
        ocr_address([line(whole, 200, 300, 1000, 322)], screen, (0, 25, 700, 900)),
        ocr_address([line(whole, 400, 300, 2000, 322, 2880, 1800)], (0.0, 0.0, 1440.0, 900.0),
                    win),
    ]
    res.add([(o["hits"], o["one_line"]) for o in ocr] == [
        (1, True), (1, False), (0, False), (1, True), (0, False), (1, True)],
            "the address read by text recognition in the window's top 60% (counts only)",
            ", ".join(f"{o['hits']}/{'one line' if o['one_line'] else '-'}" for o in ocr))
    cent = [is_centred(True, None, None, None), is_centred(None, 700.0, 0.0, 1440.0),
            is_centred(None, 300.0, 0.0, 1440.0), is_centred(None, 400.0, 50.0, 1440.0),
            is_centred(False, 700.0, 0.0, 1440.0), is_centred(None, None, None, None),
            is_centred(False, None, None, None), is_centred(None, 700.0, 0.0, 0.0)]
    res.add(cent == [True, True, False, False, True, None, False, None],
            "the title's centring: its alignment, or its x beyond a quarter of the text area",
            ", ".join(str(x) for x in cent))

    # -- the trouble words
    heard = "heard> " + SAID["wiki"] + "   [380 ms, finished 0.97]"
    tcases = [  # lines, trouble lines, a hold
        ([heard, "  [380 ms] calculate 96/4 (0.94)", "    -> Typed '96/4=' into Calculator.",
          "    (sound: acting)", "  [250 ms] done (command_done 0.97)"], 0, False),
        (["    «Empty Trash» can't be taken back (next: empty the trash). Say 'yes' to go "
          "ahead.", "    -> waiting for yes: empty the trash", "    (sound: waiting)"], 3, True),
        (["  … [300 ms] 'maybe': not a clear yes, no or new command (0.40), still waiting to "
          "empty the trash"], 1, True),
        (["    Not sure what to do; try saying it another way.",
          "    -> stopped: not sure what to do", "    (sound: not understood)"], 3, False),
        (["    -> stopped: what sum?", "    -> stopped: what sum?"], 1, False),
        (["    Too many steps, stopped."], 1, False),
        (["  Stopped; the rest of what you said was not done."], 1, False),
        (["    Cancelled. Not confirmed, so I didn't empty the trash."], 1, False),
        (["  … [300 ms] 'Copy the result': a new command (0.91). Not confirmed, so I dropped "
          "the step that waited: empty the trash"], 1, False),
        (["  … [300 ms] \"Not sure what to do, Cancelled, stopped: no wait\": not finished "
          "(0.31), listening"], 0, False),
        (["heard> Not sure what to do. Cancelled. Stopped; the rest, waiting for yes   "
          "[300 ms, finished 0.97]"], 0, False),
        ([(1.0, "    -> stopped: what sum?"), (2.0, "Listening...")], 1, False),
    ]
    tgot = [scene_trouble(x) for x, _, _ in tcases]
    terr = [i for i, ((x, h), (_, n, hw)) in enumerate(zip(tgot, tcases))
            if len(x) != n or h is not hw]
    need = ("waiting for yes", "(sound: waiting)", "(sound: not understood)", "stopped:",
            "Cancelled", "Not confirmed")

    class StubAgent:  # the Director's view of the agent: its lines, whether it exited
        exited = False

        def __init__(self, lines):
            self.lines = lines

        def between(self, a, b):
            return [(tt, x) for tt, x in self.lines if a <= tt <= b]

    def finish(lines, check=None):
        r = {"id": "wiki", "status": "listening", "clip_start": 0.5, "speech_end": 1.0}
        Director(StubAgent(lines), None, {}, [], 1.0, 20.0, 8.0, check=check)._finish(
            r, 9.0, None)
        return r
    good_lines = [(1.2, heard), (1.6, f"  [380 ms] open_url {WIKI_URL} (0.94)"),
                  (2.0, f"    -> Opened {WIKI_URL} in Safari."),
                  (2.3, "  [250 ms] done (command_done 0.97)"), (2.4, "Listening...")]
    r_ok = finish(good_lines)
    r_hold = finish(good_lines[:3] + [
        (2.1, "    «Quit Calculator» can't be taken back (next: quit). Say 'yes' to go ahead."),
        (2.2, "    -> waiting for yes: quit"), (2.3, "    (sound: waiting)")])
    r_nu = finish([(1.2, heard), (1.6, "    Not sure what to do; try saying it another way."),
                   (1.7, "    -> stopped: not sure what to do"),
                   (1.8, "    (sound: not understood)")])
    st_g = dict(st_w, tabs=3, urls=[START_URL, W, "https://www.google.com/search?q=apollo+11"])
    r_chk = finish(good_lines, check=lambda sid, r: scene_verdict(
        sid, {"safari": st_g, "lines": r["lines"]}))
    r_priv = finish(good_lines, check=lambda sid, r: {
        "ok": False, "abort": True, "privacy": True, "kind": "tab", "why": "a new tab"})
    res.add(not terr and all(k in TROUBLE_WORDS for k in need) and
            r_ok["status"] == "ok" and "trouble" not in r_ok and r_ok["done"] == 2.0 and
            r_hold["status"] == "failed" and r_hold.get("waiting_for_yes") is True and
            r_hold["trouble"] == 3 and r_nu["status"] == "failed" and "Not sure" in r_nu["why"]
            and not r_nu.get("waiting_for_yes") and r_chk["status"] == "failed" and
            not r_chk.get("abort") and r_chk["check"]["google_opened"] is True and
            r_priv["status"] == "failed" and r_priv.get("abort") is True,
            "trouble words: a hold ('waiting for yes', the waiting sound) stops the take; 'not "
            "understood', 'stopped:', 'Cancelled', 'Not confirmed' fail the scene, as a failed "
            "check does; a privacy stop ends the run; what was said is not looked at", f"{len(tcases) - len(terr)} of {len(tcases)} line sets as "
            f"expected; held: {r_hold['status']}, not understood: {r_nu['status']}, the check: "
            f"{r_chk['status']}")

    # -- RealMac.check after a scene, on a stand-in (_StubMac: made-up readings, nothing run)
    def chk(sid, scene=None, **kw):
        m = _StubMac(**kw)
        return m.check(sid, scene or {}), m
    oops = {"fail": {"textedit_doc": TypeError("x")}}
    tabs_w = {1: (START_URL, "The Moon"), 2: (W, T + " - YouTube")}
    tabs_k = {**tabs_w, 3: (WIKI_URL, "Apollo 11 - Wikipedia")}
    stub_cases = [  # name, (check result, stand-in), what it must be
        ("youtube", chk("youtube", st=st_w, tabs=tabs_w),
         lambda v: v == scene_verdict("youtube", yd) and v["ok"] is True),
        ("click", chk("click", st=st_w, tabs=tabs_w),
         lambda v: v == scene_verdict("click", yd) and v["ok"] is True),
        ("pause", chk("pause", st=st_w, tabs=tabs_w, clip=T),
         lambda v: v == scene_verdict("pause", pd_) and v["ok"] is True),
        ("wiki", chk("wiki", {"lines": kd["lines"]}, st=st_k, tabs=tabs_k),
         lambda v: v == scene_verdict("wiki", kd) and v["ok"] is True),
        ("notes", chk("notes", st=st_k, front=TEXTEDIT, doc=doc_n),
         lambda v: v == scene_verdict("notes", nd) and v["ok"] is True),
        ("fullscreen", chk("fullscreen", st=st_b, tabs=tabs_k, front=SAFARI),
         lambda v: v == scene_verdict("fullscreen", fd) and v["ok"] is True),
        ("stop", chk("stop", {"exited": True}, st=st_w), lambda v: v["ok"] is True),
        ("a tab too many", chk("wiki", st=dict(st_k, tabs=MAX_TABS + 1, urls=st_k["urls"] + [
            WIKI_URL] * (MAX_TABS + 1 - len(st_k["urls"]))),
                       tabs=tabs_k),
         lambda v: v.get("privacy") is True and v["abort"] is True and v["kind"] == "tab"),
        ("a tab without an address", chk("wiki", st=dict(st_k, urls=[START_URL, W, ""]),
                                         tabs=tabs_k),
         lambda v: v.get("privacy") is True and v["kind"] == "tab"),
        ("another window in front", chk("notes", st=dict(st_k, front=8), doc=doc_n),
         lambda v: v.get("privacy") is True and v["kind"] == "window"),
        ("a read breaks (TypeError)", chk("notes", st=st_k, doc=doc_n, **oops),
         lambda v: v == {"ok": False, "abort": False, "why": "could not check (TypeError)"}),
        ("the clipboard unread", chk("pause", st=st_w, tabs=tabs_w,
                                     fail={"clipboard_text": RuntimeError("x")}),
         lambda v: v == {"ok": False, "abort": False, "why": "could not check (RuntimeError)"}),
        ("full screen unread", chk("fullscreen", st=st_b, tabs=tabs_k, front=SAFARI,
                                   fullscreen=None),
         lambda v: v["ok"] is False and v["fullscreen"] is None),
        ("window unread", chk("youtube", st=st_w, tabs=tabs_w,
                              fail={"safari_state": RuntimeError("x")}),
         lambda v: v["ok"] is False and "could not be read" in v["why"] and
         not v.get("privacy")),
        ("the verdict breaks", chk("notes", st=st_k, doc=[{"oops": 1}]),
         lambda v: v == {"ok": False, "abort": False, "why": "could not check (KeyError)"}),
    ]
    stub_wrong = [n for n, (v, _), want in stub_cases if not want(v)]
    stub_quiet = all(not m.osa_calls for _, (_, m), _ in stub_cases)

    def finish_as(sid, check):
        r = {"id": sid, "status": "listening", "clip_start": 0.5, "speech_end": 1.0}
        Director(StubAgent(good_lines), None, {}, [], 1.0, 20.0, 8.0, check=check)._finish(
            r, 9.0, None)
        return r

    def broken(sid, r):
        raise AttributeError("a fault in a check")
    r_bc, r_bp = finish_as("wiki", broken), finish_as("notes", broken)
    fin_ok = (r_bc["status"] == "failed" and not r_bc.get("abort") and
              r_bc["check"]["why"] == "could not check (AttributeError)" and
              r_bp["status"] == "failed" and not r_bp.get("abort") and
              isinstance(r_bp.get("check_s"), float) and r_ok.get("check_s") is None)
    res.add(not stub_wrong and stub_quiet and fin_ok,
            "RealMac.check on a stand-in: its readings go to the verdict; privacy first; an "
            "error of any kind while reading (or in the verdict, or in the check itself) fails "
            "the scene and the run goes on; nothing run",
            f"{len(stub_cases) - len(stub_wrong)} of {len(stub_cases)} as expected"
            + (f"; WRONG {stub_wrong}" if stub_wrong else "")
            + f"; a check that breaks: wiki {r_bc['status']}/abort "
              f"{bool(r_bc.get('abort'))}, notes {r_bp['status']}/abort "
              f"{bool(r_bp.get('abort'))}")

    # -- the probes' tabs: closed if YouTube's, Wikipedia's, Google's or without an address,
    # never tab 1
    moon_tab = (START_URL, "The Moon")

    def closing(opened_ix, tabs, fail=None):
        m = _StubMac(tabs=tabs, fail=fail)
        m.close_probe_tabs(opened_ix)
        shut = [int(x) for c in m.osa_calls
                for x in re.findall(r"close tab (\d+) of window id 7", c)]
        return shut, bool(m.osa_calls) and "to tab 1 of window id 7" in m.osa_calls[-1]
    google_de = ("https://www.google.de/search?q=apollo", "apollo")
    close_cases = [  # name, opened, tabs, closed, then tab 1 current
        ("YouTube's results", [2], {1: moon_tab, 2: (YOUTUBE_SEARCH, "x - YouTube")}, [2]),
        ("YouTube's consent page", [2], {1: moon_tab, 2: (
            "https://consent.youtube.com/m?continue=x", "Before you continue")}, [2]),
        ("Wikipedia's article", [2], {1: moon_tab, 2: (WIKI_URL, "Apollo 11")}, [2]),
        ("www.google.de", [2], {1: moon_tab, 2: google_de}, [2]),
        ("no address yet", [2], {1: moon_tab, 2: ("", "")}, [2]),
        ("another site", [2], {1: moon_tab, 2: ("https://www.nasa.gov/", "NASA")}, []),
        ("never tab 1", [1], {1: (YOUTUBE_SEARCH, "x")}, []),
        ("nothing opened", [None], {1: moon_tab}, []),
        ("two, highest first", [2, 3], {1: moon_tab, 2: google_de, 3: (WIKI_URL, "w")},
         [3, 2]),
        ("gone already", [4], {1: moon_tab}, []),
    ]
    close_got = {n: closing(ix, tabs) for n, ix, tabs, _ in close_cases}
    close_wrong = [n for n, _, _, want in close_cases if close_got[n] != (want, True)]
    unread = closing([2], {1: moon_tab, 2: google_de}, fail={"tab": RuntimeError("x")})
    src5 = inspect.getsource(RealMac.probe_take5)
    wired = "finally:" in src5 and "self.close_probe_tabs(" in src5
    res.add(not close_wrong and unread == ([], True) and wired,
            "the probes' tabs closed again: YouTube's, Wikipedia's, Google's, or without an "
            "address; another site's tab and the window's own tab kept; then tab 1 current "
            "(probe_take5, in its finally)",
            f"{len(close_cases) - len(close_wrong)} of {len(close_cases)} as expected"
            + (f"; WRONG {close_wrong}: {[close_got[n] for n in close_wrong]}"
               if close_wrong else ""))

    # -- before recording: the private window with its one tab, the Moon page, current
    st2 = dict(st_w)
    seq = [dict(st2), dict(st1)]
    reads: list = []

    def read_next():
        reads.append(1)
        return seq.pop(0) if seq else dict(st1)
    starts = [start_window_problem(x) for x in (
        st1, dict(st1, urls=[START_URL + "?from=test"]), st2,
        dict(st1, current=0), dict(st1, urls=[""]), dict(st1, urls=[]),
        dict(st1, urls=["https://nssdc.gsfc.nasa.gov/planetary/factsheet/moonfact.html"]),
        dict(st1, urls=["https://en.wikipedia.org/wiki/Moon?banner=none"]),
        {"running": False, "front": None, "windows": 0, "tabs": 0, "current": 0, "urls": []})]
    waited = wait_start_window(read_next, 5.0, sleep=lambda s: None)
    stays = wait_start_window(lambda: dict(st2), 0.0, sleep=lambda s: None)
    res.add([x is None for x in starts] == [True, True] + [False] * 7 and
            "2 tabs" in starts[2] and "not running" in starts[-1] and waited is None and
            len(reads) == 2 and stays is not None and "2 tabs" in stays,
            "before recording, the private window has one tab, NASA's Moon page, as its "
            "current tab (read again for a few seconds, then it stops)",
            "; ".join(str(x) for x in starts[2:5]))

    # -- the private window read: the last tabs without an address keep their place
    parsed = [parse_safari_state(x) for x in (
        f"7\n1\n2\n2\n{PIZZA_URL}\n{FAKE_FIND_URL}",
        f"7\n1\n2\n2\n{PIZZA_URL}",                     # osa() strips the last tab's ""
        f"7\n1\n3\n3\n{PIZZA_URL}",
        f"7\n1\n3\n1\n{PIZZA_URL}\n\n{FAKE_FIND_URL}",
        "not running",
        f"7\n90 -1 0,0,1470,52;7 2 0,0,1470,956;3 1 100,50,1300,900;\n2\n2\n{PIZZA_URL}\n"
        f"{FAKE_FIND_URL}",
        "7\n7 1 0,0,1470,956;3 1 ;\n1\n1\n" + PIZZA_URL)]
    new_tab = safari_privacy(parsed[1], 7, 1, {}, grace=0.0)[1]
    full = parse_safari_state(
        f"90\n90 -1 0,0,1470,52;7 2 0,0,1470,956;3 1 100,50,1300,900;\n2\n2\n{PIZZA_URL}\n"
        f"{FAKE_FIND_URL}")
    full["screen"] = (1470.0, 956.0)
    full_ok = safari_privacy(full, 7, 2, {}, grace=0.0)[0] is None
    res.add([p["urls"] for p in parsed[:4]] == [
        [PIZZA_URL, FAKE_FIND_URL], [PIZZA_URL, ""], [PIZZA_URL, "", ""],
        [PIZZA_URL, "", FAKE_FIND_URL]] and parsed[4]["running"] is False and
            parsed[1]["tabs"] == 2 and parsed[1]["current"] == 2 and new_tab == "tab" and
            parsed[5]["windows"] == 2 and parsed[5]["wins"][0] == (90, -1, (0.0, 0.0, 1470.0,
                                                                         52.0)) and
            parsed[5]["urls"] == [PIZZA_URL, FAKE_FIND_URL] and parsed[1]["windows"] == 1 and
            "wins" not in parsed[1] and parsed[6]["wins"] == [(7, 1, (0.0, 0.0, 1470.0, 956.0)),
                                                             (3, 1, None)] and
            parsed[6]["windows"] == 2 and full_ok and
            google_current(parsed[0]) and not google_current(parsed[1]),
            "the private window's reading keeps a last tab without a web address (a new tab's "
            "Start Page), which the strip of AppleScript's answer took off",
            ", ".join(str(len(p["urls"])) for p in parsed[:4]) + f" addresses; new tab: "
            f"{new_tab}")

    # -- what the report says: checks' times, sizes, a failed make
    cl = check_lines([{"id": "youtube", "check_s": 1.24, "check": {"ok": True}},
                      {"id": "wiki", "check_s": 0.5, "check": {"ok": True}},
                      {"id": "stop", "check_s": None, "check": None}])
    cl_no = check_lines([{"id": "stop"}])
    sizes = [size_problems(7_999_999, 7_000_000, {"over_limit": False}),
             size_problems(8_000_000, None, {}),
             size_problems(100, 8_100_000, {"bytes": 3_200_000, "over_limit": True})]
    home = os.path.expanduser("~")
    errs = [outputs_error(RuntimeError("no scene was played")), outputs_error(KeyError("v_x")),
            outputs_error(ValueError()), outputs_error(OSError(f"{home}/x.mkv: gone"))]
    res.add(cl == ["  checks after the scenes took: youtube 1.2 s, wiki 0.5 s"] and
            cl_no == [] and
            sizes[0] == [] and len(sizes[1]) == 1 and "demo.mp4 is 8.0 MB" in sizes[1][0] and
            len(sizes[2]) == 2 and "draft_nomusic.mp4" in sizes[2][0] and
            "demo.gif is 3.2 MB" in sizes[2][1] and
            errs[:3] == ["no scene was played", "KeyError: 'v_x'", "ValueError"] and
            "x.mkv: gone" in errs[3] and (home in ("", "/") or home not in errs[3]),
            "the report: how long each check took, the files over their size limits (a "
            "failure), a video that could not be made (in plain words)",
            f"{len(cl)} check lines; sizes over: {[len(x) for x in sizes]}; errors: {errs[:3]}")

    # -- the clipboard: kept in memory, put back however the run ends (a fake pasteboard)
    secret = "my own words, never shown"
    items = [{PLAIN_TEXT: secret.encode(), "public.rtf": b"{\\rtf1 " + secret.encode() + b"}"},
             {"public.png": b"\x89PNG fake", "com.example.private": b"\x00\x01"}]
    said_lines = io.StringIO()
    with contextlib.redirect_stdout(said_lines):
        pb = _FakePasteboard(items)
        k = ClipboardKeeper(pb, _FakeItem)
        m1 = k.save_and_replace()
        during = pb.contents()
        m2 = k.restore()
        m3 = k.restore()
        round_trip = pb.contents() == items and k.saved is None and k.restored and m3 is None
        # an exception and Ctrl-C in the run: put back by the finally
        back = []
        for exc in (RuntimeError("a scene failed"), KeyboardInterrupt()):
            pb_e = _FakePasteboard(items)
            k_e = ClipboardKeeper(pb_e, _FakeItem)
            try:
                try:
                    k_e.save_and_replace()
                    raise exc
                finally:
                    restore_clipboard(k_e)
            except (RuntimeError, KeyboardInterrupt):
                pass
            back.append(pb_e.contents() == items)
        # a password manager's item: not read, not kept; cleared at the end
        conceal = []
        for kind in CONCEALED_TYPES:
            pb_c = _FakePasteboard([{PLAIN_TEXT: b"hunter2", kind: b""}])
            first = list(pb_c.items)
            k_c = ClipboardKeeper(pb_c, _FakeItem)
            mc1 = k_c.save_and_replace()
            mid = pb_c.contents()
            mc2 = k_c.restore()
            conceal.append(k_c.skipped and sum(it.reads for it in first) == 0 and
                           mid == [{PLAIN_TEXT: PLACEHOLDER.encode()}] and
                           pb_c.contents() == [] and "concealed" in mc1 and "cleared" in mc2
                           and "hunter2" not in mc1 + mc2)
        # put back when macOS was busy the first time (an error); an empty clipboard
        pb_f = _FakePasteboard(items, raise_writes=1)
        k_f = ClipboardKeeper(pb_f, _FakeItem)
        k_f.save_and_replace()
        restore_clipboard(k_f)
        first_try = pb_f.contents()
        restore_clipboard(k_f, final=True)
        retried = first_try == [] and pb_f.contents() == items and k_f.saved is None
        pb_0 = _FakePasteboard([])
        k_0 = ClipboardKeeper(pb_0, _FakeItem)
        k_0.save_and_replace()
        m0 = k_0.restore()
        empty_ok = pb_0.contents() == [] and "empty" in (m0 or "")
        untouched = ClipboardKeeper(_FakePasteboard(items), _FakeItem).restore() is None
    out = said_lines.getvalue()
    msgs = " ".join(x for x in (m1, m2, out) if x)
    res.add(round_trip and during == [{PLAIN_TEXT: PLACEHOLDER.encode()}] and all(back) and
            all(conceal) and retried and empty_ok and untouched and secret not in msgs and
            "hunter2" not in msgs and "2 items" in m1,
            "the clipboard: every item and type kept in memory and put back (after an "
            "exception and Ctrl-C too); a concealed or transient item not read; nothing of it "
            "said", f"{len(items)} items round trip; concealed {sum(conceal)} of "
            f"{len(conceal)}; after an exception and Ctrl-C {sum(back)} of {len(back)}")

    # macOS refusing the write (writeObjects_ answers NO): tried again, never dropped quietly
    said_no = io.StringIO()
    with contextlib.redirect_stdout(said_no):
        pb_n1 = _FakePasteboard(items, fail_writes=1)  # NO once: put back in the same call
        k_n1 = ClipboardKeeper(pb_n1, _FakeItem)
        k_n1.save_and_replace()
        mn1 = k_n1.restore() or ""
        once = (pb_n1.contents() == items and k_n1.restored and k_n1.saved is None and
                pb_n1.writes == 2 and "put back" in mn1 and "write 2" in mn1)
        pb_n3 = _FakePasteboard(items, fail_writes=3)  # NO 3 times: the run's last call
        k_n3 = ClipboardKeeper(pb_n3, _FakeItem)
        k_n3.save_and_replace()
        restore_clipboard(k_n3)
        kept_mid = (not k_n3.restored and k_n3.saved is not None and pb_n3.writes == 2 and
                    pb_n3.contents() == [])
        restore_clipboard(k_n3, final=True)
        late = kept_mid and pb_n3.contents() == items and k_n3.restored and \
            pb_n3.writes == 4 and k_n3.saved is None
        pb_nn = _FakePasteboard(items, fail_writes=99)  # always NO: said plainly
        k_nn = ClipboardKeeper(pb_nn, _FakeItem)
        k_nn.save_and_replace()
        mnn1 = k_nn.restore() or ""
        mnn2 = k_nn.restore(final=True) or ""
        never = (not k_nn.restored and pb_nn.writes == 6 and "not put back yet" in mnn1 and
                 "NOT put back" in mnn2 and "refused it 6 times" in mnn2)
        # an item that gives no data (a promise whose app has quit): left out, the rest back
        nd_items = [{PLAIN_TEXT: secret.encode()}, {"public.file-url": None}]
        pb_d = _FakePasteboard(nd_items)
        k_d = ClipboardKeeper(pb_d, _FakeItem)
        md1 = k_d.save_and_replace()
        md2 = k_d.restore() or ""
        no_data = (pb_d.contents() == [{PLAIN_TEXT: secret.encode()}] and k_d.restored and
                   pb_d.writes == 1 and "1 item," in md1 and "1 more gave no data" in md1 and
                   "1 more gave no data" in md2)
        pb_d0 = _FakePasteboard([{"public.file-url": None}])  # nothing but that
        k_d0 = ClipboardKeeper(pb_d0, _FakeItem)
        k_d0.save_and_replace()
        md0 = k_d0.restore() or ""
        no_data = no_data and pb_d0.contents() == [] and pb_d0.writes == 0 and \
            "gave no data" in md0
        # with an empty item kept, the fake (as macOS) refuses the whole write
        empty_refused = _FakePasteboard([]).writeObjects_([_FakeItem({})]) is False
    out_no = said_no.getvalue()
    msgs_no = " ".join((mn1, mnn1, mnn2, md1, md2, md0, out_no))
    res.add(once and late and never and no_data and empty_refused and secret not in msgs_no,
            "the clipboard when macOS refuses the write (NO): tried again at once, kept for the "
            "run's last call if still refused, said plainly if never put back; an item with no "
            "data left out (not written back empty)",
            f"NO once: {pb_n1.writes} writes; NO 3 times: put back on write {pb_n3.writes} by "
            f"the last call; always NO: {pb_nn.writes} writes; no-data item: "
            f"{'left out' if no_data else 'WRONG'}")


def selftest(args) -> int:
    global _LIVE
    _LIVE = False
    install_signals()
    root = new_folder(args.work or os.path.join(tempfile.gettempdir(),
                                                "open-skydive-selftest"))
    say(f"Selftest in {root}: a synthetic screen, a fake agent, `say -o` clips; nothing is "
        "shown, recorded or played.")
    res = Results()
    clips_dir = args.clips or os.path.join(root, "clips-say")
    clips = find_clips(clips_dir, [s for s, _, _ in SCENES])[0] if args.clips else \
        selftest_clips(clips_dir)
    for c in clips.values():
        if c.longest_gap >= PAUSE_S - 0.05:
            say(f"  note: {c.sid} has a {c.longest_gap:.2f} s pause inside")
    work = new_folder(os.path.join(root, "run"))
    save_clips(work, clips)
    say("\nRunning the scenes (about a minute)...")
    t = time.time()
    run = selftest_run(work, clips)
    say(f"  ran in {time.time() - t:.1f} s")
    say("\nMaking the video...")
    out = prepare_out(os.path.join(work, "out"), False)
    t = time.time()
    make_outputs(work, run, out, ["youtube", "pause"], 1.2, 1.5)
    say(f"  made in {time.time() - t:.1f} s")
    say("\nChecks")
    selftest_verify(work, out, run, res)
    say("\nThe band's steps and text, then the video's cards, picture and sound on a short "
        "made-up run...")
    selftest_steps(res)
    selftest_band_fits(res)
    selftest_tighten(root, res)
    selftest_av(root, res)
    selftest_rules(root, res)
    say("\nTake 3: the scenes, the sample document, the checks, the clipboard (made-up input)")
    selftest_take5(root, res)
    say("\nA run with a privacy stop (the fake agent presses Command-T in Safari)...")
    selftest_privacy_run(root, clips, res)
    selftest_recorder_lavfi(root, res)
    selftest_cleanup(clips_dir, root, res, signal.SIGINT)
    selftest_cleanup(clips_dir, root, res, signal.SIGKILL)
    res.add(not _LIVE, "nothing touched the real Mac (no live action was allowed)")
    kept = f"files in {root}"
    if res.ok and not args.work:  # about 55 MB a run, and nothing in it to look at
        shutil.rmtree(root, ignore_errors=True)
        kept = "its files are removed again"
    say(f"\n{'SELFTEST PASSED' if res.ok else 'SELFTEST FAILED'}: "
        f"{sum(ok for ok, _, _ in res.rows)} of {len(res.rows)} checks; {kept}")
    return 0 if res.ok else 1


def selftest_child(work: str, clips_dir: str, alt=None) -> int:
    """For the cleanup checks: a selftest run that a parent interrupts."""
    install_signals()
    plan = plan_scenes(alt)
    clips = find_clips(clips_dir, [s["id"] for s in plan], {s["id"]: s["clip"] for s in plan})[0]
    save_clips(work, clips)
    children = Children()
    children.start_watchdog()
    try:
        selftest_run(work, clips, ready_line=True, children=children, alts=alt or ())
    except KeyboardInterrupt:
        say("interrupted")
        return 130
    finally:
        children.stop_all()
        children.finish()
    return 0


# ---------------------------------------------------------------- main

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Record Open Skydive's demo on this Mac (see the top of this file). Without "
                    "--record --yes it only prints the plan and the checks.")
    p.add_argument("--record", action="store_true", help="set the scene up and record")
    p.add_argument("--yes", action="store_true", help="with --record: really do it")
    p.add_argument("--selftest", action="store_true",
                   help="offline test with a synthetic screen and a fake agent")
    p.add_argument("--remake", metavar="WORK", help="make the video again from a recorded run")
    p.add_argument("--project", help="the app's folder (default: the folder above tools/)")
    p.add_argument("--clips", help="folder of <scene>.wav clips (default: docs/demo/voice)")
    p.add_argument("--out", help="output folder (default: a new folder in the work folder)")
    p.add_argument("--work", help="work folder (default: /tmp/open-skydive-demo-<time>)")
    p.add_argument("--overwrite", action="store_true", help="replace demo files in --out")
    p.add_argument("--speakers", action="store_true",
                   help="play the clips out loud for the real microphone instead of the FIFO")
    p.add_argument("--recorder", choices=["ffmpeg", "screencapture"], default="ffmpeg")
    p.add_argument("--scene-timeout", type=float, default=60.0,
                   help="seconds after the speech for the agent to finish a scene")
    p.add_argument("--idle", type=float, default=20.0,
                   help="seconds without any agent output before a scene counts as unanswered")
    p.add_argument("--startup-timeout", type=float, default=240.0)
    p.add_argument("--hold", type=float, default=2.0,
                   help="seconds to show each result before the next line")
    p.add_argument("--lead", type=float, default=1.2, help="video seconds before the first line")
    p.add_argument("--tail", type=float, default=1.5, help="video seconds after the last")
    p.add_argument("--countdown", type=int, default=5)
    p.add_argument("--gif-scenes", default="youtube,pause")
    p.add_argument("--music-hit", choices=list(MUSIC_HITS), default="done",
                   help="where the music's last chord lands: done, on the last scene's done "
                        "time (default, as the final script has it: the agent's exit after "
                        "'Stop listening.'), or end, on the end card's first frame")
    p.add_argument("--music-db", type=float, default=MUSIC_BED_DB, metavar="DB",
                   help="the music between commands, this many dB under the voice's loudness "
                        f"(default {MUSIC_BED_DB:g}; add_music's own: -6)")
    p.add_argument("--agent-sounds", action="store_true",
                   help="put the agent's sounds (a swoosh when it acts...) in the video's sound; "
                        "left out by default")
    p.add_argument("--stop-early", action="store_true",
                   help="end the take at the first scene that fails, without making a video")
    p.add_argument("--tighten", action="store_true",
                   help="cut the still seconds between the scenes: after each scene, keep "
                        f"{TIGHT_KEEP:g} s from the screen's last change, then go on "
                        f"{TIGHT_PRE:g} s before the next line (into a new work folder beside "
                        "the recording's, WORK-tight). With --remake, or "
                        "after recording")
    p.add_argument("--alt", action="append", default=[], metavar="SCENE",
                   help="use the scene's fallback line instead of its main line, without "
                        "editing the code: " + "; ".join(
                            f"{sid}: {clip}.wav “{said}”" for sid, (clip, said, _) in
                            ALT_LINES.items()) + ". The scene keeps its id and its checks; can "
                        "be given more than once, or comma-separated")
    p.add_argument("--google-wait", type=float, default=180.0,
                   help="seconds to wait for you to answer a Google consent or sign-in page")
    p.add_argument("--no-google-check", action="store_true",
                   help="skip only the check for Google's consent, sign-in or robot-check "
                        "pages (and the wait for you to answer them). The private-window test "
                        "of google.com and the find scene's search always run")
    p.add_argument("--menus-checked", action="store_true",
                   help="you have checked Safari's and Calculator's View menus yourself: go on "
                        "if the script cannot read them (it still stops if it reads that the "
                        "Favorites bar, the sidebar or Calculator's History shows, or that "
                        "Calculator is not in Basic)")
    p.add_argument("--allow-window", action="append", default=[], metavar="APP",
                   help="with --remake: make the video although APP's window showed during it "
                        "(after you have watched the recording); can be given more than once")
    p.add_argument("--normal-window", action="store_true",
                   help="record in a new normal Safari window instead of a private one (only "
                        "with your leave, e.g. when Safari's Private Browsing is locked): it has "
                        "your cookies, so check every frame for your account before publishing")
    p.add_argument("--max-minutes", type=int, default=20, help="the recording stops by itself")
    p.add_argument("--mask-right", type=float, default=0.0, metavar="PT",
                   help="cover this many points at the right edge of the screen, below the menu "
                        "bar, in the video: for a floating strip of another app that cannot be "
                        "hidden. Windows wholly inside it do not stop the recording, and the "
                        "demo's windows leave it free (it is still in screen.mkv)")
    p.add_argument("--selftest-child", help=argparse.SUPPRESS)
    return p


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """The command line; --alt is checked against ALT_LINES (exit 2 if it has no fallback)."""
    p = build_parser()
    args = p.parse_args(argv)
    try:
        plan_scenes(args.alt)
    except ValueError as e:
        p.error(f"--alt: {e}")
    return args


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--watchdog":
        watchdog_main()
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "--fake-agent":
        fake_agent_main(sys.argv[1:])
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "--fake-screen":
        fake_screen_main(sys.argv[2:])
        return 0
    args = parse_args()
    p = build_parser()  # for its error messages

    if args.selftest_child:
        return selftest_child(args.selftest_child, args.clips, args.alt)
    if args.selftest:
        return selftest(args)

    project = os.path.abspath(args.project) if args.project else os.path.dirname(HERE)
    if args.remake:
        work = os.path.abspath(args.remake)
        run = json.load(open(os.path.join(work, "run.json"), encoding="utf-8"))
        held = video_held(run, args.lead, args.tail, args.allow_window)
        if held:
            for line in held_lines(held, run, work, run["recording"]["file"]):
                say(line)
            if held[0] == "privacy":
                say("A run stopped for privacy is never made into a video: record again.")
            return 3
        try:
            if args.tighten:
                work, run = tighten_work(work, run)
        except Exception as e:  # noqa: BLE001 - said in plain words; the recording is kept
            say(f"\nCutting the pauses failed: {outputs_error(e)}")
            return 2
        run["allowed_windows"] = list(args.allow_window)
        if not run.get("selftest"):  # what the band says today, not when it was recorded
            run["label"] = LABEL.get(run.get("mode"), run["label"])
        out = prepare_out(args.out or os.path.join(work, "out"), args.overwrite)
        try:
            t = make_outputs(work, run, out, args.gif_scenes.split(","), args.lead, args.tail,
                             hit=args.music_hit, music_db=args.music_db,
                             cues=args.agent_sounds)
        except Exception as e:  # noqa: BLE001 - said in plain words; the recording is kept
            say(f"\nMaking the video failed: {outputs_error(e)}")
            return 2
        safe_report(t, out, work)
        return 0 if t["ok"] else 2
    if not os.path.isfile(os.path.join(project, "agent.py")):
        p.error(f"no agent.py in {short(project)}: give the app's folder with --project")
    clips_dir = os.path.abspath(args.clips) if args.clips else \
        os.path.join(project, "docs", "demo", "voice")
    checks, clips = preflight(args, project, clips_dir, args.out)
    print_plan(args, project, clips_dir, checks)
    failed = [c for c in checks if c[0] == "FAIL"]
    if not args.record:
        say("\nNothing was done. To record: --record --yes" if not failed else
            f"\n{len(failed)} check(s) failed: fix them before recording.")
        return 1 if failed else 0
    if failed:
        say(f"\nNot recording: {len(failed)} check(s) failed.")
        return 1
    if not args.yes:
        say("\nNot recording without --yes.")
        return 0
    return record(args, project, clips)


if __name__ == "__main__":
    sys.exit(main())
