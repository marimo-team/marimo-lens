import type { InferInput, InferOutput } from "valibot";

import {
  array,
  boolean,
  check,
  literal,
  maxEntries,
  maxLength,
  minLength,
  nullable,
  object,
  optional,
  picklist,
  pipe,
  record,
  strictObject,
  union,
  variant,
} from "valibot";

import type { TransportValue } from "./transport";

import {
  DomSelectionTargetSchema,
  SelectionAnchorSchema,
  SelectionTargetSchema,
  TargetInfoSchema,
} from "./selection";
import {
  AgentIdSchema,
  BoundedIdentifierSchema,
  NonEmptyStringSchema,
  PositiveIntegerSchema,
  SelectionLabelSchema,
  Sha256Schema,
  SummarySchema,
  TimestampSchema,
  UnicodeStringSchema,
  parseContract,
} from "./transport";

const NoteSchema = pipe(UnicodeStringSchema, maxLength(500));
const ReasonSchema = pipe(UnicodeStringSchema, maxLength(500));
const PersonSchema = pipe(UnicodeStringSchema, maxLength(256));

/** A person's word on whether they still want a request. */
export const StandingSchema = picklist(["confirmed", "withdrawn"]);

/**
 * Another request, by its ID, its label, and who asked for it. A chat request
 * has no label. The browser reads the rest from that request's own entry.
 */
const RequestReferenceEntries = {
  request: BoundedIdentifierSchema,
  label: optional(SelectionLabelSchema),
  author: optional(PersonSchema),
};

/**
 * What took a request's change out of the code, and when: the edits made for
 * another `request`, a change to the notebook `file`, or an `edit` in the
 * notebook that Lens cannot name further.
 */
const LossSchema = variant("kind", [
  object({ kind: literal("request"), ...RequestReferenceEntries, at: TimestampSchema }),
  object({ kind: literal("file"), at: TimestampSchema }),
  object({ kind: literal("edit"), at: TimestampSchema }),
]);

const DoubtSchema = object({ count: PositiveIntegerSchema, reason: ReasonSchema });

/**
 * What the code says about a request's changes, absent while it shows them
 * all. `lost` is `partly` when the code removed or rewrote some of them, and
 * `lostBy` names the newest loss when the record knows it. `unknown` counts
 * the changes Lens cannot judge, and `unreached` the kept ones that may not
 * reach what the request pointed at, each with the first one's reason.
 */
const CodeSchema = pipe(
  object({
    lost: optional(picklist(["partly", "all"])),
    lostBy: optional(LossSchema),
    unknown: optional(DoubtSchema),
    unreached: optional(DoubtSchema),
  }),
  check(
    (code) => code.lostBy === undefined || code.lost !== undefined,
    "Only lost code names its loss",
  ),
);

/**
 * Why Lens asks whether a request is still wanted: standings recorded apart,
 * as on two branches, an agent's reading of the person's words, or a change
 * the code lost, which `code.lostBy` explains. A request asks one question at
 * most, in that order, and `standing.set` answers it.
 */
const QuestionSchema = variant("about", [
  object({
    about: literal("disagreement"),
    said: pipe(
      array(object({ standing: nullable(StandingSchema), by: PersonSchema, at: TimestampSchema })),
      minLength(2),
      maxLength(8),
    ),
  }),
  object({
    about: literal("answer"),
    standing: StandingSchema,
    quote: pipe(NonEmptyStringSchema, maxLength(500)),
    by: PersonSchema,
    at: TimestampSchema,
  }),
  object({ about: literal("undone") }),
]);

/** Where the page shows a reply: below a cell's output, below its code, or below a DOM target. */
const ReceiptPlaceSchema = union([
  strictObject({ cellId: BoundedIdentifierSchema, at: optional(literal("code")) }),
  strictObject({ target: DomSelectionTargetSchema }),
]);

const RecordedImageSchema = object({
  sha256: Sha256Schema,
  width: PositiveIntegerSchema,
  height: PositiveIntegerSchema,
  capturedAt: TimestampSchema,
  outdated: boolean(),
});

/**
 * What every request carries. `opening` names this opening of it, which a
 * reopened request does not share. `label` is absent for a chat request.
 * `selection` is present when every cell the request pointed at is still in
 * the notebook, so it can reopen.
 */
const RequestEntries = {
  id: BoundedIdentifierSchema,
  opening: BoundedIdentifierSchema,
  channel: picklist(["selection", "chat"]),
  label: optional(SelectionLabelSchema),
  note: NoteSchema,
  openedAt: TimestampSchema,
  selection: optional(
    object({
      target: SelectionTargetSchema,
      anchor: SelectionAnchorSchema,
      description: TargetInfoSchema,
    }),
  ),
};

/** What an agent's reply adds. `undid` names the earlier requests whose changes it took out. */
const ReplyEntries = {
  resolvedAt: TimestampSchema,
  summary: optional(SummarySchema),
  undid: optional(pipe(array(object(RequestReferenceEntries)), minLength(1), maxLength(16))),
  code: optional(CodeSchema),
  standing: optional(object({ value: StandingSchema, by: PersonSchema, at: TimestampSchema })),
  question: optional(QuestionSchema),
  image: optional(RecordedImageSchema),
};

/**
 * One request without a live mark. An `open` one waits for an agent: a chat
 * request, or a selection `interrupted` when its kernel ended, which `author`
 * made and a person can reopen. A `replied` one waits for the person, at its
 * `receipt` when the page has a place for it. A `read` one waits for nothing
 * unless it holds a question.
 */
const RequestSchema = pipe(
  variant("state", [
    object({
      ...RequestEntries,
      state: literal("open"),
      interrupted: optional(literal(true)),
      author: optional(PersonSchema),
    }),
    object({
      ...RequestEntries,
      ...ReplyEntries,
      state: literal("replied"),
      receipt: optional(ReceiptPlaceSchema),
    }),
    object({
      ...RequestEntries,
      ...ReplyEntries,
      state: literal("read"),
      readAt: TimestampSchema,
    }),
  ]),
  check(
    ({ channel, label, selection }) =>
      channel === "chat" ? label === undefined && selection === undefined : label !== undefined,
    "A selection request has a label, and a chat request has neither a label nor a selection",
  ),
  check(
    (request) =>
      request.state !== "open" ||
      (request.interrupted ? request.selection !== undefined : request.channel === "chat"),
    "An open request here is a chat request or an interrupted selection that can reopen",
  ),
  check(
    (request) =>
      request.state === "open" ||
      request.question?.about !== "undone" ||
      request.code?.lost !== undefined,
    "Only a request whose code lost a change asks about it",
  ),
);

/**
 * Every request without a live mark, oldest asked first. A request is here or
 * in `_state`, never in both.
 */
export const RequestsSchema = pipe(
  array(RequestSchema),
  maxLength(1000),
  check(
    (requests) => new Set(requests.map(({ id }) => id)).size === requests.length,
    "Request ids must be unique",
  ),
);

export type LensRequest = InferOutput<typeof RequestSchema>;
/** A request an agent resolved, whether or not the person read the reply. */
export type AnsweredRequest = Extract<LensRequest, { state: "replied" | "read" }>;
export type ReceiptPlace = InferOutput<typeof ReceiptPlaceSchema>;
export type Question = InferOutput<typeof QuestionSchema>;
export type Standing = InferOutput<typeof StandingSchema>;

/** Parse the `_requests` trait: every request without a live mark. */
export function parseRequestsTrait(
  input: InferInput<typeof RequestsSchema> | TransportValue,
): Array<LensRequest> {
  return parseContract(RequestsSchema, input, "Lens requests");
}

/** Cells referenced by sheet rows, with null for an unnamed cell. */
export const CellNamesSchema = pipe(
  record(BoundedIdentifierSchema, nullable(pipe(UnicodeStringSchema, maxLength(256)))),
  maxEntries(1000),
);

export type CellNames = InferOutput<typeof CellNamesSchema>;

/** Parse the cell names shown in the requests sheet. */
export function parseCellNamesTrait(
  input: InferInput<typeof CellNamesSchema> | TransportValue,
): CellNames {
  return parseContract(CellNamesSchema, input, "Lens cell names");
}

const AgentNameSchema = pipe(UnicodeStringSchema, maxLength(256));

/** An agent connected to the notebook. Names are not unique. */
const AgentSchema = object({ id: AgentIdSchema, name: AgentNameSchema });

/**
 * Where a committed request stands: `waiting` for a recipient, `sent` to
 * `agent` at `at`, or `failed`, waiting again after the send to `agent` at
 * `at` raised `error`.
 */
const DeliverySchema = object({
  state: picklist(["waiting", "sent", "failed"]),
  agent: optional(AgentNameSchema),
  at: optional(TimestampSchema),
  error: optional(pipe(UnicodeStringSchema, maxLength(500))),
});

/**
 * The agents connected to the notebook and each committed request's delivery.
 * `messaging` is false outside a live editor notebook. `recipient` is the
 * agent Lens sends to now, and `chosen` the one the analyst picked. `pair` is
 * marimo's pair prompt for this notebook at its server's own address, which
 * the analyst gives an agent so it connects, or null before Lens finds it.
 */
export const AgentsSchema = object({
  messaging: boolean(),
  agents: pipe(array(AgentSchema), maxLength(64)),
  recipient: nullable(AgentIdSchema),
  chosen: nullable(AgentIdSchema),
  deliveries: pipe(record(BoundedIdentifierSchema, DeliverySchema), maxEntries(256)),
  pair: nullable(pipe(UnicodeStringSchema, maxLength(2000))),
});

export type Agents = InferOutput<typeof AgentsSchema>;
export type Delivery = InferOutput<typeof DeliverySchema>;

/** Lens before it knows whether the runtime can message agents. */
export const NO_AGENTS: Agents = {
  messaging: false,
  agents: [],
  recipient: null,
  chosen: null,
  deliveries: {},
  pair: null,
};

/** Parse the `_agents` trait: the connected agents and each request's delivery. */
export function parseAgentsTrait(input: InferInput<typeof AgentsSchema> | TransportValue): Agents {
  return parseContract(AgentsSchema, input, "Lens agents");
}
