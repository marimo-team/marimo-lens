from __future__ import annotations

import gc
import threading
import weakref
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import comm
import ipywidgets
import pytest
from marimo._runtime.cell_lifecycle_registry import CellLifecycleRegistry
from marimo_lens import Lens, LensError, mount
from marimo_lens._adapters.anywidget.protocol.messages import PROTOCOL_VERSION

from tests.support.browser import BrowserLens
from tests.support.kernel import FakeNotebook


@pytest.fixture
def trail_lens(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[Lens, CellLifecycleRegistry, list[dict[str, Any]]]]:
    lens = mount()
    messages: list[dict[str, Any]] = []
    monkeypatch.setattr(lens, "send", lambda message, **_: messages.append(message))
    registry = CellLifecycleRegistry()
    context = SimpleNamespace(
        graph=SimpleNamespace(
            cells={"first": object(), "second": object()}, lock=threading.Lock()
        ),
        cell_lifecycle_registry=registry,
    )
    monkeypatch.setattr("marimo._runtime.context.get_context", lambda: context)
    yield lens, registry, messages
    lens.close()


def test_new_trail_releases_previous_watch_and_invalidation_is_scoped(
    trail_lens: Any,
) -> None:
    lens, registry, messages = trail_lens
    lens.reveal([{"target": "first", "label": "Question"}], duration_ms=None)
    previous_id = messages[-1]["payload"]["id"]
    lens.reveal([{"target": "second", "label": "Answer"}], duration_ms=None)
    current_id = messages[-1]["payload"]["id"]
    assert current_id != previous_id
    registry.dispose("first", deletion=False)
    assert messages[-1]["type"] == "attention.reveal"
    registry.dispose("second", deletion=True)
    assert messages[-1] == {
        "protocol": "marimo-lens.event",
        "version": PROTOCOL_VERSION,
        "type": "attention.trail.stop",
        "payload": {"trailId": current_id},
    }
    assert not any(registry.registry.values())


def test_missing_cell_rejects_the_entire_trail(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    sent = len(lens.sent)

    with pytest.raises(LensError) as error:
        lens.reveal(
            [
                {"target": "cell-net", "label": "Question"},
                {"target": "missing", "label": "Answer"},
            ],
            duration_ms=None,
        )

    assert error.value.code == "cell_not_found"
    assert len(lens.sent) == sent
    lens.close()


def test_replacement_attention_and_close_release_watches(trail_lens: Any) -> None:
    lens, registry, messages = trail_lens
    lens.reveal([{"target": "first", "label": "Question"}], duration_ms=None)
    lens.reveal("second", duration_ms=1000)
    assert [cell for cell, watches in registry.registry.items() if watches] == [
        "second"
    ]
    assert messages[-1]["type"] == "attention.reveal"
    lens.close()
    assert not any(registry.registry.values())
    with pytest.raises(LensError, match="closed"):
        lens.reveal([{"target": "first", "label": "Question"}], duration_ms=None)


@pytest.mark.parametrize("target", ["first", [{"target": "first"}]])
def test_single_and_sequence_reveals_share_the_same_held_contract(
    trail_lens: Any, target: Any
) -> None:
    lens, registry, messages = trail_lens
    lens.reveal(target, duration_ms=None)
    assert messages[-1]["payload"]["steps"] == [
        {"address": {"kind": "cell", "cellId": "first"}}
    ]
    assert "durationMs" not in messages[-1]["payload"]
    registry.dispose("first", deletion=False)
    assert messages[-1]["type"] == "attention.trail.stop"


def test_bare_cells_reveal_as_unlabeled_steps(trail_lens: Any) -> None:
    lens, _registry, messages = trail_lens
    lens.reveal(
        ["first", SimpleNamespace(id="second")],
        duration_ms=None,
    )
    assert messages[-1]["payload"]["steps"] == [
        {"address": {"kind": "cell", "cellId": "first"}},
        {"address": {"kind": "cell", "cellId": "second"}},
    ]


@pytest.mark.parametrize(
    "steps, kwargs, error",
    [
        ([], {}, ValueError),
        ([{"target": "first"}] * 17, {}, ValueError),
        ([{"target": "first"}], {"label": "Ambiguous"}, TypeError),
        (
            [{"target": "first"}, {"target": "second", "message": "x" * 1001}],
            {},
            ValueError,
        ),
        ([{"target": "first", "unexpected": True}], {}, TypeError),
        ([42], {}, TypeError),
    ],
)
def test_invalid_reveal_steps_preserve_current_attention(
    trail_lens: Any, steps: Any, kwargs: Any, error: type[Exception]
) -> None:
    lens, registry, messages = trail_lens
    lens.reveal("first", duration_ms=None)
    current_id = messages[-1]["payload"]["id"]
    with pytest.raises(error):
        lens.reveal(steps, duration_ms=None, **kwargs)
    assert len(messages) == 1
    registry.dispose("first", deletion=False)
    assert messages[-1]["payload"] == {"trailId": current_id}


class _Unretained(weakref.WeakValueDictionary[str, Any]):
    """A widget or comm registry that drops what nothing else holds."""

    # Widget.__del__ closes the comm after the registry dropped it.
    def pop(self, key: str, default: Any = None) -> Any:
        return super().pop(key, default)


class _Runtime:
    pass


def test_a_lens_collected_with_its_runtime_releases_the_watch_of_its_trail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = CellLifecycleRegistry()
    context = SimpleNamespace(
        ui_element_registry=_Runtime(),
        graph=SimpleNamespace(cells={"first": object()}, lock=threading.Lock()),
        cell_lifecycle_registry=registry,
    )
    monkeypatch.setattr("marimo._runtime.context.get_context", lambda: context)
    # A plain comm in place of the one marimo's widget hooks make, which its
    # comm manager and cell lifecycle hold.
    monkeypatch.setattr(comm, "create_comm", comm.DummyComm)
    monkeypatch.setattr(ipywidgets.Widget, "_widget_construction_callback", None)
    monkeypatch.setattr("ipywidgets.widgets.widget._instances", _Unretained())
    monkeypatch.setattr(comm.get_comm_manager(), "comms", _Unretained())
    # Inline assets keep anywidget's file watchers from holding the Lens.
    monkeypatch.setattr(Lens, "_esm", str(Lens._esm))
    monkeypatch.setattr(Lens, "_css", str(Lens._css))
    lens = mount()
    lens.send = lambda *_, **__: None
    lens.reveal([{"target": "first", "label": "Question"}], duration_ms=None)
    assert any(registry.registry.values())
    collected = weakref.ref(lens)

    # The runtime ends, and with it the Lens it held.
    context.ui_element_registry = None
    del lens
    gc.collect()

    assert collected() is None
    assert not any(registry.registry.values())
