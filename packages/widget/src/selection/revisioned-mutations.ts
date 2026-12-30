import type { LensState } from "@marimo-lens/protocol";
import type { Dispatch, RefObject } from "react";

import { isAbortCause } from "@marimo-lens/protocol";
import { useCallback, useLayoutEffect, useRef } from "react";

import type { UiAction } from "@/selection/state";

import { LensProtocolError } from "@/anywidget/client";
import { errorMessage, failureMessage } from "@/anywidget/error";

import { answerTo, waitForRevision } from "./conflict";

/**
 * One Lens state change. `run` sends it against the current state, or returns
 * that state's revision when there is nothing to send. The change holds once
 * the state satisfies `until`, and then `done` runs before the next change.
 */
export type Revision = {
  /** Only the kernel's reply says the change applied, since another view can satisfy `until`. */
  requiresReply?: boolean;
  run: (state: LensState) => Promise<{ revision: number }>;
  until: (state: LensState) => boolean;
  done?: () => void | Promise<void>;
};

/** A revision the person asked for, which announces its own failure. */
export type Mutation = Revision & {
  /** The selection the mutation marks busy until it settles. */
  busyId?: string;
  /** What did not happen, which starts the error the person reads. */
  failed: string;
  /** Take the reason instead of showing the error. */
  onFailure?: (message: string) => void;
};

/**
 * Apply Lens state changes one at a time, each against the latest revision.
 * A change waits for the kernel to answer, however long it is busy. When
 * another change took its revision, or its reply is lost, it holds if the
 * next state satisfies it, and otherwise goes out again against that state.
 */
export function useRevisionedMutations(
  stateRef: RefObject<LensState>,
  ownerWindow: Window & typeof globalThis,
  dispatch: Dispatch<UiAction>,
) {
  const currentSignal = useLifecycleSignal(ownerWindow);
  const tail = useRef<Promise<void> | null>(null);

  const enqueue = useCallback((change: () => Promise<void>): Promise<void> => {
    const result = (tail.current ?? Promise.resolve()).then(change, change);
    tail.current = result.then(
      () => undefined,
      () => undefined,
    );
    return result;
  }, []);

  const settle = useCallback(
    async ({ run, until, requiresReply }: Revision): Promise<void> => {
      const signal = currentSignal();
      // Each round needs a revision newer than the last one, so the rounds
      // end once the other writers do.
      for (;;) {
        signal.throwIfAborted();
        const baseRevision = stateRef.current.revision;
        let next = baseRevision + 1;
        try {
          const response = await answerTo(
            ownerWindow,
            stateRef,
            baseRevision,
            run(stateRef.current),
          );
          signal.throwIfAborted();
          if (response !== null) {
            await waitForRevision(ownerWindow, stateRef, response.revision, signal);
            // A later revision can already have changed or closed the selection again.
            if (stateRef.current.revision === response.revision && !until(stateRef.current)) {
              throw new Error("Lens state did not reflect the completed selection update");
            }
            return;
          }
        } catch (error) {
          if (!(error instanceof LensProtocolError) || error.code !== "revision_conflict") {
            throw error;
          }
          next = Math.max(next, error.revision ?? 0);
        }
        await waitForRevision(ownerWindow, stateRef, next, signal);
        if (!requiresReply && until(stateRef.current)) {
          return;
        }
      }
    },
    [currentSignal, ownerWindow, stateRef],
  );

  /** Queue `revision` and settle with it, rejecting when it fails. */
  const revise = useCallback(
    (revision: Revision): Promise<void> =>
      enqueue(async () => {
        await settle(revision);
        await revision.done?.();
      }),
    [enqueue, settle],
  );

  /** Queue `mutation` and announce its failure, unless the view closed. */
  const mutate = useCallback(
    ({ busyId, failed, onFailure, ...revision }: Mutation): void => {
      const signal = currentSignal();
      signal.throwIfAborted();
      if (busyId) {
        dispatch({ type: "mutationStarted", selectionId: busyId });
      }
      void enqueue(async () => {
        try {
          await settle(revision);
          await revision.done?.();
        } catch (error) {
          if (signal.aborted || isAbortCause(error)) {
            return;
          }
          if (onFailure) {
            onFailure(errorMessage(error, failed));
          } else {
            dispatch({ type: "announce", message: failureMessage(error, failed), tone: "error" });
          }
        } finally {
          if (!signal.aborted && busyId) {
            dispatch({ type: "mutationFinished", selectionId: busyId });
          }
        }
      });
    },
    [currentSignal, dispatch, enqueue, settle],
  );

  return { currentSignal, revise, mutate };
}

/**
 * Return the signal of the view's current mount. Mounting creates it before
 * any committed event can ask for it, and unmounting aborts it, so a late
 * caller gets an aborted signal.
 */
function useLifecycleSignal(ownerWindow: Window & typeof globalThis): () => AbortSignal {
  const controller = useRef<AbortController | null>(null);

  useLayoutEffect(() => {
    const active = new ownerWindow.AbortController();
    controller.current = active;
    return () => active.abort();
  }, [ownerWindow]);

  return useCallback(() => {
    if (controller.current === null) {
      throw new ownerWindow.DOMException("Lens is inactive", "AbortError");
    }
    return controller.current.signal;
  }, [ownerWindow]);
}
