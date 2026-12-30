import type { AnsweredRequest, LensRequest, LensResponse, Standing } from "@marimo-lens/protocol";
import type { Dispatch } from "react";

import { useCallback, useMemo, useState } from "react";

import type { LensProtocol } from "@/anywidget/lens-protocol";
import type { UiAction } from "@/selection/state";

import { failureMessage } from "@/anywidget/error";

/** What the person did to a request, at `at`. `standing` is absent when they only read its reply. */
type Said = { at: string; standing?: Standing | null };

const ANSWERED = {
  confirmed: "is still wanted",
  withdrawn: "is no longer wanted",
  later: "stays without an answer",
} as const;

/**
 * Read replies and answer questions through the kernel. The request shows as
 * read, or answered, at once. When the kernel refuses, it shows as it was and
 * the dock says why.
 */
export function useRequestActions({
  protocol,
  dispatch,
  requests: held,
}: {
  protocol: LensProtocol;
  dispatch: Dispatch<UiAction>;
  requests: ReadonlyArray<LensRequest>;
}) {
  const [said, setSaid] = useState<ReadonlyMap<string, Said>>(() => new Map());

  const send = useCallback(
    (
      { opening }: AnsweredRequest,
      says: Said,
      command: Promise<LensResponse>,
      { done, refused }: { done: string; refused: string },
    ) => {
      setSaid((current) => new Map(current).set(opening, says));
      // The kernel publishes the request before it responds.
      const settle = (announce: UiAction) => {
        setSaid((current) => {
          const next = new Map(current);
          next.delete(opening);
          return next;
        });
        dispatch(announce);
      };
      command.then(
        () => settle({ type: "announce", message: done }),
        (error: unknown) =>
          settle({ type: "announce", message: failureMessage(error, refused), tone: "error" }),
      );
    },
    [dispatch],
  );

  const readRequest = useCallback(
    (request: AnsweredRequest) =>
      send(request, { at: new Date().toISOString() }, protocol.readRequest(request.opening), {
        done: "Reply marked read.",
        refused: "The reply could not be marked read",
      }),
    [protocol, send],
  );

  const answer = useCallback(
    (request: AnsweredRequest, standing: Standing | null) => {
      const name = request.label ?? "The chat request";
      send(
        request,
        { at: new Date().toISOString(), standing },
        protocol.setStanding({ requestId: request.id, opening: request.opening, standing }),
        {
          done: `${name} ${ANSWERED[standing ?? "later"]}.`,
          refused: `The answer for ${name} could not be saved`,
        },
      );
    },
    [protocol, send],
  );

  const requests = useMemo(
    () =>
      said.size === 0
        ? held
        : held.map((request) => {
            const says = said.get(request.opening);
            return says && request.state !== "open" ? settled(request, says) : request;
          }),
    [held, said],
  );

  return {
    requests,
    /** Whether the kernel has yet to answer one of these actions. */
    pending: said.size > 0,
    readRequest,
    answer,
  };
}

/** `request` once the kernel applied what the person did. The kernel says who they are. */
function settled(request: AnsweredRequest, { at, standing }: Said): LensRequest {
  const read = {
    ...request,
    state: "read" as const,
    readAt: request.state === "read" ? request.readAt : at,
  };
  if (standing !== undefined) {
    delete read.question;
    delete read.standing;
  }
  return read;
}
