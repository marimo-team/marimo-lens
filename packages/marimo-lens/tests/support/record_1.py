"""A line of the record Lens 0.2.6 wrote."""

from __future__ import annotations

import hashlib
from typing import Any

BEFORE = "net = sales[sales.amount > 1]"
AFTER = "net = sales[sales.amount > 0]"
CHART = "chart(net)"


def address(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()[:16]


def old_line(**fields: Any) -> dict[str, Any]:
    """A selection on the chart that changed the filter feeding it, as 0.2.6 wrote it."""

    return {
        "schema": "marimo-lens.record/1",
        "id": "selection-old",
        "channel": "selection",
        "label": "S4",
        "kernel": "31b6acd8d4a66f59",
        "openedAt": "2026-11-02T10:00:00+00:00",
        "resolvedAt": "2026-11-02T10:05:00+00:00",
        "revision": 3,
        "note": "Keep the refunds out",
        "summary": "Kept amounts above zero.",
        "trace": {
            "cells": [
                {"cellId": "old-chart", "name": "revenue", "code": address(CHART)}
            ],
            "target": {
                "documentId": "document-old",
                "cellIds": ["old-chart"],
                "kind": "notebook",
                "documentPath": "/",
            },
            "anchor": {"kind": "point", "x": 0.25, "y": 0.5},
            "description": {
                "label": "Cell old-chart",
                "detail": None,
                "renderSource": None,
                "media": None,
            },
            "image": None,
        },
        "changes": [
            {
                "cellId": "old-net",
                "name": None,
                "before": address(BEFORE),
                "after": address(AFTER),
            }
        ],
        "codes": [
            {"hash": address(BEFORE), "text": BEFORE, "defs": ["net"]},
            {"hash": address(AFTER), "text": AFTER, "defs": ["net"]},
            {"hash": address(CHART), "text": CHART, "defs": []},
        ],
        "concurrent": ["chat-other"],
        "baseline": {
            "status": "complete",
            "reason": None,
            "repeated": [],
            "alike": [],
        },
        **fields,
    }
