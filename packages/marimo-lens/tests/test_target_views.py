"""A target names the view and notebook source it was made in.

`viewKey` and `sourceKey` outlast a page reload, where `documentId`
does not. The record keeps them, a recorded selection reopens only in a
document of the same view and source, and a receipt on a DOM target names
that target so the view that shows it can place the receipt.
"""

from __future__ import annotations

import json
import pathlib
from typing import Any

import pytest
from marimo_lens._core.record.resolved import AskingDocument, document_shows

from tests.support.browser import BrowserLens
from tests.support.factories import selection
from tests.support.kernel import FakeNotebook

REPORT: dict[str, Any] = {
    "kind": "dom",
    "cellIds": ["cell-chart"],
    "sources": [{"cellId": "cell-chart", "selector": None}],
    "documentId": "document-1",
    "documentPath": "/studio/report",
    "viewKey": "report",
    "sourceKey": "sales.py",
    "domSelector": "#revenue",
}

BANNER: dict[str, Any] = {
    "kind": "dom",
    "cellIds": [],
    "sources": [],
    "documentId": "document-1",
    "documentPath": "/studio/report",
    "viewKey": "report",
    "sourceKey": "sales.py",
    "domSelector": "#banner",
}


CASES: list[dict[str, Any]] = json.loads(
    (
        pathlib.Path(__file__).resolve().parents[2]
        / "widget/src/notebook/document-identity.cases.json"
    ).read_text()
)


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_a_document_shows_the_targets_the_browser_shows(case: dict[str, Any]) -> None:
    document = AskingDocument(documentId="here", **case["document"])

    assert document_shows(document, case["target"]) is case["shown"]


def _resolved(lens: BrowserLens, target: dict[str, Any]) -> dict[str, Any]:
    lens.put(selection(selection_id="s1", label="S1", note="Check this", target=target))
    lens.resolve(lens.requests["s1"], summary="Done.")
    [entry] = lens.synced_requests()
    return entry


def _reopen(
    document: dict[str, str], entry: dict[str, Any], lens: BrowserLens
) -> dict[str, Any]:
    return {
        "selectionId": "s1",
        "opening": entry["opening"],
        **document,
        "expectedRevision": lens.revision,
    }


def test_the_record_keeps_the_view_and_source_across_a_restart(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens(dom_selector="#revenue")
    _resolved(lens, REPORT)
    lens.close()

    restarted = BrowserLens(dom_selector="#revenue")
    [entry] = restarted.synced_requests()
    [row] = [row for row in restarted.history() if row["channel"] != "edit"]

    assert entry["selection"]["target"] == REPORT
    assert row["part"] is not None
    assert (row["part"]["view"], row["part"]["source"]) == ("report", "sales.py")


def test_reopen_binds_a_named_view_to_a_fresh_document(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens(dom_selector="#revenue")
    entry = _resolved(lens, REPORT)

    lens.command(
        "selection.reopen",
        _reopen(
            {
                "documentId": "document-reloaded",
                "documentPath": "/studio/report/v2",
                "viewKey": "report",
                "sourceKey": "sales.py",
            },
            entry,
            lens,
        ),
    )

    [reopened] = lens.synced_selections()
    assert reopened["target"] == {
        **REPORT,
        "documentId": "document-reloaded",
        "documentPath": "/studio/report/v2",
    }


@pytest.mark.parametrize(
    "keys",
    [
        {"viewKey": "summary", "sourceKey": "sales.py"},
        {"viewKey": "report", "sourceKey": "costs.py"},
        {"viewKey": "report"},
        {},
    ],
    ids=["other-view", "other-source", "no-source", "unnamed"],
)
def test_reopen_refuses_a_document_of_another_view_or_source(
    notebook: FakeNotebook, keys: dict[str, str]
) -> None:
    lens = BrowserLens(dom_selector="#revenue")
    entry = _resolved(lens, REPORT)

    code = lens.refused(
        "selection.reopen",
        _reopen(
            {"documentId": "document-2", "documentPath": "/studio/report", **keys},
            entry,
            lens,
        ),
    )

    assert code == "resolution_not_found"
    assert lens.synced_selections() == []


def test_reopen_keeps_an_unnamed_dom_target_on_its_page(
    notebook: FakeNotebook,
) -> None:
    unnamed = {
        key: value
        for key, value in REPORT.items()
        if key not in {"viewKey", "sourceKey"}
    }
    lens = BrowserLens(dom_selector="#revenue")
    entry = _resolved(lens, unnamed)

    code = lens.refused(
        "selection.reopen",
        _reopen({"documentId": "document-2", "documentPath": "/print"}, entry, lens),
    )
    lens.command(
        "selection.reopen",
        _reopen(
            {"documentId": "document-2", "documentPath": "/studio/report"},
            entry,
            lens,
        ),
    )

    assert code == "resolution_not_found"
    [reopened] = lens.synced_selections()
    assert reopened["target"]["documentId"] == "document-2"


def test_reopen_moves_a_notebook_target_to_another_page_of_its_view(
    notebook: FakeNotebook,
) -> None:
    target = {
        "kind": "notebook",
        "cellIds": ["cell-chart"],
        "documentId": "document-1",
        "documentPath": "/",
        "viewKey": "notebook",
        "sourceKey": "sales.py",
    }
    lens = BrowserLens()
    entry = _resolved(lens, target)

    lens.command(
        "selection.reopen",
        _reopen(
            {
                "documentId": "document-2",
                "documentPath": "/notebook",
                "viewKey": "notebook",
                "sourceKey": "sales.py",
            },
            entry,
            lens,
        ),
    )

    [reopened] = lens.synced_selections()
    assert reopened["target"]["documentPath"] == "/notebook"
    assert reopened["target"]["viewKey"] == "notebook"


def test_reopen_keeps_a_target_that_names_a_source_but_no_view_on_its_page(
    notebook: FakeNotebook,
) -> None:
    target = {
        "kind": "notebook",
        "cellIds": ["cell-chart"],
        "documentId": "document-1",
        "documentPath": "/studio/report",
        "sourceKey": "sales.py",
    }
    lens = BrowserLens()
    entry = _resolved(lens, target)

    code = lens.refused(
        "selection.reopen",
        _reopen(
            {
                "documentId": "document-2",
                "documentPath": "/studio/costs",
                "sourceKey": "sales.py",
            },
            entry,
            lens,
        ),
    )
    lens.command(
        "selection.reopen",
        _reopen(
            {
                "documentId": "document-2",
                "documentPath": "/studio/report",
                "sourceKey": "sales.py",
            },
            entry,
            lens,
        ),
    )

    assert code == "resolution_not_found"
    [reopened] = lens.synced_selections()
    assert reopened["target"]["documentId"] == "document-2"


def test_a_page_request_reopened_in_the_editor_is_the_editors(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolved(
        lens,
        {
            "kind": "notebook",
            "cellIds": ["cell-chart"],
            "documentId": "document-page",
            "documentPath": "/dashboard/",
            "hostPage": True,
        },
    )
    [entry] = lens.synced_requests()
    lens.command(
        "selection.reopen",
        {
            "selectionId": entry["id"],
            "opening": entry["opening"],
            "documentId": "document-editor",
            "documentPath": "/",
            "expectedRevision": lens.revision,
        },
    )

    [reopened] = lens.synced_selections()
    assert reopened["target"] == {
        "kind": "notebook",
        "cellIds": ["cell-chart"],
        "documentId": "document-editor",
        "documentPath": "/",
    }


@pytest.mark.parametrize("target", [BANNER, REPORT], ids=["no-cell", "cell-backed"])
def test_a_receipt_on_a_dom_target_names_the_target_and_no_cell(
    notebook: FakeNotebook, target: dict[str, Any]
) -> None:
    lens = BrowserLens(dom_selector=target["domSelector"])
    reply = _resolved(lens, target)

    assert reply["receipt"] == {"target": target}
