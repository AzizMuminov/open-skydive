"""Control your Mac by voice, with a decision model making every decision: TypeSafe's Jev
through OpenRouter, or an open model on this Mac behind the same API (--local).

How one sentence is handled (PLAN.md has the details):
  - When you start talking, the agent looks: a screenshot, the text on it (macOS text
    recognition), the front app's buttons, fields, tabs and menus (Accessibility), and what
    the app says of itself: its window title, the selected text or files, and an open dialog
    with what Return and Escape press.
  - At every half-second pause, what you said so far goes to the decision model in ONE request
    WITHOUT the screenshot (the names of what is on screen go as text), asking all of these at
    once ("fan-out"):
        finished, has_command, split_N   done talking? a command? where does a new one start?
        continues_last                   does it finish the last command?
        goal                             one small thing, or work that takes many commands (goals.py)?
        reply                            to a risky step waiting for a yes: yes, no, a new command?
        action                           open app/folder/website, search, click, type, keys, menu,
                                         move the mouse...
        steps_needed                     how many actions it takes
        text                             exactly what to type, visit or search for
        app, folder, shortcut, menu_N, system_key, times, scroll_*   the details
        risky                            would it send, delete for good, buy or submit?
    That request is made and sent already after 0.2 s of quiet (voice.EARLY_S), from another
    thread, so that its answer is ready when the half-second pause comes; it is used then if
    the request made at the pause is the same. Acting always waits for the pause.
  - Only when the next step must find something on screen (click, drag, select, move the
    mouse), or the answers without the picture are unsure, does a second request send the
    screenshot (768 px wide; wider on a very wide display, so its short side stays 288 px),
    asking which thing (target, a box, drop_target, select_from/to) and
    the details that seeing it can change.
  - Once you're done, it acts in front of you, with its own big gold mouse pointer
    (overlay.py; screenshots leave it out, and the model is told where it is). Each further action of a command gets a new look and a new fan-out, told
    what changed after the last step, until the model says the command is done.
  - In Finder one step can take many files ("put all the screenshots into a folder called
    Screenshots"): a request asks about each file, then the pointer selects those and drags them.
  - A goal ("my desktop is a mess, sort it out") is worked on job by job: a language model says
    each one, and it is done like a command (goals.py; not with --local).
  - A short, quiet sound says when a command starts acting, when a step that can't be taken
    back waits for a spoken yes (again when what was said next is not a yes, a no or a new
    command), and when it heard a command but did nothing, not sure what to do or how
    (mac_actions.SOUNDS; --no-sounds or SKYDIVE_SOUNDS=off for none, SKYDIVE_SOUNDS=silent to
    print the "(sound: ...)" lines without playing them).
Every request is saved with its screenshot in logs/ (see steplog.py).

    python agent.py --voice          # speak
    python agent.py                  # type
    python agent.py "open notes"     # one command
    python agent.py --local --voice  # an open decision model on this Mac (llama-server)
    python agent.py --voice --voice-input speech.wav   # speech from a file or FIFO (tests, demos)
"""

from __future__ import annotations

import argparse
import difflib
import json
import math
import os
import re
import statistics
import threading
import time
import traceback
import urllib.parse
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field, replace

import atomizer
import book
import clock
import decide
import drawn
import eyes
import goals
import link
import mac_actions
import notes
import recipes
import steplog
from decide import Image, Jev
from steplog import StepLog
from ways import Steps, Ways

MAX_STEPS = 6
TYPE_TOO = 0.1       # typing this likely as the action: words may be typed right after an app switch
RECENT_S = 900.0     # commands this recent may be what 'remember that' means
ANSWER_S = 45.0      # a recipe waits this long for a detail it asked for
PAGE_WAIT = 2.5  # s: at most this long for a page to come (after Return, a link, a site opened)
PAGE_WALK = (0.3, 250)  # its reads of the page's elements: time budget (s) and most elements
FINISHED = 0.6       # at a pause: act once Jev is this sure you have finished
HAS_COMMAND = 0.5    # below this, what was said isn't a command
SPLIT = 0.5          # a new command starts at a break point at or above this
CORRECTS = 0.5       # ... unless Jev is this sure the part after it corrects the part before
NAME_SURE = 0.7      # a thing to click or select picked by name this surely needs no screenshot,
NAME_ACT = 0.7       # when Jev is this sure of the action
CHAIN_SURE = 0.5     # after getting there: the menu command, key or words Jev chose this surely
                     # in the same answers are used without asking again,
ONE_MORE = 0.6       # when Jev is this sure that one more action does all the rest
SWITCH_SURE = 0.8    # words to type go to the app behind when Jev is this sure they are for it
CONTINUES = 0.6      # speech right after a command finishes or corrects it at or above this
CONFIRMS = 0.7       # a risky step is done when Jev's reply is "yes" at or above this
STEPS_SURE = 0.6     # trust Jev's count of actions needed at or above this
DONE = 0.6           # after an action: stop once Jev is this sure the command is done
RISKY = 0.65         # at or above: wait for a spoken yes
PROOF = 0.5          # at or above: a proof that one is no robot, which only the user may give
LAST = 0.7           # Jev this sure the next step finishes the command: no check after it
# The check after a command's last step (Brain.missed), for steps that show something. On real
# screens the weakest step that worked scored 0.65 in step_worked, the strongest that did nothing
# while its page went on loading 0.40
CHECKED = {"click", "double_click", "drag", "open_app", "open_folder", "go_to_website",
           "web_search", "menu_command", "type_text", "select_files"}
NOT_DONE = 0.1       # command_done this low then: the command isn't done
NO_EFFECT = 0.4      # step_worked this low: the step didn't do what it should have
SURELY_DONE = 0.9    # command_done this high: done, whatever step_worked says (an app hidden)
RETRIES = 2          # more steps a command may take because a check said no
CAREFUL = 0.2        # a step this likely to be risky (sending, deleting) is never tried again
TARGET_SURE = 0.45   # use the chosen thing's exact position at or above this
PART_SURE = 0.28     # Jev this sure only some words of the lines are to be selected: it picks them
#                      (whole paragraphs and titles scored 0.23 at most, a sentence, a name or a
#                      date 0.32 at least)
PICK_SURE = 0.3      # app, folder, menu command, key... chosen with at least this confidence
SMALL = 0.06         # boxes narrower/shorter than this (fraction of screen) get a zoomed look
BOX_SURE = 0.3       # a box Jev is less sure of is only used to pick a likely thing it touches
FOLLOW_S = 6.0       # speech this soon after a command may continue it
CONFIRM_S = 20.0     # a risky step waits this long for "yes"
SAID_STOP = "stopped: the person said so"  # what came of a step that wasn't done any more
EARLY_CLIENTS = 2    # Jev clients kept connected for the requests sent before the pause
EARLY_IDLE_S = 300.0  # one idle this long connects again when you start talking (OpenRouter
                      # closes a connection after about 400 s without a request)
EARLY_FRESH_S = 10.0  # one that has carried no request, this long after it connected (OpenRouter
                      # closes such a connection after about 15 s)
EARLY_MAX_S = 2.0    # an early request with no answer this long after the pause is asked again (on
                     # a server that answers side by side): its connection may have stalled
REPEATABLE = {"shortcut", "scroll", "system_key", "nudge_mouse"}  # may repeat within a command
DONE_FIRST = 0.8     # "done" before any step was taken needs this much; else do the next best
ALT_SHARE = 0.35     # the next best action is tried if it scores this share of the best
NOT_SURE = 0.15      # below this probability for the action chosen: ask to say it again
SELECT_FILES = "select_files"  # the action for several files at once
NOTHING = "none of the files on the screen are meant"  # what it says then
SCROLLS_THERE = 0.1  # selecting a paragraph further down this likely: scrolling is only the way to it
SEVERAL = 0.1        # Jev gives that step this much: it isn't one file to click or drag
#                      (0.06 at most when it was, 0.13 at least when several were meant)
SCROLL_SURE = 0.6    # Jev this sure that a command acts on what is in front: a scroll is what it
#                      asks for (0.83 at least then, 0.39 at most when a file was looked for)
SCROLL_TO = 0.4      # ... that the user says what they want to come into view: it scrolls until it is
#                      (0.53 at least when they said it, 0.29 at most when only which way or how far)
IN_VIEW, MAYBE = 0.6, 0.25  # it is there when Jev is this sure by the names on the screen; from MAYBE
#                      on it looks at the picture, too
HOLDS = 0.9          # a job of a goal came to its result (Job.until): this sure, with the picture
MOST_SCREENS = 12    # it scrolls on for this many
MOST_LINES = 200     # lines of text a question about the whole screen gets
STILL_COMING = 1.5   # s: a button that seems to have done nothing on a web page gets this much longer
MEANT = 0.5          # a file is one of those meant at or above this (or see widest_gap)
UNSURE = 0.35, 0.7   # between these it is asked about again, with the words for the files alone
SCOPE_SURE = 0.6     # Jev this sure that all are meant, all but some, or those selected already
BOTH_SURE = 0.8      # ... or that folders are meant too ('everything': 0.9, 'the rest': 0.7)
INTO_SURE = 0.6      # ... or which folder they go into, with "none" under 0.1
CALLED_SURE = 0.7    # ... or that they say what a folder is called ('a folder called Trip')
MOST_FILES = 240     # files asked about in one request
MOVED_S = 3.0        # files that were moved are gone from the list by then
LOOK_THROUGH_S = 8.0  # how long a folder shown as icons is scrolled through to see what is in it
A_NEW_FOLDER = "a new folder"
FOLDER_WITH_THEM = "ctrl+cmd+n"  # Finder's New Folder with Selection, by its keys: its name is
#                                  another in each language
OWN_FOLDERS = ("Desktop", "Documents", "Downloads", "Pictures", "Movies", "Music")
CLICKS = {"double_click": {"count": 2}, "right_click": {"button": "right"}}
WRITTEN = "the text to write"  # what to type: a text the language model wrote for a goal's job
LOOK_SHARE = 0.25    # Jev this inclined to a step that finds something on screen: send the picture

# Steps that find something on the screen, so Jev has to see the screenshot to decide them.
# Every other step (apps, folders, websites, keys, menus, typing, sums, media keys) is decided
# from the words and the names of what is on screen, without uploading the picture: on a busy
# connection the picture is nearly all of a request's time.
LOOK_ACTIONS = {"click", "double_click", "right_click", "drag", "select_text", "move_mouse"}
# The agent's pointer, in the words the model is given: the gold arrow, unless it is off.
_POINTER = "gold mouse pointer" if mac_actions.gold_on() else "mouse pointer"
HERE = f"where your {_POINTER} is now"  # a target: 'click here' after moving the mouse
# Actions that leave the pointer where the user can point at it with 'here' or 'there'. Right
# after one, each request also asks whether the user means that spot (at_pointer), so 'scroll
# down here' and 'drag this there' happen at the pointer.
POINTER_ACTIONS = {"click", "double_click", "right_click", "drag", "move_mouse", "nudge_mouse"}
AT_POINTER = 0.5
NUDGE = 0.04          # a short mouse move: this part of the screen's width or height
NUDGES = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
PICTURE_QUESTIONS = {"target", "target_box", "target_visible", "drop_target", "select_from",
                     "select_to", "select_part"}  # asked along with the screenshot (select_from,
# select_to, select_part and target also without it, by the names of what is on screen)
# Asked again with the screenshot when it is needed; the other answers (which app, key, menu
# command, words...) are kept from the request without it, so the picture travels with a short
# list of questions.
LOOK_QUESTIONS = PICTURE_QUESTIONS | {"action", "scroll_direction", "scroll_amount", "times",
                                      "risky", "command_done", "steps_needed", "last_step"}
MENUS_S = 90.0        # s: a small step goes by menus read this long ago; to read them takes 0.3 s
SHORT, ROOMY = 30, (0.12, 0.09)  # a name of so few letters doesn't need a box of this width and height
NUMBER = re.compile(r"[$€£¥]\d[\d.,]*\+?|\d[\d.,:/+–-]*\d(?:am|pm|h|m|k|%|€)?", re.I)  # a price, a day, a time (and_seen)
LEGIBLE = 0.5         # words in a picture that are read less surely than this are none: a logo, small print
BESIDE = 0.03         # of the screen: words no further apart than this belong together
SEVERAL = 3           # of a kind, one below the other, are a list
UNREADABLE = 4        # so many times it looks again when an app tells nothing of itself
NETWORK_S = 20.0      # s: so long a goal tries again when the network fails; a command says so at once
LOOK_S = 2.0          # s: a look for a small step or a recipe may take so long; most take 0.1
TITLE = 0.045         # of the screen's height: so much of a window can be its title bar
ON_SCREEN_ALL = 250   # ... for a small step of a goal: a calendar has 230 things
ON_SCREEN_LIMIT = 150  # names of things on screen sent when the picture isn't
# The details of an action Jev leaned to without the picture (which key, menu command, app,
# words) are asked again along with it, as seeing the screen can change them. A menu command
# Jev was already sure of stands: the menus are listed in words either way.
DETAILS = {"shortcut": "shortcut", "open_app": "app", "open_folder": "folder",
           "system_key": "system_key", "type_text": "text", "go_to_website": "text",
           "web_search": "text", "calculate": "text", "menu_command": "menu_"}
DETAIL_SHARE = 0.15
MENU_KEEP = 0.8  # a menu command picked this surely without the picture isn't asked again with it
DIMMED = "dimmed now: it works once what it acts on is selected or open"
# Keys, menu commands and typing act on what is in front. When Jev says what the command acts on
# isn't in front, selected or focused yet (get_to), a first step gets there: the action, or the
# keys, listed for that answer; the first one listed takes over the steps that would act too
# early (ACTING; typing only when it gets there by a click, as dictation is typed where the
# cursor is). Selecting text first is left to the action question, which picks it by itself
# (heading styles and Calculator's display need no selection), unless Jev is torn between that
# and another first step: then each gets its part of the share (action_probs).
GO_FIRST = 0.5       # Jev this sure that a first step has to get there
GET_THERE = {"go_to_tab_then_key": ("click",),
             "switch_app_then_act": ("open_app",),
             "click_item_then_key": ("click", "select_all", SELECT_FILES),
             "click_field_then_type": ("click",)}
ACTING = ("shortcut", "menu_command", "type_text")
THEN_STEP = {"go_to_tab_then_key": "click", "switch_app_then_act": "open_app",  # the first step
             "click_item_then_key": "click", "select_text_then_key": "select_text",
             "click_field_then_type": "click"}
# Copy and cut (as keys or as the menu command with those keys) act on a selection: chained
# after getting there only when the fresh look shows one.
ON_SELECTION = {("keys", "cmd+c"), ("keys", "cmd+x")}
COPIED_S = 3.0  # so long a copy may take (a long web page: a second or two)
IN_FRONT = "acts_on_what_is_in_front"
GET_TO = {
    IN_FRONT: "no: a key, a menu command or typing acts on what is already in "
                                "front, selected or focused ('zoom out', 'strike through the "
                                "words' with them selected)",
    "getting_there_is_all": "no: getting there is all that was asked, in one action: opening or "
                            "switching to an app or tab, clicking a tab, file, button or field, "
                            "selecting text, going to a website, a media key ('open Music', "
                            "'click the Gmail tab', 'select the photo')",
    "go_to_tab_then_key": "first click another tab, in any app with tabs ('close the Gmail tab' "
                          "while another tab is in front)",
    "switch_app_then_act": "first switch to the open app the user named, then quit, hide, "
                           "minimize or close it, or make or write something in it ('quit "
                           "Music', 'minimize Mail' while another app is in front). Not to put "
                           "something from the app in front into another one ('copy the first "
                           "line into Notes'): it is selected and copied before switching",
    "click_item_then_key": "first click a file, folder or item, then a menu command or key acts "
                           "on it ('rename the photo')",
    "select_text_then_key": "first select words or a paragraph, then a menu command or key acts "
                            "on them ('bold the heading', 'copy the first line into Notes': "
                            "selected where it is, then copied); not for heading or list "
                            "styles, or Calculator's display",
    "click_field_then_type": "first click a field, search box or the address bar, then type or "
                             "press keys in it ('search Amazon for socks')",
}

ACTIONS = {
    "open_app": "open, launch or switch to any app by name, in one step (no need for "
                "Spotlight): 'open Notes', 'open the calculator', 'open System Settings', "
                "'open Terminal', 'go to Safari', 'back to Mail'. Also the first step when the "
                "user names an app that isn't in front to quit, hide, minimize or close it: "
                "'quit Preview' while Safari is in front opens Preview, then quits it. Not for "
                "hiding, quitting or closing the app in front. Not for a website named like "
                "an app ('open YouTube', 'open Gmail'): that is go_to_website. Not first when "
                "something from the app in front goes into another app ('copy the title into "
                "Notes'): select it and copy it, then open that app",
    "open_folder": "open a usual folder in Finder: Desktop, Documents, Downloads, Home, "
                   "Applications, Pictures, Music, Movies, iCloud Drive or Trash",
    "go_to_website": "open a website or web address in one step (it types the address "
                     "itself, in a new tab of its own, so no new tab is needed first; in the "
                     "browser the user names, if any): 'go to nasa.gov', 'open wikipedia "
                     "dot org', 'open YouTube', 'open Gmail', 'go to nasa.gov in Firefox', "
                     "'a new tab with nasa.gov'",
    "web_search": "search the web in one step (opens the browser with the results, in a new "
                  "tab of its own; the browser the user names, if any): 'google cheap hotels', "
                  "'search the web for flights to Rome', 'look up pasta recipes in Safari'. "
                  "Also to open or look up something on a website that isn't in front: 'open "
                  "the Eiffel Tower on Wikipedia' (the results lead to its page). Not to find "
                  "something on the website in front, such as one the user just had opened: "
                  "'open Amazon and find red socks' uses Amazon's own search box (click it, "
                  "then type_text)",
    "click": "click something visible on `screen` with your pointer: a tab (in any app with "
             "tabs: a browser, Finder, Terminal...), button, link, menu, file, item, checkbox, "
             "switch, field, search box or the address bar ('click Save', 'go to the last "
             "tab', 'the tab on the right', 'open the File menu', 'open the second result', "
             "'tick remember me', 'click in the search box'), also "
             "ones named like these actions ('click Done'). Not "
             "for a command the app's menus have ('close the tab', 'new tab', 'reload', "
             "'minimize', a text style, the alignment, a list: menu_command; the window's own "
             "close button closes all its tabs), even when a toolbar or format bar on `screen` "
             "has a button, checkbox or pop-up of the same name: saying the command doesn't "
             "name the button. Click one of those only when the user says to click or press "
             "it. The buttons of a video or music player shown on `screen` are different: they "
             "are clicked, also when a key or a menu command does much the same ('pause it', "
             "'press play', 'mute the video', 'make the video full screen': its Full screen "
             "button, as the menu's Enter Full Screen is for the window). Not "
             "to copy the words of a link: clicking a link opens it (select_text selects them). "
             "Not Calculator's number and sign keys for a sum: calculate types the whole sum",
    "double_click": "double-click something on `screen`, such as a file or folder to open it",
    "right_click": "right-click something on `screen` to open its menu",
    "drag": "drag something on `screen` onto something else, in one step: a file onto a "
            "folder or a tab, a photo into a message ('move draft.docx to Archive')",
    "move_mouse": f"move your {_POINTER} onto something on `screen` without clicking: "
                  "to point at it, hover over it or show its tooltip ('move the mouse to the "
                  "Downloads folder', 'put the pointer on Save', 'hover over the price')",
    "nudge_mouse": f"move your {_POINTER} a short way from where it is now, without "
                   "clicking: 'move the mouse up a bit', 'a little more to the left' "
                   "(scroll_direction says which way, times how many short moves)",
    "type_text": "type words the user dictates into the field with the cursor: 'type hello', "
                 "'write dear John', 'enter my email'",
    "calculate": "work out a sum in Calculator in one step: it types the whole sum and =, "
                 "and the answer shows (it brings Calculator to the front itself, from any "
                 "app). '7 plus 6', 'what's 12 times 3', 'work out 45 divided by 9', 'times 3' "
                 "(goes on from the number shown), 'divide 90 by 3'",
    "shortcut": "press a key that means the same in every app: 'copy', 'paste', 'cut', "
                "'undo', 'redo', 'select all', 'press Return', 'Escape', 'Tab', 'Space', "
                "'Delete' (a character or the selected text), 'arrow down', 'page down', 'go "
                "to the end of the line'; or a "
                "system-wide key: 'show Spotlight', 'back to the app I used before', 'take a "
                "screenshot', 'Mission Control', 'show the desktop', 'lock the screen', 'emoji "
                "picker', 'Force Quit'; or the keys the user named ('press control option D'). "
                "Other commands of an app (such as moving files to the Trash) are its menu "
                "commands",
    "menu_command": "choose a command from the menus of the app in front (each listed with its "
                    "own keys): 'new tab', 'close the tab', 'close the window', 'new note', "
                    "'save', 'print this', 'find', 'make it bold', 'make the page bigger', "
                    "'reload', 'go back', 'bookmark this', 'get info', 'rename', 'put the "
                    "selected files in the Trash', 'quit', 'hide it', 'minimize', 'make the "
                    "window full screen', 'show the sidebar', 'sort by name', 'export as PDF', 'make it "
                    "upper case', 'align it to the right', 'add a bulleted list'; also when a "
                    "toolbar or format bar has a button or checkbox of the same name, unless the "
                    "user says to click or press it. Just opening a menu to look in it is click",
    "system_key": "a media key: volume up or down, mute, play or pause, next or previous song; "
                  "when the player's own button for it is on `screen`, that is click",
    "scroll": "scroll up, down, left or right: 'scroll down', 'scroll up a bit', 'show more of "
              "the page'",
    "select_text": "select (highlight) text on `screen` that the user names or describes: "
                   "'select the fourth paragraph', 'copy the title' and 'copy the title into "
                   "Notes' (select it first, where it is now), also "
                   "words that are a link, to copy them (clicking would open the link). "
                   "Headings, lists and other paragraph styles apply where the cursor is, "
                   "without selecting",
    "done": "nothing (more) to do: the steps already done carried out the command, or the "
            "screen shows it is already so (the app asked for is already in front). Never "
            "while a command to type, click, press, select or scroll has had no step yet, "
            "even when the same words are already on screen: 'type milk' types it again "
            "('click Done' is click). A request said again after it was done asks for it "
            "again: 'open a new window' twice opens two windows",
    "unclear": "the words make no sense as a command, or ask for something none of the "
               "other actions can do",
}

# Offered with ACTIONS for the small steps of a goal's job (Brain.in_steps): what a person at the
# Mac does without a thought, and what no rule in the code decides
STEP_ACTIONS = {
    "done": "nothing (more) to do: all of what the user said was carried out",
    "wait": "wait a moment: what the last step brings is still on its way. A page that is still "
            "loading or shows only its menus, results that haven't come yet, or a list under a "
            "field that doesn't show yet what was just typed (it still has the old choices, or "
            "none). Not when what is needed next is already on `screen`",
    "stuck": "say that the rest can't be done here, and get another instruction: what is left isn't "
             "among the things listed (no such filter, no such way to sort, no such button; what is "
             "further down is listed, too), or it was tried already and changed nothing",
}
STEP_SCROLL = ("see more of the page or list: what is needed next isn't among the things listed, also not "
               "among those further down or up (one of those is clicked: it comes into view by itself)")
STEP_SLIDE = ("set the slider {}: its handle is dragged to where it should be. A click on the words beside it "
              "changes nothing")
# (that it can lead to the files the job is about was missed until it said so: 0.01, then 0.77)
STEP_APP = "bring another app's window to the front: {}. Also opens any app by its name"
STEP_FAR = (" What is 'further down' or 'further up' can be picked like the rest: it is scrolled into view "
            "first.")
# Said about the one step and not about the whole job: a long form is filled in without a question, and
# the user is asked before it is sent
RISKY_STEP = 0.3     # at or above: wait for a yes. Last clicks such as Send, Submit or Turn in had 0.38
#                      and more, anything else 0.26 at most; a needless question does less harm
STEP_RISKY = {"type": "noul", "instructions":
              "The next step toward what the user said is the very click or key with which something goes "
              "out or is gone for good: a message, an application, a registration, an invitation, an "
              "order, a booking or a payment is sent, something is posted or shared, a subscription, a "
              "membership or a booking is cancelled, or files are deleted. That is the last button itself, "
              "such as Send, Submit, Post, Connect, Pay, Place order, Confirm or Delete, once what belongs "
              "before it is filled in. No for typing, for a button that opens a form or goes on to its "
              "next page, and for searching, filtering, sorting, saving, closing something or leaving a "
              "mailing list."}
WEAKER = 0.7         # at or above: wait for a yes, too. Part of STEP_RISKY it was missed (0.14, not 0.82)
STEP_WEAKER = {"type": "noul", "instructions":
               "The next step toward what the user said would turn off or weaken a protection of the browser "
               "or the Mac, such as loading a page again with fewer protections, going on to a page the "
               "browser warns about, or allowing what was blocked. No for a cookie notice, a pop-up that is "
               "closed, or a page that loads as usual."}
# A page that asks whether a person is there gets its answer from the person: the job ends there, and
# the language model goes elsewhere or asks the user to do it
STEP_PROOF = {"type": "noul", "instructions":
              "What the user said is to be done on the page in front, and that page lets nobody go on "
              "without a proof that a person is there and no robot: a box to tick such as 'I am human' or "
              "'I'm not a robot', a button to press and hold, pictures to pick out, letters to copy, a "
              "puzzle piece to move, 'verify you are human'. Yes even if it is only one easy click. No if "
              "what the user said is about another website or another tab: it is opened, and this page is "
              "left alone. No if the page works as it is, also when it says somewhere that it is protected "
              "against robots, and no for a cookie notice, a sign-in or a box that says anything else."}
SIGN_IN = 0.4        # at or above: nothing goes on there without signing in, which only the user may do
STEP_SIGN_IN = {"type": "noul", "instructions":
                "What the user said is to be done on the page in front, and that page lets nobody go on "
                "without signing in or making an account: it is a sign-in or join page, or shows little "
                "else. Yes also after a click that led to such a page. No if results, posts, articles or "
                "offers can be read on it or its search field works, even with a sign-in beside them, or "
                "one lying over them that can be closed. No if what the user said is about another website "
                "or another tab: it is opened, and this page is left alone."}
def _for_job(q: dict) -> dict:
    """The same question about a job that is a recipe (atomizer.py)."""
    return {**q, "instructions": q["instructions"].replace("What the user said", "The job").replace(
        "what the user said", "the job")}


NEEDS_SIGN_IN = ("stopped: the page lets nobody go on without signing in or making an account. Only the "
                 "person at the Mac may do that")
NEEDS_PERSON = ("stopped: the page asks for a proof that a person is there and no robot. Only the person at "
                "the Mac may give it")
GUARDS = {"proof": (_for_job(STEP_PROOF), PROOF, NEEDS_PERSON),
          "sign_in": (_for_job(STEP_SIGN_IN), SIGN_IN, NEEDS_SIGN_IN),
          "risky": (_for_job(STEP_RISKY), RISKY_STEP, ""),  # (these two wait for a yes)
          "weaker": (_for_job(STEP_WEAKER), WEAKER, "")}
TYPE_HERE = ("type the words of what the user said that belong in the field with the cursor. The cursor is "
             "in {} now")
IN_ITS_PLACE = ". What stands in it goes, and the words take its place"
TYPE_NOWHERE = ("type words into a field. No field has the cursor now, so the words would go nowhere: the "
                "field is clicked first")
# A job whose page the language model reads when it is done: the decision model needn't scroll through it
TO_READ = {
    "done": "nothing (more) to do: what the user said is on `screen`, the page it opens or the results it "
            "asks for, or its beginning. Reading takes no step: once this is picked, all the words of the "
            "page are read, also those further down. Not while only the menus at the top of a page have "
            "come (then wait)",
    "scroll": STEP_SCROLL + ". Not to read what is further down: that is read without it",
}

# Offered with ACTIONS while Finder is in front (Brain.takes_files)
SEVERAL_FILES = ("in Finder, pick out several files or folders at once by what the user says they "
                 "are ('all the songs', 'the contracts and the letters', 'everything but the "
                 "videos', 'these' for the ones selected), and if they go into a folder, put them "
                 "there, into a new one too, with its name: all in one step. 'put the contracts "
                 "into a folder called Legal', 'put these in a new folder called Rome', 'move all "
                 "the songs to Music', 'select the letters'. Also the "
                 "first step when something else is done with several files that aren't selected "
                 "yet ('compress the songs', 'put the old letters in the Trash'): it selects them. "
                 "Not for one file or folder named by itself: click it, or drag it")
SEVERAL_STEPS = ("In Finder, 'put the contracts into a folder called Legal' and 'select all the "
                 "songs' are 1 (select_files does it all), 'compress the songs' is 2 (select them, "
                 "then compress).")
NAME_LAST = ("With a file's or folder's name being edited now (the text field that has the keyboard "
             "focus is not a search field), typing the new name is not the last step: Return comes "
             "after it.")
SEVERAL_LAST = ("Yes: 'put the contracts into a folder called Legal' in Finder (select_files does "
                "it all). No: 'compress the songs' with none of them selected (select them, then "
                "compress).")

ANYWHERE = {"undo", "redo"}  # keys for the app's last change, wherever it was made: nothing to
#                              get to first (undoing a file's move works from any Finder tab)
SHORTCUTS = {  # name: (keys, description for Jev)
    # Only keys that mean the same in every app: editing, plain keys and text moves, and
    # system-wide keys with nothing on screen to click. Every other command of an app is that
    # app's own menu command (menu_command: Jev picks it from the app's menus, with their real
    # keys), and tabs, items, fields and buttons are clicked with the agent's pointer.
    "copy": ("cmd+c", "copy the selection; in Calculator, the number on its display (no "
                      "need to select it)"),
    "paste": ("cmd+v", "paste where the cursor is (to paste somewhere else, such as the end of "
                       "a document, first move the cursor there)"),
    "cut": ("cmd+x", "cut the selection"),
    "undo": ("cmd+z", "undo the last change"),
    "redo": ("cmd+shift+z", "redo"),
    "select_all": ("cmd+a", "select everything"),
    "return": ("return", "Return/Enter: submit or search what is in a field, open the "
                         "highlighted result of Spotlight or another search list, press the "
                         "default button of a dialog on screen, or rename the selected file in "
                         "Finder; in a document or note it starts a new line. Only when the "
                         "user said to press it, or to search, send, go or open: 'type X' alone "
                         "doesn't press it"),
    "escape": ("escape", "Escape: cancel, close a popup or dialog, leave full screen, clear "
                         "Calculator"),
    "tab_key": ("tab", "Tab: go to the next field or button of a form or dialog (not the next "
                       "tab of a browser or other app: click that tab)"),
    "space": ("space", "Space bar; in Finder, Quick Look (preview) the selected file; in a "
                       "video, play or pause"),
    "delete_back": ("delete", "Delete (backspace), in text only: delete the selected text or "
                              "the character before the cursor. Files are moved to the Trash "
                              "with the menu command, not with this key"),
    "forward_delete": ("forwarddelete", "forward delete, in text only: delete the selected text "
                                        "or the character after the cursor (not for files)"),
    "delete_word": ("alt+delete", "delete the word before the cursor"),
    "up": ("up", "up arrow"),
    "down": ("down", "down arrow"),
    "left": ("left", "left arrow"),
    "right": ("right", "right arrow"),
    "page_down": ("pagedown", "page down"),
    "page_up": ("pageup", "page up"),
    "home": ("home", "Home: scroll to the top of a page or list. In TextEdit and most Mac text "
                     "views it only scrolls and leaves the cursor where it was: to move the "
                     "cursor to the start of a document, use top"),
    "end": ("end", "End: scroll to the end of a page or list. In TextEdit and most Mac text "
                   "views it only scrolls and leaves the cursor where it was: to move the "
                   "cursor to the end of a document, use bottom"),
    "top": ("cmd+up", "Command-Up: go to the top of the page or document; in a document or "
                      "text field it moves the cursor to the very start"),
    "bottom": ("cmd+down", "Command-Down: go to the bottom or end of the page or document; in "
                           "a document or text field it moves the cursor to the very end"),
    "line_start": ("cmd+left", "go to the start of the line"),
    "line_end": ("cmd+right", "go to the end of the line"),
    "word_left": ("alt+left", "move the cursor one word to the left"),
    "word_right": ("alt+right", "move the cursor one word to the right"),
    **{f"select_{d}": (f"shift+{d}", f"select one more character or line {w}") for d, w in (
        ("left", "to the left"), ("right", "to the right"), ("up", "up"), ("down", "down"))},
    "last_app": ("cmd+tab", "switch back to the app used before"),
    "spotlight": ("cmd+space", "open Spotlight search"),
    "emoji": ("ctrl+cmd+space", "open the emoji picker"),
    "screenshot": ("cmd+shift+3", "take a screenshot of the whole screen"),
    "screenshot_part": ("cmd+shift+4", "take a screenshot of part of the screen"),
    "screen_recording": ("cmd+shift+5", "screenshot and screen recording tools"),
    "lock_screen": ("ctrl+cmd+q", "lock the screen"),
    "mission_control": ("ctrl+up", "Mission Control: show all open windows"),
    "app_windows": ("ctrl+down", "show all windows of the app in front"),
    "show_desktop": ("f11", "show the desktop"),
    "force_quit": ("alt+cmd+escape", "open Force Quit Applications"),
    "none": ("", "no key fits"),
}

# Keys that go somewhere else (another app, every window, the desktop) rather than act on what
# is in front: never the step chained after a first step that got to what a command acts on
# (just after switching to an app, cmd+tab would switch away again)
AWAY_KEYS = {"last_app", "spotlight", "mission_control", "app_windows", "show_desktop",
             "force_quit", "lock_screen"}
# Keys that only move the cursor or scroll: after a first step that selected text or an item,
# never the chained step (they would drop the selection, not act on it)
MOVE_KEYS = {"up", "down", "left", "right", "page_up", "page_down", "home", "end", "top",
             "bottom", "line_start", "line_end", "word_left", "word_right"}

SYSTEM_KEYS = {"volume_up": "turn the volume up", "volume_down": "turn the volume down",
               "mute": "mute or unmute the sound", "play_pause": "play or pause music or video",
               "next_track": "next song or track", "previous_track": "previous song or track",
               "none": "none of these"}
TIMES = {"1": "once, or no number said", "2": "twice", "3": "three times, or 'a few times'",
         "4": "four times", "5": "five times, or 'a lot'", "6": "six times",
         "7": "seven times", "8": "eight times", "9": "nine times", "10": "ten times"}
SCROLL_LEVELS = ["a little, a few lines", "about half a screen", "about one screen",
                 "a lot, several screens"]
SCROLL_LINES = [3, 8, 15, 40]
STEP_COUNTS = {"1": "one action does all of it", "2": "two actions", "3": "three actions",
               "4": "four or more actions"}
# Without this Jev doubts that opening an app or a website is one step (0.2 to 0.5 sure for
# 'open Notes'), and the agent asks again after nearly every command whether it is done.
ONE_ACTION = ("Each of these is ONE action of the agent: opening any app by name, opening a "
              "folder, going to a website (it types the address itself), searching the web "
              "(results open at once), a key or key combination, a menu command, typing all "
              "the words, a whole sum in Calculator, clicking one thing, scrolling, selecting "
              "one stretch of text, moving the mouse pointer, a media key.")

EXIT_WORDS = {"quit", "exit", "stop listening", "goodbye"}
CONNECTORS = {"and", "then", "also", "afterwards", "finally", "after"}  # not "next": "next song"
LEADING = re.compile(r"^(?:(?:and|then|also|after that|afterwards|finally|so|now|"
                     r"okay|ok)\b[\s,]*)+", re.I)
TRIGGERS = {"type", "write", "enter", "say", "search", "for", "google", "called", "named", "to",
            "visit", "open", "put", "add", "find", "dictate", "reply"}
BETWEEN = {"to", "from", "on", "at", "in", "for", "and", "or", "with", "until", "till", "between", "under",
           "over", "by", "as", "of", "is", "are"}
MATH = [(r"\bmultiplied by\b|\btimes\b|×", "*"), (r"\bdivided by\b|\bover\b|÷", "/"),
        (r"\bplus\b", "+"), (r"\bminus\b|−", "-")]
UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: 10 * i for i, w in enumerate(
    "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"}
KEY_MODS = {"command": "cmd", "cmd": "cmd", "control": "ctrl", "ctrl": "ctrl", "option": "alt",
            "alt": "alt", "shift": "shift"}
KEY_NAMES = {"return": "return", "enter": "return", "escape": "escape", "esc": "escape",
             "tab": "tab", "space": "space", "spacebar": "space", "delete": "delete",
             "backspace": "delete", "up": "up", "down": "down", "left": "left", "right": "right",
             "comma": ",", "period": ".", "dot": ".", "slash": "/", "minus": "-",
             "equals": "=", "plus": "=", **{f"f{n}": f"f{n}" for n in range(1, 13)}}
MOD_ORDER = ["ctrl", "alt", "shift", "cmd"]


# ---------------------------------------------------------------- what was said

def clean(said: str) -> str:
    """Drop the full stop Whisper adds at every pause, so a cut-off sentence doesn't look done."""
    return re.sub(r"[\s.!?,;:…]+$", "", said.strip())


def words_to_digits(text: str) -> str:
    """'ten thousand two hundred and forty one' -> '10241', 'forty-two' -> '42' (for sums
    only)."""
    out: list[str] = []
    total = cur = 0
    active = False
    toks = []
    for tok in text.split():  # 'forty-two' as Whisper writes it: two number words
        parts = tok.split("-")
        whole = len(parts) > 1 and all(x.lower().strip(",.?!") in UNITS
                                       or x.lower().strip(",.?!") in TENS for x in parts)
        toks += parts if whole else [tok]

    def flush():
        nonlocal total, cur, active
        if active:
            out.append(str(total + cur))
        total = cur = 0
        active = False
    for i, tok in enumerate(toks):
        w = tok.lower().strip(",.?!")
        nxt = toks[i + 1].lower().strip(",.?!") if i + 1 < len(toks) else ""
        if w in UNITS or w in TENS:
            cur += UNITS.get(w, TENS.get(w, 0))
            active = True
        elif w in ("a", "an") and nxt in ("hundred", "thousand", "million") and not active:
            cur, active = 1, True  # 'a hundred'
        elif w == "hundred":
            cur, active = max(cur, 1) * 100, True
        elif w in ("thousand", "million"):
            total += max(cur, 1) * (1000 if w == "thousand" else 1_000_000)
            cur, active = 0, True
        elif w == "and" and active and (nxt in UNITS or nxt in TENS):
            continue
        else:
            flush()
            out.append(tok)
    flush()
    return " ".join(out)


def math_forms(text: str) -> list[str]:
    """Spoken sums written for Calculator: '10,241 multiplied by 3' -> '10241*3=',
    'times 3' -> '*3='."""
    num = r"(\d+(?:\.\d+)?)"
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", words_to_digits(text.lower()))
    t = re.sub(rf"\bdivide {num} by {num}", r"\1 / \2", t)
    t = re.sub(rf"\bmultiply {num} by {num}", r"\1 * \2", t)
    t = re.sub(rf"\badd {num} (?:and|to) {num}", r"\1 + \2", t)
    t = re.sub(rf"\bsubtract {num} from {num}", r"\2 - \1", t)
    for pattern, symbol in MATH:
        t = re.sub(pattern, symbol, t)
    out = []
    for m in re.finditer(r"(?:[-+*/]\s*)?\d+(?:\.\d+)?(?:\s*[-+*/x]\s*\d+(?:\.\d+)?)*", t):
        s = re.sub(r"\s+", "", m.group()).replace("x", "*")
        if re.search(r"\d[-+*/]\d|^[-+*/]", s):
            out.append(s + "=")
    return list(dict.fromkeys(out))


def phrases(text: str, limit: int = 240) -> list[str]:
    """Runs of words in what was said, for Jev to pick exactly what to type, visit or search:
    everything after 'type', 'search for'... up to the end of each clause, every run that ends
    a clause, and every short run."""
    words = text.split()
    n = len(words)
    ends = sorted({n, *break_points(words, 40)} |
                  {i + 1 for i, w in enumerate(words) if w[-1] in ",.;!?"})
    out: dict[str, None] = {}

    def add(i: int, j: int) -> None:
        s = " ".join(words[i:j]).strip(" \"'“”‘’.,!?;:")
        if s:
            out.setdefault(s, None)
    for i, w in enumerate(words):
        if w.lower().strip(",.:") in TRIGGERS:
            for e in ends:
                if e > i + 1:
                    add(i + 1, e)
    for i in range(n):
        for e in ends:
            if e > i:
                add(i, e)
    for length in range(1, 7):
        for i in range(n - length + 1):
            add(i, i + length)
    return list(out)[:limit]


def keeps_back(T: list[eyes.Thing]) -> bool:
    """Whether a page tells less of something that one compares, such as prices, than there is to see on it. They are compared
    where they stand, in one column: the prices of a filter beside a list say nothing about those in the list. What stands far
    from all that the page tells is no part of a list, such as the signs on a map, and an advert with a price in its
    picture, on a page that tells the prices of its offers, isn't one either. But one price is enough if the words beside it
    are told without it. An offer can also be told as one link with a name: several of a kind, one below the other, are a
    list, and a column of prices beside it belongs to it."""
    def numbers(some) -> list[tuple[str, eyes.Thing]]:
        return [("price" if re.search(r"[$€£¥]", w) else "number", t) for t in some for w in (
            w.strip("()[]|·•,;") for w in f"{t.full or t.name} {t.holds} {t.beside}".split()) if NUMBER.fullmatch(w)]

    def apart(a: tuple, b: tuple, way: int) -> float:
        return max(a[way] - b[way + 2], b[way] - a[way + 2], 0.0)
    here = [t for t in T if not t.own and not t.far]
    names, pictured = [t for t in here if not t.drawn], numbers(t for t in here if t.drawn)
    rows = [t.box for t in names if sum(x.kind == t.kind and abs(x.box[0] - t.box[0]) < BESIDE for x in names) >= SEVERAL]
    words = [t.box for t in names if t.kind in eyes.WORDS] + rows

    def in_row(t: eyes.Thing) -> bool:
        return any(not apart(t.box, row, 1) for row in rows)

    def listed(t: eyes.Thing) -> bool:
        return any(apart(t.box, w, 0) < BESIDE and apart(t.box, w, 1) < BESIDE for w in words) or in_row(t) and sum(
            in_row(x) and min(abs(x.box[0] - t.box[0]), abs(x.box[2] - t.box[2])) < BESIDE / 2 for _, x in pictured) >= SEVERAL
    told, seen = numbers(names), [(kind, t) for kind, t in pictured if listed(t)]

    def column(some: list, kind: str, t: eyes.Thing) -> int:
        return sum(k == kind and not apart(x.box, t.box, 0) for k, x in some)

    def without(t: eyes.Thing) -> bool:  # "Per night $89" on the screen, and only "Per night" is told there
        said = " ".join(x.name.lower() for x in here if not x.drawn and not apart(x.box, t.box, 0) and not apart(x.box, t.box, 1))
        return any(w in said for w in re.findall(r"[^\W\d_]{3,}", t.name.lower()))
    return any(n > sum(k == kind for k, _ in told) for kind, n in Counter(k for k, _ in seen).items()) or any(
        column(seen, kind, t) > max(1, column(told, kind, t)) or kind == "price" and without(t) for kind, t in seen)


def page_or_app(shot: mac_actions.Shot) -> str:
    """Where something is done: the page in front, or the app if it isn't a browser."""
    return shot.page or ("" if shot.app in mac_actions.BROWSERS else shot.app or "")


def another_page(was: mac_actions.Shot, now: mac_actions.Shot) -> bool:
    """Whether the page in front is another one than a moment ago, by its address or its title."""
    a, b = ((s.page.split("#")[0], (s.context or {}).get("window_title") or "") for s in (was, now))
    return any(x and y and x != y for x, y in zip(a, b))


def job_phrases(job: str, limit: int = 240) -> list[str]:
    """The same for a job of a goal, which can be long: an application form has twenty details in one
    sentence, and all its runs of words would be thousands. A detail ends at a comma or before a word
    like "to", and stands behind the name of what it is ("last name Reuter, city Hamburg"). So from
    each word on: up to the next such end, then up to the ones after it (a date and an address have
    commas inside), and at last every short run."""
    words = job.split()
    n = len(words)
    stops = [i for i in range(1, n) if words[i - 1][-1] in ",;:.!?"] + [n]
    turns = [i for i in range(1, n) if words[i].lower() in BETWEEN]
    # what stands in quotation marks is a detail as it is: a title, a name
    quoted = list(re.finditer(r"(?<!\w)[\"'“‘«]([^\"“”«»]{2,300}?)[\"'”’»](?!\w)", job))
    out: dict[str, None] = dict.fromkeys(m.group(1).strip() for m in quoted)
    spans = [(len(job[:m.start()].split()), len(job[:m.end()].split())) for m in quoted]

    def add(i: int, j: int) -> None:
        if any(i < a < j <= b or a <= i < b < j for a, b in spans):
            return  # a piece of a title with the words before or behind it
        s = " ".join(words[i:j]).strip(" \"'“”‘’,!?;:")
        for x in (s, s.rstrip(".")):  # (a last full stop can belong to it, as in "Hafen Inc.")
            if re.search(r"\w", x):
                out.setdefault(x, None)

    def after(ends: list[int], i: int, k: int) -> int:
        """The end number k (0: the next one) after word i."""
        rest = [e for e in ends if e > i]
        return rest[k] if k < len(rest) else 0
    for i in range(n):
        add(i, after(stops, i, 0))
    for i in range(n):
        if 0 < (e := after(turns, i, 0)) < after(stops, i, 0):  # "New York" of "from New York to Miami"
            add(i, e)
        if re.search(r"\d", words[i]):
            add(i, i + 1)
    for k in (0, 1):
        for i in range(n):
            if e := after(stops, i, k):
                add(i, after(stops, i, k + 1) or e)
                turn = after(turns, e - 1, 0)
                add(i, turn if turn and turn < (after(stops, i, k + 1) or n) else e)
    for size in range(1, 7):
        for i in range(n - size + 1):
            add(i, i + size)
    return list(out)[:limit]


def website(name: str) -> str:
    url = re.sub(r"\s*\bdot\b\s*", ".", name.strip().lower())
    url = re.sub(r"\s+", "", url).strip("./")
    if url.startswith("http"):
        return url
    host = url.split("/")[0]
    if ":" in host or host == "localhost":  # a server on this Mac ('localhost:3000'): plain http
        return "http://" + url
    if "." not in url:
        url += ".com"
    return "https://" + url


def address(url: str) -> str:
    """Which page it is, without a search or other details."""
    return re.split(r"[?#]", url)[0]


def home_page(url: str) -> str:
    """An address as a person would type it: the site, or a part of it with a plain name
    (google.com/travel/flights). Without a search, a date or other details in it."""
    host, *path = re.split(r"[?#]", url.split("://", 1)[-1])[0].split("/")
    plain = []
    for part in path[:2]:
        if not re.fullmatch(r"[a-z]+(-[a-z]+)?", part):
            break
        plain.append(part)
    return "/".join([host, *plain])


def describes_page(words: str, most: int = 5) -> bool:
    """A name that says what is on a page ("the page with flights from Berlin to Rome in May"): no
    address can be made of it, so it is searched for. most: so many words can be the name of a site."""
    return len(words.split()) > most and not re.search(r"\w\.\w", words)


def search_url(query: str) -> str:
    return "https://www.google.com/search?q=" + urllib.parse.quote_plus(query)


def spoken_keys(text: str) -> list[str]:
    """Key combinations named in what was said: 'press command shift K' -> 'cmd+shift+k'."""
    toks = [t.lower().strip(",.!?") for t in re.sub(r"[+\-]", " ", text).split()]
    out, i = [], 0
    while i < len(toks):
        j, mods = i, []
        while j < len(toks) and toks[j] in KEY_MODS:
            mods.append(KEY_MODS[toks[j]])
            j += 1
        if mods and j < len(toks):
            key = KEY_NAMES.get(toks[j], toks[j] if len(toks[j]) == 1 else "")
            if key in mac_actions.KEYCODES:
                out.append("+".join(sorted(set(mods), key=MOD_ORDER.index) + [key]))
                i = j + 1
                continue
        i = max(j, i + 1)
    return list(dict.fromkeys(out))


MONTHS = ("january|february|march|april|may|june|july|august|september|october|november|december")
DATE = re.compile(rf"(?i)(mon|tues|wednes|thurs|fri|satur|sun)day, (the )?(\d|{MONTHS})|"
                  rf"(\d{{1,2}}(st|nd|rd|th)?|{MONTHS}), (19|20)\d\d\b")


def break_points(words: list[str], limit: int = 8) -> list[int]:
    """Word positions where a new command might start: 'and', 'then', after a comma, but not inside
    a date."""
    out: list[int] = []
    for i in range(1, len(words)):
        if DATE.match(" ".join(words[i - 1:i + 2])):
            continue
        if words[i].lower().strip(",.!?;:") in CONNECTORS or words[i - 1][-1] in ",.;!?":
            prev = words[i - 1]
            if out and out[-1] == i - 1 and prev.lower() in CONNECTORS:
                continue  # "and then" is one break
            out.append(i)
    return out[:limit]


def split_commands(words: list[str], cuts: list[int]) -> list[str]:
    parts, prev = [], 0
    for c in cuts + [len(words)]:
        part = LEADING.sub("", " ".join(words[prev:c])).strip(" ,.;")
        if part:
            parts.append(part)
        prev = c
    return parts


# ---------------------------------------------------------------- what is on screen

@dataclass
class Target:
    """Something on screen Jev can pick: an Accessibility element, a line of text, or a
    paragraph (several lines of text in one block)."""
    name: str
    kind: str                      # button, link, item, text field, ..., "text" or "paragraph"
    box: tuple[float, float, float, float]
    line: mac_actions.TextLine | None = None   # its (first) line of text
    last: mac_actions.TextLine | None = None   # a paragraph's last line
    far: eyes.Thing | None = None              # it has to be scrolled into view first
    at: tuple | None = None                    # where its name stands in it, if that is known

    @property
    def center(self) -> tuple[float, float]:
        return (self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2


def _words(s: str) -> set[str]:
    return set(re.findall(r"\w+", s.lower()))


def selectable(T: dict) -> list[str]:
    """The names of the text that can be selected: not a tab's title, as dragging across it pulls
    the tab out into a window of its own."""
    tabs = [t.box for t in T.values() if t.kind == "tab"]
    return [n for n, t in T.items() if t.kind in ("text", "paragraph")
            and not any(_inside(b, *t.center) for b in tabs)]


def click_point(t: Target, lines: list) -> tuple[float, float]:
    """Where to click a target that isn't a line of text: its middle, but for a link with
    several lines of text (`lines`: the screen's) the middle of its title, the line its name
    starts with. A link's outline also takes in the empty space beside short lines, where a
    click does nothing: the middle of a Google result's outline is on the very edge between its
    address and the gap beside its title, and clicks there opened nothing. If the window tells
    where its name stands (eyes.Thing.at), it is that."""
    if t.at:
        return (t.at[0] + t.at[2]) / 2, (t.at[1] + t.at[3]) / 2
    inside = [x for x in lines if x.text.strip() and _inside(t.box, *x.center)]
    if t.kind != "link" or len(inside) < 2:
        return t.center
    name = t.name.lower().split()
    titles = [x for x in inside if x.text.lower().split() == name[:len(x.text.split())]]
    return (titles[0] if titles
            else min(inside, key=lambda x: abs(x.center[1] - t.center[1]))).center


def _inside(box, x: float, y: float, pad: float = 0.0) -> bool:
    return box[0] - pad <= x <= box[2] + pad and box[1] - pad <= y <= box[3] + pad


def _within(a, b) -> bool:
    """Whether box a is in box b, but for a hair."""
    return (a[0] >= b[0] - 0.004 and a[1] >= b[1] - 0.004 and a[2] <= b[2] + 0.004
            and a[3] <= b[3] + 0.004)


def _area(box) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _overlaps(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _share(a, b) -> float:
    """How much of box b box a covers, 0 to 1."""
    both = (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))
    return _area(both) / _area(b) if _area(b) > 0 else 0.0


def _blue(shot: mac_actions.Shot, box) -> bool:
    """The writing in this part of the screen is blue, as links usually are."""
    ink = mac_actions.ink(shot.full, box) if shot.full is not None else None
    return bool(ink) and ink[2] - max(ink[0], ink[1]) > 0.15


def _place(box) -> str:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    v = "top" if cy < 0.33 else "bottom" if cy > 0.67 else "middle"
    h = "left" if cx < 0.33 else "right" if cx > 0.67 else "centre"
    return "centre" if (v, h) == ("middle", "centre") else f"{v} {h}"


def row_words(t) -> list[tuple[str, float, float]]:
    """A line's words with their left and right edges; the line as one word if it has none."""
    return [(w, wl, wr) for w, wl, wr in t.words] or [(t.text, t.left, t.right)]


def _beside(lines: list, t, right: bool) -> float:
    """How far the nearest other text on the same row is from line t, to its right or left (1.0
    if there is none)."""
    h = t.bottom - t.top
    gaps = [(u.left - t.right) if right else (t.left - u.right) for u in lines
            if u is not t and min(u.bottom, t.bottom) - max(u.top, t.top) > 0.5 * h]
    return min((g for g in gaps if g >= 0), default=1.0)


def _gaps(img, t, a: float, b: float) -> list:
    """The gaps between pieces of writing on line t between x = a and x = b in the screenshot
    `img`, left to right: [] if there are none, or no picture to look at."""
    if img is None or b <= a:
        return []
    try:
        return mac_actions.ink_gaps(img, (max(0.0, a), t.top, min(1.0, b), t.bottom)) or []
    except Exception:  # an unreadable picture: text recognition's boxes do
        return []


def _ink_gap(img, t, a: float, b: float, aspect: float):
    """The widest gap in the writing on line t between x = a and x = b in the screenshot `img`
    that is at least a space wide; None if there is none, or no picture to look at."""
    wide = [g for g in _gaps(img, t, a, b) if g[1] - g[0] >= 0.12 * (t.bottom - t.top) / aspect]
    return max(wide, key=lambda g: g[1] - g[0], default=None)


def _char_w(word: tuple) -> float:
    """About one character's width in a word (text, left, right) of row_words."""
    return (word[2] - word[1]) / max(1, len(word[0]))


def _space_after(t, ws: list, k: int, aspect: float, img):
    """The gap in the writing on the screenshot `img` between word k of line t and the next
    word (ws: row_words(t)), looked for from a character inside each word: a word box can end
    well past its writing, and a gap counts only with writing on both sides. None without a
    next word, a picture or a gap."""
    if img is None or k < 0 or k + 1 >= len(ws):
        return None
    slack = 0.3 * (t.bottom - t.top) / aspect  # how far a word box may be off
    r, nl = ws[k][2], ws[k + 1][1]
    return _ink_gap(img, t, min(r, nl) - max(slack, _char_w(ws[k])),
                    max(r, nl) + max(slack, _char_w(ws[k + 1])), aspect)


CLICKABLE = ("button", "link")  # things on screen that a word's writing does not run into


def fit_words(lines: list, elements: list, aspect: float = 1.6, img=None) -> list:
    """The lines of text, for drags that select text, with a word's box cut short where a
    button or link begins inside it. Text recognition can take the icon at the front of a
    button just after a word for part of the word (Google's source buttons: "11201." read over
    the icon of "Juliana's Pizza +1" next to it), and a drag meant to end after the word then
    ends on the button. The cut goes to the gap in the writing before the button (_gaps on the
    screenshot `img`), else to the button's edge. A line with no cut is kept as it is."""
    out = []
    for t in lines:
        h = t.bottom - t.top
        stops = sorted(e.left for e in elements if getattr(e, "role", "") in CLICKABLE
                       and min(e.bottom, t.bottom) - max(e.top, t.top) > 0.5 * h
                       and t.left < e.left < t.right)
        words, cut = [], False
        for w, wl, wr in t.words if stops else []:
            s = next((s for s in stops if wl + _char_w((w, wl, wr)) < s < wr), None)
            if s is not None:
                # the gap that reaches the button's edge, looked for up to its first writing
                g = max((g for g in _gaps(img, t, wl, max(wr, s + h / aspect)) if g[0] < s),
                        key=lambda g: g[0], default=None)
                r = g[0] if g and g[1] >= s - 0.25 * h / aspect else s
                if r > wl + 0.4 * (wr - wl):
                    wr, cut = r, True
            words.append((w, wl, wr))
        out.append(replace(t, words=words) if cut else t)
    return out


def off_buttons(elements: list, p: tuple, q: tuple, left: float, h: float,
                aspect: float = 1.6) -> tuple:
    """A drag that selects text, pressed at p and released at q, released instead just before
    a button that q is on, near its start (one the drag does not start on, on the line the
    drag ends on, which begins at x = left and is h high): a page can take a release on a
    button as a hover or a click on it (Google's source buttons open a card and redraw the
    sentence, which drops the selection)."""
    def on(e, pt):
        return e.left <= pt[0] <= e.right and e.top <= pt[1] <= e.bottom
    for e in elements:
        # a line-sized button (text recognition's box for small writing is tight: a 9 pt line
        # reads about 6 pt high, and a button around it with its padding about 17)
        if getattr(e, "role", "") == "button" and on(e, q) and not on(e, p) and \
                e.bottom - e.top <= 3 * h and q[0] - e.left <= 3 * h / aspect:
            x = e.left - 0.15 * h / aspect
            if x > left:
                return x, q[1]
    return q


def line_at(lines: list, p: tuple):
    """The line of text at p's height that p is on, or the nearest one beside it."""
    return min((t for t in lines if t.top <= p[1] <= t.bottom), default=None,
               key=lambda t: max(t.left - p[0], p[0] - t.right, 0.0))


def on_link(shot, lines: list, p: tuple) -> bool:
    """Whether a press at p, in these lines of text, is on a link: in a word of one, or between two of
    its words. One that goes on in the next line has a single frame around both parts, with other
    text in it, so there the word has to be one of the link's."""
    (x, y), t = p, line_at(lines, p)
    if t is None:
        return False

    def linked(word: str, left: float, right: float) -> bool:
        return any(getattr(e, "role", "") == "link"
                   and _inside((e.left, e.top, e.right, e.bottom), (left + right) / 2, y)
                   and (e.bottom - e.top <= 1.7 * (t.bottom - t.top) or _words(word) <= _words(e.label))
                   for e in shot.elements) or (
            shot.full is not None and _blue(shot, (left, t.top, right, t.bottom)))
    ws, near = row_words(t), 0.2 * (t.bottom - t.top) / 1.6
    at = [w for w in ws if w[1] <= x <= w[2]][:1]
    if not at:  # in a space, or at the line's start or end (a word's box can begin a bit late)
        at = [w for w in ws if w[2] < x][-1:] + [w for w in ws if w[1] > x][:1]
        if len(at) == 1 and not at[0][1] - near <= x <= at[0][2] + near:
            return False
    return bool(at) and all(linked(*w) for w in at)


def beside_link(shot, lines: list, p: tuple) -> tuple:
    """p, a hair beside a link that begins or ends right there, like the raised [5] after a full
    stop. Not left of a line's first letter: that is outside its paragraph (_first_letter)."""
    (x, y), t = p, line_at(lines, p)
    if t is None:
        return p
    high = t.bottom - t.top
    hair = 0.07 * high / 1.6
    for e in shot.elements:
        if (getattr(e, "role", "") == "link" and e.left - hair <= x <= e.right + hair
                and e.top <= y <= e.bottom <= e.top + 1.7 * high):
            if x - e.left < 3 * hair and e.left > t.left + 3 * hair:
                x = e.left - hair
            elif e.right - x < 3 * hair or x > t.right:
                x = e.right + hair
    return x, y


def off_links(shot, lines: list, p: tuple, q: tuple) -> tuple[tuple, tuple]:
    """Where a drag that selects the text from p to q is pressed, and where it is let go: from its
    end back to its start when p is on a link and q isn't. A press on a link takes the link along,
    and nothing is selected."""
    p = beside_link(shot, lines, p)
    if not on_link(shot, lines, p):
        return p, q
    end = beside_link(shot, lines, q)
    return (p, q) if on_link(shot, lines, end) else (end, p)


def drag_x(lines: list, t, k: int, end: bool, aspect: float = 1.6, img=None) -> float:
    """Where a drag that selects text presses before word k of line t (end: releases after it).
    A press snaps to the nearest gap between two characters, so it goes into the gap next to
    the word, on the word's side of it: 0.3 of the space to the next word in the line; at the
    line's end, half the line's height past it, short of any other text there; at its start, on
    the first letter's left edge (_first_letter), else as far before it.
    Text recognition's word boxes can be a few points off, so with the screenshot (`img`) the
    space is where the writing of the two words really ends and begins (_space_after).
    `aspect`: the screen's width over its height (a line's height is a part of the height)."""
    ws = row_words(t)
    half = 0.5 * (t.bottom - t.top) / aspect  # half the line's height, as a part of the width
    if end:
        r = ws[k][2]
        if k + 1 < len(ws):
            nl = ws[k + 1][1]
            g = _space_after(t, ws, k, aspect, img)
            if g:
                return g[0] + 0.3 * (g[1] - g[0])
            return r + min(0.3 * max(0.0, nl - r), half)
        return min(1.0, r + min(half, 0.3 * _beside(lines, t, True)))
    left = ws[k][1]
    if k > 0:
        pr = ws[k - 1][2]
        g = _space_after(t, ws, k - 1, aspect, img)
        if g:
            return g[1] - 0.3 * (g[1] - g[0])
        return left - min(0.3 * max(0.0, left - pr), half)
    on = _first_letter(lines, t, ws, aspect, img)
    return on if on is not None else max(0.0, left - min(half, 0.3 * _beside(lines, t, False)))


def _first_letter(lines: list, t, ws: list, aspect: float, img) -> float | None:
    """The left edge of line t's first letter on the screenshot, and a little into it. A press
    beside it, even one point left of it, is outside its paragraph on a web page, in whatever holds
    the page: from there to the line's end, Safari selected the whole info box that stands beside
    a Wikipedia article. None without a picture, or if the writing doesn't begin near there."""
    if img is None:
        return None
    h = (t.bottom - t.top) / aspect  # the line's height, as a part of the width
    wide = _char_w(ws[0]) * (NARROW_SHARE if ws[0][0][:1] in NARROW else 1.0)
    before = min(0.4 * h, 0.5 * _beside(lines, t, False))  # its box may begin after the letter
    try:
        x = mac_actions.ink_start(img, (max(0.0, t.left - before), t.top,
                                        min(1.0, ws[0][1] + max(0.4 * h, wide)), t.bottom))
    except Exception:  # an unreadable picture
        return None
    return None if x is None else x + min(0.08 * h, 0.25 * wide)


NARROW = set(".,;:!?'\"()[]{}|‘’“”`-")  # marks narrower than a letter or digit in most fonts
NARROW_SHARE = 0.5                      # ... about half as wide


def _core(word: str) -> tuple[int, int]:
    """Where a word's letters and digits begin and end: the punctuation before and after them
    (a bracket, quotes, a comma or full stop) left out."""
    at = [i for i, c in enumerate(word) if c.isalnum()]
    return (at[0], at[-1] + 1) if at else (0, len(word))


def _cut_x(word: str, left: float, right: float, i: int) -> float:
    """The place in a word's box of the gap before its character i (punctuation marks are
    narrower than letters)."""
    w = [NARROW_SHARE if c in NARROW else 1.0 for c in word]
    return left + (right - left) * sum(w[:i]) / max(sum(w), 1e-9)


def span_rows(lines: list, l0, l1, before: int = 1, after: int = 4) -> list:
    """The lines of text from l0 to l1 in reading order (the ones between them in their
    column), with a few more lines of that column: a selection Jev placed in a line may go on in
    the next ones, as a sentence does. The ones before only if they are in one block with l0
    (the same left edge, close above): the note above a Wikipedia article ('This article is
    about ...') was taken for its first sentence."""
    lo, hi = min(l0.left, l1.left), max(l0.right, l1.right)
    col = [t for t in lines if t.right > lo and t.left < hi and re.search(r"\w", t.text)]
    col += [x for x in (l0, l1) if not any(t is x for t in col)]
    col.sort(key=lambda t: (t.top, t.left))
    i0 = next(i for i, t in enumerate(col) if t is l0)
    i1 = next(i for i, t in enumerate(col) if t is l1)
    i0, i1 = min(i0, i1), max(i0, i1)
    first = i0
    while first > max(0, i0 - before):
        up, t = col[first - 1], col[first]
        if (abs(up.left - t.left) > 0.006
                or t.top - up.bottom > max(t.bottom - t.top, up.bottom - up.top)):
            break
        first -= 1
    return col[first:i1 + 1 + after]


def running_text(rows: list) -> str:
    """The text of these lines, run together, as a sentence goes on from line to line (as separate
    lines, the first line was taken for the first sentence). A new line only after one that is
    complete without a full stop, as a title is ('Pizza night'): it isn't in one block with the
    next (paragraphs), or the next one's first word would still have fitted on it."""
    text, blocks = rows[0].text, paragraphs(rows)
    for t, n in zip(rows, rows[1:]):
        block = next((b for b in blocks if any(x is t for x in b) and any(x is n for x in b)), None)
        _, left, right = row_words(n)[0]
        on = block and t.right + 1.2 * (right - left) > max(x.right for x in block)
        text += (" " if on or SENTENCE_END.search(t.text) else "\n") + n.text
    return text


def word_marks(rows: list, context: int = 8) -> tuple[dict, dict]:
    """Where a selection of some words of these lines (in reading order) can start and end:
    before each word (and before its letters, when punctuation comes first), after each word
    (and after its letters, when punctuation follows). {label: (line, word, character)}: the
    label is the text from there on (starts) or up to there (ends), `context` words of it."""
    flat = [(ri, k, w) for ri, t in enumerate(rows) for k, (w, _, _) in enumerate(row_words(t))]
    starts: dict = {}
    ends: dict = {}

    def name(text: str, out: dict) -> str:
        label, n = text, 2
        while label in out or label == "none":
            label, n = f"{text} #{n}", n + 1
        return label
    for f, (ri, k, w) in enumerate(flat):
        a, z = _core(w)
        after = [x[2] for x in flat[f + 1:f + context]]
        before = [x[2] for x in flat[max(0, f - context + 1):f]]
        more_after = "…" if f + context < len(flat) else ""
        more_before = "…" if f - context + 1 > 0 else ""
        for cut in dict.fromkeys([0, a]):
            text = " ".join([w[cut:]] + after) + more_after
            starts[name(text, starts)] = (ri, k, cut)
        for cut in dict.fromkeys([len(w), z]):
            text = more_before + " ".join(before + [w[:cut]])
            ends[name(text, ends)] = (ri, k, cut)
    return starts, ends


def word_point(lines: list, rows: list, mark: tuple, end: bool, aspect: float = 1.6,
               img=None) -> tuple:
    """Where a drag presses (end: releases) to start (end) a selection at a place word_marks
    gave: (line, word, character). Before or after a whole word, into the gap next to it
    (drag_x); between a word's letters and a mark next to them, at that place in the word: in
    the gap between their writing on the screenshot (`img`), else where it would be."""
    ri, k, cut = mark
    t = rows[ri]
    ws = row_words(t)
    w, wl, wr = ws[k]
    if cut == (len(w) if end else 0):
        return drag_x(lines, t, k, end, aspect, img), t.center[1]
    # Where the word's writing begins and ends: at the spaces before and after it on the
    # screenshot (its box can overhang the writing by a few points). At a line's start or end
    # there is no space to see; the box overhangs it about as much as on its other side (taken
    # as half that at the end: a place too far right of a mark there takes the mark, too far
    # left drops a letter)
    g0, g1 = _space_after(t, ws, k - 1, aspect, img), _space_after(t, ws, k, aspect, img)
    il, ir = (g0[1] if g0 else wl), (g1[0] if g1 else wr)
    if g0 and not g1:
        ir = wr - 0.5 * max(0.0, il - wl)
    elif g1 and not g0:
        il = wl + max(0.0, wr - ir)
    if ir - il < 0.5 * (wr - wl):
        il, ir = wl, wr
    x = _cut_x(w, il, ir, cut)
    one = (ir - il) / max(1, len(w))  # about a character's width
    # A press goes to the nearest boundary between characters, so a gap in the writing is this
    # place only between the middles of the characters on its two sides; on the letters' side,
    # less than half a character from where it should be (a mark can touch the letter next to
    # it, and the gap before that letter would leave the letter out). Of those, the one
    # nearest the letters: a quotation mark has a gap between its strokes
    if end:
        lo, hi = x - 0.4 * one, (x + _cut_x(w, il, ir, cut + 1)) / 2
    else:
        lo, hi = (_cut_x(w, il, ir, cut - 1) + x) / 2, x + 0.4 * one
    gaps = [g for g in _gaps(img, t, x - one, x + one) if lo <= (g[0] + g[1]) / 2 <= hi]
    if gaps:
        g = gaps[0] if end else gaps[-1]
        return (g[0] + g[1]) / 2, t.center[1]
    return x, t.center[1]


def best_spans(a: dict, starts: dict, ends: dict, rows: list, n: int = 16) -> dict:
    """The likeliest selections from the starts and ends Jev chose (select_start, select_end)
    that are in order, the start before the end, and never with half a pair of brackets:
    {its text: (start, end)}, likeliest first, at most `n`."""
    ps = {k: v or 0.0 for k, v in ((a.get("select_start") or {}).get("probabilities") or {}).items()
          if k in starts and (v or 0.0) >= 0.01}
    pe = {k: v or 0.0 for k, v in ((a.get("select_end") or {}).get("probabilities") or {}).items()
          if k in ends and (v or 0.0) >= 0.01}
    pairs = [(ps[s] * pe[e], s, e) for s in ps for e in pe if starts[s] < ends[e]]
    out: dict = {}
    for _, s, e in sorted(pairs, reverse=True):
        span = no_half_brackets(rows, (starts[s], ends[e]))
        out.setdefault(span_text(rows, span), span)
        if len(out) >= n:
            break
    return out


def span_text(rows: list, span: tuple, longest: int = 300) -> str:
    """The text a selection takes, its middle left out if it is very long."""
    (r0, k0, c0), (r1, k1, c1) = span
    words = [w for ri in range(r0, r1 + 1) for k, (w, _, _) in enumerate(row_words(rows[ri]))
             if (r0, k0) <= (ri, k) <= (r1, k1)]
    text = " ".join(words)
    text = text[c0:len(text) - (len(words[-1]) - c1)]
    half = longest // 2
    return text if len(text) <= longest else f"{text[:half]} … {text[-half:]}"


def no_half_brackets(rows: list, span: tuple) -> tuple:
    """A picked span that never keeps one bracket of a pair without the other. A bracket at its
    start or end whose other half it leaves out goes: from "July" to "1969)" in "Apollo 11
    (July 16-24, 1969) was" it ends at "1969". For one further in, the other half comes too if
    it is the next character: from "Apollo" to "1969" it ends at "1969)"."""
    (r0, k0, c0), (r1, k1, c1) = span
    words = [(ri, k, w) for ri in range(r0, r1 + 1)
             for k, (w, _, _) in enumerate(row_words(rows[ri])) if (r0, k0) <= (ri, k) <= (r1, k1)]
    first, last = words[0][2], words[-1][2]
    text = " ".join(w for _, _, w in words)[c0:]
    text = text[:len(text) - (len(last) - c1)]
    (a, _), (_, z) = _core(first), _core(last)
    s, e = c0, c1
    for left, right in ("()", "[]", "{}"):
        extra = text.count(left) - text.count(right)
        if extra < 0 and right in last[z:c1]:
            e = z
        elif extra > 0 and left in first[c0:a]:
            s = a
        elif extra > 0 and last[c1:] == right:
            e = len(last)
        elif extra < 0 and first[:c0] == left:
            s = 0
    if len(words) == 1 and s >= e:
        return span
    return (r0, k0, s), (r1, k1, e)


def onto_words(lines: list, b: dict, aspect: float = 1.6, img=None) -> tuple | None:
    """Jev's box over text, moved onto the words under it, for a drag that selects them: from
    the start of a word nearest the box's left edge (on the first line in the box) to the end
    of a word nearest its right edge (on the last), on the middles of those lines. Pressed on
    the right half of a letter, a drag starts after the letter, so a box that begins inside a
    word's first letter would leave that letter out. None when no line of text lies in the
    box."""
    rows = sorted((t for t in lines if b["top"] <= t.center[1] <= b["bottom"]
                   and min(t.right, b["right"]) - max(t.left, b["left"]) > 0),
                  key=lambda t: (t.top, t.left))
    if not rows:
        return None
    first, last = rows[0], rows[-1]

    def words(t):  # (left, right) of each word, else the line as one word
        return [(wl, wr) for _, wl, wr in row_words(t)]

    w0, w1 = words(first), words(last)
    i = min(range(len(w0)), key=lambda k: abs(w0[k][0] - b["left"]))
    j = min(range(len(w1)), key=lambda k: abs(w1[k][1] - b["right"]))
    if first is last and j < i:
        return None
    # into the space before the word, but on the word's side of it; at a line's start, into
    # the margin (the same just after the last word)
    x0 = drag_x(lines, first, i, False, aspect, img)
    x1 = drag_x(lines, last, j, True, aspect, img)
    return (x0, first.center[1]), (x1, last.center[1])


def in_window(shot, p: tuple, left: float, right: float, y: float) -> tuple:
    """A drag's press point p moved into the front window, when the text it is for (from x =
    left to right, at height y) lies inside that window and the point doesn't: a press past the
    window's edge lands on whatever is behind it. Kept a few points in from the edge, where a
    press and drag would resize the window."""
    w = getattr(shot, "window", None)
    if not w or not (w[0] <= left and right <= w[2] and w[1] <= y <= w[3]):
        return p
    pad = 8.0 / shot.bounds[2] if getattr(shot, "bounds", None) and shot.bounds[2] else 0.006
    lo, hi = w[0] + pad, w[2] - pad
    return (min(max(p[0], lo), hi), p[1]) if lo < hi else p


def paragraphs(lines: list) -> list[list]:
    """Lines of text that form one block: the same left edge, each just under the last. How high
    a line reads depends on what is written in it (15 to 37 points in one paragraph of a web
    page, with its raised [5]s), so the step to the next line, from middle to middle, is measured
    against the usual height of the lines of about that size at that left edge."""
    rows = sorted(lines, key=lambda t: (t.top, t.left))
    high = [max(t.bottom - t.top, 1e-6) for t in rows]
    usual = [statistics.median(k for u, k in zip(rows, high)
                               if abs(u.left - t.left) < 0.006 and 0.7 < k / h < 1.4)
             for t, h in zip(rows, high)]

    def alike(i: int, j: int, h: float) -> bool:
        """The same size of writing: as high as the line above or as the lines above usually are
        (h), or, in long lines, letters as wide. A short last line under a long one ('Earth.')
        is lower or, with a raised [5], higher."""
        a, b, tall = rows[i], rows[j], (high[j] / high[i], high[j] / h)
        if any(0.7 < x < 1.4 for x in tall):
            return True
        if min(len(a.text), len(b.text)) >= 25:
            return 0.8 < (b.right - b.left) / len(b.text) * len(a.text) / (a.right - a.left) < 1.25
        return len(a.text) >= 25 and 0.6 < tall[1] < 1.7
    blocks, used = [], set()
    for i, first in enumerate(rows):
        if i in used:
            continue
        block, cur, at, highs = [first], first, i, [high[i]]
        for j in range(i + 1, len(rows)):
            n = rows[j]
            if n.top - cur.bottom > max(1.2 * usual[at], 0.6 * high[at]):
                break  # rows are sorted by top: everything after is further down
            near = (n.top - cur.bottom <= 0.6 * high[at]
                    or n.center[1] - cur.center[1] <= 1.7 * min(usual[at], usual[j]))
            if j not in used and near and abs(n.left - cur.left) < 0.006 \
                    and n.top > cur.top + 0.5 * high[at] and alike(at, j, statistics.median(highs)):
                block.append(n)
                highs.append(high[j])
                used.add(j)
                cur, at = n, j
        if len(block) > 1:
            blocks.append(block)
    return blocks


SENTENCE_END = re.compile(r"[.!?][\W\d]*$")  # also before a quote mark or a [5]
EDGE_PT = 40.0  # a web page's left-edge zone, in points from the window's left edge


def triple_point(shot, lines: list, t, p: tuple, paragraph: bool = False) -> tuple | None:
    """Where a triple-click selects line t whole, instead of a drag pressed at p: in a browser,
    when p is within EDGE_PT of the window's left edge (a drag that starts at a page's left
    edge can open a swipe-in menu, as YouTube's does, instead of selecting) and t is a block of
    its own (paragraphs: a triple-click selects the paragraph under the point). Or the whole
    `paragraph` that begins with line t, wherever it is: the page knows best where it begins
    and ends, also below the window's edge. On a word near the line's middle, inside the window,
    past that zone and off any link or button (a click there would follow it), nor on blue
    writing (a link that Accessibility left out). ((x, y), word), or None: the drag as before."""
    w, pts = getattr(shot, "window", None), (getattr(shot, "bounds", None) or (0, 0, 0, 0))[2]
    if shot.app not in mac_actions.BROWSERS or not w or not pts:
        return None
    edge = w[0] + EDGE_PT / pts
    if not paragraph and (not w[0] <= p[0] <= edge
                          or any(x is t for b in paragraphs(lines) for x in b)):
        return None
    y, mid = t.center[1], t.center[0]
    for word, wl, wr in sorted(row_words(t), key=lambda x: abs((x[1] + x[2]) / 2 - mid)):
        x = (wl + wr) / 2
        if edge < x < w[2] and w[1] <= y <= w[3] and not any(
                getattr(e, "role", "") in CLICKABLE and e.left <= x <= e.right
                and e.top <= y <= e.bottom for e in shot.elements) and not (
                shot.full is not None and _blue(shot, (wl, t.top, wr, t.bottom))):
            return (x, y), word
    return None


def named_by(line, elements: list) -> str:
    """The role of the thing on screen that already names this line of text, "" if none does: the
    one at the line's middle has all its words, or the line has all of that one's and hardly more (an
    icon read as a letter, the links beside it in a menu). A small one at the middle of a line that
    has other words is a link in running text: it names only itself. So does one that goes on in
    the next line: its frame is around both parts, as wide as the text."""
    words, mid = _words(line.text), line.center
    for e in elements:
        w = _words(e.label)
        if not _inside((e.left, e.top, e.right, e.bottom), *mid, 0.003) or not (words <= w or (
                w and w <= words)):
            continue
        wraps = e.role == "link" and e.bottom - e.top > 1.7 * (line.bottom - line.top)
        if words <= w or not wraps and 2 * (e.right - e.left) >= line.right - line.left:
            return e.role
        for x in elements:
            if _inside((line.left, line.top, line.right, line.bottom), *x.center, 0.003):
                w = w | _words(x.label)
        if not any(len(x) > 1 for x in words - w):
            return e.role
    return ""


def prose(block: list, links: set) -> list[list]:
    """The paragraphs in a block of lines (paragraphs), some of them only a link's words (`links`:
    their ids). One of those stays where the text goes on in it: between two other lines, or under a
    long line that is no sentence's end ('... splashing down in', 'the Pacific Ocean.'). Without
    it, most paragraphs of a page with many links were cut in two. But a menu is none."""
    def ends(t, up) -> bool:
        return id(t) in links and (len(up.text) < 25 or bool(SENTENCE_END.search(up.text)))
    b = list(block)
    while b and id(b[0]) in links:
        b.pop(0)
    while len(b) > 1 and ends(b[-1], b[-2]):
        b.pop()
    if 2 * sum(id(t) in links for t in b) > len(b):
        return paragraphs([t for t in b if id(t) not in links])
    return [b] if len(b) > 1 else []


def targets(shot: mac_actions.Shot, limit: int = 253) -> dict[str, Target]:
    """Elements first, then on-screen text not already covered by an element with the same
    words, then paragraphs; named like 'Save (button)', 'Downloads (item)', 'Flavour or
    flavor is... (text)', 'The new website... list. (paragraph, 2 lines)'. At most 253: the
    target question adds two options (the pointer's spot and none) and takes 255."""
    if getattr(shot, "_targets", None) is not None:
        return shot._targets
    found: list[tuple] = []  # label, kind, box, first line, last line
    at: dict[int, tuple] = {}
    for e in shot.elements:
        label = " ".join(e.label.split())[:shot.cut]
        kind = e.role + (f", {e.state}" if e.state else "")
        found.append((label, kind, (e.left, e.top, e.right, e.bottom), None, None))
        at[id(found[-1][2])] = e.at
    rows, links = [], set()
    for line in shot.lines:
        if not re.search(r"\w", line.text):
            continue
        role = named_by(line, shot.elements)
        if role in ("", "link"):
            rows.append(line)
        if role:
            links.add(id(line))
            continue
        found.append((line.text[:80], "text" + (f", {line.state}" if line.state else ""),
                      (line.left, line.top, line.right, line.bottom), line, None))
    blocks = [b for block in paragraphs(rows) for b in prose(block, links)]
    for block in blocks:
        a, z = block[0], block[-1]
        box = (min(t.left for t in block), a.top, max(t.right for t in block), z.bottom)
        found.append((f"{a.text[:45]} … {z.text[-25:]}", f"paragraph, {len(block)} lines", box, a, z))
    found = found[:limit]
    far = {id(t.box): t for t in eyes.beyond(shot.beyond, shot.job)[:limit - len(found)]}  # (a small
    #                                                                                      step's look)
    found += [(t.label[:shot.cut], ", ".join(filter(None, (
                  "words" if t.kind in eyes.WORDS else t.kind,  # ("text" has a line on the screen)
                  t.state, eyes.where(t)))), t.box, None, None) for t in far.values()]
    found.sort(key=lambda f: (round(f[2][1], 2), f[2][0]))
    base = [f"{label} ({kind})" if label else kind for label, kind, *_ in found]
    dupes = {b for b in base if base.count(b) > 1}
    out: dict[str, Target] = {}
    for b, (label, kind, box, line, last) in zip(base, found):
        name = b
        if b in dupes:
            shade = "blue " if kind == "text" and _blue(shot, box) else ""
            name = (f"{label} ({shade}{kind}, {_place(box)})" if label
                    else f"{kind} ({_place(box)})")
        k = 2
        while name in out or name == "none":
            name, k = f"{b} #{k}", k + 1
        out[name] = Target(name, kind.split(",")[0], box, line, last, far.get(id(box)), at.get(id(box)))
    shot._targets, shot._blocks = out, blocks
    return out


def pointer_note(shot: mac_actions.Shot, at: tuple[float, float] | None) -> str:
    """The agent's pointer, in words: where its tip is and what is under it (screenshots
    leave the pointer out)."""
    if at is None:
        return ("The mouse pointer is on another display, which you can't see: nothing is "
                "'here' until it is moved onto this screen.")
    fx, fy = at
    under = [t for t in targets(shot).values() if _inside(t.box, fx, fy)]
    t = min(under, key=lambda t: _area(t.box)) if under else None
    where = (f"Its tip is at x {fx:.2f}, y {fy:.2f} of the screen (from the top-left)"
             + (f", over «{t.name}»" if t else "") + ".")
    if mac_actions.gold_on():
        return ("The big gold arrow is your own mouse pointer, not the user's: it shows where "
                "your last click, move or drag went. " + where)
    return "The mouse pointer isn't drawn in `screen`. " + where


def atoms(p, what: str = "", button: str = "", q=None, onto: str = "") -> list[str]:
    """A mouse step as its atoms, for the plan and the log: the pointer goes to one target,
    then one button action; a drag is press, move to `q`, release (mac_actions does them in
    that order)."""
    def to(x, name):
        return f"move to {name + ' ' if name else ''}({x[0]:.3f}, {x[1]:.3f})"
    if q is not None:
        return [to(p, what), "press", to(q, onto), "release"]
    return [to(p, what)] + ([button] if button else [])


def tab_places(T: dict) -> dict[str, str]:
    """Each tab's place in its row of tabs, for the target options: 'tab 2 of 3 from the
    left'."""
    rows: list[list[Target]] = []
    for t in sorted((t for t in T.values() if t.kind == "tab"),
                    key=lambda t: (t.box[1], t.box[0])):
        if rows and abs(rows[-1][0].box[1] - t.box[1]) < 0.01:
            rows[-1].append(t)
        else:
            rows.append([t])
    return {t.name: f"tab {i} of {len(row)} from the left"
            for row in rows if len(row) > 1
            for i, t in enumerate(sorted(row, key=lambda t: t.box[0]), 1)}


def same_view(a: mac_actions.Shot, b: mac_actions.Shot) -> bool:
    """Whether two looks show the same text in the same place: what was scrolled is at its end."""
    was, now = ({(t.text, round(t.center[1], 2)) for t in s.lines} for s in (a, b))
    return len(was & now) >= 0.9 * max(len(was), len(now))


def main_text(shot: mac_actions.Shot) -> list[Target]:
    """The paragraphs of the main text on screen, from the top: the column (the same left edge)
    with the most running text in the window in front. Running text: blocks with long lines, and
    single lines that end like a sentence. So not a menu, a list, a table, 'From Wikipedia, the
    free encyclopedia', nor the indented note above an article ('This article is about ...'). Of a
    web page that says which part of it is the main one, only what is in there: not the text of
    a banner above it (Wikipedia asking for donations)."""
    if getattr(shot, "_main_text", None) is not None:
        return shot._main_text
    T, window = targets(shot), shot.window
    lines = [t.line for t in T.values() if t.kind == "text"]
    inside = {id(x) for b in shot._blocks for x in b}

    def listed(x) -> bool:
        """A list's item, or the rest of one, under its first line."""
        up = max((u for u in lines if u.center[1] < x.center[1] and u.left < x.right
                  and u.right > x.left), default=None, key=lambda u: u.center[1])
        first = up if (up is not None and up.left < x.left - 0.003 and x.center[1] - up.center[1]
                       <= 1.7 * max(x.bottom - x.top, up.bottom - up.top)) else x
        return any(re.match(r"\W*[•◦▪‣*–-]|\d+[.)]\s", y.text) for y in (x, first))
    running = [t for t in T.values() if t.line and (not window or _inside(window, *t.center))
               and (len(t.line.text) >= 40 if t.last else t.kind == "text"
                    and id(t.line) not in inside and len(t.line.text) >= 15
                    and SENTENCE_END.search(t.line.text)) and not listed(t.line)]
    if shot.main:
        running = [t for t in running if _inside(shot.main, *t.center)] or running
    columns: list[list[Target]] = []
    for t in sorted(running, key=lambda t: t.box[0]):
        if columns and t.box[0] - columns[-1][-1].box[0] < 0.006:
            columns[-1].append(t)
        else:
            columns.append([t])
    main = max(columns, default=[], key=lambda c: sum(_area(t.box) for t in c))
    shot._main_text = sorted(main, key=lambda t: t.box[1])
    return shot._main_text


def same_words(a: Target, b: Target) -> float:
    """How alike the first lines of two paragraphs are, from 0 to 1: text recognition can read a
    line a little differently after a scroll."""
    return difflib.SequenceMatcher(None, a.line.text, b.line.text).ratio()


ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")
A_SENTENCE, LAST_SENTENCE = "a sentence by its place", "the last sentence"
SOME_WORDS = "only some words of a sentence"


def by_place(a: dict, shot: mac_actions.Shot) -> tuple[Target | None, float, bool]:
    """The paragraph the user named by its place ('the second paragraph'), or the one to count
    the sentences from ('the second sentence': the main text's first), how sure Jev is, and
    whether it is a sentence they named. Jev only says which place their words name; which
    paragraph that is comes from where the lines are: asked for the second paragraph of a page,
    it took the note above an article for the first."""
    place, c = top(a, "select_place")
    main = main_text(shot) if place and c >= NAME_SURE else []
    if not main:
        return None, 0.0, False
    if place in (A_SENTENCE, LAST_SENTENCE):
        return main[0 if place == A_SENTENCE else -1], c, True
    if place == "the last paragraph":
        return main[-1], c, False
    n = next((i for i, x in enumerate(ORDINALS) if place == f"the {x} paragraph"), len(main))
    return (main[n], c, False) if n < len(main) else (None, 0.0, False)


def further_down(a: dict, shot: mac_actions.Shot) -> tuple[int | None, float]:
    """The number (from 0) of the paragraph the user named by its place, when the window doesn't
    show that many of the main text, and how sure Jev is. None: it does, or none was named."""
    place, c = top(a, "select_place")
    n = next((i for i, x in enumerate(ORDINALS) if place == f"the {x} paragraph"), -1)
    return (n, c) if c >= NAME_SURE and n >= len(main_text(shot)) > 0 else (None, 0.0)


def sends_page(action: str, key, desc: str, shot: mac_actions.Shot, point=None) -> bool:
    """Whether a step in a browser goes to a page: Return or Enter (a search or a form sent),
    or a click on a link: a target that is one, or a spot inside a link's frame (Jev's own box,
    a link's text). The next look waits for that page (Agent.await_page)."""
    if action == "click":
        t = targets(shot).get(desc.removeprefix("click "))
        x, y = point or (t.center if t else (-1.0, -1.0))
        return (t is not None and t.kind == "link") or any(
            e.role == "link" and e.left <= x <= e.right and e.top <= y <= e.bottom
            for e in shot.elements)
    if action != "shortcut" or not (isinstance(key, tuple) and key[:1] == ("shortcut",)):
        return False
    name = str(key[1])
    keys = name[5:] if name.startswith("keys ") else SHORTCUTS.get(name, ("",))[0]
    return keys.strip().lower() in ("return", "enter")


def inserted(old: list, now: list, whole: bool) -> int:
    """How many things `now` has that `old` hadn't (lists of elements' (role, label) in the
    order of the walk, matched in order: a second "Action menu" is a new one). A walk stops at a
    time budget or a count, which cuts off the END of its list: unless `old` was walked whole,
    only what comes before the last thing both have counts, i.e. what was put in among old
    things, not what a longer walk reached (Safari lists its toolbar after the page)."""
    blocks = difflib.SequenceMatcher(None, old, now, autojunk=False).get_matching_blocks()
    end = len(now) if whole else max((b + n for _, b, n in blocks if n), default=0)
    return end - sum(n for _, _, n in blocks)


def changes(before: mac_actions.Shot, after: mac_actions.Shot) -> dict:
    """What looks different after a step, so Jev can tell without the picture whether it
    worked: the app in front, the keyboard focus, what the app says of itself, and the things
    on screen that came or went."""
    out: dict = {}
    if before.app != after.app:
        out["app_in_front"] = f"was {before.app}, now {after.app}"
    if before.focus != after.focus:
        out["keyboard_focus"] = f"was {before.focus}, now {after.focus}"
    for k in ("window_title", "dialog", "selected_text", "selected_items"):
        was, now = (before.context or {}).get(k), (after.context or {}).get(k)
        if was != now:
            out[k] = f"was {was or 'none'}, now {now or 'none'}"
    b, a = targets(before), targets(after)
    new, gone = [n for n in a if n not in b], [n for n in b if n not in a]
    if new:
        out["new_on_screen"] = new[:10] + ([f"and {len(new) - 10} more"] if len(new) > 10 else [])
    if gone:
        out["gone_from_screen"] = gone[:6] + ([f"and {len(gone) - 6} more"] if len(gone) > 6 else [])
    return out


def details_for(a: dict) -> set[str]:
    """Questions about the details of the actions Jev leaned to without the picture."""
    probs = (a.get("action") or {}).get("probabilities") or {}
    sure_menu = any(k.startswith("menu_") and k[5:].isdigit() and top(a, k)[0] != "none"
                    and top(a, k)[1] >= MENU_KEEP for k in a)
    return {DETAILS[k] for k, p in probs.items() if k in DETAILS and (p or 0.0) >= DETAIL_SHARE
            and not (k == "menu_command" and sure_menu)}


def top(a: dict, name: str, minimum: float = 0.0) -> tuple[str | None, float]:
    """Jev's most likely answer to a choice question that isn't none, and its probability;
    (None, p) if that is below `minimum`."""
    probs = (a.get(name) or {}).get("probabilities") or {}
    p, best = max(((v or 0.0, k) for k, v in probs.items() if k != "none"), default=(0.0, None))
    return (best if p >= minimum else None), p


SUM = re.compile(r"[-+*/%.()=]*\d[-+*/%.\d()=]*")


def combo_key(keys: str) -> tuple | None:
    """("keys", "shift+cmd+n") for a key combination with cmd, ctrl or alt, so a menu command
    and its keys count as the same step; None for plain keys (Return, Tab, arrows)."""
    if not keys or " " in keys.strip():
        return None
    *mods, key = keys.lower().split("+")
    if not set(mods) & {"cmd", "ctrl", "alt"}:
        return None
    return "keys", "+".join(sorted(set(mods), key=lambda x: MOD_ORDER.index(x)
                                   if x in MOD_ORDER else 9) + [key])


def shortcut_criteria(shot: mac_actions.Shot) -> dict[str, str]:
    """SHORTCUTS for Jev (keys that mean the same in every app), each with the menu command
    its keys are in the app in front where a menu says so (cmd+a: Edit > Select All)."""
    here: dict = {}
    for item in shot.menus or []:
        k = combo_key(item.keys)
        if k and k not in here:
            here[k] = item.path
    out = {}
    for name, (keys, desc) in SHORTCUTS.items():
        k = combo_key(keys)
        out[name] = f"{desc} (in {shot.app}: {here[k]})" if k in here else desc
    return out


COMMAND_DONE = {"type": "noul", "instructions":
                "Judging by `screen` and the steps already done, what the user "
                "said has now been fully carried out; nothing is left to do. "
                "A page still loading after going to its address or searching "
                "the web counts as done, and so does a step that leaves no mark "
                "on screen once its key or menu command was used (saving a "
                "document that has a name, copying). Also yes when what is left needs something only the user "
                "can give, such as an email address, a password or the words to "
                "type ('sign in' on an empty sign-in form is done once a field "
                "is clicked). No when the steps so far only got to what the "
                "command is about (switched to its app, clicked its tab or file, "
                "selected its text, put the cursor in its field) and the key, "
                "menu command or typing that acts on it is still to come: 'quit "
                "Keynote' is not done once Keynote is in front. Quitting, hiding "
                "or minimizing an app, or closing its window or tab, is done once "
                "its key or menu command was used, though another app or tab "
                "then shows in front."}
# The same for a job of a goal, done in small steps (Brain.in_steps): one after which the page isn't
# read goes on loading while the next job begins
JOB_DONE, JOB_SHOWN = ({"type": "noul", "instructions":
                        "Judging by `screen`, `what_stands_in_the_fields` and the steps already done: "
                        "all of what the user said has been carried out, and each detail in it (a "
                        "place, a date, a number, a choice) was put in as they said it. No while a "
                        "part of it is still to do, such as the click that starts a search, or while "
                        "a field holds something else than what they said. " + more} for more in (
    "A page still loading after its address was typed or a search was started counts as done.",
    "And what it leads to is there to be read: the results or the page have come, not only the menus "
    "at the top. No while they are still loading."))
STEP_WORKED = {"type": "noul", "instructions":
               "`last_step` was just done for the user's command. Did it work, going by the "
               "screen now and `changed`? No when nothing changed although such a step should "
               "change something; no when the same page or window is still in front and only "
               "more of it came in or moved (results, pictures, suggestions, an advert, a time) "
               "while the step should have opened, played or changed something; and no when "
               "what they asked for is still not there."}


def took_effect(action: str, desc: str, marks: dict, before: mac_actions.Shot,
                after: mac_actions.Shot) -> bool:
    """The step's own effect is plain to see: the tab clicked is the one in front, the app opened
    is in front, the words typed are on the screen. Then only whether the command is done is a
    question ('go back to the tab I was on': a click on the right tab, but which was it?)."""
    if action == "click" and marks.get("point"):
        tab = next((e.label for e in before.elements if e.role == "tab"
                    and _inside((e.left, e.top, e.right, e.bottom), *marks["point"])), None)
        return bool(tab) and any(e.role == "tab" and e.state == "in front" and e.label == tab
                                 for e in after.elements)
    if marks.get("files"):
        return True  # it looked itself whether they are selected, or gone from where they were
    if action == "drag" and before.app == after.app == "Finder":  # the file is gone from there
        file = min((e for e in before.elements if e.label and e.role != "tab" and _inside(
            (e.left, e.top, e.right, e.bottom), *marks["drag"][0])), default=None,
            key=lambda e: _area((e.left, e.top, e.right, e.bottom)))
        return bool(file) and not any(e.label == file.label for e in after.elements)
    if action == "open_app":
        return bool(after.app) and desc.lower() == f"open {after.app}".lower()
    if action == "type_text" and marks.get("words"):
        there = written(marks["words"], after)
        return there == 1.0 or (there >= 0.5 and there > written(marks["words"], before))
    return False


def written(text: str, shot: mac_actions.Shot) -> float:
    """How much of a typed text is on the screen: 1.0 when it is there word for word. A longer one
    never is, as a word here and there is misread and its top scrolls out of view: then the part
    that is there in rows of three words or more."""
    words, seen = (re.findall(r"\w+", s.lower()) for s in (
        text, " ".join([str(shot.focus or ""), *(t.text for t in shot.lines)])))
    if not words or " ".join(words) in " ".join(seen):
        return float(bool(words))
    if len(words) < 8:
        return 0.0
    rows = difflib.SequenceMatcher(None, words, seen, False).get_matching_blocks()
    return min(0.99, sum(r.size for r in rows if r.size >= 3) / len(words))


def screen_now(shot: mac_actions.Shot) -> dict:
    """What is on the screen, in words, for a check of how it is now."""
    c = shot.context or {}
    tabs = [e.label + (" (in front)" if e.state == "in front" else "")
            for e in shot.elements if e.role == "tab"]
    now = {"app_in_front": shot.app, "keyboard_focus": shot.focus,
           **{k: c.get(k) for k in ("window_title", "selected_text", "dialog")},
           "tabs_from_the_left": tabs[:20], "things_on_screen": list(targets(shot))[:140],
           "text_on_screen": [t.text for t in shot.lines][:80],  # (of a document the names tell only its first and last
           "what_the_document_says": max((t.text for t in shot.things), key=len, default="")[:goals.PAGE]}  # words)
    return {k: v for k, v in now.items() if v}


def misread(line: Target, things: list[Target]) -> bool:
    """A line of text that is the name of the thing it stands on or under, spelled wrong: on the
    desktop 'notes.Ixt' is read under the icon of notes.txt, and looks like one more file."""
    def bare(s: str) -> str:
        return "".join(re.findall(r"\w", s.lower()))
    (x, y), said = line.center, bare(line.name.rsplit(" (text", 1)[0])
    near = [bare(t.name) for t in things if t.box[0] - 0.03 <= x <= t.box[2] + 0.03
            and t.box[1] - 0.01 <= y <= t.box[3] + 0.06]
    return any(sum(m.size for m in difflib.SequenceMatcher(None, said, name, False)
                   .get_matching_blocks()) >= 0.75 * len(said) for name in near)


def names_on(shot: mac_actions.Shot) -> list[str]:
    """The names on the screen, from the top, with what they are, and whole lines of text."""
    T = {n: t for n, t in targets(shot).items() if t.kind not in ("menu", "paragraph")}
    files = [t for t in T.values() if t.kind != "text"] if shot.app == "Finder" else []
    return [t.line.text + n[80:] if t.kind == "text" and len(t.line.text) > 80 else n
            for n, t in T.items() if t.kind != "text" or not misread(t, files)]


def in_words(shot: mac_actions.Shot, when: str = "The screen now",
             whole: list[eyes.Thing] | None = None) -> str:
    """The screen in words, for the language model: what is in front and what it says, row by row
    (eyes.words), else the names on it. whole: all that the page or the document in front holds, also
    what isn't in view, if a job was there to read it."""
    c = shot.context or {}
    out = [f"{when}: {shot.app or 'no app'} is in front"
           + (f", window «{c['window_title']}»" if c.get("window_title") else "") + "."]
    for k, what in (("dialog", "A dialog is open: "), ("selected_items", "Selected: "),
                    ("selected_text", "Selected text: "),
                    ("other_windows_on_screen", "Other apps with a window: ")):
        if c.get(k):
            out.append(what + (", ".join(map(str, c[k])) if isinstance(c[k], (list, tuple))
                               else str(c[k])))
    page, T = shot.app in mac_actions.BROWSERS, whole or shot.things
    if page and T:
        out.append("Its tabs, from the left: " + " | ".join(eyes.tabs(T)))
    if T:
        out += [f"What {'the page' if page else 'its window'} says, from the top"
                + (" to the end" if whole else ", as far as it is in view")
                + (" (it is still loading):" if page and eyes.loading(T) else ":"),
                eyes.words(T, goals.READ if whole else goals.PAGE) or "nothing"]
    if shot.things:
        return "\n".join(out)
    names = names_on(shot)
    more = len(names) - goals.NAMES
    out.append("Names on it, from the top: " + (" | ".join(names[:goals.NAMES]) or "none")
               + (f" | and {more} more" if more > 0 else ""))
    return "\n".join(out)


def finishes(a: dict, action: str, ranked: list, ways: dict) -> bool:
    """Jev is sure the step it ranked first finishes the command (and that is the step taken),
    and it doesn't only get to what the command acts on."""
    return (action == ranked[0][0] and decide.noul(a, "last_step") >= LAST
            and not gets_there(a, action, ways))


def gets_there(a: dict, action: str, ways: dict, other: tuple = ()) -> bool:
    """The step gets to what the command acts on (`ways`, from Brain.away; `other`: the steps
    of a way not in GET_THERE): keys, a menu command or typing act on it after."""
    there = {x for w in ways for x in GET_THERE.get(w, other)}
    return action in there or (action == "shortcut" and top(a, "shortcut")[0] in there)


def action_probs(a: dict, ways: dict, shot: mac_actions.Shot | None = None) -> dict[str, float]:
    """Jev's probability for each action. The action question doesn't see the answer to
    get_to: when what the command acts on isn't in front yet, keys, a menu command or typing
    would act on the wrong thing, so their share goes to the steps that get there."""
    raw = dict((a.get("action") or {}).get("probabilities") or {})
    gets = (a.get("get_to") or {}).get("probabilities") or {}
    if SELECT_FILES in raw and gets and (gets.get(IN_FRONT) or 0.0) < SCROLL_SURE:
        # scrolling isn't what was asked, it looks for a file further down: that step finds it
        raw[SELECT_FILES] = (raw[SELECT_FILES] or 0.0) + (raw.pop("scroll", None) or 0.0)
    if (raw.get("select_text") or 0.0) >= SCROLLS_THERE and shot and further_down(a, shot)[1]:
        raw["select_text"] += raw.pop("scroll", None) or 0.0  # it scrolls there itself, and counts
    files = (raw.get(SELECT_FILES) or 0.0) >= SEVERAL
    item = Brain.menu_choice(a, shot) if shot is not None and (ways or files) else None
    if files and item is not None and combo_key(item.keys) == combo_key(FOLDER_WITH_THEM):
        raw[SELECT_FILES] += raw.pop("menu_command", None) or 0.0  # it does that, and names it
    probs = dict(raw)
    several = files and len(((shot and shot.context) or {}).get("selected_items") or ()) < 2
    if several:  # so what it gave to clicking or dragging one belongs to that step
        for x in ("click", "drag"):
            probs[SELECT_FILES] += probs.pop(x, None) or 0.0
    # selecting words first is such a step too ('copy the first line into Notes' with Notes
    # open behind)
    words = ((a.get("get_to") or {}).get("probabilities") or {}).get("select_text_then_key")
    ways = {**ways, "select_text_then_key": words} if ways and words else ways
    go = sum(ways.values())
    anywhere = {combo_key(SHORTCUTS[n][0]) for n in ANYWHERE}
    for w, p in ways.items():
        first = SELECT_FILES if several and THEN_STEP[w] == "click" else THEN_STEP[w]
        for x in ACTING:
            if x == "type_text" and w == "select_text_then_key":
                continue
            if x == "shortcut" and (gets_there(a, x, ways)
                                    or top(a, x, CHAIN_SURE)[0] in ANYWHERE):
                continue  # a key that itself gets there (cmd+A), or that acts wherever (undo)
            if x == "menu_command" and item is not None and combo_key(item.keys) in anywhere:
                continue  # the app's own Edit > Undo (undo's keys): it acts wherever too
            if x == "type_text" and w == "switch_app_then_act" and p < SWITCH_SURE:
                continue  # dictation goes where the cursor is unless the action says otherwise
            share = (raw.get(x) or 0.0) * p / go
            probs[x] = (probs.get(x) or 0.0) - share
            probs[first] = (probs.get(first) or 0.0) + share
    # a key Jev's own key question says none to (no key fits) can't be pressed: that share
    # goes to the other actions in proportion, as Jev's choice among what can be done
    dead = [x for x in ("shortcut", "system_key")
            if (probs.get(x) or 0.0) > 0 and x in a and top(a, x, PICK_SURE)[0] is None]
    total = sum(max(0.0, v or 0.0) for v in probs.values())
    alive = total - sum(probs[x] for x in dead)
    if dead and alive > 0:
        probs = {k: 0.0 if k in dead else (v or 0.0) * total / alive for k, v in probs.items()}
    return probs


def drop_spots(shot: mac_actions.Shot, there: mac_actions.Files) -> tuple[dict, dict]:
    """What files can be dropped on beside Finder's list, {name: element}: what is in the
    sidebar, and the window's other tabs."""
    side = {e.label: e for e in shot.elements if e.role == "item" and e.label
            and e.right <= there.area[0] + 0.01}
    tabs = {f"the tab {e.label}": e for e in shot.elements if e.role == "tab" and e.label
            and e.state != "in front"}
    return dict(list(side.items())[:40]), tabs


def widest_gap(ps, low: float, high: float, least: float = 0.0) -> float:
    """Where to cut between the files that are meant and the others: in the middle of the widest
    gap between two probabilities, for one from `low` to `high`. 'The photos' gave 0.95 for each
    photo and 0.4 to 0.55 for the screenshots beside them. MEANT if that gap isn't `least` wide."""
    v = sorted({0.0, 1.0, *ps})
    gaps = [(b - a, (a + b) / 2) for a, b in zip(v, v[1:]) if low <= (a + b) / 2 <= high]
    wide, middle = max(gaps, default=(0.0, MEANT))
    return middle if gaps and wide >= least else MEANT


def drag_from(a: dict) -> dict:
    """The answers for a drag, whose two ends are two things: when Jev's likeliest thing to
    drag is the one it drops it on, the likeliest other thing is dragged (its probability
    given that it isn't the drop target), by name, as Jev's box marks the drop target too.
    Only a thing Jev itself gave some chance (NOT_SURE), never none or the pointer's spot:
    else the drag stops."""
    dest, _ = decide.choice(a, "drop_target")
    if not dest or dest == "none" or decide.choice(a, "target")[0] != dest:
        return a
    rest = {k: v or 0.0 for k, v in ((a.get("target") or {}).get("probabilities") or {}).items()
            if k not in (dest, "none", HERE)}
    left = sum(rest.values())
    if left <= 0 or max(rest.values()) < NOT_SURE:
        return a
    name = max(rest, key=rest.get)
    return {**a, "target_box": None, "target": {
        "type": "choice", "choice": name, "confidence": rest[name] / left,
        "probabilities": {k: v / left for k, v in rest.items()}}}


def needed(a: dict) -> int:
    """How many actions Jev is sure the command takes; MAX_STEPS when it isn't sure or says
    four or more (then it is asked after each step whether the command is done)."""
    n, p = decide.choice(a, "steps_needed")
    return int(n) if n in ("1", "2", "3") and p >= STEPS_SURE else MAX_STEPS


def best_sum(a: dict) -> tuple[str | None, float]:
    """The likeliest answer to `text` that is a sum written with symbols (for Calculator)."""
    probs = (a.get("text") or {}).get("probabilities") or {}
    sums = [(v or 0.0, k) for k, v in probs.items() if SUM.fullmatch(k)]
    with_sign = [x for x in sums if re.search(r"[-+*/%=]", x[1])]  # '100/4=' over a bare '100'
    p, best = max(with_sign or sums, default=(0.0, None))
    return best, p


def picked_line(a: dict, question: str, shot: mac_actions.Shot) -> tuple[str | None, float]:
    """The line or paragraph Jev chose where a selection starts (`select_from`) or ends
    (`select_to`), and how sure it is of that place: the paragraph the user named by its place,
    if they did (by_place). Some words of a paragraph are found in its text (select_words), so
    it only has to be sure of the paragraph: the shares of its lines and of the paragraph as a
    whole count together for the one it chose. 0.25 for the first line, 0.18 for the paragraph
    and 0.15 for its third line is 0.58, not too unsure to act on. Only for some words: which
    paragraph is 'the third one' shows in the picture, so there each option counts for itself."""
    t, sure, _ = by_place(a, shot)
    if t is not None:
        return t.name, sure
    T = targets(shot)
    name, sure = decide.choice(a, question)
    if name not in T or not T[name].line or decide.noul(a, "select_part") < PART_SURE:
        return name, sure

    def place(n: str) -> int:
        line = T[n].line if question == "select_from" else T[n].last or T[n].line
        return next((id(b[0]) for b in shot._blocks if any(x is line for x in b)), id(line))
    probs = (a.get(question) or {}).get("probabilities") or {}
    same = sum(p or 0.0 for n, p in probs.items() if n in T and T[n].line and place(n) == place(name))
    return name, max(sure, same)


def support(a: dict, action: str, shot: mac_actions.Shot) -> float:
    """How sure Jev is of the details an action needs: its answer to that action's own
    question (which app, which key, what to click...). Used to rank the actions."""
    seen = 0.6 * decide.noul(a, "target_visible", 0.0)
    if action in ("click", "double_click", "right_click", "move_mouse"):
        return max(top(a, "target")[1], seen)
    if action == "drag":
        return min(max(top(a, "target")[1], seen), top(a, "drop_target")[1])
    if action == "slide":  # a bit lower or a bit more: several places are right
        return one_of(a, "slide")
    if action == "select_text":
        return max(picked_line(a, "select_from", shot)[1], top(a, "target")[1], seen,
                   further_down(a, shot)[1])
    if action in ("type_text", "go_to_website", "web_search"):
        return top(a, "text")[1]
    if action == "calculate":
        return best_sum(a)[1]
    if action == "menu_command":
        return max((top(a, f"menu_{k}")[1] for k in range(len(menu_chunks(shot)))), default=0.0)
    if action in ("shortcut", "open_app", "open_folder", "system_key"):
        return top(a, action.replace("open_", ""))[1]
    if action in ("scroll", "nudge_mouse"):
        return top(a, "scroll_direction")[1]
    if action == "unclear":
        return 0.5  # when torn, rather try the likeliest real action
    return 1.0


def rank(a: dict, shot: mac_actions.Shot, steps: list[str],
         ways: dict) -> list[tuple[str, float, float]]:
    """Actions by Jev's probability for each, times how sure it is of that action's details:
    [(action, probability, score)], best first."""
    probs = action_probs(a, ways, shot)
    out = [(act, p, p * support(a, act, shot)) for act, p in probs.items()
           if (act in ACTIONS or act in STEP_ACTIONS or act in (SELECT_FILES, "slide")) and p
           and not (act == "done" and not steps and p < DONE_FIRST)]
    return sorted(out, key=lambda x: -x[2]) or [("unclear", 0.0, 0.0)]


def leans_to_look(a: dict, ways: dict) -> bool:
    """Answers given without the screenshot lean to a step that finds something on screen,
    or aren't sure what to do: ask again with the screenshot."""
    probs = action_probs(a, ways)
    if not probs:
        return True
    best = max(probs, key=lambda k: probs[k] or 0.0)
    if best == "scroll":  # the middle of the screen, unless one part of it was named
        return decide.noul(a, "scroll_part") >= 0.5
    on_screen = sum(probs.get(k) or 0.0 for k in LOOK_ACTIONS)
    return (best in LOOK_ACTIONS or best == "unclear" or on_screen >= LOOK_SHARE
            or (probs[best] or 0.0) < NOT_SURE)


def by_name(a: dict, ways: dict, shot: mac_actions.Shot) -> bool:
    """Without the screenshot, Jev picked by name (from things_on_screen) the thing each step
    it leans to would find on screen, surely enough: then that step needs no screenshot. A
    drag (its drop target is asked only with the picture) always does."""
    probs = action_probs(a, ways, shot)
    if not probs:
        return False
    best = max(probs, key=lambda k: probs[k] or 0.0)
    if best == "unclear" or (probs[best] or 0.0) < NAME_ACT:
        return False  # torn between two ways (a button or a menu command): Jev looks
    T = targets(shot)
    name, c = top(a, "target")
    if shot.things:  # a small step: each thing there has a name of its own
        c = one_of(a, "target")
    named = (name in T or name == HERE) and c >= NAME_SURE
    if named and name in T and sum(n.lower() == name.lower() for n in T) > 1:
        named = False  # two things with the same name: which one shows only in the picture
    for act, p in probs.items():
        if act not in LOOK_ACTIONS and act != "scroll" or (act != best and (p or 0.0) < LOOK_SHARE):
            continue
        if act == "drag":
            return False
        if act == "select_text":
            if (shot.context or {}).get("selected_text"):
                return False  # whether what is selected is what was meant: Jev looks
            if further_down(a, shot)[1]:
                continue  # the picture doesn't show it either
            f, cf = picked_line(a, "select_from", shot)
            if not ((f in T and T[f].line and cf >= NAME_SURE)
                    or (named and name in T and T[name].line)):
                return False
        elif not named:
            return False
    return True


def one_of(a: dict, question: str) -> float:
    """How sure it is that one of the things named is meant. The fields of a form can be filled in in
    any order: then several are right, they share the probability, and each alone looks unsure."""
    return 1 - (((a.get(question) or {}).get("probabilities") or {}).get("none") or 0.0)


def steps_p(a: dict, n: int, exact: bool = False) -> float:
    """Jev's probability that the command takes `n` actions (exact) or at most `n`."""
    probs = (a.get("steps_needed") or {}).get("probabilities") or {}
    return sum(p or 0.0 for k, p in probs.items() if str(k).isdigit()
               and (int(k) == n if exact else int(k) <= n))


def same_menu(item, app: str, shot: mac_actions.Shot):
    """The menu command of the app in `shot` that is `item` of `app`: the same path, or in the
    menu named after the app, the same command for this app (App > Quit App). None if none."""
    items = {m.path: m for m in shot.menus or []}
    if item.path in items:
        return items[item.path]
    if app and shot.app and app != shot.app and item.path.startswith(app + " > "):
        return items.get(item.path.replace(app, shot.app))
    return None


def menu_chunks(shot: mac_actions.Shot, size: int = 254) -> list[list[str]]:
    """The menu commands in questions of at most `size` options; dimmed ones only where they
    fit in the questions the others take (they add no question)."""
    on = list(dict.fromkeys(m.path for m in shot.menus if m.enabled))
    names = list(dict.fromkeys(on + [m.path for m in shot.menus]))[:-(-len(on) // size) * size]
    return [names[i:i + size] for i in range(0, len(names), size)]


@dataclass
class Pending:
    """A step that looked hard to undo, waiting for a spoken yes."""
    command: str
    desc: str
    do: object
    since: float
    steps: list = field(default_factory=list)  # done before it
    continuing: dict | None = None
    key: object = None
    finishes: bool = False  # Jev said this step finishes the command
    need: int = MAX_STEPS   # how many steps Jev said the command takes
    action: str = ""        # the step's action, and for a mouse step the thing it acts on (as
    target: str | None = None  # named in the answers): to tell when answers point at it again
    then: object = None     # how a goal's job goes on after the yes (Brain.in_steps)


@dataclass
class Early:
    """hear()'s first request about some words, sent at a short pause (voice.EARLY_S) from
    another thread, before the pause that acts."""
    said: str
    key: str          # the request as JSON: its answers are used only for the same request
    answer: Future    # (answers, ms)
    sent: float       # when (hear() makes its request as of then too, to be the same)


def request_key(request: tuple) -> str:
    """A request (state, questions, images) as JSON, to tell whether two are the same."""
    state, questions, images = request
    pictures = {n: [i.jpeg_b64, i.width, i.height] for n, i in (images or {}).items()}
    return json.dumps([state, questions, pictures], ensure_ascii=False, default=str)


# ---------------------------------------------------------------- memory: what was done and seen
#
# The action history and the visual memory, in this process only (the step logs keep the
# requests, as always). Brain uses it here and nowhere else:
#   Brain.__init__   self.memory = Memory()  (Brain.history reads it)
#   run()            memory.begin() with a command's first look, memory.saw() with each later
#                    look, memory.did() after each action
#   hear()           memory.did() for a risky step done after a "yes"; memory.amend() on a "no"
#   _remember()      memory.end(): the command is over
#   ask()            earlier_commands = memory.summary() (said; in front before; did; in front
#                    after, with the tabs it opened or closed); seen_before = memory.elsewhere();
#                    the target options carry memory.notes(); the text options add words seen
#                    before (memory.words())
# Jev makes every choice: the memory only tells it what happened. A remembered thing is offered
# by its name on the fresh look, and only where that look shows it in the same place, so one
# that Jev picks surely by name is clicked there without a screenshot (by_name).

KEEP_COMMANDS = 5    # earlier commands told to Jev: what was said, where, what was done
KEEP_PLACES = 20     # places (an app and its tab or window) whose last look is kept
SAME_PLACE = 0.03    # a thing this close (part of the screen) to where it was is the same thing
SEEN_PLACES = 2      # other places seen earlier told to Jev (seen_before)
SEEN_TEXT = 300      # characters of each one's text that the screen now doesn't show
SEEN_WORDS = 30      # runs of those words offered to type, open or search
DID_VERBS = {"click": "clicked", "double_click": "double-clicked", "right_click": "right-clicked",
             "move_mouse": "moved the mouse onto", "drag": "dragged"}


def _label(name: str) -> str:
    """A thing's name without its kind and place: 'YouTube (tab, in front)' -> 'YouTube'."""
    return re.sub(r"(?: \([^()]*\))?(?: #\d+)?$", "", name)


@dataclass
class Seen:
    """One look, as remembered: the app, its tab in front or window, the selection, and the
    things on screen with their places."""
    app: str
    tab: Target | None = None      # the tab in front
    tabs: list = field(default_factory=list)  # the tabs' labels, left to right
    title: str = ""                # the window's title
    selected: str = ""             # the selected text or items
    things: dict = field(default_factory=dict)  # name -> Target

    @classmethod
    def of(cls, shot: mac_actions.Shot) -> "Seen":
        T = targets(shot)
        tabs = sorted((t for t in T.values() if t.kind == "tab"), key=lambda t: (t.box[1], t.box[0]))
        ctx = shot.context or {}
        sel = ctx.get("selected_text") or ", ".join(map(str, ctx.get("selected_items") or []))
        return cls(shot.app, next((t for t in tabs if ", in front" in t.name), None),
                   [_label(t.name) for t in tabs], str(ctx.get("window_title") or "")[:60],
                   " ".join(str(sel).split())[:60], T)

    def where(self) -> tuple:
        """The app and its tab in front (or window): one place per tab."""
        return self.app, _label(self.tab.name) if self.tab else self.title

    def lines(self, now: dict) -> list[str]:
        """Its lines of text that the screen now (targets `now`) doesn't show."""
        shown = {_label(n) for n, t in now.items() if t.kind == "text"}
        out, size = [], 0
        for x in dict.fromkeys(_label(n) for n, t in self.things.items() if t.kind == "text"):
            if x not in shown and size + len(x) <= SEEN_TEXT:
                out.append(x)
                size += len(x) + 3
        return out

    def place(self, app: bool = True) -> str:
        """Where this was, in words: 'Safari, tab «YouTube» in front', 'Finder, selected: a.pdf'."""
        bits = [self.app or "no app"] if app else []
        if self.tab:
            bits.append(f"tab «{_label(self.tab.name)}» in front")
        elif self.title:
            bits.append(f"window «{self.title}»")
        if self.selected:
            bits.append(f"selected: {self.selected}")
        return ", ".join(bits)


@dataclass
class Deed:
    """One action done: what, on what (the thing under the pointer, if it used it), where,
    the words it typed, searched for or went to, and the tabs there before it."""
    action: str
    desc: str
    target: Target | None
    app: str
    result: str
    words: str = ""
    tabs: tuple = ()


class Memory:
    """What the agent did (each action, its target, the app) and what it saw (for each app and
    tab or window: the tabs, the window, the selection, the things on screen), over the last
    few commands."""

    def __init__(self):
        self.commands: list[dict] = []  # newest last: said, did (step words), start (Seen), acts
        self.places: dict[tuple, Seen] = {}  # the last look at each place, newest last, as of
        #                                       the end of a command
        self.now: dict | None = None     # the command being carried out

    def begin(self, said: str, shot: mac_actions.Shot) -> None:
        if self.now is None or self.now["said"] != said:  # (else: going on after a yes)
            self.now = {"said": said, "start": Seen.of(shot), "acts": [], "looks": []}
            self.now["words"] = self.words(shot)  # what was seen before it began
            if self.commands and self.commands[-1].get("after") is None:
                self.commands[-1]["after"] = self.now["start"]  # where the last one left things

    def saw(self, shot: mac_actions.Shot) -> None:
        if self.now is not None:
            self.now["looks"].append(Seen.of(shot))

    def did(self, said: str, action: str, desc: str, point, shot: mac_actions.Shot,
            result: str, words: str = "") -> None:
        if self.now is None or self.now["said"] != said:  # a step done after a spoken yes
            self.begin(said, shot)
        seen = Seen.of(shot)
        under = [t for t in seen.things.values() if point and _inside(t.box, *point)]
        target = min(under, key=lambda t: _area(t.box)) if under else None
        self.now["acts"].append(Deed(action, desc, target, shot.app, str(result)[:120],
                                     words.strip(), tuple(seen.tabs)))

    def new_tab(self, shot: mac_actions.Shot) -> bool:
        """The tab in front is new since the agent's last action began (in this command or the
        one before): that action opened it, or the user did since."""
        acts = (self.now or {}).get("acts") or (self.commands[-1]["acts"] if self.commands else [])
        now = Seen.of(shot)
        return bool(acts and now.tab and acts[-1].app == shot.app
                    and (Counter(now.tabs) - Counter(acts[-1].tabs)).get(_label(now.tab.name)))

    def typed(self) -> list[str]:
        """The words the earlier commands typed, searched the web for or went to, the newest
        first: 'the same in Chrome' or 'type that again' names them only by pointing back."""
        out: dict[str, None] = {}
        for c in reversed(self.commands):
            for d in reversed(c["acts"]):
                if d.words:
                    out.setdefault(d.words, None)
        return list(out)[:KEEP_COMMANDS]

    def end(self, said: str, did: list) -> None:
        """The command is over: it joins the earlier commands, and its looks become the last
        look at each place (only now, so every request about one pause tells Jev the same)."""
        now = self.now if self.now and self.now["said"] == said else {
            "said": said, "start": None, "acts": [], "looks": []}
        self.now = None
        for s in ([now["start"]] if now["start"] else []) + now["looks"]:
            if s.app:
                self.places.pop(s.where(), None)
                self.places[s.where()] = s
        while len(self.places) > KEEP_PLACES:
            self.places.pop(next(iter(self.places)))
        self.commands = (self.commands + [{**now, "did": list(did)}])[-KEEP_COMMANDS:]

    def amend(self, said: str, did: list) -> None:
        """What the last command did, said again (a risky step the user said no to)."""
        if self.commands and self.commands[-1]["said"] == said:
            self.commands[-1]["did"] = list(did)

    def history(self) -> list[dict]:
        return [{"said": c["said"], "did": c["did"]} for c in self.commands]

    def summary(self, shot: mac_actions.Shot) -> list | str:
        """earlier_commands: what was said, what was in front before, what the agent did, and
        what was in front after it (with the tabs it opened or closed)."""
        out = []
        for i, c in enumerate(self.commands):
            e = {"said": c["said"]}
            if c["start"]:
                e["before"] = c["start"].place()
            e["did"] = c["did"] or "nothing"
            if i == len(self.commands) - 1 and c["start"] and len(c["start"].tabs) > 1:
                # the row the user saw: 'no, the third one' counts in it
                e["tabs before"] = " | ".join(f"«{t[:30]}»" for t in c["start"].tabs[:12])
            after = self.after(i, shot)
            if after:
                e["after"] = after.place()
                if c["start"] and c["start"].app == after.app:
                    was, now = Counter(c["start"].tabs), Counter(after.tabs)  # titles can repeat
                    for what, names in (("tabs opened", list((now - was).elements())),
                                        ("tabs closed", list((was - now).elements()))):
                        if names:
                            e["after"] += f"; {what}: " + ", ".join(f"«{t[:30]}»" for t in names[:3])
            out.append(e)
        return out or "none"

    def after(self, i: int, shot: mac_actions.Shot) -> Seen | None:
        """What was in front once command i was over: the next one's first look, or for the
        last one (before the next has begun) the look now."""
        c = self.commands[i]
        if c.get("after") is not None:
            return c["after"]
        return Seen.of(shot) if i == len(self.commands) - 1 and self.now is None else None

    def seen(self, shot: mac_actions.Shot) -> list[tuple[Seen, list[str]]]:
        """The last looks at other places, newest first, with their lines of text that the
        screen now doesn't show."""
        here, T = Seen.of(shot).where(), targets(shot)
        return [(s, s.lines(T)) for k, s in reversed(self.places.items()) if k != here][:SEEN_PLACES]

    def elsewhere(self, shot: mac_actions.Shot) -> dict:
        """seen_before: what the last look at other apps and tabs showed: an app's tabs, the
        selection, the text not on the screen now."""
        out = {}
        for s, lines in self.seen(shot):
            bits = ["tabs: " + " | ".join(t[:30] for t in s.tabs[:8])] if s.tabs and s.app != shot.app else []
            bits += [f"selected: {s.selected}"] if s.selected else []
            bits += ["text: " + " | ".join(lines)] if lines else []
            where = s.app + (f", tab «{_label(s.tab.name)}»" if s.tab else
                             f", window «{s.title}»" if s.title else "")
            if bits:
                out[where] = "; ".join(bits)
        return out

    def words(self, shot: mac_actions.Shot) -> list[str]:
        """Runs of words from that text, for Jev to pick what to type, open or search when it
        was seen before the command began and wasn't on the screen then (its own steps, in
        another app, don't change what was meant): each line, then each line without its first
        word, then single words."""
        if self.now is not None and "words" in self.now:
            return self.now["words"]
        out: dict[str, None] = {}
        for _, ls in self.seen(shot):  # the newest place first
            lines = [x.split() for x in ls]
            for x in ([" ".join(w) for w in lines] + [" ".join(w[1:]) for w in lines]
                      + [x for w in lines for x in w]):
                x = x.strip(" \"'.,;:!?")
                if sum(c.isalnum() for c in x) >= 2:
                    out.setdefault(x, None)
        return list(out)[:SEEN_WORDS]

    def notes(self, shot: mac_actions.Shot) -> dict[str, str]:
        """The things on screen now that the agent acted on, or had in front, in an earlier
        command, found in the same place: {name now: what it was}, the newest first."""
        T = targets(shot)
        out: dict[str, str] = {}

        def note(name: str | None, what: str) -> None:
            if name and what not in out.get(name, "") and out.get(name, "").count("; ") < 1:
                out[name] = f"{out[name]}; {what}" if name in out else what
        for i, c in enumerate(reversed(self.commands)):
            when = f"«{c['said']}»" + ("" if i == 0 else f", {i + 1} commands ago")
            for d in reversed(c["acts"]):
                if d.target is not None and d.action in DID_VERBS and d.app == shot.app:
                    note(self.here(d.target, T), f"the agent {DID_VERBS[d.action]} it for {when}")
            if c["start"] and c["start"].tab and c["start"].app == shot.app:
                note(self.here(c["start"].tab, T), f"the tab in front before {when}")
            after = self.after(len(self.commands) - 1 - i, shot)
            if c["start"] and after and c["start"].app == after.app == shot.app:
                opened = Counter(after.tabs) - Counter(c["start"].tabs)  # repeated titles count
                for t in after.things.values():
                    if t.kind != "tab" or not opened.get(_label(t.name)):
                        continue
                    if after.tabs.count(_label(t.name)) > 1 and t is not after.tab:
                        continue  # of tabs with the same title, the new one came in front
                    note(self.here(t, T), f"a tab opened by {when}")
        return dict(list(out.items())[:12])

    @staticmethod
    def here(t: Target, T: dict) -> str | None:
        """The name now of a remembered thing that is still in the same place, else None.
        Tabs share their bar's width, so opening or closing one moves the others along the
        row: there, the one tab with its label on that row is it."""
        key, (cx, cy) = (_label(t.name), t.kind), t.center
        best, row = None, []
        for name, u in T.items():
            if (_label(name), u.kind) == key:
                d = max(abs(u.center[0] - cx), abs(u.center[1] - cy))
                if d <= SAME_PLACE and (best is None or d < best[0]):
                    best = (d, name)
                if t.kind == "tab" and abs(u.center[1] - cy) <= SAME_PLACE:
                    row.append(name)
        return best[1] if best else row[0] if len(row) == 1 else None


# ---------------------------------------------------------------- the agent

def settle(seconds: float, why: str) -> None:
    """Give the screen a moment to change."""
    with clock.span("pause", why):
        time.sleep(seconds)


class Brain:
    planner: goals.Planner | None = None  # the language model for goals (goals.py); None: commands
    goal: goals.Goal | None = None        # a goal it works on, or that waits for the user
    spoke: float | None = None            # when the last word ended (voice_loop), until hear() knows
    acted = 0.0                           # when what was said last led to its first action,
    pursued = False                       # and whether that was for a goal
    typed = False                         # it wasn't said, but typed in the Mac app
    busy = acting = False                 # it deals with that now, and does something for it
    changed = staticmethod(lambda: None)  # called as it begins to: the app shows that

    def __init__(self, jev: Jev, log: StepLog, env=None, planner: goals.Planner | None = None):
        self.mac = env or mac_actions  # tests pass a stand-in that records actions
        self.jev = jev
        self.planner = planner
        self.ears = None  # hears what is said while it works on a goal (voice_loop sets it)
        self.leaving = False            # the user said to quit while it worked on one
        self._stop = threading.Event()  # ... or to stop what is under way (take_up)
        self.stopped_at = 0.0           # and when that was: what was typed before it isn't done
        hands = getattr(self.mac, "HANDS", None)
        if hands:
            hands.given_up = lambda: self.leaving or self._stop.is_set()
        self._overheard = ("", "")      # what was said last meanwhile, and what it was
        self._to_page: tuple | None = None  # the last step went to a page: (the look before, opened)
        self._after: mac_actions.Shot | None = None  # the look of the last command's check
        self._retries = 0  # steps this command took because a check said no
        self.book = recipes.Book()  # what the user taught it (recipes.py)
        self.notes = notes.Notes()  # what is known about kinds of work, websites, apps (notes.py)
        self.cook = book.Book()               # the recipes for goals (book.py),
        self.atomizer = atomizer.Atomizer(self, GUARDS)  # and what carries them out
        self.went: tuple[str, list[str]] = ("", [])  # the last job in small steps: where, which steps,
        self.named: list[str] = []  # what the job under way calls by its name (eyes.named)
        self.came: tuple[str, str] | None = None  # the app that was in front, and the one that has come up since
        self.stepped = "", 0.0                # the last step of a goal, and when
        self.page_since: tuple[str, float] = ("", 0.0)  # the page in front, and since when it is
        self.why = ""                         # why it stopped, if it wasn't told to
        self.trace: tuple[str, list[str]] = ("", [])  # and in full: the page it began on, what came of each
        self.lesson: recipes.Lesson | None = None    # what the user is teaching it now
        self.running: recipes.Running | None = None  # a recipe waiting: for a detail, for a yes,
        #                                              or for help with a step that didn't work
        self.recent: list[tuple[float, str]] = []    # commands carried out, for 'remember that'
        self.log = log
        installed = self.mac.installed_apps(250)
        apps = dict.fromkeys(["Finder", *self.mac.running_apps(), *installed])
        self.apps = sorted(list(apps)[:254], key=str.lower)  # a choice takes at most 255 options
        self.browsers = [x for x in installed if x in mac_actions.BROWSERS]  # to name for a page
        self.memory = Memory()  # earlier commands, what was done and seen (history reads it)
        self.pool = ThreadPoolExecutor(1)     # looks at the screen while you talk
        self.workers = ThreadPoolExecutor(4)  # text, elements, menus, app context in parallel
        self._heard: tuple | None = None      # (text, answers, state, ms) of the last pause
        self._early: Early | None = None      # hear()'s first request, sent before the pause
        # idle clients for it: (client, since when, has its connection carried a request)
        self._early_jevs: list[tuple[Jev, float, bool]] = []
        self._early_out = 0                   # clients for it asking or connecting
        self._early_asks = 0                  # of those, asking
        self._early_lock = threading.Lock()
        self.last: dict | None = None         # the last command: said, did, end time
        self.pending: Pending | None = None   # a risky step waiting for "yes"
        self.pointer_placed = False           # the last action left the pointer on something
        self._front: tuple | None = None      # the app in front at the last small step (near)
        self.reader = drawn.Reader(lambda img: self.mac.read_text(img))  # for windows that tell nothing of themselves
        self.changes: Counter = Counter()     # what changed by itself, where, and how often (meanwhile)
        self.let_go: dict = {}                # where sliders were let go, and what they were set to then
        self._last_key = None                 # what the last step of a command did (its key)
        self._holds: dict | None = None       # the field a chain clicked already holds words
        self._unsure_sound = False            # what was said last may still make the "not
        #                                       understood" sound (nothing done for it yet)

    @property
    def history(self) -> list[dict]:
        """Earlier commands and what was done, newest last (kept by self.memory)."""
        return self.memory.history()

    @clock.timed("look", lambda shot: shot.app)
    def look(self, fresh: bool = False) -> mac_actions.Shot:
        """Screenshot, the text on it, the front app's elements and menus (in parallel).
        `fresh` after an action: the menus are read again, not kept from a look before it (a
        click that selects a file makes File > Move to Trash available)."""
        m = self.mac
        with clock.span("picture"):
            shot = m.screenshot()
        lines = self.workers.submit(m.read_text, shot.full)
        elements = self.workers.submit(self.walk)
        menus = self.workers.submit(lambda: m.menu_items(max_age=0.0) if fresh else m.menu_items())
        context = self.workers.submit(m.app_context)
        shot.app, shot.focus = m.frontmost_app(), m.focused_field()
        shot.lines, (shot.elements, shot.whole), shot.menus = (
            lines.result(), elements.result(), menus.result())
        for e in [e for e in shot.elements if e.role == mac_actions.MAIN_PART]:
            shot.main = shot.main or (e.left, e.top, e.right, e.bottom)
            shot.elements.remove(e)  # nothing to click
        shot.context = context.result()
        shot.window = (shot.context or {}).pop("window_frame", None)  # where a scroll goes
        return shot

    def walk(self, budget: float = 0.15, limit: int = 150) -> tuple[list, bool]:
        """The front app's elements, and whether the walk ended by itself: one cut short by its
        time budget or count lacks the end of the list."""
        t = time.time()
        els = self.mac.ui_elements(budget=budget, limit=limit)
        return els, time.time() - t < budget and len(els) < limit

    @clock.timed("page")
    def await_opened(self, before: mac_actions.Shot, opened: bool) -> None:
        """After a step that went to a page, before the next look: between two steps of a
        command, and between two commands of a sentence. A look at YouTube 0.3 s after it was
        opened read little of it, not its search box, and the search went to Google instead.
        opened: a website or a search, in a tab of its own (else a link or Return in a page)."""
        self._to_page = None
        if opened:
            time.sleep(1.0)
        self.await_page(before, new_tab=opened)  # until its page can be read

    @clock.timed("page")
    def await_page(self, before: mac_actions.Shot, new_tab: bool = False,
                   most: float = PAGE_WAIT) -> None:
        """After a step that goes to a page (sends_page): until the page shows new things, the
        browser has stopped loading and what came has stopped changing, at most `most` s.
        Suggestions closing, a tab's new title or the Stop button isn't the page yet: YouTube's
        results came about a second after Return, and a look before them clicked Search again,
        which hid them. The page is compared with the look before the step (whose walk shared
        the time with other reads) and with a first read right after it. new_tab: a website or
        a search just opened in a tab of its own, so the page before isn't in the way, but the
        new one's elements can be late: a look 1.6 s after a Google search saw its results
        drawn but read none of them, and its click on one did nothing. So this waits only until
        3 links show that the look before didn't read: a browser's toolbar has none, and a read
        can reach it while the page itself can't be read yet."""
        def page(els: list) -> list:
            return [(e.role, e.label) for e in els  # a tab's title comes early
                    if e.role not in ("tab", mac_actions.MAIN_PART)]
        refs = [(page(before.elements), before.whole)]
        had = Counter(refs[0][0])
        end, came, last = time.time() + most, False, None
        while time.time() < end:
            els, whole = self.walk(*PAGE_WALK)
            now = page(els)
            if new_tab:
                if sum((Counter(x for x in now if x[0] == "link") - had).values()) >= 3:
                    return  # its page can be read, loading or not: no later than that
            elif any(label.lower().startswith("stop loading") for _, label in now):
                pass
            elif came and inserted(last[0], now, last[1]) < 3:
                return  # what came has stopped changing
            elif not came:
                came = any(inserted(old, now, w) >= 3 for old, w in refs)
            if len(refs) == 1:
                refs.append((now, whole))  # right after the step: the page before, mostly
            last = (now, whole)
            time.sleep(0.1)

    def look_soon(self) -> Future:
        return self.pool.submit(self.look)

    # ------------------------------------------------------------ one fan-out request

    def ask(self, said: str, shot: mac_actions.Shot, steps: list[str], listen: bool = False,
            follow: dict | None = None, pending: Pending | None = None,
            continuing: dict | None = None, look: bool = True, details: bool = True,
            also: set | None = None, changed: dict | None = None, now: float | None = None,
            send: bool = True, small: dict | None = None, read: bool = False,
            taken: set = frozenset()):
        """One fan-out request. With look=False the screenshot stays home: what is on screen
        goes by name, and the questions that find a place in the picture are left out. With
        details=False only LOOK_QUESTIONS are asked, and those named in `also` (the rest was
        answered without the picture). `changed` says what looks different since the last step.
        `now`: when the request is sent, if not now (it says how long ago the previous command
        was). send=False only builds it: returns (state, questions, images), not (answers, state).
        `small`: a small step of a goal's job; what else is known goes into the state, and
        STEP_ACTIONS are offered, too. `read`: the page is read when the job is done. `taken`: what was
        done on this same screen already (Ways): it isn't offered there again."""
        first = " (if they asked for several things, the first one)" if listen else ""
        state = {
            "what_the_user_said": said,
            "steps_already_done_for_this_command": steps or "none yet",
            "earlier_commands": self.memory.summary(shot),  # said, before, did, after
            "app_in_front": shot.app,
            **(shot.context or {}),  # window title, selected text or items, a dialog in front
            "keyboard_focus": shot.focus,
            "screen": "`screen` is a screenshot of the user's display right now",
        }
        seen = self.memory.elsewhere(shot)
        if seen:  # the last look at other apps and tabs: their tabs, selection, text
            state["seen_before"] = seen
        if changed:
            state["changes_after_the_last_step"] = changed
        if listen:
            state["note"] = ("A speech transcript taken when the user paused. They may not have "
                             "finished, and may have given several commands in a row.")
        if follow:
            state["previous_command"] = {"said": follow["said"], "did": follow["did"] or "nothing",
                                         "seconds_ago": round((time.time() if now is None else now)
                                                              - follow["end"], 1)}
        if pending:
            state["waiting_for_yes"] = (f"Before it would {pending.desc} (for «{pending.command}»), "
                                        "the agent asked the user to say yes.")
        if continuing:
            state["continues"] = (f"This command continues «{continuing['said']}», which was "
                                  f"already acted on: {continuing['did'] or 'nothing done'}. Do "
                                  "what the whole command asks: redo only what the first part "
                                  "got wrong or left out; don't repeat what was done right.")
        T = targets(shot)
        here = self.mac.pointer(shot)
        state["your_mouse_pointer"] = pointer_note(shot, here)
        notes = self.memory.notes(shot)  # things acted on or in front before, still there
        places = tab_places(T)  # 'the second tab' by its place in the row, not a guess
        names = {**{n: "; ".join(x for x in (places.get(n), notes.get(n)) if x) or None
                    for n in T},
                 HERE: f"the spot under your {_POINTER}: 'click here', 'click there', 'double-"
                       "click it' right after moving the mouse",
                 "none": None}
        lines = {**dict.fromkeys(selectable(T)), "none": None}
        several = self.takes_files(shot)
        actions = {**{k: v for k, v in ACTIONS.items() if k not in ("done", "unclear")},
                   SELECT_FILES: SEVERAL_FILES,
                   **{k: ACTIONS[k] for k in ("done", "unclear")}} if several else ACTIONS
        if small is not None:
            state.update(small)
            field_ = next((t for t in shot.things if t.cursor and t.kind in eyes.FIELDS), None)
            into = field_.label if field_ else ""
            replaces = bool(field_ and field_.holds and eyes.one_line(field_))
            actions = {**{k: v for k, v in actions.items() if k != "unclear"}, **STEP_ACTIONS,
                       "scroll": STEP_SCROLL, **(TO_READ if read else {}),
                       "type_text": TYPE_HERE.format(into) + IN_ITS_PLACE * replaces if into
                       else TYPE_NOWHERE}
            behind = [w for w in seen if w.startswith(tuple(
                f"{a}, " for a in (shot.context or {}).get("other_windows_on_screen", ())))]
            if behind:
                actions["open_app"] = STEP_APP.format("; ".join(behind))
            slides = eyes.slides(shot.things, said)
            if slides:
                actions["slide"] = STEP_SLIDE.format(" or ".join(dict.fromkeys(
                    f"«{t.name}»" + (f" of «{t.group}»" if t.group else "") for t, *_ in slides.values())))
            front = {t.box for t in shot.things if t.own and t.kind == "tab" and t.state} | {
                t.box for t in [*shot.things, *shot.beyond] if ("click", t.key) in taken}
            if ("wait",) in taken:
                actions.pop("wait")
            names = {k: v for k, v in names.items()  # each thing by its own name, and not the tab
                     if k != HERE and not (k in T and T[k].box in front)}  # that is in front already
        # words the user said to delete a few files are enough; a language model's (a goal) aren't
        trash, few = (("move files to the Trash, even one", "") if self.at_work else
                      ("move many files or everything to the Trash at once",
                       "moving a few chosen files to the Trash, "))
        q: dict = {
            "action": {"type": "choice", "criteria": actions, "instructions":
                       f"What is the next action toward doing what the user said{first}, given "
                       "the steps already done, the keyboard focus and `screen`? Take the most "
                       "direct way: a menu command, or a key that means the same in every app, "
                       "that does it in one step; clicking with your pointer only to go to or "
                       "pick something visible on `screen` (a tab, file, field, link, or a "
                       "button the user names); typing rather than clicking keys one by one; "
                       "scrolling only when asked to scroll or to see more. A command the "
                       "app's menus have is a menu command even when a toolbar or format bar "
                       "shows a button or checkbox of the same name: saying the command "
                       "doesn't name the button."},
            "target": {"type": "choice", "criteria": names, "instructions":
                       "Things on `screen`, named by label and kind (button, link, tab, item, "
                       "text field, checkbox, menu...; 'text' is a line of text read from the "
                       "screen). If the next step clicks, double-clicks, right-clicks, drags, "
                       "scrolls or moves the mouse to something, which one? none if it isn't "
                       "listed. A note after an option says what happened to it in an earlier "
                       "command: when the user means a thing by what was done with it before "
                       "('the file you moved', 'the page from before'), the note tells which."},
            "target_box": {"type": "box", "instructions":
                           "In `screen`: the thing the next step should click, drag, select or "
                           "scroll."},
            "target_visible": {"type": "noul", "instructions":
                               "The thing the next step needs to click, select or drag is "
                               "visible in `screen`."},
            "drop_target": {"type": "choice", "criteria": names, "instructions":
                            "If the next step drags something: the thing to drop it on. none "
                            "if it doesn't drag."},
            "app": {"type": "choice", "criteria": {**{a: None for a in self.apps}, "none": None},
                    "instructions": "Which app should be opened or switched to? Speech "
                                    "recognition may misspell app names. When the user calls "
                                    "it a tab, page or document ('close the Slack tab'), it is "
                                    "in the app that shows it (one in other_windows_on_screen "
                                    "or seen_before), not an app whose name only shares a word "
                                    "with it: the browser with that tab, not the Slack app. An "
                                    "app's name on its own means that app."},
            "folder": {"type": "choice", "instructions": "Which folder should be opened?",
                       "criteria": {**{f: None for f in mac_actions.FOLDERS}, "none": None}},
            "shortcut": {"type": "choice", "instructions":
                         "Which key or key combination is the next step?", "criteria": {
                             **shortcut_criteria(shot),
                             **{f"keys {k}": "the keys the user named" for k in spoken_keys(said)}}},
            "system_key": {"type": "choice", "criteria": SYSTEM_KEYS,
                           "instructions": "Which media key is the next step?"},
            "times": {"type": "choice", "criteria": TIMES, "instructions":
                      "How many times should the key, media key or scroll be repeated? 1 "
                      "unless the user said how many."},
            "scroll_direction": {"type": "choice", "instructions":
                                 "Which way does the user say to scroll, or to move the mouse "
                                 "a short way?",
                                 "criteria": {"down": "further down; also when they don't say which "
                                                      "way: 'scroll', 'show me more', 'next'",
                                              "up": "back up: 'to the top', 'higher'",
                                              "left": None, "right": None,
                                              "none": "the next step doesn't scroll or "
                                                      "move the mouse a short way"}},
            "scroll_amount": {"type": "score", "criteria": SCROLL_LEVELS,
                              "instructions": "How far to scroll?"},
            "risky": {"type": "noul", "instructions":
                      "Carrying out what the user said, from here on, can't be taken back and "
                      "affects other people, money or files: it would send a message or email, post or share publicly, "
                      f"permanently delete files (such as emptying the Trash), {trash}, throw away "
                      "unsaved work (Don't "
                      "Save, Discard) when the user didn't say to, buy or pay for something, "
                      "or submit an order, payment or application. Not risky: only moving the "
                      "mouse pointer onto something, without clicking it; typing, "
                      "selecting, copying, opening apps, links or tabs, signing in, deleting "
                      f"text in a document, {few}closing "
                      "windows, or answering a save dialog the way the user said."},
        }
        if small is not None:
            q["risky"], q["proof"], q["sign_in"] = STEP_RISKY, STEP_PROOF, STEP_SIGN_IN
            q["weaker"] = STEP_WEAKER
            if slides:
                q["slide"] = {"type": "choice", "criteria": {
                    **{k: would for k, (_, _, would) in slides.items()}, "none": None}, "instructions":
                    "If the next step sets a slider: which one, and where to? To the number that the "
                    "user said, if it is listed. Some sliders count in steps of their own, and what "
                    "they are set to stands beside them: then go by how those words changed after "
                    "the last step."}
            ways = {k: v for k, v in (("down", "further down"), ("up", "further up"))
                    if ("scroll", k) not in taken}
            if not ways:
                actions.pop("scroll")
            q["scroll_direction"] = {"type": "choice", "criteria": {
                **ways, "none": "the next step doesn't scroll"},
                "instructions": "If the next step scrolls: which way is what is needed next?"}
            q["target"]["instructions"] += STEP_FAR * any(t.far for t in T.values())
            q["action"]["instructions"] = q["action"]["instructions"].replace(
                "scrolling only when asked to scroll or to see more", "scrolling only when nothing listed "
                "leads further")
        elif self.jev.sees:  # it then looks for that, screen by screen (scroll_until)
            q["scroll_to"] = {"type": "noul", "instructions":
                              "If the next step scrolls: does the user say what they want to come "
                              "into view, a thing, a word or a part of the page: 'scroll until you "
                              "see the comments', 'scroll to the reviews', 'down to where it says "
                              "contact'? No when they only say which way, how far or in what: "
                              "'scroll down', 'two screens', 'to the top', 'to the end', 'scroll "
                              "the list'"}
        if len(lines) > 1:
            q["select_from"] = {"type": "choice", "criteria": lines, "instructions":
                                "Lines and paragraphs of text read from `screen`. If the next "
                                "step selects text: where the selection starts (a whole "
                                "paragraph if it selects a paragraph). The first sentence or "
                                "paragraph of a page is the main text's, not that of a banner or "
                                "of a note above it ('This article is about ...')."}
            q["select_to"] = {"type": "choice", "criteria": lines, "instructions":
                              "Lines and paragraphs of text read from `screen`. If the next "
                              "step selects text: where the selection ends (the same as where "
                              "it starts if it selects one line or one paragraph)."}
            q["select_part"] = {"type": "noul", "instructions":
                                "If the next step selects text: is it only some of the words "
                                "of the line or paragraph it is in (a name, a date, a number, "
                                "a place or a phrase inside a sentence, or one sentence of a "
                                "paragraph), not whole lines or paragraphs?"}
            if main_text(shot):
                q["select_place"] = {"type": "choice", "criteria": {
                    **dict.fromkeys(f"the {x} paragraph" for x in ORDINALS),
                    "the last paragraph": None,
                    A_SENTENCE: "'the first sentence', 'the second sentence', when no paragraph "
                                "is named",
                    LAST_SENTENCE: "when no paragraph is named",
                    "none": "no paragraph is named by its place"}, "instructions":
                    "Going only by the user's words: what do they name by its place in the text (a "
                    "paragraph, even if only a part of it is meant)?"}
                q["select_sentence"] = {"type": "choice", "criteria": {
                    **dict.fromkeys(f"the {x} sentence" for x in ORDINALS), LAST_SENTENCE: None,
                    SOME_WORDS: "a word, a name or a date in one",
                    "none": "no sentence is named by its place"}, "instructions":
                    "Going only by the user's words: is a whole sentence to be selected that they "
                    "name by its place, and which one?"}
        sums = math_forms(said)
        typed = list(dict.fromkeys(sums + (phrases if small is None else job_phrases)(said)))[:250]
        if self.written:  # a job of a goal types it (it isn't in the words of the job)
            state["text_to_write"] = self.written[:400]
            typed = [WRITTEN, *typed[:249]]
        before = [w for w in self.memory.typed() if w not in typed + ["none"]][:250 - len(typed)]
        seen = [w for w in self.memory.words(shot)
                if w not in typed + before + ["none"]][:250 - len(typed) - len(before)]
        if typed:
            q["text"] = {"type": "choice", "criteria": {
                **{s: "the whole sum, for Calculator" if s in sums else
                   "all of `text_to_write`" if s == WRITTEN else None for s in typed},
                **dict.fromkeys(before, "typed, searched for or gone to in an earlier command"),
                **dict.fromkeys(seen, "seen before"), "none": None},
                         "instructions": "If the next step types something, opens a website or "
                                         "searches the web: exactly the words to type, the "
                                         "website's name or address, or the words to search "
                                         "for, without the words that ask for it ('type', "
                                         "'write', 'enter', 'google', 'search for'): 'write "
                                         "happy birthday' types 'happy birthday'. A search "
                                         "keeps every word that says what to find, including "
                                         "what about it is wanted: 'search for the opening "
                                         "hours of the Louvre' searches 'the opening hours of "
                                         "the Louvre', not just 'the Louvre'. When the user says "
                                         "which website it is on, a web search keeps that too: "
                                         "'open the Eiffel Tower on Wikipedia' and 'look up the "
                                         "Eiffel Tower on Wikipedia' both search 'the Eiffel "
                                         "Tower on Wikipedia', not 'the Eiffel Tower'. "
                                         "For Calculator, a sum written with symbols."}
            if small is not None and into:
                q["text"]["instructions"] += f" The cursor is in the field {into}: what belongs there?"
            if self.browsers:  # where a website or search opens, asked along with what it is
                q["browser"] = {"type": "choice", "criteria": {
                    "default": "the browser in front, else the default browser",
                    **{b: None for b in self.browsers}}, "instructions":
                    "If the next step opens a website or searches the web: the browser the user "
                    "named for it ('look up pasta recipes in Safari', 'open Firefox and go to "
                    "github.com'), else default."}
        chunks = menu_chunks(shot)
        dim = {m.path for m in shot.menus if not m.enabled}
        for k, chunk in enumerate(chunks):
            part = f" (part {k + 1} of {len(chunks)})" if len(chunks) > 1 else ""
            q[f"menu_{k}"] = {"type": "choice", "criteria": {**{c: DIMMED if c in dim else None
                                                                 for c in chunk}, "none": None},
                              "instructions": f"Commands in the menus of {shot.app}{part}. If "
                                              "the next step is choosing a menu command, which "
                                              "one? none if it isn't here."}
        if steps:
            q["command_done"] = (COMMAND_DONE if small is None else JOB_SHOWN if read else JOB_DONE)
        else:
            q["steps_needed"] = {"type": "choice", "criteria": STEP_COUNTS, "instructions":
                                 f"How many separate actions does it take to do what the user "
                                 f"said{first}? {ONE_ACTION} 'open Notes' is 1 from any app, 'click the next tab' is 1, "
                                 "'go to nasa.gov' is 1, 'search the web for flights' is 1, "
                                 "'save the document' is 1, 'move the mouse to Save' is 1, "
                                 "'select the fourth paragraph' is 1, '7 plus 6' or "
                                 "'times 3' in Calculator is 1 (the whole sum is typed at once), "
                                 "'copy the fourth paragraph' is 2 (select it, then copy), "
                                 "'find the word cat on this page' is 2 (open Find, then type "
                                 "the word), 'search Wikipedia for cats' is 3 (click the search box, type, "
                                 "press Return), 'play a cooking video on YouTube' is 4 or "
                                 "more (search: those 3 actions, then click a video), "
                                 "'quit Keynote' or 'minimize Keynote' while "
                                 "another app is in front is 2 (switch to Keynote, then quit or "
                                 "minimize it), 'close the weather tab' while another tab is in "
                                 "front is 2 (click it, then close it), 'print the receipt' in "
                                 "Finder is 2 when it isn't selected (click it, then print), "
                                 "'underline the title' is 2 (select it, then underline) unless "
                                 "it is already selected, 'paste it at the end of the document' "
                                 "is 2 (move the cursor to the very end, then paste: the cursor "
                                 "may be anywhere in the text) unless a step just moved it there."}
            if several:
                q["steps_needed"]["instructions"] += " " + SEVERAL_STEPS
            others = ", ".join(self.behind(shot)) or "none"
            q["get_to"] = {"type": "choice", "criteria": GET_TO, "instructions":
                           "Keys, menu commands and typing act only on what is in front: the "
                           "app in front, its tab in front, the selected files or text, the "
                           "field with the keyboard focus. Must one of them do what the user "
                           f"said{first} to an app, tab, file, text or field that isn't in "
                           "front, selected or focused yet, so that a first step gets to it? "
                           f"Apps open but not in front: {others}."}
            q["one_more"] = {"type": "noul", "instructions":
                             "If a first step has to get to what the command acts on (see "
                             "get_to): after that step, one single action does all the rest of "
                             f"what the user said{first} (one menu command, one key, or typing "
                             "the words), and nothing more is needed after it. No when more "
                             "follows: words to type and then Return, a field to fill after a "
                             "command, a command that asks for a name or words (rename, find, "
                             "open location) and then gets them typed, the text cursor to move "
                             "first (to the very end for 'at the end': it may be anywhere in the "
                             "text), or when no first step is needed."}
        q["last_step"] = {"type": "noul", "instructions":
                          f"From what `screen` shows now{', after the steps already done' if steps else ''}, "
                          f"one single action from the list does all that is left of what the "
                          f"user said{first}: once that one is done, nothing more is needed. "
                          "Yes: 'open Notes', 'go to nasa.gov' or 'nasa.gov in a new tab' "
                          "(go_to_website types the address itself, in a new tab of its own), 'search the web for flights' (web_search does it "
                          "all), 'save the document' (its menu command: only a document never saved "
                          "asks for a name), 'scroll down', 'select the fourth paragraph', "
                          "'drag draft.docx to Archive', 'times 3' in Calculator (calculate "
                          "types it all), 'make it bold' with the text already selected, "
                          "'click the compose button', 'quit Keynote' once Keynote is in front, "
                          "'close the weather tab' once that tab is in front. "
                          "No: 'copy the fourth paragraph' with "
                          "nothing selected yet (select it, then copy), 'search Wikipedia for "
                          "cats' (click the search box, type, press Return), 'type hello on a "
                          "new line' (press Return, then type), 'quit Keynote' "
                          "while another app is in front (switch to it, then quit it), 'close "
                          "the weather tab' while another tab is in front (click it, then close "
                          "it), 'paste it at the end of the document' unless a step just moved "
                          "the cursor to the very end (it may be anywhere in the text: move it "
                          "there, then paste), or when nothing is left to do. A media key is "
                          "always the last "
                          "step (it works from any app). So is a key combination or menu "
                          "command that does what was asked to what is in front; getting to "
                          "what the command is about (switching to its app, clicking its tab, "
                          "file or field, selecting its text, putting the cursor in the address "
                          "bar or where the words go, starting a new line for them, opening "
                          "Find or a search box) is not, while a key, menu command or words to "
                          "type are still to come."}
        if several:
            q["last_step"]["instructions"] += " " + SEVERAL_LAST
        if shot.app == "Finder" and (shot.focus or "").startswith("a text field"):
            q["last_step"]["instructions"] += " " + NAME_LAST  # a file's name is being typed
        if listen:  # is the user teaching, or does a saved recipe do this?
            if not self.at_work:
                q["teach"] = self.book.teach_question(self.lesson,
                                                      bool(self.running and self.running.stuck))
            recall = None if self.lesson else self.book.recall_question()
            if recall:
                q["recipe"] = recall
            if self.planner and not self.lesson and not self.at_work:
                q["goal"] = goals.QUESTION  # a goal, or a command?
                waits = self.waiting_goal()
                if waits:
                    q["goal_reply"] = goals.reply_question(waits)
        if listen:
            q["finished"] = {"type": "noul", "instructions":
                             "The user has finished speaking: what was said is a complete "
                             "command (or several) that says everything needed, not cut off "
                             "mid-sentence (if it continues the previous command, judge the two "
                             "together). Cut off: 'copy the fourth', 'open the', 'click on', "
                             "'go to', 'type'. Complete: 'copy the fourth paragraph', 'copy that', "
                             "'open Notes', 'scroll down', 'go back', 'take a screenshot'."}
            q["has_command"] = {"type": "noul", "instructions":
                                "What was said asks the computer to do something (open, click, "
                                "type, scroll, go to, copy, search, yes to a question...). 'That', "
                                "'it' or 'this' can mean what is selected: 'copy that', 'delete "
                                "it', 'make this bold'. No for chatter, a question to a person, "
                                "a question that asks to be told something rather than for "
                                "something to be done (the agent can only act, it can't speak), "
                                "thinking aloud, or noise. A sum is a command even when asked as "
                                "a question: Calculator works it out ('what's 8 times 5')."}
            words = said.split()
            for k, i in enumerate(break_points(words)):
                before, after = " ".join(words[:i]), " ".join(words[i:])
                q[f"split_{k}"] = {"type": "noul", "instructions":
                                   f"The user said «{before} {after}». Is «{after}» a second, "
                                   f"separate request (yes), or does it finish the first request "
                                   f"«{before}» (no)? Example yes: 'open Notes' / 'and make a new "
                                   "note'. Example no: 'type salt' / 'and pepper'."}
                q[f"corrects_{k}"] = {"type": "noul", "instructions":
                                      f"The user said «{before} {after}». Does «{after}» correct "
                                      f"or take back something in «{before}» ('no', 'I mean', "
                                      "'wait', 'actually', 'sorry'), so only the corrected request "
                                      "is meant? Example yes: 'open Notes, no, Mail' (opens Mail "
                                      "only). Example no: 'open Notes and type hi'."}
            if follow:
                q["continues_last"] = {"type": "noul", "instructions":
                                       f"The previous command «{follow['said']}» was just acted "
                                       f"on. Is «{said}» a continuation, completion or correction "
                                       "of that same command, saying more of what it asks (yes), "
                                       "or a new, separate request (no)? Yes: the words that "
                                       "finish a command cut off ('pick the fourth' then 'row'; "
                                       "'go into the' then 'movies folder'), and more of the words "
                                       "to write ('write Dear Mia' then 'thanks for the "
                                       "flowers'). No: a next step of its own ('open Reminders' "
                                       "then 'add a list'; 'select this' then 'drop it into a "
                                       "message'); a key to press or another action after the "
                                       "words written; undoing or reversing what it did, even "
                                       "after 'no' or 'actually' ('take that back', 'no, reverse "
                                       "that'); asking for it once more, or for the same thing "
                                       "elsewhere ('again', 'one more time', 'same in the other "
                                       "window'), and the same request said a second time: each "
                                       "asks for it to be done again."}
            if pending:
                q["has_command"]["instructions"] += (
                    " A plain answer to the agent's question ('no', 'wait', 'don't', 'cancel', "
                    "'never mind') is not a command.")
                # one choice, so that a new command can't pass for a yes (hear() does the step
                # only for a sure yes)
                q["reply"] = {"type": "choice", "instructions":
                              f"The agent asked the user to say yes before it would "
                              f"{pending.desc} (for «{pending.command}»). What is «{said}»?",
                              "criteria": {
                                  "yes": f"the user agrees it should {pending.desc} now: 'yes', "
                                         "'do it', 'go ahead', 'send it'",
                                  "no": "the user cancels it and asks for nothing else: 'no', "
                                        "'cancel', 'stop', 'don't', 'wait', 'never mind'",
                                  "new_command": "the user asks for anything else to be done, "
                                                 "even with the same thing: 'move the mouse over "
                                                 "it', 'scroll down first', 'open my calendar'",
                                  "unclear": "none of these (a question, or talk not meant for "
                                             "the agent), or it can't be told which"}}
        if self.pointer_placed:  # asked only then, so no other request changes
            q["at_pointer"] = {"type": "noul", "instructions":
                               f"The user means the spot under your {_POINTER} ('here', "
                               "'there', 'at the pointer'): the next step clicks, scrolls, or "
                               "drops what it drags right at that spot."}
        if not look:
            state["screen"] = ("not sent this time: the things on the user's screen that have a "
                               "name or text are listed in things_on_screen, top to bottom")
            state["things_on_screen"] = list(targets(shot))[
                :ON_SCREEN_LIMIT if small is None else ON_SCREEN_ALL] or "none readable"
            # what to click or select is picked by name in every request: when Jev is sure of
            # it, the step needs no screenshot (a drop target still asks for one)
            drop = {"target_box", "target_visible"} | ({"drop_target"} if self.jev.sees else set())
            q = {k: v for k, v in q.items() if k not in drop}
            q["scroll_part"] = {"type": "noul", "instructions":
                                "If the next step scrolls: the user named one part of the screen "
                                "to scroll in (a sidebar, list, panel or pane), not just the "
                                "page or window."}
            q = json.loads(json.dumps(q).replace("`screen`", "the screen"))
            if not send:
                return state, q, None
            return self.jev.ask(state, q), state
        if not details:
            also = also or set()
            q = {k: v for k, v in q.items() if k in LOOK_QUESTIONS or k in also
                 or ("menu_" in also and k.startswith("menu_"))}
        images = {"screen": Image(shot.jpeg_b64, shot.width, shot.height)}
        if not send:
            return state, q, images
        return self.jev.ask(state, q, images), state

    def behind(self, shot: mac_actions.Shot) -> list[str]:
        """Apps open but not in front."""
        return [x for x in self.mac.running_apps() if x != shot.app]

    def away(self, a: dict, shot: mac_actions.Shot) -> dict[str, float]:
        """Jev's probability for each way of first getting to what the command acts on, if it
        is sure enough that one is needed ({} if not). It can only switch to an app open
        behind the one in front."""
        probs = (a.get("get_to") or {}).get("probabilities") or {}
        ways = {w: p for w, p in probs.items() if w in GET_THERE and p}
        if ways.get("switch_app_then_act") and top(a, "app")[0] not in self.behind(shot):
            del ways["switch_app_then_act"]
        return ways if sum(ways.values()) >= GO_FIRST else {}

    def must_look(self, a: dict, command: str, steps: list[str], shot: mac_actions.Shot,
                  continuing: dict | None, done: set, need: int | None) -> bool:
        """After answers without the screenshot: does the next step need Jev to see it? Yes
        when Jev leans to a step that finds something on screen, isn't sure what to do, or
        none of its answers make a step that can be carried out."""
        if not self.jev.sees:  # it can't: it picks things by name instead
            return False
        if steps and decide.noul(a, "command_done") >= DONE:
            return False
        ways = self.away(a, shot)
        if leans_to_look(a, ways) and not by_name(a, ways, shot):
            return True
        ranked = rank(a, shot, steps, ways)
        action, conf, _ = ranked[0]
        if action == "done":
            return False
        if action == "unclear" or conf < NOT_SURE:
            return True
        if need is None:
            need = needed(a)
        _, do, *_ = self.choose(ranked, a, command, steps, shot, continuing, done, need)
        return isinstance(do, str) and do.startswith("stopped")

    def scroll_spot(self, command: str, steps: list[str], shot: mac_actions.Shot,
                    marks: dict) -> tuple[float, float]:
        """Where to scroll when the user didn't say where. A scroll moves what is under the
        pointer, and the middle of the window can be a map (which zooms instead), a video or a
        panel that scrolls on its own, which only the picture shows: Jev looks at the screen and
        boxes a spot in the part that should move. The window's middle if the model answers no
        box questions (only Jev does) or boxes nothing."""
        mid = ((shot.window[0] + shot.window[2]) / 2, (shot.window[1] + shot.window[3]) / 2) \
            if getattr(shot, "window", None) else (0.5, 0.5)
        if not self.jev.boxes:
            return mid
        try:
            a = self.jev.ask(
                {"what_the_user_said": command,
                 "steps_already_done_for_this_command": steps or "none yet",
                 "app_in_front": shot.app, **(shot.context or {}),
                 "screen": "`screen` is a screenshot of the user's display right now"},
                {"scroll_at": {"type": "box", "instructions":
                               "The next step scrolls, and the user didn't say where. A scroll "
                               "moves whatever is under the pointer. In `screen`: one item, line "
                               "or paragraph inside the part that should move, the page, "
                               "document or list the user is looking at in the window in front. "
                               "Not on a map (scrolling zooms it), a video, or a small box or "
                               "panel with its own scroll bar, unless the user means that part."}},
                {"screen": Image(shot.jpeg_b64, shot.width, shot.height)})
        except decide.DecisionError:
            a = {}
        b, _ = decide.box(a, "scroll_at")
        marks["scroll_at"] = b
        if not b:
            return mid
        return (b["left"] + b["right"]) / 2, (b["top"] + b["bottom"]) / 2

    def scroll_until(self, command: str, shot: mac_actions.Shot, at: tuple, way: str) -> str:
        """Scrolls until what the user named is in view ('down until you see the prices'), a screen
        at a time with a look after each, as far as the page goes. It may be there already. A job of
        a goal says what the screen shows then: where it clearly doesn't, the scroll goes on (a box
        for five stars isn't yet the filter for stars)."""
        job = self.goal.open if self.at_work else None
        shows = job.until if job and job.command == command else ""
        for n in range(MOST_SCREENS + 1):
            if self.in_view(command, shot) and (not shows or self.holds(shows, shot, MAYBE)):
                return f"Scrolled {way} until it was in view." if n else "It is in view already."
            if n == MOST_SCREENS or self._stop.is_set():
                return f"stopped: {n} screens further {way}, and it isn't in view yet"
            w = shot.window or (0.0, 0.0, 1.0, 1.0)
            self.mac.scroll_by(shot, *at, 0.0, (0.85 if way == "down" else -0.85) * (w[3] - w[1]))
            time.sleep(0.3)
            before, shot = shot, self.look()
            if same_view(before, shot):
                return f"stopped: nothing further {way}, and it isn't there"
            if n and self.at_work:  # the language model reads what it passed on the way, too
                self.goal.passed.append(in_words(before, "Passed on the way"))

    def in_view(self, command: str, shot: mac_actions.Shot) -> bool:
        """Whether what a scroll looks for is on the screen: by the names there, and where they
        leave it open, by the picture. One thing of several counts: to scroll once more is less
        than to go past it to the end of the page."""
        state = {"what_the_user_said": command, "app_in_front": shot.app,
                 "window_title": (shot.context or {}).get("window_title"),
                 "on_screen": names_on(shot)[:MOST_LINES]}
        q = {"in_view": {"type": "noul", "instructions":
                         "At least one of the things the user wants to scroll to is on the screen "
                         "now: that thing itself. A link to it or its line in a table of contents "
                         "counts only when they are looking for a link."}}
        sure = decide.noul(self.jev.ask(state, q), "in_view")
        if MAYBE <= sure < IN_VIEW:
            sure = decide.noul(self.jev.ask(
                {**state, "screen": "`screen` is a screenshot of the user's display right now"}, q,
                {"screen": Image(shot.jpeg_b64, shot.width, shot.height)}), "in_view")
        return sure >= IN_VIEW

    def select_further(self, n: int, a: dict, command: str, steps: list[str],
                       shot: mac_actions.Shot, marks: dict) -> str:
        """Selects a paragraph (`n`: its number in the main text, from 0) that is further down than
        the window shows: scrolls the last one in view up, and counts on from it, until the
        window shows the one meant. Where nothing scrolls, the lines may be read as fewer
        paragraphs than there are: then it is Jev's own pick of the line."""
        def place(name: str) -> dict:
            return {**a, "select_place": {"type": "choice", "choice": name, "confidence": 1.0,
                                          "probabilities": {name: 1.0}}}
        named, seen, scrolled = ORDINALS[n], main_text(shot), False
        while True:
            last, n = seen[-1], n - len(seen) + 1
            w = shot.window or (0.0, 0.0, 1.0, 1.0)
            # to a quarter down the window: a page can keep a header in place at its top
            self.mac.scroll_by(shot, *last.center, 0.0, last.box[1] - (0.75 * w[1] + 0.25 * w[3]))
            time.sleep(0.3)
            new = self.look(fresh=True)
            now = main_text(new)
            at = max(range(len(now)), default=None, key=lambda i: same_words(now[i], last))
            if at is None or same_words(now[at], last) < 0.8:
                return f"stopped: lost count on the way to the {named} paragraph"
            new._main_text = seen = now[at:]  # counted on from here
            moved = abs(seen[0].box[1] - last.box[1]) > 0.01
            scrolled = scrolled or moved
            shot = new
            if n < len(seen):
                answers = place(f"the {ORDINALS[n]} paragraph")
            elif not moved and not scrolled:
                answers = place("none")
            elif not moved:
                return f"stopped: there is no {named} paragraph"
            else:
                continue
            do, _, more, desc = self.plan("select_text", answers, command, steps, shot)
            marks.update(more, desc=desc)
            return do if isinstance(do, str) else do()

    def select_words(self, command: str, steps: list[str], shot: mac_actions.Shot, rows: list,
                     l0, l1, marks: dict, aspect: float, lines: list | None = None):
        """A drag that selects some of the words of lines l0 to l1 (Jev said only some of them
        are meant: a name or a date in a sentence). As the step is taken, Jev picks where
        the selection starts and ends in their text (pick_words); the drag goes into the gaps
        next to those words, or between a word and the punctuation around it, and is never let
        go on a button just past them (off_buttons). All of l0 to l1 if it picks none. lines:
        the screen's lines of text the rows are from (fit_words), if not shot.lines. Returns
        what plan() does: (do, key, marks, desc)."""
        lines = shot.lines if lines is None else lines
        starts, ends = word_marks(rows)
        if max(len(starts), len(ends)) > 254:  # too many to choose from: those lines only
            i0 = next(i for i, t in enumerate(rows) if t is l0)
            i1 = next(i for i, t in enumerate(rows) if t is l1)
            rows = rows[i0:i1 + 1]
            starts, ends = word_marks(rows)
            some = slice(-254, None) if marks.get("sentence") == LAST_SENTENCE else slice(254)
            starts, ends = dict(list(starts.items())[some]), dict(list(ends.items())[some])

        def do():
            got = self.pick_words(command, steps, shot, rows, starts, ends, marks)
            if got is None:  # none: the whole lines
                i0 = next(i for i, t in enumerate(rows) if t is l0)
                i1 = next(i for i, t in enumerate(rows) if t is l1)
                last = row_words(rows[i1])
                got = (i0, 0, 0), (i1, len(last) - 1, len(last[-1][0]))
            first, final = rows[got[0][0]], rows[got[1][0]]
            p = in_window(shot, word_point(lines, rows, got[0], False, aspect, shot.full),
                          first.left, first.right, first.center[1])
            ws = row_words(first)
            whole = (first is final and got[0][1:] == (0, 0)
                     and got[1][1:] == (len(ws) - 1, len(ws[-1][0])))
            tp = triple_point(shot, lines, first, p) if whole else None
            if tp is not None:
                marks.update(point=tp[0], text=first, text_end=final, atoms=atoms(
                    tp[0], f"«{tp[1]}» in «{first.text[:40]}»", "triple-click"))
                return self.mac.click(shot, *tp[0], count=3)
            q = in_window(shot, word_point(lines, rows, got[1], True, aspect, shot.full),
                          final.left, final.right, final.center[1])
            q = off_buttons(shot.elements, p, q, final.left, final.bottom - final.top, aspect)
            marks.update(text=first, text_end=final, drag=(p, q), atoms=atoms(
                p, f"«{row_words(first)[got[0][1]][0]}» in «{first.text[:40]}»", q=q,
                onto=f"«{row_words(final)[got[1][1]][0]}» in «{final.text[:40]}»"))
            return self.mac.drag(shot, *off_links(shot, lines, p, q))
        where = f"«{l0.text[:40]}»" + (f" to «{l1.text[:40]}»" if l1 is not l0 else "")
        # its key, (action, what): like a mouse step's (action, point), without a point
        return do, ("select_text", f"words in {where}"), marks, f"select the words meant in {where}"

    def pick_words(self, command: str, steps: list[str], shot: mac_actions.Shot, rows: list,
                   starts: dict, ends: dict, marks: dict) -> tuple | None:
        """Where a selection of some words of these lines starts and ends, as Jev reads their
        text (no picture): (line, word, character) twice, or None if it can't tell."""
        text = "read from the screen"
        for attempt in (1, 2):  # a failed request is tried once more: else the whole lines
            try:
                return self._pick_words(command, steps, shot, rows, starts, ends, marks, text)
            except decide.DecisionError as e:
                print(f"    (picking the words failed{', again' if attempt == 2 else ''}: {e})")
        return None

    def _pick_words(self, command: str, steps: list[str], shot: mac_actions.Shot, rows: list,
                    starts: dict, ends: dict, marks: dict, text: str) -> tuple | None:
        """pick_words' one request: Jev's picks, or None for none (DecisionError if the
        request fails)."""
        # a sentence named by its place, with the paragraph it is in already found: just that, as
        # 'the first sentence of the second paragraph' was taken for the second sentence in it
        which = marks.get("sentence")
        meant = (f"The next step selects {which} of text_on_screen ({text}): all of it, up to its "
                 "full stop, and nothing before or after it." if which else
                 f"The next step selects the words of text_on_screen ({text}) that the user "
                 "means: just the thing they named or pointed to, nothing before or after it. "
                 "A sentence goes on to its full stop. The first sentence is the main text's, not a "
                 "note's above it ('This article is about ...').")
        state = {"what_the_user_said": f"Select {which}." if which else command,
                 "steps_already_done_for_this_command": steps or "none yet",
                 "earlier_commands": self.memory.summary(shot),
                 "app_in_front": shot.app, **(shot.context or {}),
                 "text_on_screen": running_text(rows)}
        a = self.jev.ask(
            state,
            {"select_start": {"type": "choice", "criteria": {
                **dict.fromkeys(starts), "none": "the text meant isn't in text_on_screen"},
                "instructions":
                    f"{meant} Where does the selection start? Each option is the text from one "
                    "place on: pick the one that begins exactly where that thing begins: after "
                    "a label or words that only lead up to it, and without a bracket, quote or "
                    "other mark before it unless the thing itself begins with it."},
             "select_end": {"type": "choice", "criteria": {
                 **dict.fromkeys(ends), "none": "the text meant isn't in text_on_screen"},
                 "instructions":
                     f"{meant} Where does the selection end? Each option is the text up to one "
                     "place: pick the one that ends exactly where that thing ends. What only "
                     "goes with it stays out unless the user asks for it too: a note or "
                     "description after it (often in brackets), its source, the rest of the "
                     "sentence; so does a comma, full stop, bracket or other mark after it, "
                     "unless the thing itself ends with it."}})
        # in the step's log (not "words": those are the words a step typed, for the memory)
        marks["picked"] = {"start": decide.choice(a, "select_start"),
                           "end": decide.choice(a, "select_end"), "ms": round(self.jev.last_ms)}
        if "none" in (decide.choice(a, "select_start")[0], decide.choice(a, "select_end")[0]):
            return None
        spans = best_spans(a, starts, ends, rows)
        if len(spans) < 2:
            return next(iter(spans.values()), None)
        # A start and an end picked apart need not go together (from "(July" on to "that", in "(July
        # 16-24, 1969) was the American spaceflight that"): Jev picks among the likeliest whole
        # selections, word for word. On saved pages: 37 of 38 right, against 23 without this
        try:
            b = self.jev.ask(state, {"select_exact": {"type": "choice", "criteria": {
                **dict.fromkeys(spans), "none": "none of these is what the user means"},
                "instructions":
                    "The next step selects the words of text_on_screen that the user means. Each "
                    "option is a selection, word for word. Which one is exactly the thing they "
                    "named or pointed to: all of it, and nothing before or after it that they "
                    "didn't ask for?"}})
        except decide.DecisionError as e:
            print(f"    (choosing among the selections failed: {e})")
            return next(iter(spans.values()))
        exact = decide.choice(b, "select_exact")
        marks["picked"].update(exact=exact, exact_ms=round(self.jev.last_ms))
        return spans.get(exact[0]) or next(iter(spans.values()))

    # ------------------------------------------------------------ several files at once

    def takes_files(self, shot: mac_actions.Shot) -> bool:
        """Whether a step can take several files at once: with Finder in front, and with Jev, which
        answers a question about each file in one request (a local model answers few)."""
        return shot.app == "Finder" and self.jev.boxes and hasattr(self.mac, "finder_files")

    def select_files(self, said: str, shot: mac_actions.Shot, marks: dict,
                     start: tuple[float, float] | None = None) -> str:
        """Do what a command asks with several files at once (files_meant): the pointer clicks the
        first one and Command-clicks the others, then drags them all onto the folder they go
        into, or File > New Folder with Selection makes a new one. If no folder is named they are
        only selected, for the next step. One file alone is dragged there straight away, and
        with `start` it is the file at that point, unless the words say another."""
        m = self.mac
        here = m.finder_files()
        there = self.look_through(shot, here)
        meant, into, name = self.files_meant(said, shot, there, marks) if there else ([], None, "")
        if not meant and there and there.before:  # as columns: some in the one left of the last?
            there = there.before
            meant, into, name = self.files_meant(said, shot, there, marks)
        if start and there:
            if into is None:
                return "stopped: where should it go?"
            w, h = shot.bounds[2:]
            was = here if here.more else there  # (where they were before it was scrolled through)
            near = min((f for f in was.files if f.shown), default=None, key=lambda f: math.hypot(
                (f.spot[0] - start[0]) * w, (f.spot[1] - start[1]) * h))
            side, tabs = drop_spots(shot, there)
            if near and near.name != into and _inside(there.area, *start) and not any(
                    _inside((e.left, e.top, e.right, e.bottom), *start)
                    for e in [*side.values(), *tabs.values()]):  # (that is where it should go)
                meant = [near] if not meant or near.name in marks["files"]["fit"] else meant
        if not meant:
            return f"stopped: {NOTHING}"
        keys = {f.key for f in meant}
        some = ", ".join(f"«{f.name}»" for f in meant[:4])
        what = (f"{len(meant)} file{'s' * (len(meant) > 1)} ({some}"
                + (f" and {len(meant) - 4} more)" if len(meant) > 4 else ")")
                + (f" of the {len(there.files)} looked at" if there.more else ""))
        marks["desc"] = f"select {what}"
        if (len(meant) > 1 or into in (None, A_NEW_FOLDER)
                or (meant[0].selected and there.picked > 1)):  # (the others would go with it)
            there = self.click_files(shot, there, keys)
        if isinstance(there, str):
            return there
        if into is None:
            return f"Selected {what}."
        if self._stop.is_set():  # they are only selected yet
            return SAID_STOP
        if into == A_NEW_FOLDER:
            marks["desc"] = f"put {what} into a new folder" + (f" called «{name}»" if name else "")
            return self.into_new_folder(shot, there, keys, name)
        marks["desc"] = f"put {what} into the folder «{into}»"
        return self.into_folder(shot, there, keys, into, marks)

    def files_meant(self, said: str, shot: mac_actions.Shot, there: mac_actions.Files,
                    marks: dict) -> tuple[list, str | None, str]:
        """Which of Finder's files a command is about, by their names and types, the folder they
        go into (one in the list or in the sidebar, A_NEW_FOLDER, or None) and a new folder's
        name: a question for each file, all in one request (0.15 s). It takes a second one when
        Jev is unsure of a file ('put the photos into Pictures': the folder's name makes the
        screenshots half meant), and for 'everything but the songs', as those words describe the
        files that stay."""
        told = f"Someone is sorting files and is told: «{said}»."
        folders = list(dict.fromkeys(f.name for f in there.files if f.folder))[:200]
        side, tabs = drop_spots(shot, there)
        here = (shot.context or {}).get("window_title") or "Desktop"
        own = [x for x in dict.fromkeys([*side, *OWN_FOLDERS]) if x not in folders
               and (x in side or x != here)]
        first = {
            "scope": {"type": "choice", "criteria": {
                "all": "all there are, or all that are left: no kind and no name says which "
                       "('everything', 'the remaining files', 'all the folders')",
                "all but": "all except some that they name or describe ('everything but the songs', "
                           "'all that aren't letters', 'keep the songs here and move the rest')",
                "one": "one single file or folder: 'the letter', 'song.mp3', 'the Trips folder', "
                       "'the older of the two'",
                "some": "those of a kind, about a thing, or with a name ('the songs', 'all the "
                        "letters from May')",
                **({"selected": "the ones selected now: 'these', 'them', 'the selected files'"}
                   if there.picked else {})}, "instructions": f"{told} Which ones do they mean?"},
            "kinds": {"type": "choice", "criteria": {
                "files": "'all the songs', 'the loose files', 'the letters'",
                "folders": "'the folders', 'the empty folders'",
                "files and folders": "'everything', 'all of it'"}, "instructions":
                f"{told} What should something be done with: files, folders, or both alike? Not "
                "where they should go."},
            "into": {"type": "choice", "criteria": {
                **dict.fromkeys(folders, "in the list"),
                **{x: f"the Mac's own {x} folder: 'to {x}', 'into my {x} folder'; not for 'a folder "
                      f"called {x}'" for x in own},
                **dict.fromkeys(tabs, "another tab of this window"),
                A_NEW_FOLDER: "they name a folder that isn't in the list ('a folder called "
                              "Taxes'), or ask for a new one",
                "none": "no folder is named: something else is done with the files, such as the "
                        "Trash, a new name, a tag or compressing them, or they are only selected"},
                "instructions": f"{told} Into which folder should the files go?"},
            "what": {"type": "choice", "criteria": dict.fromkeys(phrases(said)), "instructions":
                     f"{told} Which of their words say which files they mean? All of those words, but "
                     "not what to do with them and not where they go."},
            "how": {"type": "choice", "criteria": {
                "name": "by its name alone: 'to Pictures', 'into Music', 'in my documents folder', "
                        "'the downloads folder'",
                "called": "as a folder called something: 'a folder called Pictures', 'a new folder "
                          "named Music', 'a folder for the songs'",
                "none": "nothing is moved: the files are only selected, copied, renamed, compressed "
                        "or deleted"}, "instructions": f"{told} How do they name the place for the "
                                                       "files?"},
            "name": {"type": "choice", "criteria": {**dict.fromkeys(phrases(said)),
                                                    "none": "no name is said"},
                     "instructions": f"{told} What should the new folder be called? Only its name."}}
        a = self.about_files(told, shot, there, {"named": "is one of those that the words describe"},
                             first)
        ms = self.jev.last_ms
        scope, sure = decide.choice(a, "scope")
        scope = scope if sure >= SCOPE_SURE else "some"
        kinds, sure = decide.choice(a, "kinds")
        kinds = "files" if kinds == "files and folders" and sure < BOTH_SURE else kinds
        to = {x: p or 0.0 for x, p in ((a.get("into") or {}).get("probabilities") or {}).items()}
        how, sure = decide.choice(a, "how")
        if how != "name":  # 'a folder called Pictures' isn't the Mac's own Pictures
            x = A_NEW_FOLDER if how == "called" and sure >= CALLED_SURE else "none"
            to[x] = to.get(x, 0.0) + sum(to.pop(f, 0.0) for f in own)
        into = max(to, key=to.get, default="none")
        into = into if into != "none" and to[into] >= INTO_SURE and to.get("none", 0.0) < 0.1 else None
        name, sure = decide.choice(a, "name")
        name = name if name != "none" and sure >= MEANT else ""
        if into == A_NEW_FOLDER:  # there is one with that name already
            into = next((f for f in folders if f.lower() == name.lower()), into)

        # the files or folders it can be about, and how likely each one is meant
        able = {n: f for n, f in enumerate(there.files)
                if ((kinds != "files" and f.name != into) if f.folder else kinds != "folders")}
        if scope == "all but":
            b = self.about_files(told, shot, there, {
                "done": "is one of those that this should be done with",
                "stays": "is one of those that they leave out: it should stay where it is",
                "spared": "is one of the exceptions they name, which nothing should be done with"})
            ms += self.jev.last_ms
            able = {n: f for n, f in able.items() if decide.noul(b, f"done_{n}") >= 0.15}
            ps = {n: (decide.noul(b, f"done_{n}") + 1 - decide.noul(b, f"stays_{n}")
                      + 1 - decide.noul(b, f"spared_{n}")) / 3 for n in able}
            cut = widest_gap(ps.values(), 0.25, 0.65)
        else:
            ps = {n: decide.noul(a, f"named_{n}") for n in able}
            if scope in ("one", "some") and any(UNSURE[0] < p < UNSURE[1] for p in ps.values()):
                b = self.about_files("Someone is sorting files and asks for "
                                     f"«{decide.choice(a, 'what')[0]}».", shot, there,
                                     {"asked": "is one of those"})
                ms += self.jev.last_ms
                ps = {n: (p + decide.noul(b, f"asked_{n}")) / 2 for n, p in ps.items()}
            cut = widest_gap(ps.values(), 0.4, 0.75, 0.3)
        fit = meant = [f for n, f in able.items() if ps[n] >= cut or scope == "all"]
        if scope == "one" and meant:  # 'rename IMG_2041': not the one named nearly the same too
            meant = [able[max(ps, key=ps.get)]]
        if not meant and kinds != "files":  # 'rename Trips to Rome': Trips isn't where things go
            meant = [f for n, f in enumerate(there.files)
                     if f.folder and f.name == into and decide.noul(a, f"named_{n}") >= MEANT]
            into = None if meant else into
        if scope == "selected":
            meant = [f for f in there.files if f.selected]
        marks["files"] = {"meant": [f.name for f in meant], "fit": [f.name for f in fit],
                          "scope": scope, "kinds": kinds, "into": into, "name": name, "ms": round(ms)}
        return meant, into, name

    def about_files(self, told: str, shot: mac_actions.Shot, there: mac_actions.Files,
                    asks: dict[str, str], first: dict | None = None) -> dict:
        """Yes-or-no questions about each file (`asks`: {name: 'is one of ...'}), answered as
        <name>_<number of the file>, and with them the questions `first`."""
        a: dict = {}
        now = [f.name for f in there.files if f.selected][:40]
        now = {"selected_now": now} if now else {}
        for i in range(0, len(there.files), MOST_FILES):
            part = list(enumerate(there.files))[i:i + MOST_FILES]
            q = dict(first or {}) if i == 0 else {}
            for ask, words in asks.items():
                for n, f in part:
                    q[f"{ask}_{n}"] = {"type": "noul", "instructions":
                                       f"{told} Going by its name and type, the "
                                       f"{'folder' if f.folder else 'file'} «{f.name}» {words}. (A "
                                       "screenshot is a picture of a screen: an image, but not a "
                                       "photo.)"}
            a.update(self.jev.ask({
                "app_in_front": "Finder", "window_title": (shot.context or {}).get("window_title"),
                **now,
                "files_on_screen": [f.name + (" (folder)" if f.folder else "") for _, f in part]}, q))
        return a

    def click_files(self, shot: mac_actions.Shot, there: mac_actions.Files,
                    keys: set[str]) -> mac_actions.Files | str:
        """Select these files and no others, as a person does: a click on the first, a click with
        Command held on each of the others, scrolling to those out of view. Returns how the list
        is then, or why it stopped."""
        m = self.mac
        if {f.key for f in there.files if f.selected} == keys and there.picked == len(keys):
            return there
        fresh = True  # the first click: it drops what was selected before
        if there.whole and len(keys) > 4 + 2 * (len(there.files) - len(keys)):
            m.press_keys("cmd+a")  # all but a few: those are clicked out of the selection
            there = replace(there, files=[replace(f, selected=True) for f in there.files])
            fresh = False
        for _ in range(2):  # the second time for what a look then shows to be missing or too many
            todo = {f.key for f in there.files if (f.key in keys) != (f.selected and not fresh)}
            tried = None
            while todo:
                f = next((f for f in there.files if f.key in todo and f.shown), None)
                if f is None:  # the others are out of view
                    f = next((f for f in there.files if f.key in todo), None)
                    if f is None or f.key == tried:
                        break
                    tried = f.key
                    there = self.look_on(there, 0.15)  # did the clicks take? Then on to the next
                    there = self.scroll_to(shot, there, next(
                        g for g in there.files if g.key == f.key))
                    continue
                if self._stop.is_set():
                    return SAID_STOP
                m.click(shot, *f.spot, command=not fresh)
                todo.discard(f.key)
                if fresh:
                    there = replace(there, files=[replace(g, selected=False) for g in there.files])
                    if there.columns and todo:  # one more column shows it: the others move
                        there = self.look_on(there, 0.3)
                fresh = False
            time.sleep(0.15)
            view = self.look_again(there)
            if view is None:
                return "failed: the files are gone from the screen"
            there = there.moved(view)
            if there.picked == len(keys) and {f.key for f in there.files if f.selected} == keys:
                return there
        got = sum(f.selected for f in there.files if f.key in keys)
        return f"failed: {got} of the {len(keys)} files could be selected"

    def look_through(self, shot: mac_actions.Shot,
                     there: mac_actions.Files | None) -> mac_actions.Files | None:
        """The same list with the files out of view in it too. As icons Finder has only those near
        the view, so it scrolls through the folder as a person would: down to the end, and then
        up if some are still missing."""
        if not (there and there.more):
            return there
        end = time.time() + LOOK_THROUGH_S
        for way in (0.75, -0.75):  # most of a page down, or up
            still = False
            while there.more and not still and time.time() < end and not self._stop.is_set():
                l, t, r, b = there.area
                x, y, ys = (l + r) / 2, (t + b) / 2, [f.spot[1] for f in there.files]
                strip = max(ys) - min(ys) < (b - t) / 2  # as a gallery they are in one line
                to = (x + way * (r - l), ys[0]) if strip else (x, y + way * (b - t))
                self.mac.scroll_files(shot, there, mac_actions.File(
                    "the next ones", False, to, False, False, ""))
                was = {f.key: f.spot for f in there.files}
                there = self.look_on(there, 0.2)
                still = all(math.dist(f.spot, was.get(f.key, (9, 9))) < 0.002
                            for f in there.files if f.shown)
        return replace(there, whole=not there.more)

    def scroll_to(self, shot: mac_actions.Shot, there: mac_actions.Files,
                  f: mac_actions.File) -> mac_actions.Files:
        """Scroll Finder's list until `f` is in view; how the list is then."""
        self.mac.scroll_files(shot, there, f)
        return self.look_on(there, 0.3)

    def look_on(self, there: mac_actions.Files, wait: float) -> mac_actions.Files:
        """The whole list, `wait` s later, with the part of it in view as it is then."""
        time.sleep(wait)
        view = self.look_again(there)
        return there.moved(view) if view else there

    def look_again(self, there: mac_actions.Files) -> mac_actions.Files | None:
        """The part of the same list that is in view now. As columns, a folder that was clicked
        shows its own files in one more column."""
        view = self.mac.finder_files(whole=False)
        if view and view.before and not {f.key for f in there.files} & {f.key for f in view.files}:
            return view.before
        return view

    def into_new_folder(self, shot: mac_actions.Shot, there: mac_actions.Files, keys: set[str],
                        name: str) -> str:
        """File > New Folder with Selection, and the new folder's name."""
        m = self.mac
        item = next((i for i in m.menu_items(max_age=0.0)
                     if combo_key(i.keys) == combo_key(FOLDER_WITH_THEM)), None)
        # "New Folder with Selection (8 Items)", but with one file its name: "New Folder with “Budget 2026.csv”"
        n = re.search(r"\((\d+)\D*\)$", item.path) if item else None
        if n and int(n[1]) != len(keys):
            return f"failed: {n[1]} files are selected, not {len(keys)}"
        m.press_menu(item) if item else m.press_keys(FOLDER_WITH_THEM)
        known = {f.key for f in there.files}

        def came() -> bool:
            """The one thing selected is a folder that wasn't there before."""
            view = m.finder_files(whole=False)
            picked = [f for v in (view, view.before) if v for f in v.files if f.selected] if view else []
            return len(picked) == 1 and picked[0].folder and picked[0].key not in known
        end, retry = time.time() + 4.0, time.time() + 1.0
        while not (typing := m.focused_field().startswith("a text field")):
            if time.time() > end:
                return "failed: " + ("the new folder has no name yet" if came() else "no new folder came")
            if time.time() > retry and came():
                if not name:
                    break
                m.press_keys("return")  # its name field can close by itself: Return opens it again
                retry = time.time() + 1.0
            time.sleep(0.05)
        if typing:
            if name:
                m.type_text(name)
            m.press_keys("return")
        return (self.are_gone(shot, there, keys)
                or f"Put them into a new folder{f' called {name}' if name else ''}.")

    def into_folder(self, shot: mac_actions.Shot, there: mac_actions.Files, keys: set[str],
                    into: str, marks: dict) -> str:
        """Drag the selected files onto a folder in the list or in the sidebar, or onto a tab:
        dragging one of them moves them all. A folder that isn't in view is opened for them."""
        m = self.mac
        side, tabs = drop_spots(shot, there)

        def near(y: float) -> list:  # the selected ones in view, nearest to that height first
            return sorted((f for f in there.files if f.key in keys and f.shown),
                          key=lambda f: abs(f.spot[1] - y))
        folder = next((f for f in there.files if f.folder and f.name == into), None)
        if folder is None and into not in {**side, **tabs}:
            return self.into_far_folder(shot, there, keys, into)
        if folder is None:
            if not near(0.5):
                there = self.scroll_to(shot, there, next(f for f in there.files if f.key in keys))
            end = {**side, **tabs}[into].center
        else:
            one = min((f for f in there.files if f.key in keys),
                      key=lambda f: abs(f.spot[1] - folder.spot[1]))
            if not (folder.shown and near(folder.spot[1])):  # both have to be in view
                there = self.scroll_to(shot, there, replace(one, spot=(
                    one.spot[0], (one.spot[1] + folder.spot[1]) / 2)))
                folder = next(f for f in there.files if f.key == folder.key)
            if not (folder.shown and near(folder.spot[1])):
                return self.into_far_folder(shot, there, keys, into)
            end = folder.spot
        start = near(end[1])
        if not start:
            return "failed: the files aren't in view"
        marks["drag"] = (start[0].spot, end)
        m.drag(shot, start[0].spot, end, slow=True)
        return self.are_gone(shot, there, keys) or f"Put them into {into}."

    def into_far_folder(self, shot: mac_actions.Shot, there: mac_actions.Files, keys: set[str],
                        into: str) -> str:
        """The files into a folder that can't be dragged to, too far up or down the list or one of
        the Mac's own: copied, the folder opened, moved into it, and back to where they were."""
        m = self.mac
        there = self.click_files(shot, there, keys)
        if isinstance(there, str):
            return there
        m.press_keys("cmd+c")
        at, steps = there, 1
        folder = next((f for f in there.files if f.folder and f.name == into), None)
        if folder is None:  # it is in the home folder
            m.press_keys("shift+cmd+h")
            time.sleep(0.8)
            at = self.look_through(shot, m.finder_files())
            steps, called = 2, mac_actions.own_folder(into)
            folder = next((f for f in at.files if f.folder and f.name in called), None) if at else None
        if folder and not folder.shown:
            at = self.scroll_to(shot, at, folder)
            folder = next(f for f in at.files if f.key == folder.key)
        if folder:
            m.click(shot, *folder.spot, count=2)
            time.sleep(0.8)
            m.press_keys("alt+cmd+v")  # Move Items Here
            time.sleep(0.5)
        # back in the window, or if there was only the desktop, the window closed that opened
        m.press_keys(" ".join(["cmd+["] * (steps if folder else steps - 1))
                     if (shot.context or {}).get("window_title") else "cmd+w")
        time.sleep(0.5)
        if folder is None:
            return f"failed: there is no {into} folder"
        return self.are_gone(shot, there, keys) or f"Put them into {into}."

    def are_gone(self, shot: mac_actions.Shot, there: mac_actions.Files, keys: set[str]) -> str:
        """After files were moved: "" once those that were in view are gone from the list, else what
        went wrong. As columns, Finder shows them in one more column, their new folder's: Left
        goes back to the folder they were in, as the other views stay in it."""
        m, was = self.mac, {f.key for f in there.files if f.key in keys and f.shown}
        here, back = (shot.context or {}).get("window_title"), False
        end = time.time() + MOVED_S
        while time.time() < end:
            time.sleep(0.15)
            view = m.finder_files(whole=False)
            if view is None or not was & {f.key for f in view.files}:
                break
            if view.columns and not back and m.app_context().get("window_title") not in (None, here):
                m.press_keys("left")
                back = True
        else:
            return "failed: the files are still there"
        asks = m.app_context().get("dialog")
        return f"failed: {asks}" if asks else ""

    def refine(self, said: str, steps: list[str], shot: mac_actions.Shot, b: dict) -> dict:
        """Small target: look again at a zoomed-in crop around it for a precise position."""
        W, H = shot.full_size()
        side = max(0.22 * W, 360)  # crop size in full-resolution pixels
        cw, ch = min(1.0, side / W), min(1.0, side / H)
        cx, cy = (b["left"] + b["right"]) / 2, (b["top"] + b["bottom"]) / 2
        x0, y0 = min(max(cx - cw / 2, 0), 1 - cw), min(max(cy - ch / 2, 0), 1 - ch)
        b64, w, h = shot.crop(x0, y0, x0 + cw, y0 + ch)
        a = self.jev.ask({"what_the_user_said": said, "steps_already_done": steps or "none yet",
                          "zoom": "`zoom` is an enlarged part of the screen"},
                         {"target": {"type": "box", "instructions":
                                     "In `zoom`: the thing the next step should click, select "
                                     "or scroll."}},
                         {"zoom": Image(b64, w, h)})
        nb, _ = decide.box(a, "target")
        if not nb:
            return b
        return {"left": x0 + nb["left"] * cw, "right": x0 + nb["right"] * cw,
                "top": y0 + nb["top"] * ch, "bottom": y0 + nb["bottom"] * ch}

    # ------------------------------------------------------------ listening

    def _hear_request(self, said: str, shot: mac_actions.Shot, final: bool = False,
                      sent: float | None = None) -> tuple[tuple, dict | None, Pending | None]:
        """The request hear() sends first about `said` (at the end of speech if `final`, which
        doesn't change it so far): ((state, questions, images), follow, pending), with the
        previous command it may continue and the risky step waiting for a yes, as of now.
        `sent`: when the request was sent, if that was earlier (it says how long ago the
        previous command was). The early request is made here too, so that both are the same
        when nothing changed: whatever hear() asks first belongs here."""
        now = time.time()
        follow = self.last if self.last and now - self.last["end"] < FOLLOW_S else None
        waits = self.waiting_goal()
        if self.lesson or (self.running and self.running.ask) or (waits and waits.ask):
            follow = None  # each thing said is a step of the lesson, or the answer to a question
        pending = self.waits()
        request = self.ask(said, shot, [], listen=True, follow=follow, pending=pending,
                           look=False, now=sent, send=False)
        return request, follow, pending

    def _yes_until(self) -> float:
        """Until when a yes counts. A goal shows its question for as long as it waits, a command only says it."""
        step, goal = self.pending, self.goal
        return step.since + (goals.WAIT_S if goal and goal.open else CONFIRM_S) if step else 0.0

    def waits(self) -> Pending | None:
        """The risky step that waits for a yes. Once its time is over it is forgotten, with the recipe it was in:
        nobody says yes to that any more."""
        if self.pending and time.time() >= self._yes_until():
            self.pending = None
            if self.running and not self.running.ask and not self.running.stuck:
                self.running = None
        return self.pending

    def waits_until(self) -> float:
        """Until when it waits for the user: for a yes, or for the answer to a question. 0.0: it doesn't. (It only
        reads: it is asked on other threads, too.)"""
        goal, run, until = self.goal, self.running, 0.0
        if self.pending:
            until = self._yes_until()
        elif goal and goal.ask and not goal.working:
            until = goal.since + goals.WAIT_S
        elif run and run.ask:
            until = run.since + ANSWER_S
        return until if until > time.time() else 0.0

    def hear_early(self, said: str, shot: mac_actions.Shot) -> None:
        """At a short pause in speech (voice.EARLY_S), before the pause that acts: sends the
        request hear() will send first about these words from another thread, with a Jev
        client of its own, so that at the pause its answer is ready or on its way. It only
        asks: hear() decides and acts, on this thread, and uses the answer only if it makes
        the same request."""
        said = clean(said)
        old, self._early = self._early, None
        if not said:
            return
        same = old if old and old.said == said else None  # Whisper heard the same words again
        sent = same.sent if same else time.time()
        request, follow, pending = self._hear_request(said, shot, False, sent)
        if self._heard and self._heard[0] == (said, bool(follow), bool(pending)):
            return  # hear() has the answers for these words already
        key = request_key(request)
        if same and same.key == key:
            self._early = same  # asked already
            return
        if self._early_asks and not self.jev.parallel:
            return  # a server that may answer one request at a time would queue it behind those
        self._early = Early(said, key, self._ask_early(request), sent)

    def _first_answers(self, request: tuple, early: Early | None) -> tuple[dict, float, dict]:
        """Jev's answers to hear()'s first request: those of the early request if it was this
        same request (waiting for them if they are still on the way: on a server that answers
        side by side, up to EARLY_MAX_S), else asked now.
        Returns (answers, ms, how), how saying for the log where they came from."""
        how: dict = {}
        if early and early.key != request_key(request):
            how = {"early": "not used: the request changed"}
        elif early:
            t = time.time()
            try:  # (one on a stalled connection would hold the pause for the client's timeouts)
                with clock.span("ask", "sent early"):
                    a, ms = early.answer.result(EARLY_MAX_S if self.jev.parallel else None)
            except Exception as e:  # asked again here
                if not early.answer.done():
                    print(f"  (no early answer {EARLY_MAX_S:g} s after the pause: asked again)")
                    how = {"early": f"no answer {EARLY_MAX_S:g} s after the pause, asked again"}
                else:
                    how = {"early": "failed, asked again: " + (
                        str(e) if isinstance(e, decide.DecisionError) else type(e).__name__)}
            else:
                waited = (time.time() - t) * 1000
                print(f"  (asked early, {(t - early.sent) * 1000:.0f} ms before the pause; "
                      f"waited {waited:.0f} ms for the answer)")
                return a, ms, {"early": "used", "early_sent_ms_before": round(
                    (t - early.sent) * 1000), "early_wait_ms": round(waited)}
        a = self.jev.ask(*request)
        return a, self.jev.last_ms, how

    def _ask_early(self, request: tuple) -> Future:
        """Asks Jev from a thread of its own, with a client of its own (a Jev is for one
        thread): a Future of (answers, ms). Nothing else happens there."""
        answer: Future = Future()
        answer.set_running_or_notify_cancel()
        jev = self._early_jev()

        def ask() -> None:
            try:
                a = jev.ask(*request)
                answer.set_result((a, jev.last_ms))
            except BaseException as e:  # hear() then asks itself
                answer.set_exception(e)
            finally:
                self._early_done(jev, asked=True)

        try:
            threading.Thread(target=ask, daemon=True, name="early-request").start()
        except RuntimeError as e:  # no thread to be had: hear() asks itself
            self._early_done(jev, asked=True)
            answer.set_exception(e)
        return answer

    def _early_jev(self) -> Jev:
        """An idle client for an early request, its connection open if it was warmed, or a new
        one (when a request sent earlier is still out on another)."""
        with self._early_lock:
            self._early_out += 1
            self._early_asks += 1
            return self._early_jevs.pop()[0] if self._early_jevs else self.jev.clone()

    def _early_done(self, jev: Jev, asked: bool) -> None:
        """A client for the early requests is idle again, after a request or after connecting."""
        with self._early_lock:
            self._early_out -= 1
            self._early_asks -= asked
            if len(self._early_jevs) < EARLY_CLIENTS:
                self._early_jevs.append((jev, time.time(), asked))
                return
        jev.close()

    def warm_early(self) -> None:
        """Connects clients for the early requests ahead of time, in the background, so they
        don't wait for a TLS handshake: EARLY_CLIENTS of them, and again any whose connection
        the server may have closed: idle EARLY_IDLE_S since its last request, or, if it has
        carried none, EARLY_FRESH_S since it connected. Called when you start talking."""
        with self._early_lock:
            now = time.time()

            def warm(jev: Jev, since: float, asked: bool) -> bool:
                return (jev.conn is not None and jev.conn.sock is not None
                        and now - since <= (EARLY_IDLE_S if asked else EARLY_FRESH_S))
            stale = [j for j, *rest in self._early_jevs if not warm(j, *rest)]
            self._early_jevs = [e for e in self._early_jevs if warm(*e)]
            missing = EARLY_CLIENTS - len(self._early_jevs) - len(stale) - self._early_out
            todo = stale + [self.jev.clone() for _ in range(max(0, missing))]
            self._early_out += len(todo)

        def connect(jev: Jev) -> None:
            try:
                jev.close()
                jev.connect()
            finally:
                self._early_done(jev, asked=False)

        for jev in todo:
            threading.Thread(target=connect, args=(jev,), daemon=True,
                             name="early-connect").start()

    def take_up(self) -> None:
        """From here on it deals with something new. That has a stop of its own: one that comes late for the last
        thing stops nothing else."""
        self._stop, self.busy = threading.Event(), True

    def hear(self, said: str, shot: mac_actions.Shot, final: bool = False) -> bool:
        """At a pause in speech (or typed input). Asks Jev whether it's a finished command and
        acts if so. Returns True when what was said is dealt with."""
        now, times = time.time(), clock.Tally().go()
        spoke, self.spoke, self.acted, self.pursued = self.spoke or now, None, 0.0, False
        with clock.span("said", clean(said)) as span:
            span.more = {"time": time.strftime("%H:%M:%S"), "waited": round(now - spoke, 3)}
            clock.lap()  # the time before this isn't the first record's
            if not self.busy:
                self.take_up()
            try:  # (leaving: the app has gone)
                dealt = self.leaving or self._stop.is_set() or self._hear(said, shot, final)
            finally:
                self.busy = self.acting = False
        if self.acted and not self.pursued:  # (a goal sums itself up: finish, rest)
            print(f"  time: first action {self.acted - spoke:.2f} s after the last word; "
                  f"{times.stop()}")
        return dealt

    def _hear(self, said: str, shot: mac_actions.Shot, final: bool) -> bool:
        said = clean(said)
        if not said:
            return final
        early, self._early = self._early, None
        early = early if early and early.said == said else None  # sent at a short pause
        request, follow, pending = self._hear_request(said, shot, final,
                                                      early.sent if early else None)
        heard = (said, bool(follow), bool(pending))
        how: dict = {}  # whether the answers came from the early request (for the log)
        if self._heard and self._heard[0] == heard:  # same words as at the last pause
            _, a, state, ms = self._heard
        else:
            a, ms, how = self._first_answers(request, early)
            state = request[0]
            self._heard = (heard, a, state, ms)
        fin, has = decide.noul(a, "finished"), decide.noul(a, "has_command")
        joins = decide.noul(a, "continues_last") if follow else 0.0
        commands = self.commands_in(a, said)
        record = {"kind": "listen", "said": said, "end_of_speech": final, "ms": round(ms),
                  "finished": fin, "has_command": has, "continues_last": joins,
                  "commands": commands, "state": state, "answers": a, **how}

        dropped = None  # the risky step that waited, dropped for a new command said instead
        if pending:
            reply, sure = top(a, "reply")  # yes, no, new_command or unclear
            if reply == "yes" and sure >= CONFIRMS:
                self.pending = self._heard = None
                print(f"heard> {said}   [{ms:.0f} ms, yes {sure:.2f}]")
                if self.goal and self.goal.open:  # a goal's job waited for it: then it goes on
                    self.pursue(self.goal, after=lambda: self.confirmed(pending, shot, record))
                else:
                    self.confirmed(pending, shot, record)
                return True
            if fin >= FINISHED or final:
                # Only words that ask for something drop the step for a new command, and a "no"
                # may ask for something too ('no, open Notes instead'). A question about the step
                # ('what does that button do') or talk not meant for the agent leaves it waiting.
                asks = has >= HAS_COMMAND
                if reply != "no" and not (reply == "new_command" and asks):
                    # unclear, a yes it isn't sure of, or no command in the words
                    print(f"  … [{ms:.0f} ms] {said!r}: not a clear yes, no or new command "
                          f"({reply or 'no answer'} {sure:.2f}, command {has:.2f}), still "
                          f"waiting to {pending.desc}")
                    self.sound("waiting")  # the step still waits for a yes: heard, not looked at
                    self._heard = None  # dealt with: these words are not joined to the next
                    self.log.save({**record, "decision": f"still waiting: {pending.desc}"}, shot)
                    return True
                self.pending = self.last = None  # what comes next is not more of that command
                self.running = None  # nor of the recipe that step was in
                joins = 0.0  # the reply was about that step, not more of the command
                self.memory.amend(pending.command, pending.steps + [
                    f"did not {pending.desc}: " + ("the user said no" if reply == "no" else
                                                  "the user asked for something else")])
                record["dropped"] = pending.desc
                goal = self.goal if self.goal and self.goal.open else None
                if goal:  # the job that step was in is over
                    goal.did = [*pending.steps, f"not this: {pending.desc}. The person " + (
                        "said no to it" if reply == "no" else "wanted something else first")]
                    goal.over(goal.open, False)
                    goal.resting, goal.since = True, time.time()
                if goal and reply == "no":  # it goes on without that, and with what else was said
                    print(f"heard> {said}   [{ms:.0f} ms, no {sure:.2f}]\n"
                          f"    Not confirmed, so I didn't {pending.desc}.")
                    self._heard = None
                    self.log.save({**record, "decision": f"declined: {pending.desc}"}, shot)
                    goal.heard.append(said)
                    self.pursue(goal)
                    return True
                # (the words "Not confirmed" mark the take for tools/record_demo.py, as before)
                if reply == "no" and not asks:  # just "no": dealt with
                    print(f"heard> {said}   [{ms:.0f} ms, no {sure:.2f}]\n"
                          f"    Cancelled. Not confirmed, so I didn't {pending.desc}.")
                    if link.on():
                        self.tell("OK, I won't.", 3.0)
                    self._heard = None
                    self.log.save({**record, "decision": f"declined: {pending.desc}"}, shot)
                    return True
                print(f"  … [{ms:.0f} ms] {said!r}: " + (
                    f"no ({sure:.2f}) and a command ({has:.2f}). Cancelled. Not confirmed, so I "
                    f"didn't {pending.desc}" if reply == "no" else
                    f"a new command ({sure:.2f}). Not confirmed, so I dropped the step that "
                    f"waited: {pending.desc}"))
                dropped = pending

        if (self.goal_reply(a, said, shot, record, fin >= FINISHED or final)
                or self.recipe_words(a, said, shot, record, fin >= FINISHED or final, has, joins)
                or self.goal_words(a, said, shot, record, fin >= FINISHED or final, has, joins)):
            return True
        if joins < CONTINUES and has < HAS_COMMAND:
            print(f"  … [{ms:.0f} ms] {said!r}: not a command ({has:.2f})")
            self.log.save({**record, "decision": "not a command"}, shot)
            if self.typed:
                self.tell("I don't see what to do in that. Say what you want done.")
            return final
        if fin < FINISHED and not final:
            print(f"  … [{ms:.0f} ms] {said!r}: not finished ({fin:.2f}), listening")
            self.log.save({**record, "decision": "wait"}, shot)
            return False
        self._heard = None
        # the "not understood" sound may come for these words until a step is done for them;
        # never for words cut off, acted on only because the speech ended ('Open the')
        self._unsure_sound = fin >= FINISHED
        if joins >= CONTINUES:
            command = f"{follow['said']} {said}"
            self.log.save({**record, "decision": f"continues: {command}"}, shot)
            print(f"heard> {said}   [{ms:.0f} ms] continues: {command}")
            self.note_done(command, self.run(command, shot, continuing=follow), more=True)
            return True
        self.log.save({**record, "decision": "act"}, shot)
        print(f"heard> {said}   [{ms:.0f} ms, finished {fin:.2f}]")
        self.run_all(commands, shot, (a, state, ms) if len(commands) == 1
                     and not self.leans_to(a, dropped) else None)
        return True

    def confirmed(self, pending: Pending, shot: mac_actions.Shot, record: dict) -> bool:
        """The user said yes to a risky step: it is done, and the rest of its command, and of the
        recipe it was in. Returns whether that worked."""
        self.begins()
        if not pending.steps:  # the command's first step: it starts acting now
            self.sound("acting")
        if link.on():
            self.show(f"OK: {pending.desc}.", 3.0)  # instead of its question
        self.acted = self.acted or time.time()
        try:
            with clock.span("act", pending.action or ""):
                result = pending.do()
        except (ValueError, RuntimeError, KeyError) as e:
            result = f"failed: {e}"
        else:  # a mouse step's key is (action, point)
            key = pending.key if isinstance(pending.key, tuple) else ()
            act, at = key if len(key) == 2 else ("", None)
            self.memory.did(pending.command, act, pending.desc,
                            at if isinstance(at, tuple) else None, shot, result)
        print(f"    -> {result}")
        self.log.save({**record, "decision": f"confirmed: {pending.desc}", "result": result}, shot)
        ok = not result.startswith("failed")
        if not ok:
            self._remember(pending.command, pending.steps + [f"{pending.desc}: {result}"])
        elif pending.finishes or len(pending.steps) + 1 >= pending.need:
            self._remember(pending.command, pending.steps + [pending.desc])
        else:
            settle(0.15, "after an action")
            ok = pending.then() if pending.then else self.run(
                pending.command, continuing=pending.continuing, confirmed=True,
                          steps=pending.steps + [pending.desc], done={pending.key},
                          need=pending.need)
        if self.running and not self.pending and not result.startswith("failed"):
            ok = self.follow(self.running)  # the recipe that waited for this yes
        return ok

    @staticmethod
    def commands_in(a: dict, said: str) -> list[str]:
        """The commands in what was said, by the answers about it. A new one starts at a break
        point Jev says starts one, unless the part after it corrects the one before ('open Notes,
        no, Mail' is one command)."""
        words = said.split()
        cuts = [i for k, i in enumerate(break_points(words))
                if decide.noul(a, f"split_{k}") >= SPLIT
                and decide.noul(a, f"corrects_{k}") < CORRECTS]
        return split_commands(words, cuts) or [said]

    def run_all(self, commands: list[str], shot: mac_actions.Shot | None, first) -> bool:
        """Carry out the commands of one sentence, in order. first: the answers about what was
        said, for a sentence of one command (with several, they mix the commands up: 'open
        Firefox. close the tab' pressed cmd+w first), unless they point at a step dropped for
        these words (leans_to). Returns whether all of them were done."""
        for n, command in enumerate(commands, 1):
            if len(commands) > 1:
                print(f"  command {n}/{len(commands)}: {command}")
            if n > 1 and self._to_page:
                self.await_opened(*self._to_page)  # 'open YouTube and find ...': its page first
            run = self.recall(command) if len(commands) > 1 else None
            ok = self.follow(run) if run else self.run(command, shot if n == 1 else self._after,
                                                       first=first)
            self.note_done(command, ok)
            if not ok:
                if n < len(commands):
                    print("  Stopped; the rest of what you said was not done.")
                return False
        return True

    # ------------------------------------------------------------ recipes (recipes.py)

    def tell(self, text: str, secs: float = 6.0) -> None:
        """Say something on the screen, in a bubble by the gold pointer (for `secs`, or until the
        next thing it says), and in the terminal."""
        print(f"  {text}")
        link.out(tells=text)
        self.show(text, secs)

    def show(self, text: str, secs: float) -> None:
        """The same, only on the screen. It begins with a capital, as a job in words does not."""
        say = getattr(self.mac, "say", None)
        if say:
            say(text[:1].upper() + text[1:], secs)

    def note_done(self, command: str, ok: bool, more: bool = False) -> None:
        """A command was carried out (`more`: said on top of the one before it): kept for
        'remember that', for the lesson, and for a step of a recipe the user is showing."""
        if not ok:
            if self.lesson:
                self.tell("That didn't work, so I left it out. Show me another way.")
            return
        if self.running and self.running.stuck:
            self.running.shown = self.running.shown[:-1 if more else None] + [command]
        if self.lesson:
            self.lesson.steps = self.lesson.steps[:-1 if more else None] + [command]
            print(f"  (step {len(self.lesson.steps)} of «{self.lesson.goal}»)")
        self.recent = ([x for x in self.recent if time.time() - x[0] < RECENT_S][:-1 if more else None]
                       + [(time.time(), command)])[-recipes.MOST_STEPS:]

    def recipe_words(self, a: dict, said: str, shot: mac_actions.Shot, record: dict,
                     finished: bool, has: float, joins: float) -> bool:
        """What was said is about recipes: the answer to its question about a detail, teaching,
        or a command that a saved recipe carries out. True when it is dealt with."""
        run = self.running
        if run and run.ask:
            words = (recipes.answer(self.jev, run, said, phrases)
                     if time.time() - run.since < ANSWER_S else None)
            if words:
                print(f"heard> {said}   ({run.ask}: {words})")
                self._heard = None
                run.values[run.ask], run.ask = words, ""
                self.log.save({**record, "decision": f"a detail: {words}"}, shot)
                self.follow(run)
                return True
            if finished and has >= HAS_COMMAND:
                self.running = None  # another command instead
        if not finished:
            return False
        what, sure = top(a, "teach")
        if what not in (None, "none") and sure >= recipes.TEACH:
            print(f"heard> {said}   [{record['ms']} ms, {what} {sure:.2f}]")
            self._heard = None
            self.log.save({**record, "decision": f"recipes: {what}"}, shot)
            self.teaching(what, said)
            return True
        found, sure = None, 0.0
        if self.book.recipes and not self.lesson and joins < CONTINUES:
            found, sure = self.book.found(a.get("recipe"))
        start = self.started(found, said) if found else None
        if start:
            print(f"heard> {said}   [{record['ms']} ms, recipe {sure:.2f}]")
            self._heard = None
            self.log.save({**record, "decision": f"recipe: {found.title}"}, shot)
            self.note_done(said, self.follow(start, shot))
            return True
        return False

    def started(self, r: recipes.Recipe, said: str) -> recipes.Running | None:
        """A recipe with the details the user said; None when they want something else after all,
        such as one of its steps, or more than it does (or a detail is missing for a goal or its
        job: the language model finds a way then, instead of a question)."""
        values = recipes.fill(self.jev, r, said, phrases)
        if values is None or (r.missing(values) and (self.at_work or r.true_when and self.planner)):
            return None
        return recipes.Running(r, values, said=said)

    def recall(self, command: str) -> recipes.Running | None:
        """One command of several in a sentence: the saved recipe it means, if any."""
        q = None if self.lesson else self.book.recall_question()
        if not q:
            return None
        found, _ = self.book.found(self.jev.ask({"what_the_user_said": command},
                                                {"recipe": q}).get("recipe"))
        return self.started(found, command) if found else None

    def teaching(self, what: str, said: str) -> None:
        """The user teaches: starts or ends a lesson, has the last commands remembered, takes
        back a step, shows how a stuck recipe goes on, or has a recipe forgotten."""
        lesson = self.lesson
        if what == "show":
            goal = recipes.goal_of(self.jev, said, phrases)
            if not goal:
                self.tell("What is it called? Say: let me show you how to ...")
                return
            self.lesson, self.running = recipes.Lesson(goal), None
            self.tell(f"Learning: {goal}. Say the steps, then \u201cthat's it\u201d.")
        elif what == "end" and lesson:
            self.lesson = None
            self.learned(lesson.goal, lesson.steps)
        elif what == "undo" and lesson:
            gone = lesson.steps.pop() if lesson.steps else None
            self.tell(f"Left out: {gone}" if gone else "There is no step to leave out yet.")
        elif what == "cancel" and lesson:
            self.lesson = None
            self.tell("Stopped learning. Nothing was saved.")
        elif what == "remember":
            goal = recipes.goal_of(self.jev, said, phrases)
            now = time.time()
            steps = [c for t, c in self.recent if now - t < RECENT_S]
            if not goal:
                self.tell("What should I call it? Say: remember that as ...")
            else:
                self.learned(goal, recipes.parts(self.jev, goal, steps))
        elif what == "forget":
            title, _ = top(self.jev.ask({"what_the_user_said": said}, {
                "recipe": self.book.recall_question() or {"type": "choice", "criteria": {"none": None}}}),
                "recipe")
            found = self.book.offered().get(title or "")
            if found:
                self.book.forget(found)
            self.tell(f"Forgotten: {found.title}" if found else "I don't know that one.")
        elif what == "go on" and self.running and self.running.stuck:
            run = self.running
            if run.shown:  # that is how the step goes from now on
                run.recipe.steps[run.step:run.step + 1] = [
                    recipes.unfill(c, run.values) for c in run.shown]
                self.book.save(run.recipe)
                self.tell("Got it. I'll do it that way next time.")
            run.step += max(1, len(run.shown))
            run.stuck, run.shown = False, []
            self.follow(run)

    def learned(self, goal: str, steps: list[str]) -> None:
        """Save what was taught, and show it."""
        if not steps:
            self.tell("I have no steps for that, so nothing was saved.")
            return
        r = recipes.learn(self.jev, goal, steps, phrases)
        self.book.save(r)
        self.tell(f"Learned: {r.title}")
        for n, s in enumerate(r.steps, 1):
            print(f"    {n}. {recipes.BLANK.sub(lambda m: f'({m[1]})', s)}")

    def follow(self, run: recipes.Running, shot: mac_actions.Shot | None = None) -> bool:
        """Carry out a recipe from its next step on: each step as if the user had said it, with
        its check. It asks on screen for a detail nobody said, waits for a yes where a command
        would, and stops at a step that doesn't work, for the user to show."""
        r = run.recipe
        missing = r.missing(run.values)
        if missing:
            run.ask, run.since, self.running = missing[0], time.time(), run
            self.sound("waiting")
            self.tell(recipes.ASK[r.blanks[run.ask]])
            return False
        steps, self.running = r.commands(run.values), None
        if r.true_when and self.planner and not self.at_work:  # a goal reached before: it is
            # checked at the end, and the language model helps where the recipe doesn't do
            return self.pursue(goals.Goal(
                run.said or r.goal, r, run.values, [goals.Job(s) for s in steps[run.step:]],
                recipes.filled(r.true_when, run.values), place=self.mac.region()), shot)
        print(f"  recipe: {r.title}")
        while run.step < len(steps):
            command = steps[run.step]
            print(f"  step {run.step + 1}/{len(steps)}: {command}")
            if self._to_page:
                self.await_opened(*self._to_page)
            if not self.run(command, shot or self._after):
                if self.pending:  # a risky step: it goes on after the user's yes
                    run.step, self.running = run.step + 1, run
                    return False
                if self._stop.is_set():  # no fault of the recipe
                    return False
                self.book.count(r, False)
                if self.at_work:  # the language model finds another way
                    return False
                run.stuck, run.shown, run.since, self.running = True, [], time.time(), run
                self.tell(f"I'm stuck at: {command}. Show me, then say \u201cgo on\u201d.")
                return False
            run.step, shot = run.step + 1, None
        self.book.count(r, True)
        print(f"  recipe done: {r.title}")
        return True

    # ------------------------------------------------------------ goals (goals.py)

    @property
    def written(self) -> str:
        """The text that the job under way types, or the next one when none is, if the language
        model wrote one for it."""
        g = self.goal if self.at_work else None
        job = g and (g.open or (g.plan[0] if g.plan else None))
        return job.text if job and not job.typed else ""

    @property
    def at_work(self) -> bool:
        """It is working on a goal: the commands it carries out now are the goal's jobs."""
        return bool(self.goal and self.goal.working)

    def waiting_goal(self) -> goals.Goal | None:
        """The goal that waits for the answer to its question, or, stopped, for "go on"."""
        g = self.goal
        if g and not g.working and time.time() - g.since > goals.WAIT_S:
            self.goal = g = None
        return g if g and not g.working and (g.ask or g.resting) else None

    def goal_reply(self, a: dict, said: str, shot: mac_actions.Shot, record: dict,
                   finished: bool) -> bool:
        """What was said is for the goal that waits: the answer to its question, "go on", or that
        the user gives it up. True when it is dealt with."""
        goal = self.waiting_goal()
        what, sure = top(a, "goal_reply") if goal and finished else (None, 0.0)
        if what in (None, "none") or sure < goals.REPLY:
            return False
        print(f"heard> {said}   [{record['ms']} ms, {what} {sure:.2f}]")
        self._heard = None
        self.log.save({**record, "decision": f"goal: {what}"}, shot)
        if what == "drop":
            self.goal = None
            self.tell(f"OK, I'll leave it: {goal.said}")
        else:
            goal.heard.append(said)
            self.pursue(goal)
        return True

    def goal_words(self, a: dict, said: str, shot: mac_actions.Shot, record: dict,
                   finished: bool, has: float, joins: float) -> bool:
        """What was said is a goal, not a command: work on it. True when it is dealt with."""
        if not (self.planner and finished and joins < CONTINUES
                and goals.is_goal(a, has, HAS_COMMAND)):
            return False
        print(f"heard> {said}   [{record['ms']} ms, a goal]")
        self._heard = None
        self.log.save({**record, "decision": "a goal"}, shot)
        self.sound("acting")
        self.tell(f"On it: {said}", 30.0)
        self.pursue(goals.Goal(said, place=self.mac.region()), shot)
        return True

    def pursue(self, goal: goals.Goal, shot: mac_actions.Shot | None = None, after=None) -> bool:
        """Work on a goal, job by job, until it is reached or waits for the user: for an answer,
        for a yes or, stopped, for "go on". `after`: what a yes just allowed, the rest of the job
        that waited for it. Returns whether the goal is reached."""
        self.goal, self.pursued = goal, True
        if goal.app and self.mac.front_app()[0] != goal.app:  # back to where it was, before something came up
            self.mac.open_app(goal.app)
        goal.app, self._front, self.came, self.why, self.stepped = "", None, None, "", ("", 0.0)
        self._after = None  # (the last look of what was done before isn't the screen now)
        goal.working, goal.resting, goal.ask, goal.turns = True, False, "", 0
        goal.times.go()
        if not self.busy:  # (by itself, not for something that was just said)
            self._stop = threading.Event()
        self.begins()
        self.jev.patient = NETWORK_S  # a goal doesn't end because one request got lost
        self._overheard = ("", "")
        over, ears = threading.Event(), None
        if self.ears:  # "stop" is heard while it works
            ears = threading.Thread(target=self.ears, args=(over,), daemon=True, name="ears")
            ears.start()
        try:
            with clock.span("goal", goal.said):
                return self._pursue(goal, shot, after)
        except KeyboardInterrupt:  # Ctrl-C stops the goal; pressed again, the agent
            return self.rest(goal, "Stopped.")
        except (goals.PlannerError, decide.DecisionError) as e:
            return self.rest(goal, f"I can't go on now: {str(e).rstrip('.')}.")
        except Exception:  # its job isn't left open: a yes to something else would take it up again
            if goal.open:
                goal.over(goal.open, False)
            goal.resting = True
            raise
        finally:
            over.set()
            if ears:
                ears.join(2.0)
            goal.working, goal.since = False, time.time()
            self.jev.patient = 0.0
            goal.times.stop()
            self.last = None  # what is said next is not more of its last job

    def _pursue(self, goal: goals.Goal, shot: mac_actions.Shot | None, after) -> bool:
        if after:
            goal.did = []
            ok = after()
            if self.pending:
                return self.wants_yes(goal)
            goal.over(goal.open, ok)
            shot = None
        about = None if goal.answers or goal.recipe else self.workers.submit(self.about_goal, goal)
        new = False  # the plan has just come, and the person has been told what it does now
        while True:
            if self._stop.is_set():
                return self.rest(goal, self.why or "Stopped.")
            if goal.plan and goal.plan[0].call and not goal.heard:  # a recipe looks by itself
                last = goal.jobs[-1] if goal.jobs else None
                if self.to_read(last) and not goal.has_seen(last):  # (what the job before it was to read is still in front)
                    shot = shot if shot is not None and shot.things else self.look_now()
                    goal.saw(*self.told(shot, True, goal.after(last)))
                self.by_recipe(goal, shot, new)
                new = False
                if self.pending:
                    return self.wants_yes(goal)
                shot = self._after
                continue
            if shot is None or self.small_steps(shot.app) and not shot.things:
                shot = self.look_now()
            if not goal.jobs and shot.app == "Finder":
                goal.here = str((shot.context or {}).get("window_title") or "")
            if about:
                with clock.span("ask", "the memory"):
                    about = about.result()  # (None: it is there)
            last, first, ready = goal.jobs[-1] if goal.jobs else None, None, False
            if goal.plan and not goal.heard:  # what comes next is known
                ready, first, shot = self.go_on(goal, shot)
                if ready and self.to_read(last):
                    goal.saw(*self.told(shot, True, goal.after(last)))
            elif goal.done and not goal.heard and last and last.worked and self.reached(
                    goal, shot, goal.done.say) and not goal.heard:
                self.finish(goal, goal.done)
                return True
            if not ready:
                shot = self.next_jobs(goal, shot)
                if self.goal is None:
                    return True
                if goal.ask or goal.resting:
                    return False
                new = True
            if not goal.plan or goal.heard or self._stop.is_set() or goal.plan[0].call:
                continue
            job, new = goal.begin(), False
            if ready:
                self.show(job.command, 30.0)
            print(f"  job {job.n}: {job.command}")
            with clock.span("job", job.command):
                ok = self.carry_out(job, shot, first)
            if self.pending:
                return self.wants_yes(goal)
            if job.known and not ok and NOTHING not in " ".join(goal.did):
                goal.plan.clear()  # (none of those files there this time is no trouble)
            tabs = self.atomizer.tabs
            if ok and not job.call and tabs.front and tabs.front.page:  # (one by a recipe says so itself)
                tabs.belongs(tabs.front, book.site(tabs.front.page), job.command)
            goal.tabs = tabs.lines()
            goal.over(job, ok)
            shot = None

    def by_recipe(self, goal: goals.Goal, shot: mac_actions.Shot | None, new: bool = False) -> None:
        """The next job, which is a recipe with its details. One that has to wait for its page goes to the
        end of the row with all it knows, but before what follows on that same site. Where one fails, the others go on: only what was to follow on
        that same site is left out, and the language model hears of it."""
        job = goal.begin()
        self.take_over(goal, job)
        if not new:
            self.show(job.command, 30.0)
        print(f"  job {job.n}: {job.command}")
        self._after = None

        def put_back() -> None:  # it goes on from here, with all it knows
            goal.jobs.pop()
            goal.plan.insert(0, job)
            goal.did = []
        try:
            with clock.span("job", job.command):
                ok = self.carry_out(job, shot)
        except decide.DecisionError:
            put_back()
            raise
        if self.pending:
            return
        if ok is None:
            print("  put aside")
            goal.jobs.pop()
            goal.plan.insert(next((i for i, j in enumerate(goal.plan) if j.call and j.call.at == job.call.at),
                                  len(goal.plan)), job)
            goal.did = []
            return
        if not ok and self._stop.is_set():
            put_back()
            return
        goal.over(job, ok)
        goal.tabs = self.atomizer.tabs.lines()
        if not ok:
            left = [j for j in goal.plan if j.call and job.call.at and j.call.at == job.call.at]
            goal.plan = [j for j in goal.plan if j not in left]
            goal.news += [f"Not begun, as the job before it on that site failed: «{j.command}»" for j in left]

    def look_now(self) -> mac_actions.Shot:
        """The screen as a job of a goal left it: by its own words where the next one goes on in small
        steps (near), anything else as for a command. The job's own last look, if it made one after
        its last step, but not a picture of where small steps go on: an app that it opened may have
        been in front already, with its window still to come."""
        m, shot, self._after = self.mac, self._after, None
        if self._to_page:
            shot = self.await_opened(*self._to_page)
        if not (shot and shot.things) and hasattr(m, "window_nodes"):
            self.in_front()
            shot = self.near() if self.small_steps(self._front[0]) else shot
        return shot if shot and (shot.things or shot.jpeg_b64) else self.look(fresh=True)

    @staticmethod
    def small_steps(app: str) -> bool:
        """Whether a job of a goal goes in small steps (in_steps) with this app in front: not in Finder,
        where files are picked out many at once."""
        return app != "Finder"

    def go_on(self, goal: goals.Goal, shot: mac_actions.Shot
              ) -> tuple[bool, tuple | None, mac_actions.Shot]:
        """Whether the next job of the plan can begin, as the one before it is done; then the answers
        about it, if they were asked already, and the look they go by. A job in small steps says itself
        when it is done (in_steps). For work on files and in apps the decision model looks for its
        result on the screen (Job.until), while the first questions about the next job are out. A page
        may still be on its way, so it looks once more before it says no."""
        last = goal.jobs[-1] if goal.jobs and goal.answers else None
        if not last or not last.until or shot.things:
            return not last or bool(last.worked), None, shot
        for again in (False, True):
            if again:
                settle(STILL_COMING, "a page on its way")
                was, shot = shot, self.look_now()
                if same_view(was, shot):
                    break
            there = self.workers.submit(self.holds, last.until, shot)
            a, state = self.ask(goal.plan[0].command, shot, [], listen=True, look=False)
            first = a, state, self.jev.last_ms
            if there.result():
                last.worked = True
                return True, first, shot
            if not last.worked or shot.app not in mac_actions.BROWSERS:
                break
        if last.worked:
            last.worked = False
            goal.news.append(f"But the screen doesn't show this: {last.until}")
        return False, None, shot

    def holds(self, statement: str, shot: mac_actions.Shot, enough: float = HOLDS) -> bool:
        """Whether a statement about the screen is true of it, on a connection of its own."""
        jev = self._early_jev()
        try:
            self.with_picture(shot)
            state = {**screen_now(shot), "text_on_screen": [t.text for t in shot.lines][:MOST_LINES],
                     "screen": "`screen` is a screenshot of the user's display right now"}
            a = jev.ask(state, {"holds": {"type": "noul", "instructions":
                                          f"This is true of the screen as it is now: {statement}"}},
                        {"screen": Image(shot.jpeg_b64, shot.width, shot.height)})
            self.log.save({"kind": "goal", "until": statement, "ms": round(jev.last_ms),
                           "decision": f"{decide.noul(a, 'holds'):.2f}"}, shot)
            there = decide.noul(a, "holds") >= enough
            print(f"  ({'there' if there else 'not there'}: {statement})")
            return there
        finally:
            self._early_done(jev, asked=True)

    def told(self, shot: mac_actions.Shot, whole: bool, when: str = "The screen now"
             ) -> tuple[str, Image | None]:
        """The screen for the language model: its words, and a picture, but not of a page that tells
        enough in words. whole: a job was there to read it, so all the words of the page or the
        document in front go along, not only those in view."""
        page, T = shot.app in mac_actions.BROWSERS, []
        if whole and hasattr(self.mac, "window_nodes") and not shot.drawn:
            self._front = self.mac.front_app(self._front)
            T = self.and_seen(shot, eyes.things(self.mac.window_nodes(
                self._front[1], letters=goals.READ), page, goals.READ))
            if keeps_back(T):
                T = self.further_down(shot, T)
        if page and len(eyes.words(T or shot.things, goals.PAGE)) >= goals.FEW_WORDS:
            return in_words(shot, when, T), None
        self.with_picture(shot)
        return in_words(shot, when, T), Image(*shot.crop(0, 0, 1, 1, goals.PICTURE_PX))

    @staticmethod
    def to_read(job: goals.Job | None) -> bool:
        """The language model wants all the words of the screen as this job left it. A recipe that ends with reading has given
        them to it already."""
        return bool(job and job.read and not (job.call and atomizer.reads(job.call.recipe)))

    def at_rest(self, shot: mac_actions.Shot) -> mac_actions.Shot:
        """A page that came just now, once it is there: a look takes a tenth of a second, an answer of the language model
        that it has to wait for the page a second and more."""
        def shows(s: mac_actions.Shot) -> int:
            return sum(not t.own for t in s.things)
        while (shot.app in mac_actions.BROWSERS and shot.things and not self._stop.is_set()
               and time.time() - self.page_since[1] < goals.COMES_S):
            settle(goals.MOMENT, "a page on its way")
            last, shot = shot, self.near()
            if shot.page == last.page and not eyes.loading(shot.things) and shows(last) and not self.atomizer.tabs.stale and (
                    abs(shows(shot) - shows(last)) <= 0.05 * shows(last)):
                break
        return shot

    def next_jobs(self, goal: goals.Goal, shot: mac_actions.Shot) -> mac_actions.Shot:
        """The next jobs (goal.plan), from the language model. Returns the look they go by (a new
        one after a wait). There are none when the goal is reached (self.goal is None), when it
        asked the user something (goal.ask), or when it was told to stop. A goal that its recipe
        reached needs no language model."""
        if (goal.recipe and not goal.answers and not goal.heard and not goal.plan
                and all(j.worked or j.known for j in goal.jobs) and self.reached(goal, shot) and not goal.heard):
            self.finish(goal)
            return shot
        if goal.plan and goal.answers:
            goal.news.append("Not done yet: " + "; ".join(f"«{j.command}»" for j in goal.plan) + ".")
        goal.under_way.update({j.command: j.running for j in goal.plan if j.running})  # (it was stopped there)
        goal.plan.clear()  # from here on the language model says what comes next
        since, waited, goal.done, turn = time.time(), 0.0, None, None
        shot = self.at_rest(shot)
        while not self._stop.is_set():
            may_wait = waited < goals.LONGEST
            last = goal.jobs[-1] if goal.jobs else None
            words, picture = self.told(shot, self.to_read(last))
            told = goal.message(words, picture, after=last.n if self.to_read(last) else None if last or goal.ahead else 0)
            asks = re.sub(r"\d\d:\d\d\.", "", "".join(p.get("text", "picture") for p in told))
            if not goal.ways.open("asks", (asks, waited)):  # told the very same, it would answer the same:
                if turn and turn.status == "done":         # so its word counts, or it is at its wits' end
                    self.finish(goal, turn)
                else:
                    self.rest(goal, "I can't get any further with this.")
                return shot
            if goal.turns >= goals.MOST_ANSWERS:
                self.rest(goal, "That was a lot of work, and it isn't done yet.")
                return shot
            turn = self.ask_planner(goal, told, may_wait, () if goal.jobs or goal.answers or goal.recipe else (shot, picture))
            goal.turns += 1
            if turn is None:
                break
            goal.ways.take("asks", (asks, waited))  # (a question that got no answer can be asked again)
            goal.answered(turn)
            if last and turn.status != "wait":
                last.read = False  # (it has been)
            before = {j.command: j.raw for j in goal.jobs if j.call}  # (a job is the same one by its words)
            for job in turn.jobs:
                job.call = self.cook.call(before.get(job.command, job.raw))
                job.command = str(job.call) if job.call else book.in_words(job.raw) or job.command
                job.running = job.call and goal.under_way.pop(job.command, None)
            none = [j for j in turn.jobs if not j.call and book.NAME.fullmatch(j.raw)]
            if none:  # (small steps would make something of it)
                goal.plan = turn.jobs = [j for j in turn.jobs if j not in none]
                goal.news.append("Left out, as there is no such recipe: " + ", ".join(j.raw for j in none) + ". Say such a job in words.")
                if not goal.plan and turn.status == "next":
                    continue
            self.log.save({"kind": "goal", "said": goal.said, "ms": round(self.planner.last_ms),
                           "told": "\n\n".join(p["text"] for p in told if p["type"] == "text"),
                           "answer": turn.raw, **turn.use, "decision": f"{turn.status}: " + (
                               turn.question or "; ".join(j.command for j in turn.jobs))}, shot)
            print(f"  [{self.planner.last_ms:.0f} ms, language model] {turn.status}"
                  + (f": {turn.question}" if turn.status == "ask" else "")
                  + (f" (the last job: {turn.last})" if turn.last else "")
                  + (f"\n  found: {turn.found}" if turn.found else "")
                  + "".join(f"\n  | {row}" for w in goal.results() for row in w.split("\n")[1:]
                            if turn.parts))
            if goal.ahead and not goal.jobs and not (turn.jobs and turn.jobs[0].call):
                self.atomizer.back_to(goal.ahead.app, goal.ahead.tab)  # "this page" is the one that was in front then
                self._after = None
                shot = self.look_now()
            again = [j for j in goal.plan if not goal.ways.open(goal.stands(j), j.command)]
            if again:
                goal.plan = turn.jobs = [j for j in goal.plan if j not in again]
                goal.news.append("Not begun, as it led no further before and nothing is different there now: "
                                 + "; ".join(f"«{j.command}»" for j in again)
                                 + ". Go about it in another way, or close that part with the reason.")
                print("  not begun again: " + "; ".join(j.command for j in again))
                if not goal.plan and turn.status == "next":
                    continue
            if turn.jobs:
                self.workers.submit(self.prepare, turn.jobs)
            if turn.status == "next":
                self.tell(turn.say or turn.jobs[0].command, 30.0)
                for job in turn.jobs[bool(not turn.say):]:
                    print(f"    then: {job.command}")
                return shot
            if turn.status == "wait":  # the page is still loading
                was = shot
                with clock.span("pause", "a page on its way"):
                    stopped = self._stop.wait(goals.LOADING_S)
                if not stopped:
                    shot = self.look_now()
                waited = time.time() - since
                goal.news.append(f"{waited:.0f} s later." + (
                    " Nothing on the screen has changed." if same_view(was, shot) else "") + (
                    " Go on now with what is there." if waited >= goals.LONGEST else ""))
                continue
            if turn.status == "ask":
                goal.ask = turn.question
                self.sound("waiting")
                self.tell(turn.question, goals.WAIT_S)
                return shot
            left = [p.name for p in goal.parts if not p.result]
            if left and not goal.urged:
                goal.urged += 1
                print(f"  not yet: {', '.join(left)}")
                goal.news.append("You said done, but these parts have no result yet: " + "; ".join(left)
                                 + ". Give the jobs for them. One that is over gets its result, one that "
                                 "leads nowhere the reason.")
                continue
            if goal.plan or self.reached(goal, shot, turn.say):  # (first what brings it to the front)
                if goal.heard and not goal.plan:  # said meanwhile: this answer didn't know of it
                    continue
                if not goal.plan:
                    self.finish(goal, turn)
                return shot
        return shot

    def look_up(self, what: list[tuple[str, str]]) -> list[str]:
        """Where in the memory it stands, for each of these things to do: how to do it (looked for in
        the folder "goals" or "skills"), or which kind of website it needs ("websites"). One request
        for all of them, on a connection of its own."""
        jev, q = self._early_jev(), {}
        for n, (said, folder) in enumerate(what):
            q.update(self.notes.questions(said, str(n), folder, deep=folder != "websites"))
        try:
            a = jev.ask({"what_to_do": list(dict.fromkeys(said for said, _ in what))}, q) if q else {}
            return [self.notes.found(a, str(n), folder) for n, (_, folder) in enumerate(what)]
        except decide.DecisionError:
            return [""] * len(what)  # it goes without
        finally:
            self._early_done(jev, asked=True)

    def about_goal(self, goal: goals.Goal) -> None:
        """What the memory has for a new goal, for the language model: how such work is best gone about,
        and the sites that are known of the kind it needs. In the background, while it looks at the
        screen."""
        goal.kind, goal.how_path = self.look_up([(goal.said, "websites"), (goal.said, "goals")])
        goal.known = self.notes.sites(goal.kind) if goal.kind else []
        how = self.notes.note(goal.how_path) if goal.how_path else None
        goal.folders = [goal.kind, *(how.recipes if how else ()), "apps"]
        goal.calls = self.cook.names(*goal.folders)
        goal.how = self.notes.says(goal.how_path)

    def prepare(self, jobs: list[goals.Job]) -> None:
        """Look up what helps with the jobs ahead, while the first of them begins."""
        for job, path in zip(jobs, self.look_up([(j.command, "skills") for j in jobs])):
            job.knows += self.notes.says(path)

    def known_here(self, shot: mac_actions.Shot) -> list[str]:
        """What the memory says about the site and the app in front, and how jobs went there before."""
        site = self.notes.about(shot.page)
        of = ([site] if site else []) + self.notes.of_app(shot.app)
        return [s for n in of for s in n.says] + [str(b) for n in of for b in n.before[:notes.MOST_BEFORE]]

    def learn_from(self, goal: goals.Goal) -> None:
        """Keep what a goal showed about websites and apps, once it is reached: which sites were of use,
        and how the jobs went there that were done. In the background."""
        jev, folder = self._early_jev(), goal.kind or "websites/other"

        def part_at(page: str) -> goals.Part | None:
            return next((p for p in goal.parts if p.site and notes.bare(page).startswith(
                notes.bare(p.site).split("/")[0])), None)
        try:
            for p in goal.parts:
                if p.site and p.good:  # why another one gave nothing can be about this goal alone
                    note = self.notes.own(folder, notes.called(p.name, p.site), p.site)
                    note.trouble = ""
                    self.notes.save(note)
            for n, job in enumerate(goal.jobs):
                if job.learned or not job.worked and not job.call:
                    continue
                job.learned = True
                if job.call:
                    self.cook.count(job.call.recipe, job.tried)
                steps, page = self.what_worked(goal, n)
                p = part_at(page)
                if not page or len(steps) < 2 and not job.call or p and not p.good:
                    continue
                try:  # the language model writes it down as a recipe (book.py), or adds what worked instead to the one
                    path = self.cook.learn(self.planner, job.command, page, steps, folder, *(  # it went by
                        (job.call.recipe, job.tried, job.there, job.never) if job.call else ()))
                except goals.PlannerError as e:
                    print(f"  not written down: {e}")
                    continue
                print(f"  {('repaired:' if job.call else 'a new recipe:') + ' ' + path if path else 'nothing to keep from'} "
                      f"«{job.command[:60]}»")
        except (decide.DecisionError, goals.PlannerError, OSError, KeyError, ValueError, TypeError) as e:
            print(f"  not noted: {e}")
        finally:
            self._early_done(jev, asked=True)

    @staticmethod
    def what_worked(goal: goals.Goal, n: int) -> tuple[list[str], str]:
        """The steps that did a job, if there is something to learn from them, and where. A job without a recipe: its
        small steps. One by a recipe: only if that needed help, by small steps of its own or by the job that did the same
        after it got stuck."""
        job = goal.jobs[n]
        if not job.call:
            page, steps = job.trace or ("", [])
            return list(steps), page or job.page
        at = job.call.at or job.page
        if job.worked:
            return (job.went, at) if any(s.startswith("other: ") for s in job.went) else ([], "")
        again = next((k for k in goal.jobs[n + 1:] if k.worked and not k.call and k.trace and (
            k.instead_of == job.n or book.same_site(k.trace[0], at))), None)
        if not again:
            return [], ""
        again.learned = True  # (it is this same job)
        return [*job.went, "It got stuck there. Then the same was done step by step, without the recipe:",
                *(f"other: {s}" for s in again.trace[1])], at

    def note_wall(self, goal: goals.Goal, page: str) -> None:
        """A site that lets nobody go on without an account: that holds for the next goal, too, whether
        this one is reached or not."""
        host = notes.bare(page).split("/")[0]
        p = next((p for p in goal.parts if p.site and host.endswith(notes.bare(p.site).split("/")[0])), None)
        if p:
            note = self.notes.own(goal.kind or "websites/other", notes.called(p.name, p.site), p.site)
            note.trouble = "it asked for an account"
            self.notes.save(note)

    @clock.timed("plan", lambda turn: turn.status if turn else "stopped")
    def ask_planner(self, goal: goals.Goal, told: list[dict], may_wait: bool, first: tuple = ()) -> goals.Turn | None:
        """The language model's answer; None when the user said to stop, which doesn't wait for
        it. first: nothing was done yet, and this is the screen, and its picture if it goes along: while it thinks, the
        ground is prepared."""
        answer: Future = Future()

        def ask() -> None:
            try:
                answer.set_result(self.planner.next(told, not goal.answers, bool(goal.true_when),
                                                    may_wait, self._stop.is_set))
            except BaseException as e:
                answer.set_exception(e)
        threading.Thread(target=ask, daemon=True, name="planner").start()
        if first:
            self.get_ready(goal, answer, *first)
        while not answer.done():
            if self._stop.wait(0.02):
                return None
        return answer.result()

    def get_ready(self, goal: goals.Goal, plan: Future, shot: mac_actions.Shot, picture: Image | None = None) -> None:
        """While the language model is still at its plan, what the goal surely needs is begun: the decision model picks it from
        the recipes that open their site or their app by themselves, and it goes as far as that can without its details, such as
        setting up a new model or bringing up the page with the form. The job of the plan goes on from there (take_over).
        What was begun before a stop goes on, too, instead of a second one."""
        can, jev = self.cook.beginnings(*goal.folders) if not goal.ahead else {}, self._early_jev()

        def pick() -> str:  # on a connection of its own: neither the plan nor a stop waits for it
            try:
                return goals.beginning(jev, goal, {k: c.recipe.use for k, c in can.items()}, screen_now(shot)) if can else ""
            finally:
                self._early_done(jev, asked=True)
        picked = self.workers.submit(pick)
        while not picked.done() and not plan.done() and not self._stop.wait(0.02):
            pass
        try:
            name = "" if plan.done() or self._stop.is_set() else picked.result()
            if name:
                goal.ahead = goals.Ahead(atomizer.Running(can[name]), shot.app, self.atomizer.tabs.see(shot))
                goal.pages = [(words, picture) for words, _ in goal.pages]  # (the screen of the goal, soon not in front any more)
            if goal.ahead and not plan.done():
                job = goals.Job(str(goal.ahead.run.call), call=goal.ahead.run.call, running=goal.ahead.run)
                print(f"  meanwhile: {job.command}")
                with clock.span("job", job.command):
                    self.atomizer.run(job, None, until=plan.done)
        except decide.DecisionError as e:
            print(f"  (no more is prepared: {e})")
            if goal.ahead:
                self.atomizer.aside(goal.ahead.run, None)
        self._after, goal.did = None, []
        if goal.ahead and not goal.ahead.run.steps:
            goal.ahead = None  # nothing was done, so there is nothing to go on with

    @staticmethod
    def take_over(goal: goals.Goal, job: goals.Job) -> None:
        """The ground was prepared for this job: it goes on from there, now with its details. Not if another job has been at that
        place since: then nothing there is as it was left."""
        run = goal.ahead and goal.ahead.run
        if not run or not job.call or job.running or not book.same_site(job.call.at, run.call.at) and job.call.at != run.call.at:
            return
        if job.call.recipe.paths == run.call.recipe.paths:
            job.running, run.call = run, replace(run.call, details=job.call.details)
        goal.ahead = None

    def in_new_tab(self, shot: mac_actions.Shot, what: str) -> str:
        """Go somewhere in the browser in front as a person does: the button (or the menu command)
        for a new tab, the address or the words typed into its address field, Return."""
        m = self.mac
        plus = next((e for e in shot.elements if e.role == "button"
                     and e.label.strip().lower() in ("new tab", "open a new tab")), None)
        menu = next((i for i in shot.menus or [] if combo_key(i.keys) == combo_key("cmd+t")), None)
        if plus:
            m.click(shot, *plus.center)
        elif menu:
            m.press_menu(menu)
        else:
            m.press_keys("cmd+t")
        end = time.time() + 1.5
        while time.time() < end and not (m.focused_field() or "").startswith("a text field"):
            time.sleep(0.05)
        time.sleep(0.15)
        getattr(m, "fill", m.type_text)(what)  # (a busy browser can lose a letter: google.com/mps)
        m.press_keys("forwarddelete")  # the end that the browser adds from pages visited before
        m.press_keys("return")
        return f"Typed {what!r} into a new tab and pressed Return."

    def ask_first(self, command: str, what: str, steps: list[str], do, then) -> None:
        """An option of a recipe that the person has to say yes to."""
        self.pending = Pending(command, what, do, time.time(), steps, None, ("option", what),
                               action="click", then=then)
        self.sound("waiting")

    def carry_out(self, job: goals.Job, shot: mac_actions.Shot | None, first: tuple | None = None
                  ) -> bool | None:
        """A job of a goal: in small steps where that goes (small_steps), else as if the user had said
        it, by a saved recipe if one does it, or as the commands in it. first: the answers about it, if
        they are there (go_on). Returns whether it was done."""
        if job.call:
            return self.atomizer.run(job, shot, more=[j.command for j in self.goal.plan if j.call and (
                j.call.at != job.call.at)])
        small = bool(shot.things)
        if not small:
            a, state, ms = first or (*self.ask(job.command, shot, [], listen=True, look=False),
                                     self.jev.last_ms)
            small = top(a, "action")[0] in ("go_to_website", "web_search") and hasattr(
                self.mac, "window_nodes")  # it goes on there
        if small:
            done = self.in_steps(job.command, shot, knows=job.knows, read=job.read)
            job.page, job.went = self.went
            job.trace = self.trace
            return done
        found, _ = self.book.found(a.get("recipe"))
        run = self.started(found, job.command) if found and found is not self.goal.recipe else None
        if run:
            return self.follow(run, shot)
        commands = self.commands_in(a, job.command)
        return self.run_all(commands, shot, (a, state, ms) if len(commands) == 1 else None)

    def in_front(self) -> tuple[str, int | None]:
        """The app in front now. If it is another one than at the last look, near() finds out why."""
        was, self._front = self._front, self.mac.front_app(self._front)
        if self.at_work and was and was[1] != self._front[1]:
            self.came = self.came or (was[0], self._front[0])
        return self._front

    def by_itself(self, shot: mac_actions.Shot) -> None:
        """Another app has come up while it works on a goal. Either a step has brought it, or it came by itself, such as
        a call: that wants the person, so it touches nothing and waits for "go on"."""
        (was, now), self.came = self.came, None
        if now == self.goal.app or was == now:
            return
        step, at = self.stepped
        a = self.jev.ask({"the_job": self.goal.open.command if self.goal.open else self.goal.said,
                          "the_last_step": f"{step}, {time.time() - at:.0f} s before" if step else "nothing yet",
                          "app_before": was, "app_in_front_now": now, "what_it_shows": [
                              f"{t.label[:60]} ({t.kind})" for t in shot.things[:30]] if shot.app == now else "not known"},
                         {"came": goals.CAME})
        if decide.choice(a, "came")[0] == goals.ITSELF:
            print(f"  {now} has come to the front by itself")
            self.goal.app, self.why = was, f"{now} came to the front, so I stopped."
            self._stop.set()

    @clock.timed("look", lambda shot: home_page(shot.page) if shot.page else shot.app)
    def near(self, beyond: list | None = None, quick: bool = False) -> mac_actions.Shot:
        """A look for a small step: what the window in front holds, with exact names, as macOS
        tells it (eyes.py), also further down or up. Three to ten times as fast as a picture and the
        text read from it; the picture is only taken when the decision model has to see it
        (with_picture). beyond: what isn't in view, if it is known from the look before.
        quick: only the things themselves, for a recipe (atomizer.py): it needs neither the menus nor
        what the app says about itself.
        Names come first, as they are exact. Where they don't come in time, it reads the words from a
        picture (by_picture): shot.drawn."""
        m = self.mac
        shot = m.no_shot()
        shot.app, pid = self.in_front()
        shot.pid, page = pid or 0, shot.app in mac_actions.BROWSERS
        for _ in range(UNREADABLE):
            with clock.span("look", "the window's parts"):
                nodes = m.window_nodes(pid, beyond=beyond is None, budget=LOOK_S, **(
                    {"named": self.named} if self.named and page and beyond is None else {}))
            T, unknown = eyes.things(nodes, page), getattr(nodes, "unknown", ())
            if unknown:
                T += self.by_picture(shot, T, unknown)
            elif not page and (box := self.silent(T, pid)):
                T = self.by_eye(shot, box)
            shot.things, shot.page = [t for t in T if not t.far], eyes.address(nodes) if page else ""
            shot.beyond = [t for t in T if t.far] if beyond is None else beyond
            if shot.things:
                break
            settle(goals.SETTLE, "a busy app")  # it doesn't answer
        if shot.page != self.page_since[0]:
            self.page_since = shot.page, time.time()
        for t in shot.things:
            if t.slide and self.let_go.get(t.key):
                t.slide = eyes.by_moves(t.slide, self.let_go[t.key])
        if self.changes:
            for t in shot.things:
                t.restless = self.changes[home_page(shot.page), t.place] > 1
        front = next((t.name for t in shot.things if t.kind == "tab" and t.own and t.state), "") or (
            eyes.title(nodes) if page else "")  # (a window with one tab doesn't show it)
        shot.context = {"window_title": front}
        self.atomizer.tabs.told(shot)
        if self.atomizer.tabs.late and time.time() - self.page_since[1] < goals.COMES_S and not self._stop.is_set():
            settle(goals.MOMENT, "the page it went back to")
            return self.near(beyond, quick)
        if self.came:
            self.by_itself(shot)
        at = next((t for t in shot.things if t.cursor), None)
        with clock.span("look", "the focus"):
            shot.focus = (f"a text field ({at.label}): typed text goes there" if at else
                          "" if quick else m.focused_field())
        shot.elements = [mac_actions.Element(t.kind, t.label, *t.box, state=t.state, at=t.at)
                         for t in shot.things if t.kind not in eyes.WORDS and not t.covered]
        shot.lines = [mac_actions.TextLine(t.name, *t.box) for t in shot.things
                      if t.kind in eyes.WORDS and not t.covered]
        if quick:
            shot.cut = 120
            return shot
        with clock.span("look", "the menus"):
            shot.menus = [i for i in m.menu_items(MENUS_S if page else 0.0, pid)  # (an app's change
                          if getattr(i, "enabled", True)]                         # with each step)
        with clock.span("look", "the window's title and dialogs"):
            shot.context, shot.cut = m.app_context(pid), 120
        if front and shot.context:  # a page is called the same by each look: the window's title says more than its tab
            shot.context["window_title"] = front
        shot.window = (shot.context or {}).pop("window_frame", None)
        return shot

    def silent(self, T: list[eyes.Thing], pid: int | None) -> tuple | None:
        """The place of a window that tells nothing of what is in it, only its title at most: its app draws all of it by
        itself. None: it tells something further down than its title goes, or it is still to come."""
        box = self.mac.window_box(pid) if hasattr(self.mac, "window_box") else None
        return box if box and not any(x.box[3] > box[1] + TITLE for x in T) else None

    def by_eye(self, shot: mac_actions.Shot, box: tuple) -> list[eyes.Thing]:
        """What is in such a window, read from its picture: words, fields with what they hold, and what has come over it
        with the last step (drawn.py)."""
        self.with_picture(shot)
        with clock.span("picture", "its words"):
            shot.letters = self.reader.read(shot.full, box)
        shot.drawn, shot.look = (box,), self.reader.looks[0]
        return list(shot.letters)

    def by_picture(self, shot: mac_actions.Shot, T: list, unknown: tuple) -> list[eyes.Thing]:
        """What stands in these parts of the window, which didn't tell in time what is in them: the words,
        read from a picture on this Mac. A person sees a page long before it has told all its names, and
        some apps never tell them."""
        self.with_picture(shot)
        with clock.span("picture", "its words"):
            lines = self.mac.read_text(shot.full)
        own = [t.box for t in T if t.own]
        named = [t.box for t in T if not t.far and t.kind not in ("heading", "item", "tab")]
        shot.drawn = tuple(unknown)
        shot.letters = [
            eyes.Thing(x.text, "text", "", (x.left, x.top, x.right, x.bottom), full=x.text, drawn=True)
            for x in lines if x.sure >= LEGIBLE and any(_inside(b, *x.center) for b in unknown)
            and not any(_inside(b, *x.center) for b in own)]
        return [t for t in shot.letters if not any(_inside(b, *t.spot) for b in named)]

    def and_seen(self, shot: mac_actions.Shot, T: list[eyes.Thing]) -> list[eyes.Thing]:
        """What a page tells, and beside it what only a person sees there: words with a number that are in the picture
        and in none of the names at that place, each next to what is nearest. Some pages keep their prices back that
        way."""
        area = max((t.part for t in T if t.part and not t.own), key=_area, default=None)
        near = [t for t in T if not t.own and not t.far and not t.covered]
        if not area or not near:
            return T
        self.with_picture(shot)
        with clock.span("picture", "its words"):
            lines = self.mac.read_text(shot.full)
        out = list(T)

        def away(box: tuple, t: eyes.Thing) -> float:
            across = max(0.0, box[0] - t.box[2], t.box[0] - box[2]) * shot.bounds[2]
            return math.hypot(across, max(0.0, box[1] - t.box[3], t.box[1] - box[3]) * shot.bounds[3])
        for x in lines:
            box = x.left, x.top, x.right, x.bottom
            if x.sure < LEGIBLE or not _inside(area, *x.center):
                continue
            told = " ".join(f"{t.full or t.name} {t.holds} {t.beside}" for t in near if not away(box, t)).lower()
            if any(NUMBER.fullmatch(w) and w.lower().strip("$€£¥") not in told for w in (  # ("$545" is "545 US dollars")
                    w.strip("()[]|·•,;") for w in x.text.split())):
                by = min(near, key=lambda t: (away(box, t), _area(t.box)))
                at = next(n for n, t in enumerate(out) if t is by)
                out.insert(at + (by.box[1] < box[3]), eyes.Thing(
                    x.text, "text", by.group, box, full=x.text, drawn=True, part=by.part))
        return out

    def further_down(self, shot: mac_actions.Shot, T: list[eyes.Thing]) -> list[eyes.Thing]:
        """A page that is read and keeps some of its words back (and_seen): so far they are known only for what is in
        view. A person would look at the next offers of the list, too, and so does this; then it scrolls back."""
        l, t, r, b = max((t.part for t in T if t.part and not t.own), key=_area)
        out, gone, last = list(T), 0.0, shot
        for _ in range(goals.VIEWS - 1):
            down = goals.SCROLL * (b - t)
            self.mac.scroll_by(last, (l + r) / 2, (t + b) / 2, 0.0, down)
            settle(goals.GLIDES, "after scrolling")
            now = self.near(quick=True, beyond=[])
            if eyes.same(last.things, now.things):
                break
            gone, last = gone + down, now
            for n, x in enumerate(seen := self.and_seen(now, now.things)):
                if not x.drawn or not n:
                    continue
                by = next((y for y in reversed(seen[:n]) if not y.drawn), None)
                at = by and next((i for i, y in enumerate(out) if y.el is not None and y.el == by.el or (
                    y.key == by.key and y.far)), None)
                if at is not None:
                    there = at + 1
                    while there < len(out) and out[there].drawn:
                        there += 1
                    if all(y.key[0] != x.key[0] for y in out[at + 1:there]):
                        out.insert(there, x)
        if gone:
            self.mac.scroll_by(last, (l + r) / 2, (t + b) / 2, 0.0, -gone)
        return out

    def told_apart(self, shot: mac_actions.Shot, hits: list[eyes.Thing]) -> list[str]:
        """What to call things that one is picked from. Where several have the very same name, such as a city and its
        three airports, a person tells them apart by what stands in each: so do we, from a picture."""
        labels = [t.label[:120] for t in hits]
        out = list(labels)
        if len(set(out)) < len(out) and not any(t.far for t in hits):
            self.with_picture(shot)
            with clock.span("picture", "its words"):
                lines = self.mac.read_text(shot.full)
            for i, t in enumerate(hits):
                more = [x.text for x in lines if x.sure >= LEGIBLE and _inside(t.box, *x.center)
                        and x.text.lower() not in labels[i].lower()] if labels.count(labels[i]) > 1 else []
                out[i] += f": {', '.join(more)[:80]}" if more else ""
        return [x if out.count(x) == 1 else f"{x} ({out[:i + 1].count(x)} of {out.count(x)} with this name)"
                for i, x in enumerate(out)]

    def meanwhile(self, shot: mac_actions.Shot, ask) -> tuple:
        """Asks the model, and looks again while it answers: the answers, and that look. Nothing is done in
        between, so what is different then has changed by itself. Once, that may be something late. What
        does it twice is restless, such as a counter that runs or a banner: it is no part of the state
        that a job is in, and nothing that a step has brought."""
        out = self.workers.submit(ask)
        now = self.near(beyond=shot.beyond, quick=True)
        with clock.span("ask", "the rest of the wait for it"):
            answers = out.result()
        if now.page == shot.page:
            was = {t.place: (t.name, t.holds) for t in shot.things}
            for t in now.things:
                if was.get(t.place, (t.name, t.holds)) != (t.name, t.holds):
                    self.changes[home_page(now.page), t.place] += 2 if t.slide else 1  # (that of a video that plays)
        return answers, now

    def with_picture(self, shot: mac_actions.Shot) -> None:
        """The picture for a look that has none yet."""
        if not shot.jpeg_b64:
            with clock.span("picture"):
                s = self.mac.screenshot()
            shot.full, shot.jpeg_b64, shot.width, shot.height = (s.full, s.jpeg_b64, s.width,
                                                                 s.height)

    def in_steps(self, said: str, shot: mac_actions.Shot | None = None,
                 steps: list[str] | None = None, knows: list[str] | None = None,
                 read: bool = False, most: int = 0, ways: Ways | None = None, not_now: frozenset = frozenset()) -> bool:
        """A job of a goal, such as "fill in the sign-up form and send it: Maria Lopez, the evening
        course, from March 1". The decision model picks every small step of it
        from what is there and from what the steps before it did, also to wait, that it is done, or
        that nothing here leads further. The code only looks, does what was picked and notes what
        came of it. knows: what the memory says about such a job; what it says about the site and the
        app in front comes by itself. read: it is to be read when it is done, so what it leads to has to be
        there. most: it stops once so many steps are done, for a recipe that goes on from there. ways: the
        steps that were taken from each screen of this job already: none is taken twice from the same one. not_now:
        steps that belong to an option of the recipe which has to wait for something.
        Returns whether it is done; else goal.did says how far it came."""
        steps = list(steps or [])
        self.named = eyes.named(said)  # (what it calls by name is looked up on the whole page at each look)
        shot = shot if shot and shot.things else self.near()
        self._to_page = self._after = None
        self.pointer_placed = False  # (nobody says 'here': each thing goes by its own name)
        self._retries, waiting, ended, went, left = 0, 0.0, "", [], None
        stood, got_on, moved = set(), time.time(), False
        self.let_go, ways = {}, ways if ways is not None else Steps()
        self.memory.begin(said, shot)
        places = Counter({page_or_app(shot): 0})  # where its steps were made

        def view(shot: mac_actions.Shot) -> tuple:
            return shot.page.split("#")[0] or shot.app, {
                t.key for t in shot.things if not t.own and not t.restless}
        while not ended and not (most and len(steps) >= most):
            began = time.time()
            if shot.job != said:
                shot.job, shot._targets = said, None
            now = shot.page, eyes.stands(shot.things)
            if now not in stood:
                stood.add(now)
                got_on = time.time()
            if self._stop.is_set() or time.time() - got_on > goals.NOTHING_S:
                ended = "stopped" if self._stop.is_set() else "stuck"
                break
            screen = eyes.state(shot.things)
            ways.at(screen)
            ways.sights.look(*view(shot))
            taken = ways.of(screen) | ways.sights.of(view(shot)[0]) | ways.lost(address(shot.page)) | not_now
            known = [*(knows or []), *self.known_here(shot)]
            here = {"steps_already_done_for_this_command": [
                        f"{i}. {s}" for i, s in enumerate(steps, 1)][-goals.STEPS_TOLD:] or "none yet",
                    "what_stands_in_the_fields": eyes.fields([*shot.things, *shot.beyond])
                    or "no fields here",
                    **({"lies_over_the_page": f"{on}. Nothing else on the page can be clicked until it is closed"}
                       if (on := eyes.over_page(shot.things)) else {}),
                    "still_loading": eyes.loads(shot.things, time.time() - got_on), "today": time.strftime(
                        "%A, %B %-d, %Y"), **({"what_is_known": known} if known else {}),
                    **({"text_to_write": "all of it is typed and stands there"}
                       if self.goal and self.goal.open and self.goal.open.typed else {})}
            (a, state), now = self.meanwhile(shot, lambda: self.ask(
                said, shot, steps, look=False, small=here, read=read, taken=taken))
            if not moved and another_page(shot, now):  # it was asked about a page that isn't there any more, such as
                shot, moved = self.near(), True        # one that it had only just left (what changes again by itself
                continue                               # is no other page)
            moved = False
            ms = self.jev.last_ms
            looked = self.must_look(a, said, steps, shot, None, set(), MAX_STEPS)
            if looked:
                self.with_picture(shot)
                seen, state = self.ask(said, shot, steps, details=False, also=details_for(a),
                                       small=here, read=read, taken=taken)
                a, ms = {**a, **seen}, ms + self.jev.last_ms
            ranked = rank(a, shot, steps, {})
            action, conf, _ = ranked[0]
            done = decide.noul(a, "command_done") if steps else 0.0
            record = {"kind": "small step", "said": said, "step": len(steps) + 1, "ms": round(ms),
                      "looked": looked, "action": action, "confidence": conf, "command_done": done,
                      "state": state, "answers": a}
            desc, result, marks, key = action, "", {}, None
            if decide.noul(a, "proof") >= PROOF:
                ended = NEEDS_PERSON
            elif decide.noul(a, "sign_in") >= SIGN_IN:
                ended = NEEDS_SIGN_IN
            elif done >= DONE or action == "done":
                ended = "done"
            elif action in ("stuck", "unclear") or conf < NOT_SURE:
                ended = "stuck"
            elif action != "wait":
                action, do, key, marks, desc = self.choose(ranked, a, said, steps, shot, None,
                                                           taken, MAX_STEPS)
                if action == "wait":  # (what was picked can't be done, and this is next in the row)
                    pass
                elif isinstance(do, str):
                    ended = "done" if do == "done" and done >= goals.TRUE else "stuck"
                elif decide.noul(a, "risky") >= RISKY_STEP or decide.noul(a, "weaker") >= WEAKER:
                    self.pending = Pending(said, desc, do, time.time(), list(steps), None, key,
                                           action=action, then=lambda: self.in_steps(
                                               said, None, steps + [desc], knows, read))
                    self.sound("waiting")
                    ended = "waits for a yes"
            if action == "wait" and not ended:
                desc = f"waited {time.time() - waiting:.0f} s" if waiting else "waited a moment"
                if waiting and time.time() - waiting > goals.LONGEST:
                    ended = "stuck"
                else:
                    settle(goals.MOMENT, "a wait it picked")
            print(f"  [{ms:.0f} ms{', with the picture' if looked else ''}] "
                  f"{ended or desc} ({max(conf, done) if ended == 'done' else conf:.2f})")
            if ended:
                self.log.save({**record, "did": desc, "result": ended}, shot, marks)
                break
            if self._stop.is_set():  # said while it asked
                continue
            way = self.way(action, key, marks, shot)
            on = marks.get("on") or next((t for t in [*shot.things, *shot.beyond] if way == (action, t.key)), None)
            if action != "wait":
                if action == "scroll":  # it leads to something that wasn't seen yet, or it isn't offered
                    ways.sights.take(view(shot)[0], way)
                else:
                    ways.take(screen, way)
                if not (on and on.own):
                    places[page_or_app(shot)] += 1
                try:
                    result = self.do_step(do, key)
                    self.memory.did(said, action, desc, marks.get("point"), shot, result,
                                    marks.get("words", ""))
                except (ValueError, RuntimeError, KeyError) as e:
                    result = f"failed: {e}"
                settle(goals.SETTLE, "after an action")
            self.log.save({**record, "did": desc, "result": result}, shot, marks)
            before, what = shot, eyes.NOTHING
            for pause in (0, *(goals.LATER if action != "wait" else ())):  # some take a moment
                if pause:
                    settle(pause, "nothing changed yet")
                shot = self.near(before.beyond if action == "type_text" else None)
                what = eyes.came(*eyes.alike(before, shot, beyond=True), *(
                    (s.context or {}).get("window_title", "") for s in (before, shot)),
                    typed=(marks.get("words") or " ") if action == "type_text" else "", pages=(before.page, shot.page))
                if not what.endswith((eyes.NOTHING, eyes.YET, eyes.COMING)):
                    break
            while (action == "scroll" and what != eyes.NOTHING and not result.startswith("failed")
                   and not self._stop.is_set() and not ways.sights.look(*view(shot), way)):
                self.do_step(do, key)  # nothing but what it has seen already: on, as far as the page goes
                settle(goals.GLIDES, "after scrolling")
                last, shot = shot, self.near()
                if eyes.same(last.things, shot.things):
                    break
            left = (address(before.page), way) if action != "wait" and before.page else left
            if left and shot.page:  # (a new tab has no address yet)
                ways.went(*left, address(shot.page))
                left = None
            self.memory.saw(shot)
            if action == "slide":
                self.measure(shot, on, marks["drag"])
            if action != "wait" and what != eyes.NOTHING:
                went.append(self.in_short(action, desc, on, marks.get("words", ""), before, went))
            if result.startswith("failed"):
                what = result
            if key == ("type_text", WRITTEN) and what != eyes.NOTHING and self.goal.open:
                self.goal.open.typed = True
            if action == "wait" and waiting:  # one wait, told as one
                steps.pop()
            waiting = (waiting or began) if action == "wait" and what == eyes.NOTHING else 0.0
            steps.append(f"{desc}: {what}")
            print(f"    -> {what}")
        # the next job starts from this look
        # (a new tab can be without an address still: what was done was done where its steps were)
        place = max(reversed(places), key=places.get) or next((p for p in places if p), "")
        self._after, self.went = shot, (shot.page or shot.app in mac_actions.BROWSERS and place or shot.app, went)
        self.trace = place, steps
        self.named = []
        self._remember(said, steps)
        if self.at_work and ended == NEEDS_SIGN_IN:
            self.workers.submit(self.note_wall, self.goal, shot.page)
        if self.at_work and ended and ended != "done":  # what wasn't tried must not be told as not working
            self.goal.did.append("nothing was tried yet" if ended == "stuck" and not steps else ended)
        return ended == "done"

    @staticmethod
    def in_short(action: str, desc: str, on: eyes.Thing | None, words: str,
                 shot: mac_actions.Shot, went: list[str]) -> str:
        """A small step for the memory: what it was done to, by its name alone. went: those before."""
        into = next((t.short for t in shot.things if t.cursor), "")
        if action == "type_text" and words:
            return f"type «{words}»" + (f" into {into}" if into else "") + (
                ", the cursor was there already" if into and into not in "".join(went[-1:]) else "")
        return f"{desc.split()[0]} {on.short}" if on and action != "slide" else desc

    def wants_yes(self, goal: goals.Goal) -> bool:
        """A job came to a step that can't be taken back: the goal waits for the user's yes (hear),
        with the question on the screen: the job, what is done of it (the files it selected), and
        that step."""
        done = f" So far: {'; '.join(self.pending.steps)}." if self.pending.steps else ""
        self.tell(f"{goal.open.command.rstrip('.')}?{done} Next: {self.pending.desc}. Yes or no?",
                  goals.WAIT_S)
        return False

    def rest(self, goal: goals.Goal, why: str) -> bool:
        """Stop working on a goal, for now."""
        if goal.open:
            goal.over(goal.open, False)
        goal.resting = True
        self.tell(f"{why} Say “go on” to go on.", 12.0)
        print(f"  time so far: {goal.times.stop()}")
        return False

    def reached(self, goal: goals.Goal, shot: mac_actions.Shot, say: str = "") -> bool:
        """Whether the screen shows what should be true once the goal is reached, as the decision
        model sees it, and nothing else than what the user is about to hear (say). If not, the
        language model hears what is missing. If it says the same again, its word counts, and the user
        hears of it (finish)."""
        shot = self.at_rest(shot)
        self.with_picture(shot)
        goal.unmet, other = goals.unmet(self.jev, goal, {
            **screen_now(shot), "screen": "`screen` is a screenshot of the user's display right now"},
            {"screen": Image(shot.jpeg_b64, shot.width, shot.height)}, "" if goal.compared else say)
        self.log.save({"kind": "goal", "said": goal.said, "ms": round(self.jev.last_ms), "say": say,
                       "true_when": goal.true_when, "unmet": goal.unmet, "decision": "says otherwise"
                       if other else "not yet" if goal.unmet else "reached"}, shot)
        if other:
            print(f"  the screen shows something else than «{say}»")
            goal.compared = True
            goal.news.append(f"The screen shows something else for it than your `say`, «{say}»: another "
                             "price, rating, name, date or number. What stands on the page in front "
                             "counts, not the list before it. Say done again with a `say` that is right, "
                             "or give the next job, if another one is the better one now.")
            return False
        if not goal.unmet or goal.doubted == len(goal.jobs):  # (it heard the doubt, and says done without another job)
            return True
        goal.doubted = len(goal.jobs)
        print("  not yet: " + "; ".join(goal.unmet))
        goal.news.append("A look at the screen doesn't show this: " + "; ".join(goal.unmet)
                         + ". If something is left to do for that, give the job: a part that is left "
                         "out isn't done. If the screen does show it, only not in these words, say "
                         "done again, and put into `true_when` what can be seen of it here.")
        return False

    def finish(self, goal: goals.Goal, turn: goals.Turn | None = None) -> None:
        """A goal is reached: the user hears it, and the jobs that did it are kept as a recipe, for
        the decision model to do alone the next time. turn: the language model's last word, None
        if the recipe did it all."""
        self.goal = None
        self.workers.submit(self.learn_from, goal)
        words = (turn.say if turn else "") or "Done."
        kept = None
        if goal.unmet:
            words += " But I can't see that this is so: " + "; ".join(goal.unmet)
        elif turn is None:
            self.book.count(goal.recipe, True)
        elif turn.keep:
            kept = self.keep(goal, turn)
        aside = getattr(self.mac, "aside", None)
        if aside:
            aside()
        self.tell(words + (" I'll know how next time." if kept else ""), 30.0 if goal.parts else 12.0)
        if kept:
            print(f"  learned: {kept.title}")
        print(f"  goal reached: {len(goal.jobs)} jobs, {time.time() - goal.begun:.0f} s"
              + (f", US${goal.cost:.4f} for the language model" if goal.cost else ""))
        print(f"  time: {goal.times.stop()}")

    def keep(self, goal: goals.Goal, turn: goals.Turn) -> recipes.Recipe | None:
        """Save how a goal was reached as a recipe under the user's own words for it: the jobs the
        language model says would reach it again (turn.keep, after turn.first), with blanks for
        turn.details. A job that only worked in parts gets a recipe of its own."""
        if goal.parts:  # another day they are others: other offers, other receipts
            return None
        steps, parts = goal.steps(turn.keep)
        if not steps or any(j.text for j in goal.jobs if j.worked):  # a text written for today
            return None
        first, steps, true_when = map(goal.anywhere, ([turn.first], steps, goal.true_when))
        parts = {k: goal.anywhere(how) for job, how in parts.items() for k in goal.anywhere([job])}
        if not steps:
            return None
        if first and first[0] and not steps[0].lower().startswith(first[0].lower().rstrip(".")):
            steps.insert(0, first[0])
        for job, how in parts.items():
            self.book.save(recipes.learn(self.jev, job, how, phrases, details=turn.details))
        r = goal.recipe
        if r:  # reached before: this is how it goes now
            r.steps = [recipes.unfill(s, goal.values) for s in steps][:recipes.MOST_STEPS]
            self.book.count(r, True)
        else:
            r = recipes.learn(self.jev, goal.said, steps, phrases, true_when, turn.details)
            self.book.save(r)
        return r

    def begins(self) -> None:
        """From here on it does something for what was said, until hear() is through."""
        self.acting = True
        self.changed()

    def end_it(self, stop: threading.Event) -> None:
        """What is under way ends: the move that has begun is its last."""
        stop.set()
        hands = getattr(self.mac, "HANDS", None)
        if hands:
            hands.wake()

    def halt(self) -> None:
        """The Mac app's "Stop": what it is doing ends, and what was typed before this isn't done any more."""
        stop, self.stopped_at = self._stop, time.monotonic()
        if self.busy and not stop.is_set():
            self.end_it(stop)
            self.tell("Stopping.")

    def hold(self, who: str, still: bool, back: float = 0.0) -> None:
        """Hands off the mouse and the keyboard for a while (mac_actions.Hands)."""
        hands = getattr(self.mac, "HANDS", None)
        if hands:
            hands.hold(who, still, back)

    def new_layout(self, keys: dict) -> None:
        """Another keyboard layout is chosen (mac_actions.layout)."""
        layout = getattr(self.mac, "layout", None)
        if layout:
            layout(keys)

    def new_key(self) -> None:
        """There is another key in the Keychain: it goes on with that one."""
        try:
            key = decide.api_key(self.jev.url)
        except decide.DecisionError:
            return
        if key:
            self.jev.key = key
            if self.planner:
                self.planner.key = key

    def keep_log(self, on: bool) -> None:
        """A log from now on, or none any more."""
        steplog.ON = on
        self.log = StepLog()

    def forget(self) -> None:
        """The sound broke off: what was heard before that isn't more of what comes next."""
        self._heard = self._early = None

    def overhear(self, said: str, final: bool, typed: bool = False) -> bool:
        """Words said while it works on a goal, on the thread that listens then: "stop" stops it
        after the step it is doing, and what is about the goal goes to the language model with the
        next message. Returns whether they are dealt with: typed words that are neither, or that
        come after a stop, are the next thing to do."""
        goal, at, said, stop = self.goal, getattr(said, "at", 0.0), clean(said), self._stop
        if not goal or not said or stop.is_set():
            return not typed
        if (said, typed) != self._overheard[0]:  # (else asked at the pause before)
            jev = self._early_jev()  # a client is for one thread
            try:
                what = goals.meanwhile(jev, goal, said, typed)
            except decide.DecisionError:
                what = "stop"  # it can't tell, and it can't work without the model either
            finally:
                self._early_done(jev, asked=True)
            self._overheard = (said, typed), what
        what = self._overheard[1]
        if self.goal is not goal or not goal.working or self._stop is not stop:  # the goal ended while it asked
            return not typed
        if what == "stop":
            self.stopped_at = max(self.stopped_at, at or time.monotonic())
            self.end_it(stop)
            self.tell("Stopping.")
        elif what == "more" and final:
            goal.heard.append(said)
            self.tell("OK.")
        elif typed:
            self.tell("I'll do that next.")
        print(f"  heard meanwhile> {said}   ({what or 'not for the agent'})")
        return what == "stop" or (what == "more" or not typed) and final

    def _remember(self, said: str, did: list[str]) -> None:
        self.memory.end(said, did)
        self.last = {"said": said, "did": did, "end": time.time()}
        if self.at_work:
            self.goal.did += did

    @staticmethod
    def leans_to(a: dict, step: Pending | None) -> bool:
        """Whether answers asked while `step` waited for a yes point at that step again: the
        same action, and for the mouse the same thing. The words said instead of a yes are
        acted on with those answers, as any command is (no request more), unless they do:
        asked with the step waiting, they may lean to it ('move your mouse to send now', said
        while a click on Send now waited, once had click above move_mouse). Then they are asked
        again, without it."""
        if step is None:
            return False
        action = top(a, "action")[0]
        return action == step.action and (action not in POINTER_ACTIONS
                                           or top(a, "target")[0] == step.target)

    def sound(self, kind: str) -> None:
        """A short sound, so the user knows without looking (mac_actions.SOUNDS: "acting",
        "waiting", "not understood"), and a line saying so. It is made before the step's
        result is printed, so the line never comes after the "Listening..." that follows.
        Never raises: a sound must not stop a command."""
        try:
            play = getattr(self.mac, "sound", None)
            made = bool(play and play(kind))
        except Exception:
            made = False
        if made:
            print(f"    (sound: {kind})")

    def wait_sounds(self, timeout: float = 2.0) -> None:
        """Waits, at most `timeout` s, for a sound still playing to end: the agent exiting
        would cut it off. Never raises."""
        try:
            wait = getattr(self.mac, "wait_sounds", None)
            if wait:
                wait(timeout)
        except Exception:
            pass

    # ------------------------------------------------------------ acting

    def run(self, command: str, shot: mac_actions.Shot | None = None, first=None,
            continuing: dict | None = None, confirmed: bool = False,
            steps: list[str] | None = None, done: set | None = None,
            need: int = MAX_STEPS) -> bool:
        """Carry out one command. Returns False if it stopped without finishing. After a "yes"
        it carries on from `steps` (already done) without asking again (`confirmed`)."""
        start = time.time()
        steps = list(steps or [])
        shot = shot or self.look(fresh=True)
        self._to_page = self._after = None
        self._retries = 0
        twice: set = set()  # steps already done a second time after a check said no
        last: tuple = ("", {}, (), "", {})  # the last step: its action, the answers it came
        #                                     from, its key, what it was, where
        doubt = False  # a check said no, and no step was done since: "done" won't do
        fear = 0.0  # how risky it was before the files for it were selected ('delete all the
        #             screenshots': once they are, deleting them is a smaller thing to Jev)

        def once_more(key: tuple) -> None:  # the same step may be right, only not have landed
            if key not in twice:
                twice.add(key)
                done.discard(key)
        before = shot  # the look before the last step
        self.memory.begin(command, shot)
        ok, done = True, set(done or ())
        changed = None  # what looks different since the last step
        self._last_key = next(iter(done)) if len(done) == 1 else None
        chain = None  # after a first step that got there: its answers, get_to, the shot then,
        #               where it clicked
        sounded = bool(steps)  # a command carried on after a yes made its sound before

        def acting() -> None:  # one sound a command, as its first step starts
            nonlocal sounded
            self._unsure_sound = False
            self.begins()
            if not sounded:
                sounded = True
                self.sound("acting")

        # it can't tell what to do, or how ("stopped: ...": which app or words, a dimmed menu
        # command, a thing it can't see), and nothing was done for the words: the user hears
        # that nothing will happen, also when it understood but could not act
        def unsure() -> None:
            if not steps and self._unsure_sound:
                self.sound("not understood")

        for step in range(len(steps), MAX_STEPS):
            if self._stop.is_set():
                steps.append(SAID_STOP)
                ok = False
                break
            if chain:  # the step that acts on it, as Jev chose it in the same answers
                then = self.then_step(*chain, shot, command, steps)
                first_a, chain = chain[0], None
                if not then:  # Jev's count of actions counted on that step: now it says when
                    need = MAX_STEPS  # the command is done (command_done)
                    if self._holds:
                        changed, self._holds = {**(changed or {}), **self._holds}, None
                else:
                    action, do, key, marks, desc = then
                    record = {"kind": "step", "said": command, "step": step + 1, "ms": 0,
                              "looked": False, "action": action,
                              "chosen": "with the step before, in the same answers; a fresh look "
                                        "showed that step got there"}
                    print(f"  [0 ms] {action}, chosen with the step before")
                    acting()
                    try:
                        result = self.do_step(do, key)
                        self.pointer_placed = action in POINTER_ACTIONS
                        done.add(key)
                        self._last_key = key
                        self.memory.did(command, action, desc, marks.get("point"), shot, result,
                                        marks.get("words", ""))
                    except (ValueError, RuntimeError, KeyError) as e:
                        result = f"failed: {e}"
                    except BaseException as e:  # Ctrl-C, or a test stopping it: keep the record
                        self.log.save({**record, "did": desc, "result": f"interrupted: {e}"},
                                      shot, marks)
                        raise
                    print(f"    -> {result}")
                    self.log.save({**record, "did": desc, "result": result}, shot, marks)
                    failed = result.startswith(("failed", "stopped", "waiting"))
                    steps.append(f"{desc}: {result}" if failed else desc)
                    if failed:
                        ok = False
                        break
                    if steps_p(first_a, len(steps)) >= CHAIN_SURE:
                        # Jev said these two steps do it all (one_more, steps_needed)
                        again = self.missed(command, steps, (action, first_a, key, desc, marks),
                                            shot, confirmed)
                        if not again:
                            break
                        once_more(key)
                        need = max(need, len(steps) + 2)
                        before, (shot, changed) = shot, again
                        if changed is None:
                            ok = False
                            break
                        continue
                    settle(0.15, "after an action")
                    before, shot = shot, self.look(fresh=True)
                    self.memory.saw(shot)
                    changed = changes(before, shot)
                    continue
            # First without the screenshot; it goes up only when the step needs Jev to see it
            if step == 0 and first:
                a, state, ms = first  # asked at the pause in speech
            else:
                a, state = self.ask(command, shot, steps, continuing=continuing, look=False,
                                    changed=changed)
                ms = self.jev.last_ms
            looked = self.must_look(a, command, steps, shot, continuing, done,
                                    need if step else None)
            if looked:
                seen, state = self.ask(command, shot, steps, continuing=continuing, details=False,
                                       also=details_for(a), changed=changed)
                a, ms = {**a, **seen}, ms + self.jev.last_ms
            ways = self.away(a, shot)  # asked only before the first step
            ranked = rank(a, shot, steps, ways)
            action, conf, _ = ranked[0]
            record = {"kind": "step", "said": command, "step": step + 1, "ms": round(ms),
                      "looked": looked,
                      "action": action, "confidence": conf, "state": state, "answers": a,
                      "ranked": [(x, round(p, 2), round(sc, 2)) for x, p, sc in ranked[:4]]}
            says_done = decide.noul(a, "command_done") if step else 0.0
            if doubt and says_done < SURELY_DONE:
                says_done, ranked = 0.0, [x for x in ranked if x[0] != "done"] or ranked
                action, conf, _ = ranked[0]
            if DONE <= says_done < SURELY_DONE and last[0]:
                # done, but not surely: a paste into the wrong app was once called done
                again = self.missed(command, steps, last, before, confirmed, shot)
                if again and again[1] is None:
                    ok = False
                    break
                if again:
                    once_more(last[2])
                    need, changed, doubt = MAX_STEPS, again[1], True
                    continue
            if says_done >= DONE:
                print(f"  [{ms:.0f} ms] done (command_done {decide.noul(a, 'command_done'):.2f})")
                self.log.save({**record, "result": "done"}, shot)
                break
            if step == 0:
                need = needed(a)
            print(f"  [{ms:.0f} ms] {action} ({conf:.2f})" + (
                f", {need} action{'s' * (need > 1)} needed" if step == 0 and need < MAX_STEPS else ""))
            if action == "done":
                self.log.save({**record, "result": "done"}, shot)
                break
            marks: dict = {}
            desc = action
            if action == "unclear" or conf < NOT_SURE:
                result = "stopped: not sure what to do"
                unsure()
                print("    Not sure what to do; try saying it another way.")
            else:
                try:
                    action, do, key, marks, desc = self.choose(ranked, a, command, steps, shot,
                                                               continuing, done, need)
                    record["action"] = action
                    if gets_there(a, action, ways):  # then the step that acts on it
                        need = max(need, len(steps) + 2)
                    if do == "done":
                        self.log.save({**record, "result": "done"}, shot)
                        break
                    if do == "repeat":  # it would do the same again: the first time may have failed
                        again = None if self._retries else self.missed(
                            command, steps, last, before, confirmed, shot)
                        if again:
                            once_more(key)
                            need = max(need, len(steps) + 2)
                            changed = again[1]
                            continue
                        if self._retries:  # a check said no, and it knows nothing else to try
                            ok = self.gave_up()
                            break
                        print(f"    Already did {desc}; finished.")
                        self.log.save({**record, "result": "repeat: treated as done"}, shot, marks)
                        break
                    if isinstance(do, str):  # "stopped: ...": it can't tell how
                        result = do
                        unsure()
                    elif (not confirmed and action != SELECT_FILES  # what comes after it may be
                          and max(fear, decide.noul(a, "risky")) >= RISKY):
                        self.pending = Pending(command, desc, do, time.time(), list(steps),
                                               continuing, key, finishes(a, action, ranked, ways),
                                               need, action, top(a, "target")[0]
                                               if action in POINTER_ACTIONS else None)
                        result = f"waiting for yes: {desc}"
                        self.sound("waiting")
                        print(f"    «{command}» can't be taken back (next: {desc}). "
                              "Say 'yes' to go ahead.")
                        if link.on() and not self.at_work:  # (a goal asks by itself: wants_yes)
                            self.tell(f"{command.rstrip('.')}? Next: {desc}. Yes or no?", CONFIRM_S)
                    else:
                        if action != ranked[0][0]:
                            print(f"    ({ranked[0][0]} can't be done; {action} instead)")
                        acting()
                        try:
                            result = self.do_step(do, key)
                            desc = marks.get("desc", desc)
                            if action == SELECT_FILES:
                                fear = decide.noul(a, "risky")
                            self.pointer_placed = action in POINTER_ACTIONS
                            self.memory.did(command, action, desc, marks.get("point"), shot,
                                            result, marks.get("words", ""))
                        except BaseException as e:  # Ctrl-C, or a test stopping it: keep the record
                            if not isinstance(e, (ValueError, RuntimeError, KeyError)):
                                self.log.save({**record, "did": desc,
                                               "result": f"interrupted: {e}"}, shot, marks)
                            raise
                        done.add(key)
                        self._last_key = key
                except (ValueError, RuntimeError, KeyError) as e:
                    result = f"failed: {e}"
                print(f"    -> {result}")
            self.log.save({**record, "did": desc, "result": result}, shot, marks)
            failed = result.startswith(("failed", "stopped", "waiting"))
            steps.append(f"{desc}: {result}" if failed else desc)
            if failed:
                ok = False
                break
            last, doubt = (action, a, key, desc, marks), False
            opened = action in ("go_to_website", "web_search")
            self._to_page = (shot, opened) if opened or (
                shot.app in mac_actions.BROWSERS and sends_page(action, key, desc, shot,
                                                                marks.get("point"))) else None
            way, p_way = top(a, "get_to")
            sure_rest = (len(steps) == 1 and way in THEN_STEP and p_way >= GO_FIRST
                         and decide.noul(a, "one_more") >= ONE_MORE)
            if sure_rest and THEN_STEP[way] == action and steps_p(a, 1, exact=True) < 0.5:
                # Jev said one more action does the rest: no asking
                chain = (a, way, shot, marks.get("point"))
            elif (len(steps) >= need or finishes(a, action, ranked, ways)
                  or (sure_rest and action in ACTING  # what it acts on was already there (Jev
                      # chose acting, not getting there first): that one action did the rest
                      and not gets_there(a, action, {way: p_way}, ("select_text", "select_all")))):
                again = self.missed(command, steps, last, shot, confirmed)
                if not again:
                    break
                once_more(key)
                need = max(need, len(steps) + 2)
                before, (shot, changed), doubt = shot, again, True
                if changed is None:
                    ok = False
                    break
                self.memory.saw(shot)
                continue
            # let the screen update; a web page needs longer before it shows what it is
            if self._to_page:
                self.await_opened(*self._to_page)
            else:
                settle(0.15, "after an action")
            before, shot = shot, self.look(fresh=True)
            self.memory.saw(shot)
            changed = changes(before, shot)
        else:
            print("    Too many steps, stopped.")
            ok = False
        if not ok and not self.at_work and steps and ": failed" in steps[-1]:
            self.sound("not understood")
        if not ok and not self.at_work and link.on() and (why := self.why_not(steps)):
            self.tell(why)
        self._remember(command, steps)
        print(f"  done in {time.time() - start:.1f}s")
        return ok

    def missed(self, command: str, steps: list[str], last: tuple, before: mac_actions.Shot,
               confirmed: bool, shot: mac_actions.Shot | None = None) -> tuple | None:
        """After what should be the command's last step (`last`: its action, the answers it was
        chosen in, its key, what it was, where; `before`: the look before it): a fresh look (or `shot`) and two short questions, whether
        the command is done and whether the step worked. A click on a Google result once landed
        beside its title six times, opened nothing, and was called done. None if it worked, or
        if there is nothing to check: a step that leaves nothing to see, or a risky one, which is
        never tried again. Else (the look, what changed, for the next step), or (the look, None)
        after RETRIES more steps: the user hears that it didn't work."""
        action, a, _, desc, marks = last
        shows = getattr(self.mac, "shows_result", None)  # a test's stand-in may draw no result
        shown = action in CHECKED or (action == "shortcut" and top(a, "shortcut")[0] == "paste")
        if (not shown or confirmed or decide.noul(a, "risky") >= CAREFUL
                or (shows and not shows())):
            return None
        coming = False  # what the step brings may still be on its way
        if shot is None:
            if self._to_page:
                self.await_opened(*self._to_page)
            else:
                settle(0.3, "a window or menu to come or go")
                t = targets(before).get(desc.removeprefix("click "))
                coming = bool(t) and t.kind == "button" and before.app in mac_actions.BROWSERS
            shot = self.look(fresh=True)
        if action in ("go_to_website", "web_search") and any(
                e.label.lower().startswith("stop loading") for e in shot.elements):
            return None  # its page is on the way
        changed = changes(before, shot)
        was, tab = (next((e.label for e in s.elements if e.role == "tab" and e.state == "in front"),
                         None) for s in (before, shot))
        if tab and tab != was:
            changed = {"tab_in_front": f"was «{was or 'none'}», now «{tab}»", **changed}
        state = {"what_the_user_said": command, "steps_already_done_for_this_command": steps,
                 "last_step": steps[-1], "changed": changed or "nothing",
                 "screen_before_the_last_step": (before.context or {}).get("window_title")
                 or before.app, **screen_now(shot)}
        try:
            b = self.jev.ask(state, {"command_done": COMMAND_DONE, "step_worked": STEP_WORKED})
        except decide.DecisionError as e:
            print(f"    (the check failed: {e})")
            return None
        finished, worked = decide.noul(b, "command_done"), decide.noul(b, "step_worked")
        # it did something, a menu command also when nothing shows it (a page loaded again looks the
        # same, bold text isn't told in words): what counts is if it's the right thing
        if (action in ("go_to_website", "web_search", "menu_command")
                or took_effect(action, desc, marks, before, shot)):
            worked = max(worked, NO_EFFECT)
        good = finished >= SURELY_DONE or (finished >= NOT_DONE and worked >= NO_EFFECT)
        if coming and not good:  # look again before it does it again: Wikipedia's results came
            self.await_page(before, most=STILL_COMING)  # a second after its Search button
            return self.missed(command, steps, last, before, confirmed, self.look(fresh=True))
        self.log.save({"kind": "check", "said": command, "step": len(steps),
                       "ms": round(self.jev.last_ms), "state": state, "answers": b,
                       "result": "worked" if good else "did not work"}, shot)
        if good:
            self._after = shot  # the next command of the sentence starts from this look
            return None
        print(f"    (check: that didn't work, done {finished:.2f}, step {worked:.2f})")
        self._retries += 1
        if self._retries > RETRIES:
            self.gave_up()
            return shot, None
        steps[-1] += " (it had no effect)" if worked < NO_EFFECT else ""
        return shot, changed or {"nothing": "the last step changed nothing on the screen"}

    @staticmethod
    def why_not(steps: list[str]) -> str:
        """Why a command wasn't carried out, for the app, where nobody reads the terminal. "" if it waits for a yes."""
        end = re.search(r"(?:^|: )(failed|stopped|waiting for yes): (.+)$", steps[-1], re.S) if steps else None
        how, why = end.groups() if end else ("failed", "")
        if how == "waiting for yes":
            return ""
        if how == "failed":
            return "That didn't work" + (f": {why.rstrip('.')}." if why else ".")
        return {"the person said so": "Stopped.", "not sure what to do": "I'm not sure what to do. Try saying it another way."
                }.get(why) or f"I stopped: {why}" + ("" if why[-1] in ".?!" else ".")

    def gave_up(self) -> bool:
        """The command didn't work: says so, with the sound for it. Returns False, for `ok`."""
        print("    It didn't work; stopped.")
        self.sound("not understood")
        return False

    def then_step(self, a: dict, way: str, before: mac_actions.Shot, point, after: mac_actions.Shot,
                  command: str, steps: list[str]):
        """After a first step that got to what the command acts on (`way`, Jev's answer to
        get_to; `point`: where it clicked): the step that acts on it, as Jev already chose it in
        the same answers (its menu command, key or words), when Jev was sure of it and a fresh
        look (local, no request) shows that the first step got there. (action, do, key, marks,
        desc), or None: then Jev is asked again, as after any step."""
        if decide.noul(a, "risky") >= RISKY:
            return None  # it waits for a yes the usual way
        ctx, was = after.context or {}, before.context or {}

        def under(shot):  # the things at the spot clicked, smallest first
            return sorted((e for e in shot.elements if point and
                           _inside((e.left, e.top, e.right, e.bottom), *point)),
                          key=lambda e: _area((e.left, e.top, e.right, e.bottom)))

        names = [" ".join(e.label.split()).lower() for e in under(before) if e.label.strip()][:1]
        # each check asks for a change the first step made, at the spot it clicked: what was
        # already so before it (the focus, a selection) doesn't show that it got there
        focus = (after.focus or "").lower()
        field = focus.startswith("a text field") and (
            after.focus != before.focus or any(f"({n})" in focus for n in names))
        chosen = ctx.get("selected_items") or ctx.get("selected_text")
        picked = " ".join(map(str, chosen if isinstance(chosen, list) else [chosen or ""])).lower()
        selected = bool(chosen) and (chosen != (was.get("selected_items") or was.get("selected_text"))
                                     or any(n in picked for n in names))
        # the tab clicked is in front now, where the app says which tab is (else Jev is asked)
        tab = any(_inside((e.left, e.top, e.right, e.bottom), *point) for e in after.elements
                  if point and e.role == "tab" and e.state == "in front")
        got = {"switch_app_then_act": after.app == top(a, "app")[0],
               "go_to_tab_then_key": after.app == before.app and tab,
               "click_item_then_key": selected,
               "select_text_then_key": bool(ctx.get("selected_text"))
               and ctx.get("selected_text") != was.get("selected_text"),
               "click_field_then_type": field}.get(way, False)
        if not got:
            return None
        if way == "switch_app_then_act" and steps_p(a, 2) < CHAIN_SURE:
            return None  # Jev counts more steps than the switch and one more (the cursor to put
            #              somewhere first...): it looks at the app it switched to and is asked
        raw = (a.get("action") or {}).get("probabilities") or {}
        options = []  # (action, Jev's probability for it, how sure of its detail, the detail)
        text, sure = top(a, "text")
        if way == "click_field_then_type":  # what goes in the field: the words
            if not (text and sure >= CHAIN_SURE and field):
                return None
            box = next(((e.left, e.top, e.right, e.bottom) for e in under(after)
                        if e.role in ("text field", "search field")), None)
            held = [t.line.text if t.line else _label(t.name) for t in targets(after).values()
                    if box and t.kind == "text" and _inside(box, *t.center)]
            if held and not ctx.get("selected_text"):  # Jev picks: replace them or add to them
                self._holds = {"the field clicked": f"already holds «{' '.join(held)[:80]}», "
                                                    "not selected: typed words go in beside them"}
                return None
            do, key, marks, desc = self.plan("type_text", a, command, steps, after)
            return None if isinstance(do, str) else ("type_text", do, key, marks, desc)
        item = self.menu_choice(a, before)
        if item is not None:
            sure = max(top(a, f"menu_{k}")[1] for k in range(len(menu_chunks(before))))
            same = same_menu(item, before.app, after)  # read again after the step: not dimmed
            if same is not None and same.enabled and sure >= CHAIN_SURE:
                options.append(("menu_command", raw.get("menu_command") or 0.0, sure, same))
        name, sure = top(a, "shortcut")
        if name and sure >= CHAIN_SURE and name not in AWAY_KEYS and not (
                way in ("select_text_then_key", "click_item_then_key") and name in MOVE_KEYS):
            options.append(("shortcut", raw.get("shortcut") or 0.0, sure, name))
        text, sure = top(a, "text")
        # words only if typing had a chance as the action: 'quit notes' was once typed into the note
        # it had switched to, by a model that gave typing none but still named words to type
        if (text and sure >= CHAIN_SURE and field and way == "switch_app_then_act"
                and (raw.get("type_text") or 0.0) >= TYPE_TOO):
            options.append(("type_text", raw.get("type_text") or 0.0, sure, text))
        if not options:
            return None
        action, _, _, what = max(options, key=lambda o: (o[1] + 0.05) * o[2])
        keys = (what.keys if action == "menu_command" else
                (SHORTCUTS.get(what) or ("",))[0] if action == "shortcut" else "")
        if combo_key(keys) in ON_SELECTION and not (ctx.get("selected_text")
                                                    or ctx.get("selected_items")):
            return None  # nothing selected to copy yet (the address, the text): Jev is asked
        if action == "menu_command":
            return (action, (lambda: self.mac.press_menu(what)),
                    combo_key(what.keys) or (action, what.path), {}, f"choose {what.path}")
        do, key, marks, desc = self.plan(action, a, command, steps, after)
        return None if isinstance(do, str) else (action, do, key, marks, desc)

    def do_step(self, do, key) -> str:
        """Carry out a step. After a copy, something new has to be on the clipboard: else nothing was
        selected, and a paste would bring what was copied before."""
        if self._stop.is_set():
            return SAID_STOP
        copies = getattr(self.mac, "copies", None) if key in ON_SELECTION else None
        before = copies() if copies else None
        if self.at_work:  # nothing is done to an app that has just come up
            if self._front and self.in_front() and self.came:
                raise RuntimeError(f"{self.came[1]} has come to the front")
            to = key[1] if isinstance(key, tuple) and len(key) > 1 else ""
            self.stepped = (f"{key[0] if isinstance(key, tuple) else key} "
                            f"{to[0] if isinstance(to, tuple) else to}"[:120], time.time())
        self.acted = self.acted or time.time()
        self.reader.step()
        with clock.span("act", str(key[0] if isinstance(key, tuple) else key)):
            try:
                result = do()
            except mac_actions.Halted:
                return SAID_STOP
            end = time.time() + COPIED_S
            while copies and copies() == before:
                if time.time() > end:
                    return "failed: nothing was copied"
                time.sleep(0.02)
        return result

    def choose(self, ranked, a, command, steps, shot, continuing, done, need):
        """The best-ranked action that can be carried out: its details are clear, and it
        doesn't repeat an earlier step of this command. Returns (action, do, key, marks,
        desc), where `do` is "done", "repeat" or a "stopped: ..." message if none can."""
        best = ranked[0][2]
        stop = None
        for action, p, score in ranked:
            if action == "unclear" or score < max(0.05, ALT_SHARE * best):
                break
            if action in STEP_ACTIONS:  # ("done", and in a goal's small steps "wait" and "stuck")
                return action, action, None, {}, action
            do, key, marks, desc = self.plan(action, a, command, steps, shot, continuing)
            if isinstance(do, str):
                stop = stop or (action, do, None, marks, desc)
                continue
            again = key != self._last_key and key[0] == "shortcut"  # a plain key (Return) after
            # another step: renaming a file takes Return, the name, then Return again
            if self.at_work and self.way(action, key, marks, shot) in done:
                stop = stop or (action, "repeat", key, marks, desc)
                continue
            if key in done and not again and (need == MAX_STEPS or action not in REPEATABLE
                                              or key[0] == "keys"):  # cmd+b twice would undo it
                stop = stop or (action, "repeat", key, marks, desc)
                continue
            return action, do, key, marks, desc
        return stop or (ranked[0][0], "stopped: not sure what to do", None, {}, ranked[0][0])

    @staticmethod
    def way(action: str, key, marks: dict, shot: mac_actions.Shot):
        """What a small step is, under the one name by which it is offered (ask), picked (choose) and noted
        as taken (in_steps): what is done to a thing goes by the thing, wherever on it the click is."""
        if action == "scroll":
            return "scroll", marks.get("way")
        if action not in POINTER_ACTIONS:
            return key
        x, y = marks.get("point") or (-1, -1)
        on = marks.get("on") or next(
            (t for t in [*shot.things, *shot.beyond] if t.box == marks.get("target")), None) or min(
            (t for t in shot.things if _inside(t.box, x, y)), key=lambda t: _area(t.box), default=None)
        return (action, on.key) if on else key

    def times(self, a: dict) -> int:
        t, c = decide.choice(a, "times")
        return int(t) if t and t.isdigit() and c >= PICK_SURE else 1

    def plan(self, action: str, a: dict, command: str, steps: list[str], shot: mac_actions.Shot,
             continuing: dict | None = None):
        """Work out the action from Jev's answers. Returns (do, key, marks, desc): `do` performs
        it (or is a 'stopped: ...' message), `key` identifies it, `marks` are drawn in the log,
        `desc` says what it is in words."""
        m = self.mac
        if action == "open_app":
            app, c = top(a, "app", PICK_SURE)
            if not app:
                return "stopped: which app?", None, {}, "open an app"
            return lambda: m.open_app(app), (action, app), {}, f"open {app}"
        if action == "open_folder":
            folder, c = top(a, "folder", PICK_SURE)
            if folder not in mac_actions.FOLDERS:
                return "stopped: which folder?", None, {}, "open a folder"
            return lambda: m.open_folder(folder), (action, folder), {}, f"open the {folder} folder"
        if action == SELECT_FILES:
            marks = {}
            return (lambda: self.select_files(command, shot, marks)), (action, command), marks, \
                "select the files meant"
        if action == "calculate":
            text, _ = best_sum(a)
            if not text:
                return "stopped: what sum?", None, {}, "calculate"
            if shot.app != "Calculator":
                def do():
                    m.open_app("Calculator")
                    time.sleep(0.5)
                    return m.type_text(text)
                return do, (action, text), {}, \
                    f"open Calculator and type {text}: the answer shows on its display"
            return lambda: m.type_text(text), (action, text), {}, \
                f"type {text} into Calculator: the answer shows on its display"
        if action in ("go_to_website", "web_search", "type_text"):
            text, _ = top(a, "text", 0.1)
            if not text or decide.choice(a, "text")[0] == "none":  # Jev doesn't see the words
                return "stopped: what words?", None, {}, action.replace("_", " ")
            browser, c = decide.choice(a, "browser")  # a browser the user named for it
            browser = browser if browser in self.browsers and c >= PICK_SURE else None
            where = browser or "the browser"

            def go(url: str):  # in that browser, else as before: the one in front, or the default
                return lambda: m.open_url(url, browser=browser) if browser else m.open_url(url)
            words = {"words": text}  # kept in the memory, for 'the same' or 'again' later
            # (in the jobs of a goal the sites are called by their address, so a few words mean a page there)
            if action == "go_to_website" and describes_page(text, 3 if self.at_work else 5):
                action = "web_search"
            if text == WRITTEN and self.written:
                return ((lambda: getattr(m, "fill", m.type_text)(self.written)), (action, text), {},
                        f"type the text «{' '.join(self.written.split())[:60]}…»")
            if (browser in (None, shot.app) and shot.app in self.browsers and not shot.things
                    and (shot.focus or "").startswith("a text field")
                    and self.memory.new_tab(shot)):
                # a tab the agent just opened, its address field ready: the address or the
                # words go there (a site or search would open a second new tab)
                url = website(text) if action == "go_to_website" else search_url(text)
                what = url.split("://", 1)[-1] if action == "go_to_website" else text

                def here():
                    m.type_text(what)
                    return m.press_keys("return")
                return here, (action, url), words, \
                    f"type {what!r} into the new tab's address field and press Return"
            if self.at_work and action != "type_text":
                # for a goal it goes by hand, where the user sees it, and only to a site's front
                # door: what is behind it is reached by clicking and typing on its pages
                what = home_page(website(text)) if action == "go_to_website" else text
                url = "https://" + what if action == "go_to_website" else search_url(what)
                if shot.app in self.browsers and browser in (None, shot.app):
                    return (lambda: self.in_new_tab(shot, what)), (action, url), words, \
                        f"open a new tab, type {what!r} into its address field and press Return"
                return go(url), (action, url), words, f"go to {url}: {where} opens it in a new tab"
            if action == "go_to_website":
                url = website(text)
                return go(url), (action, url), words, f"go to {url}: {where} opens it in a new tab"
            if action == "web_search":
                url = search_url(text)
                return go(url), (action, url), words, \
                    f"search the web for {text!r}: {where} opens the results in a new tab"
            if continuing and continuing["did"] and str(continuing["did"][-1]).startswith("type ") \
                    and text[:1].isalnum():
                text = " " + text  # dictation that went on after a pause
            if shot.things:  # a small step: a field of one line holds nothing else then
                old = next((t.holds for t in shot.things if t.cursor and t.kind in eyes.FIELDS
                            and eyes.one_line(t)), "")
                return (lambda: m.fill(text, bool(old))), (action, text), words, (
                    f"type {text!r}" + (f" in place of «{old}»" if old else ""))
            if self.at_work and len(text) > mac_actions.LONG_TEXT:
                return (lambda: m.fill(text)), (action, text), words, f"type {text!r}"
            return (lambda: m.type_text(text)), (action, text), words, f"type {text!r}"
        if action == "shortcut":
            name, c = top(a, "shortcut", PICK_SURE)
            keys = name[5:] if name and name.startswith("keys ") else SHORTCUTS.get(name or "", ("",))[0]
            if not keys:
                return "stopped: no key fits", None, {}, "press a key"
            n = self.times(a)
            seq = " ".join([keys] * n)
            k = combo_key(keys)
            named = next((i for i in shot.menus or [] if k and combo_key(i.keys) == k), None)
            if name.startswith("keys ") and named is not None and n == 1:
                # keys the user named that are a menu command of the app in front: that command
                return (lambda: m.press_menu(named)), k, {}, f"choose {named.path} ({keys})"
            what = next((i.path for i in shot.menus or [] if k and combo_key(i.keys) == k), "")
            return (lambda: m.press_keys(seq)), k or (action, name), {}, \
                f"press {keys}" + (f" ({what})" if what else "") + (f" {n} times" if n > 1 else "")
        if action == "menu_command":
            item = self.menu_choice(a, shot)
            if item is None:
                return "stopped: no menu command fits", None, {}, "choose a menu command"
            if not item.enabled:
                return f"stopped: {item.path} is dimmed", None, {}, f"choose {item.path}"
            return (lambda: m.press_menu(item)), combo_key(item.keys) or (action, item.path), {}, \
                f"choose {item.path}"
        if action == "system_key":
            name, c = top(a, "system_key", PICK_SURE)
            if name not in mac_actions.NX_KEYS:
                return "stopped: which key?", None, {}, "press a media key"
            n = self.times(a)
            return (lambda: m.system_key(name, n)), (action, name), {}, \
                f"press {name.replace('_', ' ')}" + (f" {n} times" if n > 1 else "")

        T = targets(shot)
        name = top(a, "target")[0] if shot.things and action in ("click", "double_click", "drag") else None
        meant = next((t for t in shot.things if t.slide and name in T and t.box == T[name].box), None)
        if action == "slide" or meant:
            how, x, t = self.slider(a, eyes.slides(shot.things, command), meant)
            if not how:
                return "stopped: which slider?", None, {}, "set a slider"
            action = "slide"
            marks = {"point": t.slide[:2], "on": t, "drag": (t.slide[:2], (min(max(x, 0.005), 0.995),
                                                                          t.slide[1]))}
            marks["atoms"] = atoms(marks["point"], t.label, q=marks["drag"][1], onto=how)
            return (lambda: m.drag(shot, *marks["drag"])), (action, how, t.holds), marks, \
                f"set the slider {how}"
        if action == "drag":
            a = drag_from(a)
        b, b_sure = decide.box(a, "target_box")
        visible = decide.noul(a, "target_visible", 1.0)
        marks: dict = {"box": b}

        def at(p):
            return action, (round(p[0], 2), round(p[1], 2))

        if action == "nudge_mouse":
            way, _ = decide.choice(a, "scroll_direction")
            if way not in NUDGES:
                return "stopped: which way?", None, {}, "move the mouse"
            here = m.pointer(shot)
            if here is None:
                return "stopped: the mouse pointer is on another display", None, {}, "move the mouse"
            x, y = here
            d, (dx, dy) = NUDGE * self.times(a), NUDGES[way]
            p = (min(1.0, max(0.0, x + dx * d)), min(1.0, max(0.0, y + dy * d)))
            marks.update(point=p, atoms=atoms(p))
            return (lambda: m.move_mouse(shot, *p)), at(p), marks, f"move the mouse {way}"

        if action == "scroll" and shot.things:  # a small step: once, then it looks again
            direction = top(a, "scroll_direction")[0]
            up = direction == "up"
            name, c = decide.choice(a, "target")
            l, t, r, b = max((x.part for x in shot.things if x.part), key=_area, default=(0, 0, 1, 1))
            p = T[name].center if name in T and c >= TARGET_SURE and not T[name].far else (
                (l + r) / 2, (t + b) / 2)
            marks.update(point=p, atoms=atoms(p, button="scroll"), way=direction)
            return (lambda: m.scroll_by(shot, *p, 0.0, goals.SCROLL * (t - b if up else b - t))
                    or f"Scrolled {'up' if up else 'down'}."), at(p), marks, (
                f"scroll {'up' if up else 'down'}")
        if action == "scroll":
            direction = top(a, "scroll_direction")[0] or "down"
            n, times = decide.level(a, "scroll_amount"), self.times(a)
            most = 2 if times > 1 else 3  # 'three screens' is one screen three times
            lines = SCROLL_LINES[min(most, max(0, n if n is not None else 1))] * times
            name, c = decide.choice(a, "target")
            here = None
            if decide.noul(a, "at_pointer") >= AT_POINTER or (name == HERE and c >= PICK_SURE):
                here = m.pointer(shot)  # 'scroll down here' (None: on another display)
            desc, go = f"scroll {direction} {lines} lines", (
                lambda p: m.scroll(shot, *p, direction, lines))
            until = direction in ("up", "down") and decide.noul(a, "scroll_to") >= SCROLL_TO
            if until:  # (what it may see now is what it looks for, or a link to it: no place)
                desc, go = f"scroll {direction} until it is in view", (
                    lambda p: self.scroll_until(command, shot, p, direction))
            if here is not None:
                p = here
            elif name in T and c >= TARGET_SURE and not until:
                p = T[name].center
            elif b and visible >= 0.5 and not until:
                p = ((b["left"] + b["right"]) / 2, (b["top"] + b["bottom"]) / 2)
            else:  # no place said: Jev picks one when the step is taken (a dry run asks nothing)
                def do():
                    q = self.scroll_spot(command, steps, shot, marks)
                    marks.update(point=q, atoms=atoms(q, button=desc))
                    return go(q)
                return do, (action, direction), marks, desc
            marks.update(point=p, atoms=atoms(p, button=desc))
            return (lambda: go(p)), at(p), marks, desc
        n = further_down(a, shot)[0] if action == "select_text" else None
        if n is not None:
            marks = {}
            return (lambda: self.select_further(n, a, command, steps, shot, marks)), (action, n), \
                marks, f"select the {ORDINALS[n]} paragraph"
        if action == "select_text":
            aspect = shot.width / shot.height if shot.width and shot.height else 1.6
            # the lines with a word's box cut short where a button begins in it (fit_words)
            tlines = fit_words(shot.lines, shot.elements, aspect, shot.full)
            fitted = {id(x): y for x, y in zip(shot.lines, tlines)}
            f, cf = picked_line(a, "select_from", shot)
            t, ct = picked_line(a, "select_to", shot)
            name, c = decide.choice(a, "target")
            span, para = None, False  # the first and last line; one whole paragraph
            pos = (lambda x: (x.top, x.left))
            if f in T and T[f].line and cf >= TARGET_SURE:
                # ends at what select_to ranks first, else where it starts
                ends = [T[f]] + ([T[t]] if t in T and T[t].line and ct >= PICK_SURE else [])
                span = (min((e.line for e in ends), key=pos),
                        max((e.last or e.line for e in ends), key=pos))
                para = span[0] is T[f].line and span[1] is T[f].last
            elif name in T and c >= TARGET_SURE and T[name].line:
                span = (T[name].line, T[name].last or T[name].line)
                para = T[name].last is not None
            if span is not None:
                l0, l1 = (fitted.get(id(x), x) for x in span)
                named, _, sentence = by_place(a, shot)
                if decide.noul(a, "select_part") >= PART_SURE or sentence:  # some of the words
                    # of a paragraph the user named: its own lines, and no others
                    rows = span_rows(tlines, l0, l1, before=int(named is None),
                                     after=4 if sentence or named is None else 0)
                    if named is None:  # all of the paragraphs they are in, if it isn't too much
                        near = rows + [fitted.get(id(x), x) for b in shot._blocks
                                       if any(x is y for x in b for y in span) for x in b]
                        wide = span_rows(tlines, min(near, key=pos), max(near, key=pos), 0, 0)
                        rows = wide if max(map(len, word_marks(wide))) <= 254 else rows
                    which, cw = top(a, "select_sentence")
                    if named is not None and cw >= NAME_SURE and which != SOME_WORDS:
                        marks["sentence"] = which
                    if sum(len(row_words(r)) for r in rows) > 1:
                        return self.select_words(command, steps, shot, rows, l0, l1, marks, aspect,
                                                 tlines)
                start = in_window(shot, (drag_x(tlines, l0, 0, False, aspect, shot.full), l0.center[1]),
                                  l0.left, l0.right, l0.center[1])
                tp = triple_point(shot, tlines, l0, start, para) if para or l0 is l1 else None
                if tp is not None:
                    p = tp[0]
                    marks.update(point=p, text=l0, text_end=l1, atoms=atoms(
                        p, f"«{tp[1]}» in «{l0.text[:40]}»", "triple-click"))
                    return ((lambda: m.click(shot, *p, count=3)), at(p), marks,
                            f"select {'the paragraph ' if para else ''}«{l0.text[:40]}»")
                end = in_window(shot, (drag_x(tlines, l1, len(row_words(l1)) - 1, True, aspect),
                                       l1.center[1]), l1.left, l1.right, l1.center[1])
                end = off_buttons(shot.elements, start, end, l1.left, l1.bottom - l1.top, aspect)
                marks.update(text=l0, text_end=l1, drag=(start, end), atoms=atoms(
                    start, f"the start of «{l0.text[:40]}»", q=end, onto=f"the end of «{l1.text[:40]}»"))
                desc = f"select from «{l0.text[:40]}» to «{l1.text[:40]}»"
                return (lambda: m.drag(shot, *off_links(shot, tlines, start, end))), at(start), marks, desc
            if b and visible >= 0.3:
                start, end = onto_words(tlines, b, aspect, shot.full) or (
                    (b["left"] + 0.002, b["top"] + 0.25 * (b["bottom"] - b["top"])),
                    (b["right"], b["bottom"] - 0.25 * (b["bottom"] - b["top"])))
                start, end = (in_window(shot, start, b["left"], b["right"], start[1]),
                              in_window(shot, end, b["left"], b["right"], end[1]))
                last = next((x for x in tlines if x.top <= end[1] <= x.bottom), None)
                if last is not None:
                    end = off_buttons(shot.elements, start, end, last.left, last.bottom - last.top, aspect)
            else:
                return "stopped: I can't see that text", None, marks, "select text"
            marks.update(drag=(start, end), atoms=atoms(start, q=end))
            return (lambda: m.drag(shot, *off_links(shot, tlines, start, end))), at(start), marks, "select text"

        name, c = decide.choice(a, "target")
        if name == HERE and c >= PICK_SURE:
            p, what = m.pointer(shot), "the spot under the pointer"
        else:
            p, what = self.locate(a, "target", command, steps, shot, b, visible, marks, b_sure)
        if p is None:
            return "stopped: I can't see that on screen", None, marks, f"{action.replace('_', ' ')}"
        marks["point"] = p
        if action == "drag":
            dest, c = decide.choice(a, "drop_target")
            if dest in T and c >= TARGET_SURE:
                q, onto = T[dest].center, dest
            elif (dest == HERE and c >= PICK_SURE) or decide.noul(a, "at_pointer") >= AT_POINTER:
                q, onto = m.pointer(shot), "the spot under the pointer"  # 'drag this there'
            else:
                q = None
            if q is None or (abs(q[0] - p[0]) < 0.01 and abs(q[1] - p[1]) < 0.01):
                if self.takes_files(shot):  # it knows Finder's folders by name
                    return (lambda: self.select_files(command, shot, marks, p)), (action, command), \
                        marks, f"drag {what}"
                if shot.things:  # a small step hears of it, and something else is picked
                    return self.no_drag, (action, what), marks, f"drag {what}"
                return "stopped: where should it go?", None, marks, f"drag {what}"
            marks.update(drag=(p, q), atoms=atoms(p, what, q=q, onto=onto))
            return (lambda: m.drag(shot, p, q, slow=True)), at(p), marks, f"drag {what} onto {onto}"
        button = {"double_click": "double-click", "right_click": "right-click",
                  "click": "click"}.get(action, "")
        marks["atoms"] = atoms(p, what, button)
        if what in T and T[what].far and action != "drag":
            far = marks["on"] = T[what].far
            marks["point"] = None
            act = "move_mouse" if far.slide else action  # a click on a slider could set it
            return (lambda: self.reach(shot, far, act, marks)), (action, far.key), \
                marks, f"{button or 'move the mouse to'} {what}"
        if action == "move_mouse":
            return (lambda: m.move_mouse(shot, *p)), at(p), marks, f"move the mouse to {what}"
        how = CLICKS.get(action, {})
        if shot.things and what in T:
            return (lambda: self.press(shot, p, T[what].box, **how)), at(p), marks, f"{button} {what}"
        return (lambda: m.click(shot, *p, **how)), at(p), marks, f"{button} {what}"

    def measure(self, shot: mac_actions.Shot, was: eyes.Thing, way: tuple) -> None:
        """What a slider is set to at the place where it was let go: its next move goes by that."""
        now = next((t for t in shot.things if t.slide and t.key == was.key), None)
        if now and now.slide[2] != was.slide[2] and now.slide[2] not in (*now.slide[3:5], *(
                t.slide[2] for t in shot.things if t.slide and t is not now)):  # (it wasn't stopped)
            self.let_go.setdefault(was.key, []).append((way[1][0], now.slide[2]))
            now.slide = eyes.by_moves(now.slide, self.let_go[was.key])

    @staticmethod
    def slider(a: dict, places: dict, meant: eyes.Thing | None) -> tuple:
        """Which slider is set and where to, by the answers. Some of the places are nearly the same, "a
        lot lower" and "lower", and share the probability: so first the slider with the way it goes,
        by what all its places have together. meant: the slider it wants to click."""
        probs = (a.get("slide") or {}).get("probabilities") or {}
        ways: dict[tuple, list] = {}
        for how, (t, x, _) in places.items():
            if meant is None or t is meant:
                ways.setdefault((id(t), x > t.slide[0]), []).append((probs.get(how) or 0.0, how, x, t))
        best = max(ways.values(), key=lambda w: sum(p for p, *_ in w), default=None)
        return max(best, key=lambda w: w[0])[1:] if best else ("", 0.0, None)

    @staticmethod
    def no_drag() -> str:
        raise RuntimeError("it can't be dragged here: only another way does it")

    def press(self, shot: mac_actions.Shot, p: tuple, box: tuple, **how) -> str:
        """Click a thing of a small step where it shows. A pop-up can lie over it, and a click there
        would go to the pop-up."""
        if any(t.own and t.box == box for t in shot.things):  # the browser's own row: always on top
            return self.mac.click(shot, *p, **how)
        it = next((t for t in shot.things if t.el is not None and t.box == box), None)
        by = self.mac.moved(it.el, box) if it and hasattr(self.mac, "moved") else (0.0, 0.0)
        if by is None:
            raise RuntimeError(f"«{it.name[:60]}» isn't there any more")
        if by != (0.0, 0.0):  # a list was still being sorted, or a banner came
            print(f"    «{it.name[:40]}» has moved by {by[0]:.3f}, {by[1]:.3f}")
            p, box = (p[0] + by[0], p[1] + by[1]), tuple(x + by[i % 2] for i, x in enumerate(box))
        if it and not it.at and len(it.name) <= SHORT and box[2] - box[0] > ROOMY[0] and box[3] - box[1] > ROOMY[1]:
            p = self.where_its_name_is(shot, it.name, box) or p
        l, t, r, b = box
        (x, y), w, h, over = p, r - l, b - t, None
        for q in (p, (l + 0.15 * w, y), (r - 0.15 * w, y), (x, t + 0.2 * h), (x, b - 0.2 * h)):
            top_ = self.mac.on_top(shot, *q) if hasattr(self.mac, "on_top") else None
            who = self.mac.window_over(shot, *q) if shot.pid and hasattr(self.mac, "window_over") else ""
            if who:
                self.came = self.came or (shot.app, who)
                raise RuntimeError(f"a window of {who} lies over it")
            there = top_ and (top_.left, top_.top, top_.right, top_.bottom)
            if not there or _within(there, box) or _within(box, there):
                return self.mac.click(shot, *q, **how)
            over = over or top_
        name = next((x.label for x in sorted(shot.things, key=lambda x: _area(x.box))
                     if x.kind not in eyes.WORDS and _inside(x.box, *p) and x.box != box),
                    over.label or "something else")
        raise RuntimeError(f"it can't be clicked now, «{name}» lies over it")

    def where_its_name_is(self, shot: mac_actions.Shot, name: str, box: tuple) -> tuple[float, float] | None:
        """A page can tell a box for a button that is several times as big as what shows of it, and then something else
        lies in its middle. A person clicks on the name, so it is looked up in a picture."""
        now = self.mac.screenshot() if hasattr(self.mac, "read_text") else None
        for x in self.mac.read_text(now.full) if now else ():
            if _inside(box, *x.center) and x.text.strip().lower() == name.strip().lower():
                return x.center
        return None

    def reach(self, shot: mac_actions.Shot, thing: eyes.Thing, action: str, marks: dict) -> str:
        """Do something with a thing that is further down or up, as a person does: the pointer over the
        part of the window where the thing is, the wheel until it is in the middle, a look, and then the
        click where it is now."""
        m, t, at = self.mac, thing, None
        for _ in range(8):
            if at == t.box[1]:
                break  # it doesn't move any more
            at = t.box[1]
            l, top_, r, b = t.part or shot.window or (0.0, 0.0, 1.0, 1.0)
            x = min(max((t.box[0] + t.box[2]) / 2, l + 0.01), r - 0.01)  # (two lists can stand side
            y = (top_ + b) / 2                                         # by side, each scrolls alone)
            down = (t.box[1] + t.box[3]) / 2 - y
            if t.menu:  # there the wheel counts rows, not points
                down /= max(1.0, (t.box[3] - t.box[1]) * shot.bounds[3])
            m.scroll_by(shot, x, y, 0.0, down)
            time.sleep(goals.GLIDES)
            shot = self.near()
            same = [x for x in [*shot.things, *shot.beyond] if x.key[:3] == t.key[:3]]
            t = next((x for x in same if x.key == thing.key), same[0] if len(same) == 1 else None)
            if t is None:
                break
            if not t.far:
                p = marks["point"] = t.spot
                if action == "move_mouse":
                    return m.move_mouse(shot, *p)
                return self.press(shot, p, t.box, **CLICKS.get(action, {}))
        raise RuntimeError(f"{thing.label} didn't come into view")

    def locate(self, a: dict, question: str, command: str, steps: list[str],
               shot: mac_actions.Shot, b: dict | None, visible: float, marks: dict,
               b_sure: float = 1.0):
        """Where to click: the chosen element's or text's exact position; else Jev's box,
        moved onto the element under it, or refined with a zoomed look when it is small."""
        T = targets(shot)
        name, c = decide.choice(a, question)
        if shot.things and name in T and one_of(a, question) >= TARGET_SURE:
            c = TARGET_SURE  # a small step: what is there is named, so a name goes before a box
        if name in T and PICK_SURE <= c < TARGET_SURE and b and visible >= 0.3:
            probs = (a.get(question) or {}).get("probabilities") or {}
            cx, cy = (b["left"] + b["right"]) / 2, (b["top"] + b["bottom"]) / 2
            boxed = [t for t in T.values() if _inside(t.box, cx, cy)]
            other = min(boxed, key=lambda t: _area(t.box)) if boxed else None
            bb = (b["left"], b["top"], b["right"], b["bottom"])
            if other and other.name != name and 0.1 <= (probs.get(other.name) or 0) < c:
                c = TARGET_SURE  # it weighed both and liked the named one better
            elif ((not other or _area(other.box) > 6 * _area(bb) + 1e-4)
                  and _overlaps(T[name].box, bb)):
                c = TARGET_SURE  # the box's middle is on nothing, but it touches the named one
        if name in T and c >= TARGET_SURE:
            t = T[name]
            marks["target"] = t.box
            if t.line:
                marks["text"] = t.line
                return self.point_on(t.line, command, b), name
            return click_point(t, shot.lines), name
        if not b or visible < 0.3:
            return None, None
        cx, cy = (b["left"] + b["right"]) / 2, (b["top"] + b["bottom"]) / 2
        bb = (b["left"], b["top"], b["right"], b["bottom"])
        if b_sure < BOX_SURE:  # an unsure box: a named thing it touches, or it must be small
            probs = (a.get(question) or {}).get("probabilities") or {}
            near = [T[n] for n, p in probs.items() if n in T and p >= 0.05 and _overlaps(T[n].box, bb)]
            if near:  # the likeliest by name, weighed by how much of the box it covers
                t = max(near, key=lambda t: probs[t.name] * (_share(t.box, bb) + 0.1))
                marks["target"] = t.box
                return (self.point_on(t.line, command, b) if t.line
                        else click_point(t, shot.lines)), t.name
            if max(bb[2] - bb[0], bb[3] - bb[1]) > 0.1:
                return None, None
        under = [t for t in T.values() if _inside(t.box, cx, cy) and _area(t.box) <= 6 * _area(bb) + 1e-4]
        if under:
            t = min(under, key=lambda t: _area(t.box))
            marks["target"] = t.box
            return (self.point_on(t.line, command, b) if t.line
                    else click_point(t, shot.lines)), t.name
        w, h = b["right"] - b["left"], b["bottom"] - b["top"]
        if (w < SMALL or h < SMALL) and max(w, h) < 0.12:
            b = self.refine(command, steps, shot, b)
            marks["zoom_box"] = b
        return ((b["left"] + b["right"]) / 2, (b["top"] + b["bottom"]) / 2), "the spot Jev marked"

    @staticmethod
    def menu_choice(a: dict, shot: mac_actions.Shot):
        best, best_c = None, PICK_SURE
        items = {m.path: m for m in shot.menus}
        for k in range(len(menu_chunks(shot))):
            name, c = top(a, f"menu_{k}")
            if name in items and c >= best_c:
                best, best_c = items[name], c
        return best

    @staticmethod
    def point_on(line: mac_actions.TextLine, said: str, b: dict | None) -> tuple[float, float]:
        """Where to click on a line of text that may hold several things ('Save Cancel'): the
        words of it that were said, else where Jev's box is on it, else its middle."""
        cx, cy = line.center
        if len(line.words) > 1:
            spoken = set(re.findall(r"\w+", said.lower()))
            hit = [w for w in line.words if re.sub(r"\W", "", w[0].lower()) in spoken]
            if hit and len(hit) < len(line.words):
                return (hit[0][1] + hit[-1][2]) / 2, cy
            if b and line.left <= (b["left"] + b["right"]) / 2 <= line.right \
                    and b["top"] - 0.02 <= cy <= b["bottom"] + 0.02:
                return (b["left"] + b["right"]) / 2, cy
        return cx, cy


def likely_apps(brain: Brain, front: str | None = None) -> list[str]:
    """The apps most likely to be named, most likely last, for Whisper (voice.set_vocabulary):
    the browsers, the apps running, the app in front."""
    return [*brain.browsers, *brain.mac.running_apps(), *([front] if front else [])]


def voice_loop(brain: Brain, source: str | None = None, app: bool = False, listen: bool = True) -> None:
    """Listens and acts until you say 'quit', or until the audio from `source` (a file or
    FIFO instead of the microphone, see voice.Mic) ends. app: the Mac app started it (link.py),
    and typed words come in, too. listen=False: with the microphone off."""
    print("Loading the speech model (the first run downloads it: about 145 MB)...")
    link.out(state="loading")
    import voice  # loads the speech model
    voice.set_vocabulary(likely_apps(brain))
    voice.warm_up()
    brain.warm_early()
    if source:
        print(f"Taking the audio from {source} instead of the microphone.")
    try:
        mic = voice.Mic(source, listen=listen)
    except (OSError, ValueError) as e:  # a file it can't read, or not 16 kHz 16-bit audio
        raise SystemExit(f"Can't use the voice input: {e}")
    seen: Future | None = None  # screenshot taken while you talk
    front: str | None = None    # the app in front at the last pause
    hearing = False             # somebody is talking now
    deaf, greet = "", app       # why nothing can be heard, as the user was told; and whether to greet
    later: threading.Timer | None = None  # when a question has waited long enough
    print(f"Speak; it acts when you pause ({voice.PAUSE_S}s). Say 'quit' to exit; "
          "Ctrl-C also exits.")

    def show_state() -> None:
        """Tells the app what is under way now (link.py)."""
        nonlocal later
        if not app:
            return
        until = brain.waits_until()
        link.out(state="working" if brain.acting else "waiting" if until else "hearing" if hearing else
                 "off" if not (mic.on or source) else "deaf" if mic.why else
                 "listening" if mic.hears else "opening")
        if later:
            later.cancel()
        later = threading.Timer(until - time.time() + 0.1, show_state) if until else None
        if later:
            later.daemon = True
            later.start()
    brain.changed = show_state

    def broke() -> None:
        """The microphone went off or on, or it is gone, or back."""
        nonlocal deaf, greet, hearing, seen
        hearing, seen, greet = False, None, app and (greet or not mic.on)
        brain.forget()
        if mic.on and mic.why != deaf:
            if mic.why:
                print(f"  (the microphone: {mic.why})")
            brain.tell("I can't hear you: there is no microphone." if mic.why else "I can hear you again.")
        deaf = mic.why
        show_state()

    def ears(over: threading.Event) -> None:
        """While it works on a goal, on a thread of its own: hears "stop", and what else is said
        about the goal, until `over`. Typed words that aren't about it come next."""
        then: list[str] = []
        for kind, text in mic.events(over):
            if kind == "break":
                broke()
            elif kind in ("pause", "final", "typed") and text:
                if text.lower().strip(" .!?") in EXIT_WORDS:
                    brain.leaving = True
                    brain.end_it(brain._stop)
                    return
                try:
                    dealt = brain.overhear(text, kind != "pause", kind == "typed")
                except Exception:  # it goes on hearing: a "stop" may come
                    traceback.print_exc()
                    dealt = False
                if kind == "typed":
                    then += [] if dealt else [text]
                    brain.hold("words", False)
                elif dealt:
                    mic.cut()
        for words in then:
            mic.say(words)
    brain.ears = ears

    def deal(kind: str, text: str | None) -> bool:
        """What came from the microphone or from the app's text field. True: that was all, it ends."""
        nonlocal seen, front, hearing, greet
        if kind == "typed":  # it didn't look while they were typed
            seen = None
            brain.hold("words", False)
            if text.at < brain.stopped_at:  # stop: that goes for what was typed before it, too
                return False
        if kind == "start":
            hearing = True
            show_state()
            seen = brain.look_soon()  # look at the screen while you're still talking
            brain.warm_early()
            voice.set_vocabulary(likely_apps(brain, front))  # the app in front may have changed
        elif kind == "ready":
            if greet:
                greet = False
                brain.show("Listening. Say what you want done.", 5.0)
            show_state()
        elif kind == "break":
            broke()
        elif kind == "early":  # quiet for a moment: ask Jev now, act only at the pause
            if text and text.lower().strip(" .!?") not in EXIT_WORDS:
                brain.hear_early(text, seen.result() if seen else brain.look())
        elif text:
            if text.lower().strip(" .!?") in EXIT_WORDS:
                return True
            link.out(said=text)
            brain.take_up()  # (a stop counts from here on, also while it looks)
            try:
                shot = seen.result() if seen else brain.look()
                front, brain.spoke, brain.typed = shot.app, mic.spoke, kind == "typed"
                dealt = brain.hear(text, shot, final=(kind != "pause"))
            finally:
                brain.busy = False
            if brain.leaving:  # said while it worked on a goal, or the app has quit
                return True
            if dealt:
                if kind != "typed" or brain.pursued:  # (typed while you talk: you may go on)
                    mic.cut()  # anything said after this is a new command
                    hearing = False
                seen = None
                print("Listening...")
            show_state()
        elif kind == "final":  # it was no speech
            hearing = False
            show_state()
        return False

    trouble = ""  # why the last thing said couldn't be dealt with
    if app:
        link.follow(brain, mic)
        # macOS asks at the first look whether it may see the screen: better now than in the middle of a goal
        brain.look_soon().add_done_callback(lambda look: look.exception() and brain.tell(
            "I can't see the screen. If macOS asks whether I may, click Allow."))
        if not (mic.on or source):
            brain.show("Ready. Type a goal from the menu bar.", 5.0)
    show_state()
    for kind, text in mic.events():
        try:
            if deal(kind, text):
                return
            trouble = "" if text and kind != "early" else trouble
        except Exception as e:
            if not app:
                raise
            if brain.leaving:
                return
            # an error ends what was said, not the app, which goes on listening
            if not isinstance(e, (decide.DecisionError, PermissionError, mac_actions.Halted)):
                traceback.print_exc()
            why = str(e).rstrip(".") or type(e).__name__
            if isinstance(e, mac_actions.Halted):
                brain.tell("Stopped.")
            else:
                link.out(trouble=why)
                if kind == "typed" or why != trouble:  # (talk nearby would bring it up again and again)
                    brain.tell(f"I can't do that now: {why}.")
            trouble, seen, hearing = why, None, False
            mic.cut()
            show_state()
    print("The voice input ended.")


def version() -> str:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "VERSION")) as f:
        return f.read().strip()


def main() -> None:
    p = argparse.ArgumentParser(description="Control your Mac by voice or text, with a "
                                            "decision model (Jev, or an open model on this Mac).")
    p.add_argument("--voice", action="store_true", help="speak commands instead of typing them")
    p.add_argument("--voice-input", metavar="PATH",
                   help="speech from PATH instead of the microphone (implies --voice), for "
                        "tests and demos: a .wav file or raw 16 kHz mono 16-bit PCM named .raw "
                        "(played in real time; convert other audio to WAV: afconvert -f WAVE -d "
                        "LEI16@16000 -c 1 IN OUT.wav), or a FIFO its writer sends to in real time "
                        "(raw PCM or WAV), silence included. Start with 0.5 s of silence (room "
                        "noise is measured then). "
                        "When the audio ends, what was said last is heard, and it stops.")
    p.add_argument("--local", action="store_true",
                   help=f"use an open decision model on this Mac: llama.cpp's llama-server at "
                        f"{decide.LOCAL}, running Liquid AI's d1-2B as the README sets it up "
                        "(--url and --model, or DECISIONS_URL and DECISIONS_MODEL, pick another "
                        "server or model on this Mac; JEV_URL and JEV_MODEL, the old names, "
                        "work too)")
    p.add_argument("--url", help="the full URL of another server's decisions endpoint (Jev's "
                                 "API), path included")
    p.add_argument("--model", help="the decision model's name")
    p.add_argument("--no-sounds", action="store_true",
                   help="no short sound when a command starts acting, waits for a yes, or "
                        "isn't understood (SKYDIVE_SOUNDS=off does the same; "
                        "SKYDIVE_SOUNDS=silent plays none but still prints the '(sound: ...)' "
                        "lines, for a recording that adds the sounds later)")
    p.add_argument("--version", action="version", version=f"Open Skydive {version()}")
    p.add_argument("--app", choices=("listen", "off"), help=argparse.SUPPRESS)  # started by the Mac app: link.py
    p.add_argument("command", nargs="*", help="run one command and exit")
    args = p.parse_args()
    if args.app:
        link.open_up()
    if args.voice_input and not os.path.exists(args.voice_input):
        raise SystemExit(f"No such file or FIFO: {args.voice_input}")
    if args.no_sounds:
        os.environ["SKYDIVE_SOUNDS"] = "off"  # read by mac_actions.sound

    if args.local:  # DECISIONS_URL and DECISIONS_MODEL still apply, but only on this Mac
        url = args.url or decide.ENV_URL or decide.LOCAL
        model = args.model or decide.ENV_MODEL or decide.LOCAL_MODEL
    else:
        url, model = args.url or decide.URL, args.model or decide.MODEL
    try:
        decide.check_url(url)
        if args.local and not decide.on_this_mac(url):
            raise SystemExit(f"--local keeps everything on this Mac, but the decisions URL (from "
                             f"{'--url' if args.url else decide.ENV_URL_NAME}) is {url}. Leave "
                             "out --local to use it.")
        key = decide.api_key(url)
        jev = Jev(key, url, model)
        if args.local:  # the local model's own request structure (local_dm.py)
            import local_dm
            jev = local_dm.client(jev, globals())
            model = jev.model  # the model that answers (Ollama's name for it, if Ollama does)
    except decide.DecisionError as e:
        raise SystemExit(str(e))
    if args.app and not key and decide.on_openrouter(url):
        raise SystemExit("There is no OpenRouter key in the Keychain.")
    if not key and decide.on_openrouter(url):
        raise SystemExit("No API key. Store your OpenRouter key in the Keychain (it will ask):\n"
                         f'  security add-generic-password -a "$USER" -s {decide.KEYCHAIN_SERVICE} -w\n'
                         "Or run an open decision model on this Mac instead: see --local in the "
                         "README.")
    missing = [n for n, ok in (("Screen Recording", mac_actions.screen_recording_ok()),
                               ("Accessibility", mac_actions.accessibility_ok())) if not ok]
    if missing and args.app:
        raise SystemExit(f"macOS doesn't allow it yet: {' and '.join(missing)}.")
    if missing:
        raise SystemExit(f"Missing permission: {' and '.join(missing)}. Turn it on for the app "
                         "you run this from (Terminal, iTerm, or Claude for its terminal panel) in "
                         "System Settings > Privacy & Security, then quit and reopen that app.")
    log = StepLog()
    planner = None  # goals need a language model: on OpenRouter only, so not with --local
    if goals.on() and not args.local and decide.on_openrouter(url):
        planner = goals.Planner(key)
    brain = Brain(jev, log, planner=planner)
    mac_actions.show_pointer()  # the big gold arrow: the agent's own pointer
    print(f"Decision model: {model}" + ("" if decide.on_openrouter(url) else f" at {jev.host}")
          + (" (it gets no screenshots: it picks what to click by name)" if not jev.sees else
             "" if jev.boxes else " (it can't point at a spot in a screenshot: it picks what to "
             "click by name)")
          + (f"; for goals: {planner.model}" if planner else ""))
    if log.dir:
        print(f"Saving screenshots and decisions to logs/{log.dir.rsplit('/', 1)[-1]}/ "
              "(AGENT_LOG=0 turns this off)")
    try:
        if args.command:
            brain.hear(" ".join(args.command), brain.look(), final=True)
        elif args.voice or args.voice_input or args.app:
            voice_loop(brain, args.voice_input, bool(args.app), args.app != "off")
        else:
            while True:
                text = input("you> ").strip()
                if text.lower() in EXIT_WORDS:
                    break
                if text:
                    brain.hear(text, brain.look(), final=True)
        brain.wait_sounds()  # one still playing would be cut off as the agent exits
    except decide.DecisionError as e:
        raise SystemExit(str(e))
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.")
    finally:
        brain.log.flush()


if __name__ == "__main__":
    main()
