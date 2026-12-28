import type { DomSelectionTarget, LensRequest } from "@marimo-lens/protocol";

import { act } from "react";
import { afterEach, describe, expect, test } from "vite-plus/test";

import type { ViewConfig } from "@/notebook/view-config";

import { bindViewIdentity, documentIdentity, documentPath } from "@/notebook/document-identity";
import { repliedFixture } from "@/testing/fixtures";
import { LensTestProvider, lensState } from "@/testing/lens";
import { NotebookDomTestProvider } from "@/testing/notebook-dom";
import { render, unmountAll } from "@/testing/render";

import { NotebookReceipts } from ".";

const releases: Array<() => void> = [];

afterEach(() => {
  unmountAll();
  for (const release of releases.splice(0)) {
    release();
  }
  document.body.replaceChildren();
});

describe("a receipt on a DOM target", () => {
  test("shows below its target in the view it was made in", () => {
    view({ viewKey: "report", sourceKey: "sales.py" });
    const banner = element("div", "banner");
    mount(receipt(banner.id, { viewKey: "report", sourceKey: "sales.py" }), "#banner");

    expect(host()?.previousElementSibling).toBe(banner);
    expect(card()).not.toBeNull();
  });

  test("shows in a reloaded document of the same view", () => {
    view({ viewKey: "report", sourceKey: "sales.py" });
    const banner = element("div", "banner");
    mount(
      {
        ...receipt(banner.id, { viewKey: "report", sourceKey: "sales.py" }),
        documentId: "document:before-reload",
        documentPath: "/studio/old-route",
      },
      "#banner",
    );

    expect(host()?.previousElementSibling).toBe(banner);
  });

  test.each([
    ["another view", { viewKey: "summary", sourceKey: "sales.py" }],
    ["another source", { viewKey: "report", sourceKey: "costs.py" }],
    ["an unnamed view", {}],
  ])("stays in the requests sheet in %s with the same selector", (_, keys) => {
    view(keys);
    const banner = element("div", "banner");
    mount(receipt(banner.id, { viewKey: "report", sourceKey: "sales.py" }), "#banner");

    expect(host()).toBeNull();
  });

  test("stays in the requests sheet on another page of an unnamed view", () => {
    const banner = element("div", "banner");
    mount({ ...receipt(banner.id), documentPath: "/print" }, "#banner");

    expect(host()).toBeNull();
  });

  test("shows on its own page alone when its view names a source but no view", () => {
    view({ sourceKey: "sales.py" });
    const banner = element("div", "banner");
    mount({ ...receipt(banner.id, { sourceKey: "sales.py" }), documentPath: "/costs" }, "#banner");
    expect(host()).toBeNull();
    unmountAll();

    mount(receipt(banner.id, { sourceKey: "sales.py" }), "#banner");
    expect(host()?.previousElementSibling).toBe(banner);
  });

  test("shows beside a target a cell produced when the page shows no output of that cell", () => {
    const report = element("div", "report");
    report.setAttribute("data-marimo-lens-cell-id", "cell-1");
    mount(
      {
        ...receipt(report.id),
        cellIds: ["cell-1"],
        sources: [{ cellId: "cell-1", selector: null }],
      },
      "#report",
    );

    expect(host()?.previousElementSibling).toBe(report);
    expect(host()?.hasAttribute("data-marimo-lens-cell-host")).toBe(false);
    expect(card()).not.toBeNull();
  });

  test("keeps the receipts of rows in one table after it in a stable order", async () => {
    const table = document.createElement("table");
    const body = document.createElement("tbody");
    element("tr", "first-row", body);
    element("tr", "second-row", body);
    table.append(body);
    document.body.append(table);
    // Each insertion of a host is a move. A pass that finds the receipts
    // placed moves none, so a card keeps its focus as the page changes.
    const insertions: Array<Node> = [];
    const moves = new MutationObserver((records) => {
      insertions.push(...records.flatMap((record) => [...record.addedNodes]));
    });
    moves.observe(document.body, { childList: true });
    mountAll(
      [
        repliedFixture({
          id: "s1",
          opening: "o1",
          receipt: { target: receipt("first-row") },
        }),
        repliedFixture({
          id: "s2",
          opening: "o2",
          receipt: { target: receipt("second-row") },
        }),
      ],
      "#first-row, #second-row",
    );
    window.dispatchEvent(new Event("resize"));
    await placementPass();

    const placed = hosts();
    insertions.push(...moves.takeRecords().flatMap((record) => [...record.addedNodes]));
    moves.disconnect();
    expect(placed).toHaveLength(2);
    expect(placed[0].previousElementSibling).toBe(table);
    expect(placed[1].previousElementSibling).toBe(placed[0]);
    expect(insertions.filter((node) => placed.some((host) => host === node))).toHaveLength(2);
  });

  test("stays in the requests sheet when following its target would leave the content root", () => {
    const content = element("div", "content");
    const label = element("span", "label", content);
    mount(receipt(label.id), "#label", { root: { selector: "#content", scope: document } });

    expect(host()).toBeNull();
  });

  test("stays in the requests sheet when following its target would leave its notebook source", () => {
    view({ sourceKey: "sales.py" });
    const source = element("div", "source");
    source.setAttribute("data-marimo-lens-source", "sales.py");
    const label = element("span", "label", source);
    mount(receipt(label.id, { sourceKey: "sales.py" }), "#label", {
      root: null,
      sourceKey: "sales.py",
    });

    expect(host()).toBeNull();
  });

  test("shows inside the content root and source below a target it can follow", () => {
    view({ sourceKey: "sales.py" });
    const content = element("div", "content");
    content.setAttribute("data-marimo-lens-source", "sales.py");
    const banner = element("div", "banner", content);
    mount(receipt(banner.id, { sourceKey: "sales.py" }), "#banner", {
      root: { selector: "#content", scope: document },
      sourceKey: "sales.py",
    });

    expect(host()?.parentElement).toBe(content);
    expect(host()?.previousElementSibling).toBe(banner);
  });

  test.each([
    ["a single-column grid", "display: grid; grid-template-columns: minmax(0, 1fr)"],
    ["a flex column", "display: flex; flex-direction: column"],
  ])("shows right after a target in %s", (_, layout) => {
    const page = element("main", "page");
    page.style.cssText = layout;
    const result = element("div", "result", page);
    element("section", "next", page);
    mount(receipt(result.id), "#result");

    expect(host()?.parentElement).toBe(page);
    expect(host()?.previousElementSibling).toBe(result);
  });

  test("follows the grid itself when its target shares a row with other columns", () => {
    const wrapper = element("div", "wrapper");
    const grid = element("div", "grid", wrapper);
    grid.style.cssText = "display: grid; grid-template-columns: 1fr 1fr";
    const result = element("div", "result", grid);
    mount(receipt(result.id), "#result");

    expect(host()?.previousElementSibling).toBe(grid);
  });

  test.each([[null], ["summary.orders"]])(
    "follows the paragraph of an inline value that names output %s",
    (output) => {
      const line = element("p", "total-line");
      const value = element("strong", "total", line);
      if (output) {
        value.setAttribute("data-marimo-lens-output", output);
      }
      mount(receipt(value.id), "#total");
      expect(host()?.previousElementSibling).toBe(line);
    },
  );

  test("stays in the render region around an inline target", () => {
    const page = element("section", "page");
    const region = element("span", "region", page);
    region.setAttribute("data-marimo-lens-output", "summary");
    const value = element("strong", "total", region);
    mount(receipt(value.id), "#total");
    expect(host()).toBeNull();
  });

  test("never follows an inline target out to the document body", () => {
    const label = element("span", "label");
    mount(receipt(label.id), "#label");

    expect(host()).toBeNull();
  });

  test("shows below the table that holds a row target", () => {
    const table = document.createElement("table");
    const body = document.createElement("tbody");
    const row = element("tr", "total-row", body);
    table.append(body);
    document.body.append(table);
    mount(receipt(row.id), "#total-row");

    expect(body.contains(host())).toBe(false);
    expect(host()?.previousElementSibling).toBe(table);
  });

  test("leaves the page when its target unmounts and follows a remounted target", async () => {
    const first = element("div", "banner");
    mount(receipt(first.id), "#banner");
    expect(host()?.previousElementSibling).toBe(first);

    first.remove();
    await placementPass();
    expect(host()).toBeNull();

    const second = element("div", "banner");
    await placementPass();
    expect(host()?.previousElementSibling).toBe(second);
  });
});

test("a receipt with a cell keeps showing below that cell's output", () => {
  const output = element("div", "output-cell-1");
  mount(repliedFixture({ receipt: { cellId: "cell-1" } }), null);

  expect(host()?.previousElementSibling).toBe(output);
  expect(host()?.getAttribute("data-marimo-lens-cell-host")).toBe("cell-1");
});

function view(keys: { viewKey?: string; sourceKey?: string }) {
  releases.push(bindViewIdentity(document, keys));
}

function element(tag: string, id: string, parent: HTMLElement = document.body): HTMLElement {
  const created = document.createElement(tag);
  created.id = id;
  created.textContent = id;
  created.getBoundingClientRect = () => new DOMRect(0, 0, 320, 48);
  parent.append(created);
  return created;
}

function receipt(
  id: string,
  keys: { viewKey?: string; sourceKey?: string } = {},
): DomSelectionTarget {
  return {
    kind: "dom",
    cellIds: [],
    sources: [],
    documentId: documentIdentity(document),
    documentPath: documentPath(document),
    ...keys,
    domSelector: `#${id}`,
  };
}

function mount(
  placed: DomSelectionTarget | LensRequest,
  selector: string | null,
  view?: ViewConfig,
) {
  mountAll(
    ["kind" in placed ? repliedFixture({ receipt: { target: placed } }) : placed],
    selector,
    view,
  );
}

function mountAll(requests: Array<LensRequest>, selector: string | null, view?: ViewConfig) {
  render(
    <LensTestProvider state={lensState({ requests })}>
      <NotebookDomTestProvider selector={selector} view={view}>
        <NotebookReceipts css="" />
      </NotebookDomTestProvider>
    </LensTestProvider>,
  );
}

/** The receipt host on the page, which leaves the page while no place shows it. */
function host(): HTMLElement | null {
  return document.querySelector<HTMLElement>("[data-marimo-lens-receipt-host]");
}

function hosts(): Array<HTMLElement> {
  return [...document.querySelectorAll<HTMLElement>("[data-marimo-lens-receipt-host]")];
}

function card(): Element | null {
  return host()?.shadowRoot?.querySelector("[data-marimo-lens-receipt]") ?? null;
}

async function placementPass(): Promise<void> {
  await act(async () => {
    for (let frame = 0; frame < 2; frame += 1) {
      await new Promise<void>((resolve) => {
        requestAnimationFrame(() => resolve());
      });
    }
  });
}
