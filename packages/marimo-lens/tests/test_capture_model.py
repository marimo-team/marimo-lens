"""Replay witness traces of the Capture model through a Lens.

tla-ts finds a trace to each scenario in `tests/model-check/kernel/Capture.tla`.
The replay performs every model action through the messages a browser view
sends, and compares what the agent observes from `cell_image` with what the
model's state says it should observe.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import struct
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from marimo_lens import LensError
from marimo_lens._adapters.anywidget import capture
from marimo_lens._adapters.anywidget.capture import OutputCaptureSlot
from marimo_lens._adapters.anywidget.protocol.messages import PROTOCOL_VERSION

from tests.support.browser import BrowserLens
from tests.support.factories import png

MODELS = Path(__file__).resolve().parents[3] / "tests/model-check"
CELL = "cell-view"
# Each view draws its own rendering, so the bytes name the view that drew them.
RENDERINGS = {"notebook": png(3, 2), "page": png(4, 2)}

SCENARIOS = {
    # The first capture's view replies, closes, and stays closed while the
    # second capture runs in the other view.
    "late reply from a closed view": (
        r'next = 3 /\ record.status = "idle" /\ returned # {}'
        r" /\ \E r \in replies : r[1] = 1 /\ r[2] \notin ready"
    ),
    # The first capture's view closes, reopens, answers the first capture,
    # and returns the second.
    "late reply from a reopened view": (
        r'next = 3 /\ record.status = "idle" /\ ready = Views'
        r" /\ \E r \in replies, x \in returned : r[1] = 1 /\ r[2] = x[1]"
    ),
    "page capture while the notebook shows the cell": (
        r'"notebook" \in ready /\ <<"page", "page">> \in returned'
    ),
}

WITNESSES = """
import {readFileSync} from "node:fs";
import {check} from "tla";

const scenarios = JSON.parse(readFileSync(0, "utf8"));
const source = readFileSync("kernel/Capture.tla", "utf8");
const config = readFileSync("kernel/Capture.cfg", "utf8");
const plain = (value) => {
  if (value?.kind === "Set") return value.elements.map(plain);
  if (value?.kind !== "Function") return value;
  const range = value.range.map(plain);
  return value.functionClass === "record"
    ? Object.fromEntries(value.domain.map((key, index) => [key, range[index]]))
    : range;
};
const traces = {};
for (const [name, scenario] of Object.entries(scenarios)) {
  const {status, failure, violation} = await check({
    source: source.replace(/^=+$/m, `Witness == ~(${scenario})\\n$&`),
    config: `${config}\\nINVARIANT Witness\\n`,
  });
  if (failure || violation?.name !== "Witness") {
    const reason = failure?.message ?? violation?.name ?? `no reachable state satisfies it (${status})`;
    throw new Error(`No witness for ${name}: ${reason}`);
  }
  traces[name] = violation.trace.map(({action, state}) => ({
    action,
    state: Object.fromEntries(Object.entries(state).map(([key, value]) => [key, plain(value)])),
  }));
}
console.log(JSON.stringify(traces));
"""


Trace = list[dict[str, Any]]


@pytest.fixture(scope="module")
def witnesses() -> dict[str, Trace]:
    """Ask tla-ts for the shortest trace to each scenario.

    pytest keeps a failed fixture for the module, so a broken or hung search
    fails each replay with the checker's stderr after one bounded run.
    """

    try:
        search = subprocess.run(
            ["node", "--input-type=module", "-e", WITNESSES],
            cwd=MODELS,
            input=json.dumps(SCENARIOS),
            text=True,
            capture_output=True,
            check=False,
            timeout=60,
        )
    except subprocess.TimeoutExpired as error:
        stderr = (error.stderr or b"").decode(errors="replace")
        pytest.fail(
            f"tla-ts found no witnesses within {error.timeout:g} s\n{stderr}",
            pytrace=False,
        )
    if search.returncode != 0:
        pytest.fail(
            f"tla-ts exited {search.returncode} in {MODELS}\n{search.stderr}",
            pytrace=False,
        )
    return json.loads(search.stdout)


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_lens_observes_what_the_capture_model_predicts(
    monkeypatch: pytest.MonkeyPatch, witnesses: dict[str, Trace], scenario: str
) -> None:
    expected, observed = replay(_lens(monkeypatch), witnesses[scenario])

    assert observed == expected


def test_replay_catches_a_closing_view_that_keeps_its_capture(
    monkeypatch: pytest.MonkeyPatch, witnesses: dict[str, Trace]
) -> None:
    monkeypatch.setattr(
        OutputCaptureSlot,
        "view_released",
        lambda slot, view_id: slot._ready_views.pop(view_id, None),
    )

    expected, observed = replay(
        _lens(monkeypatch), witnesses["late reply from a closed view"]
    )

    assert observed[:-1] == expected[:-1]
    assert (expected[-1][1], observed[-1][1]) == (
        ("browser_unavailable",),
        ("capture_pending",),
    )


def test_replay_catches_repeated_request_ids(
    monkeypatch: pytest.MonkeyPatch, witnesses: dict[str, Trace]
) -> None:
    monkeypatch.setattr(capture, "uuid4", lambda: "capture")
    trace = witnesses["late reply from a reopened view"]
    # The checker may pick either view, so the late reply's view comes from
    # the witness: the reply to capture 1 that is still in flight at its end.
    [late] = [view for req, view in trace[-1]["state"]["replies"] if req == 1]

    expected, observed = replay(_lens(monkeypatch), trace)

    assert observed[:-1] == expected[:-1]
    assert observed[-1][0].endswith(f"late reply to 1 from {late}")
    assert (expected[-1][1], observed[-1][1]) == (
        ("capture_pending",),
        ("image", late),
    )


Observation = tuple[str, tuple[str, ...], tuple[str, ...]]


def replay(
    lens: BrowserLens, trace: list[dict[str, Any]]
) -> tuple[list[Observation], list[Observation]]:
    """Perform each model action on `lens` until the first divergence.

    Each observation names the step, what `cell_image` returned or raised,
    and the views its new capture commands address. A capture number is the
    model's `record.req`.
    """

    commands: dict[int, dict[str, Any]] = {}
    in_flight: set[tuple[int, str]] = set()
    expected: list[Observation] = []
    observed: list[Observation] = []

    def agrees(step: str, view: str, want: tuple[str, ...], *sent: str) -> bool:
        expected.append((step, want, sent))
        observed.append((step, *_call(lens, view)))
        return observed[-1] == expected[-1]

    for previous, current in itertools.pairwise(trace):
        before, after = previous["state"], current["state"]
        record = after["record"]
        match current["action"]:
            case "Ready":
                [view] = set(after["ready"]) - set(before["ready"])
                step = f"Ready({view})"
                lens.display(view, view_key=view)
            case "Release":
                [view] = set(before["ready"]) - set(after["ready"])
                step = f"Release({view})"
                lens.hide(view)
            case "Start":
                step = f"Start({record['req']}, {record['view']})"
                sent = len(lens.sent)
                if not agrees(
                    step, record["view"], ("capture_pending",), record["view"]
                ):
                    break
                [commands[record["req"]]] = _capture_commands(lens, since=sent)
            case "Capture":
                # The addressed view rasterizes, and its reply is in flight.
                [(capture, view)] = _added(before["worked"], after["worked"])
                step = f"Capture({capture}, {view})"
                in_flight.add((capture, view))
            case "Accept":
                [(capture, view)] = _added(after["replies"], before["replies"])
                step = f"Accept({capture}, {view})"
                in_flight.remove((capture, view))
                _reply(lens, commands[capture], view)
            case "Read":
                read = before["record"]
                step = f"Read({read['req']})"
                want = (
                    ("image", read["image"])
                    if read["status"] == "image"
                    else ("browser_unavailable",)
                )
                if not agrees(step, read["view"], want):
                    break
            case action:
                raise AssertionError(f"The replay does not perform {action}")
        if record["status"] == "pending":
            # A reply to an earlier capture arrives while the next is pending,
            # when it could be mistaken for that capture's answer.
            for capture, view in sorted(r for r in in_flight if r[0] != record["req"]):
                in_flight.remove((capture, view))
                _reply(lens, commands[capture], view)
                step += f", late reply to {capture} from {view}"
            if not agrees(f"poll after {step}", record["view"], ("capture_pending",)):
                break
    return expected, observed


def _added(old: list[list[Any]], new: list[list[Any]]) -> set[tuple[Any, ...]]:
    return {tuple(pair) for pair in new} - {tuple(pair) for pair in old}


def _lens(monkeypatch: pytest.MonkeyPatch) -> BrowserLens:
    from marimo_lens._adapters.marimo_kernel.reads import KernelReads

    monkeypatch.setattr(KernelReads, "cell_status", lambda _self, _cell: "available")
    return BrowserLens(displayed=False)


def _call(lens: BrowserLens, view: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Call `cell_image` in `view` and return its outcome and new commands."""

    sent = len(lens.sent)
    try:
        image = lens.cell_image(CELL, view=view)
    except LensError as error:
        outcome: tuple[str, ...] = (error.code,)
    else:
        drawn = [name for name, data in RENDERINGS.items() if data == image]
        outcome = ("image", *drawn)
    views = tuple(c["payload"]["viewId"] for c in _capture_commands(lens, since=sent))
    return outcome, views


def _capture_commands(lens: BrowserLens, *, since: int) -> list[dict[str, Any]]:
    return [
        content
        for content, _ in lens.sent[since:]
        if content.get("type") == "output.capture"
    ]


def _reply(lens: BrowserLens, command: Mapping[str, Any], view: str) -> None:
    """Answer `command` from `view` with that view's rendering."""

    data = RENDERINGS[view]
    width, height = struct.unpack(">II", data[16:24])
    lens._handle_lens_message(
        lens,
        {
            "protocol": "marimo-lens.response",
            "version": PROTOCOL_VERSION,
            "requestId": command["requestId"],
            "ok": True,
            "revision": 0,
            "payload": {
                "outputCellId": command["payload"]["outputCellId"],
                "viewId": view,
                "image": {
                    "status": "available",
                    "id": f"image:{command['requestId']}",
                    "mediaType": "image/png",
                    "width": width,
                    "height": height,
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "capturedAt": "2026-07-18T12:00:00Z",
                },
            },
        },
        [data],
    )
