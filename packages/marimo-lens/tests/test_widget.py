from __future__ import annotations

import copy
import hashlib
from collections.abc import Sequence
from dataclasses import replace
from typing import Any, cast

import pytest
from marimo_lens import Lens, LensError, Request, evaluation, mounted
from marimo_lens._adapters.anywidget.protocol.messages import PROTOCOL_VERSION
from marimo_lens._adapters.marimo_host.stream import Bound
from marimo_lens._adapters.marimo_kernel.reads import KernelReads
from marimo_lens._compose import kernel
from marimo_lens._core.ports import Deliver, NotebookStream
from marimo_lens._core.services.outbox import Outbox
from marimo_lens._core.services.runtime import LensRuntime
from marimo_lens._core.services.session import LensSession
from marimo_lens._core.settings import Settings
from marimo_lens.types import RevealStep

from tests.support.browser import BrowserLens
from tests.support.factories import png, requested, selection, snapshot_metadata
from tests.support.kernel import CodeModeCell, FakeNotebook


class FailingPublishLens(BrowserLens):
    fail_next_state_publish = False

    def set_trait(self, name: str, value: Any) -> None:
        if name == "_state" and self.fail_next_state_publish:
            self.fail_next_state_publish = False
            raise RuntimeError("state publish failed")
        super().set_trait(name, value)


class FailingEventLens(BrowserLens):
    def send(
        self,
        content: dict[str, Any],
        buffers: Sequence[bytes | bytearray | memoryview] | None = None,
    ) -> None:
        if content.get("protocol") == "marimo-lens.event":
            raise RuntimeError("browser disconnected")
        super().send(content, buffers)


@pytest.fixture
def runtime_reads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Report every cell as available and list the cells Lens asked about."""

    reads: list[str] = []

    def cell_status(_self: object, cell_id: str) -> str:
        reads.append(cell_id)
        return "available"

    monkeypatch.setattr(KernelReads, "cell_status", cell_status)
    return reads


def test_reveal_normalizes_a_bounded_message_without_changing_state_or_requests(
    runtime_reads: list[str],
) -> None:
    lens = BrowserLens()
    lens.put(selection())
    before = copy.deepcopy(lens.synced_state())
    before_requests = lens.requests
    message = "x" * 1_000

    lens.reveal(
        "cell-view",
        label="Updated chart",
        message=f"  {message}  ",
        duration_ms=120_000,
    )

    assert lens.sent[-1] == (
        {
            "protocol": "marimo-lens.event",
            "version": PROTOCOL_VERSION,
            "type": "attention.reveal",
            "payload": {
                "id": lens.sent[-1][0]["payload"]["id"],
                "steps": [
                    {
                        "address": {"kind": "cell", "cellId": "cell-view"},
                        "label": "Updated chart",
                        "message": message,
                    }
                ],
                "durationMs": 120_000,
            },
        },
        [],
    )
    assert lens.synced_state() == before
    assert lens.requests == before_requests


def test_reveal_mixes_cells_and_selection_requests(
    runtime_reads: list[str],
) -> None:
    lens = BrowserLens()
    lens.put(selection())
    request = lens.requests["S1"]
    steps: list[RevealStep] = [
        {"target": "cell-view"},
        {"target": request, "message": "Checked this."},
    ]
    before = copy.deepcopy(lens.synced_state())

    lens.reveal(steps, duration_ms=None)

    payload = lens.sent[-1][0]["payload"]
    assert payload["steps"] == [
        {"address": {"kind": "cell", "cellId": "cell-view"}},
        {
            "address": {
                "kind": "selection",
                "selectionId": "selection-1",
                "revision": 1,
                "label": "S1",
                "target": lens.synced_state()["selections"][0]["target"],
            },
            "message": "Checked this.",
        },
    ]
    assert "durationMs" not in payload
    assert lens.synced_state() == before


def test_a_reveal_shows_for_four_seconds_by_default(runtime_reads: list[str]) -> None:
    lens = BrowserLens()

    lens.reveal("cell-view")

    assert lens.sent[-1][0]["payload"]["durationMs"] == 4_000


def _work(lens: BrowserLens) -> list[tuple[str, dict[str, Any]]]:
    """The working state Lens sent the page, each start and stop with its payload."""

    return [
        (content["type"].rpartition(".")[2], content["payload"])
        for content, _buffers in lens.sent
        if content.get("type", "").startswith("attention.activity.")
    ]


def test_reading_a_brief_shows_the_work_at_its_request(
    runtime_reads: list[str],
) -> None:
    lens = BrowserLens()
    lens.put(selection())
    before = copy.deepcopy(lens.synced_state())
    request = lens.requests["S1"]

    evaluation.cut(lens, "S1")
    lens.dataflow("S1")
    assert _work(lens) == []
    lens.brief("S1")

    assert _work(lens) == [
        (
            "start",
            {
                "activityId": request.opening,
                "address": {
                    "kind": "selection",
                    "selectionId": "selection-1",
                    "revision": 1,
                    "label": "S1",
                    "target": before["selections"][0]["target"],
                },
                "durationMs": 300_000,
            },
        )
    ]
    assert lens.synced_state() == before


@pytest.mark.parametrize("ending", ["reply", "delete"])
def test_a_closed_request_ends_the_work_its_brief_started(
    runtime_reads: list[str], ending: str
) -> None:
    lens = BrowserLens()
    for number in (1, 2):
        lens.put(selection(selection_id=f"selection-{number}", label=f"S{number}"))
    read, unread = lens.requests
    lens.brief(read)

    for request in (unread, read):
        if ending == "reply":
            lens.resolve(request, summary="Nothing to do.")
        else:
            lens.command(
                "selection.delete",
                {"selectionId": request.id, "expectedRevision": lens.revision},
            )

    assert _work(lens)[1:] == [("stop", {"activityId": read.opening})]


def test_work_on_a_chat_request_shows_at_its_first_cell_while_the_notebook_has_it(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()

    chat = lens.open_request("Drop the refunds", cells=["cell-net", "cell-chart"])
    assert _work(lens) == [
        (
            "start",
            {
                "activityId": chat.opening,
                "address": {"kind": "cell", "cellId": "cell-net"},
                "durationMs": 300_000,
            },
        )
    ]
    lens.sent.clear()
    notebook.delete("cell-net")
    unplaced = lens.open_request("Explain the notebook")

    assert "Drop the refunds" in lens.brief(chat)
    assert _work(lens) == [
        ("start", {"activityId": unplaced.opening, "durationMs": 300_000}),
        ("start", {"activityId": chat.opening, "durationMs": 300_000}),
    ]


def test_a_brief_and_a_reply_survive_a_page_that_takes_no_event(
    runtime_reads: list[str],
) -> None:
    lens = FailingEventLens()
    lens.put(selection())

    assert lens.brief("S1").startswith("# Request S1 (selection)")
    lens.resolve("S1", summary="Nothing to do.")

    assert len(lens.requests) == 0


def test_selection_attention_uses_stored_identity_and_revision(
    runtime_reads: list[str],
) -> None:
    lens = BrowserLens()
    lens.put(
        selection(
            target={
                "kind": "dom",
                "sources": [],
                "cellIds": [],
                "documentId": "document-1",
                "documentPath": "/dashboard/",
                "domSelector": "#summary",
            }
        )
    )
    request = lens.current
    assert request is not None
    before = copy.deepcopy(lens.synced_state())

    lens.reveal(request, duration_ms=4_000, message="Verified the selected target.")

    # The browser finds the output through the target, after the request closes too.
    address = {
        "kind": "selection",
        "selectionId": request.id,
        "revision": lens.revision,
        "label": "S1",
        "target": {
            "kind": "dom",
            "sources": [],
            "cellIds": [],
            "documentId": "document-1",
            "documentPath": "/dashboard/",
            "domSelector": "#summary",
        },
    }
    assert lens.sent[-1][0]["type"] == "attention.reveal"
    assert lens.sent[-1][0]["payload"]["steps"][0]["address"] == address
    assert lens.synced_state() == before
    assert runtime_reads == []


def test_reveal_rejects_a_stale_request() -> None:
    lens = BrowserLens()
    lens.put(selection())
    stale = lens.requests["S1"]
    lens.put(selection(note="Check the other bar"))
    sent_before = len(lens.sent)

    with pytest.raises(LensError) as raised:
        lens.reveal(["cell-view", stale])

    assert raised.value.code == "revision_conflict"
    assert raised.value.revision == 2
    assert len(lens.sent) == sent_before


def test_reveal_rejects_a_missing_selection() -> None:
    lens = BrowserLens()
    lens.put(selection())
    missing = replace(lens.requests["S1"], id="selection-missing")

    with pytest.raises(LensError) as raised:
        lens.reveal(missing)

    assert raised.value.code == "selection_not_found"
    assert raised.value.revision == 1


def test_reveal_rejects_a_chat_request(runtime_reads: list[str]) -> None:
    lens = BrowserLens()
    chat = lens.open_request("Explain the dip")
    sent_before = len(lens.sent)

    with pytest.raises(ValueError, match="request.cells"):
        lens.reveal(chat)

    assert len(lens.sent) == sent_before


def test_reveal_takes_a_code_mode_cell(runtime_reads: list[str]) -> None:
    lens = BrowserLens()

    lens.reveal(CodeModeCell("cell-view"))

    [step] = lens.sent[-1][0]["payload"]["steps"]
    assert step["address"] == {"kind": "cell", "cellId": "cell-view"}


def test_reveal_tolerates_delivery_failure(runtime_reads: list[str]) -> None:
    lens = FailingEventLens()

    lens.reveal("cell-view")

    assert lens.revision == 0


@pytest.mark.parametrize(
    ("status", "code"),
    [
        ("missing", "cell_not_found"),
        ("unavailable", "runtime_unavailable"),
    ],
)
def test_reveal_requires_an_exact_runtime_cell(
    monkeypatch: pytest.MonkeyPatch, status: str, code: str
) -> None:
    monkeypatch.setattr(KernelReads, "cell_status", lambda _self, _cell_id: status)
    lens = BrowserLens()

    with pytest.raises(LensError) as raised:
        lens.reveal("cell-view")

    assert raised.value.code == code
    assert raised.value.revision == 0
    assert lens.sent == []


@pytest.mark.parametrize(
    ("arguments", "error", "bound"),
    [
        ({"target": 1}, TypeError, None),
        ({"target": ""}, ValueError, None),
        ({"target": "x" * 129}, ValueError, "at most 128 "),
        ({"target": "\ud800"}, ValueError, "nonblank cell ID"),
        ({"message": 1}, TypeError, None),
        ({"message": "\ud800"}, ValueError, "valid Unicode text"),
        ({"message": "x" * 1_001}, ValueError, "at most 1000 "),
        ({"label": 1}, TypeError, None),
        ({"label": "x" * 41}, ValueError, "at most 40 "),
        ({"label": "\U0001f642" * 21}, ValueError, "at most 40 "),
        ({"duration_ms": True}, TypeError, None),
        ({"duration_ms": 0}, ValueError, "300000"),
        ({"duration_ms": 300_001}, ValueError, "300000"),
    ],
)
def test_reveal_validates_arguments_before_runtime_access(
    runtime_reads: list[str],
    arguments: dict[str, Any],
    error: type[Exception],
    bound: str | None,
) -> None:
    lens = BrowserLens()
    target = arguments.pop("target", "cell-view")

    with pytest.raises(error, match=bound):
        lens.reveal(target, **arguments)

    assert runtime_reads == []
    assert lens.sent == []


def test_reveal_rejects_a_closed_lens_before_runtime_access(
    runtime_reads: list[str],
) -> None:
    lens = BrowserLens()
    lens.close()

    with pytest.raises(LensError) as raised:
        lens.reveal("cell-view")

    assert raised.value.code == "lens_closed"
    assert runtime_reads == []


def test_pointer_release_selection_exists_before_image_capture() -> None:
    lens = BrowserLens()

    response = lens.put(selection(note=""))

    assert response["version"] == PROTOCOL_VERSION
    assert response["revision"] == 1
    assert response["payload"]["selection"]["label"] == "S1"
    assert lens.synced_state()["nextLabel"] == "S2"
    assert lens.synced_state()["currentSelectionId"] == "selection-1"
    assert lens.synced_selections()[0]["note"] == ""
    assert lens.synced_selections()[0]["snapshot"] == {"status": "pending"}
    request = lens.current
    assert request is not None
    assert request.label == "S1"
    assert request.mark is not None
    assert request.mark.image is None


def test_async_image_replace_does_not_steal_current_selection() -> None:
    lens = BrowserLens()
    lens.put(selection())
    lens.put(selection(selection_id="selection-2", label="S2"))
    data = png()

    lens.put(copy.deepcopy(lens.synced_selections()[0]), image=data)

    assert lens.synced_state()["currentSelectionId"] == "selection-2"
    assert lens.current == lens.requests["S2"]
    assert lens.marks["S1"].image == data
    assert lens.marks["S2"].image is None


def test_editing_the_published_state_in_place_leaves_the_selection_alone() -> None:
    lens = BrowserLens()
    lens.put(selection(note="Central looks off"))

    lens.synced_selections()[0]["note"] = "edited outside Lens"

    request = lens.current
    assert request is not None
    assert request.note == "Central looks off"


@pytest.mark.parametrize(
    ("trait", "foreign"),
    [
        (
            "_state",
            {
                "revision": 99,
                "nextLabel": "S99",
                "currentSelectionId": "selection-99",
                "selections": [selection()],
            },
        ),
        ("_selector", "#other"),
        ("_display", {"schema": "marimo-lens.display/1", "lens": "another-lens"}),
        (
            "_requests",
            [
                {
                    "id": "chat-elsewhere",
                    "opening": "e-elsewhere",
                    "channel": "chat",
                    "state": "open",
                    "note": "Opened elsewhere",
                    "openedAt": "2026-07-14T11:58:00Z",
                }
            ],
        ),
    ],
)
def test_synced_traits_are_python_owned(trait: str, foreign: object) -> None:
    lens = BrowserLens(dom_selector="#summary")
    owned = copy.deepcopy(getattr(lens, trait))

    lens.set_trait(trait, foreign)

    assert getattr(lens, trait) == owned
    lens.close()


def test_close_releases_images_and_rejects_later_reads_and_commands() -> None:
    lens = BrowserLens()
    lens.put(selection(), image=png())

    lens.close()

    assert lens._session.state.image_bytes == 0
    with pytest.raises(LensError, match=r"closed\. Get .*connect\(\)") as error:
        lens.brief()
    assert error.value.code == "lens_closed"
    assert error.value.revision == 1
    assert (
        lens.refused(
            "selection.delete", {"selectionId": "selection-1", "expectedRevision": 1}
        )
        == "lens_closed"
    )


def test_a_lens_that_cannot_follow_leaves_the_notebook_to_the_next_lens(
    notebook: FakeNotebook, monkeypatch: pytest.MonkeyPatch
) -> None:
    follow = kernel.open_stream
    attempts: list[str] = []

    def open_stream(deliver: Deliver, *, identity: str, bound: Bound) -> NotebookStream:
        attempts.append(identity)
        if len(attempts) == 1:
            raise RuntimeError("the follower thread did not start")
        return follow(deliver, identity=identity, bound=bound)

    monkeypatch.setattr(kernel, "open_stream", open_stream)
    built: list[Lens] = []

    class Remembered(BrowserLens):
        def _build(self, settings: Settings, runtime: LensRuntime) -> None:
            built.append(self)
            super()._build(settings, runtime)

    with pytest.raises(RuntimeError, match="did not start"):
        Remembered()
    [failed] = built
    assert failed.comm is None
    assert mounted() is None

    lens = BrowserLens()
    assert len(notebook.observers) == 1
    lens.close()

    assert notebook.observers == []


def _fail(*_: object) -> None:
    raise RuntimeError("cleanup failed")


@pytest.mark.parametrize("failing", ["agents watch", "session"])
def test_a_failing_cleanup_step_still_closes_the_lens(
    notebook: FakeNotebook, monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    if failing == "agents watch":
        monkeypatch.setattr(Outbox, "watch", lambda _self, _watcher: _fail)
    lens = BrowserLens()
    if failing == "session":
        monkeypatch.setattr(LensSession, "close", _fail)

    with pytest.raises(RuntimeError, match="cleanup failed"):
        lens.close()
    lens.close()

    assert lens.comm is None
    assert notebook.observers == []


def test_selection_count_matches_the_provenance_capacity() -> None:
    lens = BrowserLens()
    for index in range(64):
        lens.put(
            selection(
                selection_id=f"selection-{index + 1}",
                label=f"S{index + 1}",
                output_cell_id=f"cell-{index + 1}",
            )
        )

    refused = _try_put(
        lens,
        selection(selection_id="selection-65", label="S65", output_cell_id="cell-65"),
    )

    assert refused["error"]["code"] == "selection_limit_reached"


def test_selection_image_that_disagrees_with_its_metadata_is_refused() -> None:
    lens = BrowserLens()
    data = png()
    value = selection()
    value["snapshot"] = {**snapshot_metadata(data), "width": 999}

    response = _try_put(lens, value, image_action="replace", image=data)

    assert response["error"]["code"] == "image_metadata_mismatch"
    assert lens.synced_selections() == []


def test_selection_growth_is_rejected_before_state_changes() -> None:
    lens = BrowserLens()
    accepted = 0
    while True:
        response = _try_put(
            lens,
            selection(
                selection_id=f"selection-{accepted + 1}",
                label=f"S{accepted + 1}",
                note="x" * 4_000,
            ),
        )
        if response["ok"] is False:
            break
        accepted += 1

    assert response["error"]["code"] == "selection_context_limit"
    assert lens.revision == accepted
    assert lens.synced_state()["nextLabel"] == f"S{accepted + 1}"
    assert len(lens.synced_selections()) == accepted
    assert len(lens.requests) == accepted


def test_identifier_heavy_selections_fit_the_supported_selection_count() -> None:
    lens = BrowserLens()
    for index in range(63):
        prefix = f"{index}-"
        selection_value = selection(
            selection_id=prefix + "漢" * (80 - len(prefix)),
            label=f"S{index + 1}",
            output_cell_id=prefix + "界" * (80 - len(prefix)),
        )
        selection_value.pop("domHint")
        selection_value["description"] = {"label": "Output"}
        lens.put(selection_value)

    assert lens.revision == 63
    assert lens.synced_state()["nextLabel"] == "S64"
    assert len(lens.synced_selections()) == 63
    assert len(lens.requests) == 63


def test_python_assigns_new_labels_and_never_reuses_them() -> None:
    lens = BrowserLens()
    lens.put(selection())
    _delete(lens, "selection-1")

    lens.put(selection(selection_id="selection-2", label="S1"))

    assert [item["label"] for item in lens.synced_selections()] == ["S2"]
    _delete(lens, "selection-2")
    assert lens.synced_state() == {
        "revision": 4,
        "nextLabel": "S3",
        "currentSelectionId": None,
        "selections": [],
    }


def test_resolve_removes_selection_and_image_and_preserves_label_allocation() -> None:
    lens = BrowserLens()
    data = png()
    lens.put(selection(), image=data)
    lens.put(selection(selection_id="selection-2", label="S2"))
    _activate(lens, "selection-1")

    lens.resolve(lens.requests["S1"], summary="Done.")

    assert lens.revision == 4
    assert lens.synced_state()["nextLabel"] == "S3"
    assert lens.synced_state()["currentSelectionId"] == "selection-2"
    assert [item["id"] for item in lens.synced_selections()] == ["selection-2"]
    [row] = requested(lens.history())
    assert row["id"] == "selection-1"
    assert row["image"] is not None
    assert row["image"]["sha256"] == hashlib.sha256(data).hexdigest()
    assert [request.id for request in lens.requests] == ["selection-2"]

    lens.put(selection(selection_id="selection-3", label="S3"))
    assert lens.synced_state()["nextLabel"] == "S4"


def test_resolve_leaves_one_receipt_with_its_summary() -> None:
    lens = BrowserLens()
    selected = selection()
    lens.put(selected)

    lens.resolve(
        lens.requests["S1"],
        summary="  Updated the aggregation cell and reran the chart.  ",
    )

    assert lens.revision == 2
    [row] = requested(lens.history())
    [reply] = lens.synced_requests()
    assert reply == {
        "state": "replied",
        "id": "selection-1",
        "opening": row["opening"],
        # A selection request opened when its selection was made.
        "openedAt": "2026-07-14T11:58:00Z",
        "resolvedAt": row["resolvedAt"],
        "channel": "selection",
        "label": "S1",
        "note": "",
        "receipt": {"cellId": "cell-view"},
        "selection": {
            key: selected[key] for key in ("target", "anchor", "description")
        },
        "summary": "Updated the aggregation cell and reran the chart.",
    }
    assert row["summary"] == "Updated the aggregation cell and reran the chart."
    assert lens.synced_selections() == []


@pytest.mark.parametrize(
    ("summary", "error"),
    [
        pytest.param({}, TypeError, id="missing"),
        pytest.param({"summary": None}, TypeError, id="none"),
        pytest.param({"summary": "  "}, ValueError, id="blank"),
        pytest.param({"summary": "x" * 241}, ValueError, id="too-long"),
    ],
)
def test_resolve_without_a_summary_leaves_the_request_open(
    summary: dict[str, Any], error: type[Exception]
) -> None:
    lens = BrowserLens()
    lens.put(selection())

    with pytest.raises(error, match="summary"):
        lens.resolve(lens.requests["S1"], **summary)

    assert [request.label for request in lens.requests] == ["S1"]
    assert lens.synced_requests() == []
    assert lens.history() == []


def test_resolve_commits_multiple_selections_atomically() -> None:
    lens = BrowserLens()
    lens.put(selection())
    lens.put(selection(selection_id="selection-2", label="S2"))
    lens.put(selection(selection_id="selection-3", label="S3"))

    lens.resolve(
        lens.requests["S3"],
        lens.requests["S1"],
        summary="Updated and verified both requests.",
    )

    assert lens.revision == 4
    assert [item["id"] for item in lens.synced_selections()] == ["selection-2"]
    assert lens.synced_state()["currentSelectionId"] == "selection-2"
    history = requested(lens.history())
    assert [item["id"] for item in history] == ["selection-3", "selection-1"]
    assert len({item["resolvedAt"] for item in history}) == 1
    assert {(item["id"], item["label"]) for item in lens.synced_requests()} == {
        ("selection-3", "S3"),
        ("selection-1", "S1"),
    }


def test_browser_reopens_a_resolved_selection_in_its_document() -> None:
    lens = BrowserLens()
    selected = selection(note="Please align this label.")
    description = {
        "label": "Athletes",
        "detail": "Browser aggregation",
        "renderSource": {"path": "src/report.ts", "symbol": "summarize", "line": 12},
        "media": {"path": "report.pdf", "page": 2},
    }
    selected["description"] = description
    lens.put(selected)
    lens.resolve(
        lens.requests[selected["id"]],
        summary="Aligned the label and verified the chart.",
    )
    [entry] = lens.synced_requests()

    reopened = _reopen(lens, selected["id"], entry["opening"])

    assert reopened["revision"] == 3
    assert reopened["payload"] == {"selectionId": selected["id"]}
    assert lens.synced_requests() == []
    [restored] = lens.synced_selections()
    assert restored["description"] == description
    assert restored["snapshot"] == {"status": "pending"}
    assert restored["previousResolution"] == {
        "opening": entry["opening"],
        "summary": "Aligned the label and verified the chart.",
    }
    request = lens.current
    assert request is not None
    assert request.mark is not None
    assert request.mark.description == description


def test_browser_reopen_requires_a_recorded_resolution() -> None:
    lens = BrowserLens()
    lens.put(selection())
    lens.resolve(lens.requests["S1"], summary="Done.")

    code = lens.refused(
        "selection.reopen",
        _reopen_payload(lens, "selection-1", "e-unknown"),
    )

    assert code == "resolution_not_found"
    assert lens.revision == 2
    assert lens.synced_selections() == []
    assert len(lens.synced_requests()) == 1


def test_resolve_preserves_the_exact_protocol_selection_id() -> None:
    lens = BrowserLens()
    selection_id = " selection-1 "
    lens.put(selection(selection_id=selection_id))

    lens.resolve(lens.requests[selection_id], summary="Done.")

    assert [item["id"] for item in lens.synced_requests()] == [selection_id]
    assert lens.synced_selections() == []


def test_resolve_rejects_a_stale_request_without_changing_state() -> None:
    lens = BrowserLens()
    lens.put(selection(), image=png())
    stale = lens.requests["S1"]
    lens.put(selection(note="Check the other bar"))
    before = copy.deepcopy(lens.synced_state())
    sent_before = len(lens.sent)

    with pytest.raises(LensError) as error:
        lens.resolve(stale, summary="Done.")

    assert error.value.code == "revision_conflict"
    assert error.value.revision == 2
    assert lens.synced_state() == before
    assert len(lens.sent) == sent_before


def test_requests_read_before_another_selection_changed_still_resolve() -> None:
    lens = BrowserLens()
    lens.put(selection())
    first = lens.requests["S1"]
    lens.put(selection(selection_id="selection-2", label="S2"))
    requests = lens.requests

    lens.resolve(first, summary="Checked the first bar.")
    lens.resolve(requests["S2"], summary="Checked the second bar.")

    assert len(lens.requests) == 0


def test_resolve_rejects_an_unknown_request_without_changing_state() -> None:
    lens = BrowserLens()
    lens.put(selection())
    before = copy.deepcopy(lens.synced_state())

    missing = replace(lens.requests["S1"], id="selection-missing")

    with pytest.raises(LensError) as error:
        lens.resolve(lens.requests["S1"], missing, summary="Done.")

    assert error.value.code == "request_not_found"
    assert error.value.revision == 1
    assert lens.synced_state() == before


@pytest.mark.parametrize(
    ("summary", "error_type"),
    [
        (1, TypeError),
        ("x" * 241, ValueError),
        ("\U0001f642" * 121, ValueError),
        ("\ud800", ValueError),
    ],
)
def test_resolve_validates_the_summary_before_changing_state(
    summary: Any, error_type: type[Exception]
) -> None:
    lens = BrowserLens()
    lens.put(selection())
    before = copy.deepcopy(lens.synced_state())

    with pytest.raises(error_type):
        lens.resolve(lens.requests["S1"], summary=summary)

    assert lens.synced_state() == before


@pytest.mark.parametrize(
    ("requests", "message"),
    [((), "at least one request"), ((3,), "a Request, its label, or its ID")],
)
def test_resolve_takes_requests(requests: tuple[object, ...], message: str) -> None:
    lens = BrowserLens()
    lens.put(selection())
    before = copy.deepcopy(lens.synced_state())

    with pytest.raises(TypeError, match=message):
        lens.resolve(*cast(tuple[Request, ...], requests), summary="Done.")

    assert lens.synced_state() == before


def test_resolve_rejects_a_closed_lens() -> None:
    lens = BrowserLens()
    lens.put(selection())
    request = lens.requests["S1"]
    lens.close()

    with pytest.raises(LensError) as error:
        lens.resolve(request, summary="Done.")

    assert error.value.code == "lens_closed"
    assert error.value.revision == 1


def test_resolution_receipt_failure_does_not_roll_back_resolution() -> None:
    lens = FailingEventLens()
    lens.put(selection())

    lens.resolve(lens.requests["S1"], summary="Done.")

    assert lens.revision == 2
    assert lens.synced_state() == {
        "revision": 2,
        "nextLabel": "S2",
        "currentSelectionId": None,
        "selections": [],
    }
    assert [row["id"] for row in lens.history()] == ["selection-1"]


def test_resolve_commits_when_publishing_its_state_fails() -> None:
    lens = FailingPublishLens()
    lens.put(selection())
    lens.put(selection(selection_id="selection-2"))
    request = lens.requests["selection-1"]
    lens.fail_next_state_publish = True

    lens.resolve(request, summary="Done.")

    assert [request.id for request in lens.requests] == ["selection-2"]
    assert [row["id"] for row in lens.history()] == ["selection-1"]
    _activate(lens, "selection-2", revision=3)
    assert [item["id"] for item in lens.synced_selections()] == ["selection-2"]


def test_creation_activation_and_note_edits_define_current_selection() -> None:
    lens = BrowserLens()
    lens.put(selection())
    lens.put(selection(selection_id="selection-2", label="S2"))
    assert lens.synced_state()["currentSelectionId"] == "selection-2"

    activated = _activate(lens, "selection-1")
    assert activated["payload"] == {"selectionId": "selection-1"}
    assert lens.synced_state()["currentSelectionId"] == "selection-1"

    edited = copy.deepcopy(lens.synced_selections()[1])
    edited["note"] = "Use this selection."
    assert _try_put(lens, edited, image_action="preserve")["ok"] is True
    assert lens.synced_state()["currentSelectionId"] == "selection-2"


def test_deleting_current_falls_back_to_most_recent_remaining_selection() -> None:
    lens = BrowserLens()
    for index in range(3):
        lens.put(
            selection(selection_id=f"selection-{index + 1}", label=f"S{index + 1}")
        )
    _activate(lens, "selection-1")
    _activate(lens, "selection-3")

    _delete(lens, "selection-3")

    assert lens.synced_state()["currentSelectionId"] == "selection-1"
    _delete(lens, "selection-2")
    assert lens.synced_state()["currentSelectionId"] == "selection-1"
    _delete(lens, "selection-1")
    assert lens.synced_state()["currentSelectionId"] is None


def test_a_put_may_change_the_note_but_not_the_capture_or_identity() -> None:
    lens = BrowserLens()
    data = png()
    lens.put(selection(), image=data)
    edited = copy.deepcopy(lens.synced_selections()[0])
    edited["note"] = "Use the table ordering here."

    assert _try_put(lens, edited, image_action="preserve")["ok"] is True
    assert lens.synced_selections()[0]["note"] == edited["note"]
    assert lens.marks["S1"].image == data

    moved = copy.deepcopy(lens.synced_selections()[0])
    moved["anchor"]["x"] = 0.5
    renamed = copy.deepcopy(lens.synced_selections()[0])
    renamed["description"] = {"label": "Different result"}
    assert _try_put(lens, moved, image_action="preserve")["error"]["code"] == (
        "selection_capture_changed"
    )
    assert _try_put(lens, renamed, image_action="preserve")["error"]["code"] == (
        "selection_identity_changed"
    )
    assert lens.revision == 2


def test_outdated_snapshot_retains_capture_bytes() -> None:
    lens = BrowserLens()
    data = png()
    lens.put(selection(), image=data)
    outdated = copy.deepcopy(lens.synced_selections()[0])
    outdated["anchor"]["x"] = 0.5
    outdated["snapshot"]["status"] = "outdated"

    assert _try_put(lens, outdated, image_action="preserve")["ok"] is True

    mark = lens.marks["S1"]
    assert mark.at[0] == 0.5
    assert mark.image == data
    assert lens.synced_selections()[0]["snapshot"]["status"] == "outdated"


def test_every_mutation_rejects_stale_revision_before_changing_state() -> None:
    lens = BrowserLens()
    lens.put(selection())
    stale = {"selectionId": "selection-1", "expectedRevision": 0}

    stale_put = _try_put(
        lens,
        copy.deepcopy(lens.synced_selections()[0]),
        image_action="preserve",
        revision=0,
    )

    assert stale_put["error"]["code"] == "revision_conflict"
    assert lens.refused("selection.activate", stale) == "revision_conflict"
    assert lens.refused("selection.delete", stale) == "revision_conflict"
    assert lens.revision == 1
    assert lens.synced_state()["currentSelectionId"] == "selection-1"


def test_a_failed_state_publication_keeps_the_committed_change() -> None:
    lens = FailingPublishLens()
    data = png()
    lens.fail_next_state_publish = True

    lens.put(selection(), image=data)

    assert lens.revision == 0
    assert lens.marks["S1"].image == data
    _activate(lens, "selection-1", revision=1)
    assert lens.revision == 2


def _try_put(
    lens: BrowserLens,
    value: dict[str, Any],
    *,
    image_action: str = "clear",
    image: bytes | None = None,
    revision: int | None = None,
) -> dict[str, Any]:
    return lens.respond(
        "selection.put",
        {
            "selection": value,
            "expectedRevision": lens.revision if revision is None else revision,
            "imageAction": image_action,
            "commit": False,
        },
        buffers=() if image is None else [image],
    )


def _activate(
    lens: BrowserLens, selection_id: str, *, revision: int | None = None
) -> dict[str, Any]:
    return lens.command(
        "selection.activate",
        {
            "selectionId": selection_id,
            "expectedRevision": lens.revision if revision is None else revision,
        },
    )


def _delete(lens: BrowserLens, selection_id: str) -> dict[str, Any]:
    return lens.command(
        "selection.delete",
        {"selectionId": selection_id, "expectedRevision": lens.revision},
    )


def _reopen_payload(
    lens: BrowserLens, selection_id: str, opening: str | None
) -> dict[str, Any]:
    return {
        "selectionId": selection_id,
        "opening": opening,
        "documentId": "document-2",
        "documentPath": "/reloaded",
        "expectedRevision": lens.revision,
    }


def _reopen(
    lens: BrowserLens, selection_id: str, opening: str | None
) -> dict[str, Any]:
    return lens.command(
        "selection.reopen", _reopen_payload(lens, selection_id, opening)
    )
