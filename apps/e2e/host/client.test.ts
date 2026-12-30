import { it } from "@effect/vitest";
import { Deferred, Effect, Exit, Fiber, Layer, Schema, Scope } from "effect";
import { HttpClient, HttpClientResponse } from "effect/http";
import { TestClock } from "effect/testing";
import { execFile } from "node:child_process";
import { readFileSync } from "node:fs";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { promisify } from "node:util";
import { expect, vi } from "vite-plus/test";

import { Host } from "./client";
import { discoverHost } from "./discovery";

const endpoint = {
  url: "http://127.0.0.1:4820/api/marimo/v1",
  token: "fixture-token",
  notebookId: "n1",
};

const fixtures = new URL("../../../tests/host-protocol/fixtures/", import.meta.url);
const fixture = (name: string) => readFileSync(new URL(`${name}.sse`, fixtures), "utf8");
const notebook = fixture("notebook-events");
const snapshot = notebook.slice(0, notebook.indexOf(": ping"));
const edits = fixture("edits");
const cellInput = { id: "c3", code: "x = 22" };
const parseJson = Schema.decodeUnknownSync(Schema.fromJsonString(Schema.Json));
const fixtureJson = (name: string) =>
  parseJson(readFileSync(new URL(`${name}.json`, fixtures), "utf8"));

const notebookRecord = (operations: ReadonlyArray<string>) =>
  frames("notebook", {
    notebook: { id: "n1", project_id: "p1", path: "forecasts.py", operations },
  });
const scratchSnapshot = (cursor: string) =>
  notebookRecord(["runtime.execute"]) + frames("ready", {}, cursor);

function frames(kind: string, data: unknown, cursor?: string) {
  return `${cursor ? `id: ${cursor}\n` : ""}event: ${kind}\ndata: ${JSON.stringify(data)}\n\n`;
}

const messageFrame = (to: string, note: string) =>
  frames("custom", {
    custom: { type: "marimo.agents.message.v1", data: { to, message: { note } } },
  });

const consoleLine = (id: string, executionId: string, seq: number, text: string) =>
  frames("console", {
    console: {
      id,
      execution_id: executionId,
      seq,
      content: { kind: "text", stream: "stdout", text },
    },
  });

function requestJson(request: Parameters<Parameters<typeof HttpClient.make>[0]>[0]) {
  if (request.body._tag !== "Uint8Array") {
    throw new Error("Expected a JSON request body");
  }
  return parseJson(new TextDecoder().decode(request.body.body));
}

function responseStream(initial: string, signal: AbortSignal, status = 200) {
  let sink: ReadableStreamDefaultController<Uint8Array> | undefined;
  const encoder = new TextEncoder();
  const response = new Response(
    new ReadableStream<Uint8Array>({
      start(controller) {
        sink = controller;
        controller.enqueue(encoder.encode(initial));
        signal.addEventListener(
          "abort",
          () => {
            if (sink) {
              sink.close();
              sink = undefined;
            }
          },
          { once: true },
        );
      },
      cancel() {
        sink = undefined;
      },
    }),
    { status, headers: { "content-type": "text/event-stream" } },
  );
  return {
    response,
    send: (text: string) => sink?.enqueue(encoder.encode(text)),
    end: () => {
      sink?.close();
      sink = undefined;
    },
  };
}

function fakeHost(
  respond: (
    request: Parameters<Parameters<typeof HttpClient.make>[0]>[0],
    url: URL,
    signal: AbortSignal,
  ) => Response,
) {
  return Host.layer.pipe(
    Layer.provide(
      Layer.succeed(
        HttpClient.HttpClient,
        HttpClient.make((request, url, signal) =>
          Effect.sync(() => HttpClientResponse.fromWeb(request, respond(request, url, signal))),
        ),
      ),
    ),
  );
}

it.effect("opens a ready notebook with a restored execution", () =>
  Effect.gen(function* () {
    const execution = fixtureJson("execution-restored");
    const restored = snapshot.replace("id: 95", frames("execution", { execution }) + "id: 95");
    const hostLayer = fakeHost(
      (_request, _url, signal) => responseStream(restored, signal).response,
    );

    yield* Effect.gen(function* () {
      const host = yield* Host;
      const client = yield* host.notebook(endpoint);
      expect((yield* client.replica()).executions.get("e-restored")).toMatchObject({
        id: "e-restored",
        run_id: null,
        cell_id: "c3",
      });
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("uses a ready snapshot's etag and resumes an accepted edit without repeating it", () =>
  Effect.gen(function* () {
    const opened = yield* Deferred.make<ReturnType<typeof responseStream>>();
    const reconnected = yield* Deferred.make<ReturnType<typeof responseStream>>();
    let stream: ReturnType<typeof responseStream>;
    let writes = 0;
    let resume: string | undefined;
    const hostLayer = fakeHost((request, url, signal) => {
      if (url.pathname.endsWith("/events")) {
        resume = request.headers["last-event-id"];
        stream = responseStream(
          resume
            ? ""
            : snapshot.replaceAll('"expand_output":false', '"expand_output":false,"future":true'),
          signal,
        );
        Deferred.doneUnsafe(resume ? reconnected : opened, Effect.succeed(stream));
        return stream.response;
      }
      writes += 1;
      expect(request.headers.authorization).toBe("Bearer fixture-token");
      expect(request.headers["idempotency-key"]).toBeTruthy();
      expect(requestJson(request)).toEqual({
        changes: [
          {
            kind: "replace_cell",
            base_etag: "5cf78587dcf22d8d",
            cell: {
              ...cellInput,
              name: "_",
              config: { column: null, disabled: false, hide_code: false, expand_output: false },
            },
          },
        ],
      });
      stream.end();
      return Response.json({
        document: { order: ["c1", "c2", "c3"], etag: "f01a47d5aa0cad55", version: 2 },
        cells: { c3: { etag: "dde89bbcc1863211", version: 2 } },
      });
    });
    yield* Effect.gen(function* () {
      const host = yield* Host;
      const reading = yield* host.notebook(endpoint).pipe(Effect.forkScoped);
      yield* Deferred.await(opened);
      const client = yield* Fiber.join(reading);
      const editing = yield* client.edit([cellInput]).pipe(Effect.forkChild);
      yield* TestClock.adjust("100 millis");
      const next = yield* Deferred.await(reconnected);
      expect(resume).toBe("95");
      next.send(edits + frames("ready", {}, "103"));
      expect((yield* Fiber.join(editing)).cells.c3?.etag).toBe("dde89bbcc1863211");
      expect(writes).toBe(1);
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("returns an accepted edit after a later deletion on resume", () =>
  Effect.gen(function* () {
    const reconnected = yield* Deferred.make<ReturnType<typeof responseStream>>();
    let stream: ReturnType<typeof responseStream>;
    let writes = 0;
    const hostLayer = fakeHost((request, _url, signal) => {
      if (request.method === "GET") {
        const cursor = request.headers["last-event-id"];
        stream = responseStream(cursor ? "" : snapshot, signal);
        if (cursor) {
          expect(cursor).toBe("95");
          Deferred.doneUnsafe(reconnected, Effect.succeed(stream));
        }
        return stream.response;
      }
      writes += 1;
      stream.end();
      return Response.json({
        document: { order: ["c1", "c3", "k7f2"], etag: "edited", version: 2 },
        cells: { c3: { etag: "changed-c3", version: 2 } },
      });
    });

    yield* Effect.gen(function* () {
      const host = yield* Host;
      const client = yield* host.notebook(endpoint);
      const editing = yield* client.edit([cellInput]).pipe(Effect.forkChild);
      yield* TestClock.adjust("100 millis");
      const next = yield* Deferred.await(reconnected);
      next.send(
        frames("cell.removed", { id: "c3" }, "97") +
          frames(
            "document",
            { document: { order: ["c1", "k7f2"], etag: "deleted", version: 3 } },
            "98",
          ),
      );
      yield* TestClock.adjust("1 second");
      expect(editing.pollUnsafe()).toBeUndefined();
      next.send(frames("ready", {}, "98"));
      yield* TestClock.adjust("15 seconds");
      expect((yield* Fiber.join(editing)).cells.c3).toEqual({ etag: "changed-c3", version: 2 });
      expect(writes).toBe(1);
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("returns an accepted edit whose response already reflects a later deletion", () =>
  Effect.gen(function* () {
    let stream: ReturnType<typeof responseStream>;
    const hostLayer = fakeHost((request, _url, signal) => {
      if (request.method === "GET") {
        stream = responseStream(snapshot, signal);
        return stream.response;
      }
      stream.send(
        frames("cell.removed", { id: "c3" }, "97") +
          frames(
            "document",
            { document: { order: ["c1", "k7f2"], etag: "deleted", version: 3 } },
            "98",
          ),
      );
      return Response.json({
        document: { order: ["c1", "k7f2"], etag: "deleted", version: 3 },
        cells: { c3: { etag: "changed-c3", version: 2 } },
      });
    });

    yield* Effect.gen(function* () {
      const host = yield* Host;
      const client = yield* host.notebook(endpoint);
      const edited = yield* client.edit([cellInput]);
      expect(edited.document.version).toBe(3);
      expect(edited.cells.c3).toEqual({ etag: "changed-c3", version: 2 });
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("rebuilds the notebook on a reconnect before the first cursor", () =>
  Effect.gen(function* () {
    let connections = 0;
    let writes = 0;
    const hostLayer = fakeHost((request, _url, signal) => {
      if (request.method === "GET") {
        expect(request.headers["last-event-id"]).toBeUndefined();
        connections += 1;
        if (connections === 1) {
          const staleCell = snapshot.split("\n\n").find((frame) => frame.includes('"id":"c3"'))!;
          const stream = responseStream(staleCell.replace(/^id: .*\n/, "") + "\n\n", signal);
          stream.end();
          return stream.response;
        }
        return responseStream(
          notebookRecord(["notebook.edit"]) +
            frames("document", { document: { order: [], version: 2, etag: "empty" } }) +
            frames("ready", {}, "fresh"),
          signal,
        ).response;
      }
      writes += 1;
      return new Response(null, { status: 501 });
    });
    yield* Effect.gen(function* () {
      const host = yield* Host;
      const reading = yield* host.notebook(endpoint).pipe(Effect.forkScoped);
      yield* TestClock.adjust("100 millis");
      const client = yield* Fiber.join(reading);
      expect(yield* Effect.flip(client.edit([cellInput]))).toMatchObject({
        _tag: "HostRejection",
        status: 404,
      });
      expect(connections).toBe(2);
      expect(writes).toBe(0);
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("holds edits during an SSE retry delay and until the resumed stream is ready", () =>
  Effect.gen(function* () {
    const reconnected = yield* Deferred.make<ReturnType<typeof responseStream>>();
    let stream: ReturnType<typeof responseStream>;
    let writes = 0;
    const hostLayer = fakeHost((request, _url, signal) => {
      if (request.method === "GET") {
        const cursor = request.headers["last-event-id"];
        stream = responseStream(cursor ? "" : snapshot, signal);
        if (cursor) {
          expect(cursor).toBe("95");
          Deferred.doneUnsafe(reconnected, Effect.succeed(stream));
        }
        return stream.response;
      }
      writes += 1;
      return Response.json(
        {
          type: "urn:marimo:problem:conflict",
          title: "Conflict",
          status: 409,
          detail: "Edit conflict",
        },
        { status: 409 },
      );
    });
    yield* Effect.gen(function* () {
      const host = yield* Host;
      const client = yield* host.notebook(endpoint);
      stream.send("retry: 1000\n\n");
      yield* TestClock.adjust("500 millis");
      const edit = yield* client.edit([cellInput]).pipe(Effect.flip, Effect.forkChild);
      yield* TestClock.adjust("200 millis");
      expect(writes).toBe(0);
      yield* TestClock.adjust("400 millis");
      const next = yield* Deferred.await(reconnected);
      expect(writes).toBe(0);
      next.send(frames("ready", {}, "resumed"));
      expect(yield* Fiber.join(edit)).toMatchObject({ _tag: "HostRejection", status: 409 });
      expect(writes).toBe(1);
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("discards prior cell records on reset and waits for ready before accepting edits", () =>
  Effect.gen(function* () {
    const reconnected = yield* Deferred.make<ReturnType<typeof responseStream>>();
    let stream: ReturnType<typeof responseStream>;
    let writes = 0;
    const hostLayer = fakeHost((request, _url, signal) => {
      if (request.method === "GET") {
        const resume = request.headers["last-event-id"];
        stream = responseStream(
          resume ? fixture("events-reset").split("id:")[0] : snapshot,
          signal,
        );
        if (resume) {
          Deferred.doneUnsafe(reconnected, Effect.succeed(stream));
        }
        return stream.response;
      }
      writes += 1;
      return new Response(null, { status: 501 });
    });
    yield* Effect.gen(function* () {
      const host = yield* Host;
      const client = yield* host.notebook(endpoint);
      stream.end();
      yield* TestClock.adjust("100 millis");
      const next = yield* Deferred.await(reconnected);
      const edit = yield* client
        .edit([{ id: "k7f2", code: "y = 23" }])
        .pipe(Effect.flip, Effect.forkChild);
      yield* TestClock.adjust("1 second");
      expect(writes).toBe(0);
      next.send(notebookRecord(["notebook.edit"]) + frames("ready", {}, "fresh"));
      expect(yield* Fiber.join(edit)).toMatchObject({ _tag: "HostRejection", status: 404 });
      expect(writes).toBe(0);
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("collects stdout owned by the scratch execution", () =>
  Effect.gen(function* () {
    let stream: ReturnType<typeof responseStream>;
    const hostLayer = fakeHost((request, _url, signal) => {
      if (request.method === "GET") {
        stream = responseStream(scratchSnapshot("0"), signal);
        return stream.response;
      }
      const dependent = frames("execution", {
        execution: {
          id: "dependent",
          cell_id: "c3",
          run_id: "run-scratch",
          state: { status: "completed", outcome: { kind: "succeeded" } },
        },
      });
      stream.send(
        fixture("run").replace(
          "id: 98",
          dependent + consoleLine("dependent-stdout", "dependent", 0, "cell output\n") + "id: 98",
        ),
      );
      return Response.json(
        {
          id: "run-scratch",
          runtime_id: "r1",
          state: { status: "queued" },
        },
        { status: 202 },
      );
    });
    yield* Effect.gen(function* () {
      const host = yield* Host;
      const client = yield* host.notebook(endpoint);
      expect(yield* client.execute("print(1 + 1)")).toBe("2\n");
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("returns retained stdout after console and execution removals", () =>
  Effect.gen(function* () {
    let stream: ReturnType<typeof responseStream>;
    const run = { id: "run-scratch", runtime_id: "r1" };
    const execution = (id: string) =>
      frames("execution", {
        execution: { id, run_id: run.id, cell_id: null, state: { status: "running" } },
      });
    const hostLayer = fakeHost((request, _url, signal) => {
      if (request.method === "GET") {
        stream = responseStream(scratchSnapshot("0"), signal);
        return stream.response;
      }
      stream.send(
        execution("scratch") +
          consoleLine("cleared", "scratch", 0, "cleared\n") +
          consoleLine("later", "scratch", 2, "partial\n") +
          consoleLine("later", "scratch", 2, "second\n") +
          consoleLine("earlier", "scratch", 1, "first\n") +
          frames("console.removed", { id: "cleared" }) +
          consoleLine("discarded", "attempt", 0, "discarded\n") +
          execution("attempt") +
          frames("execution.removed", { id: "attempt" }) +
          frames("run", {
            run: { ...run, state: { status: "completed", outcome: { kind: "succeeded" } } },
          }),
      );
      return Response.json({ ...run, state: { status: "queued" } }, { status: 202 });
    });

    yield* Effect.gen(function* () {
      const host = yield* Host;
      const client = yield* host.notebook(endpoint);
      expect(yield* client.execute("print('first')\nprint('second')")).toBe("first\nsecond\n");
      const replica = yield* client.replica();
      expect([...replica.executions.keys()]).toEqual(["scratch"]);
      expect([...replica.console.keys()].sort()).toEqual(["earlier", "later"]);
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("collects scratch stdout once the snapshot after a reset is ready", () =>
  Effect.gen(function* () {
    const reconnected = yield* Deferred.make<ReturnType<typeof responseStream>>();
    let stream: ReturnType<typeof responseStream>;
    const run = { id: "run-scratch", runtime_id: "r1" };
    const hostLayer = fakeHost((request, _url, signal) => {
      if (request.method === "GET") {
        const cursor = request.headers["last-event-id"];
        stream = responseStream(cursor ? frames("reset", {}) : scratchSnapshot("0"), signal);
        if (cursor) {
          Deferred.doneUnsafe(reconnected, Effect.succeed(stream));
        }
        return stream.response;
      }
      stream.end();
      return Response.json({ ...run, state: { status: "queued" } }, { status: 202 });
    });
    yield* Effect.gen(function* () {
      const host = yield* Host;
      const client = yield* host.notebook(endpoint);
      const executing = yield* client.execute("print(42)").pipe(Effect.forkChild);
      yield* TestClock.adjust("100 millis");
      const next = yield* Deferred.await(reconnected);
      next.send(
        frames("run", {
          run: { ...run, state: { status: "completed", outcome: { kind: "succeeded" } } },
        }),
      );
      yield* TestClock.adjust("1 second");
      next.send(
        frames("console", {
          console: {
            id: "stdout",
            execution_id: "execution",
            seq: 0,
            content: { kind: "text", stream: "stdout", text: "42\n" },
          },
        }) +
          frames("execution", {
            execution: {
              id: "execution",
              run_id: run.id,
              cell_id: null,
              state: { status: "running" },
            },
          }) +
          scratchSnapshot("fresh"),
      );
      expect(yield* Fiber.join(executing)).toBe("42\n");
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("reports the problem title when the host omits detail", () =>
  Effect.gen(function* () {
    const hostLayer = fakeHost((request, _url, signal) =>
      request.method === "GET"
        ? responseStream(snapshot, signal).response
        : Response.json(
            { type: "urn:marimo:problem:conflict", title: "Conflict", status: 409 },
            { status: 409 },
          ),
    );
    yield* Effect.gen(function* () {
      const host = yield* Host;
      const client = yield* host.notebook(endpoint);
      expect(yield* Effect.flip(client.edit([cellInput]))).toMatchObject({
        _tag: "HostRejection",
        status: 409,
        message: "Conflict",
      });
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("times out while waiting for notebook readiness", () =>
  Effect.gen(function* () {
    const hostLayer = fakeHost(
      (_request, _url, signal) => responseStream(notebookRecord([]), signal).response,
    );
    yield* Effect.gen(function* () {
      const host = yield* Host;
      const waiting = yield* host.notebook(endpoint).pipe(Effect.flip, Effect.forkScoped);
      yield* TestClock.adjust("15 seconds");
      expect(yield* Fiber.join(waiting)).toMatchObject({ _tag: "Deadline" });
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("collects addressed agent messages and closes the attachment with its scope", () =>
  Effect.gen(function* () {
    let agentSignal: AbortSignal | undefined;
    const hostLayer = fakeHost((request, _url, signal) => {
      if (request.headers["marimo-attachment-kind"] !== "agent") {
        return responseStream(snapshot, signal).response;
      }
      agentSignal = signal;
      expect(request.headers["marimo-attachment-name"]).toBe("Notebook reviewer");
      const id = request.headers["marimo-attachment-identity"];
      return responseStream(
        fixture("custom-events") +
          messageFrame(id, "Review April") +
          messageFrame("somebody-else", "Review June"),
        signal,
      ).response;
    });
    yield* Effect.gen(function* () {
      const host = yield* Host;
      const scope = yield* Scope.make();
      const client = yield* host.notebook(endpoint).pipe(Scope.provide(scope));
      const agent = yield* client.agent("Notebook reviewer").pipe(Scope.provide(scope));
      yield* TestClock.adjust("1 millis");
      expect(yield* agent.messages()).toEqual([{ note: "Review April" }]);
      expect(agentSignal?.aborted).toBe(false);
      yield* Scope.close(scope, Exit.void);
      expect(agentSignal?.aborted).toBe(true);
    }).pipe(Effect.provide(hostLayer));
  }),
);

it.effect("keeps delivered agent messages across a reset", () =>
  Effect.gen(function* () {
    const reconnected = yield* Deferred.make<ReturnType<typeof responseStream>>();
    let id = "";
    const hostLayer = fakeHost((request, _url, signal) => {
      if (request.headers["marimo-attachment-kind"] !== "agent") {
        return responseStream(snapshot, signal).response;
      }
      id = String(request.headers["marimo-attachment-identity"]);
      if (request.headers["last-event-id"]) {
        const stream = responseStream(frames("reset", {}), signal);
        Deferred.doneUnsafe(reconnected, Effect.succeed(stream));
        return stream.response;
      }
      const stream = responseStream(
        frames("ready", {}, "1") +
          messageFrame(id, "Review April").replace("event:", "id: 2\nevent:"),
        signal,
      );
      stream.end();
      return stream.response;
    });
    yield* Effect.gen(function* () {
      const host = yield* Host;
      const client = yield* host.notebook(endpoint);
      const agent = yield* client.agent("Notebook reviewer");
      yield* TestClock.adjust("100 millis");
      const next = yield* Deferred.await(reconnected);
      next.send(frames("ready", {}, "3") + messageFrame(id, "Review June"));
      yield* TestClock.adjust("1 millis");
      expect(yield* agent.messages()).toEqual([{ note: "Review April" }, { note: "Review June" }]);
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("uses a replacement cell's source visibility when its etag and version match", () =>
  Effect.gen(function* () {
    let stream: ReturnType<typeof responseStream>;
    let writes = 0;
    const hostLayer = fakeHost((request, _url, signal) => {
      if (request.method === "GET") {
        stream = responseStream(snapshot, signal);
        return stream.response;
      }
      writes += 1;
      return new Response(null, { status: 501 });
    });

    yield* Effect.gen(function* () {
      const host = yield* Host;
      const client = yield* host.notebook(endpoint);
      expect((yield* client.replica()).cells.get("c3")?.code).toBe("x = 21");
      stream.send(frames("cell", { cell: fixtureJson("cell-withheld") }, "96"));
      yield* TestClock.adjust("1 millis");
      expect((yield* client.replica()).cells.get("c3")?.code).toBeNull();
      expect(yield* Effect.flip(client.edit([cellInput]))).toMatchObject({
        _tag: "HostRejection",
        status: 403,
        message: "Source is withheld for cell c3",
      });
      expect(writes).toBe(0);
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("checks current notebook permissions and distinguishes host capabilities", () =>
  Effect.gen(function* () {
    let stream: ReturnType<typeof responseStream>;
    let writes = 0;
    let capabilities = ["notebook.edit", "future.operation"];
    const hostLayer = fakeHost((request, url, signal) => {
      if (url.pathname === "/api/marimo/v1/events") {
        expect(url.searchParams.get("kinds")).toBe("host");
        return responseStream(
          frames("host", { host: { operations: capabilities } }) + frames("ready", {}),
          signal,
        ).response;
      }
      if (request.method === "GET") {
        expect(url.searchParams.get("kinds")?.split(",")).toContain("notebook");
        stream = responseStream(snapshot, signal);
        return stream.response;
      }
      writes += 1;
      return Response.json({
        document: { order: ["c1", "c3", "k7f2"], etag: "current", version: 1 },
        cells: {},
      });
    });

    yield* Effect.gen(function* () {
      const host = yield* Host;
      const client = yield* host.notebook(endpoint);
      stream.send(notebookRecord([]));
      yield* TestClock.adjust("1 millis");
      expect(yield* Effect.flip(client.edit([cellInput]))).toMatchObject({
        _tag: "HostRejection",
        status: 403,
        operation: "notebook.edit",
      });

      capabilities = [];
      expect(yield* Effect.flip(client.edit([cellInput]))).toMatchObject({
        _tag: "UnsupportedOperation",
        operation: "notebook.edit",
      });
      expect(writes).toBe(0);

      stream.send(notebookRecord(["notebook.edit"]));
      capabilities = ["notebook.edit"];
      yield* TestClock.adjust("1 millis");
      yield* client.edit([cellInput]);
      expect(writes).toBe(1);
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("keeps a stale edit's problem and uses a new key for the revised edit", () =>
  Effect.gen(function* () {
    let stream: ReturnType<typeof responseStream>;
    const keys: Array<string> = [];
    const hostLayer = fakeHost((request, _url, signal) => {
      if (request.method === "GET") {
        stream = responseStream(snapshot, signal);
        return stream.response;
      }
      keys.push(String(request.headers["idempotency-key"]));
      if (keys.length === 1) {
        expect(requestJson(request)).toMatchObject({
          changes: [{ base_etag: "5cf78587dcf22d8d" }],
        });
        return Response.json(fixtureJson("problems/precondition-failed"), {
          status: 412,
          headers: { "content-type": "application/problem+json" },
        });
      }
      expect(requestJson(request)).toMatchObject({
        changes: [{ base_etag: "dde89bbcc1863211", cell: { code: "x = 23" } }],
      });
      return Response.json({
        document: { order: ["c1", "c2", "c3"], etag: "f01a47d5aa0cad55", version: 2 },
        cells: {},
      });
    });

    yield* Effect.gen(function* () {
      const host = yield* Host;
      const client = yield* host.notebook(endpoint);
      expect(yield* Effect.flip(client.edit([cellInput]))).toMatchObject({
        _tag: "HostRejection",
        status: 412,
        problem: {
          type: "urn:marimo:problem:precondition-failed",
          status: 412,
          index: 0,
          document: { order: ["c1", "c2", "c3"], version: 2 },
          cell: { id: "c3", code: "x = 22", etag: "dde89bbcc1863211" },
        },
      });
      stream.send(edits);
      yield* TestClock.adjust("1 millis");
      yield* client.edit([{ id: "c3", code: "x = 23" }]);
      expect(keys).toHaveLength(2);
      expect(keys[0]).toBeTruthy();
      expect(keys[1]).toBeTruthy();
      expect(keys[0]).not.toBe(keys[1]);
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("keeps the choices in a decision-required problem", () =>
  Effect.gen(function* () {
    const problem = {
      type: "urn:marimo:problem:decision-required",
      title: "Decision required",
      status: 409,
      decisions: [
        {
          id: "environment",
          prompt: "Where should forecasts.py run?",
          options: [{ id: "sandbox", label: "Sandbox from the notebook's dependencies" }],
        },
      ],
    };
    const hostLayer = fakeHost((request, _url, signal) =>
      request.method === "GET"
        ? responseStream(notebookRecord(["runtime.restart"]) + frames("ready", {}), signal).response
        : Response.json(problem, { status: 409 }),
    );

    yield* Effect.gen(function* () {
      const host = yield* Host;
      const client = yield* host.notebook(endpoint);
      expect(yield* Effect.flip(client.restart())).toMatchObject({ problem });
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("reports the replacement runtime's ended outcome after an earlier ready record", () =>
  Effect.gen(function* () {
    const accepted = yield* Deferred.make<ReturnType<typeof responseStream>>();
    let stream: ReturnType<typeof responseStream>;
    const hostLayer = fakeHost((request, _url, signal) => {
      if (request.method === "GET") {
        stream = responseStream(notebookRecord(["runtime.restart"]) + frames("ready", {}), signal);
        return stream.response;
      }
      const response = responseStream("", signal, 202);
      Deferred.doneUnsafe(accepted, Effect.succeed(response));
      return response.response;
    });

    yield* Effect.gen(function* () {
      const host = yield* Host;
      const client = yield* host.notebook(endpoint);
      const restarting = yield* client.restart().pipe(Effect.flip, Effect.forkChild);
      const response = yield* Deferred.await(accepted);
      stream.send(
        frames("runtime", { runtime: { id: "r2", state: { status: "ready" } } }) +
          frames("runtime", {
            runtime: {
              id: "r2",
              state: { status: "ended", outcome: { kind: "failed", message: "Kernel exited" } },
            },
          }),
      );
      yield* TestClock.adjust("1 millis");
      response.send(JSON.stringify({ id: "r2", state: { status: "starting" } }));
      response.end();
      yield* TestClock.adjust("15 seconds");
      expect(yield* Fiber.join(restarting)).toMatchObject({
        _tag: "HostRejection",
        operation: "runtime.restart",
        message: "Runtime ended failed Kernel exited",
      });
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("waits for a retained run record when a completed run has been removed", () =>
  Effect.gen(function* () {
    const accepted = yield* Deferred.make<ReturnType<typeof responseStream>>();
    let stream: ReturnType<typeof responseStream>;
    const hostLayer = fakeHost((request, _url, signal) => {
      if (request.method === "GET") {
        stream = responseStream(scratchSnapshot("0"), signal);
        return stream.response;
      }
      const response = responseStream("", signal, 202);
      Deferred.doneUnsafe(accepted, Effect.succeed(response));
      return response.response;
    });

    yield* Effect.gen(function* () {
      const host = yield* Host;
      const client = yield* host.notebook(endpoint);
      const executing = yield* client.execute("print(2)").pipe(Effect.flip, Effect.forkChild);
      const response = yield* Deferred.await(accepted);
      stream.send(fixture("run") + frames("run.removed", { id: "run-scratch" }, "99"));
      yield* TestClock.adjust("1 millis");
      response.send(JSON.stringify({ id: "run-scratch", state: { status: "queued" } }));
      response.end();
      yield* TestClock.adjust("15 seconds");
      expect(yield* Fiber.join(executing)).toMatchObject({ _tag: "Deadline" });
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("discards removed runtime records", () =>
  Effect.gen(function* () {
    const hostLayer = fakeHost(
      (_request, _url, signal) =>
        responseStream(
          frames("runtime", { runtime: { id: "r1", state: { status: "ready" } } }) +
            frames("runtime.removed", { id: "r1" }) +
            frames("ready", {}),
          signal,
        ).response,
    );

    yield* Effect.gen(function* () {
      const host = yield* Host;
      const client = yield* host.notebook(endpoint);
      expect((yield* client.replica()).runtimes.has("r1")).toBe(false);
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("requires cells in a run request", () =>
  Effect.gen(function* () {
    let writes = 0;
    const hostLayer = fakeHost((request, _url, signal) => {
      if (request.method === "GET") {
        return responseStream(snapshot, signal).response;
      }
      writes += 1;
      return new Response(null, { status: 400 });
    });

    yield* Effect.gen(function* () {
      const host = yield* Host;
      const client = yield* host.notebook(endpoint);
      expect(yield* Effect.flip(client.run([]))).toMatchObject({ _tag: "SchemaError" });
      expect(writes).toBe(0);
    }).pipe(Effect.provide(hostLayer));
  }).pipe(Effect.scoped),
);

it.effect("reports invalid runtime statuses and run outcomes on the notebook stream", () =>
  Effect.gen(function* () {
    const invalid = [
      ["runtime", { runtime: { id: "r2", state: { status: "running" } } }],
      ["run", { run: { id: "run", state: { status: "completed", outcome: { kind: "stopped" } } } }],
    ] as const;
    for (const [kind, data] of invalid) {
      const hostLayer = fakeHost(
        (_request, _url, signal) =>
          responseStream(frames(kind, data) + frames("ready", {}), signal).response,
      );

      yield* Effect.gen(function* () {
        const host = yield* Host;
        expect(yield* Effect.flip(host.notebook(endpoint))).toMatchObject({
          _tag: "StreamLost",
          message: expect.stringContaining(`Invalid host ${kind} event`),
        });
      }).pipe(Effect.scoped, Effect.provide(hostLayer));
    }
  }),
);

it.effect("discovers the editor at the selected origin using its live local host record", () =>
  Effect.gen(function* () {
    const state = yield* Effect.acquireRelease(
      Effect.promise(() => mkdtemp(join(tmpdir(), "marimo-host-discovery-"))),
      (path) => Effect.promise(() => rm(path, { force: true, recursive: true })),
    );
    vi.stubEnv("MARIMO_LENS_E2E_STATE", state);
    if (process.platform === "win32") {
      vi.stubEnv("USERPROFILE", state);
    }
    yield* Effect.addFinalizer(() => Effect.sync(() => vi.unstubAllEnvs()));

    const record = yield* Schema.decodeUnknownEffect(
      Schema.Struct({
        version: Schema.Literal(1),
        process: Schema.Struct({ pid: Schema.Int, started_at: Schema.String }),
        name: Schema.String,
        url: Schema.String,
        token: Schema.String,
      }),
    )(fixtureJson("record"));
    const { stdout } = yield* Effect.tryPromise(() =>
      promisify(execFile)("uv", [
        "run",
        "--locked",
        "python",
        "-c",
        "import datetime, psutil, sys\nprint(datetime.datetime.fromtimestamp(psutil.Process(int(sys.argv[1])).create_time(), datetime.UTC).isoformat())",
        String(process.pid),
      ]),
    );
    const started = stdout.trim();
    const origin = new URL(record.url).origin;
    const remote = "http://192.0.2.1:52817";
    const https = origin.replace("http:", "https:");
    const directory = join(state, process.platform === "win32" ? ".marimo" : "marimo", "hosts-v1");
    const write = (name: string, value: typeof record, mode = 0o600) =>
      Effect.promise(() =>
        writeFile(join(directory, `${name}.json`), JSON.stringify(value), { mode }),
      );

    yield* Effect.promise(() => mkdir(directory, { mode: 0o700, recursive: true }));
    yield* write("a-stale", {
      ...record,
      process: {
        pid: process.pid,
        started_at: new Date(Date.parse(started) - 60_000).toISOString(),
      },
      token: "stale-token",
    });
    const live = { ...record, process: { pid: process.pid, started_at: started } };
    yield* write("b-other", { ...live, url: live.url.replace(":52817", ":52818") });
    yield* write("c-remote", { ...live, url: live.url.replace(origin, remote) });
    yield* write("d-https", { ...live, url: live.url.replace(origin, https) });
    if (process.platform !== "win32") {
      yield* write("e-public", { ...live, token: "public-token" }, 0o644);
    }
    for (const invalid of [origin, remote, https]) {
      expect(yield* Effect.flip(discoverHost(invalid))).toMatchObject({ _tag: "StreamLost" });
    }

    yield* write("f-current", live);
    expect(yield* discoverHost(origin)).toEqual({ url: record.url, token: record.token });
  }).pipe(Effect.scoped),
);
