"""Drive a Lens through the commands its browser view sends."""

from __future__ import annotations

import dataclasses
import struct
from collections.abc import Sequence
from typing import Any, Self, cast

from marimo_lens import Lens, mounted
from marimo_lens._adapters.anywidget.protocol.messages import PROTOCOL_VERSION
from marimo_lens._compose.mount import mount_lens
from marimo_lens._core.services.runtime import LensRuntime
from marimo_lens._core.settings import Settings

from tests.support.factories import snapshot_metadata


class BrowserLens(Lens):
    """The mounted Lens, whose browser messages the test sends and records.

    `BrowserLens()` mounts it as `mount()` does, in a runtime that holds no
    Lens yet. A keyword names a field of `Settings` and stands for the file
    setting a notebook would hold.
    """

    def __new__(cls, *, displayed: bool = True, **settings: Any) -> Self:
        assert mounted() is None, "a marimo runtime holds one Lens"
        lens = mount_lens(cls)
        lens._configure(dataclasses.replace(lens._settings, **settings))
        return lens

    def __init__(self, *, displayed: bool = True, **_settings: object) -> None:
        if displayed:
            self.display()

    def _build(self, settings: Settings, runtime: LensRuntime) -> None:
        self.sent: list[
            tuple[dict[str, Any], list[bytes | bytearray | memoryview]]
        ] = []
        self.views: dict[str, dict[str, Any]] = {}
        super()._build(settings, runtime)

    def display(
        self,
        view_id: str = "view-1",
        *,
        document_id: str | None = None,
        document_path: str = "/",
        view_key: str | None = None,
        source_key: str | None = None,
    ) -> None:
        """Announce a browser view, as a rendered Lens does once it loads.

        The view renders in `document_id`, `document:<view_id>` by
        default, under the keys its host gave it.
        """

        keys = {"viewKey": view_key, "sourceKey": source_key}
        self.views[view_id] = {
            "viewId": view_id,
            "documentId": document_id or f"document:{view_id}",
            "documentPath": document_path,
            **{key: value for key, value in keys.items() if value is not None},
        }
        self.answer(view_id)

    def answer(self, *view_ids: str) -> None:
        """Announce views again, as each live one does when the kernel asks."""

        for view_id in view_ids:
            self._handle_lens_message(
                self,
                {
                    "protocol": "marimo-lens.event",
                    "version": PROTOCOL_VERSION,
                    "type": "output.capture.ready",
                    "payload": self.views[view_id],
                },
                [],
            )

    def hide(self, view_id: str = "view-1") -> None:
        """Release a browser view, as a closed tab or a cleared output does."""

        self._handle_lens_message(
            self,
            {
                "protocol": "marimo-lens.event",
                "version": PROTOCOL_VERSION,
                "type": "output.capture.unready",
                "payload": {"viewId": view_id},
            },
            [],
        )

    def send(
        self,
        content: dict[str, Any],
        buffers: Sequence[bytes | bytearray | memoryview] | None = None,
    ) -> None:
        self.sent.append((content, list(buffers or [])))

    @property
    def revision(self) -> int:
        return cast(int, self.synced_state()["revision"])

    def synced_state(self) -> dict[str, Any]:
        return cast(dict[str, Any], self._state)

    def synced_selections(self) -> list[dict[str, Any]]:
        return cast(list[dict[str, Any]], self._state["selections"])

    def synced_requests(self) -> list[dict[str, Any]]:
        return cast(list[dict[str, Any]], self._requests)

    def synced_record(self) -> dict[str, Any]:
        return self._record

    def synced_cell_names(self) -> dict[str, str | None]:
        return cast(dict[str, str | None], self._cell_names)

    def respond(
        self,
        command_type: str,
        payload: dict[str, Any],
        *,
        buffers: Sequence[bytes] = (),
    ) -> dict[str, Any]:
        """Send one browser command and return the response, accepted or not."""

        self._handle_custom_msg(
            {
                "protocol": "marimo-lens.command",
                "version": PROTOCOL_VERSION,
                "requestId": f"request-{len(self.sent) + 1}",
                "type": command_type,
                "payload": payload,
            },
            list(buffers),
        )
        return self.sent[-1][0]

    def command(
        self,
        command_type: str,
        payload: dict[str, Any],
        *,
        buffers: Sequence[bytes] = (),
    ) -> dict[str, Any]:
        response = self.respond(command_type, payload, buffers=buffers)
        assert response.get("ok") is True, response
        return response

    def state_standing(
        self, request_id: str, standing: str | None, *, quote: str | None = None
    ) -> None:
        """Answer in the sheet, optionally after an agent proposes the same standing."""

        if standing is not None and quote is not None:
            self.propose_standing(request_id, cast(Any, standing), quote=quote)
        row = next(row for row in self.synced_requests() if row["id"] == request_id)
        self.command(
            "standing.set",
            {"requestId": request_id, "opening": row["opening"], "standing": standing},
        )

    def refused(self, command_type: str, payload: dict[str, Any]) -> str:
        """Send one browser command that Lens refuses and return its error code."""

        response = self.respond(command_type, payload)
        assert response["ok"] is False, response
        return cast(str, response["error"]["code"])

    def put(
        self,
        selection: dict[str, Any],
        *,
        image: bytes | None = None,
        commit: bool = False,
    ) -> dict[str, Any]:
        """Put a selection, with `image` as its captured PNG when given.

        The browser draws with `commit` False and saves a note with True.
        """

        if image is not None:
            width, height = struct.unpack(">II", image[16:24])
            selection = {
                **selection,
                "snapshot": snapshot_metadata(
                    image, selection_id=selection["id"], width=width, height=height
                ),
            }
        return self.command(
            "selection.put",
            {
                "selection": selection,
                "expectedRevision": self.revision,
                "imageAction": "clear" if image is None else "replace",
                "commit": commit,
            },
            buffers=() if image is None else [image],
        )
