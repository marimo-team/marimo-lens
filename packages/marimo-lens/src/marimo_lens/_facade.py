"""The reads a live Lens and a notebook-file Lens share."""

from __future__ import annotations

import pathlib
import threading
from collections.abc import Mapping, Sequence
from typing import Any, Literal, TypeVar, overload

from . import _arguments as arguments
from ._core.errors import LensError, LensErrorCode, lens_closed
from ._core.record.resolved import AskingDocument
from ._core.request import (
    Author,
    Cell,
    Mark,
    Marks,
    Request,
    Requests,
    cell_id_of,
)
from ._core.services.session import LensSession
from ._core.types import (
    CutReader,
    Diagnostic,
    RecordedEdit,
    RecordedEvidence,
    RecordedRequest,
)


class LensReads:
    """Read the open requests and marks, the brief, dataflow, and text, the record, and checks.

    `Lens` and the notebook-file Lens that `marimo_lens.files.read()`
    returns both read through these methods, so code written against one runs
    against the other.
    """

    _reader: CutReader
    _lock: threading.RLock
    _session: LensSession

    @property
    def requests(self) -> Requests:
        """The open requests, in the order they opened.

        Each read returns the requests open now. Index by position, or by a
        request, its label, or its ID, as in `lens.requests["S1"]`. Raises
        `lens_closed` once the Lens is closed.
        """

        with self._lock:
            return self._session.requests()

    @property
    def marks(self) -> Marks:
        """Every mark on the notebook's outputs, the analyst's and agents', in order.

        The analyst's marks are the selections behind selection requests. An
        agent's marks come from `lens.mark()`. Index by position, or by a mark,
        its label, or its ID, as in `lens.marks["S3"]`. Raises `lens_closed` once
        the Lens is closed.
        """

        with self._lock:
            return self._session.marks()

    @property
    def current(self) -> Request | None:
        """The request the analyst means by "this", or None when none is open.

        It is the newest chat request when it opened after the current selection,
        else the current selection. Raises `lens_closed` once the Lens is closed.
        """

        return self.requests.current

    def brief(self, request: Request | str | None = None) -> str:
        """Return the first read for `request`, at most 4,000 characters.

        It gives the request's note, the part the analyst pointed at, the
        producing cells and their state, the nearest cells upstream, earlier
        requests on those cells with each change's status, reach, and standing,
        the other open requests, and the Lens calls that fetch more. It is an index of where to look: it holds no cell code,
        values, or images, so read the code of the cells it names.

        On a live Lens it also starts the work: the page shows **Working** at the
        request for up to five minutes, and an edit your code makes to the
        request's cells, a cell upstream, or a cell that changes their objects
        counts for it, as does an edit no open request's dataflow holds.
        `resolve()` ends it.

        Examples:
            ```python
            print(lens.brief("S1"))
            ```

        Args:
            request: The request, its label, or its ID. None reads `current`.

        Raises:
            LensError: `request_not_found`: the request is no longer open.
            LensError: `lens_closed`: the Lens is closed.
            TypeError: `request` is not a request, a string, or None.
        """

        with self._lock:
            return self._session.brief(self._requested(request), reader=self._reader)

    def dataflow(self, request: Request | str | None = None) -> str:
        """Return every cell `request` depends on, nearest first, at most 16,000 characters.

        Each cell appears on one line by ID and name, with the names it defines
        and reads and how many cells outside the list read it. A notebook-file
        Lens adds the cell's lines in the file. Cells outside the list that read
        it follow, since a change upstream reruns them. Each line names the recorded requests that changed the cell. It holds no code.

        Args:
            request: The request, its label, or its ID. None reads `current`.

        Raises:
            LensError: `request_not_found`: the request is no longer open.
            LensError: `lens_closed`: the Lens is closed.
            TypeError: `request` is not a request, a string, or None.
        """

        with self._lock:
            return self._session.dataflow(self._requested(request))

    @overload
    def history(
        self,
        target: Request | Mark | Cell | Sequence[Cell] | None = None,
        *,
        evidence: Literal[False] = False,
    ) -> list[RecordedRequest | RecordedEdit]: ...

    @overload
    def history(
        self,
        target: Request | Mark | Cell | Sequence[Cell] | None = None,
        *,
        evidence: Literal[True],
    ) -> list[RecordedRequest | RecordedEdit | RecordedEvidence]: ...

    def history(
        self,
        target: Request | Mark | Cell | Sequence[Cell] | None = None,
        *,
        evidence: bool = False,
    ) -> (
        list[RecordedRequest | RecordedEdit]
        | list[RecordedRequest | RecordedEdit | RecordedEvidence]
    ):
        """Return the recorded requests and edits in time order, each change with its status.

        A row is a `RecordedRequest`, or a `RecordedEdit` for a code change that
        no resolved request covers, whose `channel` is `"edit"`. With a target,
        the rows are those whose changed or traced cells are now the target's
        cells or upstream of them, or whose lost code now lives there. With no
        target, they are every row, at most the newest 256. The rows are
        JSON-safe, so `pl.DataFrame(lens.history())` works.

        Examples:
            ```python
            requests = [row for row in lens.history() if row["channel"] != "edit"]
            on_request = lens.history("S1")
            on_cell = lens.history("Hbol")
            ```

        Args:
            target: A cell, several cells, a `Request`, or a `Mark`. A string is a
                cell ID, or the label or ID of an open or recorded request.
            evidence: Add a `RecordedEvidence` row for each commit that wrote
                lines of those cells, when the notebook file is in a git
                repository.

        Raises:
            LensError: `cell_not_found`: the notebook has no cell by that ID.
            LensError: `lens_closed`: the Lens is closed.
            TypeError: The target is not one of those forms.
            ValueError: A cell ID is blank or too long, or the sequence is empty.
        """

        cell_ids = _history_cells(target)
        with self._lock:
            of_request = (
                self._session.request_cells(target) if isinstance(target, str) else None
            )
            if of_request is not None:
                cell_ids = of_request
            rows = self._session.history(
                cell_ids,
                named=of_request is None and not isinstance(target, (Request, Mark)),
            )
            if not evidence:
                return rows
            return self._session.evidence_history(cell_ids, rows)

    def text(self) -> str:
        """Return the code and state of the selected cells and their upstream, at most 64,000 characters.

        The text lists each open selection, the source of its producing cells
        and the cells upstream with what each defines and reads, and the
        current values of the UI controls those cells depend on. It serves a
        reader with no notebook tools. A code-mode agent reads cells through
        `ctx.cells` instead.

        Raises:
            LensError: The Lens is closed.
        """

        with self._lock:
            return self._session.text()

    def check(self) -> list[Diagnostic]:
        """Check open selections and the record.

        Returns one diagnostic per finding, warnings first. `LV` rules flag a
        selected output from a stale or failed cell, or from a cell that
        changed after the selection opened. `LT` rules flag published
        sources that name a missing cell or an undefined value. `LR` rules
        flag record lines Lens cannot read, changes whose code the record left out, and cells the record
        names that are gone. An empty list means every check passed.

        Raises:
            LensError: The Lens is closed.
        """

        with self._lock:
            return self._session.check()

    def _requested(self, request: object) -> Request | None:
        """The open request an argument names, or None for the current one."""

        return None if request is None else self._named_request(request)

    def _named_request(self, value: object) -> Request:
        """The open request a `Request`, a label, or an ID names.

        A `Request` comes back as it was read, for the caller to compare with
        its state now.
        """

        if isinstance(value, Request):
            return value
        if not isinstance(value, str):
            raise TypeError(f"Name {arguments.NAMES_A_REQUEST}.")
        return self._open_now(self._session.requests(), value, "request_not_found")

    def _as_read(self, value: object) -> Request:
        """The request to resolve as the agent read it, so a later change of the ask shows.

        A `Request` is what its caller read. A name says nothing about when, so
        it stands for the request as its brief was last read.
        """

        request = self._named_request(value)
        if isinstance(value, Request):
            return request
        read = self._session.briefed(request.id)
        if read is None:
            raise _unread(request.label, self._session.state.revision)
        return read

    def _open_now(
        self,
        items: Requests | Marks,
        key: Any,
        missing: LensErrorCode,
    ) -> Any:
        """The open request or mark `key` names, or a `LensError` that lists the open ones."""

        try:
            return items[key]
        except KeyError as error:
            raise LensError(
                missing, str(error.args[0]), revision=self._session.state.revision
            ) from None


def _history_cells(target: object) -> tuple[str, ...] | None:
    if target is None:
        return None
    if isinstance(target, (Request, Mark)):
        return target.cells
    if isinstance(target, Sequence) and not isinstance(target, str):
        if not target:
            raise ValueError("target must name at least one cell.")
        return tuple(dict.fromkeys(cell_id_of(cell, name="target") for cell in target))
    return (cell_id_of(target, name="target"),)


class LensWrites(LensReads):
    """Open, mark, comment, resolve, and keep standing: the writes of a Lens.

    `Lens` and the headless Lens write through these methods. A composition
    root sets `_session`, `_lock`, and `_lens_closed`.
    """

    _lens_closed: bool

    @property
    def record(self) -> pathlib.Path | None:
        """The file that holds the record, or None for one that ends with the session.

        It is also None while the notebook has no file yet.
        """

        return self._session.record

    def _fresh(
        self, target: object, *, missing: LensErrorCode = "selection_not_found"
    ) -> object:
        """Replace each `Request` and `Mark` in `target` with its open state now.

        A request that is no longer open raises `missing`, and a mark
        `mark_not_found`.

        A selection request stays valid while the analyst leaves its ask
        unchanged, so a request read before another selection changed, or
        before a comment, still acts.
        """

        if isinstance(target, str) or not isinstance(target, (Request, Mark, Sequence)):
            return target
        requests = {request.id: request for request in self._session.requests()}
        marks = {mark.id: mark for mark in self._session.marks()}
        revision = self._session.state.revision

        def fresh(value: object) -> object:
            if isinstance(value, Request):
                return _fresh_request(value, requests, revision, missing=missing)
            if isinstance(value, Mark):
                return _fresh_mark(value, marks, revision)
            if isinstance(value, Mapping) and isinstance(
                value.get("target"), (Request, Mark)
            ):
                return {**value, "target": fresh(value["target"])}
            return value

        if isinstance(target, (Request, Mark)):
            return fresh(target)
        return [fresh(value) for value in target]

    def open_request(
        self,
        note: str,
        cells: Sequence[Cell] = (),
        *,
        requester: Author | str | None = None,
    ) -> Request:
        """Open a chat request for an analyst's chat message and return it.

        Open one when a chat message asks to change the notebook or explain a
        result in it, unless an open selection already carries that request. Lens
        takes a baseline of the notebook now and starts the work, as reading its
        `brief()` does, so later cell edits count for this request until
        `resolve()`. The record of the Lens that resolves the request keeps it.

        Examples:
            ```python
            request = lens.open_request("Drop refunds", cells=["Hbol"], requester="Ana")
            ```

        Args:
            note: The message, quoted, at most 4,000 characters.
            cells: The cells it is about, at most 16, each a cell ID or
                `ctx.cells[...]`.
            requester: Who asked, the analyst by default: a name or
                `Author(name, kind="person")`. The request holds them as its
                `author`, so the record keeps whose request each change served.

        Raises:
            LensError: `cell_not_found`: the notebook has no cell by that ID.
            LensError: `request_limit_reached`: 16 chat requests are open.
            LensError: `runtime_unavailable`: Lens cannot read the notebook's cells.
            LensError: `lens_closed`: the Lens is closed.
            TypeError: An argument has the wrong type.
            ValueError: The note is blank or too long, or a cell repeats.
            ValueError: The requester is blank, longer than 64 characters, or an agent.
        """

        request_note = arguments.request_note(note)
        cell_ids = arguments.request_cells(cells)
        asked_by = arguments.requester(requester)
        with self._lock:
            request_id = self._session.open_request(
                request_note, cell_ids, requester=asked_by
            )
            return self._session.requests()[request_id]

    def mark(
        self,
        cell: Cell,
        note: str,
        *,
        text: str | None = None,
        at: tuple[float, float] | tuple[float, float, float, float] | None = None,
        author: Author | str | None = None,
        view: str | Request | Mark | None = None,
    ) -> Mark:
        """Mark what a cell's output shows, a place on it, or all of it, and return the mark.

        The mark returns pending: the browser places it after this kernel call
        ends, so read `lens.marks` in the next call. A placed mark shows
        `dom_hint`, and one the browser cannot place shows `unavailable` with the
        reason. It stays on the output, in the author's color, until the analyst
        marks it read, and in `lens.marks` until `unmark()`. A mark asks nothing,
        so it stays out of `lens.requests` and leaves the current selection
        current.

        Each document lays the output out at its own width, so an `at` mark needs
        `view` while several open documents show the Lens: pass the `view` the
        image you read it from was captured with.

        Examples:
            ```python
            me = marimo_lens.Author("Claude", color="cyan")
            lens.mark(ctx.cells["regions"], "West fell 62%.", text="West", author=me)
            lens.mark(ctx.cells["chart"], "Central dips.", at=(0.42, 0.31), author=me)
            lens.mark(ctx.cells["chart"], "Here.", at=(0.6, 0.2), view="S1")
            ```

        Args:
            cell: The cell whose output to mark, by ID or `ctx.cells[...]`.
            note: What the mark points at, at most 4,000 characters.
            text: Text the output shows now, at most 256 characters. The mark
                covers the innermost element that shows all its words, in any
                order and case, preferring one that shows exactly it. `"West"`
                finds the table cell, and `"West 114"` the row that shows both. A
                table shows one page of rows, and printed output sits outside the
                output.
            at: `(x, y)` for a point or `(x, y, width, height)` for a region, in
                fractions of the output with `(0, 0)` at its top-left corner, as
                the ruler of `cell_image()` reads. None marks the whole output.
            author: An `Author`, an agent's name, or None for `"Agent"`.
            view: The browser view the mark belongs to, also after its page
                reloads: a view name, a document ID, or the request or mark whose
                view to use. None shows the mark in every view.

        Raises:
            LensError: `cell_not_found`: the notebook has no cell by that ID.
            LensError: `mark_exists`: the author already marks that place.
            LensError: `mark_limit_reached`: agents keep 32 marks, or 64 marks are open in all.
            LensError: `mark_context_limit`: the mark leaves the analyst too little room.
            LensError: `view_ambiguous`: `view` matches several views, or `at` needs one.
            LensError: `view_unavailable`: `view` matches no open view.
            LensError: `browser_unavailable`: `view` is given and no browser shows the Lens.
            LensError: `lens_closed`: the Lens is closed.
            TypeError: An argument has the wrong type.
            ValueError: The note or text is blank or too long, or `text` and `at` are both given.
            ValueError: `at` lies outside the output, or the author is a person.
            ValueError: `view` is blank, too long, or a request or mark that names no view.
        """

        cell_id = cell_id_of(cell)
        message = arguments.note_text(
            note, name="note", holds="say what the mark shows"
        )
        shown = arguments.output_text(text)
        if shown is not None and at is not None:
            raise ValueError(
                "Pass text to mark the element that shows it, or at to mark a "
                "place you read off cell_image()'s ruler."
            )
        anchor = arguments.mark_anchor(at)
        by = arguments.wire_author(author)
        with self._lock:
            self._require_open()
            document = self._mark_document(view, placed=at is not None)
            return self._session.add_mark(
                cell_id,
                message,
                anchor=anchor,
                author=by,
                text=shown,
                document=document,
            )

    def _mark_document(self, view: object, *, placed: bool) -> AskingDocument | None:
        """The browser document a new mark belongs to, or None for every document.

        A Lens without browser views shows each mark wherever its cell renders.
        """

        if view is None:
            return None
        raise LensError(
            "browser_unavailable",
            "No browser view shows the Lens. Mark without view= to show the "
            "mark wherever its cell renders.",
            revision=self._session.state.revision,
        )

    def comment(
        self,
        target: Mark | Request | str,
        text: str,
        *,
        author: Author | str | None = None,
    ) -> Mark:
        """Comment on a mark, the analyst's or an agent's, and return the mark.

        The comment shows under the mark's note in the browser, in the author's
        color, and stays while the mark is open. It leaves a request valid for
        `resolve()`.

        Examples:
            ```python
            lens.comment("S1", "The dip comes from the refunds filter.", author="Claude")
            ```

        Args:
            target: The mark or the selection request, its label, or its ID.
            text: The comment, at most 4,000 characters.
            author: An `Author`, an agent's name, or None for `"Agent"`.

        Raises:
            LensError: `mark_not_found`: the mark is no longer open.
            LensError: `comment_limit_reached`: the mark has 32 comments.
            LensError: `mark_context_limit`: the comment leaves the analyst too little room.
            LensError: `lens_closed`: the Lens is closed.
            TypeError: An argument has the wrong type.
            ValueError: The text is blank or too long, or the author is a person.
            ValueError: The target is a chat request, which has no mark.
        """

        body = arguments.note_text(text, name="text", holds="say what the comment adds")
        by = arguments.wire_author(author)
        with self._lock:
            self._require_open()
            return self._session.comment(self._named_mark(target), body, author=by)

    def unmark(self, mark: Mark | str) -> None:
        """Remove a mark an agent made.

        The analyst's marks close when their requests resolve.

        Args:
            mark: The mark, its label, or its ID.

        Raises:
            LensError: `mark_not_found`: the mark is no longer open.
            LensError: `mark_is_request`: the mark is the analyst's selection.
            LensError: `lens_closed`: the Lens is closed.
            TypeError: `mark` is not a mark or a string.
        """

        with self._lock:
            self._require_open()
            self._session.remove_mark(self._named_mark(mark))

    def _named_mark(self, value: object) -> str:
        """The ID of the mark a `Mark`, a selection `Request`, a label, or an ID names."""

        if isinstance(value, str):
            # A chat request is open and has no mark, which says more than a miss.
            value = self._session.requests().get(value) or self._open_now(
                self._session.marks(), value, "mark_not_found"
            )
        if isinstance(value, Request):
            if value.mark is None:
                raise ValueError(
                    "A chat request has no mark. Mark one of its cells with "
                    "lens.mark()."
                )
            value = value.mark
        if not isinstance(value, Mark):
            raise TypeError("Name a Mark or a Request, its label, or its ID.")
        return value.id

    def resolve(
        self,
        *requests: Request | str,
        summary: str,
        author: Author | str | None = None,
        undoes: Sequence[Request | str] = (),
    ) -> None:
        """Resolve selection and chat requests with one summary, as `author`.

        A label or an ID stands for the request as you last read its brief, in
        any kernel call, so a selection the analyst changed since is refused. A
        `Request` stands for itself, and one looked up in this call holds the
        note as it is now.

        Each request leaves a receipt with the summary. The receipt shows below
        one output: the one the request pointed at when a changed cell feeds it,
        otherwise the first changed cell's, and when nothing changed, the
        request's own. A chat request without cells shows it in the requests
        sheet. It stays until the analyst marks it read. All requests in a call
        share the summary, so resolve separately when outcomes differ. A record
        keeps the resolution before any request closes.

        When edits made while a request was open removed or rewrote what an
        earlier request added, and someone else asked for that request with a
        confirmed or unset standing, resolving raises `unasked_reversal`. Restore
        the change, or ask the requester and pass `undoes` when they agree.
        Naming the earlier request in the note settles nothing.

        Examples:
            ```python
            lens.resolve("S1", summary="Dropped refunds.", author="Claude")
            lens.resolve("S2", summary="Kept June.", undoes=["S1"], author="Claude")
            ```

        Args:
            *requests: The open requests to resolve, each a request, its label,
                or its ID.
            summary: What changed and what you verified, or the finding when
                nothing needed to change, 1 to 240 characters.
            author: The agent resolving: an `Author`, your name, or None for
                `"Agent"`.
            undoes: The recorded requests whose changes these edits undid, which
                you report their requester agreed to, each a request, its label,
                or its ID.

        Raises:
            LensError: `revision_conflict`: a selection changed since you read it, or you never did.
            LensError: `request_not_found`: a request is no longer open.
            LensError: `unasked_reversal`: the edits undid a protected change `undoes` leaves out.
            LensError: `undoes_mismatch`: `undoes` names a request whose changes the edits kept.
            LensError: `record_full`: the record cannot take the resolution.
            LensError: `lens_closed`: the Lens is closed.
            TypeError: No request is given, or an argument has the wrong type.
            ValueError: The summary is blank or too long, or the author is a person.
        """

        if not requests:
            raise TypeError("resolve requires at least one request.")
        summary = arguments.resolution_summary(summary)
        resolved_by = arguments.resolver(author)
        undone = arguments.undone_requests(undoes)
        with self._lock:
            self._require_open()
            resolving = [self._as_read(request) for request in requests]
            self._fresh(resolving, missing="request_not_found")
            self._session.resolve(
                tuple(dict.fromkeys(request.id for request in resolving)),
                expected_revision=self._session.state.revision,
                summary=summary,
                resolved_by=resolved_by,
                undoes=undone,
            )

    def propose_standing(
        self,
        request: Request | str,
        standing: Literal["confirmed", "withdrawn"],
        *,
        quote: str,
        author: Author | str | None = None,
    ) -> None:
        """Propose the standing a person gave a recorded request, for the analyst to confirm.

        A standing is a person's word, never yours or derived from code. Call
        this only when the person gave an explicit answer, such as to a question
        about reverting an earlier request, and quote it.

        The requests sheet asks whether the request is still wanted. The
        analyst's answer sets the standing. An answer that matches the
        proposal keeps its quote.

        Examples:
            ```python
            lens.propose_standing(
                "S1", "withdrawn", quote="Drop the June filter.", author="Claude"
            )
            ```

        Args:
            request: The recorded request, its label, or its ID, which its
                `history()` row holds in `row["id"]`.
            standing: `"confirmed"` when they still want the request,
                `"withdrawn"` when they no longer do.
            quote: The person's answer, quoted, at most 4,000 characters.
            author: The agent proposing: an `Author`, your name, or None for
                `"Agent"`.

        Raises:
            LensError: `request_not_found`: the record holds no such request, or several.
            LensError: `lens_closed`: the Lens is closed.
            TypeError: An argument has the wrong type.
            ValueError: `standing` is invalid, or the quote is blank or too long.
            ValueError: The author is a person.
        """

        recorded = arguments.recorded_request(request, name="request")
        said = arguments.standing(standing)
        words = arguments.note_text(
            quote, name="quote", holds="hold the person's answer"
        )
        by = arguments.resolver(author)
        with self._lock:
            self._require_open()
            self._session.propose_standing(recorded, said, by=by, quote=words)

    def _require_open(self) -> None:
        if self._lens_closed:
            raise lens_closed(self._session.state.revision)


def _fresh_request(
    request: Request,
    open_now: Mapping[str, Request],
    revision: int,
    *,
    missing: LensErrorCode,
) -> Request:
    now = _open(request, open_now, revision, missing=missing)
    if (request.note, request.opening, _pointing(request.mark)) != (
        now.note,
        now.opening,
        _pointing(now.mark),
    ):
        raise _changed(request.label, f"brief({request.label!r})", revision)
    return now


def _fresh_mark(mark: Mark, open_now: Mapping[str, Mark], revision: int) -> Mark:
    now = _open(mark, open_now, revision, missing="mark_not_found")
    if (mark.note, _pointing(mark)) != (now.note, _pointing(now)):
        raise _changed(mark.label, f"marks[{mark.label!r}]", revision)
    return now


def _pointing(mark: Mark | None) -> tuple[object, ...] | None:
    """Where a mark points: what the analyst can change after reading it."""

    return (
        None
        if mark is None
        else (mark.target, mark.at, mark.output, mark.part, mark.dom_hint)
    )


def _unread(label: str | None, revision: int) -> LensError:
    return LensError(
        "revision_conflict",
        f"A name resolves a selection as its brief was last read, and {label}'s "
        f"was not. Read lens.brief({label!r}) first.",
        revision=revision,
    )


def _changed(label: str | None, read: str, revision: int) -> LensError:
    return LensError(
        "revision_conflict",
        f"Selection {label} changed since you read it. Read "
        f"lens.{read} again and reassess.",
        revision=revision,
    )


_Open = TypeVar("_Open", Request, Mark)


def _open(
    item: _Open, open_now: Mapping[str, _Open], revision: int, *, missing: LensErrorCode
) -> _Open:
    now = open_now.get(item.id)
    if now is None:
        raise LensError(
            missing,
            f"{item.label or item.id} is no longer open. Read lens.requests "
            "and lens.marks again.",
            revision=revision,
        )
    return now
