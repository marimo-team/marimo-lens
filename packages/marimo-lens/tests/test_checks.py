from __future__ import annotations

import json
import pathlib
import sys
import textwrap

import pytest
from marimo_lens.__main__ import main
from marimo_lens._adapters.ids import random_ids
from marimo_lens._core.identity import named_person
from marimo_lens._core.record.lines import (
    STANDING_SCHEMA,
    StandingLine,
    event_id,
    serialize_line,
)
from marimo_lens.types import Diagnostic

from tests.support.browser import BrowserLens
from tests.support.factories import selection
from tests.support.kernel import SALES, FakeNotebook


def _codes(diagnostics: list[Diagnostic]) -> list[str]:
    return [diagnostic["code"] for diagnostic in diagnostics]


def _dom_selection(
    selector: str | None, cell_id: str = "cell-net"
) -> dict[str, object]:
    return selection(
        target={
            "kind": "dom",
            "cellIds": [cell_id],
            "sources": [{"cellId": cell_id, "selector": selector}],
            "documentId": "document-1",
            "documentPath": "/",
            "domSelector": "#report",
        }
    )


def test_a_clean_notebook_has_no_diagnostics(notebook: FakeNotebook) -> None:
    lens = BrowserLens(dom_selector="#report")
    lens.put(_dom_selection("net.total"))
    notebook.set("cell-net", "net = sales[sales.amount >= 0]")
    lens.resolve(lens.requests["selection-1"], summary="Done.")
    lens.put(selection(selection_id="s2", label="S2", output_cell_id="cell-chart"))

    assert lens.check() == []


def test_lv001_flags_a_selected_output_from_a_stale_cell(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.mark("cell-chart", stale=True)

    [diagnostic] = lens.check()

    assert {key: value for key, value in diagnostic.items() if key != "message"} == {
        "code": "LV001",
        "name": "stale-output",
        "severity": "warning",
        "cellId": "cell-chart",
        "requestId": "selection-1",
    }
    assert "S1" in diagnostic["message"] and "stale" in diagnostic["message"]


INTRO = 'mo.md("""\n## Sales\n\nNet sales by month, refunds left out.\n""")'


def test_lv001_reads_a_markdown_output_marimo_rendered_at_startup_as_current(
    notebook: FakeNotebook,
) -> None:
    notebook.set("cell-mo", "import marimo as mo")
    notebook.render_markdown("cell-intro", INTRO)
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-intro"))

    assert lens.check() == []


def test_lv001_flags_a_selected_output_whose_cell_was_edited_since_it_ran(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.type("cell-chart", "chart(net, title='Net')")

    assert _codes(lens.check()) == ["LV001", "LV003"]


def test_lv002_flags_a_selected_output_from_a_failed_cell(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.mark("cell-chart", run_result_status="exception")

    assert _codes(lens.check()) == ["LV002"]


def test_lv003_reports_a_cell_that_changed_after_the_selection(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.set("cell-chart", "chart(net, title='Net revenue')")

    [diagnostic] = lens.check()

    assert (diagnostic["code"], diagnostic["severity"]) == ("LV003", "info")
    assert diagnostic["cellId"] == "cell-chart"


def test_lt001_flags_a_source_cell_that_is_gone(notebook: FakeNotebook) -> None:
    lens = BrowserLens(dom_selector="#report")
    lens.put(_dom_selection("net"))
    notebook.delete("cell-net")

    assert _codes(lens.check()) == ["LT001"]


def test_lt001_waits_for_a_source_cell_lens_cannot_read(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens(dom_selector="#report")
    lens.put(_dom_selection("net"))
    notebook.set("cell-net", "net = sales[")
    lens.brief()

    assert "LT001" not in _codes(lens.check())


def test_lt002_skips_a_source_cell_that_does_not_parse(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens(dom_selector="#report")
    lens.put(_dom_selection("net"))
    notebook.set("cell-net", "net = sales[")

    assert "LT002" not in _codes(lens.check())


def test_lt002_flags_a_source_selector_its_cell_does_not_define(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens(dom_selector="#report")
    lens.put(_dom_selection("revenue.total"))

    [diagnostic] = lens.check()

    assert (diagnostic["code"], diagnostic["name"]) == ("LT002", "undefined-source")
    assert "defines no revenue" in diagnostic["message"]


def test_lt002_leaves_descriptive_selectors_alone(notebook: FakeNotebook) -> None:
    lens = BrowserLens(dom_selector="#report")
    lens.put(_dom_selection("[total]"))

    assert lens.check() == []


def test_lr001_flags_record_lines_lens_cannot_read(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    lens.resolve(lens.requests["selection-1"], summary="Done.")
    record = tmp_path / "__marimo__" / "lens" / "sales.py.jsonl"
    with record.open("a") as handle:
        handle.write('{"schema": "edited by hand"\n')

    assert _codes(lens.check()) == ["LR001"]


def test_lr002_reports_a_change_whose_code_the_record_left_out(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.set("cell-data", "sales = " + repr("x" * 300_000))
    lens.resolve(lens.requests["selection-1"], summary="Done.")

    [diagnostic] = lens.check()

    assert (diagnostic["code"], diagnostic["requestId"]) == ("LR002", "selection-1")


@pytest.mark.parametrize(
    ("reversion", "since"),
    [
        ("request", "since S2"),
        ("edit", "since an unrequested edit at"),
    ],
)
def test_lr007_names_what_changed_a_recorded_change(
    notebook: FakeNotebook, reversion: str, since: str
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", output_cell_id="cell-chart"))
    notebook.set("cell-net", "net = sales[sales.kind != 'refund']")
    lens.resolve(lens.requests["s1"], summary="Done.")
    if reversion == "request":
        lens.put(selection(selection_id="s2", label="S2", output_cell_id="cell-chart"))
    notebook.set("cell-net", SALES["cell-net"])
    if reversion == "request":
        lens.resolve(lens.requests["s2"], summary="Done.")

    [finding] = lens.check()

    assert finding["code"] == "LR007"
    assert (finding["name"], finding["severity"]) == ("lost-change", "info")
    assert (finding["cellId"], finding["requestId"]) == ("cell-net", "s1")
    assert f"was removed {since}" in finding["message"]


def test_lr003_reports_a_changed_cell_that_is_gone(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.set("cell-net", "net = sales")
    lens.resolve(lens.requests["selection-1"], summary="Done.")
    notebook.delete("cell-net")

    assert _codes(lens.check()) == ["LR003"]


def test_lr003_waits_for_a_cell_whose_code_does_not_parse(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    lens.resolve(lens.requests["selection-1"], summary="Done.")
    lens.close()
    FakeNotebook(
        monkeypatch, tmp_path / "sales.py", {**SALES, "cell-chart": "chart(net"}
    )
    lens = BrowserLens()
    lens.brief()

    # Code that does not parse matches no recorded code by its statements.
    assert _codes(lens.check()) == []


def test_lr003_keeps_a_deletion_when_another_cell_is_out_of_reach(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    request = lens.open_request("Explain the net cell", cells=["cell-net"])
    lens.resolve(request, summary="Done.")
    notebook.delete("cell-net")
    lens.brief()
    notebook.set("cell-data", "sales = load(")

    assert _codes(lens.check()) == ["LR003"]


def test_brief_lists_checks_on_the_current_selection(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.set("cell-chart", "chart(net, title='Net revenue')")

    brief = lens.brief()

    assert (
        "Checks:\n- LV003 changed-since-selected: S1 was selected before cell "
        "`cell-chart` changed, so its note and image describe the earlier output."
    ) in brief


NOTEBOOK = textwrap.dedent(
    """
    import marimo

    app = marimo.App()


    @app.cell
    def _():
        sales = load()
        return (sales,)


    @app.cell
    def _(sales):
        net = sales[sales.amount > 0]
        return (net,)


    @app.cell
    def _(net):
        chart(net)
        return
    """
)


def test_cli_checks_a_notebook_file_against_its_record(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = tmp_path / "sales.py"
    FakeNotebook(monkeypatch, path, dict(SALES))
    lens = BrowserLens()
    request = lens.open_request("Keep refunds", cells=["cell-net"])
    lens.resolve(request, summary="Done.")
    path.write_text(NOTEBOOK)

    clean = main(["check", str(path)])
    record = tmp_path / "__marimo__" / "lens" / "sales.py.jsonl"
    with record.open("a") as handle:
        handle.write("not json\n")
    flagged = main(["check", "--json", str(path)])

    assert clean == 0
    assert flagged == 1
    [line] = capsys.readouterr().out.splitlines()
    assert json.loads(line)["code"] == "LR001"


def test_cli_finds_the_record_of_a_relative_path_under_a_cache_prefix(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "pycache_prefix", str(tmp_path / "cache"))
    path = tmp_path / "work" / "sales.py"
    path.parent.mkdir()
    FakeNotebook(monkeypatch, path, dict(SALES))
    lens = BrowserLens()
    request = lens.open_request("Keep refunds", cells=["cell-net"])
    lens.resolve(request, summary="Done.")
    path.write_text(NOTEBOOK)
    [record] = (tmp_path / "cache").rglob("sales.py.jsonl")
    with record.open("a") as handle:
        handle.write("not json\n")
    monkeypatch.chdir(path.parent)

    status = main(["check", "--json", "sales.py"])

    assert status == 1
    [line] = capsys.readouterr().out.splitlines()
    assert json.loads(line)["code"] == "LR001"


def test_cli_fails_a_record_it_cannot_read(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "sales.py"
    path.write_text(NOTEBOOK)
    # A directory where the record file belongs fails every read.
    (tmp_path / "__marimo__" / "lens" / "sales.py.jsonl").mkdir(parents=True)

    status = main(["check", "--json", str(path)])

    assert status == 1
    [line] = capsys.readouterr().out.splitlines()
    assert json.loads(line)["code"] == "LR005"


def test_lr006_reports_that_the_oldest_requests_went_unchecked(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from marimo_lens._adapters.files import record_file as files

    path = tmp_path / "sales.py"
    FakeNotebook(monkeypatch, path, dict(SALES))
    lens = BrowserLens()
    for index in range(3):
        request = lens.open_request(f"Request {index}")
        lens.resolve(request, summary="Done.")
    path.write_text(NOTEBOOK)
    monkeypatch.setattr(files, "MAX_READ_BYTES", 600)

    main(["check", "--json", str(path)])

    codes = [json.loads(line)["code"] for line in capsys.readouterr().out.splitlines()]
    assert codes == ["LR006"]


def test_cli_reports_a_file_marimo_cannot_load(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "broken.py"
    path.write_text("import marimo\napp = marimo.App(\n")

    assert main(["check", str(path)]) == 2
    assert "marimo cannot load" in capsys.readouterr().err


def test_lr009_reports_standings_recorded_apart(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    lens.resolve(lens.requests["selection-1"], summary="Done.")
    # A union merge of two branches keeps each branch's standing, and
    # neither supersedes the other.
    record = tmp_path / "__marimo__" / "lens" / "sales.py.jsonl"
    with record.open("ab") as handle:
        for name, standing in (("Ana", "confirmed"), ("Ben", "withdrawn")):
            handle.write(
                serialize_line(
                    StandingLine.model_validate(
                        {
                            "schema": STANDING_SCHEMA,
                            "id": event_id(random_ids),
                            "request": "selection-1",
                            "standing": standing,
                            "author": named_person(name),
                            "at": "2026-10-21T11:00:00+00:00",
                        }
                    )
                )
            )

    [diagnostic] = lens.check()

    assert (diagnostic["code"], diagnostic["requestId"]) == ("LR009", "selection-1")
    assert "Ana said confirmed. Ben said withdrawn." in diagnostic["message"]


def test_lv003_reads_source_the_host_withheld_at_selection_as_unknown(
    notebook: FakeNotebook,
) -> None:
    notebook.withhold("cell-chart")
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.reveal("cell-chart")

    assert lens.check() == []
