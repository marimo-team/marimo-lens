import type { AttentionAddress, AttentionEvent, LensState } from "@marimo-lens/protocol";

import { useEffect, useMemo, useRef, useState } from "react";

import type { LensProtocol } from "@/anywidget/lens-protocol";
import type { NotebookDomAdapter } from "@/notebook/notebook-dom";
import type { TargetAttentionPresentation, TargetLocator } from "@/transient/target-attention";

import { targetBelongsToDocument, targetMadeInDocument } from "@/notebook/document-identity";
import { cellAddressTarget, TargetAttentionController } from "@/transient/target-attention";

export function useTargetAttention(
  protocol: LensProtocol,
  dom: NotebookDomAdapter,
  state: LensState,
) {
  const [presentation, setPresentation] = useState<TargetAttentionPresentation | null>(null);
  const [workingOpening, setWorkingOpening] = useState<string | null>(null);
  const pending = useRef<Array<PendingAttentionEvent>>([]);
  const [attentionEventSequence, setAttentionEventSequence] = useState(0);
  const controller = useMemo(
    () => new TargetAttentionController(dom, setPresentation, setWorkingOpening),
    [dom],
  );
  useEffect(() => () => controller.dispose(), [controller]);
  useEffect(() => {
    pending.current = [];
    const releaseAttention = protocol.onAttention((event) => {
      if (event.type === "attention.trail.stop") {
        pending.current = pending.current.filter(
          (candidate) =>
            candidate.type !== "attention.reveal" || candidate.payload.id !== event.payload.trailId,
        );
        controller.endTrail(event.payload.trailId);
      } else if (event.type === "attention.activity.stop") {
        pending.current = pending.current.filter(
          (candidate) =>
            candidate.type !== "attention.activity.start" ||
            candidate.payload.activityId !== event.payload.activityId,
        );
        controller.stopActivity(event.payload.activityId);
      } else {
        pending.current.push({ ...event, receivedAt: dom.window.Date.now() });
      }
      setAttentionEventSequence((current) => current + 1);
    });
    return () => {
      pending.current = [];
      releaseAttention();
    };
  }, [controller, dom, protocol]);
  useEffect(() => {
    // An event waits until the state reaches the revision its selections name.
    const blockedIndex = pending.current.findIndex((event) => awaitsRevision(event, state));
    const ready = blockedIndex === -1 ? pending.current : pending.current.slice(0, blockedIndex);
    pending.current = pending.current.slice(ready.length);
    for (const event of ready) {
      if (event.type === "attention.activity.start") {
        const { address, activityId } = event.payload;
        if (
          address?.kind === "selection" &&
          !state.selections.some(
            (selection) => selection.id === address.selectionId && selection.opening === activityId,
          )
        ) {
          continue;
        }
        const locator = address ? resolveTarget(address, dom) : null;
        if (!address || locator) {
          controller.startActivity(event.payload, locator, event.receivedAt);
        }
      } else {
        // A reveal keeps the target it named, even when the same update closes its request.
        const locators = event.payload.steps.map(({ address }) => resolveTarget(address, dom));
        if (locators.every((locator): locator is TargetLocator => locator !== null)) {
          controller.reveal(event.payload, locators);
        }
      }
    }
  }, [attentionEventSequence, controller, dom, state]);
  return { presentation, workingOpening };
}

type PendingAttentionEvent = Exclude<
  AttentionEvent,
  { type: "attention.activity.stop" | "attention.trail.stop" }
> & { receivedAt: number };

function resolveTarget(address: AttentionAddress, dom: NotebookDomAdapter): TargetLocator | null {
  if (address.kind === "cell") {
    return {
      kind: "cell",
      label: address.cellId,
      resolve: () => cellAddressTarget(dom, address.cellId),
    };
  }
  const { target } = address;
  if (!targetBelongsToDocument(target, dom.document)) {
    return null;
  }
  // Without a view key, another page load may show another page altogether, so
  // it presents only a target it shows and leaves the notice to that page.
  if (
    target.documentId !== undefined &&
    target.viewKey === undefined &&
    !targetMadeInDocument(target, dom.document) &&
    !dom.getTarget(target)
  ) {
    return null;
  }
  return {
    kind: "selection",
    label: address.label,
    resolve: () => dom.getTarget(target)?.element ?? null,
  };
}

function awaitsRevision(event: PendingAttentionEvent, state: LensState): boolean {
  const addresses =
    event.type === "attention.reveal"
      ? event.payload.steps.map((step) => step.address)
      : [event.payload.address];
  return addresses.some(
    (address) => address?.kind === "selection" && state.revision < address.revision,
  );
}
