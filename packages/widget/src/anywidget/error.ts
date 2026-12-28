import { parseErrorCause } from "@marimo-lens/protocol";

export class LensProtocolError extends Error {
  readonly code: string;
  readonly revision?: number;

  constructor(code: string, message: string, revision?: number) {
    super(message);
    this.name = "LensProtocolError";
    this.code = code;
    this.revision = revision;
  }
}

/** What did not happen, and the reason the failure carries, if any. */
export function failureMessage(cause: unknown, failed: string): string {
  const reason = parseErrorCause(cause)?.message;
  return reason ? `${failed}. ${reason}` : `${failed}.`;
}

/** The message a failure carries, or `fallback` when it has none. */
export function errorMessage(cause: unknown, fallback: string): string {
  return parseErrorCause(cause)?.message || fallback;
}
