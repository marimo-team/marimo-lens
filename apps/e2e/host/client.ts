import type { Event as SseEvent } from "effect/encoding/Sse";

import { Context, Effect, Layer, Option, Schema, Stream, SubscriptionRef } from "effect";
import { decode as decodeSse } from "effect/encoding/Sse";
import { HttpClient, HttpClientRequest } from "effect/http";

import type { Cell, DocumentRecord, EventData } from "./protocol";

import {
  AgentMessage,
  Deadline,
  EditRequest,
  EditResponse,
  ExecuteRequest,
  Event,
  HostRejection,
  Problem,
  ProblemDetails,
  Run,
  RunRequest,
  Runtime,
  StreamLost,
  UnsupportedOperation,
  readsEvent,
} from "./protocol";

type Endpoint = { url: string; token: string };
type Attachment = { id: string; name: string };
const AGENT_MESSAGE = "marimo.agents.message.v1";

function emptyReplica() {
  return {
    ready: false,
    cursor: undefined as string | undefined,
    failure: null as StreamLost | null,
    notebook: null as EventData<"notebook">["notebook"] | null,
    document: null as typeof DocumentRecord.Type | null,
    cells: new Map<string, typeof Cell.Type>(),
    runtimes: new Map<string, typeof Runtime.Type>(),
    runs: new Map<string, typeof Run.Type>(),
    executions: new Map<string, EventData<"execution">["execution"]>(),
    console: new Map<string, EventData<"console">["console"]>(),
    custom: [] as ReadonlyArray<EventData<"custom">["custom"]>,
  };
}

type Replica = ReturnType<typeof emptyReplica>;

// Custom deliveries survive a reset because a fresh snapshot cannot replay them.
function reset(replica: Replica): Replica {
  return { ...emptyReplica(), custom: replica.custom };
}

function replace<A extends { id: string }>(records: ReadonlyMap<string, A>, record: A) {
  return new Map(records).set(record.id, record);
}

function remove<A>(records: ReadonlyMap<string, A>, id: string) {
  const remaining = new Map(records);
  remaining.delete(id);
  return remaining;
}

function takeEvent(replica: Replica, event: Event | null, cursor?: string): Replica {
  if (event?.kind === "reset") {
    return reset(replica);
  }
  const next = { ...replica, cursor: cursor ?? replica.cursor };
  if (!event) {
    return next;
  }
  switch (event.kind) {
    case "ready":
      next.ready = true;
      break;
    case "notebook":
      next.notebook = event.data.notebook;
      break;
    case "notebook.removed":
      if (next.notebook?.id === event.data.id) {
        next.notebook = null;
      }
      break;
    case "document":
      next.document = event.data.document;
      break;
    case "cell":
      next.cells = replace(next.cells, event.data.cell);
      break;
    case "cell.removed":
      next.cells = remove(next.cells, event.data.id);
      break;
    case "runtime":
      next.runtimes = replace(next.runtimes, event.data.runtime);
      break;
    case "runtime.removed":
      next.runtimes = remove(next.runtimes, event.data.id);
      break;
    case "run":
      next.runs = replace(next.runs, event.data.run);
      break;
    case "run.removed":
      next.runs = remove(next.runs, event.data.id);
      break;
    case "execution":
      next.executions = replace(next.executions, event.data.execution);
      break;
    case "execution.removed":
      next.executions = remove(next.executions, event.data.id);
      next.console = new Map(
        [...next.console].filter(([, entry]) => entry.execution_id !== event.data.id),
      );
      break;
    case "console":
      next.console = replace(next.console, event.data.console);
      break;
    case "console.removed":
      next.console = remove(next.console, event.data.id);
      break;
    case "custom":
      if (event.data.custom.type === AGENT_MESSAGE) {
        next.custom = [...next.custom, event.data.custom];
      }
      break;
    default:
      break;
  }
  return next;
}

const wait = Effect.fn("Host.wait")(function* <A>(
  replicas: SubscriptionRef.SubscriptionRef<Replica>,
  message: string,
  find: (replica: Replica) => A | undefined,
) {
  const found = yield* SubscriptionRef.changes(replicas).pipe(
    Stream.mapEffect((replica) =>
      replica.failure ? Effect.fail(replica.failure) : Effect.succeed(find(replica)),
    ),
    Stream.filter((value): value is A => value !== undefined),
    Stream.runHead,
    Effect.timeoutOrElse({ duration: "15 seconds", orElse: () => new Deadline({ message }) }),
  );
  return yield* Option.match(found, {
    onNone: () => new StreamLost({ message }),
    onSome: Effect.succeed,
  });
});

const makeHost = Effect.gen(function* () {
  const client = HttpClient.withScope(yield* HttpClient.HttpClient);

  const request = Effect.fn("Host.request")(function* (
    endpoint: Endpoint,
    input: HttpClientRequest.HttpClientRequest,
  ) {
    return yield* client.execute(
      input.pipe(
        HttpClientRequest.prependUrl(endpoint.url),
        HttpClientRequest.bearerToken(endpoint.token),
      ),
    );
  });

  const events = (endpoint: Endpoint, path: string, headers: Record<string, string> = {}) =>
    Stream.unwrap(
      request(endpoint, HttpClientRequest.get(path, { headers })).pipe(
        Effect.flatMap((response) =>
          response.status === 200
            ? Effect.succeed(response.stream)
            : Effect.fail(
                new StreamLost({ message: `Host event stream returned HTTP ${response.status}` }),
              ),
        ),
      ),
    ).pipe(Stream.decodeText(), Stream.pipeThroughChannel(decodeSse()));

  const decodeEvent = Effect.fn("Host.decodeEvent")(function* (event: SseEvent) {
    if (!readsEvent(event.event)) {
      return null;
    }
    return yield* Schema.decodeUnknownEffect(Event)({ kind: event.event, data: event.data }).pipe(
      Effect.mapError(
        (error) =>
          new StreamLost({ message: `Invalid host ${event.event} event: ${error.message}` }),
      ),
    );
  });

  const catalogSnapshot = Effect.fn("Host.catalogSnapshot")(function* (
    endpoint: Endpoint,
    kinds: string,
  ) {
    const found = yield* events(endpoint, `/events?kinds=${kinds}`).pipe(
      Stream.mapEffect(decodeEvent),
      Stream.takeUntil((event) => event?.kind === "ready"),
      Stream.runCollect,
      Effect.mapError(
        (error) =>
          new StreamLost({
            message: `Reading the host catalog: ${error._tag === "Retry" ? "retry requested" : error.message}`,
          }),
      ),
      Effect.timeoutOrElse({
        duration: "10 seconds",
        orElse: () => new Deadline({ message: "Waiting for the host catalog" }),
      }),
    );
    if (found.at(-1)?.kind !== "ready") {
      return yield* new StreamLost({ message: "The host catalog closed before ready" });
    }
    return found;
  }, Effect.scoped);

  const catalog = Effect.fn("Host.catalog")(function* (endpoint: Endpoint) {
    const found = yield* catalogSnapshot(endpoint, "project,notebook");
    const projects = new Map<string, string | null>();
    const notebooks = new Map<string, EventData<"notebook">["notebook"]>();
    for (const event of found) {
      switch (event?.kind) {
        case "reset":
          projects.clear();
          notebooks.clear();
          break;
        case "project":
          projects.set(event.data.project.id, event.data.project.root);
          break;
        case "project.removed":
          projects.delete(event.data.id);
          break;
        case "notebook":
          notebooks.set(event.data.notebook.id, event.data.notebook);
          break;
        case "notebook.removed":
          notebooks.delete(event.data.id);
          break;
        default:
          break;
      }
    }
    return { projects, notebooks: notebooks.values() };
  });

  const open = Effect.fn("Host.open")(function* (
    endpoint: Endpoint,
    path: string,
    attachment?: Attachment,
  ) {
    const replicas = yield* SubscriptionRef.make(emptyReplica());
    const headers: Record<string, string> = attachment
      ? {
          "Marimo-Attachment-Kind": "agent",
          "Marimo-Attachment-Identity": attachment.id,
          "Marimo-Attachment-Name": attachment.name,
        }
      : {};
    const poll = Effect.gen(function* () {
      const cursor = (yield* SubscriptionRef.get(replicas)).cursor;
      if (!cursor) {
        yield* SubscriptionRef.update(replicas, reset);
      }
      yield* events(
        endpoint,
        path,
        cursor ? { ...headers, "Last-Event-ID": cursor } : headers,
      ).pipe(
        Stream.runForEach((frame) =>
          decodeEvent(frame).pipe(
            Effect.flatMap((event) =>
              SubscriptionRef.update(replicas, (state) => takeEvent(state, event, frame.id)),
            ),
          ),
        ),
      );
    }).pipe(
      Effect.ensuring(SubscriptionRef.update(replicas, (state) => ({ ...state, ready: false }))),
      Effect.scoped,
      Effect.catchTags({
        HttpClientError: () => Effect.void,
        Retry: ({ duration }) => Effect.sleep(duration),
      }),
      Effect.andThen(Effect.sleep("100 millis")),
      Effect.forever,
      Effect.catch((error) =>
        SubscriptionRef.update(replicas, (state) => ({
          ...state,
          failure: error._tag === "StreamLost" ? error : new StreamLost({ message: error.message }),
        })),
      ),
    );
    yield* Effect.forkScoped(poll);
    return replicas;
  });

  const notebook = Effect.fn("Host.notebook")(function* (
    endpoint: Endpoint & { notebookId: string },
  ) {
    const path = `/notebooks/${encodeURIComponent(endpoint.notebookId)}`;
    const replicas = yield* open(
      endpoint,
      `${path}/events?kinds=notebook,cell,document,runtime,run,execution,console`,
    );
    const ready = () =>
      wait(replicas, "Waiting for the notebook stream", (state) =>
        state.ready ? state : undefined,
      );

    const permitted = Effect.fn("Host.permitted")(function* (operation: string) {
      const replica = yield* ready();
      if (replica.notebook?.operations.includes(operation)) {
        return replica;
      }
      const catalog = yield* catalogSnapshot(endpoint, "host");
      const capabilities = catalog.findLast((event) => event?.kind === "host");

      // The notebook stream can update while the catalog snapshot is in flight.
      const current = yield* ready();
      if (current.notebook?.operations.includes(operation)) {
        return current;
      }
      if (!capabilities) {
        return yield* new StreamLost({ message: "The catalog snapshot omitted the host record" });
      }
      if (!capabilities.data.host.operations.includes(operation)) {
        return yield* new UnsupportedOperation({ operation });
      }
      return yield* new HostRejection({
        operation,
        status: current.notebook ? 403 : 404,
        message: current.notebook ? `Notebook forbids ${operation}` : "Notebook record unavailable",
      });
    });

    const mutate = Effect.fn("Host.mutate")(function* <S extends Schema.Decoder<unknown>>(
      operation: string,
      route: string,
      schema: S,
      body?: unknown,
    ) {
      const input = HttpClientRequest.post(path + route).pipe(
        HttpClientRequest.setHeader("Idempotency-Key", crypto.randomUUID()),
      );
      const response = yield* request(
        endpoint,
        body === undefined ? input : HttpClientRequest.bodyJsonUnsafe(input, body),
      );
      if (response.status < 200 || response.status >= 300) {
        const payload = yield* response.json.pipe(Effect.orElseSucceed(() => undefined));
        const problem = Schema.decodeUnknownOption(Problem)(payload).pipe(
          Option.filter((problem) => problem.status === response.status),
          Option.getOrUndefined,
        );
        const details =
          problem ??
          Schema.decodeUnknownOption(ProblemDetails)(payload).pipe(Option.getOrUndefined);
        const fields = problem ? { problem } : {};
        if (response.status === 501) {
          return yield* new UnsupportedOperation({ operation, ...fields });
        }
        return yield* new HostRejection({
          operation,
          status: response.status,
          message: details?.detail ?? details?.title ?? `HTTP ${response.status}`,
          ...fields,
        });
      }
      const payload = yield* response.json;
      return yield* Schema.decodeUnknownEffect(schema)(payload).pipe(
        Effect.mapError(
          (error) =>
            new HostRejection({
              operation,
              status: response.status,
              message: `Invalid response: ${error.message}`,
            }),
        ),
      );
    }, Effect.scoped);

    const edit = Effect.fn("Host.edit")(function* (
      edits: ReadonlyArray<{ id: string; code: string }>,
    ) {
      const state = yield* permitted("notebook.edit");
      const changes = [];
      for (const { id, code } of edits) {
        const cell = state.cells.get(id);
        if (!cell) {
          return yield* new HostRejection({
            operation: "notebook.edit",
            status: 404,
            message: `Unknown cell ${id}`,
          });
        }
        if (cell.code === null) {
          return yield* new HostRejection({
            operation: "notebook.edit",
            status: 403,
            message: `Source is withheld for cell ${id}`,
          });
        }
        changes.push({
          kind: "replace_cell",
          base_etag: cell.etag,
          cell: { id, code, name: cell.name, config: cell.config },
        });
      }
      const body = yield* Schema.decodeUnknownEffect(EditRequest)({ changes });
      const edited = yield* mutate("notebook.edit", "/edits", EditResponse, body);
      yield* wait(replicas, "Waiting for the edited document", (next) => {
        const { document } = next;
        if (!next.ready || !document || document.version < edited.document.version) {
          return undefined;
        }
        const observed = Object.entries(edited.cells).every(
          ([id, cell]) =>
            !document.order.includes(id) ||
            (cell !== null && (next.cells.get(id)?.version ?? -1) >= cell.version),
        );
        return observed ? next : undefined;
      });
      return edited;
    });

    const finished = Effect.fn("Host.finished")(function* (id: string, operation: string) {
      const { result, replica, outcome } = yield* wait(
        replicas,
        `Waiting for run ${id}`,
        (state) => {
          const result = state.runs.get(id);
          return state.ready && result?.state.status === "completed"
            ? { result, replica: state, outcome: result.state.outcome }
            : undefined;
        },
      );
      if (outcome.kind !== "succeeded") {
        const errors = [...replica.executions.values()].flatMap(({ run_id, state }) =>
          run_id === id && state.status === "completed" && state.outcome.kind === "failed"
            ? [state.outcome.error.message]
            : [],
        );
        return yield* new HostRejection({
          operation,
          status: 200,
          message: [outcome.kind, outcome.kind === "failed" ? outcome.message : null, ...errors]
            .filter(Boolean)
            .join(" "),
        });
      }
      return { result, replica };
    });

    const run = Effect.fn("Host.run")(function* (ids?: ReadonlyArray<string>) {
      const replica = yield* permitted("runtime.run");
      const cells = (ids ?? replica.document?.order ?? []).map((id) => {
        const cell = replica.cells.get(id);
        return cell ? { id, etag: cell.etag } : { id };
      });
      const body = yield* Schema.decodeUnknownEffect(RunRequest)({ cells });
      const accepted = yield* mutate("runtime.run", "/runtime/runs", Run, body);
      const { result } = yield* finished(accepted.id, "runtime.run");
      return result;
    });

    const execute = Effect.fn("Host.execute")(function* (code: string) {
      yield* permitted("runtime.execute");
      const body = yield* Schema.decodeUnknownEffect(ExecuteRequest)({ code });
      const accepted = yield* mutate("runtime.execute", "/runtime/execute", Run, body);
      const { replica } = yield* finished(accepted.id, "runtime.execute");
      const scratch = [...replica.executions.values()].find(
        ({ run_id, cell_id }) => run_id === accepted.id && cell_id === null,
      );
      return [...replica.console.values()]
        .filter(({ execution_id }) => execution_id === scratch?.id)
        .toSorted((a, b) => a.seq - b.seq)
        .flatMap(({ content }) =>
          content.kind === "text" && content.stream === "stdout" ? [content.text] : [],
        )
        .join("");
    });

    const restart = Effect.fn("Host.restart")(function* () {
      yield* permitted("runtime.restart");
      const restarted = yield* mutate("runtime.restart", "/runtime/restart", Runtime);
      const runtime = yield* wait(replicas, `Waiting for runtime ${restarted.id}`, (replica) => {
        const current = replica.runtimes.get(restarted.id);
        const status = current?.state.status;
        return replica.ready && (status === "ready" || status === "ended") ? current : undefined;
      });
      if (runtime.state.status === "ended") {
        const { outcome } = runtime.state;
        return yield* new HostRejection({
          operation: "runtime.restart",
          status: 202,
          message: [
            "Runtime ended",
            outcome.kind,
            outcome.kind === "failed" ? outcome.message : null,
          ]
            .filter(Boolean)
            .join(" "),
        });
      }
      return runtime;
    });

    const agent = Effect.fn("Host.agent")(function* (name: string) {
      const id = crypto.randomUUID();
      const agentReplicas = yield* open(endpoint, `${path}/events?kinds=custom`, { id, name });
      yield* wait(agentReplicas, `Waiting for agent ${name}`, (state) =>
        state.ready ? state : undefined,
      );
      const messages = Effect.fn("Host.agent.messages")(function* () {
        const state = yield* SubscriptionRef.get(agentReplicas);
        if (state.failure) {
          return yield* state.failure;
        }
        const collected = [];
        for (const custom of state.custom) {
          const message = yield* Schema.decodeUnknownEffect(AgentMessage)(custom.data);
          if (message.to === id || message.to === null) {
            collected.push(message.message);
          }
        }
        return collected;
      });
      return { id, messages };
    });

    yield* ready();
    return { edit, run, execute, restart, replica: ready, agent };
  });

  return { catalog, notebook };
});

export class Host extends Context.Service<Host, Effect.Success<typeof makeHost>>()("e2e/Host") {
  static readonly layer = Layer.effect(Host, makeHost);
}
