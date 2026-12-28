import type { InferInput, InferOutput } from "valibot";

import { literal, maxLength, nullable, object, pipe, variant } from "valibot";

import type { TransportValue } from "./transport";

import { NonEmptyStringSchema, Sha256Schema, parseContract } from "./transport";

/** A notebook record gets a path when the person saves the notebook. */
const RecordKeepingSchema = variant("keeps", [
  object({
    keeps: literal("notebook"),
    path: nullable(pipe(NonEmptyStringSchema, maxLength(4096))),
  }),
  object({ keeps: literal("session") }),
]);

export type RecordKeeping = InferOutput<typeof RecordKeepingSchema>;

/** Parse the `_record` trait: where the record is. */
export function parseRecordTrait(
  input: InferInput<typeof RecordKeepingSchema> | TransportValue,
): RecordKeeping {
  return parseContract(RecordKeepingSchema, input, "Lens record");
}

/** The reply to `image.get`, whose buffer holds the PNG. */
export const ImageResponsePayloadSchema = object({ sha256: Sha256Schema });
