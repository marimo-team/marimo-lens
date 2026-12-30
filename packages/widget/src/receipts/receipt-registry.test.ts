import { afterEach, expect, test, vi } from "vite-plus/test";

import { registerReceipt, showReceipt } from "./receipt-registry";

const releases: Array<() => void> = [];

afterEach(() => {
  for (const release of releases.splice(0)) {
    release();
  }
  document.body.replaceChildren();
});

test("leaves a receipt whose card the page does not show closed and unscrolled", () => {
  const card = document.createElement("article");
  card.getBoundingClientRect = () => new DOMRect(0, 0, 320, 48);
  const open = vi.fn<() => void>();
  releases.push(registerReceipt(document, "o1", { element: card, open }));

  expect(showReceipt(document, "o1")).toBe(false);
  expect(showReceipt(document, "o2")).toBe(false);
  expect(open).not.toHaveBeenCalled();
});

test("opens and scrolls to a receipt the page shows", () => {
  const card = document.createElement("article");
  card.getBoundingClientRect = () => new DOMRect(0, 0, 320, 48);
  card.scrollIntoView = vi.fn<HTMLElement["scrollIntoView"]>();
  document.body.append(card);
  const open = vi.fn<() => void>();
  releases.push(registerReceipt(document, "o1", { element: card, open }));

  expect(showReceipt(document, "o1")).toBe(true);
  expect(open).toHaveBeenCalledOnce();
  expect(card.scrollIntoView).toHaveBeenCalledWith({ block: "center" });
});
