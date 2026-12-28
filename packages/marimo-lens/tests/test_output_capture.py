from __future__ import annotations

import base64
import hashlib
from collections.abc import Mapping, Sequence
from typing import Any, cast

import pytest
from marimo_lens import LensError
from marimo_lens._adapters.anywidget.protocol.messages import PROTOCOL_VERSION

from tests.support.browser import BrowserLens
from tests.support.factories import marimo_mime, png, selection, start_capture
from tests.support.kernel import CodeModeCell


class FailingCaptureLens(BrowserLens):
    def send(
        self,
        content: dict[str, Any],
        buffers: Sequence[bytes | bytearray | memoryview] | None = None,
    ) -> None:
        if content.get("type") == "output.capture":
            raise RuntimeError("browser disconnected")
        super().send(content, buffers)


class Clock:
    """Stands in for the monotonic clock that capture deadlines read."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import marimo_lens._adapters.anywidget.capture as capture_module

        self.now = 1_000.0
        monkeypatch.setattr(capture_module, "monotonic", lambda: self.now)

    def pass_deadline(self) -> None:
        self.now += 21.0


def test_cell_image_reuses_pending_capture_and_consumes_completed_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    data = png(3, 2)

    start_capture(lens, "cell-view")
    command = _capture_commands(lens)[0]
    start_capture(lens, "cell-view")
    assert len(_capture_commands(lens)) == 1
    assert command["payload"] == {"viewId": "view-1", "outputCellId": "cell-view"}

    _reply(lens, command, data=data, width=3, height=2)

    assert lens.cell_image("cell-view") == data
    start_capture(lens, "cell-view")
    assert len(_capture_commands(lens)) == 2


def test_cell_image_with_one_view_captures_there_without_naming_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens(displayed=False)
    lens.display("page", view_key="studio:sales")

    start_capture(lens, "cell-view")

    assert _capture_commands(lens)[0]["payload"] == {
        "viewId": "page",
        "outputCellId": "cell-view",
    }


def test_cell_image_names_the_views_when_several_show_the_lens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    lens.display("page", document_path="/apps/sales", view_key="studio:sales")

    with pytest.raises(LensError) as raised:
        lens.cell_image("cell-view")

    assert raised.value.code == "view_ambiguous"
    assert "'document:view-1' at /" in str(raised.value)
    assert "'studio:sales' at /apps/sales" in str(raised.value)
    assert _capture_commands(lens) == []


def test_named_view_captures_and_another_views_reply_is_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    lens.display("page", view_key="studio:sales")
    page = png(4, 2)

    start_capture_in(lens, "cell-view", view="studio:sales")
    command = _capture_commands(lens)[0]
    assert command["payload"]["viewId"] == "page"
    _reply(lens, command, data=png(3, 2), width=3, view_id="view-1")
    _fail_reply(
        lens, command, code="output_unavailable", message="No.", view_id="view-1"
    )
    start_capture_in(lens, "cell-view", view="studio:sales")
    _reply(lens, command, data=page, width=4, view_id="page")

    assert lens.cell_image("cell-view", view="studio:sales") == page
    assert len(_capture_commands(lens)) == 1


def test_a_document_id_names_its_view(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    lens.display("page", view_key="studio:sales")

    start_capture_in(lens, "cell-view", view="document:view-1")

    assert _capture_commands(lens)[0]["payload"]["viewId"] == "view-1"


def test_a_request_captures_in_the_document_it_was_made_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens(displayed=False)
    lens.display("page", view_key="studio:sales", source_key="sales.py")
    lens.display("notebook", document_id="document-1")
    evidence = png(5, 3)
    lens.put(selection(), image=evidence)
    request = lens.requests["S1"]

    start_capture_in(lens, "cell-view", view=request)
    command = _capture_commands(lens)[0]
    assert command["payload"]["viewId"] == "notebook"
    fresh = png(6, 3)
    _reply(lens, command, data=fresh, width=6, height=3, view_id="notebook")

    assert lens.cell_image("cell-view", view=request.mark) == fresh
    mark = lens.requests["S1"].mark
    assert mark is not None
    assert mark.image == evidence


def test_a_request_from_a_reloaded_page_captures_in_its_view(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    lens.display("before-reload", document_id="document-1", view_key="studio:sales")
    lens.put(selection(target=_target(viewKey="studio:sales")))
    request = lens.requests["S1"]
    lens.hide("before-reload")
    lens.display("after-reload", document_id="document-2", view_key="studio:sales")

    start_capture_in(lens, "cell-view", view=request)

    assert _capture_commands(lens)[0]["payload"]["viewId"] == "after-reload"


def test_a_request_whose_view_is_closed_or_open_twice_names_the_open_views(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    lens.display("page", document_id="document-1", view_key="studio:sales")
    lens.put(selection(target=_target(viewKey="studio:sales")))
    request = lens.requests["S1"]
    lens.hide("page")

    with pytest.raises(LensError) as closed:
        lens.cell_image("cell-view", view=request)
    assert closed.value.code == "view_unavailable"
    assert "S1 was made in is closed" in str(closed.value)
    assert "'document:view-1' at /" in str(closed.value)

    lens.display("tab-1", view_key="studio:sales")
    lens.display("tab-2", view_key="studio:sales")
    with pytest.raises(LensError) as twice:
        lens.cell_image("cell-view", view=request)
    assert twice.value.code == "view_ambiguous"
    assert "'document:tab-1' at /, 'document:tab-2' at /" in str(twice.value)
    assert _capture_commands(lens) == []


def test_a_request_skips_its_document_once_that_shows_another_view(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens(displayed=False)
    lens.display("sales", document_id="document-1", view_key="studio:sales")
    lens.put(selection(target=_target(viewKey="studio:sales")))
    request = lens.requests["S1"]
    lens.hide("sales")
    lens.display("costs", document_id="document-1", view_key="studio:costs")

    with pytest.raises(LensError) as repurposed:
        lens.cell_image("cell-view", view=request)
    assert repurposed.value.code == "view_unavailable"
    assert "now shows another view or source" in str(repurposed.value)
    assert "closed" not in str(repurposed.value)
    assert "'studio:costs' at /" in str(repurposed.value)
    assert _capture_commands(lens) == []

    lens.display("reloaded", document_id="document-2", view_key="studio:sales")
    start_capture_in(lens, "cell-view", view=request)
    assert _capture_commands(lens)[0]["payload"]["viewId"] == "reloaded"


@pytest.mark.parametrize(
    "target",
    [
        {"kind": "notebook"},
        {"kind": "notebook", "sourceKey": "sales.py"},
        {"kind": "dom", "sources": [], "domSelector": "#revenue"},
    ],
    ids=["cell", "cell-of-a-source", "element"],
)
def test_a_request_captures_in_its_document_after_the_page_changed_path(
    monkeypatch: pytest.MonkeyPatch, target: dict[str, Any]
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    # The page announced its path once. The app then moved without a reload.
    lens.display(
        "app",
        document_id="document-1",
        document_path="/sales",
        source_key=target.get("sourceKey"),
    )
    lens.put(selection(target={**_target(), **target, "documentPath": "/costs"}))

    start_capture_in(lens, "cell-view", view=lens.requests["S1"])

    assert _capture_commands(lens)[0]["payload"]["viewId"] == "app"


def test_a_request_prefers_its_document_over_a_reload_with_the_same_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens(displayed=False)
    lens.display("reloaded", document_id="document-2", view_key="studio:sales")
    lens.display("origin", document_id="document-1", view_key="studio:sales")
    lens.put(selection(target=_target(viewKey="studio:sales")))

    start_capture_in(lens, "cell-view", view=lens.requests["S1"])

    assert _capture_commands(lens)[0]["payload"]["viewId"] == "origin"


def test_an_unknown_view_name_lists_the_open_views(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()

    with pytest.raises(LensError) as raised:
        lens.cell_image("cell-view", view="studio:sales")

    assert raised.value.code == "view_unavailable"
    assert "No open browser view is named 'studio:sales'" in str(raised.value)
    assert "'document:view-1' at /" in str(raised.value)


def test_polling_with_another_view_while_a_capture_is_pending_is_busy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    lens.display("page", view_key="studio:sales")
    start_capture_in(lens, "cell-view", view="studio:sales")

    with pytest.raises(LensError) as raised:
        lens.cell_image("cell-view", view="document:view-1")

    assert raised.value.code == "capture_busy"
    assert "lens.cell_image('cell-view', view='studio:sales')" in str(raised.value)
    assert len(_capture_commands(lens)) == 1


def test_capture_fails_when_its_view_closes_and_ignores_its_late_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    lens.display("page", view_key="studio:sales")
    start_capture_in(lens, "cell-view", view="studio:sales")
    command = _capture_commands(lens)[0]

    lens.hide("view-1")
    start_capture_in(lens, "cell-view", view="studio:sales")
    lens.hide("page")
    _reply(lens, command, data=png(), view_id="page")

    with pytest.raises(LensError) as raised:
        lens.cell_image("cell-view", view="studio:sales")
    assert raised.value.code == "browser_unavailable"
    assert "closed" in str(raised.value)


def _request_in_two_pages(lens: BrowserLens) -> Any:
    """A request made in page `a`, with page `b` showing the same view."""

    lens.display("a", document_id="document-1", view_key="studio:sales")
    lens.put(selection(target=_target(viewKey="studio:sales")))
    lens.display("b", document_id="document-2", view_key="studio:sales")
    lens.answer("a", "b")
    return lens.requests["S1"]


def _leave_unanswered(lens: BrowserLens, clock: Clock, *, view: Any) -> None:
    """Start a capture that its page never answers, and read the timeout."""

    start_capture_in(lens, "cell-view", view=view)
    clock.pass_deadline()
    with pytest.raises(LensError) as raised:
        lens.cell_image("cell-view", view=view)
    assert raised.value.code == "capture_timeout"


def test_a_page_that_left_without_withdrawing_yields_once_it_leaves_a_capture_unanswered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock(monkeypatch)
    _install_runtime(monkeypatch)
    lens = BrowserLens(displayed=False)
    request = _request_in_two_pages(lens)

    _leave_unanswered(lens, clock, view=request)
    start_capture_in(lens, "cell-view", view=request)

    assert [command["payload"]["viewId"] for command in _capture_commands(lens)] == [
        "a",
        "b",
    ]


def _questions(lens: BrowserLens) -> int:
    """How often the kernel asked its views to announce themselves."""

    return sum(
        content.get("type") == "output.capture.announce"
        for content, _buffers in lens.sent
    )


def test_a_reloaded_page_keeps_its_name_and_its_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens(displayed=False)
    lens.display("before", document_id="document-1", view_key="page")
    lens.put(selection(target=_target(viewKey="page")))
    assert _questions(lens) == 0
    # The page reloads and its goodbye never arrives.
    lens.display("after", document_id="document-2", view_key="page")
    assert _questions(lens) == 1
    lens.answer("after")

    start_capture_in(lens, "cell-view", view="page")
    _reply(lens, _capture_commands(lens)[0], data=png(), view_id="after")
    lens.cell_image("cell-view", view="page")
    start_capture_in(lens, "cell-view", view=lens.requests["S1"])

    assert [command["payload"]["viewId"] for command in _capture_commands(lens)] == [
        "after",
        "after",
    ]


@pytest.mark.parametrize("answers", [(), ("tab-1", "tab-2")], ids=["none", "both"])
def test_two_pages_of_one_view_stay_ambiguous_until_one_stops_answering(
    monkeypatch: pytest.MonkeyPatch, answers: tuple[str, ...]
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens(displayed=False)
    lens.display("tab-1", view_key="page")
    lens.display("tab-2", view_key="page")
    lens.answer(*answers)

    with pytest.raises(LensError) as raised:
        lens.cell_image("cell-view", view="page")
    assert raised.value.code == "view_ambiguous"
    assert "'document:tab-1' at /, 'document:tab-2' at /" in str(raised.value)

    # The refusal asked again, and a tab that closed in silence stays silent.
    lens.answer("tab-2")
    start_capture_in(lens, "cell-view", view="page")
    assert _capture_commands(lens)[0]["payload"]["viewId"] == "tab-2"


def test_a_request_from_a_page_that_closed_in_silence_names_the_views_that_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens(displayed=False)
    lens.display("page", document_id="document-1", view_key="page")
    lens.put(selection(target=_target(viewKey="page")))
    lens.display("editor")
    lens.answer("editor")

    with pytest.raises(LensError) as raised:
        lens.cell_image("cell-view", view=lens.requests["S1"])

    assert raised.value.code == "view_unavailable"
    assert "S1 was made in is closed" in str(raised.value)
    assert "open view: 'document:editor' at /." in str(raised.value)

    lens.answer("page")
    start_capture_in(lens, "cell-view", view=lens.requests["S1"])
    assert _capture_commands(lens)[0]["payload"]["viewId"] == "page"


def test_without_a_view_the_page_that_answers_captures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock(monkeypatch)
    _install_runtime(monkeypatch)
    lens = BrowserLens(displayed=False)
    _request_in_two_pages(lens)

    _leave_unanswered(lens, clock, view="document-1")
    start_capture(lens, "cell-view")

    assert _capture_commands(lens)[-1]["payload"]["viewId"] == "b"


def test_one_page_that_left_a_capture_unanswered_still_captures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock(monkeypatch)
    _install_runtime(monkeypatch)
    lens = BrowserLens()

    _leave_unanswered(lens, clock, view=None)
    start_capture(lens, "cell-view")

    assert [command["payload"]["viewId"] for command in _capture_commands(lens)] == [
        "view-1",
        "view-1",
    ]


def test_a_page_that_reports_its_own_timeout_keeps_the_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens(displayed=False)
    request = _request_in_two_pages(lens)

    start_capture_in(lens, "cell-view", view=request)
    _fail_reply(
        lens,
        _capture_commands(lens)[0],
        code="capture_timeout",
        message="Output capture did not finish within 15 seconds",
        view_id="a",
    )
    with pytest.raises(LensError) as raised:
        lens.cell_image("cell-view", view=request)
    assert raised.value.code == "capture_timeout"
    start_capture_in(lens, "cell-view", view=request)

    assert _capture_commands(lens)[-1]["payload"]["viewId"] == "a"


def test_a_page_restored_during_its_capture_keeps_the_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock(monkeypatch)
    _install_runtime(monkeypatch)
    lens = BrowserLens(displayed=False)
    request = _request_in_two_pages(lens)

    start_capture_in(lens, "cell-view", view=request)
    # The back-forward cache aborted the capture, and the unready never left
    # the page. Restoring it announces the same view again.
    lens.display("a", document_id="document-1", view_key="studio:sales")
    clock.pass_deadline()
    with pytest.raises(LensError):
        lens.cell_image("cell-view", view=request)
    start_capture_in(lens, "cell-view", view=request)

    assert _capture_commands(lens)[-1]["payload"]["viewId"] == "a"


@pytest.mark.parametrize("signal", ["reply", "ready"])
def test_a_page_that_speaks_after_its_deadline_gets_the_request_back(
    monkeypatch: pytest.MonkeyPatch, signal: str
) -> None:
    clock = Clock(monkeypatch)
    _install_runtime(monkeypatch)
    lens = BrowserLens(displayed=False)
    request = _request_in_two_pages(lens)

    _leave_unanswered(lens, clock, view=request)
    if signal == "reply":
        _reply(lens, _capture_commands(lens)[0], data=png(), view_id="a")
    else:
        lens.display("a", document_id="document-1", view_key="studio:sales")
    start_capture_in(lens, "cell-view", view=request)

    assert _capture_commands(lens)[-1]["payload"]["viewId"] == "a"


def test_a_reply_to_an_earlier_capture_does_not_answer_the_next(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    start_capture(lens, "cell-view")
    first = _capture_commands(lens)[0]
    _fail_reply(lens, first, code="output_unavailable", message="No output.")
    with pytest.raises(LensError):
        lens.cell_image("cell-view")
    start_capture(lens, "cell-view")
    second = _capture_commands(lens)[1]

    _reply(lens, first, data=png())
    start_capture(lens, "cell-view")
    data = png(3, 2)
    _reply(lens, second, data=data, width=3, height=2)

    assert lens.cell_image("cell-view") == data
    assert len(_capture_commands(lens)) == 2


@pytest.mark.parametrize(
    ("view", "error_type", "message"),
    [
        (1, TypeError, "view must be a view name, or a Request or Mark"),
        ("", ValueError, "view"),
        ("x" * 129, ValueError, "view"),
    ],
)
def test_cell_image_validates_the_view(
    monkeypatch: pytest.MonkeyPatch,
    view: object,
    error_type: type[Exception],
    message: str,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()

    with pytest.raises(error_type, match=message):
        lens.cell_image("cell-view", view=cast(Any, view))


def test_a_selection_without_a_document_names_no_view(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    lens.put(selection(target={"kind": "notebook", "cellIds": ["cell-view"]}))

    with pytest.raises(ValueError, match="S1 names none"):
        lens.cell_image("cell-view", view=lens.requests["S1"])
    assert _capture_commands(lens) == []


def test_completed_cell_image_displays_as_png_in_marimo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    data = png(3, 2)
    start_capture(lens, "cell-view")
    _reply(lens, _capture_commands(lens)[0], data=data, width=3, height=2)

    image = lens.cell_image("cell-view")

    assert marimo_mime(image) == (
        "image/png",
        "data:image/png;base64," + base64.b64encode(data).decode(),
    )


def test_a_selection_change_keeps_the_pending_capture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    data = png()
    start_capture(lens, "cell-view")
    command = _capture_commands(lens)[0]

    lens.put(selection())
    _reply(lens, command, data=data)

    assert lens.cell_image("cell-view") == data
    assert len(_capture_commands(lens)) == 1


def test_cell_image_takes_a_code_mode_cell(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()

    start_capture(lens, CodeModeCell("cell-view"))

    assert _capture_commands(lens)[0]["payload"] == {
        "viewId": "view-1",
        "outputCellId": "cell-view",
    }


@pytest.mark.parametrize(
    ("browser_code", "error_code"),
    [
        ("output_unavailable", "output_unavailable"),
        ("browser_unavailable", "browser_unavailable"),
        ("capture_timeout", "capture_timeout"),
        ("implementation_detail", "capture_failed"),
    ],
)
def test_cell_image_raises_one_bounded_capture_failure(
    monkeypatch: pytest.MonkeyPatch,
    browser_code: str,
    error_code: str,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    start_capture(lens, "cell-view")
    _fail_reply(
        lens,
        _capture_commands(lens)[0],
        code=browser_code,
        message="The cell output cannot be captured.",
    )

    with pytest.raises(LensError) as raised:
        lens.cell_image("cell-view")

    assert raised.value.code == error_code
    assert str(raised.value) == f"{error_code}: The cell output cannot be captured."
    start_capture(lens, "cell-view")
    assert len(_capture_commands(lens)) == 2


def test_different_cell_is_rejected_while_capture_is_pending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch, "cell-view", "cell-other")
    lens = BrowserLens()
    start_capture(lens, "cell-view")
    first = _capture_commands(lens)[0]

    with pytest.raises(LensError) as raised:
        lens.cell_image("cell-other")

    assert raised.value.code == "capture_busy"
    assert "cell 'cell-view'" in str(raised.value)
    assert "Poll it with lens.cell_image('cell-view')" in str(raised.value)
    assert len(_capture_commands(lens)) == 1

    data = png()
    _reply(lens, first, data=data)
    assert lens.cell_image("cell-view") == data
    start_capture(lens, "cell-other")
    assert len(_capture_commands(lens)) == 2


def test_invalid_capture_response_raises_capture_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    start_capture(lens, "cell-view")

    _reply(lens, _capture_commands(lens)[0], data=png(), cell_id="cell-other")

    with pytest.raises(LensError) as raised:
        lens.cell_image("cell-view")
    assert raised.value.code == "capture_failed"


def test_unrelated_response_does_not_change_the_pending_capture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    start_capture(lens, "cell-view")
    command = dict(_capture_commands(lens)[0])
    command["requestId"] = "another-request"

    _reply(lens, command, data=png())

    start_capture(lens, "cell-view")
    assert len(_capture_commands(lens)) == 1


def test_malformed_readiness_event_keeps_pending_capture_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    try:
        start_capture(lens, "cell-view")
        command = _capture_commands(lens)[0]
        lens._handle_lens_message(
            lens,
            {
                "protocol": "marimo-lens.event",
                "version": PROTOCOL_VERSION,
                "type": {},
                "payload": {},
            },
            (),
        )
        data = png()
        _reply(lens, command, data=data)

        assert lens.cell_image("cell-view") == data
    finally:
        lens.close()


def test_timed_out_capture_ignores_a_late_response_and_frees_the_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock(monkeypatch)
    _install_runtime(monkeypatch, "cell-view", "cell-other")
    lens = BrowserLens()
    start_capture(lens, "cell-view")
    command = _capture_commands(lens)[0]

    clock.pass_deadline()
    _reply(lens, command, data=png())

    with pytest.raises(LensError) as raised:
        lens.cell_image("cell-view")
    assert raised.value.code == "capture_timeout"
    start_capture(lens, "cell-other")
    assert len(_capture_commands(lens)) == 2


def test_timed_out_capture_does_not_block_another_cell(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock(monkeypatch)
    _install_runtime(monkeypatch, "cell-view", "cell-other")
    lens = BrowserLens()
    start_capture(lens, "cell-view")

    clock.pass_deadline()

    start_capture(lens, "cell-other")
    assert len(_capture_commands(lens)) == 2


def test_a_capture_completed_before_its_deadline_is_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock(monkeypatch)
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    data = png()
    start_capture(lens, "cell-view")
    command = _capture_commands(lens)[0]

    _reply(lens, command, data=data)
    clock.pass_deadline()

    assert lens.cell_image("cell-view") == data


@pytest.mark.parametrize(
    ("runtime_status", "code"),
    [("missing", "cell_not_found"), ("unavailable", "runtime_unavailable")],
)
def test_cell_image_requires_an_exact_runtime_cell(
    monkeypatch: pytest.MonkeyPatch,
    runtime_status: str,
    code: str,
) -> None:
    from marimo_lens._adapters.marimo_kernel.reads import KernelReads

    monkeypatch.setattr(
        KernelReads,
        "cell_status",
        lambda _self, _cell_id: runtime_status,
    )
    lens = BrowserLens()

    with pytest.raises(LensError) as raised:
        lens.cell_image("cell-view")

    assert raised.value.code == code
    assert _capture_commands(lens) == []


@pytest.mark.parametrize("displayed", [False, True], ids=["never", "then-unready"])
def test_cell_image_needs_a_displayed_browser(
    monkeypatch: pytest.MonkeyPatch, displayed: bool
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens(displayed=displayed)
    if displayed:
        start_capture(lens, "cell-view")
        lens.hide("view-1")

    with pytest.raises(LensError) as raised:
        lens.cell_image("cell-view")

    assert raised.value.code == "browser_unavailable"


def test_capture_send_failure_raises_immediately(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = FailingCaptureLens()

    with pytest.raises(LensError) as raised:
        lens.cell_image("cell-view")

    assert raised.value.code == "capture_failed"


def test_close_releases_cell_image_capture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    start_capture(lens, "cell-view")
    command = _capture_commands(lens)[0]

    lens.close()
    _reply(lens, command, data=png())

    with pytest.raises(LensError) as raised:
        lens.cell_image("cell-view")
    assert raised.value.code == "lens_closed"


@pytest.mark.parametrize(
    ("value", "error_type", "message"),
    [
        (1, TypeError, "cell must be a cell ID or a cell"),
        ("", ValueError, "nonblank cell ID"),
        ("x" * 129, ValueError, "at most 128 UTF-16 code units"),
    ],
)
def test_cell_image_validates_the_cell(
    monkeypatch: pytest.MonkeyPatch,
    value: object,
    error_type: type[Exception],
    message: str,
) -> None:
    _install_runtime(monkeypatch)
    lens = BrowserLens()

    with pytest.raises(error_type, match=message):
        lens.cell_image(cast(Any, value))


def start_capture_in(lens: BrowserLens, cell: str, *, view: Any) -> None:
    """Ask a chosen view for a cell image it has not sent yet."""

    with pytest.raises(LensError) as raised:
        lens.cell_image(cell, view=view)
    assert raised.value.code == "capture_pending"


def _target(**keys: str) -> dict[str, Any]:
    """A notebook target made in `document-1`, under the host's view keys."""

    return {
        "kind": "notebook",
        "cellIds": ["cell-view"],
        "documentId": "document-1",
        "documentPath": "/",
        **keys,
    }


def _install_runtime(
    monkeypatch: pytest.MonkeyPatch,
    *cell_ids: str,
) -> None:
    from marimo_lens._adapters.marimo_kernel.reads import KernelReads

    available = cell_ids or ("cell-view",)
    monkeypatch.setattr(
        KernelReads,
        "cell_status",
        lambda _self, cell_id: "available" if cell_id in available else "missing",
    )


def _capture_commands(lens: BrowserLens) -> list[dict[str, Any]]:
    return [
        content
        for content, _buffers in lens.sent
        if content.get("type") == "output.capture"
    ]


def _reply(
    lens: BrowserLens,
    command: Mapping[str, Any],
    *,
    data: bytes,
    width: int = 2,
    height: int = 2,
    cell_id: str | None = None,
    view_id: str = "view-1",
) -> None:
    payload = command["payload"]
    assert isinstance(payload, Mapping)
    lens._handle_lens_message(
        lens,
        {
            "protocol": "marimo-lens.response",
            "version": PROTOCOL_VERSION,
            "requestId": command["requestId"],
            "ok": True,
            "revision": 0,
            "payload": {
                "outputCellId": payload["outputCellId"] if cell_id is None else cell_id,
                "viewId": view_id,
                "image": {
                    "status": "available",
                    "id": f"image:{command['requestId']}",
                    "mediaType": "image/png",
                    "width": width,
                    "height": height,
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "capturedAt": "2026-07-18T12:00:00Z",
                },
            },
        },
        [data],
    )


def _fail_reply(
    lens: BrowserLens,
    command: Mapping[str, Any],
    *,
    code: str,
    message: str,
    view_id: str = "view-1",
) -> None:
    payload = command["payload"]
    assert isinstance(payload, Mapping)
    lens._handle_lens_message(
        lens,
        {
            "protocol": "marimo-lens.response",
            "version": PROTOCOL_VERSION,
            "requestId": command["requestId"],
            "ok": False,
            "revision": 0,
            "payload": {"outputCellId": payload["outputCellId"], "viewId": view_id},
            "error": {"code": code, "message": message},
        },
        [],
    )


def test_cell_image_needs_no_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    def refuse(self: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", refuse)
    _install_runtime(monkeypatch)
    lens = BrowserLens()
    data = png()

    start_capture(lens, "cell-view")
    _reply(lens, _capture_commands(lens)[0], data=data)

    assert lens.cell_image("cell-view") == data
