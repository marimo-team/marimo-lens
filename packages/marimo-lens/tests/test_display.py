"""A host page finds the runtime's Lens in the widget messages marimo already sends.

`Page` does what [Lens in a host page](../../../docs/hosts.md) asks
of a host against a real `marimo edit` server: it follows the notebook's
messages, finds the model by `_display` alone, and runs no code.
"""

from __future__ import annotations

import contextlib
import json
import pathlib
import threading
from collections.abc import Callable, Generator
from typing import Any

import pytest
from marimo._core import protocol
from marimo_lens._adapters.marimo_host.transport import Endpoint
from websockets.sync.client import ClientConnection, connect

from tests.support.host import change, claimed, marimo_edit, post, settle, widget_model

NOTEBOOK = "import marimo\n\napp = marimo.App()\n"
RUNNING = """\
import pathlib
import time

pathlib.Path({started!r}).touch()
while not pathlib.Path({release!r}).exists():
    time.sleep(0.01)
"""


class Page:
    """The model a host mounts, folded from the `runtime` and `marimo` events."""

    def __init__(self) -> None:
        self.model: str | None = None
        self.display: dict[str, Any] = {}
        self._runtime: str | None = None
        self.ready = False
        self._changed = threading.Condition()

    def wait(self, test: Callable[[], bool], what: str) -> None:
        with self._changed:
            assert self._changed.wait_for(test, timeout=30), f"no sign of {what}"

    def shown(self) -> str:
        """The model once the page has one."""

        self.wait(lambda: self.model is not None, "a Lens")
        assert self.model is not None
        return self.model

    def read(self, socket: ClientConnection) -> None:
        for raw in socket:
            event = json.loads(raw)
            with self._changed:
                self._take(event["event"], event.get("data") or {})
                self._changed.notify_all()

    def _take(self, name: str, data: dict[str, Any]) -> None:
        if name == "ready":
            self.ready = True
        elif name == "runtime" and data["runtime"]["id"] != self._runtime:
            self._runtime, self.model = data["runtime"]["id"], None
        elif name == "marimo" and data["marimo"]["op"] == "model-lifecycle":
            model, message = data["marimo"]["model_id"], data["marimo"]["message"]
            display = message.get("state", {}).get("_display", {})
            if message["method"] == "open":
                if display.get("schema") == "marimo-lens.display/1":
                    self.model, self.display = model, display
            elif message["method"] == "update" and model == self.model and display:
                self.display = display
            elif message["method"] == "close" and model == self.model:
                self.model = None


@contextlib.contextmanager
def open_page(host: Endpoint) -> Generator[Page, None, None]:
    """Follow `host` as a page that just opened, once it has the snapshot."""

    page = Page()
    events = f"{host.url}/notebooks/{host.notebook_id}/events/ws?kinds=runtime,marimo"
    with connect(
        events.replace("http://", "ws://"),
        additional_headers={"Authorization": f"Bearer {host.token}"},
        max_size=None,
    ) as socket:
        reader = threading.Thread(target=page.read, args=(socket,), daemon=True)
        reader.start()
        page.wait(lambda: page.ready, "the snapshot")
        yield page
    reader.join(timeout=5)


@pytest.mark.parametrize("visible", [True, False], ids=["in-editor", "page-alone"])
def test_a_host_finds_the_lens_by_its_display_record(
    visible: bool, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    notebook = root / "sales.py"
    notebook.write_text(NOTEBOOK)
    (root / "pyproject.toml").write_text(
        f"[tool.marimo-lens.editor]\nvisible = {str(visible).lower()}\n"
    )
    started, release = tmp_path / "started", tmp_path / "release"
    running = RUNNING.format(started=str(started), release=str(release))
    cells = {
        "head": "import marimo as mo",
        "again": "import marimo_lens\nmarimo_lens.mount()",
        "busy": running,
    }
    imports, again, busy = ({"cells": [{"id": cell_id}]} for cell_id in cells)
    with marimo_edit(notebook, tmp_path / "state") as record:
        host = claimed(notebook, record, monkeypatch, tmp_path)
        for cell_id, code in cells.items():
            change(host, {"kind": "create_cell", "cell": {"id": cell_id, "code": code}})
        post(host, "runtime", None, method="PUT", ok=(200, 201, 202, 204))
        with open_page(host) as page:
            assert page.model is None

            [(_outcome, media)] = settle(host, "runtime/runs", imports).values()
            model = page.shown()
            in_editor = media is not None and "marimo-anywidget" in media.data
            assert in_editor is visible
            assert page.display["editorVisible"] is visible
            if visible:
                assert widget_model(media) == model

            # The cell runs again and another cell shows the Lens, on one model.
            settle(host, "runtime/runs", imports)
            [(outcome, media)] = settle(host, "runtime/runs", again).values()
            assert isinstance(outcome, protocol.SucceededOutcome)
            assert widget_model(media) == page.model == model

            # The setting changes, and the next import cell to run applies it.
            (root / "pyproject.toml").write_text(
                f"[tool.marimo-lens.editor]\nvisible = {str(not visible).lower()}\n"
            )
            identity = page.display["lens"]
            settle(host, "runtime/runs", imports)
            page.wait(
                lambda: page.display["editorVisible"] is not visible, "the setting"
            )
            assert (page.model, page.display["lens"]) == (model, identity)

            # A page that opens while a cell holds the kernel still finds it.
            post(host, "runtime/runs", busy, ok=(200, 201, 202))
            wait_for(started)
            with open_page(host) as late:
                assert late.model == model
                assert late.display["editorVisible"] is not visible
            assert not release.exists()
            release.touch()

            post(host, "runtime/restart", None, ok=(200, 201, 202, 204))
            page.wait(lambda: page.model is None, "the restart")
            settle(host, "runtime/runs", imports)
            restarted = page.shown()
            assert restarted != model

            settle(
                host,
                "runtime/execute",
                {"code": "import marimo_lens as _lens\n_lens.connect().close()"},
            )
            page.wait(lambda: page.model is None, "the close")
            with open_page(host) as late:
                assert late.model is None


def wait_for(path: pathlib.Path) -> None:
    """Wait until the running cell made `path`."""

    tick = threading.Event()
    assert any(path.exists() or tick.wait(0.02) for _ in range(1500)), path
