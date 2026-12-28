"""The shapes Lens takes and returns, as the Requests reference documents them.

`lens.requests` is a `Requests` and `lens.marks` a `Marks`. A mark's comments
are `Comment` values, its `target` a `Target`, and its author's color a
`MarkColor`. `lens.history()` returns JSON-safe `RecordedRequest`,
`RecordedEdit`, and `RecordedEvidence` rows, and `lens.check()` a list of
`Diagnostic`. A `Cell` is a cell ID or an object whose `id` is one, such as
`ctx.cells["Hbol"]`.
"""

from ._core.request import Cell, Comment, MarkColor, Marks, Requests, RevealStep
from ._core.types import (
    CodeTarget,
    Diagnostic,
    DomTarget,
    NotebookTarget,
    RecordedActor,
    RecordedChange,
    RecordedDelivery,
    RecordedEdit,
    RecordedEvidence,
    RecordedImage,
    RecordedPart,
    RecordedProposal,
    RecordedRequest,
    RecordedStanding,
    RecordedStatement,
    RecordedUndone,
    Target,
    TargetDescription,
)

__all__ = [
    "Cell",
    "CodeTarget",
    "Comment",
    "Diagnostic",
    "DomTarget",
    "MarkColor",
    "Marks",
    "NotebookTarget",
    "RecordedActor",
    "RecordedChange",
    "RecordedDelivery",
    "RecordedEdit",
    "RecordedEvidence",
    "RecordedImage",
    "RecordedPart",
    "RecordedProposal",
    "RecordedRequest",
    "RecordedStanding",
    "RecordedStatement",
    "RecordedUndone",
    "Requests",
    "RevealStep",
    "Target",
    "TargetDescription",
]
