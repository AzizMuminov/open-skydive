"""What Open Skydive knows about kinds of work, websites, apps and skills: folders of short text files
that anyone can read, change and add to.

    memory/goals/compare offers.md        how to go about a kind of work, for the language model, and with "Recipes:"
                                          the folders of recipes it can use besides those of the kind of website
    memory/skills/fill in a form.md       what helps with such a job, wherever it is
    memory/websites/travel.md             a kind of website, and in its folder the sites:
    memory/websites/travel/kayak.md       what is special about one, and how jobs went there before
    memory/apps/                          the same for an app

memory/ comes with the app. What it learns on this Mac goes to my_memory/, into the same folders, and
stays here. None of it is in the engine: a new kind of work, site or skill is a new file, not new code.

A note is found without reading the others:

    the site and the app in front lead straight to their files (Notes.about, Notes.of_app)
    for a goal or a job the decision model picks the note: one question for each folder, all in one
    request, and its answers lead from folder to folder (Notes.questions, Notes.found)

What a note about a skill, a site or an app says goes to the decision model along with each small step
(agent.Brain.in_steps), as something it knows and never as a script: it still picks every step from
what is on the screen.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import decide
import recipes

HOME = os.path.dirname(os.path.abspath(__file__))
SHIPPED = os.path.join(HOME, "memory")
MINE = os.environ.get("SKYDIVE_MEMORY") or os.path.join(HOME, "my_memory")
FITS = 0.5           # this sure that one of the notes in a folder is about it: then the likeliest is
LIKELY = 0.3         # taken, if it is at least this likely (two that both fit share the rest)
MOST_BEFORE = 4      # jobs on a site told with each step
MOST_STEPS = 20      # small steps kept of a job
NONE = "none"
ASKS = {"skills": "Notes in the folder «{folder}». Which one helps to do this on a Mac: «{job}»?",
        "goals": "Notes on how to go about a kind of work. Which one is about work like this: «{job}»? "
                 "none if it is of another kind.",
        "websites": "Kinds of websites. Which kind does this need: «{job}»? none if it is done without a "
                    "website, such as work on the user's own files."}


@dataclass
class Before:
    """How a job went on a site, with blanks for its details."""
    job: str                                         # "Search flights from {place} to {place 2}"
    steps: list[str] = field(default_factory=list)   # "click «One-way» (entry)", "type «{place}»"
    worked: int = 1

    def __str__(self) -> str:
        steps = " ".join(f"{n}. {s}" for n, s in enumerate(self.steps, 1))
        return recipes.BLANK.sub(r"(\1)", f"«{self.job}» went like this here before: {steps}")


@dataclass
class Note:
    """One file."""
    path: str                                        # in its folder: "websites/travel/kayak"
    use: str = ""                                    # when it helps
    site: str = ""                                   # of a website: its address
    app: str = ""                                    # of an app: its name, or the names of several
    trouble: str = ""                                # why it led nowhere the last time
    says: list[str] = field(default_factory=list)
    also: list[str] = field(default_factory=list)    # notes that belong to it, by their names
    recipes: list[str] = field(default_factory=list)  # and folders of recipes (book.py)
    before: list[Before] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]

    def __str__(self) -> str:
        """As it stands in its file."""
        head = [f"# {self.name[:1].upper()}{self.name[1:]}"] + [
            f"{k}: {v}" for k, v in (("Site", self.site), ("App", self.app), ("For", self.use), (
                "Also", ", ".join(self.also)), ("Recipes", ", ".join(self.recipes)), ("Last time it led nowhere", self.trouble)) if v]
        out = ["\n".join(head)] + (["\n".join(f"- {s}" for s in self.says)] if self.says else [])
        out += ["\n".join([f"## {b.job}", f"Worked: {b.worked}",
                           *(f"{n}. {s}" for n, s in enumerate(b.steps, 1))]) for b in self.before]
        return "\n\n".join(out) + "\n"


def parse(path: str, text: str) -> Note:
    """A note from its file's contents. A line it can't make sense of is left out."""
    note, job = Note(path), None
    for line in map(str.strip, text.splitlines()):
        if line.startswith("## "):
            job = Before(line[3:].strip())
            note.before.append(job)
        elif job:
            step = re.match(r"\d+\. +(.+)", line)
            n = re.match(r"Worked: *(\d+)", line)
            if step:
                job.steps.append(step[1])
            elif n:
                job.worked = int(n[1])
        elif line.startswith("- "):
            note.says.append(line[2:].strip())
        elif m := re.match(r"(Site|App|For|Also|Recipes|Last time it led nowhere): *(.+)", line):
            if m[1] in ("Also", "Recipes"):
                setattr(note, m[1].lower(), [x.strip() for x in m[2].split(",") if x.strip()])
            else:
                setattr(note, {"Site": "site", "App": "app", "For": "use"}.get(m[1], "trouble"), m[2])
    note.before = [b for b in note.before if b.steps]
    return note


def _files(root: str) -> dict[str, Note]:
    out = {}
    for folder, _, names in os.walk(root):
        for name in sorted(names):
            if name.endswith(".md") and name != "README.md":
                where = os.path.join(folder, name)
                path = os.path.relpath(where, root)[:-3].replace(os.sep, "/")
                try:
                    with open(where, encoding="utf-8") as f:
                        out[path] = parse(path, f.read())
                except (OSError, UnicodeDecodeError):
                    continue
    return out


class Notes:
    """All the folders: those that came with the app, and the user's own on top."""

    def __init__(self, shipped: str = SHIPPED, mine: str = MINE):
        self.folder, self.mine, self.shipped = mine, _files(mine), _files(shipped)

    def note(self, path: str) -> Note | None:
        """What is known there: what came with the app and what was learned since."""
        a, b = self.shipped.get(path), self.mine.get(path)
        if not a or not b:
            return a or b
        return Note(path, b.use or a.use, b.site or a.site, b.app or a.app, b.trouble, list(
            dict.fromkeys(a.says + b.says)), list(dict.fromkeys(a.also + b.also)),
            list(dict.fromkeys(a.recipes + b.recipes)), b.before + a.before)

    @property
    def paths(self) -> list[str]:
        return sorted({*self.shipped, *self.mine})

    def inside(self, folder: str) -> tuple[list[str], list[str]]:
        """The folders and the notes in a folder, by their names."""
        rest = [p[len(folder) + 1:].split("/") for p in self.paths if p.startswith(folder + "/")]
        return (list(dict.fromkeys(r[0] for r in rest if len(r) > 1)),
                list(dict.fromkeys(r[0] for r in rest if len(r) == 1)))

    # ------------------------------------------------------------ finding a note

    def about(self, address: str) -> Note | None:
        """The note of the site that a page belongs to: the longest address that it begins with."""
        page = bare(address)
        of = [p for p in self.paths if (n := self.note(p)) and n.site and (
            page == bare(n.site) or page.startswith(bare(n.site) + "/"))]
        return self.note(max(of, key=lambda p: len(self.note(p).site))) if of else None

    def of_app(self, app: str) -> list[Note]:
        """The notes about an app: its own first, then one that several apps share."""
        of = [n for p in self.paths if (n := self.note(p)) and app and app.lower() in (
            x.strip().lower() for x in n.app.split(","))]
        return sorted(of, key=lambda n: "," in n.app)

    def questions(self, job: str, key: str, top: str = "skills", deep: bool = True
                  ) -> dict[str, dict]:
        """Which note is about this job: one question for each folder from `top` down, or only the
        first one: which folder."""
        q, folders = {}, [top]
        for folder in folders:
            deeper, notes = self.inside(folder)
            folders += [f"{folder}/{d}" for d in deeper] if deep else []
            of = {**{d: "a folder: " + ", ".join(sum(self.inside(f"{folder}/{d}"), []))[:300]
                     for d in deeper},
                  **{n: self.note(f"{folder}/{n}").use or None for n in notes}}
            if of:
                q[f"{key}: {folder}"] = {"type": "choice", "criteria": {
                    **of, NONE: "none of them is about it"},
                    "instructions": ASKS[top].format(folder=folder, job=job)}
        return q

    def found(self, a: dict, key: str, top: str = "skills") -> str:
        """Where the answers lead, folder by folder: "skills/fill in a form", or "" if nowhere."""
        folder = top
        while f"{key}: {folder}" in a:
            of = {k: p or 0.0 for k, p in a[f"{key}: {folder}"].get("probabilities", {}).items()}
            name = max(of, key=of.get, default=NONE)
            if name == NONE or of[name] < LIKELY or 1 - of.get(NONE, 0.0) < FITS:
                break
            folder = f"{folder}/{name}"
        return folder if folder != top else ""

    def says(self, path: str) -> list[str]:
        """What a note says, and those that belong to it."""
        note, by = self.note(path), {p.rsplit("/", 1)[-1].lower(): p for p in self.paths}
        others = [self.note(by[x.lower()]) for x in (note.also if note else ()) if x.lower() in by]
        return [s for n in ([note] if note else []) + others for s in n.says]

    def sites(self, folder: str) -> list[str]:
        """What is known of the sites in a folder, for the language model: it says where to look."""
        out = []
        for p in self.paths:
            n = self.note(p) if p.startswith(folder + "/") else None
            if n and n.site:
                out.append(n.site + (f" ({n.use})" if n.use else "") + (
                    f": last time it led nowhere: {n.trouble}" if n.trouble else
                    ": it worked before" if n.before else ""))
        return out

    # ------------------------------------------------------------ learning

    def own(self, folder: str, name: str, site: str = "", app: str = "") -> Note:
        """The user's own note about a site or an app: a new one, if there is none yet."""
        old = self.about(site) if site else next(
            (n for n in self.of_app(app) if n.app.lower() == app.lower()), None)
        path = old.path if old else f"{folder}/{re.sub(r'[^\w .-]+', ' ', name.lower()).strip()}"
        return self.mine.setdefault(path, Note(path, site=(old.site if old else bare(site)), app=app))

    def learn(self, jev, note: Note, job: str, steps: list[str],
              phrases: Callable[[str], list[str]]) -> Before:
        """Keep how a job went on a site, with blanks for the words that will differ another time. Of
        two ways that a job went, the shorter one stays."""
        steps = steps[:MOST_STEPS]
        r = recipes.learn(jev, job, steps, phrases, details=_details(job, steps, phrases))
        now = Before(r.goal, [re.sub(r"«[^«»]*(\{[^{}]+\})[^«»]*»", r"«\1»", s) for s in r.steps])
        old = next((b for b in note.before if _kind(b.job) == _kind(now.job)), None)
        if old:
            old.worked += 1
            old.steps = min(old.steps, now.steps, key=len)
        else:
            note.before.append(now)
        self.save(note)
        return old or now

    def save(self, note: Note) -> None:
        where = os.path.join(self.folder, *note.path.split("/")) + ".md"
        os.makedirs(os.path.dirname(where), exist_ok=True)
        part = f"{where}.{os.getpid()}.{time.time_ns()}"
        with open(part, "w", encoding="utf-8") as f:
            f.write(str(note))
        os.replace(part, where)


def bare(address: str) -> str:
    """An address without what may differ: "https://www.kayak.com/flights?x=1" is kayak.com/flights."""
    return re.sub(r"^(?:\w+://)?(?:www\.)?", "", address.strip().lower()).split("?")[0].split("#")[0].rstrip("/")


def called(name: str, site: str) -> str:
    """What a site's note is called: a part of a goal can have the site's name ("Walmart"), or that of
    something there ("Gardiner 2025"). Then it is the address."""
    host = bare(site).split("/")[0]
    name_, main = re.sub(r"\W", "", name.lower()), host.split(".")[-2:][0]
    return name if name_ and (name_ in re.sub(r"\W", "", host)
                              or main in name_ and len(name_) < len(main) + 9) else host


def _details(job: str, steps: list[str], phrases: Callable[[str], list[str]]) -> list[str]:
    """The words of a job that will be others another time: those that were typed, and the dates and
    numbers that were chosen. The longest first."""
    typed = {t for s in steps for t in re.findall(r"^type «([^»]+)»", s)}
    of = [p for p in phrases(job) if p in typed or re.search(r"\d", p) and any(p in s for s in steps)]
    return sorted((p for p in of if not any(p != q and p in q for q in of)), key=len, reverse=True)


def _kind(job: str) -> set[str]:
    """The words of a job without its details."""
    return set(re.findall(r"\w+", recipes.BLANK.sub(" ", job).lower()))
