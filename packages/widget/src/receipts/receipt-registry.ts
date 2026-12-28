import { useCallback, useSyncExternalStore } from "react";

import { useNotebookDom } from "@/notebook/notebook-dom-context";
import { isVisible } from "@/notebook/target-surface";

const HIGHLIGHT_MS = 2000;
const SELECTION_EMPHASIS = "#0880ea";

/** A receipt shown in the notebook: its card, and `open`, which expands it and focuses it. */
export type ShownReceipt = { element: HTMLElement; open: () => void };

/**
 * The receipt cards of one document by the opening each answers, and the
 * openings whose card its page shows, which the requests sheet reads to decide
 * whether a row leads to its card.
 */
type Registry = {
  cards: Map<string, ShownReceipt>;
  placed: ReadonlySet<string>;
  listeners: Set<() => void>;
};

const registries = new WeakMap<Document, Registry>();

function registry(ownerDocument: Document): Registry {
  let found = registries.get(ownerDocument);
  if (!found) {
    found = { cards: new Map(), placed: new Set(), listeners: new Set() };
    registries.set(ownerDocument, found);
  }
  return found;
}

/** Record where a receipt shows in the notebook, until the returned release runs. */
export function registerReceipt(ownerDocument: Document, key: string, receipt: ShownReceipt) {
  const { cards } = registry(ownerDocument);
  cards.set(key, receipt);
  refreshPlacedReceipts(ownerDocument);
  return () => {
    if (cards.get(key) === receipt) {
      cards.delete(key);
      refreshPlacedReceipts(ownerDocument);
    }
  };
}

/**
 * Read again which registered receipts the page shows, after a placement pass
 * moved their hosts in or out of the page, and tell the sheet when that set
 * changed.
 */
export function refreshPlacedReceipts(ownerDocument: Document): void {
  const found = registries.get(ownerDocument);
  if (!found) {
    return;
  }
  const placed = new Set(
    [...found.cards].flatMap(([key, receipt]) => (onPage(receipt) ? [key] : [])),
  );
  if (placed.size === found.placed.size && [...placed].every((key) => found.placed.has(key))) {
    return;
  }
  found.placed = placed;
  for (const listener of found.listeners) {
    listener();
  }
}

/** Whether this document's page shows the receipt keyed `key`, so its sheet row can lead there. */
export function useReceiptPlaced(key: string): boolean {
  const { document: ownerDocument } = useNotebookDom();
  const subscribe = useCallback(
    (listener: () => void) => {
      const { listeners } = registry(ownerDocument);
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    [ownerDocument],
  );
  return useSyncExternalStore(subscribe, () => registry(ownerDocument).placed.has(key));
}

function onPage(receipt: ShownReceipt): boolean {
  return receipt.element.isConnected && isVisible(receipt.element);
}

/**
 * Expand a receipt, scroll the page to it, focus it, and outline it briefly.
 * Returns false when the page does not show it, as when its cell is hidden,
 * app view leaves out a cell without output, or this view does not show its
 * DOM target.
 */
export function showReceipt(ownerDocument: Document, key: string): boolean {
  const receipt = registries.get(ownerDocument)?.cards.get(key);
  if (!receipt || !onPage(receipt)) {
    return false;
  }
  const { element } = receipt;
  receipt.open();
  element.scrollIntoView({ block: "center" });
  // The outline holds, then fades, so the receipt keeps its place and size.
  element.animate?.(
    [
      { outlineColor: SELECTION_EMPHASIS },
      { outlineColor: SELECTION_EMPHASIS, offset: 0.6 },
      { outlineColor: "transparent" },
    ],
    { duration: HIGHLIGHT_MS, easing: "ease-in" },
  );
  return true;
}
