"""Selections and their targets as Python and browsers exchange them."""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from functools import partial
from typing import Annotated, Any, Literal, Self, TypeAlias

from pydantic import (
    AfterValidator,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    TypeAdapter,
    field_validator,
    model_serializer,
    model_validator,
)
from pydantic_core import PydanticCustomError

from .. import request
from ..bounds import (
    AttentionText,
    CellId,
    DomContentText,
    DomFieldText,
    DomSelectorText,
    ErrorText,
    Identifier,
    NormalizedNumber,
    NoteText,
    OutputIdentity,
    OutputImageId,
    OutputText,
    PartIdentity,
    PositiveNormalizedNumber,
    PositiveSafeInteger,
    SelectionImageId,
    SelectionLabel,
    Sha256,
    TimestampText,
    UnicodeText,
    bounded_utf16,
    nonblank,
)
from .model import TransportModel


class DomBounds(TransportModel):
    x: NormalizedNumber
    y: NormalizedNumber
    width: NormalizedNumber
    height: NormalizedNumber

    @model_validator(mode="after")
    def inside_target(self) -> Self:
        if self.x + self.width > 1 or self.y + self.height > 1:
            raise PydanticCustomError(
                "invalid_selection",
                "DOM hint bounds must stay inside their target",
            )
        return self


class AnchorFrame(TransportModel):
    """The element a selection's mark sits on, such as a chart's canvas or a row.

    `path` leads from the target to the element, `bounds` is the
    element's box in target fractions when the anchor was taken, and
    `text` is the text it showed, which finds it again after the output
    reorders.
    """

    path: Annotated[DomFieldText, AfterValidator(nonblank)]
    bounds: DomBounds
    text: DomFieldText | None = None


class PointAnchor(TransportModel):
    kind: Literal["point"]
    x: NormalizedNumber
    y: NormalizedNumber
    frame: AnchorFrame | None = None

    @model_serializer(mode="wrap")
    def omit_absent_frame(self, handler: SerializerFunctionWrapHandler) -> Any:
        data = handler(self)
        if self.frame is None and isinstance(data, dict):
            data.pop("frame", None)
        return data


class RectAnchor(TransportModel):
    kind: Literal["rect"]
    x: NormalizedNumber
    y: NormalizedNumber
    width: PositiveNormalizedNumber
    height: PositiveNormalizedNumber
    frame: AnchorFrame | None = None

    @model_serializer(mode="wrap")
    def omit_absent_frame(self, handler: SerializerFunctionWrapHandler) -> Any:
        data = handler(self)
        if self.frame is None and isinstance(data, dict):
            data.pop("frame", None)
        return data

    @model_validator(mode="after")
    def inside_target(self) -> Self:
        if self.x + self.width > 1 or self.y + self.height > 1:
            raise PydanticCustomError(
                "invalid_selection",
                "Selection rectangle must stay inside its target",
            )
        return self


SelectionAnchor: TypeAlias = Annotated[
    PointAnchor | RectAnchor,
    Field(discriminator="kind"),
]


def anchor_at(place: Sequence[float]) -> PointAnchor | RectAnchor:
    """The anchor of `(x, y)` or `(x, y, width, height)`, in fractions of the target.

    Raises:
        ValueError: The place has another length or lies outside the target.
    """

    if len(place) == 2:
        x, y = place
        return PointAnchor(kind="point", x=x, y=y)
    x, y, width, height = place
    return RectAnchor(kind="rect", x=x, y=y, width=width, height=height)


class DomHint(TransportModel):
    tag: Annotated[DomFieldText, AfterValidator(nonblank)]
    role: DomFieldText | None = None
    aria_label: DomFieldText | None = None
    title: DomFieldText | None = None
    text: DomContentText | None = None
    context: DomFieldText | None = None
    column: DomFieldText | None = None
    path: DomFieldText | None = None
    bounds: DomBounds | None = None


class SelectionTargetBase(TransportModel):
    cell_ids: Annotated[list[CellId], Field(max_length=64)]

    @field_validator("cell_ids")
    @classmethod
    def canonical_cell_ids(cls, cell_ids: list[CellId]) -> list[CellId]:
        if len(set(cell_ids)) != len(cell_ids):
            raise PydanticCustomError(
                "invalid_target",
                "Target cell ids must be unique",
            )
        return sorted(cell_ids)


class NotebookSelectionTarget(SelectionTargetBase):
    """A cell's output, or the one element of it that shows `text`.

    A target without a document, as an agent's mark and a notebook file's
    selection have, shows in every document that renders the cell, or every
    such document of the view and source it names.
    """

    kind: Literal["notebook"]
    text: OutputText | None = None
    document_id: Identifier | None = None
    document_path: DomSelectorText | None = None
    view_key: Identifier | None = None
    source_key: Identifier | None = None
    host_page: Literal[True] | None = None

    @model_validator(mode="after")
    def one_cell(self) -> Self:
        if len(self.cell_ids) != 1:
            raise PydanticCustomError(
                "invalid_target",
                "Notebook targets require one cell id",
            )
        if (self.document_id is None) != (self.document_path is None):
            raise PydanticCustomError(
                "invalid_target",
                "A notebook target names its document by both id and path, or by neither",
            )
        return self


class NotebookSource(TransportModel):
    model_config = ConfigDict(extra="forbid")

    cell_id: CellId
    selector: (
        Annotated[
            UnicodeText,
            AfterValidator(nonblank),
            AfterValidator(partial(bounded_utf16, maximum=4_096)),
        ]
        | None
    )

    @model_serializer
    def serialize_source(self) -> dict[str, str | None]:
        """Keep required nulls when enclosing messages omit optional fields."""
        return {
            "cellId": self.cell_id,
            "selector": self.selector,
        }


class DomSelectionTarget(SelectionTargetBase):
    kind: Literal["dom"]
    sources: Annotated[list[NotebookSource], Field(max_length=64)]
    document_id: Identifier
    document_path: DomSelectorText
    view_key: Identifier | None = None
    source_key: Identifier | None = None
    host_page: Literal[True] | None = None
    dom_selector: DomSelectorText

    @model_validator(mode="after")
    def source_cells(self) -> Self:
        if any(source.cell_id not in self.cell_ids for source in self.sources):
            raise ValueError("Notebook sources must belong to the target cells")
        return self


MAX_CODE_TEXT = 4_000
"""The most code text a line range keeps, in UTF-16 code units."""


class CodeLines(TransportModel):
    """Whole lines of a cell's code, 1-based and inclusive, with the text they held.

    The text finds the lines again after edits move them, as
    `follow_lines` does.
    """

    model_config = ConfigDict(extra="forbid")

    start: PositiveSafeInteger
    end: PositiveSafeInteger
    text: Annotated[
        UnicodeText, AfterValidator(partial(bounded_utf16, maximum=MAX_CODE_TEXT))
    ]

    @model_validator(mode="after")
    def one_line_each(self) -> Self:
        if self.end < self.start:
            raise PydanticCustomError(
                "invalid_target", "Code lines end before they start"
            )
        if len(self.text.split("\n")) != self.end - self.start + 1:
            raise PydanticCustomError(
                "invalid_target", "Code text must hold one line per selected line"
            )
        return self


class CodeSelectionTarget(SelectionTargetBase):
    """A cell's code, or the line range `lines` of it."""

    kind: Literal["code"]
    lines: CodeLines | None = None
    document_id: Identifier
    document_path: DomSelectorText
    view_key: Identifier | None = None
    source_key: Identifier | None = None
    host_page: Literal[True] | None = None

    @model_validator(mode="after")
    def one_cell(self) -> Self:
        if len(self.cell_ids) != 1:
            raise PydanticCustomError(
                "invalid_target", "Code targets require one cell id"
            )
        return self


SelectionTarget: TypeAlias = Annotated[
    NotebookSelectionTarget | DomSelectionTarget | CodeSelectionTarget,
    Field(discriminator="kind"),
]


class PendingSnapshot(TransportModel):
    status: Literal["pending"]


class PngMetadata(TransportModel):
    media_type: Literal["image/png"]
    width: PositiveSafeInteger
    height: PositiveSafeInteger
    sha256: Sha256
    captured_at: TimestampText


class AvailableSnapshot(PngMetadata):
    status: Literal["available"]
    id: SelectionImageId


class OutdatedSnapshot(PngMetadata):
    status: Literal["outdated"]
    id: SelectionImageId


class FailedSnapshot(TransportModel):
    status: Literal["failed"]
    captured_at: TimestampText
    error: ErrorText | None = None


SelectionSnapshot: TypeAlias = Annotated[
    PendingSnapshot | AvailableSnapshot | OutdatedSnapshot | FailedSnapshot,
    Field(discriminator="status"),
]

ImageAction: TypeAlias = Literal["preserve", "replace", "clear"]


class RenderSource(TransportModel):
    model_config = ConfigDict(extra="forbid")

    path: DomSelectorText
    line: PositiveSafeInteger | None = None
    column: PositiveSafeInteger | None = None
    symbol: (
        Annotated[
            UnicodeText,
            AfterValidator(nonblank),
            AfterValidator(partial(bounded_utf16, maximum=256)),
        ]
        | None
    ) = None


Seconds: TypeAlias = Annotated[
    float,
    Field(strict=True, ge=0, allow_inf_nan=False),
]


class TargetMedia(TransportModel):
    model_config = ConfigDict(extra="forbid")

    path: DomSelectorText
    page: PositiveSafeInteger | None = None
    start: Seconds | None = None
    end: Seconds | None = None

    @model_validator(mode="after")
    def ends_after_start(self) -> Self:
        if self.start is not None and self.end is not None and self.end <= self.start:
            raise PydanticCustomError(
                "invalid_selection", "Media end must come after its start"
            )
        return self


class TargetInfo(TransportModel):
    model_config = ConfigDict(extra="forbid")

    label: Annotated[
        UnicodeText,
        AfterValidator(nonblank),
        AfterValidator(partial(bounded_utf16, maximum=256)),
    ]
    detail: (
        Annotated[
            UnicodeText,
            AfterValidator(nonblank),
            AfterValidator(partial(bounded_utf16, maximum=512)),
        ]
        | None
    ) = None
    render_source: RenderSource | None = None
    media: TargetMedia | None = None


class SelectionInput(TransportModel):
    """A selection as a browser puts it.

    `anchor` places the mark in its target. `output` and `part` name
    what the mark sits on: the authored `data-marimo-lens-output` identity
    of the logical output of its producing cells nearest the element under
    the mark, and the `data-marimo-lens-part` identity nearest that element
    inside that output. Every rendering of an output or part shares its
    identity, and a part identity names a part only within its output. Lens
    never places a mark by its output or part.
    """

    id: Identifier
    label: SelectionLabel
    note: NoteText
    target: SelectionTarget
    created_at: TimestampText
    anchor: SelectionAnchor
    output: OutputIdentity | None = None
    part: PartIdentity | None = None
    dom_hint: DomHint | None = None
    description: TargetInfo
    snapshot: SelectionSnapshot

    @model_validator(mode="after")
    def image_identifies_selection(self) -> Self:
        if isinstance(self.snapshot, (AvailableSnapshot, OutdatedSnapshot)) and (
            self.snapshot.id != f"image:{self.id}"
        ):
            raise PydanticCustomError(
                "invalid_image",
                "Selection image id must be image:<selection-id>",
            )
        return self


class PreviousResolution(TransportModel):
    opening: Identifier
    summary: AttentionText | None = None


MAX_COMMENTS = 32


class Author(TransportModel):
    """Who made a mark or comment, and the color their marks take."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["person", "agent"]
    name: Annotated[
        UnicodeText,
        AfterValidator(nonblank),
        AfterValidator(partial(bounded_utf16, maximum=request.MAX_AUTHOR_NAME)),
    ]
    color: request.MarkColor


ANALYST = Author.model_validate(dataclasses.asdict(request.ANALYST))
"""The person who selects in the browser, in the selection blue."""


class Comment(TransportModel):
    model_config = ConfigDict(extra="forbid")

    id: Identifier
    author: Author
    text: NoteText
    created_at: TimestampText

    @field_validator("text")
    @classmethod
    def has_text(cls, text: str) -> str:
        return nonblank(text)


class Selection(SelectionInput):
    """A selection as the kernel holds it, with the fields only the kernel writes.

    A selection read from a record written before marks had authors is the
    analyst's and has no comments. `acknowledged_at` is when the analyst
    acknowledged an agent's mark.
    """

    author: Author = ANALYST
    comments: Annotated[
        list[Comment], Field(max_length=MAX_COMMENTS, default_factory=list)
    ]
    previous_resolution: PreviousResolution | None = None
    acknowledged_at: TimestampText | None = None


class OutputCaptureImage(PngMetadata):
    status: Literal["available"]
    id: OutputImageId


OUTPUT_CAPTURE_IMAGE_ADAPTER = TypeAdapter(OutputCaptureImage)

SELECTION_ADAPTER = TypeAdapter(Selection)
