import type { RelatedRequest, RelatedRequests, Selection } from "@marimo-lens/protocol";

import { props as styleProps } from "@stylexjs/stylex";
import { useEffect, useEffectEvent, useState } from "react";

import { errorMessage } from "@/anywidget/error";
import { useLens } from "@/context/lens-context";
import { useNow } from "@/hooks/use-now";
import { ui } from "@/styles/primitives";
import { RequestChip } from "@/ui/components/request-chip";
import { formatMoment } from "@/ui/relative-time";

import { relatedStyles } from "./related-styles";

type RelatedLoad =
  | { status: "loading" }
  | { status: "ready"; related: RelatedRequests }
  | { status: "failed"; message: string };

const SHOWN = 3;

/**
 * Read the related requests of an open selection once per opening of the
 * disclosure. Lens relates earlier requests by the part a selection points
 * at, so the key names the selection, its target, its anchor, and its part
 * identities. A response read before any of them changed never shows, and a
 * closed selection's row unmounts with its read.
 */
function useRelated(selection: Selection): [RelatedLoad, () => void] {
  const { actions } = useLens();
  const [attempt, setAttempt] = useState(0);
  const key = JSON.stringify([
    selection.id,
    selection.target,
    selection.anchor,
    selection.output ?? null,
    selection.part ?? null,
    attempt,
  ]);
  const [loaded, setLoaded] = useState<{ key: string; load: RelatedLoad } | null>(null);
  const read = useEffectEvent(() => actions.loadRelated(selection.id));
  useEffect(() => {
    let active = true;
    read().then(
      (related) => {
        if (active) {
          setLoaded({ key, load: { status: "ready", related } });
        }
      },
      (error: unknown) => {
        if (active) {
          setLoaded({
            key,
            load: {
              status: "failed",
              message: errorMessage(error, "Lens could not read the related requests."),
            },
          });
        }
      },
    );
    return () => {
      active = false;
      setLoaded(null);
    };
  }, [key]);
  const load = loaded?.key === key ? loaded.load : { status: "loading" as const };
  return [load, () => setAttempt((count) => count + 1)];
}

/**
 * The earlier requests on the same part of an open selection's output, or on
 * the same output when Lens cannot tell its parts apart, under the
 * selection's row. Lens reads them from the kernel each time the analyst
 * opens the disclosure.
 */
export function RelatedRequestsDisclosure({ selection }: { selection: Selection }) {
  const [open, setOpen] = useState(false);
  return (
    <details
      {...styleProps(relatedStyles.disclosure)}
      open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}
      data-marimo-lens-related={selection.id}
    >
      <summary {...styleProps(ui.interactive, relatedStyles.summary)}>Related requests</summary>
      {open ? <RelatedPanel selection={selection} /> : null}
    </details>
  );
}

function RelatedPanel({ selection }: { selection: Selection }) {
  const [load, retry] = useRelated(selection);
  return (
    <div
      {...styleProps(relatedStyles.panel)}
      aria-busy={load.status === "loading"}
      data-marimo-lens-related-panel={load.status}
    >
      {load.status === "loading" ? (
        <output {...styleProps(relatedStyles.muted, relatedStyles.block)}>
          Looking for related requests…
        </output>
      ) : load.status === "failed" ? (
        <div {...styleProps(relatedStyles.failure)} role="alert">
          <p {...styleProps(relatedStyles.text)}>{load.message}</p>
          <button
            {...styleProps(ui.interactive, relatedStyles.linkButton)}
            type="button"
            onClick={retry}
          >
            Try again
          </button>
        </div>
      ) : (
        <RelatedList related={load.related} />
      )}
    </div>
  );
}

function RelatedList({ related }: { related: RelatedRequests }) {
  const [showAll, setShowAll] = useState(false);
  const { requests, omitted } = related;
  const visible = showAll ? requests : requests.slice(0, SHOWN);
  const caveat = historyCaveat(related);
  return (
    <>
      {requests.length > 0 ? (
        <ul {...styleProps(relatedStyles.list)}>
          {visible.map((request) => (
            <RelatedItem key={request.id} request={request} />
          ))}
        </ul>
      ) : related.history === "complete" || related.history === "partial" ? (
        <p {...styleProps(relatedStyles.muted)}>No related earlier requests.</p>
      ) : null}
      {requests.length > SHOWN ? (
        <button
          type="button"
          {...styleProps(ui.interactive, relatedStyles.linkButton)}
          aria-expanded={showAll}
          onClick={() => setShowAll(!showAll)}
        >
          {showAll ? "Show fewer" : `Show all ${requests.length}`}
        </button>
      ) : null}
      {omitted > 0 ? (
        <p {...styleProps(relatedStyles.muted)}>
          {omitted} older related {omitted === 1 ? "request" : "requests"} not listed.
        </p>
      ) : null}
      {caveat !== null ? (
        <p {...styleProps(relatedStyles.muted)} data-marimo-lens-related-history>
          {caveat}
        </p>
      ) : null}
    </>
  );
}

function RelatedItem({ request }: { request: RelatedRequest }) {
  const now = useNow();
  const asked = request.asker === null ? "Asker unknown" : `Asked by ${request.asker}`;
  return (
    <li {...styleProps(relatedStyles.item)} data-marimo-lens-related-request={request.id}>
      <RequestChip label={request.label ?? undefined} />
      <div {...styleProps(relatedStyles.body)}>
        <p {...styleProps(relatedStyles.text)}>{request.note || "No note"}</p>
        <p {...styleProps(relatedStyles.muted)}>
          {asked}, resolved {formatMoment(request.resolvedAt, now)}
        </p>
      </div>
    </li>
  );
}

/** What the analyst should know about the record behind the list, or null when Lens read all of it. */
function historyCaveat(related: RelatedRequests): string | null {
  switch (related.history) {
    case "complete":
      return null;
    case "partial":
      return "Lens read only the newest part of the record, so older requests may be missing.";
    case "unreadable":
      return "Lens could not read the record, so earlier requests may be missing.";
  }
}
