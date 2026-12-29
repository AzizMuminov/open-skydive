# Goals: the design

How Open Skydive reaches a goal, as it works now. Read it before working on goals, change it after.

You say what you want, and the Mac does it in front of you with mouse and keyboard. DeepSeek names the jobs, a recipe turns
each job into options, and Jev picks them one by one.

![How a goal runs](goals-1-how.png)

| Who | Does | Never does |
|---|---|---|
| DeepSeek | names the jobs with their details (of a drawing also its corner points), compares what was read, talks to you, writes recipes | says what to click |
| Recipe book | holds what is known about a kind of job or a site | holds code, or anything you said |
| Atomizer | offers what can be done on this screen, turns a picked option into its moves | picks |
| Jev | picks: the option, the entry, the tab, waiting, done | plans or writes |
| Eyes and hands | look, click, type | decide |

## Where it stands

| Kind of goal | Recipes | The whole goal on a real Mac |
|---|---|---|
| Flights, three sites | searching and reading on Google Flights, Kayak, Skyscanner | about 50 s; 184 s without recipes |
| Hotels, three sites | the same on Booking, Expedia, Kayak, written by DeepSeek after one search and tidied up by hand | 66 to 68 s; 217 s the first time |
| A certain video, and what people say under it | for any page: search a site, open a result, read the comments | 15 s; 31 s with a summary of the comments |
| What people say on Reddit or Facebook | the same ones, and going back to the list | 24 to 43 s, one to four threads |
| Places: a cafe that is open now, the sights of a city | searching Google Maps | 19 s; 44 to 56 s with a list written down |
| A whole trip on a budget: flight, hotel, sights, food, and a plan written down | those for flights, hotels and maps, and a note on how to go about it | 51 to 57 s |
| Papers in a folder: what is missing or doesn't fit together | finding a page on a site, the way on a map, and a note | 35 to 45 s; up to 75 s when a search leads astray |
| A post for social media | a new document in TextEdit | 7 to 10 s; it is never posted |
| Files in Finder: sorting a messy folder | none needed: a job is one of the app's own commands | 35 s for 24 files |
| A 3D model in Blender, such as a dinosaur, a car or a plane | starting it, drawing a part, taking a colour, showing it, and a note with the usual widths of a body, a leg or a wheel: no model is stored, it designs each one | about 90 s, 12 to 19 jobs; it thinks for 8 to 25 s of them, most of it while the model is being set up |
| Mails | a note on how to go about it, no recipe | not tried: it takes your own mailbox |
| Anything else | none yet, so it goes in small steps, and what worked becomes a recipe | 26 to 180 s |

**Next:** mails in a real mailbox · Instagram and X, which show nothing until you have signed in · recipes for apps, learned at work.

## A goal, step by step

"Find the cheapest hotel in Chicago for two people from January 15 to 17."

1. **A goal or a command?** One more question in the call that every sentence gets anyway. Commands take no longer.
2. **DeepSeek names the jobs,** all of them at once (1 to 2 s). It gets the names of the recipes for such goals and calls them
   like tools. Without a recipe it says the job in words: "Fill in the hotel search form on booking.com and start the search".

   ```
   search_hotels(at='booking.com', place='Chicago', from='2027-01-15', to='2027-01-17')
   read_results(at='booking.com', by='price')
   ```
   **While it thinks, the ground is prepared.** Jev picks what the goal needs in any case from the recipes that open their site or
   their app by themselves, or "none of them". That one is begun without its details: a website is only brought up, an app is set
   up as far as that goes, such as the four views of a new 3D model. Nothing is filled in, checked, sent or ended that way. When
   the plan is there, its job goes on in the same place, with all that was done for it. If the plan begins with what was in front
   before ("this page", "this folder"), or if DeepSeek asks something, that comes to the front again first. A dinosaur that took
   14.6 s to think up was begun only 2.4 s later than a model whose points were known.
3. **The atomizer looks and offers.** Names on the page first; where a page doesn't tell them in time, the words from a
   picture. Only options whose things are there are offered.
4. **Jev picks one,** in 0.1 s. `fill` is place and dates in one go: five moves from one pick.
5. **The hands do its moves,** each as soon as its own thing is there. At the first surprise the option ends, what is done
   counts, and Jev picks anew.
6. **A slow page is left for later.** The other sites go on meanwhile, each in a tab of its own.
7. **DeepSeek compares** what was read, and Jev checks the end on the screen: the offer is in front, and the last sentence is
   true.

![One job](goals-2-one-job.png)

These options always stand beside those of the recipe: **other** (one small step, picked from all that is on the screen),
**wait**, **later**, **done**, **stuck**. A job without a recipe goes in small steps from the beginning.

Your yes comes before anything is sent, posted, bought or deleted. A robot check, a sign-in or a password is yours alone.

## Recipes

Folders of short files. A new kind of work is a new file, never new code.

```
recipes/                     comes with the app; my_recipes/ has the same folders for what was learned here
  any page/                  search_site · find_page · open_result · go_back · read_results · read_comments · go_to_tab
  websites/                  context: what holds in any browser
  websites/travel/           search_flights: what holds on every flight site
  websites/travel/kayak/     search_flights: only what is special there
  websites/maps/             search_places · find_route
  apps/textedit/             new_document
  apps/blender/              start_model · draw_part · draw_from_above · take_colour · show_model
```

The site's own recipe comes first, then the one for its kind, then the one for any page. DeepSeek is told of those for any page,
for apps, and for the kind of site that the goal needs. A note on a kind of work can name one more folder: `memory/goals/find
places.md` has the line `Recipes: websites/maps`. A recipe fills Jev's whole call:

| Part | Goes into |
|---|---|
| `context` | the prompt, with that of the folders above, at most 500 letters |
| `options` | the main question. Each is a whole thing to do, most of 1 to 10 moves |
| `look_for` | more questions in the same call, such as "are the results complete?" |

This one was written by DeepSeek, after it had searched Booking once without a recipe:

```json
{"at": "booking.com",
 "says": "search hotels in {place} from {from} to {to}",
 "blanks": {"place": "a city", "from": "a day like 2027-01-15", "to": "a day like 2027-01-17"},
 "context": ["The calendar opens by itself once a place is picked."],
 "options": {
   "open":    {"when": "another page is in front", "do": ["open {at}"]},
   "dismiss": {"when": "a sign-in window is in the way", "do": ["click «Dismiss sign-in info.» (button)"]},
   "fill":    {"when": "more than one of these is still missing or wrong", "do": ["place", "dates"]},
   "place":   {"when": "{place} isn't in yet", "do": ["click «Search in your own words» in «Search properties» (text field)",
                                                      "type {place}", "pick «{place}*» (entry)"]},
   "dates":   {"when": "the days aren't set yet", "do": ["day {from}", "day {to}"]},
   "month":   {"when": "the calendar is open and doesn't show the day to pick", "do": ["click «Next month» (button)"], "times": true},
   "start":   {"when": "all of it is filled in", "needs": "right", "do": ["click «Search» in «Search properties» (button)"], "ends": true}}}
```

| Word | Means |
|---|---|
| `click «name» in «group» (kind)` | the thing with that name. `*` stands for any words, `|` for "or". A detail in it may be written with other quotes or dashes on the page |
| `… unless «…»`, `… if «…»` | not if that is there; only if that is there |
| `type {place}`, `pick «…» (entry)`, `day {from}` | into the field with the cursor; from the list that comes; in a calendar, however it writes the day |
| `menu «File > New»` | a command from the menus of an app |
| `draw {points} in «Right» (176 wide) with ctrl+right click` | a drawing, point by point, in the part of the window that has this name in its corner; so much of the drawing's measure is as wide as that. `from above`: a point says how far back it is and how far out |
| `press g x -1.5 return`, `point at «name»` | keys and numbers in a row; the pointer goes there, for keys that mean what is under it |
| `open {at}`, `go to {at}`, `return`, `read` | a new tab with that address; its own tab; back to its page; the page's words to DeepSeek |
| `when` | how Jev can tell that it is right, in the names that stand on the screen: "only one view" is nothing it can see, "«User Perspective», and no «Front» yet" is. That took the first step in Blender from 0.66 to 0.97 |
| `[, sorted by the {by}]` | words in brackets are only said if the job has their detail |
| `needs`, `else` | what has to be answered with yes for it, and `wait`: until then it waits. `right`: the form is set to just what the job says. What the screen shows by itself isn't asked: `«Edit Mode», no «Front», colour` is something that is there, something that isn't, and an option that is done |
| `must` | details without which the job can't be done |
| `after` | what comes before it, if the page has it: `read` comes after `cheapest` |
| `then` | what comes once it has worked, if any change isn't enough. `a page`: one of its own, and the job goes on there, whosever it is |
| `times`, `ends`, `done` | several times in a row; it ends the job; how one can tell that the job is done |
| `instead_of` | it does the same thing as that option, in another way |
| `words` | a detail as this site calls it: "round trip" is "Roundtrip" at Skyscanner. A number in its own measure: `{"times": 0.15}` |

## How it learns

After a goal, while you go on, DeepSeek gets each job with its steps and what came of them:

- **It worked without a recipe:** DeepSeek writes one. Detours are left out, details become blanks, names are cut to the part
  that stays the same.
- **"Other" had to help a recipe out:** what it did becomes an option of that recipe, beside those that are there.
- **An option doesn't fit the page any more:** what worked in its place is added with `instead_of`. Each option is marked with how it
  went the last time. Of several for the same thing the one that worked is offered, and one that failed isn't.
- **It is of use only once,** such as closing a notice: nothing is written.

Tried on the real Booking.com with two names in the recipe that were wrong on purpose: the first search still got through (17 s),
DeepSeek had the recipe repaired 4 s later, and the next search took 12 s.

The code checks each recipe: only moves that exist, only things that really were on the page. If its moves repeat a name from the
job, such as that of a city, DeepSeek is asked whether that is a blank. Never saved in it: what you say or
type, and names of mails, files or people. (A goal it reached is kept apart from these recipes, in your words, on your Mac.)
A recipe goes to Jev only, which can do no more than pick, so words from a web page never turn into instructions.

## The state

Nothing is a history. A job is always in a state, and everything goes by that:

| State of | Holds |
|---|---|
| the goal | one line of what you want · jobs done, running, put aside · results so far · your answers |
| a job | the page in front · what stands in the fields · what is done · what can be done here · nothing of the goal |
| a small step | what is on the screen |
| looking through a page | what has been seen of it so far |
| the tabs | whose each one is, which job ended there, and the pages it showed before |

It stays in the app while you stop it or answer a question, so "go on" takes up right there.

## The rules of the core

They hold for every page and every app. A fault gets fixed here, for its whole kind, never where it showed up: no limits on how
often something may be done, no lines in a prompt against a fault, nothing for one site.

**States**

| Rule | What it prevents |
|---|---|
| A way that was taken from a state isn't offered there again until a new state comes | circles of any kind, without counting (it once opened 90 tabs) |
| A way has one name: offered, picked and noted under it | the same click again under another name |
| What changes by itself, such as a counter or an advert, is no part of a state | "something new" where nothing is |
| Scrolling goes by what has been seen of the page | up and down the same list |
| A way that only led to another page and back isn't taken there again | the same advert, opened over and over |
| Only the clock ends something: 20 s without anything new in a recipe, 60 s in small steps | a job that is cut off although it goes well |
| A job is told nothing of the goal | picking what comes after the job. On ten recorded lists it read four with the goal in the question, and all ten without |
| A job is in one tab, known by its identity in macOS or, where only one is open, by the page's own name, and each tab says what it holds | the wrong tab, when titles change or are the same |
| A tab remembers the pages it showed: "Go back" says where it leads, and a page is there again once its title is | going back twice; clicks on the page that is just leaving |
| The page of a result is the job's page, also when it belongs to another site or comes in a new tab | searching all over again, as the result was elsewhere |
| A page with a new address that still shows the old things isn't there yet, for 2 s at most | reading the results of the last search |
| What was read stays in the state until something of it is noted. So does the screen that the goal was said at: "this folder" means what is on it | opening the same papers once more |
| A job that has read the very same page twice isn't begun again | looking for what a page doesn't tell |
| A job on a website begins in the browser | an address typed into the document in front |
| A job knows which others wait, and Jev says whether they go first | sitting in front of a page that loads |
| All is filled in, but it isn't right: its parts are open again | a form that forgot a click |
| What comes first, such as sorting before reading, can still come until the page is at rest | reading a list a moment before its button to sort appears |
| A doubt about the end is told once. "Done" without another job then counts, and you hear of the doubt | going on for 50 s after the answer was found |

**Eyes**

| Rule | What it prevents |
|---|---|
| Not known isn't the same as not there | giving up on a page that is slow to tell its names |
| Names first, else the words from a picture. Before it waits, it looks with both | waiting for prices that a page never tells by name |
| What a job calls by its name is looked up on the whole page | scrolling through a list for it |
| Two looks are compared only where both saw the same way | "new" that is only another way of looking |
| It reads on in pictures only where a page shows more prices than it tells by name | scrolling through a whole list for the price in an advert |
| The end is looked at once the page is at rest | "not done", as it was still loading |
| What was typed is read back by its letters and numbers. If some are lost, it is typed again, slower | a typo that hides behind the quotes and dashes of the app |
| What came of a step is told as of now | "nothing changed", while the list was sorted a second later |
| Nothing is done before the effect of the last move is there | clicks into a page that is still changing |
| A field that has missed its click gets it once more | words typed into nothing, as the page was still being built |
| Prices are compared column by column. One that a page only tells in words is told, too | reading in pictures for nothing; "no price found" |
| An app is looked for in its usual folders first, and one whose window shows needs no wait | a second lost at each change of the app |
| A calendar's days count, also those below the edge | looking for January in February |
| In doubt it hears of what stands further down, too | "no results", where two adverts fill the window |
| Looks with a picture and without one aren't compared | a page that never seems to come to rest |
| A window that tells macOS nothing is read from its picture alone: words, boxes with their names and what they hold, and what the last step brought (`drawn.py`) | small steps by guess in an app that draws everything itself |
| Only what has changed in such a picture is read again | most of a second for every look |
| There a name counts also with a space, a little picture in front or a letter of a long word read wrong, but not with another short word: "Location X" isn't "Location Y" | 5 s of waiting for an entry that is there |
| What keys or a drawing did is seen by the picture, not by its words | drawing the same part twice |
| A part of a window ends at a line from end to end | a drawing of the wrong size, in the wrong place |
| A menu that is open isn't opened again | closing it with the same click |
| What lies over the page is told, and nothing under it is offered | clicks on a page behind a survey |
| Right before a click it asks the thing where it is now. A click goes where the name stands | clicking beside it, while a list is being sorted |
| Before it says that a form is wrong, or picks among things with one name, it looks at the picture, too | filling in a form that is right already; an airport instead of the city |

**Questions**

| Rule | What it prevents |
|---|---|
| One decision, one question | two answers that contradict each other |
| Jev is told the whole page, a line of a list as one row | the cheapest offer behind the end of the list |
| What can be reckoned is told as a fact, such as whether a day is in a calendar | arithmetic, which it can't do |
| A name that isn't quite the recipe's is a question | failing on "Denver (Any)" |
| What doesn't hold isn't spoken of: a notice over the page, or an order that nobody asked for | a small step, where all was there to read |
| If what an option needs is clearly there, that counts for it and against "wait" | waiting in front of a finished list |
| What was written is checked with its whole text | doubts about every document |
| Waiting ends once the page is still | "Fetching results" for ever |
| What the browser loads counts as long as it brings something to the page | 20 s in front of a finished list, as an advert never ends |
| An answer counts only for the screen that it was given for, in small steps, too | a click on what isn't there any more |
| A call that lacks a detail is taken as words | "go back to {page}" |
| A job that is only called like a recipe is left out, and DeepSeek hears of it | small steps that make something of "take_colour_placeholder" |
| DeepSeek is told of its jobs by its own calls | a call said in words the second time |
| Its first answer that is of use counts, not the first one that comes: on something new it can think until there is no room left for the answer | a goal that ends with "has no job in it" |
| The note on 3D models answers what it would puzzle over (which widths, how much to plan) and holds no finished model | half a minute of thinking for each new thing, or a model that is only a copy |
| What differs only in its numbers is nothing new | waiting for ever on a page with a countdown |
| A job can be begun before its details are known: an option is offered as soon as it has all that it fills in | standing still while DeepSeek thinks |
| What was begun is a state of the goal, with what was in front before. It survives a stop, a lost request and a question, and it isn't used if another job has been at that place since | beginning twice, or a job about "this page" on another page |
| Every job of a plan goes the same way, also the first one: put aside it comes back, stopped or broken off it goes on where it was | the first job after each answer that got lost |
| Nothing that is prepared holds up the plan or a "stop", and whoever goes elsewhere meanwhile is left alone until the plan is there | waiting for a slow page that isn't needed yet, or a page that comes to the front again and again |
| What is said while a plan is made is heard before its first job begins | doing the very thing that was just ruled out |
| What one screen can't show isn't held against the goal | "not done", as other tabs can't be seen |

**Between you and it**

| Rule | What it prevents |
|---|---|
| Each thing you say has its own stop | a "stop" that is understood late and ends the next thing, or one that comes early and is lost |
| A yes counts only as long as its question stands. Then the step is forgotten, with the recipe it was in | an old "delete", done after a yes to something else |
| A break in the sound ends what was being said | words from before the microphone went off, done when it is on again |
| What you type is always meant for it: it stops the goal, belongs to it or comes next | typed words that vanish |
| While you type to it or have its menu open, its hands are still | its letters in your field, and yours in its page |
| What it shows is what is under way, not its last sound | "Listening" while it works |
| A key that came up without ever going down is pressed again: macOS counts what gets through to the apps | a number that lacks a digit, and a part of the model that comes out wrong: an app that listens to all keys loses about one press in 900 |
| So is a modifier key that didn't get through, going down or up, and before anything is clicked with it | a drawing whose Control was lost: its right clicks opened a menu and chose something there, "Online Manual" too, which brought the browser to the front |
| Its last words stand beside the window in front, not on it, and if that fills the screen, in its lower corner | a message that covers what it has just written |
| The hands tell the gold arrow by when it has to be at a place, and press then; it has no list of places to catch up on. In a drawing it leaves for the next corner as soon as one is pressed | a part that is there before the arrow has gone around it: it glided 0.16 s to each corner, one after the other, and the clicks came every 0.06 s |
| What it says makes room for what is being drawn, and stands beside all that was drawn in that app | words that hide the outline of a leg while it is drawn |
| An error ends what was said, not the agent | an agent that is off after one lost request |

One count is left on purpose: after 20 answers of the language model, each with as many jobs as it likes, a goal stops and waits for
your "go on".

## When something goes wrong

| What | Then |
|---|---|
| A pop-up | "other" closes it. If it is part of the site, it becomes an option of the recipe |
| The recipe doesn't fit this page | its options aren't offered, and the job goes in small steps. What worked goes into the recipe |
| An option stops halfway | what is done counts, Jev picks anew |
| A site sends its own tab on to a partner | `return`, as a person would |
| A job is stuck | DeepSeek hears how far it came, and says it in another way or leaves that site |
| A site leads nowhere | it is closed with its reason, and another one takes its place |
| The network fails | a goal tries again for 20 s |
| You say "stop" | it stops after the move under way and keeps the state |
| Something else comes to the front, such as a call | Jev says whether a step brought it. If not, nothing is touched, and it waits for your "go on" |

## Speed and cost

| Miami, three flight sites | Without recipes | With them |
|---|---|---|
| Three searches | 51 s | 27 s |
| Sorting and reading three lists | 118 s | 15 s |
| DeepSeek, and going to the best offer | 15 s | 5 s |
| **All** | **184 s** | **47 s** |
| Calls to Jev | 129, 1.5 million tokens | 35, 0.1 million tokens |
| Cost | 9.1 US cents | 1.1 US cents |

Where the 47 s go: 18 s mouse and keyboard, which you are to see, 18 s looking, 3 s DeepSeek, 2.5 s pauses, under 2 s Jev, the
rest pages that load.

Spoken commands take no longer: whether it is a goal is one of the questions that they ask anyway. 333 of the 345 tests pass.

## Not built

- The first job starts while DeepSeek is still writing the others (about 1 s).
- Results are read beside the work.
- One picture with labels for "other", instead of names and picture.

**Not known yet:** how well recipes hold when a site changes, and how many of the everyday goals it has never seen it reaches.
