from __future__ import annotations

import hashlib
import json
import pathlib
import struct
import zlib
from collections.abc import Mapping, Sequence
from typing import Any

import pytest
from marimo_lens._adapters.ids import random_ids
from marimo_lens._core.errors import LensError
from marimo_lens._core.notebook.document import Document, DocumentCell
from marimo_lens._core.notebook.snapshot import RuntimeCell, RuntimeSnapshot
from marimo_lens._core.png import PngBytes
from marimo_lens._core.record.build import OpenRequest, build_resolved
from marimo_lens._core.record.cells import CodeTable
from marimo_lens._core.record.lines import ResolvedLine, Written, event_id
from marimo_lens._core.record.status.rows import RecordStatus
from marimo_lens.types import RecordedEdit, RecordedRequest


def png(width: int = 2, height: int = 2) -> bytes:
    row = b"\x00" + (b"\x22\x66\xaa\xff" * width)
    image = row * height
    return b"".join(
        [
            b"\x89PNG\r\n\x1a\n",
            _chunk(
                b"IHDR",
                struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0),
            ),
            _chunk(b"IDAT", zlib.compress(image)),
            _chunk(b"IEND", b""),
        ]
    )


def start_capture(lens: Any, cell: object) -> None:
    """Ask for a cell image the browser has not sent yet."""

    with pytest.raises(LensError) as raised:
        lens.cell_image(cell)
    assert raised.value.code == "capture_pending"


def marimo_mime(value: bytes | None) -> tuple[str, str]:
    """Return the MIME type and data marimo renders for Lens PNG bytes.

    marimo formats a value through its `_display_()` result's `_mime_()`
    before any formatter registered for the value's type.
    """

    assert isinstance(value, PngBytes)
    return value._display_()._mime_()


def snapshot_metadata(
    data: bytes,
    *,
    selection_id: str = "selection-1",
    width: int = 2,
    height: int = 2,
) -> dict[str, Any]:
    return {
        "status": "available",
        "id": f"image:{selection_id}",
        "mediaType": "image/png",
        "width": width,
        "height": height,
        "sha256": hashlib.sha256(data).hexdigest(),
        "capturedAt": "2026-07-14T11:58:00Z",
    }


def selection(
    *,
    selection_id: str = "selection-1",
    label: str = "S1",
    note: str = "",
    output_cell_id: str = "cell-view",
    target: dict[str, Any] | None = None,
    snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": selection_id,
        "label": label,
        "note": note,
        "description": {"label": f"Cell {output_cell_id}"},
        "target": target
        or {
            "kind": "notebook",
            "cellIds": [output_cell_id],
            "documentId": "document-1",
            "documentPath": "/",
        },
        "createdAt": "2026-07-14T11:58:00Z",
        "anchor": {"kind": "point", "x": 0.25, "y": 0.75},
        "domHint": {
            "tag": "svg",
            "role": "img",
            "ariaLabel": "Sales by category",
            "text": "",
            "path": "div > svg",
            "bounds": {"x": 0.1, "y": 0.2, "width": 0.7, "height": 0.6},
        },
        "snapshot": snapshot or {"status": "pending"},
    }


def cell(
    cell_id: str,
    *,
    code: str = "",
    defs: tuple[str, ...] = (),
    refs: tuple[str, ...] = (),
    upstream: tuple[str, ...] = (),
    runtime_state: str | None = "idle",
    run_result_status: str | None = "success",
    stale: bool | None = False,
) -> RuntimeCell:
    return RuntimeCell(
        id=cell_id,
        code=code,
        defs=defs,
        refs=refs,
        upstream_cell_ids=upstream,
        language="python",
        runtime_state=runtime_state,
        run_result_status=run_result_status,
        stale=stale,
    )


def snapshot(*cells: RuntimeCell, complete: bool = True) -> RuntimeSnapshot:
    """The notebook as a kernel Lens follows sees it: every cell, unless not `complete`."""

    return RuntimeSnapshot(
        available=True,
        filename="/workspace/demo.py",
        reason="",
        available_cell_ids=frozenset(cell.id for cell in cells),
        cells=tuple(cells),
        controls=(),
        complete=complete,
    )


def document(cells: Mapping[str, str] | RuntimeSnapshot) -> Document:
    """The host document of these cells, each named by ID to its code."""

    codes = (
        {cell.id: cell.code for cell in cells.cells}
        if isinstance(cells, RuntimeSnapshot)
        else cells
    )
    return Document(
        cells={
            cell_id: DocumentCell(cell_id, code, None, f"etag-{cell_id}", code)
            for cell_id, code in codes.items()
        }
    )


def resolution(
    request_id: str,
    before: Mapping[str, str] | RuntimeSnapshot,
    after: Mapping[str, str] | RuntimeSnapshot,
    *,
    kernel: str = "a" * 16,
    resolved_at: str = "2026-10-21T10:01:00+00:00",
    trace: tuple[str, ...] = (),
) -> Written:
    """Return the resolution of a chat request whose cells went from `before` to `after`.

    A mapping names each cell's code. `Written.lines` holds the one resolved
    line, and `Written.codes` every code text it names, including the code of
    the `trace` cells it pointed at.
    """

    return build_resolved(
        OpenRequest(
            id=request_id,
            channel="chat",
            note="Change it",
            opened_at="2026-10-21T10:00:00+00:00",
            cell_ids=trace,
            baseline=document(before),
            opening=event_id(random_ids),
        ),
        document(after),
        unfollowed=None,
        kernel=kernel,
        resolved_at=resolved_at,
        resolved_by=None,
        revision=1,
        summary=None,
        shape=lambda code: CodeTable().facts(code).shape,
        ids=random_ids,
    )


def status_of(
    written: Sequence[Written],
    snapshot: RuntimeSnapshot,
    *,
    kernel: str | None,
    codes: CodeTable | None = None,
) -> RecordStatus:
    """Return the status of `written` lines, with every code text they name."""

    return RecordStatus(
        [
            line
            for item in written
            for line in item.lines
            if isinstance(line, ResolvedLine)
        ],
        snapshot,
        texts={
            address: text for item in written for address, text in item.codes.items()
        },
        kernel=kernel,
        codes=CodeTable() if codes is None else codes,
    )


def record_lines(
    notebook: pathlib.Path, kind: str = "resolved"
) -> list[dict[str, Any]]:
    """Return the `kind` lines of the record Lens wrote for the notebook file `notebook`.

    `kind` names a record schema, such as `resolved`, `opened`, or `edit`.
    """

    folder = notebook.parent / "__marimo__" / "lens"
    name = "activity" if kind in {"edit", "delivery"} else None
    path = folder / (
        f"{notebook.name}.jsonl" if name is None else f"{notebook.name}.{name}.jsonl"
    )
    return [
        data for data in _json_lines(path) if data["schema"] == f"marimo-lens.{kind}/2"
    ]


def record_codes(notebook: pathlib.Path) -> dict[str, str]:
    """Return the code texts the record of the notebook file `notebook` holds, by address."""

    path = notebook.parent / "__marimo__" / "lens" / f"{notebook.name}.codes.jsonl"
    return {data["address"]: data["text"] for data in _json_lines(path)}


def _json_lines(path: pathlib.Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line
    ]


def _chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def requested(rows: Sequence[RecordedRequest | RecordedEdit]) -> list[RecordedRequest]:
    """The resolved requests among `history()` rows, leaving out edits."""

    return [row for row in rows if row["channel"] != "edit"]
