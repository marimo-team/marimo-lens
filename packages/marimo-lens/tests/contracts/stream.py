"""The `NotebookStream` contract, run against every stream adapter.

A test module subclasses `StreamContract` and provides a `driver`
fixture: a `StreamDriver` that opens the adapter's stream and changes the
notebook as its host would.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Protocol

from marimo_lens._core.ports import (
    UNKNOWN_CAUSE,
    DocumentChanged,
    Lost,
    NotebookEvent,
    NotebookStream,
    Reset,
)


class StreamDriver(Protocol):
    cell_id: str

    def open(self, deliver: Callable[[NotebookEvent], None]) -> NotebookStream: ...

    def edit(self, cell_id: str, code: str) -> None:
        """Change a cell's code as a client would, with a request to the host."""
        ...

    def drop(self, stream: NotebookStream) -> None:
        """End the stream's connection as a dropped network does."""
        ...


class Recorder:
    """Keep the events a stream delivers, so a test can wait for one."""

    def __init__(self) -> None:
        self.events: list[NotebookEvent] = []
        self._changed = threading.Condition()

    def __call__(self, event: NotebookEvent) -> None:
        with self._changed:
            self.events.append(event)
            self._changed.notify_all()

    def wait(self, found: Callable[[NotebookEvent], bool]) -> NotebookEvent:
        with self._changed:
            assert self._changed.wait_for(
                lambda: any(found(event) for event in self.events), timeout=20
            ), f"no such event among {self.events}"
            return next(event for event in self.events if found(event))


def _holds(cell_id: str, code: str) -> Callable[[NotebookEvent], bool]:
    def found(event: NotebookEvent) -> bool:
        cell = (
            event.document.cells.get(cell_id)
            if isinstance(event, DocumentChanged)
            else None
        )
        return cell is not None and cell.code == code

    return found


class StreamContract:
    def test_starts_with_the_whole_document(self, driver: StreamDriver) -> None:
        recorder = Recorder()
        stream = driver.open(recorder)
        try:
            first = recorder.wait(lambda _event: True)
            assert isinstance(first, Reset)
            assert driver.cell_id in first.document.cells
        finally:
            stream.stop()

    def test_delivers_an_edit_with_its_new_code(self, driver: StreamDriver) -> None:
        recorder = Recorder()
        stream = driver.open(recorder)
        try:
            recorder.wait(lambda event: isinstance(event, Reset))
            driver.edit(driver.cell_id, "net = 42")

            changed = recorder.wait(_holds(driver.cell_id, "net = 42"))
            assert isinstance(changed, DocumentChanged)
        finally:
            stream.stop()

    def test_a_client_s_request_names_no_run_and_no_file(
        self, driver: StreamDriver
    ) -> None:
        recorder = Recorder()
        stream = driver.open(recorder)
        try:
            recorder.wait(lambda event: isinstance(event, Reset))
            driver.edit(driver.cell_id, "net = 43")

            changed = recorder.wait(_holds(driver.cell_id, "net = 43"))
            assert isinstance(changed, DocumentChanged)
            assert changed.cause == UNKNOWN_CAUSE
        finally:
            stream.stop()

    def test_reads_the_document_now(self, driver: StreamDriver) -> None:
        recorder = Recorder()
        stream = driver.open(recorder)
        try:
            recorder.wait(lambda event: isinstance(event, Reset))
            driver.edit(driver.cell_id, "net = 44")
            recorder.wait(_holds(driver.cell_id, "net = 44"))

            now = stream.read_now()
            assert now is not None
            assert now.cells[driver.cell_id].code == "net = 44"
        finally:
            stream.stop()

    def test_recovers_from_a_dropped_connection_with_a_reset(
        self, driver: StreamDriver
    ) -> None:
        recorder = Recorder()
        stream = driver.open(recorder)
        try:
            recorder.wait(lambda event: isinstance(event, Reset))
            driver.drop(stream)

            lost = recorder.events.index(
                recorder.wait(lambda event: isinstance(event, Lost))
            )
            recorder.wait(
                lambda _event: any(
                    not isinstance(event, Lost) for event in recorder.events[lost:]
                )
            )
            recovered = next(
                event for event in recorder.events[lost:] if not isinstance(event, Lost)
            )
            assert isinstance(recovered, Reset)
            assert driver.cell_id in recovered.document.cells
        finally:
            stream.stop()

    def test_delivers_nothing_after_stop(self, driver: StreamDriver) -> None:
        recorder = Recorder()
        stream = driver.open(recorder)
        recorder.wait(lambda event: isinstance(event, Reset))
        stream.stop()
        delivered = len(recorder.events)

        driver.edit(driver.cell_id, "net = 45")
        time.sleep(0.5)

        assert len(recorder.events) == delivered
