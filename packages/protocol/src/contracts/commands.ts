import type { InferInput, InferOutput } from "valibot";

import {
  boolean,
  check,
  literal,
  maxLength,
  nullable,
  object,
  picklist,
  pipe,
  record,
  unknown as unknownValue,
  variant,
} from "valibot";

import type { TransportEnvelope, TransportValue } from "./transport";

import { StandingSchema } from "./requests";
import { SelectionInputSchema, ViewEntries } from "./selection";
import {
  AgentIdSchema,
  BoundedIdentifierSchema,
  DomSelectorSchema,
  NonEmptyStringSchema,
  OutputCaptureImageIdSchema,
  RequestIdSchema,
  RevisionSchema,
  Sha256Schema,
  StoredImageEntries,
  UnicodeStringSchema,
  WIDGET_TRANSPORT_VERSION,
  parseContract,
} from "./transport";

export const OutputCaptureImageSchema = object({
  status: literal("available"),
  id: OutputCaptureImageIdSchema,
  ...StoredImageEntries,
});

const ImageActionSchema = picklist(["preserve", "replace", "clear"]);

const CommandBaseSchema = {
  protocol: literal("marimo-lens.command"),
  version: literal(WIDGET_TRANSPORT_VERSION),
  requestId: RequestIdSchema,
} as const;

export const PutSelectionCommandSchema = pipe(
  object({
    ...CommandBaseSchema,
    type: literal("selection.put"),
    payload: object({
      selection: SelectionInputSchema,
      imageAction: ImageActionSchema,
      expectedRevision: RevisionSchema,
      /** The analyst saved the selection's note, which sends its request to an agent. */
      commit: boolean(),
    }),
  }),
  check(({ payload }) => {
    const status = payload.selection.snapshot.status;
    if (payload.imageAction === "replace") {
      return status === "available";
    }
    if (payload.imageAction === "clear") {
      return status === "pending" || status === "failed";
    }
    return true;
  }, "Snapshot status does not match imageAction"),
);

export const ActivateSelectionCommandSchema = object({
  ...CommandBaseSchema,
  type: literal("selection.activate"),
  payload: object({
    selectionId: BoundedIdentifierSchema,
    expectedRevision: RevisionSchema,
  }),
});

export const DeleteSelectionCommandSchema = object({
  ...CommandBaseSchema,
  type: literal("selection.delete"),
  payload: object({
    selectionId: BoundedIdentifierSchema,
    expectedRevision: RevisionSchema,
  }),
});

const AcknowledgeMarkCommandSchema = object({
  ...CommandBaseSchema,
  type: literal("selection.acknowledge"),
  payload: object({
    selectionId: BoundedIdentifierSchema,
    expectedRevision: RevisionSchema,
  }),
});

/**
 * Reopen a recorded selection request by the `opening` its entry names,
 * whether an agent replied to it or its kernel stopped. The asking document
 * names its view and source, which must be the recorded target's.
 */
const ReopenSelectionCommandSchema = object({
  ...CommandBaseSchema,
  type: literal("selection.reopen"),
  payload: object({
    selectionId: BoundedIdentifierSchema,
    opening: BoundedIdentifierSchema,
    documentId: BoundedIdentifierSchema,
    documentPath: DomSelectorSchema,
    ...ViewEntries,
    expectedRevision: RevisionSchema,
  }),
});

const GetImageCommandSchema = object({
  ...CommandBaseSchema,
  type: literal("image.get"),
  payload: object({
    sha256: Sha256Schema,
  }),
});

/** Read the earlier requests related to an open selection request. */
const GetRelatedCommandSchema = object({
  ...CommandBaseSchema,
  type: literal("related.get"),
  payload: object({
    selectionId: BoundedIdentifierSchema,
  }),
});

/** The person read the reply that closed `opening`. */
const ReadRequestCommandSchema = object({
  ...CommandBaseSchema,
  type: literal("request.read"),
  payload: object({
    opening: BoundedIdentifierSchema,
  }),
});

/**
 * The person's answer to a request's question: they still want it, they no
 * longer want it, or with null, they leave it without a standing for now. An
 * answer also marks the reply to that opening read.
 */
const SetStandingCommandSchema = object({
  ...CommandBaseSchema,
  type: literal("standing.set"),
  payload: object({
    requestId: BoundedIdentifierSchema,
    opening: BoundedIdentifierSchema,
    standing: nullable(StandingSchema),
  }),
});

/** Write nothing more to disk until the kernel restarts, and keep the record in memory. */
const StopRecordCommandSchema = object({
  ...CommandBaseSchema,
  type: literal("record.stop"),
  payload: object({}),
});

const ChooseAgentCommandSchema = object({
  ...CommandBaseSchema,
  type: literal("agent.choose"),
  payload: object({
    /** The agent that receives committed requests, or null to let Lens pick. */
    agentId: nullable(AgentIdSchema),
  }),
});

/** A live browser view, which a page load or a remount replaces. */
const CaptureViewEntries = { viewId: BoundedIdentifierSchema };

/**
 * Capture a cell's output in the one view `viewId` names. Every other view
 * leaves the command alone.
 */
const OutputCaptureCommandSchema = object({
  ...CommandBaseSchema,
  type: literal("output.capture"),
  payload: object({
    ...CaptureViewEntries,
    outputCellId: BoundedIdentifierSchema,
  }),
});

export const ClientCommandSchema = variant("type", [
  PutSelectionCommandSchema,
  ActivateSelectionCommandSchema,
  DeleteSelectionCommandSchema,
  AcknowledgeMarkCommandSchema,
  ReopenSelectionCommandSchema,
  GetImageCommandSchema,
  GetRelatedCommandSchema,
  ReadRequestCommandSchema,
  SetStandingCommandSchema,
  StopRecordCommandSchema,
  ChooseAgentCommandSchema,
]);

/**
 * A ready view names the document it renders in and the stable keys its host
 * gave it, which the kernel matches against `cell_image(view=...)` and the
 * targets of selections made in it.
 */
const CaptureViewIdentitySchema = object({
  ...CaptureViewEntries,
  documentId: BoundedIdentifierSchema,
  documentPath: DomSelectorSchema,
  ...ViewEntries,
});

const CaptureEventBaseSchema = {
  protocol: literal("marimo-lens.event"),
  version: literal(WIDGET_TRANSPORT_VERSION),
} as const;

export const OutputCaptureReadinessEventSchema = variant("type", [
  object({
    ...CaptureEventBaseSchema,
    type: literal("output.capture.ready"),
    payload: CaptureViewIdentitySchema,
  }),
  object({
    ...CaptureEventBaseSchema,
    type: literal("output.capture.unready"),
    payload: object(CaptureViewEntries),
  }),
]);

/**
 * The kernel asks every view that can capture to announce itself again. A page
 * that left without a goodbye stays silent, so the kernel prefers the others.
 */
export const OutputCaptureAnnounceEventSchema = object({
  ...CaptureEventBaseSchema,
  type: literal("output.capture.announce"),
});

const CaptureReplyEntries = { ...CaptureViewEntries, outputCellId: BoundedIdentifierSchema };

export const OutputCaptureFailurePayloadSchema = object(CaptureReplyEntries);

export const OutputCaptureResponsePayloadSchema = object({
  ...CaptureReplyEntries,
  image: OutputCaptureImageSchema,
});

const ResponseBaseSchema = {
  protocol: literal("marimo-lens.response"),
  version: literal(WIDGET_TRANSPORT_VERSION),
  requestId: RequestIdSchema,
  revision: RevisionSchema,
  payload: record(UnicodeStringSchema, unknownValue()),
} as const;

const SuccessfulResponseSchema = object({
  ...ResponseBaseSchema,
  ok: literal(true),
});

const FailedResponseSchema = object({
  ...ResponseBaseSchema,
  ok: literal(false),
  error: object({
    code: pipe(NonEmptyStringSchema, maxLength(128)),
    message: pipe(NonEmptyStringSchema, maxLength(500)),
  }),
});

const LensResponseSchema = variant("ok", [SuccessfulResponseSchema, FailedResponseSchema]);

export type OutputCaptureImage = InferOutput<typeof OutputCaptureImageSchema>;
export type ImageAction = InferOutput<typeof ImageActionSchema>;
export type ClientCommand = InferOutput<typeof ClientCommandSchema>;
export type OutputCaptureReadinessEvent = InferOutput<typeof OutputCaptureReadinessEventSchema>;
export type CaptureViewIdentity = InferOutput<typeof CaptureViewIdentitySchema>;
export type OutputCaptureFailurePayload = InferOutput<typeof OutputCaptureFailurePayloadSchema>;
export type OutputCaptureCommand = InferOutput<typeof OutputCaptureCommandSchema>;
export type OutputCaptureResponsePayload = InferOutput<typeof OutputCaptureResponsePayloadSchema>;
export type LensResponse = InferOutput<typeof LensResponseSchema>;
export type CommandType = ClientCommand["type"];

export type CommandPayload<TType extends CommandType> = Extract<
  ClientCommand,
  { type: TType }
>["payload"];

export function parseLensResponse(
  input: InferInput<typeof LensResponseSchema> | TransportEnvelope | TransportValue,
): LensResponse {
  return parseContract(LensResponseSchema, input, "Lens response");
}

export function parseOutputCaptureCommand(
  input: InferInput<typeof OutputCaptureCommandSchema> | TransportEnvelope | TransportValue,
): OutputCaptureCommand {
  return parseContract(OutputCaptureCommandSchema, input, "Output capture command");
}
