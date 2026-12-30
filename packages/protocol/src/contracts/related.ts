import type { InferOutput } from "valibot";

import {
  array,
  maxLength,
  minValue,
  nullable,
  number,
  object,
  picklist,
  pipe,
  safeInteger,
} from "valibot";

import {
  BoundedIdentifierSchema,
  SelectionLabelSchema,
  TimestampSchema,
  UnicodeStringSchema,
} from "./transport";

/**
 * An earlier resolved request on the same part of a selection's output, or on
 * its producing cell when either names no part. `asker` names who asked, or
 * is null when no one said.
 */
const RelatedRequestSchema = object({
  id: BoundedIdentifierSchema,
  label: nullable(SelectionLabelSchema),
  note: pipe(UnicodeStringSchema, maxLength(500)),
  asker: nullable(pipe(UnicodeStringSchema, maxLength(256))),
  resolvedAt: TimestampSchema,
});

/**
 * The related requests of one open selection, newest first. `history` says
 * how much of the record Lens read: all of it, only its newest part, or none
 * because it could not read it. `omitted` counts the related requests past
 * the sixteen listed.
 */
export const RelatedRequestsSchema = object({
  selectionId: BoundedIdentifierSchema,
  history: picklist(["complete", "partial", "unreadable"]),
  requests: pipe(array(RelatedRequestSchema), maxLength(16)),
  omitted: pipe(number(), safeInteger(), minValue(0)),
});

export const RelatedResponsePayloadSchema = object({ related: RelatedRequestsSchema });

export type RelatedRequests = InferOutput<typeof RelatedRequestsSchema>;
export type RelatedRequest = RelatedRequests["requests"][number];
