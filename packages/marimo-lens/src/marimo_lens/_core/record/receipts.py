"""Choose the place on the page that shows a reply."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ..notebook.snapshot import RuntimeSnapshot, upstream_order
from ..types import RecordedRequest

MAX_RECEIPTS = 16


def receipt_place(
    row: RecordedRequest, notebook: RuntimeSnapshot, target: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Prefer the target the change feeds, then the changed cell in notebook order."""

    if target is not None and target["kind"] == "dom":
        return {"target": target}
    changed = [change["cellId"] for change in row["changes"] if change["cellId"]]
    cells = notebook.notebook_cells()
    order = {cell.id: index for index, cell in enumerate(notebook.cells)}

    def ordered(cell_ids: Sequence[str]) -> list[str]:
        return sorted(
            dict.fromkeys(cell_ids), key=lambda cell_id: order.get(cell_id, len(order))
        )

    changed_ids = ordered(changed)
    pointed = ordered(row["cellIds"])
    parents = {cell_id: cell.upstream_cell_ids for cell_id, cell in cells.items()}
    fed = [
        cell_id
        for cell_id in pointed
        if {cell_id, *upstream_order([cell_id], parents)} & set(changed_ids)
    ]
    shown = fed or changed_ids or pointed
    if not shown:
        return None
    if (
        target is not None
        and target["kind"] == "code"
        and shown[0] in target["cellIds"]
    ):
        return {"cellId": shown[0], "at": "code"}
    return {"cellId": shown[0]}
