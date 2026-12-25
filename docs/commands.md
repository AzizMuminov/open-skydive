# What you can say to Open Skydive

[Back to the README](../README.md)

Talk the way you would to a person sitting at your Mac. Every phrase below is a case in the
offline tests, or a plain variant of one, but you don't have to use these words: on 131 test
commands worded in ways it was never tuned on, it did the right thing in 350 of 393 runs (89%,
measured on 17 Dec 2026). "File > New Tab" means it picks that command from the app's menus:
the gold pointer goes to the menu's name in the menu bar. ⌘ is Command, ⇧ Shift, ⌃ Control.

### Give it a goal

Say what should come out of it. It works out the jobs, does them one after another in front of you
and says on screen what it is doing.

| You say | What happens |
|---|---|
| "this folder is a mess, sort it out" | Puts the files into folders, one kind at a time |
| "my desktop is a mess, sort it out" | Opens the Desktop folder first, then does the same |
| "tidy up my desktop but leave the invoices where they are" | The same, and the invoices stay |
| "make my downloads folder tidy" | The same in Downloads, using the folders that are there |
| "delete all the screenshots on my desktop and sort the rest into folders" | Asks for a yes before the screenshots go to the Trash, then sorts the rest |
| "archive everything old" | Asks on screen what counts as old, and goes on with your answer |
| "make me a note with when Apollo 11 launched and who was on board" | Looks it up in the browser and writes the note in TextEdit |
| "find the cheapest tickets to Miami on January 2nd" | Asks where you fly from, looks on several flight sites one after another, and brings the page with the cheapest one to the front |
| "find the cheapest hotel in Denver for two from March 12 to 14" | The same for hotels. You can name the sites, but don't have to |
| "find a cafe near Union Square in San Francisco that is open now" | Looks on Google Maps and names the best one |
| "show me what there is to see in Prague" | The same, with a list of the best sights in TextEdit |
| "find the video on YouTube where Steve Jobs introduces the first iPhone" | Searches YouTube and opens the video |
| "what do people on Reddit say about standing desks" | Reads the comments under several posts and writes down what they say in TextEdit |
| "prepare a post for X about our book club on Friday at seven" | Writes it in TextEdit for you to look at. It isn't posted |
| "stop" | Stops. "Go on" continues, "never mind" drops the goal |
| "leave the zip file alone", while it works | Minds that from the next job on |

A goal it reached is kept like something you taught it: the next time it does the same jobs
straight away, and "forget how to …" forgets it. A search for the best offer starts anew each time, but
it knows its way around the sites by then.
Goals need a model on OpenRouter; with `--local` it does commands only.
[How goals work](how-it-works.md#goals)

### From the demo

The seven lines of the [demo video](demo.mp4), recorded on a real Mac, and what the agent does
for each.

| You say | What happens |
|---|---|
| "Open YouTube and find NASA's Apollo 11 landing." | Opens YouTube, waits for the page, clicks its search box and searches |
| "Click on the first video." | Clicks the first video in the results |
| "Pause it and copy the title." | Two commands: a click on the player's Pause button, then a triple-click on the title and ⌘C |
| "Open Apollo 11 on Wikipedia." | Searches the web for "Apollo 11 on Wikipedia" and opens the article from the results |
| "Copy the mission dates into TextEdit." | Drags across just the dates in the article's first sentence, ⌘C, switches to TextEdit, ⌘V |
| "Go back to YouTube, press play and make the video full screen." | Three commands: the video's tab, then clicks on the player's Play and Full screen buttons |
| "Stop listening." | Stops |

### Apps and websites

| You say | What happens |
|---|---|
| "open notes", "launch safari", "start spotify" | Opens the app, or brings it to the front |
| "switch to notes", "go back to safari" | Switches to that app |
| "open whats app", "open zoom" | Opens WhatsApp or zoom.us: it matches what it heard to the names of your apps |
| "Could you please open the Notes app for me?", "Hey computer, open Safari" | Opens the app |
| "quit textedit", "hide safari" | TextEdit > Quit TextEdit, Safari > Hide Safari |
| "go to youtube.com", "open wikipedia dot org" | Opens the site in the browser in front, or in your default browser |
| "search the web for best pizza near me", "google best pizza near me" | Opens Google's results for "best pizza near me" |

### In the browser

| You say | What happens |
|---|---|
| "open a new tab", "close this tab", "reload the page" | File > New Tab, File > Close Tab, View > Reload Page |
| "go back", "go forward" | History > Back, or clicks the back or forward button |
| "switch to the youtube tab", "next tab" | Clicks the tab |
| "bookmark this page", "zoom in", "open a new private window" | Bookmarks > Add Bookmark…, View > Zoom In, File > New Private Window |
| "go to the address bar" | Clicks the address bar |
| "click on references", "click the smell link in the first paragraph" | Clicks that link on the page |
| "click on the second result", "open tony's pizzeria" | Clicks that search result |
| "find the word flavorant on this page" | Edit > Find > Find…, then types "flavorant" |
| "search wikipedia for vanilla" | Clicks the site's search box, types "vanilla", presses Return |
| "show the reader view", "show my downloads", "export this page as a pdf" | Picks the command from Safari's menus |
| "click on the email field", "check remember me", "go to the password field" | Clicks the field, or ticks the box, on a sign-in page |

### Finder

| You say | What happens |
|---|---|
| "open the downloads folder", "go to icloud drive", "open my documents folder" | Clicks it in the sidebar, or opens the folder |
| "open report.pdf", "open the projects folder" | Double-clicks it |
| "select the budget file" | Clicks it |
| "right click on notes.txt" | Right-clicks it |
| "drag report.pdf to the downloads folder" | Drags the file onto the folder in the sidebar |
| "make a new folder", "get info", "quick look at it" | File > New Folder, File > Get Info, Space |
| "move it to the trash" | File > Move to Trash, for the selected file |
| "show the files as a list", "sort the files by name", "show the path bar" | Clicks the view button, or picks the menu command |
| "rename it to final report" | File > Rename, types "final report", presses Return |
| "put all the screenshots into a folder called Screenshots" | Picks out the screenshots, clicks them with ⌘ held down and puts them into that folder; if there is none, it makes one |
| "move the invoices into Documents" | Selects the invoices and drags them together onto Documents in the sidebar |
| "select everything but the photos", "compress the songs" | Selects those files; for the songs, File > Compress |
| "search for invoice" | Clicks the search field, types "invoice" |
| "press command shift G" | Go > Go to Folder…: the menu command those keys stand for |

### Text

| You say | What happens |
|---|---|
| "type hello world", "write call the dentist on monday" | Types the words where the cursor is |
| "select the second paragraph" | Selects it: a triple-click in a browser, a drag in other apps |
| "copy the second paragraph" | Selects it, then ⌘C |
| "select everything and copy it" | ⌘A, then ⌘C |
| "copy the address", on a page that says "Juliana's Pizza is located at 19 Old Fulton St, Brooklyn, NY 11201 (in DUMBO…)" | Drags across only "19 Old Fulton St, Brooklyn, NY 11201", then ⌘C |
| "paste it into TextEdit without the formatting" | Switches to TextEdit, Edit > Paste and Match Style |
| "copy that", "make it bold", "delete it" | Acts on the selection: ⌘C, Format > Font > Bold, Delete |
| "make it upper case" | Edit > Transformations > Make Upper Case |
| "make a new note", "make a checklist", "make this line a heading" | In Notes: a new note, a checklist, a heading |
| "search my notes for budget" | Clicks the search field, types "budget" |
| "save the document", "undo that", "print this" | File > Save…, ⌘Z, File > Print… |
| "press enter twice", "press tab" | Return twice; Tab |
| "add bob@example.com to the cc field" | In Mail: clicks the Cc field, types "bob@example.com" |

### Windows, menus and dialogs

| You say | What happens |
|---|---|
| "minimize this window", "close the window", "make it full screen" | Window > Minimize, File > Close, View > Enter Full Screen |
| "switch to the next finder window" | Window > Cycle Through Windows |
| "open the format menu" | Clicks Format in the menu bar |
| "switch to scientific mode", "add a bcc field", "open the notes settings" | Picks the menu command in Calculator, Mail or Notes |
| "go to the wallpaper settings", "go to bluetooth", "turn off play sound on startup" | In System Settings: clicks the item or the switch |
| "don't save", "cancel", "save it" | Clicks that button in the dialog in front, or presses its key |
| "don't allow", "allow it" | Answers a permission alert |
| "open spotlight", "show mission control", "lock the screen" | ⌘Space, ⌃↑, ⌃⌘Q |
| "take a screenshot" | ⇧⌘3 (or ⇧⌘4, ⇧⌘5) |

### The gold pointer

| You say | What happens |
|---|---|
| "move the mouse to the Downloads folder in the sidebar" | Moves the pointer there, without clicking |
| "hover over the link to the taste article", "put the pointer on the share button" | Moves onto it, so its tooltip can show |
| "move the mouse a little to the left" | Moves it a short way (4% of the screen) |
| "move the mouse to report.pdf", then "double-click here" | Double-clicks report.pdf, under the gold pointer |
| "move the mouse to the Downloads folder in the sidebar", then "scroll down here" | Scrolls the sidebar, not the window |
| the same move, then "drag report.pdf there" | Drags report.pdf onto the Downloads folder |

### Calculator

| You say | What happens |
|---|---|
| "what's 10,241 times 10,000" | Types `10241*10000=` in one go |
| "eight plus five", "what is four times two" | Types `8+5=`, `4*2=` |
| "times 2", with 8 on the display | Types `*2=`, going on from the number shown |
| "divide 100 by 4", "a hundred over four" | Types `100/4=` |
| "work out 96 divided by 3, no wait, 96 divided by 4" | Types `96/4=`: only the correction |
| "clear it", "copy the result" | Clicks AC; ⌘C |
| "convert currency" | Convert > Currency… |

### Media and scrolling

| You say | What happens |
|---|---|
| "turn the volume up", "make it louder" | The volume-up key |
| "turn the volume down three times" | The volume-down key, three times |
| "mute", "pause the music", "next song", "play the previous song" | Mute, play/pause, next or previous track |
| "scroll down", "scroll up a little" | Scrolls; how far is a level the model picks |
| "scroll down until you see the comments" | Goes on, screen by screen, until they are in view |
| "go to the top of the page", "go to the end of the document" | ⌘↑, ⌘↓ |
| "press the down arrow three times" | ↓ three times |

### Several commands in one breath

| You say | What happens |
|---|---|
| "Open Safari and go to youtube.com" | Opens Safari, then the site |
| "Open Notes, make a new note and type buy milk" | Three commands, one after another |
| "Select all, copy, and then open Notes" | ⌘A, ⌘C, then opens Notes |
| "New tab. Go to apple.com." | File > New Tab, then opens apple.com |
| "Open Calculator. What's 8 plus 5?" | Opens Calculator, types `8+5=` |
| "Close the Google tab, then work out 96 divided by 4" | File > Close Tab in Safari, then `96/4=` in Calculator |
| "Scroll down and then go back" | Scrolls, then clicks the back button |
| "Type salt and pepper" | One command: types "salt and pepper" |
| "Select the third" (pause) "paragraph" | Waits for the rest, then selects the third paragraph |
| "Click on the" (pause) "references link" | Waits for the rest, then clicks the link |
| "Open the, uh, downloads folder" | Opens Downloads |

Where one command ends and the next begins is a question to the model too, so the "and" in
"salt and pepper" doesn't split it.

### One command, several actions

Some commands take more than one action. After each action the agent looks at the screen
again, tells the model what changed, and asks again, until the model says the command is done
(at most 6 actions). Two questions shape this: does the command first have to get to what it
acts on (another tab, an app, a file, some text, a field), and does one more action then do all
the rest. When the model has already picked that next action, the agent does it right after
looking, without asking again.

| You say | What happens |
|---|---|
| "close the second tab", with another tab in front | Clicks the second tab, then File > Close Tab |
| "add the inbox tab to my reading list" | Clicks the Inbox tab, then Bookmarks > Add to Reading List |
| "switch to the tab where the server is running" in Terminal, "go to the second tab" in Finder | Clicks that tab: tabs work in any app, not only the browser |
| "quit notes", "hide notes", with Safari in front | Switches to Notes, then Notes > Quit Notes or Notes > Hide Notes |
| "minimize notes", "close the notes window", with Safari in front | Switches to Notes, then Window > Minimize or File > Close |
| "move report.pdf to the trash", "get info on the budget file" | Clicks the file, then File > Move to Trash or File > Get Info |
| "rename notes.txt to todo" | Clicks notes.txt, File > Rename, types "todo", presses Return |
| "make the second paragraph bold", "delete the third paragraph" | Selects the paragraph, then Format > Font > Bold, or Delete |
| "copy the address of this page" | Clicks the address bar, then ⌘C |
| "search youtube for cats", on YouTube | Clicks YouTube's search box, types "cats", presses Return |
| "drag report.pdf onto the downloads tab" | Drags the file onto that Finder tab |
| "open finder, go to downloads and switch to list view" | Opens Finder, opens Downloads, clicks the list view button |

### Teach it something new

Show it a task once, by voice, and ask for it again with other details. It carries out each step
as you teach it.

| You say | What happens |
|---|---|
| "Let me show you how to take notes on Apollo 11" | Starts learning: what you say next are the steps |
| "search the web for Apollo 11 on Wikipedia", "click the Wikipedia result", "copy the first sentence", "open TextEdit", "paste it" | Does each one, and remembers it as a step |
| "no, not that one" | Leaves out the last step |
| "that's it" | Saves it as "take notes on (thing)" |
| "take notes on Voyager 1" | Does the same steps, with Voyager 1 |
| "I want to take notes" | Asks "What?" on screen, and goes on with your answer |
| "remember that as my morning setup", after opening a few apps | Saves what you just did under that name |
| "forget how to take notes" | Forgets it |

When a step doesn't work, it stops and says where. Do that part by voice, then say "go on": it
finishes the task, and does it your way from then on. Steps that can't be taken back still wait
for a yes. [How recipes work](how-it-works.md#recipes)

### Waits for a yes, or does nothing

| You say | What happens |
|---|---|
| "send the email" | Nothing yet: a soft pop, and it prints that this can't be taken back; it waits up to 20 seconds for a spoken yes |
| then "yes, send it" | Message > Send |
| or "no wait, don't" | Nothing |
| or "open my calendar" | Drops the send and opens Calendar: a new command is not a yes |
| "empty the trash" | Waits for a yes |
| "Um, let me think", "Yeah, I'll call you back in five minutes", "Thanks, that's all" | Nothing: not a command |
| "Do you think we should order pizza tonight?", "how many notes do I have" | Nothing: it only acts, and can't answer questions |
| "Open the", and then nothing | Nothing: the command was cut off |
| "make me a sandwich" | Nothing, with a low thud: no action can do it |

Whether a step can't be taken back is a question to the model: sending a message or email,
posting or sharing publicly, deleting files for good, moving many files to the Trash at once,
throwing away unsaved work you didn't ask to discard, buying or paying, and submitting an
order, payment or application all wait for your yes.