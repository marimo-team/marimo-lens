"""Read external evidence for the cells in one notebook snapshot."""

from __future__ import annotations

import logging
from collections.abc import Sequence

from ..notebook.snapshot import RuntimeSnapshot, upstream_order
from ..ports import CellCode, IntentItem, IntentSource

_LOGGER = logging.getLogger(__name__)


class Evidence:
    """Cache each source's last result by revision and the exact cells it saw."""

    def __init__(self, sources: Sequence[IntentSource]) -> None:
        self._sources = tuple(sources)
        self._cache: dict[
            str, tuple[str, tuple[CellCode, ...], tuple[IntentItem, ...]]
        ] = {}

    def read(
        self, snapshot: RuntimeSnapshot, focus: Sequence[str]
    ) -> tuple[IntentItem, ...]:
        """Read outside the runtime lock. A failing source leaves the other sources available."""

        if not self._sources:
            return ()
        # A bounded source should see the producing cells and their dependencies first.
        parents = {cell.id: cell.upstream_cell_ids for cell in snapshot.cells}
        first = {
            cell_id: rank for rank, cell_id in enumerate(upstream_order(focus, parents))
        }
        cells = tuple(
            CellCode(cell.id, cell.code, cell.name)
            for cell in sorted(
                snapshot.cells, key=lambda cell: first.get(cell.id, len(first))
            )
        )
        found: list[IntentItem] = []
        for source in self._sources:
            try:
                revision = source.revision()
                if revision is None:
                    continue
                kept = self._cache.get(source.name)
                if kept is None or kept[:2] != (revision, cells):
                    kept = (revision, cells, tuple(source.items(cells)))
                    self._cache[source.name] = kept
                found.extend(kept[2])
            except Exception:
                _LOGGER.exception("Lens could not read %s", source.name)
        return tuple(found)
