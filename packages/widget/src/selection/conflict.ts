import type { LensState } from "@marimo-lens/protocol";
import type { RefObject } from "react";

export class RevisionSyncTimeoutError extends Error {
  constructor(requiredRevision: number) {
    super(`Lens state did not reach revision ${requiredRevision}. Refresh and try again.`);
    this.name = "RevisionSyncTimeoutError";
  }
}

/** How long the state may take to follow a reply, or a reply to follow the state. */
const SYNC_MS = 5000;

/**
 * Wait for the kernel's answer to a change sent against `baseRevision`,
 * however long the kernel is busy. Once the state moves past that revision,
 * the change either applied or never will. If its reply is still missing 5
 * seconds later, the connection dropped it or the kernel is about to refuse
 * it, and the answer is null.
 */
export async function answerTo<Reply>(
  ownerWindow: Window & typeof globalThis,
  stateRef: RefObject<LensState>,
  baseRevision: number,
  reply: Promise<Reply>,
): Promise<Reply | null> {
  let timer = 0;
  let movedAt: number | null = null;
  const passed = new Promise<null>((resolve) => {
    timer = ownerWindow.setInterval(() => {
      if (stateRef.current.revision <= baseRevision) {
        return;
      }
      movedAt ??= ownerWindow.Date.now();
      if (ownerWindow.Date.now() - movedAt >= SYNC_MS) {
        resolve(null);
      }
    }, 500);
  });
  try {
    return await Promise.race([reply, passed]);
  } finally {
    ownerWindow.clearInterval(timer);
    // A refusal that arrives after the wait ended has no one left to tell.
    reply.catch(() => {});
  }
}

export function waitForRevision(
  ownerWindow: Window & typeof globalThis,
  stateRef: RefObject<LensState>,
  requiredRevision: number,
  signal: AbortSignal,
): Promise<void> {
  if (signal.aborted) {
    return Promise.reject(
      signal.reason ?? new ownerWindow.DOMException("Lens closed", "AbortError"),
    );
  }
  if (stateRef.current.revision >= requiredRevision) {
    return Promise.resolve();
  }
  return new Promise((resolve, reject) => {
    const started = ownerWindow.Date.now();
    let timeout = 0;
    const finish = (cause?: unknown) => {
      ownerWindow.clearTimeout(timeout);
      signal.removeEventListener("abort", abort);
      if (cause) {
        reject(cause);
      } else {
        resolve();
      }
    };
    const abort = () =>
      finish(signal.reason ?? new ownerWindow.DOMException("Lens closed", "AbortError"));
    const poll = () => {
      if (stateRef.current.revision >= requiredRevision) {
        finish();
      } else if (ownerWindow.Date.now() - started > SYNC_MS) {
        finish(new RevisionSyncTimeoutError(requiredRevision));
      } else {
        timeout = ownerWindow.setTimeout(poll, 25);
      }
    };
    if (signal.aborted) {
      abort();
      return;
    }
    signal.addEventListener("abort", abort, { once: true });
    poll();
  });
}
