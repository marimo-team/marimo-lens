import { afterEach, describe, expect, test, vi } from "vite-plus/test";

import { bindViewIdentity } from "@/notebook/document-identity";
import { NotebookDomAdapter } from "@/notebook/notebook-dom";
import { pageSurface } from "@/notebook/page-surface";
import { readViewConfig } from "@/notebook/view-config";

const releases: Array<() => void> = [];

afterEach(() => {
  for (const release of releases.splice(0)) {
    release();
  }
  document.body.replaceChildren();
  document.documentElement.removeAttribute("data-marimo-lens-pick");
  vi.restoreAllMocks();
});

describe("view content root", () => {
  test("bounds discovery, picking, and lookup to the content root", () => {
    const host = page(`
      <div data-marimo-lens-content="#content-a"><span id="host"></span></div>
      <main id="content-a">
        <div id="inside" data-marimo-lens-output-cell-id="sales"></div>
        <section id="card-a" data-marimo-lens-target></section>
      </main>
      <main id="content-b">
        <div id="outside" data-marimo-lens-output-cell-id="sales"></div>
        <div data-marimo-lens-output-cell-id="costs"></div>
        <section id="card-b" data-marimo-lens-target></section>
      </main>
    `);
    const dom = adapter(host);

    expect(dom.listTargets().map(({ element }) => element.id)).toEqual(["inside", "card-a"]);
    expect(dom.targetFromElement(byId("card-b"))).toBeNull();
    expect(dom.targetFromElement(byId("outside"))).toBeNull();
    expect(dom.getOutputCell("sales")?.element).toBe(byId("inside"));
    expect(dom.getOutputCell("costs")).toBeNull();
  });

  test("resolves an explicit target only while it stays inside the content root", () => {
    const host = page(`
      <div data-marimo-lens-content="#content-a"><span id="host"></span></div>
      <main id="content-a"><section id="card" data-marimo-lens-target></section></main>
      <main id="content-b"></main>
    `);
    const dom = adapter(host);
    const card = dom.targetFromElement(byId("card"))!;

    expect(dom.getTarget(card.target)?.element).toBe(byId("card"));
    byId("content-b").append(byId("card"));
    expect(dom.getTarget(card.target)).toBeNull();
    expect(dom.resolveTargets([card.target])).toEqual([null]);
  });

  test.each([
    ["matches nothing", "#missing"],
    ["matches more than one element", "main"],
  ])("resolves nothing when the content root %s", (_case, selector) => {
    const host = page(`
      <div data-marimo-lens-content="${selector}"><span id="host"></span></div>
      <main><div id="first" data-marimo-lens-output-cell-id="sales"></div></main>
      <main><section id="card" data-marimo-lens-target></section></main>
    `);
    const dom = adapter(host);

    expect(dom.listTargets()).toEqual([]);
    expect(dom.targetFromElement(byId("card"))).toBeNull();
    expect(dom.getOutputCell("sales")).toBeNull();
  });

  test("matches the content root in the open shadow root that declares it", () => {
    page(
      `<main id="content"><div id="light" data-marimo-lens-output-cell-id="sales"></div></main>`,
    );
    const shell = document.createElement("div");
    document.body.append(shell);
    const shadow = shell.attachShadow({ mode: "open" });
    shadow.innerHTML = `
      <div data-marimo-lens-content="#content"><span id="host"></span></div>
      <main id="content"><div id="shadowed" data-marimo-lens-output-cell-id="sales"></div></main>
    `;
    const shadowed = visible(shadow.getElementById("shadowed")!);
    const dom = adapter(shadow.getElementById("host")!);

    expect(dom.getOutputCell("sales")?.element).toBe(shadowed);
    expect(dom.listTargets().map(({ element }) => element)).toEqual([shadowed]);
  });

  test("captures in a declared context inside the content root, or in the target itself", () => {
    const host = page(`
      <div data-marimo-lens-content="#content"><span id="host"></span></div>
      <div id="frame" data-marimo-lens-context>
        <main id="content">
          <section id="bare" data-marimo-lens-target></section>
          <figure id="figure" data-marimo-lens-context>
            <section id="framed" data-marimo-lens-target></section>
          </figure>
        </main>
      </div>
    `);
    const dom = adapter(host);

    expect(dom.captureContext(byId("framed"))).toBe(byId("figure"));
    expect(dom.captureContext(byId("bare"))).toBe(byId("bare"));
  });

  test("lets image capture choose nearby context for a widget without view attributes", () => {
    const host = page(
      `<span id="host"></span><section id="card" data-marimo-lens-target></section>`,
    );

    expect(adapter(host).captureContext(byId("card"))).toBe("auto");
  });

  test("keeps receipts beside outputs inside the content root", () => {
    const host = page(`
      <div data-marimo-lens-content="#content-a"><span id="host"></span></div>
      <main id="content-a"><div id="inside" data-marimo-lens-output-cell-id="sales"></div></main>
      <main id="content-b">
        <div id="outside" data-marimo-lens-output-cell-id="costs"></div>
        <div id="duplicate" data-marimo-lens-output-cell-id="sales"></div>
      </main>
    `);
    const dom = adapter(host);
    const sales = dom.createReceiptHost("sales");
    const costs = dom.createReceiptHost("costs");

    dom.placeReceipts([
      { host: sales, cellId: "sales", underCode: false },
      { host: costs, cellId: "costs", underCode: false },
    ]);

    expect(sales.previousElementSibling).toBe(byId("inside"));
    expect(costs.isConnected).toBe(false);
  });
});

describe("view pick selector", () => {
  test("replaces the Lens dom_selector for this view", () => {
    const host = page(`
      <div data-marimo-lens-pick=".card"><span id="host"></span></div>
      <div id="card" class="card"></div>
      <section id="section"></section>
    `);
    const dom = adapter(host);
    dom.setSelector("section");

    expect(dom.targetFromElement(byId("card"))?.element).toBe(byId("card"));
    expect(dom.targetFromElement(byId("section"))).toBeNull();
  });

  test("picks with no selector when the nearest declaration is blank", () => {
    document.documentElement.setAttribute("data-marimo-lens-pick", ".card");
    const host = page(`
      <div data-marimo-lens-pick=""><span id="host"></span></div>
      <div id="card" class="card"></div>
    `);
    const dom = adapter(host);
    dom.setSelector(".card");

    expect(dom.targetFromElement(byId("card"))).toBeNull();
  });

  test("inherits a pick selector set on the document element", () => {
    document.documentElement.setAttribute("data-marimo-lens-pick", ".card");
    const host = page(`<span id="host"></span><div id="card" class="card"></div>`);

    expect(adapter(host).targetFromElement(byId("card"))?.element).toBe(byId("card"));
  });
});

describe("view notebook source", () => {
  test("resolves only producers rendered under the view's source", () => {
    const host = page(`
      <div data-marimo-lens-source="sales.py">
        <span id="host"></span>
        <div id="owned" data-marimo-lens-output-cell-id="sales"></div>
        <div data-marimo-lens-source="costs.py">
          <div id="other" data-marimo-lens-output-cell-id="costs"></div>
        </div>
      </div>
      <div id="unqualified" data-marimo-lens-output-cell-id="margin"></div>
    `);
    const dom = adapter(host);

    expect(dom.listTargets().map(({ element }) => element.id)).toEqual(["owned"]);
    expect(dom.getOutputCell("costs")).toBeNull();
    expect(dom.getOutputCell("margin")).toBeNull();
  });

  test("refuses a region drawing on inputs from another source", () => {
    const host = page(`
      <div data-marimo-lens-source="sales.py">
        <span id="host"></span>
        <span id="sales-data" hidden data-marimo-lens-cell-id="sales"></span>
        <section id="mixed" data-marimo-lens-inputs="sales-data costs-data"></section>
        <section id="owned" data-marimo-lens-inputs="sales-data"></section>
      </div>
      <div data-marimo-lens-source="costs.py">
        <span id="costs-data" hidden data-marimo-lens-cell-id="costs"></span>
      </div>
    `);
    const dom = adapter(host);

    expect(dom.targetFromElement(byId("mixed"))).toBeNull();
    expect(dom.targetFromElement(byId("owned"))?.target).toMatchObject({ cellIds: ["sales"] });
  });

  test("leaves qualified content to a view that names its source", () => {
    const host = page(`
      <span id="host"></span>
      <div data-marimo-lens-source="sales.py">
        <div id="owned" data-marimo-lens-output-cell-id="sales"></div>
      </div>
      <div id="plain" data-marimo-lens-output-cell-id="plain"></div>
    `);

    expect(
      adapter(host)
        .listTargets()
        .map(({ element }) => element.id),
    ).toEqual(["plain"]);
  });
});

describe("view keys on targets", () => {
  test("carries the owning view's keys and resolves only under them", () => {
    const host = page(`
      <div data-marimo-lens-view="report" data-marimo-lens-source="sales.py">
        <span id="host"></span>
        <section id="card" data-marimo-lens-target></section>
      </div>
    `);
    const config = readViewConfig(host);
    const dom = adapter(host);
    const release = bindViewIdentity(document, config);
    const card = dom.targetFromElement(byId("card"))!;

    expect(card.target).toMatchObject({ viewKey: "report", sourceKey: "sales.py" });
    expect(dom.getTarget(card.target)?.element).toBe(byId("card"));
    expect(dom.getTarget({ ...card.target, viewKey: "dashboard" })).toBeNull();
    const { sourceKey: _sourceKey, ...unqualified } = card.target;
    expect(dom.getTarget(unqualified)).toBeNull();

    release();
    expect(dom.getTarget(card.target)).toBeNull();
  });
});

describe("malformed view attributes", () => {
  test.each([
    ["a blank view key", 'data-marimo-lens-view=" "', "data-marimo-lens-view"],
    [
      "an over-long source key",
      `data-marimo-lens-source="${"s".repeat(129)}"`,
      "data-marimo-lens-source",
    ],
    ["a blank content root", 'data-marimo-lens-content=""', "data-marimo-lens-content"],
    ["invalid pick CSS", 'data-marimo-lens-pick="[["', "data-marimo-lens-pick"],
  ])("report %s from the render and resolve nothing", (_case, attribute, name) => {
    const host = page(`
      <div ${attribute}><span id="host"></span></div>
      <section id="card" data-marimo-lens-target></section>
    `);
    const dom = adapter(host);

    expect(() => dom.setSelector(null)).toThrow(name);
    expect(dom.listTargets()).toEqual([]);
  });
});

/** Render `html` with every element that has an ID visible, and return `#host`. */
function page(html: string): HTMLElement {
  document.body.innerHTML = html;
  for (const element of document.body.querySelectorAll<HTMLElement>("[id]")) {
    visible(element);
  }
  return byId("host");
}

function adapter(host: HTMLElement): NotebookDomAdapter {
  const dom = new NotebookDomAdapter(host.ownerDocument, pageSurface, readViewConfig(host));
  releases.push(() => dom.dispose());
  return dom;
}

function byId(id: string): HTMLElement {
  return document.getElementById(id)!;
}

function visible<T extends HTMLElement>(element: T): T {
  element.getBoundingClientRect = () => new DOMRect(0, 0, 400, 200);
  return element;
}
