import type { KeyboardEvent } from "react";

import type { NotebookDomAdapter } from "@/notebook/notebook-dom";

export function focusSelectionOrDock(dom: NotebookDomAdapter, selectionId: string): void {
  const target = selectionFocusTarget(dom.uiRoot, selectionId) ?? dockFocusTarget(dom.uiRoot);
  if (!target) {
    return;
  }
  dom.window.requestAnimationFrame(() => {
    if (target.isConnected) {
      target.focus();
    }
  });
}

function selectionFocusTarget(
  ownerDocument: Document | ShadowRoot,
  selectionId: string,
): HTMLElement | null {
  return (
    [
      ...ownerDocument.querySelectorAll<HTMLElement>(
        "[data-marimo-lens-selection-focus], [data-marimo-lens-selection-id]",
      ),
    ].find(
      (element) =>
        element.dataset.marimoLensSelectionFocus === selectionId ||
        element.dataset.marimoLensSelectionId === selectionId,
    ) ?? null
  );
}

export function focusDock(dom: NotebookDomAdapter): void {
  focusSelector(dom, "[data-ml-select], [data-ml-dock-tab]");
}

export function focusListTrigger(dom: NotebookDomAdapter): void {
  focusSelector(dom, "[data-ml-list]");
}

/** Focus the first control of the row or receipt that holds `element`, before `element` leaves. */
export function focusHolder(element: HTMLElement): void {
  element
    .closest("[data-marimo-lens-request-row], [data-marimo-lens-receipt]")
    ?.querySelector<HTMLElement>("button")
    ?.focus({ preventScroll: true });
}

/**
 * When focus is inside a sheet row that is leaving, move it to the row after
 * it, the row before it, or the selected tab once the list is empty.
 */
export function focusBesideLeaving(dom: NotebookDomAdapter): void {
  const row = dom.activeElement?.closest<HTMLElement>(
    "[data-marimo-lens-request-row][aria-hidden]",
  );
  const sheet = row?.closest<HTMLElement>("[data-marimo-lens-requests]");
  if (!row || !sheet) {
    return;
  }
  const rows = [...sheet.querySelectorAll<HTMLElement>("[data-marimo-lens-request-row]")];
  const index = rows.indexOf(row);
  const beside = [...rows.slice(index + 1), ...rows.slice(0, index).toReversed()].find(
    (other) => !other.hasAttribute("aria-hidden") && other.querySelector("button:not(:disabled)"),
  );
  const target = beside?.querySelector<HTMLElement>("button:not(:disabled)");
  (target ?? sheet.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]'))?.focus();
}

/** Move focus between the rows of one requests list with the up and down arrows. */
export function moveRowFocus(event: KeyboardEvent<HTMLButtonElement>): void {
  if (event.key !== "ArrowDown" && event.key !== "ArrowUp") {
    return;
  }
  const sheet =
    event.currentTarget.closest<HTMLElement>('[role="tabpanel"]') ??
    event.currentTarget.closest<HTMLElement>("[data-marimo-lens-requests]");
  if (!sheet) {
    return;
  }
  const rows = Array.from(
    sheet.querySelectorAll<HTMLButtonElement>("[data-marimo-lens-row-target]:not(:disabled)"),
  );
  const current = rows.indexOf(event.currentTarget);
  if (current < 0) {
    return;
  }
  const next = Math.max(0, Math.min(rows.length - 1, current + (event.key === "ArrowUp" ? -1 : 1)));

  event.preventDefault();
  const row = rows[next];
  if (!row || row === event.currentTarget) {
    return;
  }
  row.focus({ preventScroll: true });
  row.scrollIntoView({ block: "nearest" });
}

function focusSelector(dom: NotebookDomAdapter, selector: string): void {
  const target = dom.uiRoot.querySelector<HTMLElement>(selector);
  if (!target) {
    return;
  }
  dom.window.requestAnimationFrame(() => {
    if (target.isConnected) {
      target.focus();
    }
  });
}

function dockFocusTarget(ownerDocument: Document | ShadowRoot): HTMLElement | null {
  const dock = ownerDocument.querySelector<HTMLElement>("[data-marimo-lens-dock]");
  if (!dock) {
    return null;
  }
  return (
    dock.querySelector<HTMLElement>("[data-ml-dock-tab]") ??
    [...dock.querySelectorAll<HTMLButtonElement>("button")].find((button) => !button.disabled) ??
    null
  );
}
