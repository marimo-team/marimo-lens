import { Schema } from "effect";

const Id = Schema.String.check(Schema.isMinCodePoints(1));
const Etag = Schema.String.check(Schema.isMinCodePoints(1));
const Version = Schema.Int.check(Schema.isGreaterThanOrEqualTo(1));
const Operations = Schema.Array(Schema.String);

export const DocumentRecord = Schema.Struct({
  etag: Etag,
  version: Version,
  order: Schema.Array(Id),
});

const CellConfig = Schema.Struct({
  column: Schema.NullOr(Schema.Int),
  disabled: Schema.Boolean,
  hide_code: Schema.Boolean,
  expand_output: Schema.Boolean,
});

const CellFields = { id: Id, name: Schema.String, config: CellConfig };
const CellVersion = Schema.Struct({ etag: Etag, version: Version });

export const Cell = Schema.Struct({
  ...CellFields,
  ...CellVersion.fields,
  code: Schema.NullOr(Schema.String),
});

export const EditRequest = Schema.Struct({
  changes: Schema.Array(
    Schema.Struct({
      kind: Schema.Literal("replace_cell"),
      base_etag: Etag,
      cell: Schema.Struct({ ...CellFields, code: Schema.String }),
    }),
  ),
});

export const RunRequest = Schema.Struct({
  cells: Schema.Array(Schema.Struct({ id: Id, etag: Schema.optionalKey(Etag) })).check(
    Schema.isMinLength(1),
  ),
});

export const ExecuteRequest = Schema.Struct({ code: Schema.String });

export const EditResponse = Schema.Struct({
  document: DocumentRecord,
  cells: Schema.Record(Schema.String, Schema.NullOr(CellVersion)),
});

const Succeeded = Schema.Struct({ kind: Schema.Literal("succeeded") });
const Cancelled = Schema.Struct({ kind: Schema.Literal("cancelled") });
const Failed = Schema.Struct({
  kind: Schema.Literal("failed"),
  message: Schema.NullOr(Schema.String),
});

export const Run = Schema.Struct({
  id: Id,
  state: Schema.Union([
    Schema.Struct({ status: Schema.Literals(["queued", "running"]) }),
    Schema.Struct({
      status: Schema.Literal("completed"),
      outcome: Schema.Union([Succeeded, Failed, Cancelled]),
    }),
  ]),
});

export const Runtime = Schema.Struct({
  id: Id,
  state: Schema.Union([
    Schema.Struct({ status: Schema.Literals(["starting", "ready", "stopping"]) }),
    Schema.Struct({
      status: Schema.Literal("ended"),
      outcome: Schema.Union([Schema.Struct({ kind: Schema.Literal("stopped") }), Failed]),
    }),
  ]),
});

const Execution = Schema.Struct({
  id: Id,
  run_id: Schema.NullOr(Id),
  cell_id: Schema.NullOr(Id),
  state: Schema.Union([
    Schema.Struct({ status: Schema.Literals(["queued", "running"]) }),
    Schema.Struct({
      status: Schema.Literal("completed"),
      outcome: Schema.Union([
        Succeeded,
        Cancelled,
        Schema.Struct({ kind: Schema.Literal("skipped") }),
        Schema.Struct({
          kind: Schema.Literal("failed"),
          error: Schema.Struct({ message: Schema.String }),
        }),
      ]),
    }),
  ]),
});

export const ProblemDetails = Schema.Struct({
  type: Schema.String,
  title: Schema.String,
  status: Schema.Int.check(Schema.isBetween({ minimum: 400, maximum: 599 })),
  detail: Schema.optionalKey(Schema.String),
});

function problem<const Kind extends string, const Status extends number>(
  kind: Kind,
  status: Status,
) {
  return {
    ...ProblemDetails.fields,
    type: Schema.Literal(`urn:marimo:problem:${kind}`),
    status: Schema.Literal(status),
  };
}

export const Problem = Schema.Union([
  Schema.Struct({
    ...problem("precondition-failed", 412),
    index: Schema.Int.check(Schema.isGreaterThanOrEqualTo(0)),
    cell: Schema.NullOr(Cell),
    document: DocumentRecord,
  }),
  Schema.Struct({
    ...problem("decision-required", 409),
    decisions: Schema.Array(
      Schema.Struct({
        id: Schema.String,
        prompt: Schema.String,
        options: Schema.Array(Schema.Struct({ id: Schema.String, label: Schema.String })),
      }),
    ),
  }),
  Schema.Struct(problem("invalid-request", 400)),
  Schema.Struct(problem("unauthorized", 401)),
  Schema.Struct(problem("forbidden", 403)),
  Schema.Struct(problem("not-found", 404)),
  Schema.Struct(problem("method-not-allowed", 405)),
  Schema.Struct(problem("conflict", 409)),
  Schema.Struct(problem("no-runtime", 409)),
  Schema.Struct(problem("internal", 500)),
  Schema.Struct(problem("unsupported-operation", 501)),
]);

export class UnsupportedOperation extends Schema.TaggedError<UnsupportedOperation>()(
  "UnsupportedOperation",
  { operation: Schema.String, problem: Schema.optionalKey(Problem) },
) {}

export class HostRejection extends Schema.TaggedError<HostRejection>()("HostRejection", {
  operation: Schema.String,
  status: Schema.Number,
  message: Schema.String,
  problem: Schema.optionalKey(Problem),
}) {}

export class StreamLost extends Schema.TaggedError<StreamLost>()("StreamLost", {
  message: Schema.String,
}) {}

export class Deadline extends Schema.TaggedError<Deadline>()("Deadline", {
  message: Schema.String,
}) {}

export const AgentMessage = Schema.Struct({
  to: Schema.NullOr(Schema.String),
  message: Schema.Json,
});

function event<const Kind extends string, S extends Schema.Top>(kind: Kind, payload: S) {
  return Schema.Struct({
    kind: Schema.Literal(kind),
    data: Schema.fromJsonString(payload),
  });
}

function removal<const Kind extends string>(kind: Kind) {
  return event(`${kind}.removed`, Schema.Struct({ id: Id }));
}

const events = {
  ready: event("ready", Schema.Struct({})),
  reset: event("reset", Schema.Struct({})),
  host: event("host", Schema.Struct({ host: Schema.Struct({ operations: Operations }) })),
  project: event(
    "project",
    Schema.Struct({
      project: Schema.Struct({ id: Id, root: Schema.NullOr(Schema.String) }),
    }),
  ),
  "project.removed": removal("project"),
  notebook: event(
    "notebook",
    Schema.Struct({
      notebook: Schema.Struct({
        id: Id,
        project_id: Id,
        path: Schema.NullOr(Schema.String),
        operations: Operations,
      }),
    }),
  ),
  "notebook.removed": removal("notebook"),
  cell: event("cell", Schema.Struct({ cell: Cell })),
  "cell.removed": removal("cell"),
  document: event("document", Schema.Struct({ document: DocumentRecord })),
  runtime: event("runtime", Schema.Struct({ runtime: Runtime })),
  "runtime.removed": removal("runtime"),
  run: event("run", Schema.Struct({ run: Run })),
  "run.removed": removal("run"),
  execution: event("execution", Schema.Struct({ execution: Execution })),
  "execution.removed": removal("execution"),
  console: event(
    "console",
    Schema.Struct({
      console: Schema.Struct({
        id: Id,
        execution_id: Id,
        seq: Schema.Int.check(Schema.isGreaterThanOrEqualTo(0)),
        content: Schema.Union([
          Schema.Struct({
            kind: Schema.Literal("text"),
            stream: Schema.Literals(["stdout", "stderr"]),
            text: Schema.String,
          }),
          Schema.Struct({ kind: Schema.Literal("media") }),
        ]),
      }),
    }),
  ),
  "console.removed": removal("console"),
  custom: event(
    "custom",
    Schema.Struct({
      custom: Schema.Struct({ type: Schema.String, data: Schema.Json }),
    }),
  ),
};

export const Event = Schema.Union(Object.values(events));
export type Event = typeof Event.Type;
export type EventData<Kind extends Event["kind"]> = (typeof events)[Kind]["Type"]["data"];

export function readsEvent(kind: string): boolean {
  return Object.hasOwn(events, kind);
}
