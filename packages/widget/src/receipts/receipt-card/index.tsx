import type { AnsweredRequest, LensRequest } from "@marimo-lens/protocol";

import { props as styleProps } from "@stylexjs/stylex";
import { Check, ChevronRight, Undo2 } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { flushSync } from "react-dom";

import { useLens } from "@/context/lens-context";
import { RequestDetails } from "@/requests/request-details";
import { RequestQuestion } from "@/requests/request-question";
import { asks, requestName, stateText, undidText } from "@/requests/words";
import { buttonStyles } from "@/styles/primitives";
import { LiveRegion } from "@/ui/components/lens-status";
import { RequestChip } from "@/ui/components/request-chip";

import type { ShownReceipt } from "../receipt-registry";

import { receiptStyles } from "../styles";

/**
 * A reply the person has not read, below what its request pointed at.
 * Collapsed, it shows the request's label, note, and state. Expanded, it
 * shows what the request's row in the sheet shows, with Mark read and Reopen.
 * `register` hands the registry the card and a way to expand and focus it,
 * so the row can lead to it.
 */
export function ReceiptCard({
  request,
  register,
}: {
  request: AnsweredRequest;
  register?: (shown: ShownReceipt | null) => void;
}) {
  const { state, actions } = useLens();
  const [expanded, setExpanded] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  const toggleId = useId();
  const detailsId = useId();
  const note = request.note || "No note";
  const status = asks(request) ? "Still wanted?" : stateText(request, state.requests);
  const reopening = state.busySelectionIds.has(request.id);
  return (
    <article
      ref={(element) => {
        register?.(
          element
            ? {
                element,
                open: () => {
                  flushSync(() => setExpanded(true));
                  toggle.current?.focus({ preventScroll: true });
                },
              }
            : null,
        );
      }}
      {...styleProps(receiptStyles.card)}
      data-marimo-lens-receipt={request.opening}
      data-marimo-lens-receipt-expanded={expanded || undefined}
      data-marimo-lens-ui
      aria-label={`Reply to ${requestName(request)}`}
    >
      <button
        ref={toggle}
        {...styleProps(receiptStyles.toggle)}
        id={toggleId}
        type="button"
        aria-expanded={expanded}
        aria-controls={detailsId}
        aria-label={`${request.label ?? "Chat request"}, ${note}, ${status}`}
        onClick={() => setExpanded((open) => !open)}
        data-marimo-lens-receipt-toggle
      >
        <RequestChip label={request.label} unread />
        <span {...styleProps(receiptStyles.note, expanded && receiptStyles.noteExpanded)}>
          {note}
        </span>
        <span
          {...styleProps(receiptStyles.status, status !== "Replied" && receiptStyles.statusAsks)}
          data-marimo-lens-receipt-state
        >
          {status}
        </span>
        <ChevronRight
          {...styleProps(receiptStyles.chevron, expanded && receiptStyles.chevronExpanded)}
          size={16}
          aria-hidden="true"
        />
      </button>
      {expanded ? (
        <div {...styleProps(receiptStyles.details)} id={detailsId}>
          <RequestDetails request={request} />
          {asks(request) ? <RequestQuestion request={request} /> : null}
          <div {...styleProps(receiptStyles.actions)}>
            <button
              {...styleProps(...buttonStyles, receiptStyles.outline)}
              type="button"
              aria-describedby={toggleId}
              onClick={() => actions.readRequest(request)}
              data-marimo-lens-mark-read
            >
              <Check size={14} aria-hidden="true" />
              Mark read
            </button>
            {request.selection ? (
              <button
                {...styleProps(...buttonStyles, receiptStyles.subtle)}
                type="button"
                aria-describedby={toggleId}
                aria-disabled={reopening || undefined}
                aria-busy={reopening || undefined}
                onClick={() => {
                  if (!reopening) {
                    actions.reopen(request);
                  }
                }}
                data-marimo-lens-reopen
              >
                <Undo2 size={14} aria-hidden="true" />
                Reopen
              </button>
            ) : null}
          </div>
        </div>
      ) : null}
    </article>
  );
}

/** Tell a screen reader about each reply that arrives while the view is open. */
export function ReplyAnnouncement() {
  const { requests } = useLens().state;
  const seen = useRef<ReadonlySet<string> | null>(null);
  const [message, setMessage] = useState("");
  useEffect(() => {
    const previous = seen.current;
    const replied = requests.filter(({ state }) => state === "replied");
    seen.current = new Set([...(previous ?? []), ...replied.map(({ opening }) => opening)]);
    // The replies a view finds when it opens arrived before it.
    const arrived =
      previous === null ? [] : replied.filter(({ opening }) => !previous.has(opening));
    if (arrived.length > 0) {
      setMessage(arrived.map((request) => announcement(request, requests)).join(" "));
    }
  }, [requests]);
  return <LiveRegion data-marimo-lens-receipt-status>{message}</LiveRegion>;
}

function announcement(request: LensRequest, requests: ReadonlyArray<LensRequest>): string {
  const said = request.state === "open" ? [] : [request.summary, undidText(request, requests)];
  return [`Reply to ${request.label ?? "a chat request"}.`, ...said].filter(Boolean).join(" ");
}
