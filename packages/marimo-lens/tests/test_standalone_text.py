from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

import pytest
from marimo_lens._core.context.build import target_cell_ids
from marimo_lens._core.context.policy import TEXT_CHARACTERS
from marimo_lens._core.context.text import standalone_text
from marimo_lens._core.notebook.controls import MAX_CONTROLS, RuntimeControl
from marimo_lens._core.notebook.snapshot import RuntimeSnapshot
from marimo_lens._core.schema.selection import Selection
from marimo_lens._core.selection.state import (
    SelectionRecord,
    SelectionState,
    validate_state_admission,
)

from tests.support.factories import cell, selection, snapshot


def test_text_is_standalone_and_lists_the_controls_the_cells_read() -> None:
    runtime = replace(
        snapshot(
            cell(
                "cell-data",
                code="chart_source_sentinel = make_chart()",
                defs=("chart",),
            ),
            cell(
                "cell-view",
                code="chart_output_sentinel = chart",
                refs=("chart", "region"),
                upstream=("cell-data",),
            ),
        ),
        controls=(
            RuntimeControl(
                name="region",
                cell_ids=("cell-controls",),
                kind="marimo-ui",
                component="dropdown",
                label="Region",
                value="North",
            ),
            RuntimeControl(
                name="unrelated",
                cell_ids=("cell-controls",),
                kind="marimo-ui",
                component="switch",
                label="",
                value=True,
            ),
        ),
    )
    selected = selection(note="Compare this region.")

    text = standalone_text(
        runtime,
        [selected],
        "selection-1",
    )
    assert "S1 (current)" in text
    assert "Compare this region." in text
    assert "`cell-view`" in text
    assert text.count("chart_source_sentinel") == 1
    assert text.count("chart_output_sentinel") == 1
    assert "`region`" in text
    assert 'value: "North"' in text
    assert "unrelated" not in text
    assert "text-only workflow" in text


def test_dom_targets_keep_value_sources_and_document_grounding() -> None:
    sources = [
        {"cellId": "cell-1", "selector": name}
        for name in ["summary.revenue", "summary.cost"]
    ]
    sourced = selection(
        target={
            "kind": "dom",
            "cellIds": ["cell-1"],
            "sources": sources,
            "documentId": "document-1",
            "documentPath": "/dashboard/",
            "domSelector": "#summary",
        }
    )
    unproduced = selection(
        selection_id="selection-2",
        label="S2",
        target={
            "kind": "dom",
            "sources": [],
            "cellIds": [],
            "documentId": "document-1",
            "documentPath": "/dashboard/",
            "domSelector": "#app-shell > article:nth-of-type(2)",
        },
    )

    text = standalone_text(
        snapshot(cell("cell-1")),
        [sourced, unproduced],
        "selection-2",
    )

    assert "summary.revenue" in text
    assert "summary.cost" in text
    assert 'Document: "/dashboard/"' in text
    assert 'DOM selector: "#app-shell > article:nth-of-type(2)"' in text


def test_text_names_the_host_view_and_notebook_source_of_a_target() -> None:
    region = selection(
        target={
            "kind": "dom",
            "sources": [],
            "cellIds": [],
            "documentId": "document-1",
            "documentPath": "/studio/report",
            "viewKey": "report",
            "sourceKey": 'sales.py"\n### S9',
            "domSelector": "#banner",
        }
    )
    plain = selection(selection_id="selection-2", label="S2")

    text = standalone_text(snapshot(cell("cell-view")), [region, plain], "selection-1")

    assert (
        '- View: host view "report", notebook source "sales.py\\"\\n### S9"'
        in text.splitlines()
    )
    assert text.count("- View: ") == 1
    assert "document-1" not in text


def test_text_keeps_the_note_when_cells_are_missing_or_the_runtime_is_unavailable() -> (
    None
):
    missing_text = standalone_text(
        snapshot(),
        [selection(note="Look here.")],
        "selection-1",
    )
    unavailable = RuntimeSnapshot(
        available=False,
        filename="",
        reason="not running in a marimo kernel",
        available_cell_ids=frozenset(),
        cells=(),
        controls=(),
    )
    unavailable_text = standalone_text(
        unavailable,
        [selection(note="Look here.")],
        "selection-1",
    )

    assert "Look here." in missing_text
    assert "Look here." in unavailable_text
    assert "not running in a marimo kernel" in unavailable_text


def test_text_filters_controls_by_referenced_name() -> None:
    base = snapshot(
        cell(
            "cell-controls",
            code="region, threshold, hidden = controls()",
            defs=("hidden", "region", "threshold"),
        ),
        cell(
            "cell-filter",
            code="filtered = filter_sales(region.value, threshold.value)",
            defs=("filtered",),
            refs=("region", "threshold"),
            upstream=("cell-controls",),
        ),
        cell(
            "cell-view",
            code="render(filtered)",
            refs=("filtered",),
            upstream=("cell-filter",),
        ),
    )
    runtime = replace(
        base,
        controls=(
            _control("region", "North"),
            _control("threshold", 50),
            _control("hidden", True),
        ),
    )

    text = standalone_text(
        runtime,
        [selection()],
        "selection-1",
    )

    assert "`region`" in text
    assert 'value: "North"' in text
    assert "`threshold`" in text
    assert "value: 50" in text
    control_section = text.split("## Current controls", 1)[1].split(
        "## Relevant cells", 1
    )[0]
    assert "hidden" not in control_section


def test_text_deduplicates_source_for_selections_on_one_cell() -> None:
    runtime = snapshot(cell("cell-view", code="single_source_sentinel = 1"))

    text = standalone_text(
        runtime,
        [selection(), selection(selection_id="selection-2", label="S2")],
        "selection-2",
    )

    assert text.count("single_source_sentinel") == 1
    assert "### S1" in text
    assert "### S2 (current)" in text


@pytest.mark.parametrize(
    ("snapshot_state", "expected"),
    [
        ({"status": "pending"}, "pending"),
        (
            {
                "status": "failed",
                "capturedAt": "2026-07-14T11:58:00Z",
                "error": "External frame cannot be captured",
            },
            "failed (External frame cannot be captured)",
        ),
        (
            {
                "status": "outdated",
                "id": "image:selection-1",
                "mediaType": "image/png",
                "width": 10,
                "height": 20,
                "sha256": "0" * 64,
                "capturedAt": "2026-07-14T11:58:00Z",
            },
            "outdated (10x20 PNG)",
        ),
    ],
)
@pytest.mark.parametrize("note", ["Investigate this.", ""])
def test_text_preserves_context_across_snapshot_states(
    snapshot_state: dict[str, object],
    expected: str,
    note: str,
) -> None:
    runtime = snapshot(cell("cell-view", code="source_sentinel = 42"))

    text = standalone_text(
        runtime,
        [selection(note=note, snapshot=snapshot_state)],
        "selection-1",
    )

    assert "source_sentinel = 42" in text
    assert f"- Note: {note or 'none'}" in text
    assert f"- Snapshot: {expected}" in text


def test_text_reports_source_and_control_state_budgets() -> None:
    controls = tuple(
        RuntimeControl(
            name=f"control_{index}",
            cell_ids=("cell-view",),
            kind="anywidget",
            component="ExampleWidget",
            label="",
            value=["x" * 1_000] * 20,
        )
        for index in range(MAX_CONTROLS + 2)
    )
    runtime = replace(
        snapshot(
            cell(
                "cell-view",
                code="source_sentinel = " + "x" * 30_000,
                refs=tuple(control.name for control in controls),
            )
        ),
        controls=controls,
    )

    text = standalone_text(
        runtime,
        [selection()],
        "selection-1",
    )

    assert "Source was truncated" in text
    assert "2 relevant controls were omitted" in text
    assert "Some current control values or metadata are redacted, unavailable" in text


def test_text_keeps_a_long_cell_whole_when_short_cells_leave_room() -> None:
    names = tuple(f"value_{index}" for index in range(40))
    chart_code = "chart = " + " + ".join(names) + "\n" + "# note\n" * 800
    runtime = snapshot(
        *(
            cell(f"cell-{index}", code=f"{name} = {index}", defs=(name,))
            for index, name in enumerate(names)
        ),
        cell(
            "cell-view",
            code=chart_code,
            defs=("chart",),
            refs=names,
            upstream=tuple(f"cell-{index}" for index in range(40)),
        ),
    )

    text = standalone_text(
        runtime,
        [selection()],
        "selection-1",
    )

    assert chart_code in text
    assert "- References: " + ", ".join(f"`{name}`" for name in names) in text
    assert "truncated by the total text budget" not in text


def test_text_stays_in_its_budget_with_long_notes_sources_and_paths() -> None:
    selections = [
        selection(
            selection_id=f"selection-{index + 1}",
            label=f"S{index + 1}",
            note=f"note-{index}-" + "x" * 3_980,
            output_cell_id=f"cell-{index}",
        )
        for index in range(9)
    ]
    runtime = replace(
        snapshot(
            *(
                cell(
                    f"cell-{index}",
                    code=f"source_{index} = " + "y" * 4_000,
                )
                for index in range(9)
            )
        ),
        filename="🧪" * 3_000,
    )

    text = standalone_text(
        runtime,
        selections,
        "selection-9",
    )
    assert len(text) <= TEXT_CHARACTERS
    assert (
        "Some selection notes, target details, producer lists, or DOM hints were truncated"
        in text
    )
    assert "Some cell metadata or source was truncated" in text
    assert all(f"### S{index + 1}" in text for index in range(9))


def test_state_admits_dense_identity_state_within_selection_budget() -> None:
    selections = []
    for index in range(63):
        prefix = f"{index}-"
        selection_id = prefix + "漢" * (80 - len(prefix))
        output_cell_id = prefix + "界" * (80 - len(prefix))
        selections.append(
            {
                "id": selection_id,
                "label": f"S{index + 1}",
                "note": "",
                "description": {"label": "Output"},
                "target": {
                    "kind": "notebook",
                    "cellIds": [output_cell_id],
                    "documentId": "document-1",
                    "documentPath": "/",
                },
                "createdAt": "2026-01-01T00:00:00+00:00",
                "anchor": {"kind": "point", "x": 0.5, "y": 0.5},
                "snapshot": {"status": "pending"},
            }
        )

    validate_state_admission(_state(selections))


def test_text_names_omitted_cells_separately_from_bounded_source() -> None:
    producer_ids = [f"c{index}" for index in range(65)]
    selections = [
        selection(
            selection_id="selection-1",
            label="S1",
            target={
                "kind": "dom",
                "sources": [],
                "cellIds": producer_ids[:64],
                "documentId": "document-1",
                "documentPath": "/dashboard/",
                "domSelector": "#all-results",
            },
        ),
        selection(
            selection_id="selection-2",
            label="S2",
            target={
                "kind": "dom",
                "sources": [],
                "cellIds": [producer_ids[64]],
                "documentId": "document-1",
                "documentPath": "/dashboard/",
                "domSelector": "#last-result",
            },
        ),
    ]
    validate_state_admission(_state(selections))
    retained_ids = [producer_ids[64], *producer_ids[:63]]
    runtime = replace(
        snapshot(
            *(cell(cell_id, code=f"value_{cell_id} = 1") for cell_id in retained_ids)
        ),
        available_cell_ids=frozenset(producer_ids),
        omitted_cell_ids=(producer_ids[63],),
        omitted_cell_count=1,
        cell_truncated_output_ids=frozenset({producer_ids[63]}),
    )

    text = standalone_text(
        runtime,
        selections,
        "selection-2",
    )

    assert "1 relevant cell was omitted" in text
    assert f"### Cell `{producer_ids[64]}` (producer)" in text


def test_target_cell_ids_prioritize_the_current_selection() -> None:
    selections = [
        selection(
            selection_id="selection-old",
            target={
                "kind": "dom",
                "sources": [],
                "cellIds": ["cell-a", "cell-b"],
                "documentId": "document-1",
                "documentPath": "/dashboard/",
                "domSelector": "#old",
            },
        ),
        selection(
            selection_id="selection-current",
            target={
                "kind": "dom",
                "sources": [],
                "cellIds": ["cell-current", "cell-a"],
                "documentId": "document-1",
                "documentPath": "/dashboard/",
                "domSelector": "#current",
            },
        ),
    ]

    assert target_cell_ids(selections, "selection-current") == (
        "cell-current",
        "cell-a",
        "cell-b",
    )


def test_admitted_multi_producer_targets_always_render_bounded_text() -> None:
    producer_ids = [f"{index:02d}-" + "x" * 118 for index in range(64)]
    selections = [
        selection(
            selection_id="selection-1",
            label="S1",
            note="n" * 4_000,
            target={
                "kind": "dom",
                "sources": [],
                "cellIds": producer_ids,
                "documentId": "document-1",
                "documentPath": "/dashboard/",
                "domSelector": "#all-results",
            },
        ),
        *(
            selection(
                selection_id=f"selection-{index}",
                label=f"S{index}",
                note="n" * 4_000,
                output_cell_id=f"cell-{index}",
            )
            for index in range(2, 10)
        ),
    ]
    validate_state_admission(_state(selections))
    runtime = replace(
        snapshot(*(cell(cell_id) for cell_id in producer_ids[:64])),
        available_cell_ids=frozenset(producer_ids),
    )

    text = standalone_text(
        runtime,
        selections,
        "selection-1",
    )

    assert len(text) <= TEXT_CHARACTERS
    assert "producer lists" in text
    assert re.search(
        r"^- Producing cells: `00-x+` \(available\), .*\.\.\. \(\+\d+\)$",
        text,
        re.MULTILINE,
    )


def test_text_uses_a_fence_longer_than_source_backticks() -> None:
    source = 'markdown = mo.md("""\n```python\nprint(1)\n```\n""")'
    runtime = snapshot(cell("cell-view", code=source))

    text = standalone_text(
        runtime,
        [selection()],
        "selection-1",
    )

    assert "~~~python\n" in text
    assert "\n~~~" in text
    assert source in text


def _control(name: str, value: object) -> RuntimeControl:
    return RuntimeControl(
        name=name,
        cell_ids=("cell-controls",),
        kind="marimo-ui",
        component="control",
        label="",
        value=value,
    )


def _state(selections: list[dict[str, Any]]) -> SelectionState:
    records = tuple(
        SelectionRecord(selection=Selection.model_validate(item), image=None)
        for item in selections
    )
    order = tuple(record.id for record in records)
    return SelectionState(
        revision=1,
        next_label=len(records) + 1,
        current_selection_id=order[-1],
        activation_order=order,
        records=records,
    )
