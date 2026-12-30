import type { AnsweredRequest } from "@marimo-lens/protocol";

import { act } from "react";
import { afterEach, describe, expect, test, vi } from "vite-plus/test";

import type { LensActions, LensState } from "@/context/lens-context";

import { registerReceipt, showReceipt } from "@/receipts/receipt-registry";
import { repliedFixture, selectionOf } from "@/testing/fixtures";
import { LensTestProvider, lensActions, lensState } from "@/testing/lens";
import { NotebookDomTestProvider } from "@/testing/notebook-dom";
import { render } from "@/testing/render";

import { ReceiptCard } from ".";

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

describe("a receipt below its output", () => {
  test("starts as one row with its label, note, and status, and expands to the summary", () => {
    const request = repliedFixture();
    mount(request);

    expect(card().querySelector("[data-marimo-lens-chip]")?.textContent).toBe("S1");
    expect(toggle().getAttribute("aria-expanded")).toBe("false");
    expect(toggle().textContent).toBe("S1Align this labelReplied");
    expect(card().querySelector("[data-marimo-lens-request-summary]")).toBeNull();

    act(() => toggle().click());

    expect(toggle().getAttribute("aria-expanded")).toBe("true");
    expect(document.getElementById(toggle().getAttribute("aria-controls")!)).not.toBeNull();
    expect(card().querySelector("[data-marimo-lens-request-summary]")?.textContent).toBe(
      request.summary,
    );
  });

  test("marks the reply read, and says whether its request can reopen", () => {
    const request = repliedFixture();
    const readRequest = vi.fn<LensActions["readRequest"]>();
    mount(request, { actions: { readRequest } });
    act(() => toggle().click());

    act(() => button("Mark read").click());

    expect(readRequest).toHaveBeenCalledExactlyOnceWith(request);
    expect(card().querySelector("[data-marimo-lens-reopen]")).toBeNull();
  });

  test("says while collapsed that the request asks, and shows its question expanded", () => {
    mount(repliedFixture({ code: { lost: "partly" }, question: { about: "undone" } }));

    expect(toggle().getAttribute("aria-label")).toBe("S1, Align this label, Still wanted?");
    act(() => toggle().click());
    expect(card().querySelector("[data-marimo-lens-question] p")?.textContent).toBe(
      "S1's change was partly undone. Is S1 still wanted?",
    );
  });

  test("reopens its request, and holds Reopen while the request reopens", () => {
    const request = repliedFixture({ selection: selectionOf("cell-1") });
    const reopen = vi.fn<LensActions["reopen"]>();
    const { unmount } = mount(request, { actions: { reopen } });
    act(() => toggle().click());
    act(() => button("Reopen").click());
    expect(reopen).toHaveBeenCalledExactlyOnceWith(request);
    unmount();

    mount(request, { state: { busySelectionIds: new Set([request.id]) }, actions: { reopen } });
    act(() => toggle().click());
    act(() => button("Reopen").click());
    expect(button("Reopen").getAttribute("aria-disabled")).toBe("true");
    expect(reopen).toHaveBeenCalledOnce();
  });

  test("expands and takes focus when the sheet asks to show it", () => {
    const request = repliedFixture();
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
      new DOMRect(0, 0, 400, 32),
    );
    const scrollIntoView = vi.fn<HTMLElement["scrollIntoView"]>();
    HTMLElement.prototype.scrollIntoView = scrollIntoView;
    try {
      mount(request, { registered: true });

      act(() => {
        expect(showReceipt(document, request.opening)).toBe(true);
      });

      expect(toggle().getAttribute("aria-expanded")).toBe("true");
      expect(document.activeElement).toBe(toggle());
      expect(scrollIntoView).toHaveBeenCalledOnce();
    } finally {
      // SAFETY: jsdom leaves scrollIntoView out, and the test defined it above.
      Reflect.deleteProperty(HTMLElement.prototype, "scrollIntoView");
    }
  });
});

function mount(
  request: AnsweredRequest,
  {
    state,
    actions,
    registered = false,
  }: { state?: Partial<LensState>; actions?: Partial<LensActions>; registered?: boolean } = {},
) {
  let release: (() => void) | null = null;
  return render(
    <NotebookDomTestProvider>
      <LensTestProvider
        state={lensState({ requests: [request], ...state })}
        actions={lensActions(actions)}
      >
        <ReceiptCard
          request={request}
          register={
            registered
              ? (shown) => {
                  release?.();
                  release = shown ? registerReceipt(document, request.opening, shown) : null;
                }
              : undefined
          }
        />
      </LensTestProvider>
    </NotebookDomTestProvider>,
  );
}

function card(): HTMLElement {
  return document.querySelector<HTMLElement>("[data-marimo-lens-receipt]")!;
}

function toggle(): HTMLButtonElement {
  return card().querySelector<HTMLButtonElement>("[data-marimo-lens-receipt-toggle]")!;
}

function button(text: string): HTMLButtonElement {
  const found = Array.from(card().querySelectorAll<HTMLButtonElement>("button")).find(
    (candidate) => candidate.textContent?.trim() === text,
  );
  if (!found) {
    throw new Error(`No button reads "${text}"`);
  }
  return found;
}
