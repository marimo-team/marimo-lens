import { afterEach, describe, expect, test } from "vite-plus/test";

import { marimoSurface } from "@/notebook/marimo-surface";
import { NotebookDomAdapter } from "@/notebook/notebook-dom";
import { outputRoots } from "@/notebook/output-roots";
import { pageSurface } from "@/notebook/page-surface";
import { outputFixture } from "@/testing/fixtures";

const dom = new NotebookDomAdapter(document, marimoSurface);
const hostReleases: Array<() => void> = [];

function registerHost(host: Element) {
  const release = dom.registerHost(host);
  hostReleases.push(release);
  return release;
}

afterEach(() => {
  for (const release of hostReleases.splice(0)) {
    release();
  }
  document.body.replaceChildren();
  Reflect.deleteProperty(document, "elementsFromPoint");
});

/** The output cell a pointer target resolves to, as the selection target names it. */
function outputOf(target: ReturnType<NotebookDomAdapter["targetFromElement"]>) {
  return target ? { id: target.target.cellIds[0], element: target.element } : null;
}

function visibleOutput(id: string): HTMLElement {
  return outputFixture(id, new DOMRect(0, 0, 320, 180));
}

function visibleIsland(id: string) {
  const island = document.createElement("marimo-island");
  island.setAttribute("data-cell-id", id);
  const output = document.createElement("div");
  output.className = "output";
  output.getBoundingClientRect = () => new DOMRect(0, 0, 320, 4);
  const content = document.createElement("div");
  content.getBoundingClientRect = () => new DOMRect(0, 0, 320, 180);
  output.append(content);
  island.append(output);
  document.body.append(island);
  return { island, content };
}

describe("marimo output resolution", () => {
  test("keeps output order when shadow and light DOM roots are interleaved", () => {
    const first = visibleOutput("first");
    const host = document.createElement("div");
    first.append(host);
    const nested = visibleOutput("nested");
    host.attachShadow({ mode: "open" }).append(nested);
    const light = visibleOutput("light");
    first.append(light);
    const last = visibleOutput("last");
    expect([...outputRoots(document, marimoSurface)].map(({ element }) => element)).toEqual([
      first,
      nested,
      light,
      last,
    ]);
  });

  test("resolves the canonical output id across an open shadow root", () => {
    const output = visibleOutput("chart-cell");
    const host = document.createElement("div");
    const shadow = host.attachShadow({ mode: "open" });
    const mark = document.createElement("span");
    shadow.append(mark);
    output.append(host);

    expect(outputOf(dom.targetFromElement(mark))).toMatchObject({
      id: "chart-cell",
      element: output,
    });

    const event = new Event("pointerdown", { composed: true });
    Object.defineProperty(event, "composedPath", { value: () => [mark, shadow, host, output] });
    expect(outputOf(dom.targetFromEvent(event))).toMatchObject({
      id: "chart-cell",
      element: output,
    });
  });

  test("excludes the Lens host output from pointer and keyboard discovery", () => {
    const lensOutput = visibleOutput("lens-cell");
    const hostMarker = document.createElement("span");
    hostMarker.setAttribute("data-marimo-lens-host", "");
    lensOutput.append(hostMarker);
    const release = registerHost(hostMarker);
    const notebookOutput = visibleOutput("analysis-cell");

    expect(dom.getOutputCell("lens-cell")).toBeNull();
    expect(dom.listTargets().map(outputOf)).toEqual([
      { id: "analysis-cell", element: notebookOutput },
    ]);

    release();
    expect(dom.getOutputCell("lens-cell")).toMatchObject({
      id: "lens-cell",
      element: lensOutput,
    });
  });

  test("excludes enclosing outputs until the last nested Lens view is released", () => {
    const outer = visibleOutput("outer");
    const inner = visibleOutput("inner");
    const host = document.createElement("span");
    inner.append(host);
    outer.append(inner);
    const first = registerHost(host);
    const second = registerHost(host);

    expect(dom.getOutputCell("outer")).toBeNull();
    first();
    expect(dom.getOutputCell("outer")).toBeNull();
    second();
    expect(dom.getOutputCell("outer")?.element).toBe(outer);
    expect(dom.getOutputCell("inner")?.element).toBe(inner);
  });

  test("resolves a hydrated marimo island to its rendered output surface", () => {
    const { island, content } = visibleIsland("island-cell");

    expect(outputOf(dom.targetFromElement(content))).toEqual({
      id: "island-cell",
      element: content,
    });
    expect(dom.getOutputCell("island-cell")).toEqual({
      id: "island-cell",
      element: content,
    });
    expect(dom.listTargets().map(outputOf)).toEqual([{ id: "island-cell", element: content }]);

    const release = registerHost(content);
    expect(outputOf(dom.targetFromElement(island))).toBeNull();
    expect(dom.listTargets().map(outputOf)).toEqual([]);
    release();
  });

  test("resolves a marimo island before hydration", () => {
    const island = document.createElement("marimo-island");
    island.setAttribute("data-cell-id", "static-cell");
    const output = document.createElement("marimo-cell-output");
    output.getBoundingClientRect = () => new DOMRect(0, 0, 320, 180);
    island.append(output);
    document.body.append(island);

    expect(outputOf(dom.targetFromElement(output))).toEqual({
      id: "static-cell",
      element: output,
    });
  });

  test("keeps a display-contents island wrapper inside the output surface", () => {
    const island = document.createElement("marimo-island");
    island.setAttribute("data-cell-id", "widget-cell");
    const output = document.createElement("div");
    output.className = "output";
    output.getBoundingClientRect = () => new DOMRect(0, 0, 320, 180);
    const wrapper = document.createElement("marimo-ui-element");
    wrapper.style.display = "contents";
    output.append(wrapper);
    island.append(output);
    document.body.append(island);

    expect(outputOf(dom.targetFromElement(wrapper))).toEqual({
      id: "widget-cell",
      element: output,
    });
  });

  test("resolves a host-configured output element", () => {
    const page = new NotebookDomAdapter(document, pageSurface);
    const output = document.createElement("article");
    output.setAttribute("data-marimo-lens-output-cell-id", "embedded-cell");
    output.getBoundingClientRect = () => new DOMRect(0, 0, 320, 180);
    document.body.append(output);

    expect(outputOf(page.targetFromElement(output))).toEqual({
      id: "embedded-cell",
      element: output,
    });
    expect(page.getOutputCell("embedded-cell")).toEqual({
      id: "embedded-cell",
      element: output,
    });
  });

  test("excludes a Lens host marker inside an open shadow root", () => {
    const lensOutput = visibleOutput("lens-cell");
    const widget = document.createElement("marimo-anywidget");
    const shadow = widget.attachShadow({ mode: "open" });
    const nestedHost = document.createElement("div");
    const nestedShadow = nestedHost.attachShadow({ mode: "open" });
    const hostMarker = document.createElement("span");
    hostMarker.setAttribute("data-marimo-lens-host", "");
    nestedShadow.append(hostMarker);
    shadow.append(nestedHost);
    lensOutput.append(widget);
    registerHost(hostMarker);
    const notebookOutput = visibleOutput("analysis-cell");

    expect(dom.getOutputCell("lens-cell")).toBeNull();
    expect(dom.listTargets().map(outputOf)).toEqual([
      { id: "analysis-cell", element: notebookOutput },
    ]);
  });

  test("ignores events originating in Lens UI", () => {
    visibleOutput("cell-1");
    const button = document.createElement("button");
    button.setAttribute("data-marimo-lens-ui", "");
    const event = new Event("pointerdown", { composed: true });
    Object.defineProperty(event, "composedPath", { value: () => [button, document.body] });

    expect(outputOf(dom.targetFromEvent(event))).toBeNull();
  });

  test("skips Lens UI inside an open shadow root when resolving a point", () => {
    const output = visibleOutput("cell-1");
    const detail = document.createElement("span");
    output.append(detail);

    const lensUi = document.createElement("div");
    lensUi.setAttribute("data-marimo-lens-ui", "");
    const shadow = lensUi.attachShadow({ mode: "open" });
    const marker = document.createElement("button");
    shadow.append(marker);
    document.body.append(lensUi);

    Object.defineProperty(document, "elementsFromPoint", {
      configurable: true,
      value: () => [marker, detail, output],
    });

    expect(dom.deepestElementAtPoint(160, 90)).toBe(detail);
  });

  test("ignores document overlays returned while descending an output shadow root", () => {
    const output = visibleOutput("cell-1");
    const host = document.createElement("div");
    const shadow = host.attachShadow({ mode: "open" });
    const canvas = document.createElement("canvas");
    shadow.append(canvas);
    output.append(host);

    const lensUi = document.createElement("div");
    lensUi.setAttribute("data-marimo-lens-ui", "");
    const marker = document.createElement("button");
    lensUi.append(marker);
    document.body.append(lensUi);

    Object.defineProperty(document, "elementsFromPoint", {
      configurable: true,
      value: () => [marker, host, output],
    });
    Object.defineProperty(shadow, "elementsFromPoint", {
      configurable: true,
      value: () => [marker, canvas, host, output],
    });

    expect(dom.deepestElementAtPoint(160, 90)).toBe(canvas);
  });

  test("does not resolve an output root hidden with display none", () => {
    const output = visibleOutput("hidden-cell");
    output.style.display = "none";

    expect(dom.getOutputCell("hidden-cell")).toBeNull();
    expect(dom.listTargets()).toEqual([]);
  });

  test("keeps output lookup scoped to the mounted notebook document", () => {
    const frame = document.createElement("iframe");
    document.body.append(frame);
    const secondaryDocument = frame.contentDocument!;
    const primary = visibleOutput("shared-cell");
    const secondary = secondaryDocument.createElement("div");
    secondary.id = "output-shared-cell";
    secondary.getBoundingClientRect = () => new DOMRect(0, 0, 640, 320);
    secondaryDocument.body.append(secondary);

    expect(dom.getOutputCell("shared-cell")?.element).toBe(primary);
    expect(
      new NotebookDomAdapter(secondaryDocument, marimoSurface).getOutputCell("shared-cell")
        ?.element,
    ).toBe(secondary);
  });
});
