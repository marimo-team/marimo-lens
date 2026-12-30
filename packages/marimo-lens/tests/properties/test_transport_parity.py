import json
import shutil
import subprocess
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from marimo_lens._adapters.anywidget.protocol.codec import (
    ProtocolError,
    capture_command,
    parse_command,
)
from marimo_lens._adapters.anywidget.protocol.messages import PROTOCOL_VERSION
from marimo_lens._compose.headless import headless
from marimo_lens._core.record.lines import RecordActor
from pydantic import ValidationError

from tests.support.browser import BrowserLens
from tests.support.factories import png, selection, snapshot_metadata
from tests.support.kernel import FakeNotebook
from tests.support.strategies import NOTES, selection_inputs

PROTOCOL = Path(__file__).resolve().parents[4] / "packages/protocol"
pytestmark = pytest.mark.skipif(
    shutil.which("node") is None, reason="Node runs the TypeScript validator"
)


def node_check(script: str, inputs: object) -> str:
    preamble = """
import {readFileSync} from "node:fs";
const inputs = JSON.parse(readFileSync(0, "utf8"));
"""
    return subprocess.run(
        ["node", "--input-type=module", "-e", preamble + script],
        cwd=PROTOCOL,
        input=json.dumps(inputs),
        encoding="utf-8",
        capture_output=True,
        check=True,
    ).stdout


@given(
    value=selection_inputs(),
    identifier=st.one_of(
        st.text(max_size=10), st.sampled_from(["👩" * 129, "\ufeff", "S1"])
    ),
    revision=st.one_of(st.integers(-1, 4), st.booleans(), st.just(2**53)),
    data=st.data(),
)
def test_client_commands_have_the_same_wire_shape(
    value: dict[str, Any], identifier: str, revision: int, data: st.DataObject
) -> None:
    stamp = "2026-10-21T11:00:00Z"
    mutation = {"selectionId": identifier, "expectedRevision": revision}
    image = png()
    metadata = snapshot_metadata(image, selection_id=value["id"])
    snapshot = data.draw(
        st.sampled_from(
            [
                value["snapshot"],
                metadata,
                {**metadata, "status": "outdated"},
                {"status": "failed", "capturedAt": stamp},
            ]
        )
    )
    value = {**value, "snapshot": snapshot}
    action = data.draw(st.sampled_from(["clear", "replace", "preserve"]))
    payloads: dict[str, dict[str, Any]] = {
        "selection.put": {
            "selection": value,
            "imageAction": action,
            "expectedRevision": 0,
            "commit": True,
        },
        "selection.activate": mutation,
        "selection.delete": mutation,
        "selection.acknowledge": mutation,
        "selection.reopen": {
            **mutation,
            "documentId": "doc",
            "documentPath": "/",
            "opening": data.draw(st.sampled_from([identifier, None])),
        },
        "standing.set": {
            "requestId": identifier,
            "opening": identifier,
            "standing": data.draw(st.sampled_from(["confirmed", "withdrawn", None])),
        },
        "image.get": {
            "sha256": data.draw(st.sampled_from(["a" * 64, "a" * 63, "G" * 64]))
        },
        "related.get": {"selectionId": identifier},
        "request.read": {"opening": identifier},
        "record.stop": {},
        "agent.choose": {"agentId": identifier},
    }
    inputs: list[dict[str, Any]] = []
    for kind, payload in payloads.items():
        base = {
            "protocol": "marimo-lens.command",
            "version": PROTOCOL_VERSION,
            "requestId": "check",
            "type": kind,
            "payload": payload,
        }
        inputs.append(base)
        inputs.append({**base, "request_id": base["requestId"], "requestId": None})
        inputs.append(
            {k if k != "requestId" else "request_id": v for k, v in base.items()}
        )
        if kind == "selection.put":
            inputs.append(
                {
                    **base,
                    "payload": {**payload, "selection": {**value, "domHint": None}},
                }
            )
        if kind == "agent.choose":
            inputs.append({**base, "payload": {"agentId": None}})
        if not payload:
            continue
        field = data.draw(st.sampled_from(list(payload)))
        inputs.append(
            {
                **base,
                "payload": {key: val for key, val in payload.items() if key != field},
            }
        )
    results = node_check(
        """
import {safeParse} from "valibot";
import {ClientCommandSchema} from "./dist/index.mjs";
console.log(JSON.stringify(inputs.map(value => safeParse(ClientCommandSchema, value).success)));
""",
        inputs,
    )
    for message, typescript in zip(inputs, json.loads(results), strict=True):
        try:
            buffers = (
                [image] if message["payload"].get("imageAction") == "replace" else []
            )
            python = parse_command(message, buffers) is not None
        except ProtocolError:
            python = False
        assert python == typescript, message


def test_both_sides_bound_a_request_id_and_an_actor_s_name_alike() -> None:
    wide = "\N{WOMAN}"
    ids = ["x" * 128, "x" * 129, "x" * 256, wide * 64, wide * 65]
    names = ["x" * 256, "x" * 257, wide * 128, wide * 129]
    commands = [
        {
            "protocol": "marimo-lens.command",
            "version": PROTOCOL_VERSION,
            "requestId": "check",
            "type": "standing.set",
            "payload": {
                "requestId": request_id,
                "opening": "open-1",
                "standing": "confirmed",
            },
        }
        for request_id in ids
    ]
    stamp = "2026-10-21T11:00:00Z"
    read = json.loads((PROTOCOL / "tests" / "requests.json").read_text())["read"]
    requests = [
        [{**read, "standing": {"value": "confirmed", "by": name, "at": stamp}}]
        for name in names
    ]
    results = node_check(
        """
import {safeParse} from "valibot";
import {ClientCommandSchema, RequestsSchema} from "./dist/index.mjs";
const accepts = (schema) => (value) => safeParse(schema, value).success;
console.log(JSON.stringify([
  inputs.commands.map(accepts(ClientCommandSchema)),
  inputs.requests.map(accepts(RequestsSchema)),
]));
""",
        {"commands": commands, "requests": requests},
    )

    def accepts(build: Callable[[], object]) -> bool:
        try:
            build()
        except (ProtocolError, ValidationError):
            return False
        return True

    assert json.loads(results) == [
        [accepts(partial(parse_command, command, [])) for command in commands],
        [
            accepts(partial(RecordActor, kind="person", source="name", id="a", name=n))
            for n in names
        ],
    ]


def test_an_interrupted_request_parses_in_the_browser() -> None:
    lens = headless((("load", "sales = [1]", "load_sales"),))
    lens.select("load", "Why one sale?")

    requests = lens.restart().published["requests"]

    [entry] = requests
    assert entry["interrupted"] is True
    parsed = node_check(
        """
import {parseRequestsTrait} from "./dist/index.mjs";
console.log(JSON.stringify(parseRequestsTrait(inputs)));
""",
        requests,
    )
    assert json.loads(parsed) == requests


def test_large_notebook_projects_only_cell_names_used_by_the_sheet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    notebook = FakeNotebook(
        monkeypatch, None, {f"cell-{i}": f"x{i} = 0" for i in range(1_001)}
    )
    notebook.names.update({"cell-999": "request", "cell-1000": "mark"})
    lens = BrowserLens(record="session")
    lens.put(selection(output_cell_id="cell-999"))
    request = lens.requests["S1"]
    lens.resolve(request, summary="Checked the request cell.")
    lens.mark("cell-1000", "Here")

    parsed = node_check(
        """
import {parseCellNamesTrait} from "./dist/index.mjs";
console.log(JSON.stringify(parseCellNamesTrait(inputs)));
""",
        lens.synced_cell_names(),
    )
    assert json.loads(parsed) == {"cell-999": "request", "cell-1000": "mark"}


@given(note=NOTES, duration=st.one_of(st.none(), st.integers(1, 300_000)))
def test_widget_publications_parse_in_the_browser(
    note: str, duration: int | None
) -> None:
    with pytest.MonkeyPatch.context() as patch:
        FakeNotebook(patch, None, {"a": "x = 0"})
        lens = BrowserLens(record="session")
        lens.put(selection(note=note, output_cell_id="a"))
        request = lens.requests["S1"]
        lens.brief(request)
        lens.reveal("a", duration_ms=duration)
        lens.resolve(request, summary="Recorded")
        lens.mark("a", "Here")
        answered = lens.open_request("Why?", cells=["a"])
        lens.resolve(answered, summary="Explained")
        lens.command(
            "standing.set",
            {
                "requestId": answered.id,
                "opening": answered.opening,
                "standing": "confirmed",
            },
        )
        lens.open_request("Next", cells=["a"])
        traits = {
            key: lens.get_state(key)[key]
            for key in (
                "_state",
                "_agents",
                "_requests",
                "_cell_names",
                "_record",
            )
        }
        lens.close()
        messages = [message for message, _ in lens.sent]
    parsed = node_check(
        """
import * as p from "./dist/index.mjs";
const {traits, messages, capture} = inputs;
p.parseOutputCaptureCommand(capture);
p.parseLensState(traits._state);
p.parseAgentsTrait(traits._agents);
console.log(JSON.stringify(p.parseRequestsTrait(traits._requests)));
p.parseCellNamesTrait(traits._cell_names);
p.parseRecordTrait(traits._record);
for (const m of messages) {
    if (m.protocol === "marimo-lens.event") p.parseAttentionEvent(m);
    else p.parseLensResponse(m);
}
""",
        {
            "traits": traits,
            "messages": messages,
            "capture": capture_command(
                request_id="capture", cell_id="a", view_id="view-1"
            ),
        },
    )
    assert json.loads(parsed) == traits["_requests"]
