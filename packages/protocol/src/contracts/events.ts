import type { InferInput, InferOutput } from "valibot";

import { array, literal, maxLength, minLength, object, optional, pipe, variant } from "valibot";

import type { TransportEnvelope, TransportValue } from "./transport";

import { SelectionTargetSchema } from "./selection";
import {
  AttentionDurationSchema,
  AttentionLabelSchema,
  BoundedIdentifierSchema,
  NonEmptyStringSchema,
  RevisionSchema,
  SelectionLabelSchema,
  WIDGET_TRANSPORT_VERSION,
  parseContract,
} from "./transport";

const EventBaseSchema = {
  protocol: literal("marimo-lens.event"),
  version: literal(WIDGET_TRANSPORT_VERSION),
} as const;

const AttentionTrailStopEventSchema = object({
  ...EventBaseSchema,
  type: literal("attention.trail.stop"),
  payload: object({ trailId: BoundedIdentifierSchema }),
});

const CellAttentionAddressSchema = object({
  kind: literal("cell"),
  cellId: BoundedIdentifierSchema,
});

/**
 * An open selection, with the label and target it had when the kernel sent
 * attention. The browser finds the output through `target`, so a reveal sent
 * just before `resolve()` still finds it after the selection closed.
 */
const SelectionAttentionAddressSchema = object({
  kind: literal("selection"),
  selectionId: BoundedIdentifierSchema,
  revision: RevisionSchema,
  label: SelectionLabelSchema,
  target: SelectionTargetSchema,
});

const AttentionAddressSchema = variant("kind", [
  CellAttentionAddressSchema,
  SelectionAttentionAddressSchema,
]);

const TrailStepSchema = object({
  address: AttentionAddressSchema,
  label: optional(AttentionLabelSchema),
  message: optional(pipe(NonEmptyStringSchema, maxLength(1000))),
});

const TrailSchema = object({
  id: BoundedIdentifierSchema,
  steps: pipe(array(TrailStepSchema), minLength(1), maxLength(16)),
  durationMs: optional(AttentionDurationSchema),
});

export const AttentionRevealEventSchema = object({
  ...EventBaseSchema,
  type: literal("attention.reveal"),
  payload: TrailSchema,
});

export const AttentionActivityStartEventSchema = object({
  ...EventBaseSchema,
  type: literal("attention.activity.start"),
  payload: object({
    activityId: BoundedIdentifierSchema,
    address: optional(AttentionAddressSchema),
    durationMs: optional(AttentionDurationSchema),
    label: optional(AttentionLabelSchema),
    message: optional(pipe(NonEmptyStringSchema, maxLength(240))),
  }),
});

export const AttentionActivityStopEventSchema = object({
  ...EventBaseSchema,
  type: literal("attention.activity.stop"),
  payload: object({ activityId: BoundedIdentifierSchema }),
});

const AttentionEventSchema = variant("type", [
  AttentionActivityStartEventSchema,
  AttentionActivityStopEventSchema,
  AttentionRevealEventSchema,
  AttentionTrailStopEventSchema,
]);

export type CellAttentionAddress = InferOutput<typeof CellAttentionAddressSchema>;
export type SelectionAttentionAddress = InferOutput<typeof SelectionAttentionAddressSchema>;
export type AttentionAddress = InferOutput<typeof AttentionAddressSchema>;
export type AttentionRevealEvent = InferOutput<typeof AttentionRevealEventSchema>;
export type Trail = InferOutput<typeof TrailSchema>;
export type TrailStep = InferOutput<typeof TrailStepSchema>;
export type AttentionActivityStartEvent = InferOutput<typeof AttentionActivityStartEventSchema>;
export type AttentionActivityStopEvent = InferOutput<typeof AttentionActivityStopEventSchema>;
export type AttentionEvent = InferOutput<typeof AttentionEventSchema>;

export function parseAttentionEvent(
  input: InferInput<typeof AttentionEventSchema> | TransportEnvelope | TransportValue,
): AttentionEvent {
  return parseContract(AttentionEventSchema, input, "Lens attention event");
}
