import type { Selection } from "@marimo-lens/protocol";

import { act, Profiler } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vite-plus/test";

import { NowList } from "@/dock/request-sheet/request-list";
import { documentIdentity } from "@/notebook/document-identity";
import { NotebookDomAdapter } from "@/notebook/notebook-dom";
import { SelectionOverlay } from "@/selection/components/selection-overlay";
import { useTargetTable } from "@/selection/target-table";
import { codeCellFixture, outputFixture, selectionFixture } from "@/testing/fixtures";
import { LensTestProvider, lensState } from "@/testing/lens";
import { NotebookDomTestProvider } from "@/testing/notebook-dom";
import { render } from "@/testing/render";

beforeEach(() => vi.useFakeTimers());

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("target table", () => {
  test("subscribes while selections exist and releases the subscription when cleared", () => {
    const release = vi.fn<() => void>();
    const subscribe = vi
      .spyOn(NotebookDomAdapter.prototype, "subscribeContent")
      .mockReturnValue(release);
    const { rerender } = render(availabilityProbe([]));
    expect(subscribe).not.toHaveBeenCalled();
    rerender(availabilityProbe([selectionFixture()]));
    expect(subscribe).toHaveBeenCalledOnce();
    rerender(availabilityProbe([]));
    expect(release).toHaveBeenCalledOnce();
  });

  test("updates all selections on one output while preserving other targets", async () => {
    const commit = vi.fn<React.ProfilerOnRenderCallback>();
    const first = selectionFixture();
    const second = selectionFixture({ id: "second", label: "S2" });
    const other = selectionFixture({
      id: "other",
      label: "S3",
      target: { ...first.target, cellIds: ["other-cell"] },
    });
    const output = setupOutput(first.target.cellIds[0]);
    setupOutput("other-cell");
    const { container } = render(
      <NotebookDomTestProvider>
        <Profiler id="availability" onRender={commit}>
          <AvailabilityProbe selections={[first, second, other]} />
        </Profiler>
      </NotebookDomTestProvider>,
    );
    expect(container.textContent).toBe("3");
    const commits = commit.mock.calls.length;
    await mutateDocument(() => {
      output.textContent = "Streaming output";
    });
    expect(commit).toHaveBeenCalledTimes(commits);
    await mutateDocument(() => output.remove());
    expect(container.textContent).toBe("1");
    await mutateDocument(() => document.body.append(output));
    expect(container.textContent).toBe("3");
  });

  test("detaches when its exact output disappears and reattaches only to the same cell id", async () => {
    const selection = selectionFixture();
    const output = setupOutput(selection.target.cellIds[0]);
    render(
      <NotebookDomTestProvider>
        <AvailabilitySurface selection={selection} />
      </NotebookDomTestProvider>,
    );
    expect(marker(selection)).not.toBeNull();
    expect(rowLabel()).not.toContain("not on this page now");

    await mutateDocument(() => output.remove());
    expect(marker(selection)).toBeNull();
    expect(rowLabel()).toContain("not on this page now");

    await mutateDocument(() => setupOutput("another-cell"));
    expect(marker(selection)).toBeNull();
    expect(rowLabel()).toContain("not on this page now");

    await mutateDocument(() => setupOutput(selection.target.cellIds[0]));
    expect(marker(selection)?.textContent).toBe(selection.label);
    expect(rowLabel()).not.toContain("not on this page now");
  });

  test("says so when the output of a marked row no longer shows the row's text", async () => {
    const selection = selectionFixture({
      anchor: {
        kind: "point",
        x: 0.5,
        y: 0.75,
        frame: {
          path: "table > tbody > tr:nth-of-type(2)",
          bounds: { x: 0, y: 0.5, width: 1, height: 0.5 },
          text: "Kent 12",
        },
      },
    });
    const output = setupOutput(selection.target.cellIds[0]);
    const page = (rows: Array<string>) => {
      output.innerHTML = `<table><tbody>${rows
        .map(
          (row) =>
            `<tr>${row
              .split(" ")
              .map((value) => `<td>${value}</td>`)
              .join("")}</tr>`,
        )
        .join("")}</tbody></table>`;
    };
    page(["Inverness 71", "Kent 12"]);
    render(
      <NotebookDomTestProvider>
        <AvailabilitySurface selection={selection} />
      </NotebookDomTestProvider>,
    );
    expect(marker(selection)).not.toBeNull();

    await mutateDocument(() => page(["Inverness 71", "Lothian 40"]));
    expect(marker(selection)).toBeNull();
    expect(rowLabel()).toContain("on text this page does not show now");

    await mutateDocument(() => page(["Kent 12", "Inverness 71"]));
    expect(marker(selection)?.textContent).toBe(selection.label);
    expect(rowLabel()).not.toContain("on text this page does not show now");

    await mutateDocument(() => output.remove());
    expect(rowLabel()).toContain("not on this page now");
  });

  test("reattaches when ResizeObserver reports visible output dimensions", async () => {
    const resizeObservers: Array<TestResizeObserver> = [];
    class TestResizeObserver implements ResizeObserver {
      readonly callback: ResizeObserverCallback;

      constructor(callback: ResizeObserverCallback) {
        this.callback = callback;
        resizeObservers.push(this);
      }

      observe(_target: Element, _options?: ResizeObserverOptions) {}
      unobserve(_target: Element) {}
      disconnect() {}
    }
    vi.stubGlobal("ResizeObserver", TestResizeObserver);

    const selection = selectionFixture();
    let width = 0;
    const output = setupOutput(selection.target.cellIds[0]);
    output.getBoundingClientRect = () => new DOMRect(20, 20, width, 240);
    const { container } = render(
      <NotebookDomTestProvider>
        <AvailabilityProbe selections={[selection]} />
      </NotebookDomTestProvider>,
    );
    expect(container.textContent).toBe("0");

    await act(async () => {
      width = 400;
      if (resizeObservers.length === 0) {
        throw new Error("Resize observer fixture must be connected");
      }
      for (const observer of resizeObservers) {
        observer.callback([], observer);
      }
      await Promise.resolve();
      vi.advanceTimersToNextFrame();
    });
    expect(container.textContent).toBe("1");
  });

  test("updates configured target availability after producer metadata changes", async () => {
    const target = document.createElement("section");
    target.id = "summary";
    target.dataset.marimoLensCellId = "cell-1";
    target.getBoundingClientRect = () => new DOMRect(20, 20, 400, 240);
    document.body.append(target);
    const selection = selectionFixture({
      target: {
        kind: "dom",
        sources: [{ cellId: "cell-1", selector: null }],
        cellIds: ["cell-1"],
        documentId: documentIdentity(document),
        documentPath: "/",
        domSelector: "#summary",
      },
    });
    const { container } = render(
      <NotebookDomTestProvider selector="#summary">
        <AvailabilityProbe selections={[selection]} />
      </NotebookDomTestProvider>,
    );
    expect(container.textContent).toBe("1");

    await mutateDocument(() => {
      target.dataset.marimoLensCellId = "cell-2";
    });
    expect(container.textContent).toBe("0");
  });
});

test("a text mark follows its text when its output changes", async () => {
  const first = setupOutput("cell-1");
  setupOutput("cell-2").innerHTML = "<p>West</p>";
  first.innerHTML = "<p>West</p><p>East</p>";
  for (const element of document.querySelectorAll<HTMLElement>("p")) {
    element.getBoundingClientRect = () => new DOMRect(20, 20, 100, 20);
  }
  const mark = selectionFixture({
    id: "mark",
    target: { kind: "notebook", cellIds: ["cell-1"], text: "West" },
  });
  const Probe = () => {
    const { elements } = useTargetTable([mark]);
    return <span>{[...first.querySelectorAll<HTMLElement>("p")].indexOf(elements[0]!)}</span>;
  };
  const { container } = render(
    <NotebookDomTestProvider>
      <Probe />
    </NotebookDomTestProvider>,
  );
  const [west, east] = first.querySelectorAll("p");
  expect(container.textContent).toBe("0");

  await mutateDocument(() => {
    west.textContent = "Central";
    east.textContent = "West";
  });
  expect(container.textContent).toBe("1");
});

test("scrolling with a code selection leaves text target resolution to content changes", async () => {
  const output = setupOutput("cell-1");
  const text = document.createElement("p");
  text.textContent = "West";
  text.getBoundingClientRect = () => new DOMRect(20, 20, 100, 20);
  output.append(text, "Other");
  codeCellFixture("rates", "rates = 1");
  const mark = selectionFixture({
    target: { kind: "notebook", cellIds: ["cell-1"], text: "West" },
  });
  const code = selectionFixture({
    id: "code",
    target: {
      kind: "code",
      cellIds: ["rates"],
      documentId: documentIdentity(document),
      documentPath: "/",
    },
  });
  const { container } = render(availabilityProbe([mark, code]));
  expect(container.textContent).toBe("2");
  await mutateDocument(() => {});
  const lookup = vi.spyOn(document, "getElementById");

  await mutateDocument(() => window.dispatchEvent(new Event("scroll")));
  expect(lookup).toHaveBeenCalledWith("cell-rates");
  expect(lookup).not.toHaveBeenCalledWith("output-cell-1");

  await mutateDocument(() => {
    text.textContent = "East";
  });
  expect(container.textContent).toBe("1");
  lookup.mockRestore();
});

function AvailabilityProbe({ selections }: { selections: Array<Selection> }) {
  const { elements } = useTargetTable(selections);
  return <span>{elements.filter((element) => element !== null).length}</span>;
}

function AvailabilitySurface({ selection }: { selection: Selection }) {
  const selections = [selection];
  const targets = useTargetTable(selections);
  return (
    <>
      <LensTestProvider
        state={lensState({ selections, currentSelectionId: selection.id, targets })}
      >
        <section data-marimo-lens-requests>
          <NowList />
        </section>
      </LensTestProvider>
      <SelectionOverlay
        targets={targets}
        currentSelectionId={selection.id}
        shownMarkId={null}
        workflow={{ mode: "idle" }}
        busySelectionIds={new Set()}
        drawings={[]}
        onActivate={() => {}}
        onEditNote={() => {}}
        onReposition={() => {}}
        registerAdjustment={() => {}}
        releaseAdjustment={() => {}}
      />
    </>
  );
}

function setupOutput(outputCellId: string): HTMLElement {
  return outputFixture(outputCellId, new DOMRect(20, 20, 400, 240));
}

async function mutateDocument(mutation: () => void): Promise<void> {
  await act(async () => {
    mutation();
    await Promise.resolve();
    vi.advanceTimersToNextFrame();
  });
}

function marker(selection: Selection): HTMLButtonElement | null {
  return document.querySelector(`[data-marimo-lens-selection-id="${selection.id}"]`);
}

/** The accessible name of the sheet's only row, which says when its target is unavailable. */
function rowLabel(): string {
  const label = document.querySelector("[data-marimo-lens-row-target]")?.getAttribute("aria-label");
  if (label === null || label === undefined) {
    throw new Error("The sheet lists no row");
  }
  return label;
}

function availabilityProbe(selections: Array<Selection>) {
  return (
    <NotebookDomTestProvider>
      <AvailabilityProbe selections={selections} />
    </NotebookDomTestProvider>
  );
}
