"""The public surface is a decision: growing it changes this file."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from importlib import import_module

import marimo_lens
import pytest
from marimo_lens import evaluation, files

MAX_CAPABILITY_HELP = 10_000


def _parameters(function: Callable[..., object]) -> str:
    # Annotations stay out of the comparison, so the pinned contract is each
    # parameter's name, kind, and default.
    signature = inspect.signature(function)
    return str(
        signature.replace(
            parameters=[
                parameter.replace(annotation=inspect.Parameter.empty)
                for parameter in signature.parameters.values()
            ],
            return_annotation=inspect.Signature.empty,
        )
    )


def _public_members(cls: type) -> dict[str, str]:
    members = {}
    for name in dir(cls):
        if name.startswith("_"):
            continue
        owners = [owner for owner in cls.__mro__ if name in vars(owner)]
        if not owners[0].__module__.startswith("marimo_lens"):
            continue
        value = inspect.getattr_static(cls, name)
        members[name] = (
            "property"
            if isinstance(value, property)
            else _parameters(getattr(cls, name))
        )
    return members


def test_package_exports() -> None:
    assert marimo_lens.__all__ == [
        "Author",
        "Lens",
        "LensError",
        "Mark",
        "Request",
        "__version__",
        "add_lens_cell",
        "automatic_lens",
        "connect",
        "files",
        "mount",
        "mounted",
        "skill",
        "types",
    ]


def test_files_exports() -> None:
    assert files.__all__ == ["ChatRequest", "FileLens", "Selection", "read", "resolve"]


def test_evaluation_exports() -> None:
    assert evaluation.__all__ == [
        "BriefSection",
        "Cut",
        "Policy",
        "cut",
        "render_brief",
    ]


def test_types_exports() -> None:
    assert marimo_lens.types.__all__ == [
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


@pytest.mark.parametrize(
    ("function", "parameters"),
    [
        (marimo_lens.connect, "()"),
        (marimo_lens.mount, "()"),
        (marimo_lens.mounted, "()"),
        (marimo_lens.add_lens_cell, "(ctx)"),
        (marimo_lens.skill, "()"),
        (marimo_lens.automatic_lens, "()"),
        (files.read, "(notebook, *requests, images=None, record=None)"),
        (
            files.resolve,
            (
                "(before, after, request, *, record=None, resolved_at, summary, "
                "opened_at=None, author=None)"
            ),
        ),
        (
            files.Selection,
            "(cell, note='', at=None, output=None, part=None, dom_hint=None, image=None, id=None)",
        ),
        (files.ChatRequest, "(note, cells=(), id=None, requester=None)"),
        (evaluation.cut, "(lens, request=None)"),
        (evaluation.render_brief, "(cut, policy=None)"),
        (marimo_lens.Author, "(name, color=None, kind='agent')"),
    ],
    ids=lambda value: getattr(value, "__qualname__", None),
)
def test_callable_parameters(function: Callable[..., object], parameters: str) -> None:
    assert _parameters(function) == parameters


READS = {
    "brief": "(self, request=None)",
    "check": "(self)",
    "current": "property",
    "dataflow": "(self, request=None)",
    "history": "(self, target=None, *, evidence=False)",
    "marks": "property",
    "requests": "property",
    "text": "(self)",
}


def test_lens_members() -> None:
    assert _public_members(marimo_lens.Lens) == {
        **READS,
        "cell_image": "(self, cell, *, view=None)",
        "close": "(self)",
        "comment": "(self, target, text, *, author=None)",
        "dom_selector": "property",
        "mark": "(self, cell, note, *, text=None, at=None, author=None, view=None)",
        "open_request": "(self, note, cells=(), *, requester=None)",
        "record": "property",
        "resolve": "(self, *requests, summary, author=None, undoes=())",
        "propose_standing": "(self, request, standing, *, quote, author=None)",
        "reveal": "(self, target, *, duration_ms=4000, label=None, message=None)",
        "unmark": "(self, mark)",
    }


def test_code_cannot_construct_a_lens() -> None:
    with pytest.raises(TypeError, match=r"marimo_lens\.mount\(\)"):
        marimo_lens.Lens()


def test_file_lens_members() -> None:
    assert _public_members(files.FileLens) == READS


def test_capability_help_is_the_summary_and_the_core_skill() -> None:
    capability = import_module("marimo_lens._capability")
    briefing = capability.__doc__

    assert briefing is not None
    summary, body = briefing.split("\n\n", maxsplit=1)
    assert summary.startswith("The analyst's requests and what earlier ones changed.")
    assert body.strip() == marimo_lens.skill().body.strip()
    assert len(briefing) <= MAX_CAPABILITY_HELP
