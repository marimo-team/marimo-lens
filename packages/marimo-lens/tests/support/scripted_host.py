"""A loopback host that answers each stream connection with the next script.

A script is the SSE text one connection receives. The host ends the response
after the text, as a host that closes the stream does, or holds it open until
the client disconnects or the host closes. The upstream examples in
`tests/host-protocol/fixtures/` supply the text.
"""

from __future__ import annotations

import pathlib
import queue
import socket
import struct
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from marimo_lens._adapters.marimo_host.transport import Endpoint

FIXTURES = (
    pathlib.Path(__file__).resolve().parents[4] / "tests" / "host-protocol" / "fixtures"
)


def fixture(name: str) -> str:
    """The text of one upstream host protocol example."""

    return (FIXTURES / name).read_text()


def events(text: str) -> list[str]:
    """Split SSE text into its events, each with its blank line."""

    return [f"{event.strip()}\n\n" for event in text.split("\n\n") if event.strip()]


def until_ready(text: str) -> list[str]:
    """The snapshot events of a stream, without `ready` and what follows it."""

    found = events(text)
    end = next(i for i, event in enumerate(found) if "event: ready" in event)
    return found[:end]


@dataclass(frozen=True, slots=True)
class Connection:
    """One request the host answered: its path and headers."""

    path: str
    headers: dict[str, str]


class ScriptedHost:
    """Serve scripted streams on 127.0.0.1 until `close()`."""

    def __init__(self) -> None:
        self._scripts: queue.Queue[tuple[str, bool, int]] = queue.Queue()
        self._closed = threading.Event()
        self._broken = threading.Event()
        self._connected = threading.Condition()
        self.connections: list[Connection] = []
        host = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                with host._connected:
                    host.connections.append(
                        Connection(self.path, dict(self.headers.items()))
                    )
                    host._connected.notify_all()
                try:
                    text, hold, status = host._scripts.get_nowait()
                except queue.Empty:
                    self.send_error(503)
                    return
                if status != 200:
                    self.send_error(status)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(text.encode())
                self.wfile.flush()
                # A comment line tells a held stream apart from a client
                # that left, whose socket refuses the write.
                while hold and not host._closed.wait(0.05):
                    if host._broken.is_set():
                        host._broken.clear()
                        self.connection.setsockopt(
                            socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)
                        )
                        socket.close(self.connection.detach())
                        return
                    try:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                    except OSError:
                        return

            def log_message(self, format: str, *args: object) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        # close() waits for one poll.
        self._thread = threading.Thread(
            target=self._server.serve_forever, args=(0.01,), daemon=True
        )
        self._thread.start()

    @property
    def endpoint(self) -> Endpoint:
        return Endpoint(
            f"http://127.0.0.1:{self._server.server_address[1]}", "token", "n1"
        )

    def script(self, *parts: str, hold: bool = False, status: int = 200) -> None:
        """Answer the next connection with `parts`, then end it or hold it open.

        A `status` other than 200 answers with that HTTP error instead.
        """

        self._scripts.put(("".join(parts), hold, status))

    def break_connection(self) -> None:
        """Reset the held connection, so the client's read fails instead of ending."""

        self._broken.set()

    def wait_connections(self, count: int) -> list[Connection]:
        """Wait until `count` connections arrived, and return them."""

        with self._connected:
            assert self._connected.wait_for(
                lambda: len(self.connections) >= count, timeout=10
            ), f"{len(self.connections)} connections arrived, not {count}"
            return list(self.connections)

    def close(self) -> None:
        self._closed.set()
        self._server.shutdown()
        self._server.server_close()
