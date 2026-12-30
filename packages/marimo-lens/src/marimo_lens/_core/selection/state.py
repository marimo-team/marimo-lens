"""Immutable selection state and revision-checked transitions."""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from ..bounds import MAX_SELECTION_LABEL, MAX_SELECTIONS
from ..errors import Rejection
from ..schema.model import dump_model
from ..schema.selection import (
    MAX_COMMENTS,
    Author,
    AvailableSnapshot,
    Comment,
    FailedSnapshot,
    ImageAction,
    OutdatedSnapshot,
    PendingSnapshot,
    Selection,
    SelectionInput,
    SelectionSnapshot,
)
from .images import SelectionImage, prepare_selection_image

_IMMUTABLE_SELECTION_FIELDS = (
    ("label", "label"),
    ("target", "target"),
    ("created_at", "createdAt"),
    ("description", "description"),
)
# Room for 64 selections with long IDs, each with its author.
MAX_SELECTION_STATE_BYTES = 56_000
# Agents' marks and comments leave the analyst this many open selections and
# this many bytes, so an agent never blocks the analyst from asking.
MAX_AGENT_MARKS = 32
ANALYST_RESERVE_BYTES = 16_000
# Admission counts each request's opening as an event ID of this length, as
# `record.lines.event_id` makes them.
_OPENING_SIZE = "e-" + "0" * 16


@dataclass(frozen=True, slots=True)
class SelectionRecord:
    """One selection and every resource that shares its lifetime.

    `payload` is the browser-shaped selection, dumped once when the record
    is built. Every state that holds the record shares it, so readers copy
    before they change it.
    """

    selection: Selection
    image: SelectionImage | None
    payload: dict[str, Any] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "payload", dump_model(self.selection))

    @property
    def id(self) -> str:
        return self.selection.id


@dataclass(frozen=True, slots=True)
class SelectionState:
    """One authoritative selection aggregate."""

    revision: int = 0
    next_label: int = 1
    current_selection_id: str | None = None
    activation_order: tuple[str, ...] = ()
    records: tuple[SelectionRecord, ...] = ()

    def record(self, selection_id: str) -> SelectionRecord | None:
        return next(
            (record for record in self.records if record.id == selection_id),
            None,
        )

    def selections(self) -> list[dict[str, Any]]:
        return [record.payload for record in self.records]

    def request_records(self) -> tuple[SelectionRecord, ...]:
        """The selections a person made, each an open request."""

        return tuple(
            record
            for record in self.records
            if record.selection.author.kind == "person"
        )

    def images(self) -> dict[str, bytes]:
        return {
            record.id: record.image.data
            for record in self.records
            if record.image is not None
        }

    @property
    def image_bytes(self) -> int:
        return sum(len(data) for data in self.images().values())

    def payload(self, openings: Mapping[str, str] | None = None) -> dict[str, Any]:
        """Return the browser state as a value detached from the records.

        `openings` maps a request's selection ID to the ID of the opening
        the runtime's requests hold for it, which the selection carries as
        `opening`.
        """

        selections = copy.deepcopy(self.selections())
        for selection in selections:
            if openings and (opening := openings.get(selection["id"])) is not None:
                selection["opening"] = opening
        return {
            "revision": self.revision,
            "nextLabel": f"S{self.next_label}",
            "currentSelectionId": self.current_selection_id,
            "selections": selections,
        }


def put_selection(
    state: SelectionState,
    selection: SelectionInput,
    *,
    image_action: ImageAction,
    expected_revision: int,
    image: bytes | bytearray | memoryview | None,
    author: Author,
) -> tuple[SelectionState, Selection]:
    """Return the state after one put and the selection it committed.

    A new selection takes the next label, whatever label it arrived with,
    and `author`, the analyst who made it.
    """

    _require_revision(state, expected_revision)
    existing_index = next(
        (
            index
            for index, record in enumerate(state.records)
            if record.id == selection.id
        ),
        None,
    )
    existing = state.records[existing_index] if existing_index is not None else None

    if existing is None:
        if len(state.records) >= MAX_SELECTIONS:
            raise Rejection(
                "selection_limit_reached",
                f"Lens supports up to {MAX_SELECTIONS} selections.",
            )
        if image_action == "preserve":
            raise Rejection(
                "selection_not_found",
                "A new selection cannot preserve an image.",
            )
    else:
        previous = existing.selection
        for field_name, alias in _IMMUTABLE_SELECTION_FIELDS:
            if getattr(selection, field_name) != getattr(previous, field_name):
                raise Rejection(
                    "selection_identity_changed",
                    f"Selection {alias} cannot change after creation.",
                )
        if previous.author.kind == "agent" and (
            selection.note != previous.note or not _keeps_placement(previous, selection)
        ):
            raise Rejection(
                "selection_read_only",
                f"{previous.author.name} made {previous.label}, so only its image changes here.",
            )
        # Every view that renders the cell captures an agent's mark, so the
        # first settled image stays and a later view's capture cannot replace
        # or erase it. A mark whose text its output did not show settles its
        # image when the text shows.
        if (
            previous.author.kind == "agent"
            and image_action != "preserve"
            and not isinstance(previous.snapshot, PendingSnapshot)
            and not (
                isinstance(previous.snapshot, FailedSnapshot)
                and image_action == "replace"
            )
        ):
            raise Rejection(
                "selection_read_only",
                f"{previous.label} already has its image.",
            )

    outdated_transition = False
    if existing is not None and image_action == "preserve":
        outdated_transition = _validate_preserved_snapshot(existing, selection.snapshot)
        if not outdated_transition and (
            selection.anchor != existing.selection.anchor
            or selection.output != existing.selection.output
            or selection.part != existing.selection.part
            or selection.dom_hint != existing.selection.dom_hint
        ):
            raise Rejection(
                "selection_capture_changed",
                "Changing selection geometry must mark its retained snapshot outdated.",
            )

    if image_action == "replace":
        # parse_command admits a replacement only with its one PNG buffer.
        assert image is not None
        current_image_bytes = (
            len(existing.image.data) if existing and existing.image else 0
        )
        retained = prepare_selection_image(
            selection.id,
            dump_model(selection.snapshot),
            image,
            other_bytes=state.image_bytes - current_image_bytes,
        )
    elif image_action == "clear":
        retained = None
    else:
        retained = existing.image if existing is not None else None
        if retained is not None and outdated_transition and not retained.outdated:
            retained = replace(retained, outdated=True)

    # Validating a detached dump keeps the committed selection from sharing
    # nested values with the command that carried it.
    committed = Selection.model_validate(
        {
            **selection.model_dump(),
            "label": f"S{state.next_label}" if existing is None else selection.label,
            "author": author if existing is None else existing.selection.author,
            "comments": [] if existing is None else existing.selection.comments,
            "previous_resolution": (
                None if existing is None else existing.selection.previous_resolution
            ),
            "acknowledged_at": (
                None if existing is None else existing.selection.acknowledged_at
            ),
        }
    )
    record = SelectionRecord(selection=committed, image=retained)
    records = list(state.records)
    if existing_index is None:
        records.append(record)
    else:
        records[existing_index] = record

    current_selection_id = state.current_selection_id
    activation_order = state.activation_order
    # An agent's mark never becomes current, even as its frame settles.
    if committed.author.kind == "person" and (
        existing is None or _selection_edit_activates(existing.selection, committed)
    ):
        current_selection_id, activation_order = _activated_state(
            committed.id,
            activation_order,
        )

    next_state = _admit_state(
        SelectionState(
            revision=state.revision + 1,
            next_label=state.next_label + (1 if existing is None else 0),
            current_selection_id=current_selection_id,
            activation_order=activation_order,
            records=tuple(records),
        )
    )
    return next_state, committed


def activate_selection(
    state: SelectionState,
    selection_id: str,
    *,
    expected_revision: int,
) -> SelectionState:
    _require_revision(state, expected_revision)
    record = state.record(selection_id)
    if record is None:
        raise Rejection(
            "selection_not_found",
            "Cannot activate an unknown Lens selection.",
        )
    if record.selection.author.kind == "agent":
        raise Rejection(
            "mark_not_request",
            f"{record.selection.label} is an agent's mark, which asks nothing, "
            "so it never becomes the current selection.",
        )
    current_selection_id, activation_order = _activated_state(
        selection_id,
        state.activation_order,
    )
    return _admit_state(
        SelectionState(
            revision=state.revision + 1,
            next_label=state.next_label,
            current_selection_id=current_selection_id,
            activation_order=activation_order,
            records=state.records,
        )
    )


def _keeps_placement(previous: Selection, selection: SelectionInput) -> bool:
    """Whether a put keeps an agent mark where it was, or settles its placement.

    An agent names a place in fractions of the output it saw. The first view
    to capture the mark settles, with its image, the frame under it, so the
    mark follows a chart when the output reflows, the element under it, so
    the agent can read what it marked, and the output and part that element
    renders. All three settle once, with the first image.
    """

    named = (selection.output, selection.part)
    if (
        selection.anchor == previous.anchor
        and named == (previous.output, previous.part)
        and selection.dom_hint == previous.dom_hint
    ):
        return True
    if not isinstance(previous.snapshot, (PendingSnapshot, FailedSnapshot)):
        return False
    framed = selection.anchor == previous.anchor or (
        previous.anchor.frame is None
        and selection.anchor.model_copy(update={"frame": None}) == previous.anchor
    )
    hinted = selection.dom_hint == previous.dom_hint or previous.dom_hint is None
    parted = named == (previous.output, previous.part) or (
        previous.output is None and previous.part is None
    )
    return framed and hinted and parted


def add_mark(state: SelectionState, mark: Selection) -> SelectionState:
    """Add a mark an agent made, with the next label.

    The analyst's current selection stays current.
    """

    agents = sum(
        1 for record in state.records if record.selection.author.kind == "agent"
    )
    if agents >= MAX_AGENT_MARKS:
        raise Rejection(
            "mark_limit_reached",
            f"Agents keep up to {MAX_AGENT_MARKS} open marks. "
            "Remove one with lens.unmark() first, starting with those the "
            "analyst acknowledged.",
        )
    if len(state.records) >= MAX_SELECTIONS:
        raise Rejection(
            "mark_limit_reached",
            f"Lens holds up to {MAX_SELECTIONS} open marks, the analyst's and "
            "agents' together. Remove a mark with lens.unmark(), or resolve "
            "an answered request, first.",
        )
    for record in state.records:
        held = record.selection
        if (
            held.author.kind == mark.author.kind
            and held.author.name == mark.author.name
            and held.target == mark.target
            and held.anchor.model_copy(update={"frame": None})
            == mark.anchor.model_copy(update={"frame": None})
        ):
            if isinstance(held.snapshot, FailedSnapshot):
                raise Rejection(
                    "mark_exists",
                    f"{held.label} already marks this place, and shows there once "
                    "the output renders it. Read lens.marks in the next call.",
                )
            raise Rejection(
                "mark_exists",
                f"{held.label} already marks this place. Comment on it with "
                f"lens.comment(lens.marks[{held.label!r}], ...), or mark the "
                "feature you mean where it shows.",
            )
    committed = Selection.model_validate(
        {**mark.model_dump(), "label": f"S{state.next_label}"}
    )
    return _admit_agent_state(
        replace(
            state,
            revision=state.revision + 1,
            next_label=state.next_label + 1,
            records=(*state.records, SelectionRecord(selection=committed, image=None)),
        )
    )


def comment_selection(
    state: SelectionState, selection_id: str, comment: Comment
) -> SelectionState:
    """Add an agent's `comment` to the end of an open mark's comments."""

    record = state.record(selection_id)
    if record is None:
        raise Rejection(
            "mark_not_found",
            "The mark is no longer open. Read lens.marks and lens.requests again.",
        )
    comments = record.selection.comments
    if len(comments) >= MAX_COMMENTS:
        raise Rejection(
            "comment_limit_reached",
            f"A selection keeps up to {MAX_COMMENTS} comments.",
        )
    commented = SelectionRecord(
        selection=Selection.model_validate(
            {
                **record.selection.model_dump(),
                "comments": [
                    *(item.model_dump() for item in comments),
                    comment.model_dump(),
                ],
            }
        ),
        image=record.image,
    )
    return _admit_agent_state(
        replace(
            state,
            revision=state.revision + 1,
            records=tuple(
                commented if item.id == selection_id else item for item in state.records
            ),
        )
    )


def _admit_agent_state(state: SelectionState) -> SelectionState:
    """Admit an agent's write only while the analyst keeps room to select."""

    if state_bytes(state) > MAX_SELECTION_STATE_BYTES - ANALYST_RESERVE_BYTES:
        raise Rejection(
            "mark_context_limit",
            "Agent marks and comments would leave the analyst too little room "
            "to select. Remove marks with lens.unmark() first.",
        )
    return state


def remove_selection(
    state: SelectionState,
    selection_id: str,
    *,
    expected_revision: int,
) -> tuple[SelectionState, SelectionRecord]:
    _require_revision(state, expected_revision)
    removed = state.record(selection_id)
    if removed is None:
        raise Rejection(
            "selection_not_found",
            "Cannot delete an unknown Lens selection.",
        )
    records = tuple(record for record in state.records if record.id != selection_id)
    activation_order = tuple(
        item for item in state.activation_order if item != selection_id
    )
    current_selection_id = state.current_selection_id
    if current_selection_id == selection_id:
        current_selection_id = activation_order[-1] if activation_order else None
    return (
        _admit_state(
            SelectionState(
                revision=state.revision + 1,
                next_label=state.next_label,
                current_selection_id=current_selection_id,
                activation_order=activation_order,
                records=records,
            )
        ),
        removed,
    )


def acknowledge_mark(
    state: SelectionState,
    selection_id: str,
    *,
    expected_revision: int,
    acknowledged_at: str,
) -> SelectionState:
    """Return the state after the analyst acknowledges an agent's mark.

    The mark stays open, so its author reads that the analyst saw it. A mark
    acknowledged before keeps its first time.
    """

    _require_revision(state, expected_revision)
    record = state.record(selection_id)
    if record is None:
        raise Rejection(
            "selection_not_found",
            "Cannot acknowledge an unknown Lens selection.",
        )
    if record.selection.author.kind != "agent":
        raise Rejection(
            "mark_is_request",
            f"{record.selection.label} is the analyst's selection. "
            "Only an agent's mark is acknowledged.",
        )
    if record.selection.acknowledged_at is not None:
        return state
    acknowledged = replace(
        record,
        selection=record.selection.model_copy(
            update={"acknowledged_at": acknowledged_at}
        ),
    )
    return replace(
        state,
        revision=state.revision + 1,
        records=tuple(
            acknowledged if item.id == selection_id else item for item in state.records
        ),
    )


def resolve_selections(
    state: SelectionState,
    selection_ids: Sequence[str],
) -> tuple[SelectionState, tuple[SelectionRecord, ...]]:
    """Close open selections atomically and return them.

    Callers pass unique IDs of open selections, already checked against the
    revision.
    """

    records_by_id = {record.id: record for record in state.records}
    removed = tuple(records_by_id[selection_id] for selection_id in selection_ids)
    removed_ids = set(selection_ids)
    activation_order = tuple(
        selection_id
        for selection_id in state.activation_order
        if selection_id not in removed_ids
    )
    return (
        SelectionState(
            revision=state.revision + 1,
            next_label=state.next_label,
            current_selection_id=activation_order[-1] if activation_order else None,
            activation_order=activation_order,
            records=tuple(
                record for record in state.records if record.id not in removed_ids
            ),
        ),
        removed,
    )


def reopen_selection(
    state: SelectionState,
    selection: Selection,
    *,
    expected_revision: int,
) -> SelectionState:
    """Open a resolved selection again, with a fresh snapshot lifecycle.

    `selection` comes from the notebook's record. It keeps its ID and label,
    so a label that an open selection already uses cannot reopen.
    """

    _require_revision(state, expected_revision)
    if state.record(selection.id) is not None:
        raise Rejection(
            "selection_already_open",
            "This Lens selection is already open.",
        )
    if len(state.records) >= MAX_SELECTIONS:
        raise Rejection(
            "selection_limit_reached",
            f"Lens supports up to {MAX_SELECTIONS} selections.",
        )
    if any(record.selection.label == selection.label for record in state.records):
        raise Rejection(
            "selection_label_conflict",
            f"An open selection already uses the label {selection.label}.",
        )
    label_number = _selection_label_number(selection.label)
    if label_number > MAX_SELECTION_LABEL:
        raise Rejection(
            "resolution_not_found",
            "This recorded selection can no longer be reopened.",
        )
    current_selection_id, activation_order = _activated_state(
        selection.id,
        state.activation_order,
    )
    return _admit_state(
        SelectionState(
            revision=state.revision + 1,
            next_label=max(state.next_label, label_number + 1),
            current_selection_id=current_selection_id,
            activation_order=activation_order,
            records=(*state.records, SelectionRecord(selection=selection, image=None)),
        )
    )


def state_bytes(state: SelectionState) -> int:
    """The size of the synchronized state as compact UTF-8 JSON."""

    openings = {record.id: _OPENING_SIZE for record in state.request_records()}
    return len(
        json.dumps(
            state.payload(openings),
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
    )


def validate_state_admission(state: SelectionState) -> None:
    """Validate the complete synchronized state against its byte limit."""

    size = state_bytes(state)
    if size > MAX_SELECTION_STATE_BYTES:
        raise ValueError(
            "Lens selection notes, comments, and DOM evidence exceed the shared "
            f"{MAX_SELECTION_STATE_BYTES:,}-byte limit."
        )


def _admit_state(state: SelectionState) -> SelectionState:
    try:
        validate_state_admission(state)
    except ValueError as error:
        raise Rejection("selection_context_limit", str(error)) from error
    return state


def _require_revision(state: SelectionState, expected_revision: object) -> None:
    if expected_revision != state.revision:
        raise Rejection(
            "revision_conflict",
            "Lens selections changed before this command was applied.",
        )


def _selection_label_number(label: str) -> int:
    return int(label[1:])


def _validate_preserved_snapshot(
    existing: SelectionRecord,
    incoming: SelectionSnapshot,
) -> bool:
    current = existing.selection.snapshot
    if incoming == current and incoming.status != "outdated":
        return False
    if not isinstance(current, (AvailableSnapshot, OutdatedSnapshot)):
        raise Rejection(
            "selection_capture_changed",
            "A pending or failed snapshot cannot be marked outdated.",
        )
    if not isinstance(incoming, OutdatedSnapshot):
        raise Rejection(
            "selection_capture_changed",
            "Preserving an image cannot replace its snapshot metadata.",
        )
    if (
        dict(incoming) != {**dict(current), "status": "outdated"}
        or existing.image is None
    ):
        raise Rejection(
            "selection_capture_changed",
            "An outdated snapshot must retain its original image metadata and bytes.",
        )
    return True


def _selection_edit_activates(existing: Selection, selection: Selection) -> bool:
    return (
        existing.note != selection.note
        or existing.anchor != selection.anchor
        or existing.output != selection.output
        or existing.part != selection.part
        or existing.dom_hint != selection.dom_hint
    )


def _activated_state(
    selection_id: str,
    activation_order: tuple[str, ...],
) -> tuple[str, tuple[str, ...]]:
    return selection_id, tuple(
        item for item in activation_order if item != selection_id
    ) + (selection_id,)
