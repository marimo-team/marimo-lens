import { isHTMLElement } from "./target-surface";

export function fullscreenElement(document: Document): HTMLElement | null {
  const element = document.fullscreenElement ?? null;
  return isHTMLElement(element) ? element : null;
}

/** The attribute every receipt host carries, whether it shows at a cell or a DOM target. */
export const RECEIPT_HOST_ATTRIBUTE = "data-marimo-lens-receipt-host";

/**
 * Place a receipt `host` after `root`, behind the receipt hosts already
 * there. A host already in that run stays, so receipts sharing a place keep
 * their order and a placement pass that finds them placed moves nothing.
 */
export function insertAfter(root: HTMLElement, host: HTMLElement): void {
  let previous = root;
  for (let sibling = root.nextElementSibling; sibling; sibling = sibling.nextElementSibling) {
    if (sibling === host) {
      return;
    }
    if (!isHTMLElement(sibling) || !sibling.hasAttribute(RECEIPT_HOST_ATTRIBUTE)) {
      break;
    }
    previous = sibling;
  }
  previous.after(host);
}
