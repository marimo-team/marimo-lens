from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys
from typing import Any, cast

import pytest
from marimo_lens import files
from marimo_lens.__main__ import main
from marimo_lens._adapters.files.notebook_file import NotebookFile
from marimo_lens._adapters.marimo_kernel.kernel import record_path_for
from marimo_lens.files import ChatRequest, Selection

from tests.contracts.reads import ReadsContract, Served
from tests.support.browser import BrowserLens
from tests.support.factories import png, requested, selection, snapshot_metadata
from tests.support.files import SALES, kernel_cells, start_kernel
from tests.support.kernel import FakeNotebook


@pytest.fixture
def path(tmp_path: pathlib.Path) -> pathlib.Path:
    notebook = tmp_path / "sales.py"
    notebook.write_text(SALES)
    return notebook


@pytest.fixture
def kernel(monkeypatch: pytest.MonkeyPatch, path: pathlib.Path) -> FakeNotebook:
    return start_kernel(monkeypatch, path)


def _calls(brief: str) -> tuple[str, list[str]]:
    """Split a brief into its body and the lines of its call menu."""

    body, _, menu = brief.partition("\n\nNext Lens calls:\n")
    return body, menu.splitlines()


def test_a_cell_named_in_a_selection_has_the_id_the_editor_gives_it(
    path: pathlib.Path,
) -> None:
    chart_id = kernel_cells(path)["revenue_chart"][0]

    by_name = files.read(path, Selection(cell="revenue_chart"))
    by_id = files.read(path, Selection(cell=chart_id))

    for lens in (by_name, by_id):
        [request] = lens.requests
        assert request.mark is not None
        assert request.mark.target == {"kind": "notebook", "cellIds": [chart_id]}
        assert request.cells == (chart_id,)
        assert lens.current == request


def test_a_file_lens_reads_as_a_lens_on_the_running_notebook(
    path: pathlib.Path, kernel: FakeNotebook
) -> None:
    cells = kernel_cells(path)
    net_id, chart_id = cells["net"][0], cells["revenue_chart"][0]
    lens = BrowserLens()
    request = lens.open_request("Keep refunds", cells=[net_id])
    kernel.set(net_id, "net = sales")
    lens.resolve(request, summary="Done.")
    path.write_text(SALES.replace("sales[sales.amount > 0]", "sales"))
    image = png()
    pointed = {
        **selection(
            selection_id="selection-live",
            note="Central looks off",
            output_cell_id=chart_id,
        ),
        # The widget describes a plain output by its cell's name.
        "description": {"label": "revenue_chart"},
    }
    lens.put(pointed, image=image)
    live_brief = lens.brief()
    live_history = lens.history(lens.current)
    live_images = [mark.image for mark in lens.marks]

    captured = files.read(
        path,
        {
            **pointed,
            "snapshot": snapshot_metadata(image, selection_id="selection-live"),
        },
        images={"selection-live": image},
    )
    described = files.read(
        path,
        Selection(
            cell="revenue_chart",
            note="Central looks off",
            at=(0.25, 0.75),
            dom_hint=pointed["domHint"],
            image=image,
            id="selection-live",
        ),
    )

    live_body, live_calls = _calls(live_brief)
    for from_file in (captured, described):
        file_body, file_calls = _calls(from_file.brief())
        assert "Earlier requests on these cells and upstream" in file_body
        assert "present on" in file_body
        assert f"`{chart_id}` (revenue_chart), lines " in file_body
        # A kernel holds no file positions, so only the file names cell lines,
        # and a cell the file context never ran reads as not run.
        assert "(revenue_chart), lines " in file_body
        assert (
            re.sub(r", lines \d+-\d+", "", file_body).replace(
                ": not run, read from the notebook file", ": idle"
            )
            == live_body
        )
        # A file Lens names no edit check, reveal, or resolve: it reads only.
        assert file_calls == [
            *(
                line.replace("with the names", "with its lines, the names")
                for line in live_calls
                if not line.startswith(("- lens.check()", "- lens.reveal("))
            ),
            (
                "- lens.text(): the code of the selected cells and the cells "
                "upstream, with what each defines and reads."
            ),
        ]
        assert [mark.image for mark in from_file.marks] == live_images
        assert from_file.history(from_file.current) == live_history


def test_a_selection_records_the_mark_note_hint_and_image(path: pathlib.Path) -> None:
    image = png(4, 3)

    lens = files.read(
        path,
        Selection(
            cell="revenue_chart",
            note="Central looks off",
            at=(0.25, 0.5, 0.5, 0.25),
            output="revenue",
            part="revenue-central",
            dom_hint={"tag": "path", "ariaLabel": "region: Central"},
            image=image,
        ),
    )

    [mark] = lens.marks
    brief = lens.brief()
    assert mark.label == "S1"
    assert mark.note == "Central looks off"
    assert mark.at == (0.25, 0.5, 0.5, 0.25)
    assert mark.output == "revenue"
    assert mark.part == "revenue-central"
    assert mark.dom_hint == {"tag": "path", "ariaLabel": "region: Central"}
    assert mark.description == {"label": "revenue_chart"}
    assert mark.image == image
    assert 'Part: a region on the output of its producing cell, "revenue_chart".' in (
        brief
    )
    assert 'Pointed element: `path` labeled "region: Central".' in brief
    assert (
        'Image: the analyst\'s view is in lens.requests["S1"].mark.image, '
        "where the analyst marked the box from pixel" in brief
    )
    text = lens.text()
    assert 'accessible label="region: Central"' in text
    assert "- Document:" not in text


def test_a_selection_without_a_mark_or_image_covers_the_output(
    path: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    image_file = tmp_path / "pointed.png"
    image_file.write_bytes(png())

    plain = files.read(path, Selection(cell="net"))
    point = files.read(path, Selection(cell="net", at=(0.4, 0.3), image=image_file))

    [plain_mark] = plain.marks
    [point_mark] = point.marks
    assert plain_mark.at == (0.0, 0.0, 1.0, 1.0)
    assert plain_mark.image is None
    assert "Image: none (pending)." in plain.brief()
    assert point_mark.at == (0.4, 0.3)
    assert point_mark.image == png()


def test_the_last_selection_is_the_current_request(path: pathlib.Path) -> None:
    lens = files.read(
        path,
        Selection(cell="net", note="Drop refunds"),
        Selection(cell="revenue_chart", note="Sort the bars"),
    )

    assert [request.label for request in lens.requests] == ["S1", "S2"]
    assert lens.current is not None
    assert lens.current.note == "Sort the bars"
    assert 'Other open requests:\n- S1 (selection) "Drop refunds"' in lens.brief()


def test_a_chat_request_opened_last_is_the_current_request(
    path: pathlib.Path,
) -> None:
    net_id = kernel_cells(path)["net"][0]

    lens = files.read(
        path,
        Selection(cell="revenue_chart", note="Central looks off"),
        ChatRequest("Why is Central so low?", cells=("net",)),
    )

    brief = lens.brief()
    assert lens.current is not None
    assert lens.current.id == "chat-2"
    assert lens.current.channel == "chat"
    assert lens.current.cells == (net_id,)
    assert "Part: none. A chat request points at no output." in brief
    assert "- S1 (selection)" in brief


def _save_run(path: pathlib.Path, *, raised: str) -> pathlib.Path:
    """Write the session file marimo saves after running every cell of `path`.

    marimo keys each cell by the `hash_code` of the code it ran and keeps
    its outputs in the session schema it publishes for external readers.
    """

    from marimo import __version__
    from marimo._ast.app import InternalApp
    from marimo._ast.load import load_app
    from marimo._schemas.session import (
        VERSION,
        Cell,
        DataOutput,
        ErrorOutput,
        NotebookSessionMetadata,
        NotebookSessionV1,
    )
    from marimo._session.state.serialize import get_session_cache_file
    from marimo._utils.code import hash_code

    app = load_app(str(path))
    assert app is not None
    session = NotebookSessionV1(
        version=VERSION,
        metadata=NotebookSessionMetadata(
            marimo_version=__version__, script_metadata_hash=None
        ),
        cells=[
            Cell(
                id=cell.cell_id,
                code_hash=hash_code(cell.code),
                outputs=[
                    ErrorOutput(
                        type="error",
                        ename="ZeroDivisionError",
                        evalue="division by zero",
                        traceback=[],
                    )
                    if cell.name == raised
                    else DataOutput(type="data", data={"text/plain": ""})
                ],
                console=[],
            )
            for cell in InternalApp(app).cell_manager.cell_data()
        ],
    )
    saved = get_session_cache_file(path)
    saved.parent.mkdir(parents=True)
    saved.write_text(json.dumps(session))
    return saved


def test_cells_read_as_the_last_run_marimo_saved_left_them(
    tmp_path: pathlib.Path,
) -> None:
    path = tmp_path / "sales.py"
    path.write_text(
        SALES.replace("sales = load()", "sales = [3, -1, 4]")
        .replace("sales[sales.amount > 0]", "[x for x in sales if x > 0]")
        .replace("    chart(net)", "    sum(net) / 0")
    )
    saved = _save_run(path, raised="revenue_chart")
    source = path.read_text()

    def states(code: str) -> dict[str, str]:
        path.write_text(code)
        return {
            cell: files.read(path, Selection(cell=cell))
            .brief()
            .split("Trace:\n- Cell ", 1)[1]
            .split("\n", 1)[0]
            .rsplit(": ", 1)[1]
            for cell in ("data", "net", "revenue_chart")
        }

    unread = dict.fromkeys(
        ("data", "net", "revenue_chart"), "not run, read from the notebook file"
    )
    assert states(source) == {"data": "idle", "net": "idle", "revenue_chart": "failed"}
    # marimo export session runs the notebook again after any of these.
    assert states(source.replace("x > 0", "x > 1")) == unread
    assert (
        states('# /// script\n# dependencies = ["polars"]\n# ///\n' + source) == unread
    )
    assert states(source) == {"data": "idle", "net": "idle", "revenue_chart": "failed"}
    saved.write_text(saved.read_text().replace('"version": "1"', '"version": "0"'))
    assert states(source) == unread
    saved.write_text("{}")
    assert states(source) == unread


def test_a_disabled_cell_reads_as_disabled(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "sales.py"
    path.write_text(
        SALES.replace("@app.cell\ndef net", "@app.cell(disabled=True)\ndef net")
    )

    disabled = files.read(path, Selection(cell="net")).brief()
    downstream = files.read(path, Selection(cell="revenue_chart")).brief()

    assert re.search(r"\(net\), lines \d+-\d+: disabled", disabled)
    assert re.search(r"\(revenue_chart\), lines \d+-\d+: disabled", downstream)


def test_labels_continue_after_the_record(
    path: pathlib.Path, kernel: FakeNotebook
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id=kernel_cells(path)["net"][0]))
    lens.resolve(lens.requests["selection-1"], summary="Done.")

    file_lens = files.read(path, Selection(cell="net"))

    assert file_lens.requests[0].label == "S2"


def test_a_record_path_reads_that_record(
    path: pathlib.Path, kernel: FakeNotebook, tmp_path: pathlib.Path
) -> None:
    lens = BrowserLens()
    lens.resolve(lens.open_request("Keep refunds"), summary="Done.")
    moved = tmp_path / "elsewhere.jsonl"
    record_path_for(path).rename(moved)

    beside = files.read(path)
    elsewhere = files.read(path, record=moved)

    assert beside.history() == []
    assert [row["note"] for row in requested(elsewhere.history())] == ["Keep refunds"]
    assert elsewhere.brief().endswith(
        "Next:\n- lens.history() lists every recorded request and whether "
        "its changes are still present in the code."
    )
    with pytest.raises(ValueError, match="No record file at"):
        files.read(path, record=tmp_path / "missing.jsonl")


@pytest.mark.parametrize(
    ("selections", "images", "message"),
    [
        ((Selection(cell="chart"),), None, "has no cell named 'chart'"),
        (
            (Selection(cell="net", at=(0.5, 0.5, 0.75, 0.1)),),
            None,
            "inside the output",
        ),
        ((Selection(cell="net", at=cast(Any, (0.5,))),), None, "at must be"),
        ((Selection(cell="net", dom_hint={"role": "img"}),), None, "domHint.tag"),
        (
            (Selection(cell="net", dom_hint={"tag": "path", "arialabel": "Central"}),),
            None,
            "A DOM hint has no 'arialabel'",
        ),
        ((selection(snapshot=snapshot_metadata(png())),), None, "Pass its PNG"),
        ((selection(),), {"selection-1": png()}, "needs status 'available'"),
        ((selection(),), {"selection-2": png()}, "images names 'selection-2'"),
        ((selection(), selection()), None, "share the id 'selection-1'"),
        (
            (selection(snapshot={**snapshot_metadata(png()), "status": "outdated"}),),
            {"selection-1": png()},
            "has an outdated image",
        ),
        (({"id": "selection-1"},), None, "is no valid Lens selection"),
        (
            (selection(output_cell_id="ZZZZ"),),
            None,
            "names cell 'ZZZZ', which sales.py does not hold",
        ),
        ((ChatRequest("  "),), None, "note must quote"),
        ((ChatRequest("Why?", cells=("chart",)),), None, "no cell named 'chart'"),
        (
            (selection(), ChatRequest("Why?", id="selection-1")),
            None,
            "share the id 'selection-1'",
        ),
    ],
)
def test_invalid_requests_say_what_to_change(
    path: pathlib.Path,
    selections: tuple[Any, ...],
    images: dict[str, bytes] | None,
    message: str,
) -> None:
    # The factory's placeholder cell stands for a cell the file holds.
    net_id = kernel_cells(path)["net"][0]
    given = [
        json.loads(json.dumps(item).replace('"cell-view"', json.dumps(net_id)))
        if isinstance(item, dict)
        else item
        for item in selections
    ]

    with pytest.raises(ValueError, match=message):
        files.read(path, *given, images=images)


@pytest.mark.parametrize(
    ("cells", "message"),
    [
        ("net", "sequence of cell names"),
        ({"net"}, "sequence of cell names"),
        ((["net"],), "as a string"),
    ],
)
def test_chat_request_cells_are_a_sequence_of_names(
    path: pathlib.Path, cells: Any, message: str
) -> None:
    with pytest.raises(TypeError, match=message):
        files.read(path, ChatRequest("Why?", cells=cells))


def test_a_file_marimo_cannot_load_is_refused(tmp_path: pathlib.Path) -> None:
    broken = tmp_path / "broken.py"
    broken.write_text("import marimo\napp = marimo.App(\n")

    with pytest.raises(ValueError, match="marimo cannot load"):
        files.read(broken)
    with pytest.raises(ValueError, match="marimo cannot load"):
        files.read(tmp_path / "missing.py")


def test_cli_prints_the_brief_for_a_cell(
    path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status = main(
        [
            "context",
            str(path),
            "--cell",
            "revenue_chart",
            "--note",
            "Central looks off",
            "--at",
            "0.4,0.3",
        ]
    )

    assert status == 0
    brief = capsys.readouterr().out
    assert brief.startswith(
        "# Request S1 (selection)\n\n"
        "An index of where to look. Read the code of the cells it names.\n\n"
        'Note: "Central looks off"'
    )
    assert "Part: a point on the output of its producing cell" in brief
    assert _calls(brief)[1] == [
        (
            "- `--format history` output: earlier requests on its cells and "
            "upstream, with each statement a change added or removed and "
            "where it is now."
        ),
        (
            "- `--format dataflow` output: every cell upstream of the request's "
            "cells, nearest first, with its lines, the names it defines and "
            "reads, and the cells that read it."
        ),
        (
            "- `--format text` output: the code of the selected cells and the "
            "cells upstream, with what each defines and reads."
        ),
    ]


SIGNATURES = """import marimo

app = marimo.App()


@app.cell
def sales():
    sales = [3, -1, 4]
    return (sales,)


@app.cell
def net(
    sales,
):
    net = [x for x in sales if x > 0]
    return (net,)


if __name__ == "__main__":
    app.run()
"""


def test_a_cell_with_a_signature_over_several_lines_keeps_its_own_lines(
    tmp_path: pathlib.Path,
) -> None:
    path = tmp_path / "sales.py"
    path.write_text(SIGNATURES)

    flow = files.read(path, Selection(cell="net")).dataflow()

    assert re.search(r"`\w+` \(net\), lines 12-17;", flow)
    assert re.search(r"`\w+` \(sales\), lines 6-9;", flow)


@pytest.mark.parametrize(
    "separator",
    [
        pytest.param("\u2028", id="line-separator"),
        pytest.param("\f", id="form-feed"),
        pytest.param("\x85", id="next-line"),
    ],
)
def test_a_character_python_reads_inside_a_line_moves_no_cell(
    tmp_path: pathlib.Path, separator: str
) -> None:
    path = tmp_path / "sales.py"
    path.write_text(
        SIGNATURES.replace("[3, -1, 4]", f'["a{separator}b"]'), encoding="utf-8"
    )

    flow = files.read(path, Selection(cell="net")).dataflow()

    assert re.search(r"`\w+` \(sales\), lines 6-9;", flow)
    assert re.search(r"`\w+` \(net\), lines 12-17;", flow)


def test_cli_names_the_image_file_and_carries_the_mark_as_json(
    path: pathlib.Path,
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    image_file = tmp_path / "pointed.png"
    image_file.write_bytes(png())
    monkeypatch.chdir(tmp_path)
    arguments = ["context", str(path), "--cell", "net", "--image", "pointed.png"]

    assert main(arguments) == 0
    brief = capsys.readouterr().out
    assert main([*arguments, "--at", "0.4,0.3", "--format", "json"]) == 0
    request = json.loads(capsys.readouterr().out)["request"]

    assert f"Image: the analyst's view is in `{image_file}`." in brief
    assert request["author"]["name"] == "Analyst"
    assert request["part"]["at"] == [0.4, 0.3]
    assert request["selection"]["snapshot"]["status"] == "available"
    assert request["comments"] == []


def test_cli_prints_text_history_and_the_cut_as_json(
    path: pathlib.Path, kernel: FakeNotebook, capsys: pytest.CaptureFixture[str]
) -> None:
    net_id = kernel_cells(path)["net"][0]
    lens = BrowserLens()
    lens.resolve(lens.open_request("Keep refunds", cells=[net_id]), summary="Done.")
    arguments = ["context", str(path), "--cell", "revenue_chart"]

    assert main([*arguments, "--format", "text"]) == 0
    text = capsys.readouterr().out
    assert main([*arguments, "--format", "history"]) == 0
    history = capsys.readouterr().out
    assert main([*arguments, "--format", "dataflow"]) == 0
    flow = capsys.readouterr().out
    assert main([*arguments, "--format", "json"]) == 0
    cut = json.loads(capsys.readouterr().out)

    assert "## Relevant cells" in text
    assert "Note: Keep refunds" in history
    assert f"`{net_id}` (net), lines " in flow
    assert [row["note"] for row in cut["earlier"]] == ["Keep refunds"]
    assert cut["request"]["label"] == "S1"
    assert cut["request"]["note"] == ""
    assert cut["request"]["selection"]["snapshot"]["status"] == "pending"
    names = {cell["id"]: cell["name"] for cell in cut["cells"]}
    assert [names[step["id"]] for step in cut["dataflow"]][:2] == [
        "revenue_chart",
        "net",
    ]


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--record", "nope.jsonl"], "nope.jsonl: No record file here. Leave out"),
        (["--at", "0.4"], "--at: use X,Y for a point"),
        (["--at", "5,5"], "--at: use X,Y for a point"),
        (["--dom-hint", '{"foo": 1}'], "A DOM hint has no 'foo'."),
    ],
)
def test_cli_says_what_to_change_in_its_own_options(
    path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
    arguments: list[str],
    message: str,
) -> None:
    try:
        code = main(["context", str(path), "--cell", "net", *arguments])
    except SystemExit as refused:
        code = refused.code

    said = capsys.readouterr().err
    assert code == 2
    assert message in said
    for python in ("record=", "dom_hint", "(x, y)", "(0.4,)"):
        assert python not in said


def test_cli_reports_an_unknown_cell(
    path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["context", str(path), "--cell", "chart"]) == 2
    error = capsys.readouterr().err
    assert "has no cell named 'chart'" in error
    assert "(revenue_chart)" in error


def test_a_cell_that_does_not_parse_stays_in_the_notebook(
    tmp_path: pathlib.Path,
) -> None:
    path = tmp_path / "broken_cell.py"
    path.write_text(
        SALES.replace(
            "@app.cell\ndef net(sales):",
            'app._unparsable_cell(\n    r"""\n    total = (\n    """,\n    name="_",\n)\n\n\n'
            "@app.cell\ndef net(sales):",
        )
    )

    broken_id = kernel_cells(path)["_"][0]

    chart = files.read(path, Selection(cell="revenue_chart"))
    broken = files.read(path, Selection(cell=broken_id))

    assert "### Cell" in chart.text()
    assert re.search(rf"- Cell `{broken_id}`, lines \d+-\d+: stale", broken.brief())


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ([], "required: --cell"),
        (["--cell", "net", "--all"], "use it with --format history"),
    ],
)
def test_cli_refuses_arguments_that_name_no_context(
    path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
    arguments: list[str],
    message: str,
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["context", str(path), *arguments])

    assert exit_info.value.code == 2
    assert message in capsys.readouterr().err


def test_cli_says_when_no_earlier_request_touched_the_cells(
    path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["context", str(path), "--cell", "net", "--format", "history"]) == 0
    assert (
        capsys.readouterr().out == "No earlier requests on these cells or upstream.\n"
    )


def test_cli_history_all_lists_requests_outside_the_cells(
    path: pathlib.Path, kernel: FakeNotebook, capsys: pytest.CaptureFixture[str]
) -> None:
    cells = kernel_cells(path)
    lens = BrowserLens()
    for note, name in [("Load sales", "data"), ("Keep refunds", "net")]:
        lens.resolve(lens.open_request(note, cells=[cells[name][0]]), summary="Done.")
    arguments = ["context", str(path), "--cell", "data", "--format", "history"]

    assert main(arguments) == 0
    scoped = capsys.readouterr().out
    assert main([*arguments, "--all"]) == 0
    every = capsys.readouterr().out

    assert "Note: Load sales" in scoped
    assert "Note: Keep refunds" not in scoped
    assert "1 other recorded request changed only cells outside" in scoped
    assert "Note: Load sales" in every
    assert "Note: Keep refunds" in every
    assert "other recorded" not in every


def test_cli_history_shows_each_statement_a_change_added_or_removed(
    path: pathlib.Path, kernel: FakeNotebook, capsys: pytest.CaptureFixture[str]
) -> None:
    net_id = kernel_cells(path)["net"][0]
    lens = BrowserLens()
    request = lens.open_request("Drop refunds", cells=[net_id])
    refunds = 'net = sales[(sales.amount > 0) & (sales.kind != "refund")]'
    kernel.set(net_id, refunds)
    path.write_text(path.read_text().replace("net = sales[sales.amount > 0]", refunds))
    lens.resolve(request, summary="Done.")

    assert main(["context", str(path), "--cell", "net", "--format", "history"]) == 0
    present = capsys.readouterr().out
    kernel.set(net_id, "net = sales[sales.amount > 0]")
    path.write_text(path.read_text().replace(refunds, "net = sales[sales.amount > 0]"))
    assert main(["context", str(path), "--cell", "net", "--format", "history"]) == 0
    removed = capsys.readouterr().out

    assert (
        f"- present on `{net_id}` (net)\n"
        "  - added, now present: "
        "`net = sales[(sales.amount > 0) & (sales.kind != 'refund')]`\n"
        "  - removed, now absent: `net = sales[sales.amount > 0]`"
    ) in present
    [edit] = [row for row in lens.history() if row["channel"] == "edit"]
    at = edit["at"][:16].replace("T", " ")
    assert f"## {edit['id']} (an unrequested edit at {at})" in removed
    assert (
        f"- removed on `{net_id}` (net) by an unrequested edit at {at}\n"
        "  - added, now missing: "
        "`net = sales[(sales.amount > 0) & (sales.kind != 'refund')]`\n"
        "  - removed, now restored: `net = sales[sales.amount > 0]`"
    ) in removed


def test_dataflow_lays_out_upstream_cells_nearest_first_by_their_lines(
    tmp_path: pathlib.Path,
) -> None:
    path = tmp_path / "sales.py"
    path.write_text(
        SALES.replace(
            "@app.cell\ndef revenue_chart",
            "@app.cell\ndef table(sales):\n    sales\n    return\n\n\n"
            "@app.cell\ndef revenue_chart",
        )
    )
    source = path.read_text().splitlines()

    flow = files.read(path, Selection(cell="revenue_chart")).dataflow()

    steps = flow.split("\n\n")[2:]
    assert steps[0].startswith("The request's cells:\n- `")
    assert "(revenue_chart)" in steps[0]
    assert steps[1].startswith("1 step upstream:\n- ")
    assert "(net)" in steps[1] and "reads `sales`" in steps[1]
    assert steps[2].startswith("2 steps upstream:\n- ")
    assert "(data)" in steps[2] and "also read by 1 other cell" in steps[2]
    assert steps[3].startswith("Cells outside this list that read it:\n- ")
    assert "(table)" in steps[3]
    located = re.search(r"\(net\), lines (\d+)-(\d+)", flow)
    assert located is not None
    first, last = map(int, located.groups())
    assert source[first - 1 : last] == [
        "@app.cell",
        "def net(sales):",
        "    net = sales[sales.amount > 0]",
        "    return (net,)",
    ]


class TestNotebookFileReadsContract(ReadsContract):
    @pytest.fixture
    def served(self, tmp_path: pathlib.Path) -> Served:
        path = tmp_path / "sales.py"
        path.write_text(SALES)
        return NotebookFile(path), {
            cell_id: code for cell_id, code in kernel_cells(path).values()
        }


def test_cli_history_of_cells_whose_requests_are_older_than_the_newest_256(
    path: pathlib.Path, kernel: FakeNotebook, capsys: pytest.CaptureFixture[str]
) -> None:
    cells = kernel_cells(path)
    lens = BrowserLens()
    lens.resolve(
        lens.open_request("Load sales", cells=[cells["data"][0]]), summary="Loaded."
    )
    for index in range(257):
        lens.resolve(
            lens.open_request(f"Keep refunds {index}", cells=[cells["net"][0]]),
            summary="Kept.",
        )
    arguments = ["context", str(path), "--cell", "data", "--format", "history"]

    assert main(arguments) == 0
    scoped = capsys.readouterr().out
    assert main([*arguments, "--all"]) == 0
    every = capsys.readouterr().out

    assert "Note: Load sales" in scoped
    assert "At least 256 other recorded requests changed only cells outside" in scoped
    assert "`--format history --all` lists the newest 256." in scoped
    assert "Note: Load sales" not in every
    assert every.count("\nNote: Keep refunds") == 256
    assert every.rstrip().endswith(
        "History lists the newest 256 recorded requests and edits."
    )


def test_cli_help_states_the_history_read_limit(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit):
        main(["context", "--help"])

    help_text = " ".join(capsys.readouterr().out.split())
    assert "at most the newest 256" in help_text


def test_the_command_prints_any_note_to_a_pipe_with_a_code_page(
    path: pathlib.Path,
) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "marimo_lens",
            "context",
            str(path),
            "--cell",
            "revenue_chart",
            "--note",
            "Miért ilyen alacsony? 売上",
        ],
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        check=False,
    )

    assert result.returncode == 0, result.stderr.decode()
    assert "Miért ilyen alacsony? 売上" in result.stdout.decode("utf-8")
