"""Compare a change with a later version of its cell.

The rule: a change is present while every statement it added stands in the
cell as written and what it removed stays gone. It is gone when the code shows
so: the earlier code is back, the statement or its names are gone, or the code
in its place holds nothing the change inserted or turns it around. Anything
else is an edit, and the reading says what stood there and what stands there
now, for a reader to judge.

Statements compare by their normal form, so an edit that cannot change what
code does is no edit. A prose cell compares by sentence. A change that only
moved statements or changed comments compares by that order or text.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from typing import Literal, NamedTuple

from ...notebook.held import Held
from ...notebook.mutations import Mutation, shared
from ...notebook.statements import CodeFacts, TopStatement
from ..cells import CodeTable

# An edited sentence keeps at least half of the words it and its earlier
# wording hold together. One that keeps fewer makes another point.
SENTENCE_MATCH = 0.5
_OPPOSITES: Mapping[str, frozenset[str]] = {
    "Eq": frozenset({"NotEq"}),
    "NotEq": frozenset({"Eq"}),
    "Lt": frozenset({"Gt", "GtE"}),
    "LtE": frozenset({"Gt", "GtE"}),
    "Gt": frozenset({"Lt", "LtE"}),
    "GtE": frozenset({"Lt", "LtE"}),
    "In": frozenset({"NotIn"}),
    "NotIn": frozenset({"In"}),
    "Is": frozenset({"IsNot"}),
    "IsNot": frozenset({"Is"}),
}


@dataclass(frozen=True, slots=True)
class Reading:
    """What one version of the cell shows of a change.

    `state` is `unreadable` when one version parses and the other does
    not. `lost` maps each added statement the cell no longer holds to the
    code that stands in its place, or to None when the statement is gone.
    `back` holds the removed statements the cell holds again. `replaced`
    says that other code took the place of what is gone. `reason` says what
    was edited, or why the version is unreadable.
    """

    state: Literal["present", "edited", "gone", "unreadable"]
    lost: Mapping[str, str | None] = field(default_factory=dict[str, "str | None"])
    back: frozenset[str] = frozenset()
    replaced: bool = False
    reason: str | None = None


class _Brought(NamedTuple):
    """An added statement, the removed one it replaced, and what it holds that the other did not."""

    was: Held
    replaced: str | None
    words: frozenset[str]
    operations: frozenset[tuple[str, str, str]]
    parts: frozenset[str]
    negated: frozenset[str]


class Judge:
    """One change, compared with later versions of its cell.

    `added` and `removed` count the statements the change added and
    removed, and `texts` holds each statement's code. `imports` are the
    names the notebook imports, which most edits keep reading whatever they
    drop.
    """

    __slots__ = (
        "_after",
        "_before",
        "_brought",
        "_codes",
        "_imports",
        "_texts",
        "added",
        "removed",
        "texts",
    )

    def __init__(
        self,
        codes: CodeTable,
        before: str | None,
        after: str | None,
        *,
        imports: frozenset[str],
    ) -> None:
        self._codes = codes
        self._texts = (before, after)
        self._before = codes.facts(before)
        self._after = codes.facts(after)
        self._imports = imports | self._after.imports
        old, new = self._before.statements, self._after.statements
        self.added = Counter(new.counts) - Counter(old.counts)
        self.removed = Counter(old.counts) - Counter(new.counts)
        self.texts = {**old.texts, **new.texts}
        self._brought: dict[str, _Brought | None] = {}

    def read(self, code: str | None) -> Reading:
        """Say what `code`, a later version of the cell or None for a deleted one, shows of the change."""

        before, after = self._texts
        now = self._codes.facts(code)
        if code == after:
            return Reading("present")
        if code is None:
            return Reading("gone", dict.fromkeys(self.added))
        if now.parses != self._after.parses:
            if code == before and now.parses:
                return self._restored()
            return Reading(
                "unreadable",
                reason="The cell's code does not parse now, so Lens cannot compare it."
                if self._after.parses
                else "The cell did not parse after the change, so Lens cannot compare it.",
            )
        if not self.added and not self.removed:
            return self._arrangement(now)
        if now.sequence == self._before.sequence:
            return self._restored()
        if not now.parses:
            return self._reworded(now, *self._sequences(now), least=0)
        if (sentences := self._sentences(now)) is not None:
            return sentences
        return self._statements(code, now)

    def _restored(self) -> Reading:
        return Reading("gone", dict.fromkeys(self.added), frozenset(self.removed))

    def _statements(self, code: str | None, now: CodeFacts) -> Reading:
        counts, expected = now.statements.counts, self._after.statements.counts
        back = frozenset(
            key for key in self.removed if counts.get(key, 0) > expected.get(key, 0)
        )
        missing = [
            key for key in self.added if counts.get(key, 0) < expected.get(key, 0)
        ]
        if not missing:
            if not self.added:
                return Reading("gone" if back else "present", back=back)
            reason = (
                f"The cell holds `{self.texts[min(back)]}` again, which the change removed."
                if back
                else self._moved(now)
            )
            return Reading("edited" if reason else "present", back=back, reason=reason)
        new = {
            key: held
            for key, held in self._codes.held(code).items()
            if key not in back and counts[key] > expected.get(key, 0)
        }
        lost: dict[str, str | None] = dict.fromkeys(missing)
        replaced = False
        for key in missing:
            brought = self._brings(key)
            if brought is None or brought.replaced in back:
                continue
            standing = _counterpart(brought.was, new)
            if standing is None:
                continue
            if self._gone(brought, new, standing):
                replaced = True
            else:
                lost[key] = now.statements.texts[standing]
        edits = [(self.texts[key], text) for key, text in lost.items() if text]
        if len(edits) < len(lost):
            return Reading("gone", lost, back, replaced or bool(edits))
        return Reading("edited", lost, back, reason=_edited(edits))

    def _sequences(self, now: CodeFacts) -> tuple[Sequence[str], ...]:
        return self._before.sequence, self._after.sequence, now.sequence

    def _sentences(self, now: CodeFacts) -> Reading | None:
        """Compare a prose cell by sentence, or return None when no sentence changed."""

        before, after = self._before.prose, self._after.prose
        if before is None and not self._before.sequence:
            before = ()
        if before is None or after is None or now.prose is None or before == after:
            return None
        if Counter(before) == Counter(after):
            return self._ordered(before, after, now.prose)
        return self._reworded(now, before, after, now.prose, least=SENTENCE_MATCH)

    def _reworded(
        self,
        facts: CodeFacts,
        before: Sequence[str],
        after: Sequence[str],
        now: Sequence[str],
        *,
        least: float,
    ) -> Reading:
        """Compare passages of text: the sentences, lines, or comments a change wrote.

        A passage is edited when one the cell gained shares at least
        `least` of the words either holds.
        """

        old, new, have = Counter(before), Counter(after), Counter(now)
        added, removed = new - old, old - new
        missing = [each for each in added if have[each] < new[each]]
        back = [each for each in removed if have[each] > new[each]]
        came_back = frozenset(self.removed) if back else frozenset[str]()
        if not missing:
            if back and added:
                reason = f'The cell says "{_short(back[0])}" again, which the change removed.'
                return Reading("edited", back=came_back, reason=reason)
            return Reading("gone" if back else "present", back=came_back)
        fresh = [each for each in have if have[each] > new[each] and each not in back]
        edits: list[tuple[str, str]] = []
        for each in missing:
            best = max(fresh, key=lambda other: _alike(each, other), default=None)
            if best is not None and not back and _alike(each, best) >= least:
                edits.append((each, best))
        if len(edits) < len(missing):
            replaced = bool(fresh) and not back
            return Reading("gone", dict.fromkeys(self.added), came_back, replaced)
        standing = next(iter(facts.statements.texts.values()), None)
        lost = dict.fromkeys(self.added, standing)
        return Reading("edited", lost, reason=_edited(edits, mark='"'))

    def _arrangement(self, now: CodeFacts) -> Reading:
        """Compare a change that kept every statement by their order, or by its comments."""

        before, after, current = self._sequences(now)
        if before != after:
            return self._ordered(before, after, current)
        # What is left is formatting, which no later edit can undo.
        texts = self._before.comments, self._after.comments, now.comments
        return self._reworded(now, *texts, least=0)

    def _ordered(
        self, before: Sequence[str], after: Sequence[str], now: Sequence[str]
    ) -> Reading:
        """Compare the order of what the cell held after the change and still holds."""

        kept = set(after) & set(now)
        was, order, current = (
            [each for each in sequence if each in kept]
            for sequence in (before, after, now)
        )
        if order != was and current in (was, order):
            return Reading("present" if current == order else "gone")
        reason = "The change only moved code, and the cell holds neither that order nor the one before."
        return Reading("edited", reason=reason)

    def _moved(self, now: CodeFacts) -> str | None:
        """Say which added statement now runs on the other side of one it shares a name with."""

        if now.sequence == self._after.sequence:
            return None
        after = _places(self._after.top)
        current = _places(now.top)
        both = [key for key in after if key in current]
        if both == sorted(both, key=current.__getitem__):
            return None
        rows = {each.key: each for each in self._after.top}
        for key in both:
            if key not in self.added:
                continue
            for other in both:
                if (after[key] < after[other]) != (current[key] < current[other]) and (
                    self._writes(rows[key])
                    & _touches(self._writes(rows[other]), rows[other])
                    or self._writes(rows[other]) & rows[key].reads
                ):
                    return (
                        f"`{self.texts[key]}` now runs on the other side of "
                        f"`{self.texts[other]}`, which shares a name with it."
                    )
        return None

    def _writes(self, statement: TopStatement) -> AbstractSet[str]:
        mutated = self._after.mutates.get(statement.key, frozenset[Mutation]())
        return statement.binds | shared(mutated, self._imports)

    def _brings(self, key: str) -> _Brought | None:
        """Return what an added statement brought, or None for a line that does not parse.

        A name the notebook imports, and what follows it in a chain, is a
        library's vocabulary, which most edits keep.
        """

        if key not in self._brought:
            was = self._codes.held(self._texts[1]).get(key)
            self._brought[key] = None if was is None else self._compared(was)
        return self._brought[key]

    def _compared(self, was: Held) -> _Brought:
        old = {
            key: held
            for key, held in self._codes.held(self._texts[0]).items()
            if key in self.removed
        }
        replaced = _counterpart(was, old)
        words = {
            word for word, starts in was.words.items() if not starts <= self._imports
        }
        if replaced is None:
            return _Brought(
                was, None, frozenset(words), was.operations, was.parts, was.negated
            )
        had = old[replaced]
        return _Brought(
            was,
            replaced,
            frozenset(words - had.words.keys()),
            was.operations - had.operations,
            was.parts - had.parts,
            was.negated - had.negated,
        )

    @staticmethod
    def _gone(brought: _Brought, new: Mapping[str, Held], standing: str) -> bool:
        """Say whether the statement in place of an added one shows that the change is gone.

        `new` holds the statements the cell gained, which may carry a part
        of the change that `standing` lost.
        """

        was, now = brought.was, new[standing]
        if brought.parts & (now.widened - was.widened):
            return True
        # Two turns, as from `a > 5` to `not a <= 5`, can say the same.
        turned = bool(
            brought.parts & (now.negated - was.negated)
            or (brought.negated - now.negated) & now.parts
        )
        opposed = any(
            sides == other_sides and _oppose(operator, other)
            for *sides, operator in brought.operations - now.operations
            for *other_sides, other in now.operations
        )
        if turned or opposed:
            return not (opposed and was.negated != now.negated)
        return bool(brought.words or brought.operations) and not any(
            brought.words & each.words.keys() or brought.operations & each.operations
            for each in new.values()
        )

    def takes(
        self, key: str, old: str | None, new: str | None, now: str | None
    ) -> bool:
        """Say whether a change of another cell from `old` to `new` took in a lost statement.

        It did when `new` holds every word the statement brought, which
        `old` did not all hold, or makes a call the statement made and the
        change's own cell, `now`, stopped making.
        """

        brought = self._brings(key)
        if brought is None:
            return False
        was, became, still = (
            self._codes.held(code).values() for code in (old, new, now)
        )
        words = brought.words
        if words and words <= _words(became) and not words <= _words(was):
            return True
        return bool(
            (brought.was.calls - _calls(still)) & (_calls(became) - _calls(was))
        )


def _words(statements: Iterable[Held]) -> frozenset[str]:
    return frozenset[str]().union(*(each.words for each in statements))


def _calls(statements: Iterable[Held]) -> frozenset[str]:
    return frozenset[str]().union(*(each.calls for each in statements))


def _oppose(operator: str, other: str) -> bool:
    """Say whether `other` turns `operator` around: an inverse test, or other arithmetic."""

    if operator in _OPPOSITES or other in _OPPOSITES:
        return other in _OPPOSITES.get(operator, ())
    return operator != other


def _counterpart(was: Held, others: Mapping[str, Held]) -> str | None:
    """Return the key of the statement that stands where `was` stood, if one does.

    That is a statement that binds one of the same names, or assigns the same
    value under another name. For a statement that binds nothing it is one of
    the same type.
    """

    if was.binds:
        alike = [key for key, other in others.items() if other.binds & was.binds] or [
            key
            for key, other in others.items()
            if was.value is not None and other.value == was.value
        ]
    else:
        alike = [
            key
            for key, other in others.items()
            if other.kind == was.kind and not other.binds
        ]
    return max(
        alike,
        key=lambda key: len(others[key].words.keys() & was.words.keys()),
        default=None,
    )


def _places(statements: Iterable[TopStatement]) -> dict[str, int]:
    """Return where each statement stands, without those the cell holds twice."""

    order = [each.key for each in statements]
    counts = Counter(order)
    return {key: at for at, key in enumerate(order) if counts[key] == 1}


def _touches(writes: AbstractSet[str], statement: TopStatement) -> AbstractSet[str]:
    return writes | statement.reads


def _alike(one: str, other: str) -> float:
    """Return the share of their words two passages have in common."""

    left, right = set(one.lower().split()), set(other.lower().split())
    return len(left & right) / len(left | right)


def _edited(edits: Sequence[tuple[str, str]], mark: str = "`") -> str:
    was, now = edits[0]
    more = f" {len(edits) - 1} more changed too." if len(edits) > 1 else ""
    if was == now:
        return f"{mark}{_short(was)}{mark} now stands in another block.{more}"
    return f"{mark}{_short(was)}{mark} now reads {mark}{_short(now)}{mark}.{more}"


def _short(text: str) -> str:
    return text if len(text) <= 300 else text[:297] + "..."
