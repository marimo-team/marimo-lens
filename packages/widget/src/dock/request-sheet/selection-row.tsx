import type { Delivery, Selection } from "@marimo-lens/protocol";

import { isAgentMark } from "@marimo-lens/protocol";
import { Check, Trash2 } from "lucide-react";
import { useId } from "react";

import { useLens } from "@/context/lens-context";
import { deliveryLabel, deliveryText } from "@/dock/agents";
import { useNotebookDom } from "@/notebook/notebook-dom-context";
import { ImageButton } from "@/requests/image-panel";
import { useSelectionHighlight } from "@/selection/selection-highlight";
import { targetElement } from "@/selection/target-table";
import { whereabouts } from "@/selection/whereabouts";
import { AgentLabel } from "@/ui/components/agent-icon";
import { RequestChip } from "@/ui/components/request-chip";
import { IconAction, RowShell } from "@/ui/components/request-row";

import { RelatedRequestsDisclosure } from "./related-requests";
import { whereText } from "./where-text";

function DeliveryCaption({ state, agent }: Partial<Delivery>) {
  if (state === "failed") {
    return "Delivery failed";
  }
  return state === "sent" ? (
    <span>Sent to {agent ? <AgentLabel name={agent} /> : "the agent"}</span>
  ) : null;
}

function sentence(words: string): string {
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** A selection drawn on the page: a person's open request, or an agent's mark. */
export function SelectionRow({ selection, now }: { selection: Selection; now: number }) {
  const { state, actions } = useLens();
  const targetId = useId();
  const agent = isAgentMark(selection);
  const current = selection.id === (agent ? state.shownMarkId : state.currentSelectionId);
  const busy = state.busySelectionIds.has(selection.id);
  const { highlighted, handlers } = useSelectionHighlight(selection.id);
  const dom = useNotebookDom();
  // A row whose target this page does not show says where it is instead.
  const elsewhere =
    targetElement(state.targets, selection.id) === null ? whereabouts(selection.target, dom) : null;
  const note = selection.note || "No note added";
  // An agent at work on the request has it, whatever its delivery said.
  const working = selection.opening === state.workingOpening;
  const delivery = agent || working ? undefined : state.agents.deliveries[selection.id];
  const { snapshot } = selection;
  const image =
    snapshot.status === "available" || snapshot.status === "outdated"
      ? {
          sha256: snapshot.sha256,
          width: snapshot.width,
          height: snapshot.height,
          outdated: snapshot.status === "outdated",
        }
      : null;
  const row = (
    <RowShell
      chip={<RequestChip label={selection.label} unread={agent} current={current} />}
      note={note}
      where={whereText(selection.target, state.cellNames)}
      time={selection.createdAt}
      now={now}
      muted={!selection.note}
      current={current}
      highlighted={highlighted}
      caption={
        <>
          {agent ? (
            <AgentLabel name={selection.author.name} />
          ) : working ? (
            <span data-marimo-lens-working>Working</span>
          ) : (
            <DeliveryCaption {...delivery} />
          )}
          {elsewhere === null ? null : (
            <span data-marimo-lens-row-elsewhere>{sentence(elsewhere)}</span>
          )}
        </>
      }
      onActivate={(event) =>
        actions.activateSelection(selection, event.detail === 0 ? "instant" : "smooth")
      }
      disabled={busy}
      targetId={targetId}
      status={delivery ? deliveryText(delivery, now) : undefined}
      label={`${agent ? `Show mark ${selection.label} by ${selection.author.name}` : `${current ? "Current" : "Show"} selection ${selection.label}`}, ${note}${elsewhere === null ? "" : `, ${elsewhere}`}${working ? ", working" : delivery ? `, ${deliveryLabel(delivery)}` : ""}`}
      data-marimo-lens-selection-focus={selection.id}
      image={
        image ? <ImageButton label={selection.label} note={selection.note} image={image} /> : null
      }
      action={
        agent ? (
          <IconAction
            icon={<Check size={16} aria-hidden="true" />}
            label="Mark read"
            tone="act"
            describedBy={targetId}
            disabled={busy}
            onClick={() => actions.acknowledgeMark(selection)}
          />
        ) : (
          <IconAction
            icon={<Trash2 size={16} aria-hidden="true" />}
            label={`Remove ${selection.label}`}
            tone="danger"
            disabled={busy}
            onClick={() => actions.deleteSelection(selection)}
            data-marimo-lens-remove
          />
        )
      }
    />
  );

  return (
    <div {...handlers}>
      {row}
      {!agent && current && <RelatedRequestsDisclosure selection={selection} />}
    </div>
  );
}
