import type { RelatedRequests, Selection } from "@marimo-lens/protocol";

import { act } from "react";
import { afterEach, describe, expect, test, vi } from "vite-plus/test";

import type { LensActions } from "@/context/lens-context";

import { RelatedRequestsDisclosure } from "@/dock/request-sheet/related-requests";
import { marimoSurface } from "@/notebook/marimo-surface";
import { NotebookDomAdapter } from "@/notebook/notebook-dom";
import { NotebookDomProvider } from "@/notebook/notebook-dom-context";
import { deferred, selectionFixture } from "@/testing/fixtures";
import { LensTestProvider, lensActions, lensState } from "@/testing/lens";
import { render, unmountAll } from "@/testing/render";

let dom: NotebookDomAdapter | null = null;

afterEach(() => {
  unmountAll();
  dom?.dispose();
  dom = null;
  document.body.replaceChildren();
});

function relatedFixture(overrides: Partial<RelatedRequests> = {}): RelatedRequests {
  return {
    selectionId: "selection-1",
    history: "complete",
    requests: [
      {
        id: "s1",
        label: "S1",
        note: "Drop refunds from net",
        asker: "Ana",
        resolvedAt: "2026-07-14T09:00:00Z",
      },
    ],
    omitted: 0,
    ...overrides,
  };
}

function renderRelated(selection: Selection, actions: Partial<LensActions>) {
  const view = (next: Selection) => {
    dom ??= new NotebookDomAdapter(document, marimoSurface);
    return (
      <NotebookDomProvider adapter={dom}>
        <LensTestProvider
          state={lensState({ selections: [next], currentSelectionId: next.id })}
          actions={lensActions(actions)}
        >
          <RelatedRequestsDisclosure selection={next} />
        </LensTestProvider>
      </NotebookDomProvider>
    );
  };
  const { rerender } = render(view(selection));
  return (next: Selection) => rerender(view(next));
}

/** Open the disclosure as the analyst does, and let the browser's toggle event reach React. */
async function open(): Promise<void> {
  await act(async () => {
    document.querySelector("summary")!.click();
    await new Promise((resolve) => {
      setTimeout(resolve, 0);
    });
  });
}

function panel(): HTMLElement | null {
  return document.querySelector("[data-marimo-lens-related-panel]");
}

function button(text: string): HTMLButtonElement {
  const found = Array.from(document.querySelectorAll("button")).find(
    (candidate) => candidate.textContent === text,
  );
  if (!found) {
    throw new Error(`No button ${text}`);
  }
  return found;
}

describe("Related requests", () => {
  test("reads the related requests only when the analyst opens the disclosure", async () => {
    const reply = deferred<RelatedRequests>();
    const loadRelated = vi.fn<LensActions["loadRelated"]>(() => reply.promise);
    renderRelated(selectionFixture(), { loadRelated });

    expect(document.querySelector("summary")?.textContent).toBe("Related requests");
    expect(loadRelated).not.toHaveBeenCalled();
    await open();
    expect(loadRelated).toHaveBeenCalledWith("selection-1");
    expect(panel()?.getAttribute("aria-busy")).toBe("true");

    await act(async () => reply.resolve(relatedFixture()));

    const item = document.querySelector("[data-marimo-lens-related-request=s1]");
    expect(item?.textContent).toMatch(/^S1Drop refunds from netAsked by Ana, resolved /);
    expect(document.querySelector("[data-marimo-lens-related-history]")).toBeNull();
  });

  test("lists three requests until the analyst asks for all and counts the rest", async () => {
    const template = relatedFixture().requests[0];
    const requests = ["January", "February", "March", "April"].map((month, index) => ({
      ...template,
      id: `s${index}`,
      note: `Check ${month}`,
    }));
    renderRelated(selectionFixture(), {
      loadRelated: () => Promise.resolve(relatedFixture({ requests, omitted: 2 })),
    });
    await open();

    expect(panel()?.textContent).not.toContain("Check April");
    expect(panel()?.textContent).toContain("2 older related requests not listed.");
    act(() => button("Show all 4").click());
    expect(panel()?.textContent).toContain("Check April");
  });

  test("says when the history behind the list is partial or missing", async () => {
    const loadRelated = vi
      .fn<LensActions["loadRelated"]>()
      .mockResolvedValueOnce(relatedFixture({ history: "partial" }))
      .mockResolvedValueOnce(relatedFixture({ history: "unreadable", requests: [] }));
    const rerender = renderRelated(selectionFixture(), { loadRelated });
    await open();

    expect(document.querySelector("[data-marimo-lens-related-history]")?.textContent).toBe(
      "Lens read only the newest part of the record, so older requests may be missing.",
    );
    await act(async () => rerender(selectionFixture({ part: "2012" })));

    expect(panel()?.textContent).toBe(
      "Lens could not read the record, so earlier requests may be missing.",
    );
  });

  test("never shows related requests read before the selection moved to another part", async () => {
    const first = deferred<RelatedRequests>();
    const second = deferred<RelatedRequests>();
    const loadRelated = vi
      .fn<LensActions["loadRelated"]>()
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(second.promise);
    const rerender = renderRelated(selectionFixture(), { loadRelated });
    await open();

    rerender(selectionFixture({ anchor: { kind: "point", x: 0.75, y: 0.5 } }));
    await act(async () => first.resolve(relatedFixture()));

    expect(loadRelated).toHaveBeenCalledTimes(2);
    expect(panel()?.getAttribute("data-marimo-lens-related-panel")).toBe("loading");
    await act(async () => second.resolve(relatedFixture({ requests: [] })));
    expect(panel()?.textContent).toBe("No related earlier requests.");
  });

  test("says why Lens could not read them and reads again on Try again", async () => {
    const loadRelated = vi
      .fn<LensActions["loadRelated"]>()
      .mockRejectedValueOnce(new Error("The notebook runtime is unavailable."))
      .mockResolvedValueOnce(relatedFixture());
    renderRelated(selectionFixture(), { loadRelated });
    await open();

    expect(document.querySelector("[role=alert]")?.textContent).toBe(
      "The notebook runtime is unavailable.Try again",
    );
    await act(async () => button("Try again").click());

    expect(loadRelated).toHaveBeenCalledTimes(2);
    expect(document.querySelector("[data-marimo-lens-related-request=s1]")).not.toBeNull();
  });
});
