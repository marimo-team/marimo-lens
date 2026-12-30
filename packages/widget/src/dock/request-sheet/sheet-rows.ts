import type { AnsweredRequest, LensRequest, Selection } from "@marimo-lens/protocol";

import { isAgentMark, isRequest } from "@marimo-lens/protocol";

import type { LensState } from "@/context/lens-context";

import { asks } from "@/requests/words";
import { targetElement } from "@/selection/target-table";

type ReadRequest = Extract<LensRequest, { state: "read" }>;

/**
 * One row of the Now tab: a selection drawn on the page, or a request without
 * one. `time` is when it was made. A request keeps its `id`, and so its row,
 * from its selection to its reply.
 */
export type SheetRow =
  | { kind: "selection"; id: string; time: string; selection: Selection }
  | { kind: "request"; id: string; time: string; request: LensRequest };

export type SheetRows = { now: Array<SheetRow>; earlier: Array<ReadRequest> };

/**
 * Now holds what is open, what an agent replied to, and every request with a
 * question, the ones that wait for the person first and then the newest.
 * Earlier holds the requests the person read, the newest read first. A mark
 * the browser never placed, as on text its output does not show, is the
 * agent's to fix, and `lens.marks` tells the agent why.
 */
export function sheetRows({
  selections,
  targets,
  requests,
}: Pick<LensState, "selections" | "targets" | "requests">): SheetRows {
  const now: Array<SheetRow> = selections
    .filter((selection) => isRequest(selection) || markShows(selection, targets))
    .map((selection) => ({
      kind: "selection",
      id: selection.id,
      time: selection.createdAt,
      selection,
    }));
  const earlier: Array<ReadRequest> = [];
  for (const request of requests) {
    if (request.state === "read" && !asks(request)) {
      earlier.push(request);
    } else {
      now.push({ kind: "request", id: request.id, time: request.openedAt, request });
    }
  }
  return {
    now: now.toSorted(
      (first, second) =>
        Number(waitsForPerson(second)) - Number(waitsForPerson(first)) ||
        Date.parse(second.time) - Date.parse(first.time) ||
        first.id.localeCompare(second.id),
    ),
    earlier: earlier.toSorted(
      (first, second) => Date.parse(second.readAt) - Date.parse(first.readAt),
    ),
  };
}

/** Whether a row holds a reply to read or a question to answer, which the dock's dot signals. */
export function waitsForPerson(
  row: SheetRow,
): row is Extract<SheetRow, { kind: "request" }> & { request: AnsweredRequest } {
  return row.kind === "request" && (row.request.state === "replied" || asks(row.request));
}

/** Whether the kernel holds the request open, including work in progress. */
export function isOpenRequest(row: SheetRow): boolean {
  return row.kind === "selection"
    ? isRequest(row.selection)
    : row.request.state === "open" && !row.request.interrupted;
}

/**
 * Count what the sheet lists for an accessible name, such as "1 to answer,
 * 2 replied, 1 open, 3 earlier", or return null when it lists nothing.
 */
export function requestsLabel({ now, earlier }: SheetRows): string | null {
  const waiting = now.filter(waitsForPerson);
  const asking = waiting.filter(({ request }) => asks(request)).length;
  const marks = now.filter((row) => row.kind === "selection" && isAgentMark(row.selection)).length;
  const open = now.filter(isOpenRequest).length;
  const counts: Array<[number, string]> = [
    [asking, "to answer"],
    [waiting.length - asking, "replied"],
    [now.length - waiting.length - marks - open, "interrupted"],
    [marks, marks === 1 ? "agent mark" : "agent marks"],
    [open, "open"],
    [earlier.length, "earlier"],
  ];
  const parts = counts.flatMap(([count, what]) => (count > 0 ? [`${count} ${what}`] : []));
  return parts.length === 0 ? null : parts.join(", ");
}

function markShows(selection: Selection, targets: LensState["targets"]): boolean {
  if (selection.acknowledgedAt !== undefined) {
    return false;
  }
  const { status } = selection.snapshot;
  return (
    targetElement(targets, selection.id) !== null || status === "available" || status === "outdated"
  );
}
