import type { InferOutput } from "valibot";

import { object, optional, safeParse, string } from "valibot";

const ErrorCauseSchema = object({
  name: optional(string()),
  message: optional(string()),
});

export type ErrorCause = InferOutput<typeof ErrorCauseSchema>;

export function parseErrorCause(cause: unknown): ErrorCause | null {
  const result = safeParse(ErrorCauseSchema, cause);
  return result.success ? result.output : null;
}

export function isAbortCause(cause: unknown): boolean {
  return parseErrorCause(cause)?.name === "AbortError";
}
