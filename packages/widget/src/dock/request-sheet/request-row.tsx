import type { LensRequest } from "@marimo-lens/protocol";

import { create, props as styleProps } from "@stylexjs/stylex";
import { Check, Undo2 } from "lucide-react";
import { useId, useState } from "react";

import { useLens } from "@/context/lens-context";
import { useReceiptPlaced } from "@/receipts/receipt-registry";
import { ImageButton } from "@/requests/image-panel";
import { RequestDetails } from "@/requests/request-details";
import { RequestQuestion } from "@/requests/request-question";
import { asks, stateText } from "@/requests/words";
import { RequestChip } from "@/ui/components/request-chip";
import { IconAction, RowShell } from "@/ui/components/request-row";
import { formatWhen } from "@/ui/relative-time";

import { whereText } from "./where-text";

/**
 * One request without a mark on the page, in any state. A replied row leads
 * to its receipt while the page shows it. Any other answered row expands in
 * place, and a question shows without expanding.
 */
export function RequestRow({
  request,
  time,
  now,
}: {
  request: LensRequest;
  /** When the request was made, or in Earlier when the person read its reply. */
  time: string;
  now: number;
}) {
  const { state, actions } = useLens();
  const targetId = useId();
  const detailsId = useId();
  const [open, setOpen] = useState(false);
  const shown = useReceiptPlaced(request.opening);
  const answered = request.state === "open" ? undefined : request;
  const receipt = request.state === "replied" && shown ? request.receipt : undefined;
  const expanded = answered && !receipt ? open : undefined;
  const note = request.note || "No note";
  const caption =
    request.state === "open" && request.opening === state.workingOpening
      ? "Working"
      : stateText(request, state.requests);
  const busy = state.busySelectionIds.has(request.id);
  return (
    <>
      <RowShell
        chip={<RequestChip label={request.label} unread={request.state === "replied"} />}
        note={note}
        muted={!request.note}
        caption={caption ? <span data-marimo-lens-status>{caption}</span> : null}
        where={whereText(targetOf(request), state.cellNames)}
        time={time}
        now={now}
        status={interruptedText(request)}
        targetId={targetId}
        label={[
          receipt
            ? `Show the reply to ${request.label ?? "the chat request"} ${"target" in receipt ? "at its target" : "at its output"}`
            : (request.label ?? "Chat request"),
          note,
          ...(caption ? [caption] : []),
          formatWhen(time, now),
        ].join(", ")}
        expanded={expanded}
        controls={detailsId}
        onActivate={
          answered &&
          (() => (receipt ? actions.showReceipt(answered) : setOpen((current) => !current)))
        }
        image={
          answered?.image && request.label ? (
            <ImageButton label={request.label} note={request.note} image={answered.image} />
          ) : null
        }
        action={
          answered?.state === "replied" ? (
            <IconAction
              icon={<Check size={16} aria-hidden="true" />}
              label="Mark read"
              tone="act"
              describedBy={targetId}
              onClick={() => actions.readRequest(answered)}
              data-marimo-lens-mark-read
            />
          ) : request.selection ? (
            <IconAction
              icon={<Undo2 size={16} aria-hidden="true" />}
              label="Reopen"
              tone="quiet"
              describedBy={targetId}
              disabled={busy}
              busy={busy}
              onClick={() => actions.reopen(request)}
              data-marimo-lens-reopen
            />
          ) : null
        }
      />
      {answered && expanded ? (
        <div {...styleProps(styles.below)} id={detailsId} data-marimo-lens-request-details>
          <RequestDetails request={answered} />
        </div>
      ) : null}
      {asks(request) ? (
        <div {...styleProps(styles.below)}>
          <RequestQuestion request={request} />
        </div>
      ) : null}
    </>
  );
}

function targetOf(request: LensRequest) {
  const receipt = request.state === "replied" ? request.receipt : undefined;
  if (request.selection || !receipt) {
    return request.selection?.target;
  }
  return "target" in receipt
    ? receipt.target
    : { kind: "notebook" as const, cellIds: [receipt.cellId] };
}

function interruptedText(request: LensRequest): string | undefined {
  if (request.state !== "open" || !request.interrupted) {
    return undefined;
  }
  return `Asked${request.author === undefined ? "" : ` by ${request.author}`} in a kernel that stopped`;
}

const styles = create({
  // Aligned with the note, below the chip.
  below: {
    display: "grid",
    gap: 6,
    padding: "0 8px 12px 42px",
  },
});
