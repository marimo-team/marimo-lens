"""What a Lens holds open: marks on outputs, the requests they carry, and who made them."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import (
    Literal,
    NotRequired,
    Protocol,
    Self,
    SupportsIndex,
    TypeAlias,
    TypeVar,
    get_args,
    overload,
)

from pydantic import ValidationError
from typing_extensions import TypedDict

from .bounds import CELL_ID_ADAPTER
from .types import Target, TargetDescription

MAX_AUTHOR_NAME = 64

MarkColor: TypeAlias = Literal["blue", "purple", "crimson", "cyan", "grass"]
"""A named mark color. Lens draws each from the Radix scale marimo loads."""

MARK_COLORS: tuple[MarkColor, ...] = get_args(MarkColor)

AGENT_COLORS: tuple[MarkColor, ...] = ("purple", "crimson", "cyan", "grass")
"""The colors agents choose from. Blue is the color of people."""
_REPR_NOTE = 60
_REPR_ROWS = 16


class NotebookCell(Protocol):
    """A notebook cell named by its ID, such as marimo's code-mode `NotebookCell`."""

    @property
    def id(self) -> str: ...


Cell: TypeAlias = str | NotebookCell
"""A cell ID, or an object whose `id` is one, such as `ctx.cells["Hbol"]`."""


@dataclass(frozen=True, slots=True, init=False)
class Author:
    """Who makes a mark or comment, and the color their marks take.

    Examples:
        ```python
        marimo_lens.Author("Claude")
        marimo_lens.Author("Claude", color="cyan")
        marimo_lens.Author("Ana", kind="person")
        ```

    Args:
        name: The name the dock shows beside the author's marks and comments, 1
            to 64 characters. Runs of whitespace read as one space.
        color: The author's mark color: `"purple"`, `"crimson"`, `"cyan"`, or
            `"grass"` for an agent. Give each agent its own color, so the
            analyst can tell agents apart. None picks one from the agent's
            name, the same one every time. A person's marks are always
            `"blue"`, the selection blue.
        kind: `"agent"` for a program, `"person"` for someone at the notebook,
            such as the analyst. `lens.mark()` and `lens.comment()` write as
            an agent.

    Raises:
        TypeError: The name or color is not a string.
        ValueError: The name is blank, too long, or not valid text.
        ValueError: The color is not one this kind of author takes.
        ValueError: The kind is unknown.
    """

    name: str
    color: MarkColor
    kind: Literal["person", "agent"]

    def __init__(
        self,
        name: str,
        color: MarkColor | None = None,
        kind: Literal["person", "agent"] = "agent",
    ) -> None:
        if not isinstance(name, str):
            raise TypeError("name must be a string.")
        text = " ".join(name.split())
        try:
            length = len(text.encode("utf-16-le")) // 2
        except UnicodeEncodeError:
            raise ValueError(f"name must be valid text. Got {name!r}.") from None
        if not text.strip("\ufeff") or length > MAX_AUTHOR_NAME:
            raise ValueError(
                f"name must hold 1 to {MAX_AUTHOR_NAME} characters. Got {name!r}."
            )
        if kind not in ("person", "agent"):
            raise ValueError(f"kind must be 'person' or 'agent', not {kind!r}.")
        choices = ("blue",) if kind == "person" else AGENT_COLORS
        if color is None:
            color = choices[0] if kind == "person" else default_color(text)
        if not isinstance(color, str):
            raise TypeError("color must be a mark color name or None.")
        if color not in choices:
            whose = "A person's" if kind == "person" else "An agent's"
            raise ValueError(
                f"{whose} color is one of {', '.join(map(repr, choices))}. "
                f"Got {color!r}."
            )
        object.__setattr__(self, "name", text)
        object.__setattr__(self, "color", color)
        object.__setattr__(self, "kind", kind)


def default_color(name: str) -> MarkColor:
    """Return the mark color an agent named `name` takes when it names none.

    It depends only on the name, case aside, so an agent keeps its color
    across kernels and machines.
    """

    digest = hashlib.sha256(name.casefold().encode("utf-8")).digest()
    return AGENT_COLORS[int.from_bytes(digest[:4], "big") % len(AGENT_COLORS)]


ANALYST = Author("Analyst", kind="person")
"""The person who selects in the browser."""


@dataclass(frozen=True, slots=True)
class Comment:
    """One comment on a mark.

    Examples:
        ```python
        [comment.text for comment in lens.marks["S1"].comments]
        ```

    Attributes:
        id (str): The comment ID.
        author (Author): Who wrote it.
        text (str): The comment.
        created_at (str): When it was written, in ISO 8601 with a UTC offset.
    """

    id: str
    author: Author
    text: str
    created_at: str


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class Mark:
    """A point or region someone marked on an output, with its note and comments.

    `lens.marks` returns every mark. Each mark the analyst makes is a
    selection, and the open `Request` it carries holds it as `request.mark`.
    The marks an agent makes with `lens.mark()` point at evidence and ask
    nothing.

    Examples:
        ```python
        mark = lens.marks["S3"]
        print(mark.note, mark.cells, mark.at, mark.unavailable)
        ```

    Attributes:
        id (str): The mark ID.
        label (str): Its label, such as `"S3"`. Analyst and agent marks share
            one sequence.
        author (Author): Who made it. The analyst's marks have a `person`
            author.
        note (str): The note the author left on it.
        comments (tuple[Comment, ...]): Comments added after, oldest first.
        cells (tuple[str, ...]): The IDs of the cells that produced the marked
            output.
        text (str | None): The text of the output element it marks, as
            `lens.mark(text=...)` takes it, or None when it marks the output or
            a place on it.
        target (Target): The marked output, DOM element, or code.
        lines (tuple[int, int] | None): Where a code mark's lines are in the
            cell's code now, first and last, 1-based. The whole cell for a mark
            on all of its code. None for a mark on an output, and for a code
            mark whose lines are gone, which `unavailable` then says.
        at (tuple[float, ...]): Where it points, as `lens.mark(at=...)` takes
            it, in fractions of the target.
        output (str | None): The authored ID of the cells' logical output the
            mark sits on, shared across renderings.
        part (str | None): The authored ID of the part the mark sits on within
            that output, shared across renderings.
        dom_hint (Mapping | None): The element under the mark.
        description (TargetDescription): The target's label and detail when the
            mark was made.
        image (bytes | None): The annotated PNG of the mark, or None until the
            browser captures it. marimo displays it as the image.
        unavailable (str | None): Why the browser could not show or capture the
            mark, such as text its output does not show.
        acknowledged_at (str | None): When the analyst marked an agent's mark
            read, in ISO 8601 with a UTC offset. The mark then leaves the
            output and stays in `lens.marks` until its agent removes it.
        created_at (str): When the mark was made, in ISO 8601 with a UTC offset.
    """

    id: str
    label: str
    author: Author
    note: str
    comments: tuple[Comment, ...]
    cells: tuple[str, ...]
    text: str | None
    target: Target = field(hash=False)
    lines: tuple[int, int] | None
    at: tuple[float, float] | tuple[float, float, float, float]
    output: str | None
    part: str | None
    dom_hint: Mapping[str, object] | None = field(hash=False)
    description: TargetDescription = field(hash=False)
    image: bytes | None = field(compare=False)
    unavailable: str | None
    acknowledged_at: str | None
    created_at: str

    @property
    def pending(self) -> bool:
        """Whether no browser view has placed the mark yet.

        A browser places a new mark after the kernel call that made it ends,
        so read `lens.marks` in a later call to see where it landed.
        """

        return self.image is None and self.unavailable is None

    def __repr__(self) -> str:
        parts = [repr(self.label), f"author={self.author.name!r}"]
        if self.note:
            parts.append(f"note={_short(self.note)!r}")
        parts.append(f"cells={self.cells!r}")
        if self.text is not None:
            parts.append(f"text={self.text!r}")
        if self.lines is not None:
            parts.append(f"lines={self.lines!r}")
        if self.output is not None:
            parts.append(f"output={self.output!r}")
        if self.part is not None:
            parts.append(f"part={self.part!r}")
        if self.dom_hint:
            parts.append(f"dom_hint={_element(self.dom_hint)!r}")
        if self.comments:
            parts.append(f"comments={len(self.comments)}")
        if self.acknowledged_at is not None:
            parts.append("acknowledged")
        # A mark is pending until a browser view places it and captures its
        # image, which a later read finds.
        if self.unavailable is not None:
            parts.append(f"unavailable={self.unavailable!r}")
        elif self.image is not None:
            parts.append(f"image={len(self.image):,} bytes")
        else:
            parts.append("pending")
        return f"Mark({', '.join(parts)})"


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class Request:
    """One open request: a selection the analyst made, or a chat request.

    `lens.requests` and `lens.current` return requests, and
    `lens.open_request()` returns the chat request it opens. A request is a
    snapshot of the moment Lens read it. `reveal()` and `resolve()` refuse a
    selection request whose selection the analyst changed since, with
    `revision_conflict`. A change to another selection, or a comment, leaves
    the request valid.

    Examples:
        ```python
        request = lens.requests["S1"]
        print(request.note, request.cells)
        ```

    Attributes:
        id (str): The request ID, which the record keeps.
        channel (str): `"selection"` for a selection the analyst made in the
            browser, `"chat"` for a chat request an agent opened.
        label (str | None): The selection's label, such as `"S1"`, or None for
            a chat request.
        note (str): The analyst's note, or the chat message as the agent quoted
            it.
        author (Author | None): Who asked: the analyst, unless a chat request
            names someone else.
        cells (tuple[str, ...]): The IDs of the cells the request is about: a
            selection's producing cells, or the cells the agent named. Each
            indexes `ctx.cells`.
        etags (Mapping[str, str]): The host `etag` each of `cells` had when the
            request opened, which names its exact code, name, and config. A
            cell whose etag differs on marimo's notebook stream changed after
            the analyst asked. Empty where Lens could not follow the notebook.
        opened_at (str): When the request opened, in ISO 8601 with a UTC offset.
        opening (str): The ID of this opening of the request. Reopening a
            request gives it a new one. The message Lens sends an agent names
            the request by it, so a reply to an earlier opening finds none.
        mark (Mark | None): The selection's mark, with its target, anchor,
            image, and comments, or None for a chat request.
    """

    id: str
    channel: Literal["selection", "chat"]
    label: str | None
    note: str
    author: Author | None
    cells: tuple[str, ...]
    etags: Mapping[str, str] = field(hash=False)
    opened_at: str
    opening: str
    mark: Mark | None = None

    def __repr__(self) -> str:
        parts = [repr(self.label or self.id), self.channel]
        if self.note:
            parts.append(f"note={_short(self.note)!r}")
        if self.channel == "chat" and self.author is not None:
            parts.append(f"author={self.author.name!r}")
        parts.append(f"cells={self.cells!r}")
        if self.mark is not None:
            if self.mark.comments:
                parts.append(f"comments={len(self.mark.comments)}")
            image = self.mark.image
            parts.append(
                "image=none" if image is None else f"image={len(image):,} bytes"
            )
        return f"Request({', '.join(parts)})"


class RevealStep(TypedDict):
    """A request, mark, or cell, and the explanation shown while visiting it."""

    target: Request | Mark | Cell
    label: NotRequired[str]
    message: NotRequired[str]


class Requests(tuple[Request, ...]):
    """The open requests, in the order they opened.

    Index by position, or by a `Request`, its label, or its ID, as in
    `lens.requests["S1"]`. A `Request` read earlier finds the request as it
    is now. An opening finds the request while that opening lasts. A missing
    key raises `KeyError`.
    Iteration yields the requests, and `keys()`, `values()`, and
    `items()` key them by ID, as marimo's `ctx.cells` does.
    """

    _current: str | None

    def __new__(
        cls, requests: Iterable[Request] = (), *, current: str | None = None
    ) -> Self:
        self = super().__new__(cls, requests)
        self._current = current
        return self

    @overload
    def __getitem__(self, key: SupportsIndex | str | Request) -> Request: ...

    @overload
    def __getitem__(self, key: slice) -> tuple[Request, ...]: ...

    def __getitem__(
        self, key: SupportsIndex | str | Request | slice
    ) -> Request | tuple[Request, ...]:
        if isinstance(key, (str, Request)):
            return _require(self, key, "request")
        return super().__getitem__(key)

    def get(self, key: str | Request) -> Request | None:
        """Return the request a key names, as indexing does, or None.

        Args:
            key: A request, its label, its ID, or its opening.

        Raises:
            KeyError: The key is one request's ID and another's label.
        """

        return _find(self, key, "request")

    def keys(self) -> tuple[str, ...]:
        """The request IDs, in order."""

        return tuple(request.id for request in self)

    def values(self) -> tuple[Request, ...]:
        """The requests, in order."""

        return tuple(self)

    def items(self) -> tuple[tuple[str, Request], ...]:
        """`(id, request)` pairs, in order."""

        return tuple((request.id, request) for request in self)

    def __contains__(self, key: object) -> bool:
        return isinstance(key, (str, Request)) and self.get(key) is not None

    @property
    def current(self) -> Request | None:
        """The request the analyst means by "this", or None.

        It is the newest chat request when it opened after the current
        selection, else the current selection.
        """

        return None if self._current is None else self.get(self._current)

    def __repr__(self) -> str:
        return _rows(self, current=self._current)


class Marks(tuple[Mark, ...]):
    """Every mark on the notebook's outputs, the analyst's and agents', in order.

    Index by position, or by a `Mark`, its label, or its ID, as in
    `lens.marks["S3"]`. A missing key raises `KeyError`.
    Iteration yields the marks, and `keys()`, `values()`, and `items()`
    key them by ID, as marimo's `ctx.cells` does.
    """

    @overload
    def __getitem__(self, key: SupportsIndex | str | Mark) -> Mark: ...

    @overload
    def __getitem__(self, key: slice) -> tuple[Mark, ...]: ...

    def __getitem__(
        self, key: SupportsIndex | str | Mark | slice
    ) -> Mark | tuple[Mark, ...]:
        if isinstance(key, (str, Mark)):
            return _require(self, key, "mark")
        return super().__getitem__(key)

    def get(self, key: str | Mark) -> Mark | None:
        """Return the mark a key names, as indexing does, or None.

        Args:
            key: A mark, its label, or its ID.

        Raises:
            KeyError: The key is one mark's ID and another's label.
        """

        return _find(self, key, "mark")

    def keys(self) -> tuple[str, ...]:
        """The mark IDs, in order."""

        return tuple(mark.id for mark in self)

    def values(self) -> tuple[Mark, ...]:
        """The marks, in order."""

        return tuple(self)

    def items(self) -> tuple[tuple[str, Mark], ...]:
        """`(id, mark)` pairs, in order."""

        return tuple((mark.id, mark) for mark in self)

    def __contains__(self, key: object) -> bool:
        return isinstance(key, (str, Mark)) and self.get(key) is not None

    def __repr__(self) -> str:
        return _rows(self)


def _element(hint: Mapping[str, object]) -> str:
    """The element under a mark, as its tag and its label or text."""

    name = hint.get("ariaLabel") or hint.get("text") or hint.get("title")
    return f"{hint['tag']} {_short(str(name))}" if name else str(hint["tag"])


_Item = TypeVar("_Item", Request, Mark)

_OPENING = re.compile(r"e-[0-9a-f]{16}")


def _find(items: tuple[_Item, ...], key: str | _Item, noun: str) -> _Item | None:
    if not isinstance(key, str):
        key = key.id
    found = [
        item
        for item in items
        if key in (item.id, item.label)
        or (isinstance(item, Request) and key == item.opening)
    ]
    if len(found) > 1:
        raise KeyError(
            f"{key!r} is one {noun}'s ID and another's label. Index by position."
        )
    return found[0] if found else None


def _require(items: tuple[_Item, ...], key: str | _Item, noun: str) -> _Item:
    item = _find(items, key, noun)
    if item is None:
        if not isinstance(key, str):
            key = key.label or key.id
        keys = ", ".join(item.label or item.id for item in items)
        raise KeyError(
            f"No open {noun} {key!r}. "
            + (f"Open: {keys}." if keys else "None is open.")
            + (
                " That opening ended: its request was resolved, closed, or "
                "reopened. Read lens.requests and its brief again."
                if noun == "request" and _OPENING.fullmatch(key)
                else ""
            )
        )
    return item


def _rows(
    items: tuple[Request, ...] | tuple[Mark, ...], *, current: str | None = None
) -> str:
    name = type(items).__name__
    if not items:
        return f"{name}([])"
    rows = [
        ("* " if item.id == current else "  ") + repr(item)
        for item in items[:_REPR_ROWS]
    ]
    if len(items) > _REPR_ROWS:
        rows.append(f"  ... {len(items) - _REPR_ROWS} more")
    return f"{name}([\n" + ",\n".join(rows) + "\n])"


def cell_id_of(value: object, *, name: str = "cell") -> str:
    """Return the cell ID a `Cell` names."""

    if isinstance(value, (Request, Mark)):
        raise TypeError(
            f"{name} must name a cell. A {type(value).__name__} names its "
            "cells in .cells."
        )
    cell_id = value if isinstance(value, str) else getattr(value, "id", None)
    if not isinstance(cell_id, str):
        raise TypeError(
            f"{name} must be a cell ID or a cell with an id, such as ctx.cells[...]."
        )
    try:
        return CELL_ID_ADAPTER.validate_python(cell_id)
    except ValidationError:
        raise ValueError(
            f"{name} must be a nonblank cell ID of at most 128 UTF-16 code units."
        ) from None


def _short(text: str) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= _REPR_NOTE else flat[: _REPR_NOTE - 3] + "..."
