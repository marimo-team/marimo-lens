import type { BaseIssue, BaseSchema, InferInput, InferOutput } from "valibot";

import {
  boolean,
  check,
  finite,
  literal,
  looseObject,
  maxLength,
  maxValue,
  minValue,
  nonEmpty,
  null as nullValue,
  number,
  optional,
  pipe,
  regex,
  safeInteger,
  safeParse,
  string,
  union,
} from "valibot";

import { hasTextContent } from "../bounded-text";

export const WIDGET_TRANSPORT_VERSION = 35;

export type TransportPrimitive = boolean | null | number | string | undefined;
export type TransportRecord = { readonly [key: string]: TransportValue };
export type TransportValue = TransportPrimitive | ReadonlyArray<TransportValue> | TransportRecord;

const TransportDiscriminatorSchema = union([boolean(), nullValue(), number(), string()]);

const TransportEnvelopeSchema = looseObject({
  protocol: optional(TransportDiscriminatorSchema),
  requestId: optional(string()),
  type: optional(TransportDiscriminatorSchema),
});

const TIMESTAMP_PATTERN =
  /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(?:Z|[+-](\d{2}):(\d{2}))$/;

export const UnicodeStringSchema = pipe(
  string(),
  check(isValidUnicodeText, "String must contain valid Unicode text"),
);

export const NonEmptyStringSchema = pipe(
  UnicodeStringSchema,
  check(hasTextContent, "String must not be blank"),
);

export const BoundedIdentifierSchema = pipe(NonEmptyStringSchema, maxLength(128));

export const RequestIdSchema = pipe(NonEmptyStringSchema, maxLength(256));

/** An agent connected to the notebook, by the ID its host addresses it with. */
export const AgentIdSchema = pipe(NonEmptyStringSchema, maxLength(256));

export const TimestampSchema = pipe(
  UnicodeStringSchema,
  nonEmpty(),
  maxLength(64),
  regex(TIMESTAMP_PATTERN),
  check(hasValidTimestamp, "Timestamp must identify a valid calendar date and time"),
);

export const DomFieldSchema = pipe(UnicodeStringSchema, maxLength(240));

export const DomSelectorSchema = pipe(NonEmptyStringSchema, maxLength(1024));

export const SelectionImageIdSchema = pipe(NonEmptyStringSchema, maxLength(134));

export const OutputCaptureImageIdSchema = pipe(NonEmptyStringSchema, maxLength(262));

const FiniteNumberSchema = pipe(number(), finite());

export const NormalizedNumberSchema = pipe(FiniteNumberSchema, minValue(0), maxValue(1));

export const PositiveNormalizedNumberSchema = pipe(
  FiniteNumberSchema,
  check((value) => value > 0, "Number must be positive"),
  maxValue(1),
);

export const PositiveIntegerSchema = pipe(number(), safeInteger(), minValue(1));

export const Sha256Schema = pipe(string(), regex(/^[a-f\d]{64}$/));

export const RevisionSchema = pipe(number(), safeInteger(), minValue(0));

export const AttentionDurationSchema = pipe(PositiveIntegerSchema, maxValue(300_000));

export const SummarySchema = pipe(NonEmptyStringSchema, maxLength(240));

export const SelectionLabelSchema = pipe(UnicodeStringSchema, maxLength(16), regex(/^S[1-9]\d*$/));

/** The fields every stored PNG carries, whatever identifies it. */
export const StoredImageEntries = {
  mediaType: literal("image/png"),
  width: PositiveIntegerSchema,
  height: PositiveIntegerSchema,
  sha256: Sha256Schema,
  capturedAt: TimestampSchema,
} as const;

export const AttentionLabelSchema = pipe(NonEmptyStringSchema, maxLength(40));

export const SecondsSchema = pipe(FiniteNumberSchema, minValue(0));

export type TransportEnvelope = InferOutput<typeof TransportEnvelopeSchema>;

export function parseContract<TSchema extends BaseSchema<unknown, unknown, BaseIssue<unknown>>>(
  schema: TSchema,
  input: InferInput<TSchema> | TransportEnvelope | TransportValue,
  label: string,
): InferOutput<TSchema> {
  const result = safeParse(schema, input);
  if (result.success) {
    return result.output;
  }
  const messages = result.issues.map((issue) => issue.message).join(", ");
  throw new Error(`${label} failed contract validation: ${messages}`);
}

export function parseTransportEnvelope(input: TransportValue): TransportEnvelope | null {
  const result = safeParse(TransportEnvelopeSchema, input);
  return result.success ? result.output : null;
}

function isValidUnicodeText(value: string): boolean {
  for (let index = 0; index < value.length; index += 1) {
    const unit = value.charCodeAt(index);
    if (unit >= 0xd8_00 && unit <= 0xdb_ff) {
      if (index + 1 >= value.length) {
        return false;
      }
      const next = value.charCodeAt(index + 1);
      if (next < 0xdc_00 || next > 0xdf_ff) {
        return false;
      }
      index += 1;
    } else if (unit >= 0xdc_00 && unit <= 0xdf_ff) {
      return false;
    }
  }
  return true;
}

function hasValidTimestamp(value: string): boolean {
  const match = TIMESTAMP_PATTERN.exec(value);
  if (!match) {
    return false;
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const hour = Number(match[4]);
  const minute = Number(match[5]);
  const second = Number(match[6]);
  const offsetHour = match[7] === undefined ? 0 : Number(match[7]);
  const offsetMinute = match[8] === undefined ? 0 : Number(match[8]);
  if (year === 0) {
    return false;
  }
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  return (
    day >= 1 &&
    day <= (days[month - 1] ?? 0) &&
    hour <= 23 &&
    minute <= 59 &&
    second <= 59 &&
    offsetHour <= 23 &&
    offsetMinute <= 59
  );
}
