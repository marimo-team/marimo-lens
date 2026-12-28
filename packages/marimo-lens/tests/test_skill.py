from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from textwrap import indent
from types import SimpleNamespace
from typing import Any, cast

import marimo._code_mode as code_mode
import marimo_lens
import pytest
from marimo_lens import LensError, Request

from tests.support.browser import BrowserLens
from tests.support.factories import marimo_mime, png, requested, selection
from tests.support.files import SALES
from tests.support.kernel import FakeNotebook

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
SKILL = "skills/marimo-lens/SKILL.md"
WORKFLOW = "skills/marimo-lens/references/workflow.md"
SELECTIONS = "skills/marimo-lens/references/selections.md"
START = "## Start: request, brief, and code together"
OPEN_REQUEST = 'request = lens.open_request("<the analyst\'s message, quoted>")'


def test_every_skill_file_reads_the_same_in_any_code_page() -> None:
    # Agents call `read_text()` on these files, which takes the code page on Windows.
    skill = REPOSITORY_ROOT / "skills" / "marimo-lens"

    assert [
        path.name for path in skill.rglob("*.md") if not path.read_bytes().isascii()
    ] == []


def _code_mode_cells() -> list[SimpleNamespace]:
    return [
        SimpleNamespace(
            id="cell-data", name="data", status="idle", code="sales = load()"
        ),
        SimpleNamespace(
            id="cell-chart", name="chart", status="idle", code="chart(net)"
        ),
    ]


def _sent(lens: BrowserLens, event_type: str) -> list[dict[str, Any]]:
    return [
        content for content, _buffers in lens.sent if content.get("type") == event_type
    ]


def test_start_opens_a_chat_request_and_prints_its_brief_and_the_notebook_outline(
    monkeypatch: pytest.MonkeyPatch,
    notebook: FakeNotebook,
    capsys: pytest.CaptureFixture[str],
) -> None:
    lens = BrowserLens()
    monkeypatch.setattr(
        code_mode, "get_context", lambda: SimpleNamespace(cells=_code_mode_cells())
    )
    namespace: dict[str, Any] = {}

    exec(_python_block(SKILL, START), namespace)  # noqa: S102 - Exercise the skill.

    request = namespace["request"]
    assert [(item.channel, item.note) for item in lens.requests] == [
        ("chat", "<the analyst's message, quoted>")
    ]
    assert capsys.readouterr().out == (
        f"{request!r}\n{lens.brief(request)}\n"
        "cell-data data idle ['sales = load()']\n"
        "cell-chart chart idle ['chart(net)']\n"
    )
    lens.close()


def test_start_reads_the_current_selection_and_its_producing_cells(
    monkeypatch: pytest.MonkeyPatch,
    notebook: FakeNotebook,
    capsys: pytest.CaptureFixture[str],
) -> None:
    lens = BrowserLens()
    lens.put(selection(note="Central looks off", output_cell_id="cell-chart"))
    chart = SimpleNamespace(
        id="cell-chart", status="idle", errors=[], code="chart(net)"
    )
    monkeypatch.setattr(
        code_mode, "get_context", lambda: SimpleNamespace(cells={"cell-chart": chart})
    )
    code = _python_block(SKILL, START).replace(OPEN_REQUEST, "request = lens.current")

    exec(code, {})  # noqa: S102 - Exercise the documented selection variant.

    [current] = lens.requests
    assert capsys.readouterr().out == (
        f"{current!r}\n{lens.brief(current)}\ncell-chart\nidle\n[]\nchart(net)\n"
    )
    lens.close()


def test_start_on_a_dom_selection_without_producers_skips_the_notebook_inventory(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    FakeNotebook(monkeypatch, tmp_path / "report.py", {"unrelated": "value = 1"})
    lens = BrowserLens(dom_selector="#report")
    lens.put(
        selection(
            note="Check the heading",
            target={
                "kind": "dom",
                "cellIds": [],
                "sources": [],
                "documentId": "document-1",
                "documentPath": "/",
                "domSelector": "#report",
            },
        )
    )
    ctx = SimpleNamespace(
        cells=[
            SimpleNamespace(
                id="unrelated", name="outside", status="idle", code="value = 1"
            )
        ]
    )
    monkeypatch.setattr(code_mode, "get_context", lambda: ctx)
    code = _python_block(SKILL, START).replace(OPEN_REQUEST, "request = lens.current")
    namespace: dict[str, Any] = {}

    exec(code, namespace)  # noqa: S102 - Exercise the documented selection variant.

    request = namespace["request"]
    assert (request.label, request.channel, request.cells) == ("S1", "selection", ())
    assert request.mark.target["domSelector"] == "#report"
    assert "unrelated" not in capsys.readouterr().out
    lens.close()


def test_start_exports_the_selection_s_image(
    monkeypatch: pytest.MonkeyPatch,
    notebook: FakeNotebook,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    lens = BrowserLens()
    data = png()
    lens.put(selection(output_cell_id="cell-chart"), image=data)
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    namespace: dict[str, Any] = {}

    exec(_python_block(SKILL, START, index=1), namespace)  # noqa: S102 - Exercise the skill.

    [path] = capsys.readouterr().out.splitlines()
    assert Path(path).read_bytes() == data
    # marimo's chat hands the model a call's last value when it displays as PNG.
    assert marimo_mime(namespace["request"].mark.image)[0] == "image/png"
    lens.close()


def test_primary_skill_edits_the_inspected_body_and_queues_its_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, ...]] = []
    ctx = SimpleNamespace(
        edit_cell=lambda cell_id, body: calls.append(("edit", cell_id, body)),
        run_cell=lambda cell_id: calls.append(("run", cell_id)),
    )

    @asynccontextmanager
    async def get_context() -> AsyncGenerator[SimpleNamespace, None]:
        yield ctx

    monkeypatch.setattr(code_mode, "get_context", get_context)
    namespace: dict[str, Any] = {}
    code = _python_block(SKILL, "## Inspect and edit")
    exec(  # noqa: S102 - Exercise the repository-owned skill example.
        "async def run():\n" + indent(code, "    "), namespace
    )

    asyncio.run(namespace["run"]())

    assert calls == [
        ("edit", "Hbol", "revenue = sales[sales.kind != 'refund'].sum()"),
        ("run", "Hbol"),
    ]


def test_primary_skill_captures_visual_verification_through_the_host(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[tuple[str, str]] = []

    async def screenshot(cell_id: str, *, save_to: str) -> bytes:
        calls.append((cell_id, save_to))
        return b"cell-png"

    ctx = SimpleNamespace(
        cells={"Hbol": SimpleNamespace(id="Hbol", status="idle", errors=[])},
        screenshot=screenshot,
    )
    monkeypatch.setattr(code_mode, "get_context", lambda: ctx)
    code = _python_block(SKILL, "## Verify visual edits")
    namespace: dict[str, Any] = {}
    exec(  # noqa: S102 - Exercise the host screenshot recipe.
        "async def run():\n" + indent(code, "    "), namespace
    )
    asyncio.run(namespace["run"]())

    assert calls == [("Hbol", "/tmp/lens-output.png")]
    assert capsys.readouterr().out.strip() == "/tmp/lens-output.png"


@pytest.mark.parametrize(
    ("status", "errors", "warning_cell", "warning_request", "blocked"),
    [
        pytest.param("idle", [], "Badx", "selection-other", False, id="unrelated"),
        pytest.param("idle", [], "Hbol", "selection-other", True, id="on-cell"),
        pytest.param("idle", [], "Badx", "chat-...", True, id="on-request"),
        pytest.param("idle", [], None, None, True, id="unplaced"),
        pytest.param("running", [], "Badx", "selection-other", False, id="running"),
        pytest.param(
            "idle",
            ["Invalid revenue input"],
            "Badx",
            "selection-other",
            False,
            id="errors",
        ),
    ],
)
def test_finish_checks_reveals_and_resolves_the_request(
    monkeypatch: pytest.MonkeyPatch,
    status: str,
    errors: list[str],
    warning_cell: str | None,
    warning_request: str | None,
    blocked: bool,
) -> None:
    calls: list[tuple[str, object, dict[str, object]]] = []
    cell = SimpleNamespace(id="Hbol", status=status, errors=errors)
    request = Request(
        id="chat-...",
        channel="chat",
        label=None,
        note="Leave refunds out of revenue",
        author=None,
        cells=("Hbol",),
        etags={},
        opened_at="2026-10-30T10:00:00+00:00",
        opening="e-0000000000000001",
    )

    def check() -> list[dict[str, object]]:
        calls.append(("check", None, {}))
        return [
            {
                "code": "LV002",
                "severity": "warning",
                "cellId": warning_cell,
                "requestId": warning_request,
            }
        ]

    lens = SimpleNamespace(
        requests={"S1": request},
        check=check,
        reveal=lambda target, **kwargs: calls.append(("reveal", target, kwargs)),
        resolve=lambda *requests, **kwargs: calls.append(("resolve", requests, kwargs)),
    )
    monkeypatch.setattr(
        code_mode, "get_context", lambda: SimpleNamespace(cells={"Hbol": cell})
    )
    monkeypatch.setattr(marimo_lens, "connect", lambda: lens)
    code = _python_block(SKILL, "## Finish: verify, reveal, resolve")

    if status != "idle" or errors:
        with pytest.raises(AssertionError):
            exec(code, {})  # noqa: S102 - Exercise the repository-owned skill example.
        assert calls == []
        return
    if blocked:
        with pytest.raises(RuntimeError, match="Review Lens warnings before resolving"):
            exec(code, {})  # noqa: S102 - Exercise the repository-owned skill example.
        assert calls == [("check", None, {})]
        return

    exec(code, {})  # noqa: S102 - Exercise the repository-owned skill example.

    checked, (_, target, reveal_kwargs), (_, resolved, resolve_kwargs) = calls
    assert checked == ("check", None, {})
    assert target is cell
    assert reveal_kwargs["duration_ms"] == 4_000
    assert reveal_kwargs["label"] and reveal_kwargs["message"]
    assert resolved == ("S1",)
    assert resolve_kwargs["summary"]


def test_marks_look_at_the_output_before_marking_it(
    monkeypatch: pytest.MonkeyPatch, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    monkeypatch.setattr(
        code_mode,
        "get_context",
        lambda: SimpleNamespace(cells={"chart": SimpleNamespace(id="cell-chart")}),
    )
    look = _python_block(SELECTIONS, "#### Mark a place you can verify")

    with pytest.raises(LensError, match="capture_pending: .*'cell-chart'"):
        exec(look, {})  # noqa: S102 - Exercise the skill.
    lens.close()


def test_marks_point_back_at_text_an_output_and_the_selection(
    monkeypatch: pytest.MonkeyPatch, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart", note="Why is Central low?"))
    cells = {
        "chart": SimpleNamespace(id="cell-chart"),
        "regions": SimpleNamespace(id="cell-net"),
    }
    monkeypatch.setattr(code_mode, "get_context", lambda: SimpleNamespace(cells=cells))

    # The skill names its author with placeholders an agent fills in.
    code = _python_block(SKILL, "## Point back with marks").replace(
        '"<your name>"', '"Claude"'
    )
    exec(code, {})  # noqa: S102 - Exercise the skill.

    claude = marimo_lens.Author("Claude")
    analyst, west, rule = lens.marks
    assert [(mark.author, mark.cells, mark.text, mark.at) for mark in (west, rule)] == [
        (claude, ("cell-net",), "West", (0.0, 0.0, 1.0, 1.0)),
        (claude, ("cell-chart",), None, (0.0, 0.0, 1.0, 1.0)),
    ]
    assert [(comment.author, comment.text) for comment in analyst.comments] == [
        (claude, "Refunds tripled in June to August.")
    ]
    assert [request.label for request in lens.requests] == ["S1"]
    lens.close()


def test_tour_reveals_a_trail_of_labeled_cells(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    FakeNotebook(
        monkeypatch,
        tmp_path / "tour.py",
        {"Hbol": "revenue = load()", "lEQa": "chart(revenue)"},
    )
    lens = BrowserLens()

    exec(_python_block(SKILL, "## Notebook tours"), {})  # noqa: S102 - Exercise the skill.

    [trail] = _sent(lens, "attention.reveal")
    steps = trail["payload"]["steps"]
    assert [step["address"] for step in steps] == [
        {"kind": "cell", "cellId": "Hbol"},
        {"kind": "cell", "cellId": "lEQa"},
    ]
    assert all(step["label"] and step["message"] for step in steps)
    assert trail["payload"].get("durationMs") is None
    lens.close()


@pytest.mark.parametrize("ready", [False, True])
def test_workflow_captures_a_cell_image_across_two_calls(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    ready: bool,
) -> None:
    calls: list[object] = []

    def cell_image(cell: object) -> bytes:
        calls.append(cell)
        if not ready:
            raise LensError("capture_pending", "The browser is capturing the cell.")
        return b"cell-png"

    monkeypatch.setattr(
        marimo_lens, "connect", lambda: SimpleNamespace(cell_image=cell_image)
    )
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    block = _python_block(WORKFLOW, "## Capture a current cell image")

    if ready:
        exec(block, {})  # noqa: S102 - Exercise the reference.
        output = capsys.readouterr().out.strip()
        assert Path(output).parent == tmp_path
        assert Path(output).read_bytes() == b"cell-png"
    else:
        with pytest.raises(LensError, match="capture_pending"):
            exec(block, {})  # noqa: S102 - Exercise the reference.
        assert list(tmp_path.iterdir()) == []
    assert calls == ["BYtC"]


def test_workflow_reveals_and_resolves_one_selection(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="selection-1", output_cell_id="cell-chart"))
    lens.put(
        selection(selection_id="selection-2", label="S2", output_cell_id="cell-chart")
    )

    lens.brief("S2")

    exec(_python_block(WORKFLOW, "## Present and resolve"), {})  # noqa: S102 - Exercise the reference.

    [trail] = _sent(lens, "attention.reveal")
    [step] = trail["payload"]["steps"]
    [reply] = lens.synced_requests()
    assert step["address"]["selectionId"] == "selection-2"
    assert step["label"] and step["message"]
    assert reply["id"] == "selection-2"
    assert reply["state"] == "replied"
    assert reply["receipt"] == {"cellId": "cell-chart"}
    [recorded] = requested(lens.history())
    assert recorded["state"] == "replied"
    assert reply["summary"]
    assert reply["summary"] == recorded["summary"]
    assert recorded["resolvedBy"] == {
        "kind": "agent",
        "source": "name",
        "id": "<your name>",
        "name": "<your name>",
    }
    assert [request.label for request in lens.requests] == ["S1"]
    lens.close()


def test_selections_reference_lists_this_notebooks_open_selections(
    notebook: FakeNotebook, capsys: pytest.CaptureFixture[str]
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    lens.put(
        selection(
            selection_id="selection-2",
            label="S2",
            note="Check the second mark",
            output_cell_id="cell-net",
        )
    )
    lens.open_request("Why is revenue low?")

    exec(_python_block(SELECTIONS, "### Selections in other notebooks"), {})  # noqa: S102 - Exercise the reference.

    assert json.loads(capsys.readouterr().out) == [
        {"label": "S1", "note": "", "cells": ["cell-chart"]},
        {"label": "S2", "note": "Check the second mark", "cells": ["cell-net"]},
    ]
    lens.close()


def test_address_mode_builds_a_workset_of_every_open_selection(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"), image=png())
    lens.put(
        selection(selection_id="selection-2", label="S2", output_cell_id="cell-net")
    )
    lens.open_request("Why is revenue low?")
    namespace: dict[str, Any] = {"lens": lens}

    exec(_python_block(SELECTIONS, "### Address every open selection"), namespace)  # noqa: S102 - Exercise the reference.

    workset = cast(list[Request], namespace["address_workset"])
    assert [
        (request.label, request.mark is not None and request.mark.image is not None)
        for request in workset
    ] == [
        ("S1", True),
        ("S2", False),
    ]
    lens.close()


def test_pair_reference_heredoc_prints_the_open_requests(
    notebook: FakeNotebook, capsys: pytest.CaptureFixture[str]
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    text = (REPOSITORY_ROOT / "skills/marimo-lens/references/setup.md").read_text()
    section = text.split("## Run Lens through marimo pair\n", maxsplit=1)[1]
    match = re.search(
        r"```bash\nmarimo pair execute .*?<<'PY'\n(.*?)\nPY\n```", section, re.DOTALL
    )
    assert match is not None

    exec(match.group(1), {})  # noqa: S102 - Exercise the repository-owned reference example.

    assert capsys.readouterr().out == f"{lens.requests!r}\n"
    lens.close()


def test_notebook_files_reference_reads_a_selection_on_a_notebook_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "analysis.py").write_text(SALES)
    monkeypatch.chdir(tmp_path)

    exec(  # noqa: S102 - Exercise the repository-owned reference example.
        _python_block(
            "skills/marimo-lens/references/notebook-files.md",
            "# Read Lens requests from a notebook file",
        ),
        {},
    )

    brief, history = capsys.readouterr().out.rstrip("\n").rsplit("\n", maxsplit=1)
    assert brief.startswith("# Request S1 (selection)\n")
    assert 'Note: "Central looks off"' in brief
    assert history == "[]"


def _python_block(relative_path: str, heading: str, *, index: int = 0) -> str:
    text = (REPOSITORY_ROOT / relative_path).read_text()
    section = text.split(f"{heading}\n", maxsplit=1)[1]
    blocks = re.findall(r"```python\n(.*?)\n```", section, flags=re.DOTALL)
    assert len(blocks) > index
    return blocks[index]
