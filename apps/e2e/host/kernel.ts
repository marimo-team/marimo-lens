import type { Effect as Fx } from "effect";

import {
  DomHintSchema,
  SelectionAnchorSchema,
  SelectionTargetSchema,
  TargetInfoSchema,
} from "@marimo-lens/protocol";
import { Effect, Exit, Layer, ManagedRuntime, Scope } from "effect";
import { FetchHttpClient } from "effect/http";
import { realpath } from "node:fs/promises";
import { resolve } from "node:path";
import { array, boolean, nullable, number, object, parse, record, string } from "valibot";

import { Host } from "./client";
import { discoverHost } from "./discovery";
import { StreamLost } from "./protocol";

const ReportSchema = object({
  connected: nullable(boolean()),
  error: nullable(object({ code: string(), revision: nullable(number()) })),
  read_ms: number(),
  revision: number(),
  record: nullable(string()),
  selections: array(
    object({
      id: string(),
      label: string(),
      note: string(),
      target: SelectionTargetSchema,
      cells: array(string()),
      etags: record(string(), string()),
      domHint: nullable(DomHintSchema),
      anchor: SelectionAnchorSchema,
      snapshot: object({ status: string() }),
      description: TargetInfoSchema,
    }),
  ),
  images: record(string(), object({ bytes: number(), signature: string() })),
  brief: string(),
});

const connectedLens = "import marimo_lens as _lens_api\n_current = _lens_api.connect()";
const report = `
import json as _json
import time as _time

_started = _time.perf_counter()
_requests = _current.requests
# Rendering the cut reads the brief without starting an agent's work on it.
from marimo_lens import evaluation as _evaluation
_cut = _evaluation.cut(_current)
_brief = _evaluation.render_brief(_cut) if _cut else _current.brief()
_read_ms = (_time.perf_counter() - _started) * 1000
_state = _current.get_state("_state")["_state"]
_selections = {_selection["id"]: _selection for _selection in _state["selections"]}
print(_json.dumps({
    "connected": _connected,
    "error": _error,
    "read_ms": _read_ms,
    "revision": _state["revision"],
    "record": None if _current.record is None else str(_current.record),
    "selections": [
        {
            "id": _request.id,
            "label": _request.label,
            "note": _request.note,
            "cells": list(_request.cells),
            "etags": dict(_request.etags),
            "target": _request.mark.target,
            "anchor": _selections[_request.id]["anchor"],
            "domHint": _request.mark.dom_hint,
            "description": _request.mark.description,
            "snapshot": {"status": _selections[_request.id]["snapshot"]["status"]},
        }
        for _request in _requests
        if _request.mark is not None
    ],
    "images": {
        _request.id: {
            "bytes": len(_request.mark.image),
            "signature": _request.mark.image[:8].hex(),
        }
        for _request in _requests
        if _request.mark is not None and _request.mark.image is not None
    },
    "brief": _brief,
}))
`;

export type Kernel = Awaited<ReturnType<typeof openKernel>>;

export async function openKernel(origin: string, file: string) {
  const target = await realpath(file);
  const runtime = ManagedRuntime.make(
    Host.layer.pipe(
      Layer.provide(FetchHttpClient.layer),
      Layer.provide(Layer.succeed(FetchHttpClient.RequestInit, { redirect: "manual" })),
    ),
  );
  const scope = await runtime.runPromise(Scope.make());
  const run = <A, E>(effect: Fx.Effect<A, E, Scope.Scope | Host>) =>
    runtime.runPromise(effect.pipe(Scope.provide(scope)));
  const close = async () => {
    await runtime.runPromise(Scope.close(scope, Exit.void));
    await runtime.dispose();
  };
  try {
    const notebook = await run(
      Effect.gen(function* () {
        const host = yield* Host;
        const endpoint = yield* discoverHost(origin);
        const { projects, notebooks } = yield* host.catalog(endpoint);
        for (const candidate of notebooks) {
          const root = projects.get(candidate.project_id);
          if (root && candidate.path && resolve(root, candidate.path) === target) {
            return yield* host.notebook({
              ...endpoint,
              notebookId: candidate.id,
            });
          }
        }
        return yield* new StreamLost({ message: `The marimo editor does not list ${target}` });
      }),
    );
    const execute = (code: string) => run(notebook.execute(code));
    const read = async (setup: string, code = "") => {
      const stdout = await execute(
        `_connected = None\n_error = None\n${setup}\n${code}\n${report}`,
      );
      return parse(ReportSchema, JSON.parse(stdout));
    };
    return {
      execute,
      inspect: (code?: string) => read(connectedLens, code),
      connectReport: () =>
        read(`
import marimo_lens as _lens_api
_current = lens
try:
    _connected = _lens_api.connect() is lens
except _lens_api.LensError as _caught:
    _error = {"code": _caught.code, "revision": _caught.revision}
`),
      resolve: () =>
        read(
          connectedLens,
          '_current.resolve(*[r for r in _current.requests if r.mark is not None], summary="Checked the revenue totals")',
        ),
      edit: (changes: Parameters<typeof notebook.edit>[0]) => run(notebook.edit(changes)),
      run: (ids?: ReadonlyArray<string>) => run(notebook.run(ids)),
      restart: () => run(notebook.restart()),
      agent: async (name: string) => {
        const agent = await run(notebook.agent(name));
        return { id: agent.id, messages: () => run(agent.messages()) };
      },
      close,
    };
  } catch (error) {
    await close();
    throw error;
  }
}
