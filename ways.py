"""Why nothing goes in circles here: the ways that were taken from each state.

Whatever works its way through something (a recipe, the small steps of a job, the jobs of a goal) is in a
state, and each thing it could do is a way on from there. The same way from the same state comes to the
same end. So a way is taken once from a state, and it isn't offered there again. As soon as something
comes that was never there before, all ways are open again, as things may go differently now.

Between two new states each way is taken at most once, so there is always an end, however many ways there
are, and without a limit on how often something may be done. When no way is left, this is as far as it
goes: something else has to be tried, or someone else has to help.

What makes up a state is for each of them to say: what matters for its choice, and not what changes by
itself, such as an advert.
"""

from __future__ import annotations

from collections.abc import Hashable, Iterable


class Ways:
    def __init__(self):
        self.states: set[Hashable] = set()
        self.taken: set[tuple] = set()

    def at(self, state: Hashable) -> bool:
        """It is in this state now. Returns whether it never was before."""
        new = state not in self.states
        if new:
            self.states.add(state)
            self.taken.clear()
        return new

    def take(self, state: Hashable, way: Hashable) -> None:
        self.taken.add((state, way))

    def open(self, state: Hashable, way: Hashable) -> bool:
        return (state, way) not in self.taken

    def of(self, state: Hashable) -> set:
        """Those that were taken from there."""
        return {way for s, way in self.taken if s == state}


class Sights:
    """Looking through a page. What counts is what has been seen of it so far: a view that shows nothing new leads
    nowhere, however different it looks from the one before. Something new that came by going down says that there may
    be more further down, and nothing of what is above."""

    def __init__(self):
        self.seen: dict[Hashable, set] = {}
        self.ended: set[tuple] = set()

    def look(self, page: Hashable, things: Iterable, way: Hashable = None) -> bool:
        """Another view of a page, after going that way or without. Returns whether something new is in it."""
        seen = self.seen.setdefault(page, set())
        new = set(things) - seen
        seen |= new
        if new:
            self.ended = {(p, w) for p, w in self.ended if p != page or way is not None and w != way}
        return bool(new)

    def take(self, page: Hashable, way: Hashable) -> None:
        self.ended.add((page, way))

    def of(self, page: Hashable) -> set:
        """The ways that bring nothing new there."""
        return {way for p, way in self.ended if p == page}


class Steps(Ways):
    """The small steps of a job: each goes by the screen, but scrolling by what has been seen of the page."""

    def __init__(self):
        super().__init__()
        self.sights = Sights()
        self.away: list[tuple] = []     # the ways by which it has left a page, as long as nothing was done elsewhere,
        self.astray: set[tuple] = set()  # and those that only led it back to where it was

    def went(self, page: Hashable, way: Hashable, to: Hashable) -> None:
        """A step has been made. If it led to another page, that page has to be of use: a way after which nothing is
        done there, and from which it only comes back, isn't offered on the first one again, however different that
        looks by then."""
        if page != to:
            back = [w for p, w in self.away if p == to]
            self.astray |= {(to, w) for w in back}
            self.away = [] if back else [*self.away, (page, way)]
        else:
            self.away = []  # something is done here

    def lost(self, page: Hashable) -> set:
        return {way for p, way in self.astray if p == page}
