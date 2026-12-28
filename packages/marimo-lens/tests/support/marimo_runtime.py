"""Run notebook cells through marimo's own kernel, as its editor and app server do."""

from __future__ import annotations

import asyncio
import contextlib
import pathlib
import queue
import threading
from collections.abc import Generator
from typing import Any

from marimo._ast.app_config import _AppConfig
from marimo._config.config import DEFAULT_CONFIG
from marimo._runtime.agent_messaging import AgentConnection
from marimo._runtime.commands import (
    AppMetadata,
    DeleteCellCommand,
    ExecuteCellCommand,
    ExecuteCellsCommand,
    ExecuteScratchpadCommand,
    StopKernelCommand,
)
from marimo._runtime.kernel_lifecycle import KernelArgs, kernel_session
from marimo._runtime.runtime import Kernel, _create_streams, launch_kernel
from marimo._session.model import SessionMode
from marimo._types.ids import CellId_t, StableSessionId

NOTEBOOK = """import marimo

app = marimo.App()
"""

SEEN: list[object] = []
"""What cells of an app session hand back to the test, which runs in the same process."""


def editor_connection() -> AgentConnection:
    """The agent connection marimo's editor server gives each session's kernel."""

    return AgentConnection(
        url="http://127.0.0.1:9",
        session_id=StableSessionId("sess_lens-test"),
        auth_token="",
        server_token="",
    )


def metadata(notebook: pathlib.Path, *, editor: bool) -> AppMetadata:
    return AppMetadata(
        query_params={},
        cli_args={},
        app_config=_AppConfig(),
        filename=str(notebook),
        agent_connection=editor_connection() if editor else None,
    )


class NotebookKernel:
    """A marimo kernel on this thread, driven by the commands marimo's server sends."""

    def __init__(self, kernel: Kernel, loop: asyncio.AbstractEventLoop) -> None:
        self.kernel = kernel
        self._loop = loop

    def run(self, **cells: str) -> None:
        """Run each cell with its code, as the editor does when the analyst runs it."""

        self._send(
            ExecuteCellsCommand(
                execution_requests=[
                    ExecuteCellCommand(cell_id=CellId_t(cell_id), code=code)
                    for cell_id, code in cells.items()
                ]
            )
        )

    def scratch(self, code: str) -> None:
        """Run code in the scratchpad, as code mode runs an agent's calls."""

        self._send(ExecuteScratchpadCommand(code=code))

    def delete(self, cell_id: str) -> None:
        self._send(DeleteCellCommand(cell_id=CellId_t(cell_id)))

    def output(self, cell_id: str) -> Any:
        """What marimo shows below the cell's code."""

        return self.kernel.graph.cells[CellId_t(cell_id)].output

    def _send(self, command: Any) -> None:
        self._loop.run_until_complete(self.kernel.handle_message(command))


@contextlib.contextmanager
def notebook_kernel(
    notebook: pathlib.Path,
    *,
    editor: bool = True,
) -> Generator[NotebookKernel]:
    """Run a kernel for `notebook` on this thread, in a marimo editor session.

    With `editor` False the session has no editor server behind it, as in
    `marimo export`. The editor's kernels run in processes of their own,
    and the Lens ends when the process exits, so a test closes the Lens its
    kernel mounted.
    """

    if not notebook.exists():
        notebook.write_text(NOTEBOOK)
    control: queue.Queue[Any] = queue.Queue()
    elements: queue.Queue[Any] = queue.Queue()
    streams = _create_streams(None, queue.Queue(), queue.Queue(), True, False, False)
    assert streams is not None
    loop = asyncio.new_event_loop()
    try:
        with kernel_session(
            KernelArgs(
                streams=streams.kernel_streams,
                debugger=streams.debugger,
                configs={},
                app_metadata=metadata(notebook, editor=editor),
                user_config=DEFAULT_CONFIG,
                mode=SessionMode.EDIT,
                control_queue=control,
                set_ui_element_queue=elements,
                # The editor serves virtual files, such as each widget's module.
                virtual_file_storage="in_memory",
            )
        ) as (kernel, _context):
            yield NotebookKernel(kernel, loop)
    finally:
        streams.close(False)
        loop.close()


def app_session(notebook: pathlib.Path, **cells: str) -> None:
    """Run cells in a marimo app session until it stops, as `marimo run` does.

    `marimo run` gives each visitor's session a kernel on a thread of its
    own and stops it when the visitor leaves.
    """

    if not notebook.exists():
        notebook.write_text(NOTEBOOK)
    queues: list[queue.Queue[Any]] = [queue.Queue() for _ in range(5)]
    control, elements, completion, inputs, stream = queues
    control.put(
        ExecuteCellsCommand(
            execution_requests=[
                ExecuteCellCommand(cell_id=CellId_t(cell_id), code=code)
                for cell_id, code in cells.items()
            ]
        )
    )
    control.put(StopKernelCommand())
    thread = threading.Thread(
        target=launch_kernel,
        kwargs={
            "control_queue": control,
            "set_ui_element_queue": elements,
            "completion_queue": completion,
            "input_queue": inputs,
            "stream_queue": stream,
            "stream_target": None,
            "is_edit_mode": False,
            "configs": {},
            "app_metadata": metadata(notebook, editor=False),
            "user_config": DEFAULT_CONFIG,
            "virtual_file_storage": None,
            "redirect_console_to_browser": False,
        },
    )
    thread.start()
    thread.join(60)
    assert not thread.is_alive(), "the app session did not stop"
