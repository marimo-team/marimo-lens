"""Compose the `Lens` of a marimo kernel from its adapters.

This module wires the kernel's adapters together: the notebook stream,
the kernel reads, the record journals, and the AnyWidget transport.
`mount()` builds them once per runtime.
"""

from __future__ import annotations

import contextlib
import logging
import pathlib
import sys
import threading
import uuid
import weakref
from collections.abc import Callable
from contextlib import ExitStack
from typing import Any, Self

from .._adapters.anywidget.agents import agent_payload
from .._adapters.anywidget.capture import OutputCaptureSlot
from .._adapters.anywidget.widget import LensWidget, TrailWatch, display_state
from .._adapters.files.journal import FileJournal
from .._adapters.git.history import GitHistory
from .._adapters.identity.person import analyst
from .._adapters.ids import random_ids
from .._adapters.marimo_agents.messenger import MarimoAgents
from .._adapters.marimo_host.discovery import find_host, local_host, pair_prompt
from .._adapters.marimo_host.stream import Bound, Follower, Unfollowed
from .._adapters.marimo_host.transport import Endpoint, NoHost
from .._adapters.marimo_kernel.kernel import (
    editor_kernel,
    marimo_thread,
    notebook_path,
    record_path,
)
from .._adapters.marimo_kernel.lifecycle import keep_comms
from .._adapters.marimo_kernel.reads import KernelReads
from .._adapters.memory.journal import MemoryJournal
from .._core.bounds import utcnow
from .._core.context.calls import LIVE_READER
from .._core.identity import named_person
from .._core.ports import Analyst, Deliver, Journal, Lost, NotebookStream
from .._core.record.lines import RecordActor
from .._core.request import ANALYST
from .._core.services.outbox import Outbox
from .._core.services.runtime import LensRuntime
from .._core.services.session import LensSession
from .._core.settings import Settings
from .deprecated import Constructed
from .registry import release

_LOGGER = logging.getLogger(__name__)


class Lens(Constructed, LensWidget):
    """The notebook's Lens: grounded selections on outputs and configured DOM roots.

    A marimo runtime holds at most one Lens. `marimo_lens.mount()` creates or
    returns it, `marimo_lens.mounted()` returns it or None, and agents
    reach it with `marimo_lens.connect()`. It closes when the runtime ends.

    The Lens holds the analyst's open selections with their notes and
    annotated PNGs, opens chat requests, and resolves requests with a receipt
    below the output it answers, which stays until the analyst marks it read.
    It keeps a record of requests in the notebook's folder, or in memory when
    its settings say `record = "session"`. Agents read the workflow in
    `marimo_lens.skill()` and point back at outputs with `mark()`.

    Examples:
        ```python
        lens = marimo_lens.mount()
        ```
    """

    _marimo_lens_widget = True
    _reader = LIVE_READER

    @classmethod
    def _create(cls, settings: Settings, runtime: LensRuntime) -> Self:
        """Build a Lens on the marimo runtime's `runtime` with `settings`."""

        lens = LensWidget.__new__(cls)
        lens._build(settings, runtime)
        return lens

    def _build(self, settings: Settings, runtime: LensRuntime) -> None:
        self._lock = threading.RLock()
        self._lens_closed = True
        teardown = self._teardown = ExitStack()
        # A Lens collected without close() gives back what it holds too.
        weakref.finalize(self, teardown.close)
        self._lens_closed = False
        self._settings = settings
        self._dom_selector = settings.dom_selector
        lens_id = uuid.uuid4().hex
        self._display_state = display_state(lens_id, settings.editor_visible)
        self._editor = edit_session()
        self._notebook = KernelReads(lambda: runtime.document)
        self._session = LensSession(
            runtime,
            self._notebook,
            owner=lens_id,
            publish=self._publish_state,
            publish_requests=self._set_requests,
            publish_cell_names=self._set_cell_names,
            publish_work=self._publish_work,
            publish_record=self._publish_record,
            analyst=runtime.analyst,
            intent=(GitHistory(notebook_path),),
            policy=settings.policy,
            record_images=settings.record_images,
        )
        try:
            self._runtime = runtime
            self._requests_state: list[dict[str, Any]] = []
            self._cell_names_state: dict[str, str | None] = {}
            self._record_state = _record_place(runtime.store.journal, None)
            trail = self._trail = TrailWatch()
            teardown.callback(trail.clear)
            LensWidget.__init__(
                self,
                _state=self._session.payload(),
                _requests=self._requests_state,
                _selector=settings.dom_selector,
                _display=self._display_state,
                _record=self._record_state,
            )
            teardown.callback(keep_comms(self.comm, self.layout.comm))
            self._output_capture = OutputCaptureSlot(
                lock=self._lock,
                send=self.send,
                revision=lambda: self._session.state.revision,
                require_cell=self._session.require_cell,
            )
            teardown.callback(_weakly(self, lambda lens: lens._output_capture.close()))
            self._bind_comm_close()
            bound = self._message_agents(runtime.message(_outbox))
            runtime.follow(
                lens_id,
                lambda deliver: (
                    open_stream(
                        deliver,
                        identity=f"lens-{runtime.kernel}",
                        bound=bound,
                    )
                    if self._editor
                    else _unfollowed(deliver)
                ),
            )
            teardown.callback(runtime.unfollow, lens_id)
            self.on_msg(self._handle_lens_message)
        except BaseException:
            self.close()
            raise

    @property
    def dom_selector(self) -> str | None:
        """The CSS selector that adds configured DOM targets, or None."""

        return self._settings.dom_selector

    def _configure(self, settings: Settings) -> None:
        """Apply `settings` in place. Equal settings change nothing.

        A record that lives in memory stays there until the kernel restarts.
        """

        with self._lock:
            self._require_open()
            if settings.record == "session" != self._settings.record:
                self._session.stop_writing()
            if settings.record_images != self._settings.record_images:
                self._session.record_images(settings.record_images)
            if settings.policy != self._settings.policy:
                self._session.use_policy(settings.policy)
            if settings.dom_selector != self._settings.dom_selector:
                self._dom_selector = settings.dom_selector
                self.set_trait("_selector", settings.dom_selector)
            if settings.editor_visible != self._settings.editor_visible:
                self._set_display(
                    display_state(self._display_state["lens"], settings.editor_visible)
                )
            self._settings = settings

    def _publish_record(self) -> None:
        journal = self._runtime.store.journal
        self._set_record(_record_place(journal, journal.path))

    def close(self) -> None:
        """Unmount the Lens: close its widget and release its in-memory PNG captures.

        `mounted()` returns None afterwards, and the next `mount()`
        creates a new Lens.
        """

        # The widget closes outside the Lens lock, after every other step,
        # even when one of them raises.
        with ExitStack() as cleanup, self._lock:
            if self._lens_closed:
                return
            self._lens_closed = True
            cleanup.callback(super().close)
            # The Lens took its layout's comm out of marimo's cell lifecycle.
            cleanup.callback(self.layout.close)
            cleanup.callback(release, self)
            with self._teardown:
                self._session.close()

    def _message_agents(self, outbox: Outbox) -> Bound:
        """Send the requests the analyst commits through the runtime's outbox.

        The Lens follows the connected agents until `close()`, and the
        outbox's thread starts in the cell that mounts the Lens, where marimo
        can start it.
        """

        lens_ref = weakref.ref(self)
        # The kernel thread and the outbox thread both publish. Reading the
        # view under one lock keeps the last write the newest view.
        publishing = threading.RLock()
        prompt: str | None = None

        def publish() -> None:
            lens = lens_ref()
            if lens is not None and not lens._lens_closed:
                with publishing:
                    lens._set_agents(agent_payload(outbox.snapshot(), prompt))

        def bound(endpoint: Endpoint | None) -> None:
            nonlocal prompt
            with publishing:
                prompt = _prompt(endpoint)
                publish()

        self._teardown.callback(outbox.watch(publish))
        self._teardown.callback(outbox.observe())
        publish()
        return bound


def new_runtime(settings: Settings) -> LensRuntime:
    """Start the Lens runtime of a marimo runtime, with its record.

    Only a local editor writes the record to the notebook's folder. An app
    session, Pyodide, and a script keep it in memory, so each app visitor sees
    only their own requests.
    """

    writes = settings.record == "notebook" and edit_session()
    return LensRuntime(
        analyst=_ANALYST(),
        ids=random_ids,
        journal=FileJournal(record_path) if writes else MemoryJournal(),
    )


def _record_place(journal: Journal, path: pathlib.Path | None) -> dict[str, Any]:
    """What the sheet says of the record: its file, from the notebook's folder, or this session.

    `path` is None until Lens looks for the file, and while the notebook has none.
    """

    if isinstance(journal, MemoryJournal):
        return {"keeps": "session"}
    notebook = notebook_path()
    if path is not None and notebook is not None:
        with contextlib.suppress(ValueError):
            path = path.relative_to(notebook.parent)
    return {"keeps": "notebook", "path": None if path is None else str(path)}


def _weakly(lens: Lens, cleanup: Callable[[Lens], None]) -> Callable[[], None]:
    """Run `cleanup` on `lens` while it lives, so a waiting cleanup never keeps it alive."""

    found = weakref.ref(lens)

    def call() -> None:
        live = found()
        if live is not None:
            cleanup(live)

    return call


def _outbox(runtime: LensRuntime) -> Outbox:
    """Send requests to connected agents on a thread that holds marimo's runtime context."""

    def start(run: Callable[[], None]) -> None:
        thread = marimo_thread(run)
        thread.name = "marimo-lens-outbox"
        thread.start()

    return Outbox(
        MarimoAgents(),
        clock=utcnow,
        is_open=runtime.is_open,
        delivered=runtime.deliver,
        introduces=runtime.holds_changes,
        start=start,
    )


def _prompt(endpoint: Endpoint | None) -> str | None:
    if endpoint is None:
        return None
    try:
        return pair_prompt(endpoint)
    except Exception:  # without a prompt the sheet offers none
        _LOGGER.debug("Lens could not render marimo's pair prompt", exc_info=True)
        return None


def edit_session() -> bool:
    """A local editor can follow the notebook and persist its record."""

    return sys.platform != "emscripten" and editor_kernel(
        published=lambda: local_host() is not None
    )


def _unfollowed(deliver: Deliver) -> NotebookStream:
    deliver(Lost("Lens follows a notebook only in a local marimo editor"))
    return Unfollowed()


def open_stream(deliver: Deliver, *, identity: str, bound: Bound) -> NotebookStream:
    """Follow this kernel's notebook, or deliver why it cannot be followed.

    Lens follows the saved notebook of the `marimo edit` server that runs
    this kernel, which it finds through local discovery, and tells `bound`
    the endpoint it follows. `marimo run` gives each app session a private
    notebook that local discovery does not list, and Pyodide and plain Python
    run no host, so Lens follows nothing there.
    """

    return Follower(
        _locate, deliver, identity=identity, bound=bound, start=marimo_thread
    )


def _locate() -> Endpoint:
    path = notebook_path()
    if path is None:
        raise NoHost("the notebook has no file name yet")
    return find_host(path)


def kernel_analyst() -> RecordActor:
    """The `Analyst` of a kernel: in the editor, the person who runs it, by git identity or login.

    The identity comes from the machine, so a notebook names no one in its
    source and each person's kernel records its own analyst. An app serves
    whoever opens the page, and its browser receives the analyst's name, so
    outside an edit session Lens names no one.
    """

    if not edit_session():
        return named_person(ANALYST.name)
    path = notebook_path()
    return analyst(None if path is None else path.parent)


_ANALYST: Analyst = kernel_analyst
