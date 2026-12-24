"""Recipes: what the user taught Open Skydive to do, kept on this Mac.

A recipe is a goal and the commands that reach it, in the user's own words, with blanks for the
details:

    find flights to {place}
      1. open google flights
      2. type {place} in the where to field
      3. press search

Each command is carried out, and checked, as if the user had just said it (agent.Brain.run). So a
recipe knows nothing about the screen, and still works when a page looks different the next time.

It is taught in two ways: "let me show you how to find flights to Tokyo", then the steps, one by
one, then "that's it"; or "remember that as ..." after doing something. What is a detail is what
the user said in the goal and would say differently another time: "Tokyo" becomes {place} there and
in every step that uses it. The rest of a step stays as it was said.

The decision model never writes anything here. It picks: which words are a detail, which recipe a
command means, which of the user's words fill a blank. A recipe keeps the sentence it was taught
with, to be found again by; it stays in its file on this Mac, which can be read, changed or deleted.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import decide

HOME = os.path.dirname(os.path.abspath(__file__))
MINE = os.environ.get("SKYDIVE_RECIPES") or os.path.join(HOME, "my_recipes")  # one file each
MAYBE = 0.3          # this likely that a command means a saved recipe: ask if they want all of it
TEACH = 0.7          # this sure that the user is teaching, not asking for something
DETAIL = 0.5         # this sure that a detail is left in the goal: the likeliest words are it
PART = 0.5           # this sure that an earlier command was part of what is to be remembered
ALL = "all of it"    # the answer when they do, and not only one of its steps
WHOLE = 0.6          # this sure of it: follow the recipe
MOST_DETAILS = 5     # blanks in one goal
MOST_STEPS = 20
MOST_RECIPES = 200   # offered with a command: a question takes 255 options
MANY = 40            # with more recipes than this, their steps are left out of the question
DROP_AFTER = 3       # a recipe that failed this often, and more often than it worked, isn't offered
KINDS = {"place": "a city, a country, an address or another place",
         "person": "a person or a group of people",
         "date": "a day, a time, a month or dates",
         "number": "an amount, a price or how many",
         "thing": "something to find, open, play, buy or copy",
         "words": "words to type, write or send",
         "app": "an app",
         "website": "a website",
         "file": "a file or a folder"}
ASK = {"place": "Which place?", "person": "Who?", "date": "When?", "number": "How many?",
       "thing": "What?", "words": "Which words?", "app": "Which app?",
       "website": "Which website?", "file": "Which file or folder?"}
NOT_SAID = "not said"
SMALL = set("a an the my your his her our their this that these those some any to for from in on at of "
            "by with and or as into onto me it is".split())  # never a detail by themselves
BLANK = re.compile(r"\{([^{}]+)\}")


@dataclass
class Recipe:
    goal: str                 # "find flights to {place}"
    steps: list[str]          # commands with the same blanks
    blanks: dict[str, str]    # each blank and its kind: {"place": "place", "place 2": "place"}
    taught: str = ""          # the goal as the user taught it: "find flights to Tokyo"
    worked: int = 0
    failed: int = 0
    path: str = ""            # its file
    true_when: list[str] = field(default_factory=list)  # of a goal (goals.py): what the screen shows
    #                                                     once it is reached, checked at the end

    @property
    def title(self) -> str:
        """The goal as shown to the user and to the model: "find flights to (place)"."""
        return BLANK.sub(lambda m: f"({m[1]})", self.goal)

    def commands(self, values: dict[str, str | None]) -> list[str]:
        """The steps with the blanks filled in."""
        return filled(self.steps, values)

    def missing(self, values: dict[str, str | None]) -> list[str]:
        """The blanks a step needs and nobody filled."""
        used = {b for s in self.steps for b in BLANK.findall(s)}
        return [b for b in self.blanks if b in used and not values.get(b)]


@dataclass
class Lesson:
    """A goal being taught, and its steps so far."""
    goal: str
    steps: list[str] = field(default_factory=list)
    since: float = field(default_factory=time.time)


@dataclass
class Running:
    """A recipe under way: waiting for a detail (`ask`), for a yes, or for help with a step."""
    recipe: Recipe
    values: dict[str, str | None]
    step: int = 0                  # the next step, from 0
    ask: str = ""                  # the blank the user was asked for
    stuck: bool = False            # the step at `step` didn't work: the user may show it
    shown: list[str] = field(default_factory=list)  # what they did for it since
    since: float = field(default_factory=time.time)
    said: str = ""                 # what the user asked for, in their words


class Book:
    """The recipes the user taught, a file each in `folder`."""

    def __init__(self, folder: str = MINE):
        self.folder = folder
        self.recipes: list[Recipe] = [r for p in sorted(self._files(folder)) if (r := self._read(p))]

    @staticmethod
    def _files(folder: str) -> list[str]:
        try:
            return [os.path.join(folder, f) for f in os.listdir(folder) if f.endswith(".json")]
        except OSError:
            return []

    @staticmethod
    def _parse(item, path: str) -> Recipe | None:
        """A recipe from its file's contents; None when it isn't one (it may be edited by hand)."""
        try:
            goal, steps = str(item["goal"]).strip(), [str(s).strip() for s in item["steps"]]
            blanks = {str(b): k if k in KINDS else "thing"
                      for b, k in dict(item.get("blanks") or {}).items()}
            for b in BLANK.findall(" ".join([goal, *steps])):
                blanks.setdefault(b, "thing")
            if not goal or not steps or not all(steps):
                return None
            return Recipe(goal, steps[:MOST_STEPS], blanks, str(item.get("taught") or ""),
                          int(item.get("worked") or 0),
                          int(item.get("failed") or 0), path,
                          [str(s) for s in item.get("true_when") or []])
        except (KeyError, TypeError, ValueError):
            return None

    def _read(self, path: str) -> Recipe | None:
        try:
            with open(path, encoding="utf-8") as fh:
                return self._parse(json.load(fh), path)
        except (OSError, ValueError):
            print(f"  (can't read the recipe {os.path.basename(path)}: left out)")
            return None

    def save(self, r: Recipe) -> None:
        """Write a recipe to its file; one with the same goal is replaced."""
        os.makedirs(self.folder, mode=0o700, exist_ok=True)
        if not r.path:
            old = next((x for x in self.recipes if x.path and _same(x.goal, r.goal)), None)
            r.path = old.path if old else self._new_path(r.goal)
        body = {"goal": r.goal, "taught": r.taught, "steps": r.steps, "blanks": r.blanks,
                "worked": r.worked, "failed": r.failed,
                **({"true_when": r.true_when} if r.true_when else {})}
        part = r.path + ".part"  # never half a file
        with open(part, "w", encoding="utf-8") as fh:
            json.dump(body, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(part, r.path)
        self.recipes = [r] + [x for x in self.recipes if x is not r and not _same(x.goal, r.goal)]

    def _new_path(self, goal: str) -> str:
        name = re.sub(r"[^a-z0-9]+", "-", BLANK.sub(r"\1", goal).lower()).strip("-")[:60] or "recipe"
        path, n = os.path.join(self.folder, name + ".json"), 2
        while os.path.exists(path):
            path, n = os.path.join(self.folder, f"{name}-{n}.json"), n + 1
        return path

    def forget(self, r: Recipe) -> None:
        """Remove a recipe of the user's: its file is renamed, not deleted, so it can come back."""
        if r.path:
            try:
                os.replace(r.path, r.path + ".forgotten")
            except OSError:
                pass
        self.recipes = [x for x in self.recipes if x is not r]

    def count(self, r: Recipe, worked: bool) -> None:
        """How a run of it went."""
        r.worked, r.failed = r.worked + worked, r.failed + (not worked)
        if r.path:
            self.save(r)

    def offered(self) -> dict[str, Recipe]:
        """The recipes a command may mean, by title; not the ones that keep failing."""
        good = [r for r in self.recipes if not (r.failed >= DROP_AFTER and r.failed > r.worked)]
        return {r.title: r for r in good[:MOST_RECIPES]}

    def found(self, answer: dict | None) -> tuple[Recipe | None, float]:
        """The likeliest recipe in the answer to recall_question, and how likely it is; None when
        none is likely enough to look at (fill then asks if they want all of it)."""
        p = {k: v or 0.0 for k, v in ((answer or {}).get("probabilities") or {}).items()}
        offered = self.offered()
        best = max((t for t in offered if t in p), key=p.get, default=None)
        if best and offered[best].true_when and p.get("none", 0.0) > 0.5:
            best = None  # a goal's recipe does a lot at once: only when it is likelier than not
        return (offered[best], p[best]) if best and p[best] >= MAYBE else (None, 0.0)

    # ---------------------------------------------------------------- questions for the model

    def recall_question(self) -> dict | None:
        """Which saved recipe the user's words mean; asked along with every command."""
        offered = self.offered()
        if not offered:
            return None
        return {"type": "choice", "criteria": {
            **{t: self._about(r, len(offered) > MANY) for t, r in offered.items()},
            "none": "none of these: another kind of task, or one simple step such as a click, "
                    "opening an app or scrolling"}, "instructions":
            "Things the user taught before are saved as recipes, with blanks in brackets for the "
            "details. Is what the user now said the same kind of task as one of them, and which? "
            "Other words and other details don't matter, nor does a detail they left out: the agent "
            "asks them for it before it starts. 'none' when it is another kind of task, when it is "
            "only one of a recipe's steps, or when following the recipe would do something they "
            "didn't ask for."}

    @staticmethod
    def _about(r: Recipe, brief: bool) -> str | None:
        """What the model is told about a recipe besides its goal; less when there are many."""
        note = f"taught as «{r.taught}»; " if r.taught else ""
        if not brief:
            note += "its steps: " + "; ".join(BLANK.sub(r"(\1)", s) for s in r.steps[:4])
            note += "; ..." if len(r.steps) > 4 else ""
        return note.removesuffix("; ") or None

    @staticmethod
    def teach_question(lesson: Lesson | None, stuck: bool = False) -> dict:
        """Whether the user is teaching; asked along with every command."""
        if lesson:
            return {"type": "choice", "criteria": {
                "end": "that was all, and it should be saved: 'that's it', 'done', 'that's how you "
                       "do it', 'save it'",
                "undo": "the last step was wrong and should be left out: 'no, not that one', "
                        "'leave that out', 'scratch that'",
                "cancel": "stop teaching and save nothing: 'never mind', 'forget it', 'cancel'",
                "none": "the next step to carry out, or talk not meant for the agent"},
                "instructions": f"The user is teaching how to «{lesson.goal}», step by step; the "
                                "agent carries out each step. What are they saying now?"}
        q = {"show": "they are about to show how something is done, step by step, so that it is "
                     "remembered: 'let me show you how to book a table', 'learn how to send the "
                     "weekly report', 'watch how I find cheap flights'",
             "remember": "what was just done should be remembered, to do it again later: "
                         "'remember that as my morning setup', 'save that as sending the report', "
                         "'remember how to do that'",
             "forget": "something remembered before should be forgotten: 'forget how to book a "
                       "table', 'delete that recipe'"}
        if stuck:
            q["go on"] = ("a recipe had stopped at a step that didn't work, and should now go on "
                          "with the next one: 'go on', 'continue', 'now carry on'")
        q["none"] = "anything else: something to do now, or talk not meant for the agent"
        return {"type": "choice", "criteria": q, "instructions":
                "Is the user teaching the agent something to remember, or asking it to do "
                "something now? They teach when they say so: 'let me show you how to', 'learn how "
                "to', 'I'll teach you', 'watch how I', 'remember that as'. What follows those "
                "words is what will be taught, not something to do now: 'learn how to call Anna' is "
                "show. Asking for a thing to be done, however many steps it takes, is none."}


def _same(a: str, b: str) -> bool:
    def bare(s: str) -> str:
        return re.sub(r"\W+", " ", BLANK.sub("_", s).lower()).strip()
    return bare(a) == bare(b)


def mark(text: str, detail: str, blank: str) -> str:
    """`text` with a blank in place of each `detail`, whole words only, outside other blanks."""
    out, at = [], 0
    find = re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, detail.split())) + r"(?!\w)", re.I)
    for m in [*BLANK.finditer(text), None]:
        end = m.start() if m else len(text)
        out.append(find.sub("{" + blank + "}", text[at:end]))
        if m:
            out.append(m[0])
            at = m.end()
    return "".join(out)


def filled(texts: list[str], values: dict[str, str | None]) -> list[str]:
    """Texts with their blanks filled in."""
    return [BLANK.sub(lambda m: values.get(m[1]) or m[0], s) for s in texts]


def unfill(text: str, values: dict[str, str | None]) -> str:
    """A command with the details said this time taken out again: "type Paris" as "type {place}"."""
    for blank, words in values.items():
        if words:
            text = mark(text, words, blank)
    return text


def goal_of(jev, said: str, phrases: Callable[[str], list[str]]) -> str | None:
    """What is being taught, in the user's words: "find flights to Tokyo" of "let me show you how
    to find flights to Tokyo"."""
    a = jev.ask({"what_the_user_said": said}, {"goal": {"type": "choice", "criteria": {
        **dict.fromkeys(phrases(said)), "none": "they didn't say what it is"}, "instructions":
        "The user wants something to be remembered under a name. Which of their words say what it "
        "is, all of it, without the words that ask to learn or remember it: 'let me show you how "
        "to book a table at Nopa' is 'book a table at Nopa', 'remember that as my morning setup' "
        "is 'my morning setup'."}})
    goal, _ = decide.choice(a, "goal")
    return None if goal in (None, "none") else goal


def learn(jev, goal: str, steps: list[str], phrases: Callable[[str], list[str]],
          true_when: list[str] | None = None, details: list[str] | None = None) -> Recipe:
    """A recipe from a goal and its steps as they were said: the details in the goal that come
    back in a step become blanks, there and in the steps (and in `true_when`, what is so once the
    goal is reached). `details`: the words that are details, when the language model picked them
    (goals.py: its jobs share many words with the goal that are none)."""
    taught, blanks = goal, {}
    steps, true_when = list(steps), list(true_when or [])
    while len(blanks) < MOST_DETAILS:
        if details is None:
            detail = _detail(jev, goal, steps, phrases)
        else:
            detail = next((d for d in details if mark(goal, d, "x") != goal
                           and any(mark(s, d, "x") != s for s in steps)), None)
        if detail is None:
            break
        kind = _kind(jev, goal, detail)
        blank, n = kind, 2
        while blank in blanks:
            blank, n = f"{kind} {n}", n + 1
        blanks[blank] = kind
        goal, steps = mark(goal, detail, blank), [mark(s, detail, blank) for s in steps]
        true_when = [mark(s, detail, blank) for s in true_when]
    return Recipe(goal, steps, blanks, taught, true_when=true_when)


def _detail(jev, goal: str, steps: list[str], phrases: Callable[[str], list[str]]) -> str | None:
    """The next detail in what was taught, None when the rest is always the same."""
    rest = [p for part in BLANK.split(goal)[::2] for p in phrases(part)]
    rest = [p for p in dict.fromkeys(rest) if set(re.findall(r"\w+", p.lower())) - SMALL
            and any(mark(s, p, "x") != s for s in steps)]
    if not rest:
        return None
    a = jev.ask({"what_is_taught": BLANK.sub(r"(\1)", goal),
                 "its_steps": [BLANK.sub(r"(\1)", s) for s in steps]},
                {"detail": {"type": "choice", "criteria": {
                    **dict.fromkeys(rest), "none": "no detail left: the rest is what is always "
                                                   "the same about it"}, "instructions":
                    "The user taught this, and will ask for it again with other details. Which "
                    "words of `what_is_taught` are a detail that will be different another "
                    "time: which place, person, day, amount, thing or words? The whole detail "
                    "and nothing else, without 'to', 'for', 'in' or 'the' before it. Not the "
                    "words that say what kind of task it is. Brackets mark the details found "
                    "already."},})
    # with two details left, each is only half as likely: what counts is that there is one
    p = {k: v or 0.0 for k, v in ((a.get("detail") or {}).get("probabilities") or {}).items()}
    detail = max((k for k in p if k in rest), key=p.get, default=None)
    return None if detail is None or 1 - p.get("none", 0.0) < DETAIL or p[detail] <= 0.0 else detail


def _kind(jev, goal: str, detail: str) -> str:
    a = jev.ask({"what_is_taught": BLANK.sub(r"(\1)", goal), "detail": detail},
                {"kind": {"type": "choice", "criteria": KINDS, "instructions":
                          "What kind of detail is `detail` in what the user taught?"}})
    kind, _ = decide.choice(a, "kind")
    return kind if kind in KINDS else "thing"


def fill(jev, r: Recipe, said: str,
         phrases: Callable[[str], list[str]]) -> dict[str, str | None] | None:
    """What the user said for each blank, None for one they didn't say. None instead of it all when
    they want only a step of the recipe ('type I'm running late' is not 'text (person) that
    (words)'), or the thing done in another way."""
    a = jev.ask({"what_the_user_said": said, "recipe": r.title}, {
        "wants": {"type": "choice", "criteria": {
            ALL: f"«{r.title}» from start to finish, in whatever words, perhaps with a detail "
                 "left out",
            **{f"only step {n}": "one simple action, like: " + BLANK.sub(r"(\1)", s)
               for n, s in enumerate(r.steps, 1)},
            "more than it": "all of it, and something more that no step does: 'without the "
                            "formatting', 'and make it bold', 'and send it'",
            "another way": "they say how to do it, and it is another way: 'search the web for ...', "
                           "'google ...', 'open the page of ...'",
            "something else": "another task" + (
                ", or the same one for another folder, app or person than the recipe's: 'my documents' "
                "when its steps open the Desktop" if r.true_when else "")}, "instructions":
            "The user's words may mean the saved recipe `recipe`, whose steps are: "
            + "; ".join(BLANK.sub(r"(\1)", s) for s in r.steps) + ". What do they want done now?"},
        **{f"blank_{n}": {"type": "choice", "criteria": {
            **dict.fromkeys(phrases(said)), NOT_SAID: "the user didn't say it"}, "instructions":
            f"The recipe '{r.title}' has a blank ({b}) for {KINDS[k]}. Which of the user's own words "
            "go in it? Only the detail itself, all of it, as it would stand in the blank."}
           for n, (b, k) in enumerate(r.blanks.items())}})
    if decide.choice(a, "wants")[0] != ALL or decide.prob(a, "wants") < WHOLE:
        return None
    out: dict[str, str | None] = {}
    for n, b in enumerate(r.blanks):
        words, _ = decide.choice(a, f"blank_{n}")
        out[b] = None if words in (None, NOT_SAID) else _without(r.goal, b, words)
    return out


def _without(goal: str, blank: str, words: str) -> str:
    """The words for a blank without the one the goal has before it: "start a {thing}" and "a
    shopping list" is "shopping list"."""
    before = goal.split("{" + blank + "}")[0].lower().split()
    first, _, rest = words.partition(" ")
    return rest if rest and before and first.lower() == before[-1] else words


def answer(jev, run: Running, said: str, phrases: Callable[[str], list[str]]) -> str | None:
    """The detail in the user's answer to a question about a blank; None if it isn't one."""
    kind = run.recipe.blanks[run.ask]
    a = jev.ask({"what_the_agent_asked": f"{ASK[kind]} (for «{run.recipe.title}»)",
                 "what_the_user_said": said}, {"answer": {"type": "choice", "criteria": {
                     **dict.fromkeys(phrases(said)),
                     "no answer": "they said something else instead: another command, never mind, "
                                  "or talk not meant for the agent"}, "instructions":
                     f"The agent asked the user for {KINDS[kind]}. Which of their words are the "
                     "answer? Only the detail itself."}})
    words, _ = decide.choice(a, "answer")
    return None if words in (None, "no answer") else words


def parts(jev, goal: str, commands: list[str]) -> list[str]:
    """Which of the latest commands belong to what is to be remembered: the last ones in a row."""
    if not commands:
        return []
    a = jev.ask({"to_remember": goal, "commands_the_user_gave_oldest_first": commands}, {
        f"part_{n}": {"type": "noul", "instructions":
                      f"The command «{c}» was a step of what the user now wants remembered as "
                      "`to_remember`, not something else they did before it."}
        for n, c in enumerate(commands)})
    out: list[str] = []
    for n in range(len(commands) - 1, -1, -1):
        if decide.noul(a, f"part_{n}") < PART:
            break
        out.insert(0, commands[n])
    return out
