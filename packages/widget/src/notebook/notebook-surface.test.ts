import { readdirSync, readFileSync } from "node:fs";
import { join, sep } from "node:path";
import { afterEach, describe, expect, test, vi } from "vite-plus/test";

import { codeCellFixture } from "@/testing/fixtures";

import { marimoSurface } from "./marimo-surface";
import { NotebookDomAdapter } from "./notebook-dom";
import { pageSurface } from "./page-surface";

afterEach(() => {
  document.body.replaceChildren();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe.each([
  {
    name: "marimo",
    surface: marimoSurface,
    markup:
      '<main id="App"><span></span><article id="cell-sales" data-cell-id="sales" data-cell-name="*Revenue"><section id="output-sales"><p>January</p></section></article></main>',
    pane: { left: 40, top: 20, right: 640, bottom: 420 },
    cellName: "Revenue",
    cellWithoutOutput: true,
  },
  {
    name: "page",
    surface: pageSurface,
    markup:
      '<main><span></span><article><section data-marimo-lens-output-cell-id="sales" data-marimo-lens-label="Revenue"><p>January</p></section><aside data-marimo-lens-cell-id="source" data-marimo-lens-selector="table"></aside></article></main>',
    pane: { left: 0, top: 0, right: 1000, bottom: 750 },
    cellName: null,
    cellWithoutOutput: false,
  },
])("$name notebook surface", ({ surface, markup, pane, cellName, cellWithoutOutput }) => {
  function mount() {
    document.body.innerHTML = markup;
    const main = document.querySelector("main")!;
    const host = main.querySelector("span")!;
    const output = main.querySelector("section")!;
    main.getBoundingClientRect = () => new DOMRect(40, 20, 600, 400);
    output.getBoundingClientRect = () => new DOMRect(90, 60, 400, 200);
    const dom = new NotebookDomAdapter(document, surface);
    const release = dom.registerHost(host);
    return { dom, main, output, release };
  }

  test("finds the output and its name through the cell ID", () => {
    const { dom, output, release } = mount();
    expect(dom.getOutputCell("sales")?.element).toBe(output);
    expect(dom.listTargets().some(({ element }) => element === output)).toBe(true);
    expect(dom.cellName("sales")).toBe(cellName);
    release();
  });

  test("places receipts beside the output in the page flow", () => {
    const { dom, output, release } = mount();
    const receipt = document.createElement("div");
    dom.placeReceipts([{ host: receipt, cellId: "sales", underCode: false }]);
    expect(output.nextElementSibling).toBe(receipt);
    expect(output.contains(receipt)).toBe(false);
    release();
  });

  test("receipt placement settles after inserting its host", async () => {
    vi.useFakeTimers();
    const { dom, output, release } = mount();
    const receipt = dom.createReceiptHost("sales");
    const place = vi.fn<() => void>(() =>
      dom.placeReceipts([{ host: receipt, cellId: "sales", underCode: false }]),
    );
    const stop = dom.subscribeReceiptPlacement(place);
    try {
      place();
      for (let frame = 0; frame < 3; frame += 1) {
        await Promise.resolve();
        vi.advanceTimersToNextFrame();
      }
      expect(output.nextElementSibling).toBe(receipt);
      place.mockClear();
      for (let frame = 0; frame < 3; frame += 1) {
        await Promise.resolve();
        vi.advanceTimersToNextFrame();
      }
      expect(place).not.toHaveBeenCalled();
    } finally {
      stop();
      release();
      dom.dispose();
    }
  });

  test("selects visible declared outputs and places receipts at the structural root", () => {
    const { dom, output, release } = mount();
    output.innerHTML = `
      <section data-marimo-lens-output-cell-id="forecast" style="display:none">Old forecast</section>
      <section data-marimo-lens-output-cell-id="forecast">Current forecast</section>`;
    const [hidden, visible] = output.querySelectorAll("section");
    visible.getBoundingClientRect = () => new DOMRect(100, 70, 200, 100);

    const target = dom.listTargets().find(({ element }) => element === visible)?.target;
    expect(target).toMatchObject({ kind: "notebook", cellIds: ["forecast"] });
    expect(dom.targetFromElement(visible)?.target).toEqual(target);
    expect(dom.getOutputCell("forecast")?.element).toBe(visible);
    expect(dom.getTarget({ kind: "notebook", cellIds: ["forecast"] })?.element).toBe(visible);

    const receipt = dom.createReceiptHost("forecast");
    dom.placeReceipts([{ host: receipt, cellId: "forecast", underCode: false }]);
    expect(hidden.nextElementSibling).toBe(receipt);
    release();
  });

  test("resolves declared roots in a same-origin interaction document", () => {
    const { dom, output, release } = mount();
    const frame = document.createElement("iframe");
    output.append(frame);
    const child = frame.contentDocument!;
    child.body.innerHTML = '<section data-marimo-lens-output-cell-id="forecast">Forecast</section>';
    const root = child.querySelector("section")!;
    root.getBoundingClientRect = () => new DOMRect(0, 0, 200, 100);
    const resolved = vi.fn<(element: HTMLElement | undefined) => void>();
    const stop = dom.observeInteractionSurfaces(
      { includeTargetFrames: true, lockSelectionGestures: false },
      ({ document: interactionDocument, frame: interactionFrame }) => {
        if (interactionFrame === frame) {
          const nested = new NotebookDomAdapter(interactionDocument, surface);
          resolved(nested.getOutputCell("forecast")?.element);
          return () => nested.dispose();
        }
        return () => {};
      },
    );
    try {
      expect(resolved).toHaveBeenCalledExactlyOnceWith(root);
      expect(dom.getOutputCell("forecast")).toBeNull();
    } finally {
      stop();
      release();
      dom.dispose();
    }
  });

  test("mounts the dock within the pane bounds", () => {
    vi.spyOn(window, "innerWidth", "get").mockReturnValue(1000);
    vi.spyOn(window, "innerHeight", "get").mockReturnValue(750);
    const { dom, main, release } = mount();
    const portal = document.createElement("div");
    const releaseUi = dom.registerUiRoot(portal.attachShadow({ mode: "open" }));
    expect(dom.viewportBounds()).toMatchObject(pane);
    expect(portal.parentElement).toBe(cellWithoutOutput ? main : document.body);
    releaseUi();
    release();
    dom.dispose();
  });

  test("reports output mutations as content and surrounding controls as layout", async () => {
    vi.useFakeTimers();
    const { dom, main, output, release } = mount();
    const changed = vi.fn<() => void>();
    const layout = vi.fn<() => void>();
    dom.subscribeContent(changed);
    dom.subscribeLayout(layout);
    main.querySelector("span")!.textContent = "Next";
    await Promise.resolve();
    vi.advanceTimersToNextFrame();
    expect(layout).toHaveBeenCalledOnce();
    expect(changed).not.toHaveBeenCalled();
    output.querySelector("p")!.textContent = "February";
    await Promise.resolve();
    vi.advanceTimersToNextFrame();
    expect(changed).toHaveBeenCalledOnce();
    release();
    dom.dispose();
  });

  test("handles a cell with source and no output root", () => {
    const { dom, release } = mount();
    const { cell, editor } = codeCellFixture("source", "sales = 15");
    const receipt = document.createElement("div");
    dom.placeReceipts([{ host: receipt, cellId: "source", underCode: true }]);
    expect(dom.getOutputCell("source")).toBeNull();
    expect(dom.getCell("source")).toBe(cellWithoutOutput ? cell : null);
    expect(receipt.isConnected).toBe(cellWithoutOutput);
    expect(receipt.previousElementSibling?.contains(editor) ?? false).toBe(cellWithoutOutput);
    release();
  });
});

test("keeps marimo host selectors within its notebook surface", () => {
  const root = join(import.meta.dirname, "..");
  const selector =
    /#App\b|["'`]App["'`]|(?:output|cell)-\$\{|\[id\^=["'](?:output|cell)-|chrome-controls-|data-outline-list|marimo-island|marimo-cell-output|[.]cm-(?:editor|content)|data-cell-(?:id|name)/;
  const offenders = readdirSync(root, { recursive: true, encoding: "utf8" }).filter(
    (file) =>
      /\.tsx?$/.test(file) &&
      !/\.test\.tsx?$/.test(file) &&
      !file.startsWith(`testing${sep}`) &&
      !file.endsWith("marimo-surface.ts") &&
      selector.test(readFileSync(join(root, file), "utf8")),
  );
  expect(offenders).toEqual([]);
});
