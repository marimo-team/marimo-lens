import { afterEach, describe, expect, test, vi } from "vite-plus/test";

import {
  documentIdentity,
  documentPath,
  targetBelongsToDocument,
} from "@/notebook/document-identity";
import { marimoSurface } from "@/notebook/marimo-surface";
import { registerLensHostOutput } from "@/notebook/output-roots";
import { pageSurface } from "@/notebook/page-surface";
import { partIdentity } from "@/notebook/part-identity";
import {
  getTargetSurface,
  listTargetSurfaces,
  resolveTargetSurfaces,
  targetFromElement,
  validateTargetSelector,
} from "@/notebook/selection-target";
import { collectDomHint } from "@/selection/dom-hint";
import { codeCellFixture } from "@/testing/fixtures";

const releases: Array<() => void> = [];

afterEach(() => {
  for (const release of releases.splice(0)) {
    release();
  }
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

describe("selection targets", () => {
  test.each(["Only text", "<span data-marimo-lens-target hidden></span>"])(
    "lists the scope itself when descendants provide no broad roots: %s",
    (content) => {
      const scope = visible(document.createElement("section"));
      scope.id = "scope";
      scope.dataset.marimoLensScope = "article";
      scope.innerHTML = content;
      document.body.append(scope);
      const picked = targetFromElement(scope, null, marimoSurface)!;
      expect(picked.target).toMatchObject({ kind: "dom", domSelector: "#scope" });
      expect(listTargetSurfaces(document, null, marimoSurface)).toEqual([picked]);
      expect(getTargetSurface(document, picked.target, null, marimoSurface)?.element).toBe(scope);
    },
  );

  test("unsupported :has selectors preserve native, custom, and scoped picking", () => {
    const matches = Element.prototype.matches;
    vi.spyOn(Element.prototype, "matches").mockImplementation(function (this: Element, selector) {
      if (selector.includes(":has(")) {
        throw new DOMException("Unsupported :has", "SyntaxError");
      }
      return matches.call(this, selector);
    });
    const query = Document.prototype.querySelectorAll;
    vi.spyOn(Document.prototype, "querySelectorAll").mockImplementation(function (
      this: Document,
      selector,
    ) {
      if (selector.includes(":has(")) {
        throw new DOMException("Unsupported :has", "SyntaxError");
      }
      return query.call(this, selector);
    });
    document.body.innerHTML =
      '<div id="output-native">Native</div><section id="custom">Custom</section><main id="scope" data-marimo-lens-scope="article"><article id="card"><span>Text</span></article></main>';
    const native = visible(document.getElementById("output-native")!);
    const custom = visible(document.getElementById("custom")!);
    const scope = visible(document.getElementById("scope")!);
    const card = visible(document.getElementById("card")!);
    expect(targetFromElement(native, null, marimoSurface)?.target.kind).toBe("notebook");
    expect(targetFromElement(custom, "#custom", marimoSurface)?.element).toBe(custom);
    const picked = targetFromElement(card.firstElementChild, null, marimoSurface)!;
    expect(picked.element).toBe(card);
    expect(getTargetSurface(document, picked.target, null, marimoSurface)?.element).toBe(card);
    expect(
      listTargetSurfaces(document, "#custom", marimoSurface).map(({ element }) => element),
    ).toEqual([native, custom, scope, card]);
  });

  test("the nearest declared region wins inside another declared region", () => {
    document.body.innerHTML =
      '<section id="outer" data-marimo-lens-target><article id="inner" data-marimo-lens-inputs="source"><em>Detail</em></article></section><span id="source" hidden data-marimo-lens-cell-id="producer"></span>';
    const outer = visible(document.getElementById("outer")!);
    const inner = visible(document.getElementById("inner")!);
    expect(targetFromElement(inner.firstElementChild, null, marimoSurface)?.element).toBe(inner);
    expect(targetFromElement(outer, null, marimoSurface)?.element).toBe(outer);
  });

  test("discovery rechecks changed and duplicate source IDs on every read", () => {
    const region = visible(document.createElement("article"));
    region.id = "metric";
    region.dataset.marimoLensInputs = "input";
    const input = document.createElement("span");
    input.id = "input";
    input.hidden = true;
    input.dataset.marimoLensCellId = "first";
    document.body.append(region, input);
    expect(articleTargets()[0]?.target.cellIds).toEqual(["first"]);
    input.dataset.marimoLensCellId = "second";
    expect(articleTargets()[0]?.target.cellIds).toEqual(["second"]);
    const duplicate = input.cloneNode(true);
    document.body.append(duplicate);
    expect(articleTargets()).toEqual([]);
    document.body.removeChild(duplicate);
    expect(articleTargets()[0]?.target.cellIds).toEqual(["second"]);
  });

  test("nested scope policies stay independent and refresh between discoveries", () => {
    document.body.innerHTML =
      '<main data-marimo-lens-scope="article"><article id="outer"><div id="inner" data-marimo-lens-scope=".group"><section id="panel" class="group"><p id="text">Text</p></section></div></article></main>';
    const outer = visible(document.getElementById("outer")!);
    const inner = visible(document.getElementById("inner")!);
    const panel = visible(document.getElementById("panel")!);
    const text = visible(document.getElementById("text")!);
    expect(listTargetSurfaces(document, null, marimoSurface).map(({ element }) => element)).toEqual(
      [outer, inner, panel],
    );
    panel.className = "";
    expect(listTargetSurfaces(document, null, marimoSurface).map(({ element }) => element)).toEqual(
      [outer, inner, panel, text],
    );
    expect(targetFromElement(text, null, marimoSurface)?.element).toBe(text);
    panel.className = "group";
    expect(targetFromElement(text, null, marimoSurface)?.element).toBe(panel);
  });

  test("discovers nested groups and their picked children", () => {
    document.body.innerHTML =
      '<main data-marimo-lens-scope="article"><article id="outer"><p>Text</p><article id="inner"><em>Detail</em></article></article></main>';
    const outer = visible(document.getElementById("outer")!);
    const inner = visible(document.getElementById("inner")!);
    const detail = visible(document.querySelector("em")!);
    expect(listTargetSurfaces(document, null, marimoSurface).map(({ element }) => element)).toEqual(
      [outer, inner],
    );
    expect(targetFromElement(detail, null, marimoSurface)?.element).toBe(inner);
  });

  test("keeps HTML inside SVG visible to fallback scope discovery", () => {
    document.body.innerHTML =
      '<main data-marimo-lens-scope=".group"><svg><g class="group"><foreignObject><div id="html">Text</div></foreignObject></g></svg></main>';
    const target = visible(document.getElementById("html")!);
    expect(listTargetSurfaces(document, null, marimoSurface).map(({ element }) => element)).toEqual(
      [target],
    );
    expect(targetFromElement(target, null, marimoSurface)?.element).toBe(target);
  });

  test("native targets outrank fallback scopes on the same element", () => {
    const output = visible(document.createElement("div"));
    output.id = "output-native";
    output.dataset.marimoLensScope = "section";
    output.append(document.createElement("span"));
    document.body.append(output);
    expect(
      listTargetSurfaces(document, null, marimoSurface).map(({ target }) => target.kind),
    ).toEqual(["notebook"]);
  });

  test("scoped HTML groups a tiny clicked child and keeps its bounded evidence", () => {
    document.body.innerHTML =
      '<main data-marimo-lens-scope=".card"><div id="card" class="card"><h2>Forecast</h2><p>Keep <em>this small phrase</em></p></div><button id="loose">Standalone</button></main><p id="outside">Editor chrome</p>';
    const card = visible(document.querySelector<HTMLElement>("#card")!);
    const child = visible(document.querySelector<HTMLElement>("em")!);
    const loose = visible(document.querySelector<HTMLElement>("#loose")!);
    const target = targetFromElement(child, null, marimoSurface)!;
    expect(target.element).toBe(card);
    expect(target.target).toMatchObject({ kind: "dom", sources: [], domSelector: "#card" });
    expect(collectDomHint(child, card)).toMatchObject({
      tag: "em",
      text: "this small phrase",
      path: "p > em",
    });
    expect(targetFromElement(loose, null, marimoSurface)?.element).toBe(loose);
    expect(targetFromElement(document.querySelector("#outside"), null, marimoSurface)).toBeNull();
    expect(listTargetSurfaces(document, null, marimoSurface).map(({ element }) => element)).toEqual(
      [card, loose],
    );

    document.querySelector("main")!.setAttribute("data-marimo-lens-scope", "p");
    const paragraph = visible(child.parentElement!);
    expect(targetFromElement(child, null, marimoSurface)?.element).toBe(paragraph);
  });

  test("explicit parent targets outrank small source hosts and retain their provenance", () => {
    const card = visible(document.createElement("div"));
    card.dataset.marimoLensInputs = "metric-input";
    const value = visible(document.createElement("strong"));
    value.id = "metric-input";
    value.dataset.marimoLensCellId = "producer";
    value.dataset.marimoLensSelector = "metrics.revenue";
    card.append(value);
    document.body.append(card);
    const selected = targetFromElement(value, "strong", marimoSurface)!;
    expect(selected.element).toBe(card);
    expect(selected.target).toMatchObject({
      sources: [{ cellId: "producer", selector: "metrics.revenue" }],
    });
    expect(
      listTargetSurfaces(document, "strong", marimoSurface).map(({ element }) => element),
    ).toEqual([card]);
  });

  test("broad scopes preserve native boundaries and reject unresolved source regions", () => {
    document.body.innerHTML =
      '<main data-marimo-lens-scope="section"><div id="output-native"><span>Native</span></div><div data-marimo-lens-inputs="missing"><button>Unresolved</button></div></main>';
    const output = visible(document.querySelector<HTMLElement>("#output-native")!);
    const child = visible(output.querySelector<HTMLElement>("span")!);
    expect(targetFromElement(child, null, marimoSurface)?.target).toMatchObject({
      kind: "notebook",
      cellIds: ["native"],
    });
    expect(
      targetFromElement(
        visible(document.querySelector<HTMLElement>("button")!),
        null,
        marimoSurface,
      ),
    ).toBeNull();
  });

  test("discovers authored regions without configuring or remounting Lens", () => {
    const heading = visible(document.createElement("h1"));
    heading.id = "intro";
    document.body.append(heading);
    expect(targetFromElement(heading, null, marimoSurface)).toBeNull();

    heading.dataset.marimoLensTarget = "";
    const selected = targetFromElement(heading, null, marimoSurface)!;
    expect(selected.target).toMatchObject({
      kind: "dom",
      domSelector: "#intro",
      sources: [],
      cellIds: [],
    });
    expect(listTargetSurfaces(document, null, marimoSurface)).toEqual([selected]);
    expect(getTargetSurface(document, selected.target, null, marimoSurface)?.element).toBe(heading);

    delete heading.dataset.marimoLensTarget;
    expect(getTargetSurface(document, selected.target, null, marimoSurface)).toBeNull();
    expect(listTargetSurfaces(document, null, marimoSurface)).toEqual([]);
    heading.dataset.marimoLensTarget = "";
    expect(getTargetSurface(document, selected.target, null, marimoSurface)?.element).toBe(heading);

    const frame = document.createElement("iframe");
    document.body.append(frame);
    frame.contentDocument!.body.innerHTML =
      '<h1 id="intro" data-marimo-lens-target>Other view</h1>';
    expect(
      getTargetSurface(frame.contentDocument!, selected.target, null, marimoSurface),
    ).toBeNull();
  });

  test("combines declared regions and instance selectors without duplicate targets", () => {
    const heading = visible(document.createElement("h1"));
    heading.dataset.marimoLensTarget = "";
    const footer = visible(document.createElement("footer"));
    document.body.append(heading, footer);
    expect(
      listTargetSurfaces(document, "h1, footer", marimoSurface).map(({ element }) => element),
    ).toEqual([heading, footer]);
    expect(targetFromElement(heading, "footer", marimoSurface)?.element).toBe(heading);
    expect(targetFromElement(footer, "footer", marimoSurface)?.element).toBe(footer);
  });

  test("picks an individual metric field ahead of its summary row", () => {
    const row = visible(document.createElement("section"));
    row.dataset.marimoLensInputs = "summary";
    const summary = document.createElement("span");
    summary.id = "summary";
    summary.dataset.marimoLensCellId = "producer";
    document.body.append(summary, row);
    const targets = ["events", "felt_reports"].map((field) => {
      const card = visible(document.createElement("article"));
      const value = document.createElement("strong");
      value.textContent = "42";
      const input = document.createElement("span");
      input.hidden = true;
      input.dataset.marimoLensCellId = "producer";
      input.dataset.marimoLensSelector = `summary.${field}`;
      card.append(input, value);
      row.append(card);
      return targetFromElement(value, null, marimoSurface)!;
    });
    expect(
      targets.map((surface) => surface.target.kind === "dom" && surface.target.sources),
    ).toEqual([
      [{ cellId: "producer", selector: "summary.events" }],
      [{ cellId: "producer", selector: "summary.felt_reports" }],
    ]);
  });

  test("withholds busy contained projections until rendering finishes", () => {
    const region = visible(document.createElement("section"));
    region.id = "revenue";
    const input = document.createElement("span");
    input.hidden = true;

    input.dataset.marimoLensCellId = "summary-cell";
    input.dataset.marimoLensSelector = "summary.revenue";
    region.append(input);
    document.body.append(region);
    const selector = ":has(> [hidden][data-marimo-lens-cell-id])";
    const target = targetFromElement(region, selector, marimoSurface)!.target;
    expect(target).toMatchObject({
      cellIds: ["summary-cell"],
      sources: [{ cellId: "summary-cell", selector: "summary.revenue" }],
    });
    const outer = visible(document.createElement("article"));
    region.replaceWith(outer);
    outer.append(region);
    region.setAttribute("aria-busy", "true");
    expect(targetFromElement(region, `${selector}, article`, marimoSurface)).toBeNull();
    expect(getTargetSurface(document, target, selector, marimoSurface)).toBeNull();
    region.setAttribute("aria-busy", "false");
    expect(getTargetSurface(document, target, selector, marimoSurface)?.element).toBe(region);
  });

  test("resolves explicit shared inputs without including unrelated nested projections", () => {
    const region = visible(document.createElement("section"));
    region.dataset.marimoLensInputs = "rows totals rows";
    const rows = cellInput("rows", "data-cell", "rows");
    const totals = cellInput("totals", "summary-cell", "summary.total");
    region.append(cellInput("unrelated", "control-cell", "control"));
    document.body.append(region, rows, totals);
    const selector = null;
    const target = targetFromElement(region, selector, marimoSurface)!.target;
    expect(target).toMatchObject({
      cellIds: ["data-cell", "summary-cell"],
      sources: [
        { cellId: "data-cell", selector: "rows" },
        { cellId: "summary-cell", selector: "summary.total" },
      ],
    });
    // Replacing a framework-owned host with the same declared input preserves attention.
    const replacement = cellInput("totals", "summary-cell", "summary.total");
    totals.replaceWith(replacement);
    expect(getTargetSurface(document, target, selector, marimoSurface)?.element).toBe(region);
    replacement.dataset.marimoLensSelector = "summary.cost";
    expect(getTargetSurface(document, target, selector, marimoSurface)).toBeNull();
    rows.remove();
    expect(targetFromElement(region, selector, marimoSurface)).toBeNull();
  });

  test.each(["", "missing", "duplicate", "region", "unbound"])(
    "rejects an unresolved or ambiguous source reference: %s",
    (reference) => {
      const region = visible(document.createElement("section"));
      region.id = "region";
      region.dataset.marimoLensInputs = reference;
      document.body.innerHTML =
        '<span id="duplicate" data-marimo-lens-cell-id="a"></span>' +
        '<span id="duplicate" data-marimo-lens-cell-id="b"></span><span id="unbound" data-client-value="rows"></span>';
      document.body.append(region);
      expect(targetFromElement(region, null, marimoSurface)).toBeNull();
    },
  );

  test("resolves selections across separately loaded widget modules in one document", async () => {
    const output = visible(document.createElement("div"));
    output.id = "output-shared-cell";
    document.body.append(output);
    const target = targetFromElement(output, null, marimoSurface)!.target;

    vi.resetModules();
    const nextTargets = await import("@/notebook/selection-target");
    const nextIdentity = await import("@/notebook/document-identity");

    expect(nextTargets.getTargetSurface(document, target, null, marimoSurface)?.element).toBe(
      output,
    );
    const frame = document.createElement("iframe");
    document.body.append(frame);
    expect(nextIdentity.targetMadeInDocument(target, document)).toBe(true);
    expect(nextIdentity.targetMadeInDocument(target, frame.contentDocument!)).toBe(false);
  });

  test("a part rendered in two documents shares its identity and keeps each selection in its own document", () => {
    const frame = document.createElement("iframe");
    document.body.append(frame);
    const [here, there] = [document, frame.contentDocument!].map((owner) => {
      const card = visible(owner.createElement("section"));
      card.id = "revenue";
      card.setAttribute("data-marimo-lens-target", "");
      card.setAttribute("data-marimo-lens-part", "revenue-chart");
      card.append(owner.createElement("canvas"));
      owner.body.append(card);
      return card;
    });

    const picked = targetFromElement(there.querySelector("canvas"), null, marimoSurface)!;

    expect(picked.element).toBe(there);
    expect(partIdentity(there.querySelector("canvas")!, picked.element)).toEqual(
      partIdentity(here.querySelector("canvas")!, here),
    );
    expect(getTargetSurface(document, picked.target, null, marimoSurface)).toBeNull();
    expect(
      getTargetSurface(frame.contentDocument!, picked.target, null, marimoSurface)?.element,
    ).toBe(there);
  });

  test("keeps notebook targeting on canonical output roots by default", () => {
    const output = visible(document.createElement("div"));
    output.id = "output-cell-1";
    const mark = document.createElement("span");
    output.append(mark);
    document.body.append(output);

    const target = targetFromElement(mark, null, marimoSurface);

    expect(target?.target).toEqual({
      kind: "notebook",
      cellIds: ["cell-1"],
      documentId: documentIdentity(document),
      documentPath: "/",
    });
    expect(target?.element).toBe(output);
  });

  test("a target with text is the element of its output that shows the text", () => {
    const output = visible(document.createElement("div"));
    output.id = "output-cell-1";
    output.innerHTML =
      "<table><tbody><tr><td>East</td><td>435</td><td>480</td></tr>" +
      "<tr><td><div>West</div></td><td>303</td><td>114</td></tr></tbody></table>";
    document.body.append(output);
    output.querySelectorAll<HTMLElement>("table, tbody, tr, td, div").forEach(visible);

    expect(textTarget("West")?.element).toBe(output.querySelector("div"));
    expect(textTarget("West 114")?.element).toBe(output.querySelectorAll("tr")[1]);
    expect(textTarget("114 West")?.element).toBe(output.querySelectorAll("tr")[1]);
    expect(textTarget("East 114")?.element).toBeUndefined();
    expect(textTarget("west 114")?.element).toBe(output.querySelectorAll("tr")[1]);
  });

  test("finds text inside a widget's open shadow root", () => {
    const output = visible(document.createElement("div"));
    output.id = "output-cell-1";
    const widget = visible(document.createElement("div"));
    const step = visible(document.createElement("span"));
    step.textContent = "Checkout";
    widget.attachShadow({ mode: "open" }).append(step);
    output.append(widget);
    document.body.append(output);
    const target = { kind: "notebook" as const, cellIds: ["cell-1"], text: "Checkout" };

    expect(getTargetSurface(document, target, null, marimoSurface)?.element).toBe(step);
  });

  test("text its output shows in several places or nowhere finds no element", () => {
    const output = visible(document.createElement("div"));
    output.id = "output-cell-1";
    output.innerHTML = "<p>West fell</p><p>West again</p>";
    document.body.append(output);
    output.querySelectorAll("p").forEach((element) => visible(element));

    expect(textTarget("West")).toBeNull();
    expect(textTarget("North")).toBeNull();
    expect(textTarget("West again")?.element).toBe(output.querySelectorAll("p")[1]);
  });

  test("targets on a hidden output share one walk of the page", () => {
    const output = visible(document.createElement("div"));
    output.dataset.marimoLensOutputCellId = "revenue";
    output.innerHTML = "<p>West 114</p>";
    output.style.display = "none";
    document.body.append(output);
    const whole = { kind: "notebook" as const, cellIds: ["revenue"] };
    const text = { ...whole, text: "West 114" };
    const walk = vi.spyOn(document, "createTreeWalker");
    const walks = (targets: Array<typeof whole>) => {
      walk.mockClear();
      expect(resolveTargetSurfaces(document, targets, null, marimoSurface)).toEqual(
        targets.map(() => null),
      );
      return walk.mock.calls.length;
    };

    expect(walks([whole, text, whole, text, whole])).toBe(walks([whole]));
  });

  test("a region that declares its own sources stays a DOM target inside an output", () => {
    const output = visible(document.createElement("div"));
    output.id = "output-cell-1";
    output.innerHTML =
      '<section id="metric" data-marimo-lens-target data-marimo-lens-label="Metric">' +
      '<span hidden data-marimo-lens-cell-id="cell-2"></span></section>';
    document.body.append(output);
    const region = visible(output.querySelector("section")!);

    expect(targetFromElement(region, null, marimoSurface)?.target).toMatchObject({
      kind: "dom",
      cellIds: ["cell-2"],
      domSelector: "#metric",
    });
  });

  test("a cell's code is a code target, with or without an output beside it", () => {
    const { cell, editor } = codeCellFixture("rates", "import polars as pl\nrate = 0.07");
    const line = cell.querySelector(".cm-line")!;
    const code = targetFromElement(line, null, marimoSurface)!;

    expect(code.target).toEqual({
      kind: "code",
      cellIds: ["rates"],
      documentId: documentIdentity(document),
      documentPath: "/",
    });
    expect(code.element).toBe(editor);
    expect(
      listTargetSurfaces(document, null, marimoSurface).map(({ target }) => target.kind),
    ).toEqual(["code"]);

    const output = visible(document.createElement("div"));
    output.id = "output-rates";
    cell.append(output);

    expect(targetFromElement(line, null, marimoSurface)?.target.kind).toBe("code");
    expect(targetFromElement(output, null, marimoSurface)?.target.kind).toBe("notebook");
    expect(listTargetSurfaces(document, null, marimoSurface).map(({ element }) => element)).toEqual(
      [editor, output],
    );
  });

  test("resolves a code target in the document that owns its editor", () => {
    const frame = document.createElement("iframe");
    document.body.append(frame);
    const ownerDocument = frame.contentDocument!;
    const { editor } = codeCellFixture("rates", "rate = 0.07", { ownerDocument });

    expect(targetFromElement(editor, null, marimoSurface)?.target).toMatchObject({
      kind: "code",
      cellIds: ["rates"],
      documentId: documentIdentity(ownerDocument),
    });
  });

  test("a code target's lines follow the code, and a target whose lines are gone shows nowhere", () => {
    const { setCode } = codeCellFixture("net", "sales = load()\nnet = sales.sum()\nnet");
    const target = {
      kind: "code" as const,
      cellIds: ["net"],
      lines: { start: 2, end: 2, text: "net = sales.sum()" },
      documentId: documentIdentity(document),
      documentPath: "/",
    };
    const regionTop = () => getTargetSurface(document, target, null, marimoSurface)?.region?.y;

    const before = regionTop()!;
    setCode("# Net sales\nsales = load()\nnet = sales.sum()\nnet");
    const after = regionTop()!;
    setCode("sales = load()\nprint(sales)\nnet");

    expect(before).toBeCloseTo(1 / 3);
    expect(after).toBeCloseTo(2 / 4);
    expect(getTargetSurface(document, target, null, marimoSurface)).toBeNull();
  });

  test("an agent's mark on a cell without output still shows over the cell", () => {
    const { cell } = codeCellFixture("rates", "rate = 0.07");

    expect(
      getTargetSurface(document, { kind: "notebook", cellIds: ["rates"] }, null, marimoSurface)
        ?.element,
    ).toBe(cell);
  });

  test.each([
    {
      cell: "whose output root has no box",
      mount: () => {
        document.body.innerHTML =
          '<div id="output-slide" style="display:contents"></div><div data-cell-id="slide"><div class="cm-line">chart</div></div>';
        return { code: document, outputs: [] };
      },
    },
    {
      cell: "whose output renders in an open shadow root",
      mount: () => {
        document.body.innerHTML =
          '<div data-cell-id="chart"><div class="cm-line">chart</div><div id="host"></div></div>';
        const output = visible(document.createElement("div"));
        output.id = "output-chart";
        document.getElementById("host")!.attachShadow({ mode: "open" }).append(output);
        return { code: document, outputs: [output] };
      },
    },
    {
      cell: "in an open shadow root without output",
      mount: () => {
        const host = document.createElement("div");
        const shadow = host.attachShadow({ mode: "open" });
        shadow.innerHTML =
          '<div data-cell-id="shadow"><div class="cm-line">rate = 0.07</div></div>';
        document.body.append(host);
        return { code: shadow, outputs: [] };
      },
    },
    {
      cell: "that renders Lens",
      mount: () => {
        document.body.innerHTML =
          '<div data-cell-id="lens"><div class="cm-line">lens</div><div id="output-lens"><span></span></div></div>';
        visible(document.getElementById("output-lens")!);
        releases.push(
          registerLensHostOutput(document.querySelector("#output-lens span")!, marimoSurface),
        );
        return { code: document, outputs: [] };
      },
    },
  ])("keeps the code of a cell $cell unselectable", ({ mount }) => {
    const { code, outputs } = mount();
    const line = code.querySelector(".cm-line")!;
    visible(line.closest<HTMLElement>("[data-cell-id]")!);

    expect(targetFromElement(line, null, marimoSurface)).toBeNull();
    expect(listTargetSurfaces(document, null, marimoSurface).map(({ element }) => element)).toEqual(
      outputs,
    );
  });

  test("a cell with a configured output root elsewhere lists one surface", () => {
    document.body.innerHTML =
      '<div id="cell-chart" data-cell-id="chart"><div class="cm-line">chart</div></div>' +
      '<section id="custom" data-marimo-lens-output-cell-id="chart">Chart</section>';
    visible(document.getElementById("cell-chart")!);
    const custom = visible(document.getElementById("custom")!);

    expect(listTargetSurfaces(document, null, pageSurface).map(({ element }) => element)).toEqual([
      custom,
    ]);
  });

  test("lists notebook outputs mounted in an open shadow root", () => {
    const host = document.createElement("div");
    const shadow = host.attachShadow({ mode: "open" });
    const output = visible(document.createElement("div"));
    output.id = "output-shadow-cell";
    shadow.append(output);
    document.body.append(host);

    expect(listTargetSurfaces(document, null, marimoSurface).map(({ target }) => target)).toEqual([
      {
        kind: "notebook",
        cellIds: ["shadow-cell"],
        documentId: documentIdentity(document),
        documentPath: "/",
      },
    ]);
  });

  test("configured roots outrank notebook outputs across open shadow trees", () => {
    const section = visible(document.createElement("section"));
    section.dataset.feedbackTarget = "";
    const host = document.createElement("div");
    const shadow = host.attachShadow({ mode: "open" });
    const output = visible(document.createElement("div"));
    output.id = "output-shadow-cell";
    shadow.append(output);
    section.append(host);
    document.body.append(section);
    const selector = "[data-feedback-target]";

    expect(targetFromElement(output, selector, marimoSurface)?.target.kind).toBe("dom");
    expect(
      listTargetSurfaces(document, selector, marimoSurface).map(({ target }) => target.kind),
    ).toEqual(["dom"]);
  });

  test("prefers a configured root over its nested notebook renderer", () => {
    const host = visible(document.createElement("section"));
    host.id = "summary-host";
    host.dataset.feedbackTarget = "";
    host.dataset.marimoLensCellId = "producer-cell";
    const synthetic = visible(document.createElement("div"));
    synthetic.id = "output-synthetic-cell";
    const mark = document.createElement("span");
    synthetic.append(mark);
    host.append(synthetic);
    document.body.append(host);

    const selector = null;
    const target = targetFromElement(mark, selector, marimoSurface);

    expect(target?.target).toEqual({
      kind: "dom",
      sources: [{ cellId: "producer-cell", selector: null }],
      cellIds: ["producer-cell"],
      documentId: documentIdentity(document),
      documentPath: "/",
      domSelector: "#summary-host",
    });
    expect(target?.element).toBe(host);
    expect(listTargetSurfaces(document, selector, marimoSurface)).toHaveLength(1);
  });

  test("excludes a configured root that renders Lens", () => {
    const host = visible(document.createElement("section"));
    host.dataset.feedbackTarget = "";
    const output = visible(document.createElement("div"));
    output.id = "output-lens-cell";
    const marker = document.createElement("span");
    output.append(marker);
    host.append(output);
    document.body.append(host);
    const release = registerLensHostOutput(marker, marimoSurface);

    expect(listTargetSurfaces(document, "[data-feedback-target]", marimoSurface)).toEqual([]);
    release();
  });

  test("infers producing cells from generic runtime metadata", () => {
    const section = visible(document.createElement("section"));
    section.id = "forecast-summary";
    section.dataset.feedbackTarget = "";
    const heading = document.createElement("h2");
    const total = document.createElement("strong");
    total.dataset.marimoLensCellId = "report-cell";
    const chart = document.createElement("div");
    chart.dataset.marimoLensCellId = "chart-cell";
    section.append(heading, total, chart);
    document.body.append(section);

    const target = targetFromElement(heading, "[data-feedback-target]", marimoSurface);

    expect(target?.target).toEqual({
      kind: "dom",
      sources: [
        { cellId: "chart-cell", selector: null },
        { cellId: "report-cell", selector: null },
      ],
      cellIds: ["chart-cell", "report-cell"],
      documentId: documentIdentity(document),
      documentPath: "/",
      domSelector: "#forecast-summary",
    });
  });

  test("treats inferred producer identity as a set", () => {
    const section = visible(document.createElement("section"));
    section.id = "forecast-summary";
    section.dataset.feedbackTarget = "";
    const first = document.createElement("span");
    first.dataset.marimoLensCellId = "cell-a";
    const second = document.createElement("span");
    second.dataset.marimoLensCellId = "cell-b";
    section.append(first, second);
    document.body.append(section);
    const selector = "[data-feedback-target]";
    const target = targetFromElement(section, selector, marimoSurface)!.target;

    section.prepend(second);

    expect(getTargetSurface(document, target, selector, marimoSurface)?.element).toBe(section);
  });

  test("detaches when eligibility or producer identity changes", () => {
    const section = visible(document.createElement("section"));
    section.id = "forecast-summary";
    section.dataset.feedbackTarget = "";
    section.dataset.marimoLensCellId = "report-cell";
    document.body.append(section);
    const selector = "[data-feedback-target]";
    const target = targetFromElement(section, selector, marimoSurface)!.target;

    expect(getTargetSurface(document, target, selector, marimoSurface)?.element).toBe(section);
    section.dataset.marimoLensCellId = "next-cell";
    expect(getTargetSurface(document, target, selector, marimoSurface)).toBeNull();
    section.dataset.marimoLensCellId = "report-cell";
    delete section.dataset.feedbackTarget;
    delete section.dataset.marimoLensCellId;
    expect(getTargetSurface(document, target, selector, marimoSurface)).toBeNull();
  });

  test("keeps a cell host's selection through a rerun and a restart until it shows another cell", () => {
    const host = visible(document.createElement("marimo-cell"));
    host.innerHTML = "<div data-marimo-cell-output><p>Rows 12</p></div>";
    showCell(host, "Hbol");
    document.body.append(host);
    const picked = targetFromElement(host.querySelector("p"), null, pageSurface)!.target;
    const shown = () => getTargetSurface(document, picked, null, pageSurface)?.element ?? null;
    expect(pageElements()).toEqual([host]);

    // A rerun shows the last output while the cell is busy, and its marks stay.
    host.setAttribute("aria-busy", "true");
    expect(shown()).toBe(host);
    expect(pageElements()).toEqual([]);
    expect(targetFromElement(host, null, pageSurface)).toBeNull();
    // A restarted runtime empties the host, which names no cell while it loads.
    showCell(host, null);
    expect(shown()).toBeNull();
    showCell(host, "Hbol");
    host.removeAttribute("aria-busy");
    expect(shown()).toBe(host);
    showCell(host, "MJUe");
    expect(shown()).toBeNull();
  });

  test.each([
    ["names the cell as its source", 'data-marimo-lens-cell-id="chart"'],
    ["names a value of the cell", 'data-marimo-lens-cell-id="chart" data-marimo-lens-selector="x"'],
    ["is declared a target", 'data-marimo-lens-target data-marimo-lens-cell-id="chart"'],
    ["lists inputs", 'data-marimo-lens-inputs="revenue"'],
    ["matches dom_selector", 'class="card"'],
  ])("an element that shows a cell's output is that output when it also %s", (_case, extra) => {
    for (const [surface, output] of [
      [pageSurface, 'data-marimo-lens-output-cell-id="chart"'],
      [marimoSurface, 'id="output-chart"'],
    ] as const) {
      const markup =
        '<i id="revenue" hidden data-marimo-lens-cell-id="chart"></i>' +
        `<div data-shown ${output} ${extra}><p>North 40</p></div>`;
      const before = page(markup);
      const picked = targetFromElement(before.querySelector("p"), ".card", surface)!;

      expect(picked.target).toEqual({
        kind: "notebook",
        cellIds: ["chart"],
        documentId: documentIdentity(before),
        documentPath: documentPath(before),
      });
      expect(picked.element).toBe(before.querySelector("[data-shown]"));
      expect(listTargetSurfaces(before, ".card", surface)).toEqual([picked]);

      const after = page(markup);
      expect(getTargetSurface(after, picked.target, ".card", surface)?.element).toBe(
        after.querySelector("[data-shown]"),
      );
    }
  });

  test("a target with text finds its element in a page's copy of the output", () => {
    document.body.innerHTML =
      '<div data-marimo-lens-output-cell-id="chart" data-marimo-lens-cell-id="chart">' +
      "<p>North 40</p><p>South 12</p></div>";
    document.querySelectorAll<HTMLElement>("div, p").forEach(visible);
    const target = { kind: "notebook" as const, cellIds: ["chart"], text: "South 12" };

    expect(getTargetSurface(document, target, null, pageSurface)?.element).toBe(
      document.querySelectorAll("p")[1],
    );
  });

  test("a region reads an element that shows a cell's output as that whole cell", () => {
    const loaded = page(
      '<div id="monthly" data-marimo-lens-output-cell-id="chart">Revenue</div>' +
        '<article id="linked" data-marimo-lens-inputs="monthly"></article>' +
        '<section id="around" data-marimo-lens-target>' +
        '<div data-marimo-lens-output-cell-id="table"></div></section>',
    );
    const sources = (id: string) =>
      targetFromElement(loaded.getElementById(id), null, pageSurface)?.target;

    expect(sources("linked")).toMatchObject({ sources: [{ cellId: "chart", selector: null }] });
    expect(sources("around")).toMatchObject({ sources: [{ cellId: "table", selector: null }] });
  });

  test("rebinds a rebuilt render region by its ID while its reads keep their producers", () => {
    const host = visible(document.createElement("marimo-output"));
    host.setAttribute("render", "report");
    document.body.append(host);
    const regionShowing = renderRegions(host, "Hbol", 1);
    const region = targetFromElement(regionShowing, null, pageSurface)!.target;
    const whole = targetFromElement(host, null, pageSurface)!.target;
    expect(region).toMatchObject({
      sources: [{ cellId: "Hbol", selector: "summary.rooms" }],
      domSelector: "#marimo-render-region-1-0-0",
    });

    const rebuilt = renderRegions(host, "Hbol", 2);
    expect(getTargetSurface(document, region, null, pageSurface)?.element).toBe(rebuilt);
    expect(getTargetSurface(document, whole, null, pageSurface)?.element).toBe(host);
    renderRegions(host, "MJUe", 3);
    expect(getTargetSurface(document, region, null, pageSurface)).toBeNull();
    expect(getTargetSurface(document, whole, null, pageSurface)).toBeNull();
  });

  test("rejects an invalid configured DOM selector", () => {
    expect(() => validateTargetSelector(document, "[")).toThrow("Lens dom_selector is invalid");
    expect(
      getTargetSurface(
        document,
        {
          kind: "dom",
          sources: [],
          cellIds: [],
          documentId: documentIdentity(document),
          documentPath: "/",
          domSelector: "[",
        },
        "*",
        marimoSurface,
      ),
    ).toBeNull();
  });

  describe("after the page that made a target reloads", () => {
    const REVENUE =
      '<section id="revenue" data-marimo-lens-target data-marimo-lens-cell-id="chart"></section>';

    test("an element with an authored ID attaches to the one element with its sources", () => {
      const before = page(REVENUE);
      const { target } = targetFromElement(before.querySelector("#revenue"), null, pageSurface)!;

      const after = page(REVENUE);
      const attached = getTargetSurface(after, target, null, pageSurface);

      expect(attached?.element).toBe(after.querySelector("#revenue"));
      expect(attached?.target).toEqual({ ...target, documentId: documentIdentity(after) });
      for (const changed of [REVENUE.replace("chart", "table"), REVENUE + REVENUE]) {
        expect(getTargetSurface(page(changed), target, null, pageSurface)).toBeNull();
      }
    });

    test("an element Lens gave a locator attaches to nothing, copied markup included", () => {
      const before = page(REVENUE.replace('id="revenue" ', ""));
      const { target } = targetFromElement(before.querySelector("section"), null, pageSurface)!;
      expect(getTargetSurface(before, target, null, pageSurface)).not.toBeNull();

      const after = page(before.body.innerHTML);

      expect(getTargetSurface(after, target, null, pageSurface)).toBeNull();
    });

    test("a cell attaches wherever it renders", () => {
      const cell = '<div data-marimo-lens-output-cell-id="chart">Revenue</div>';
      const before = page(cell);
      const { target } = targetFromElement(before.querySelector("div"), null, pageSurface)!;

      const after = page(cell);

      expect(target.kind).toBe("notebook");
      expect(getTargetSurface(after, target, null, pageSurface)?.element).toBe(
        after.querySelector("div"),
      );
      expect(getTargetSurface(page(""), target, null, pageSurface)).toBeNull();
    });
  });

  test("finds a notebook target that names no document in every document", () => {
    const output = visible(document.createElement("div"));
    output.id = "output-cell-1";
    document.body.append(output);
    const frame = document.createElement("iframe");
    document.body.append(frame);
    const everywhere = { kind: "notebook" as const, cellIds: ["cell-1"] };

    expect(targetBelongsToDocument(everywhere, document)).toBe(true);
    expect(targetBelongsToDocument(everywhere, frame.contentDocument!)).toBe(true);
    expect(getTargetSurface(document, everywhere, null, marimoSurface)?.element).toBe(output);
  });

  test("creates a stable document identity when randomUUID is unavailable", () => {
    const frame = document.createElement("iframe");
    document.body.append(frame);
    const ownerDocument = frame.contentDocument!;
    const ownerWindow = frame.contentWindow!;
    Object.defineProperty(ownerWindow.crypto, "randomUUID", {
      configurable: true,
      value: undefined,
    });
    const section = visible(ownerDocument.createElement("section"));
    section.dataset.feedbackTarget = "";
    ownerDocument.body.append(section);

    const surface = targetFromElement(section, "[data-feedback-target]", marimoSurface);

    expect(surface?.element).toBe(section);
    expect(documentIdentity(ownerDocument)).toBe(surface?.target.documentId);
  });

  test("preserves unkeyed attention across moves but not element replacement", () => {
    const parent = visible(document.createElement("section"));
    parent.dataset.feedbackTarget = "";
    document.body.append(parent);
    const target = targetFromElement(parent, "[data-feedback-target]", marimoSurface)!.target;
    const container = document.createElement("article");
    document.body.append(container);
    container.append(parent);
    expect(
      getTargetSurface(document, target, "[data-feedback-target]", marimoSurface)?.element,
    ).toBe(parent);
    const replacement = visible(document.createElement("div"));
    for (const attribute of parent.attributes) {
      replacement.setAttribute(attribute.name, attribute.value);
    }
    parent.replaceWith(replacement);
    expect(getTargetSurface(document, target, "[data-feedback-target]", marimoSurface)).toBeNull();
  });

  test("assigns an element lifetime locator when an element ID is too long", () => {
    const section = visible(document.createElement("section"));
    section.id = "x".repeat(1025);
    section.dataset.feedbackTarget = "";
    document.body.append(section);

    const target = targetFromElement(section, "[data-feedback-target]", marimoSurface);

    expect(target?.target.kind).toBe("dom");
    expect(
      getTargetSurface(document, target!.target, "[data-feedback-target]", marimoSurface)?.element,
    ).toBe(section);
  });

  test.each([
    {
      bound: "producer list",
      exceed: (section: HTMLElement) => {
        for (let index = 0; index < 65; index += 1) {
          const producer = document.createElement("span");
          producer.dataset.marimoLensCellId = `cell-${index}`;
          section.append(producer);
        }
      },
    },
    {
      bound: "producer ID",
      exceed: (section: HTMLElement) => {
        section.dataset.marimoLensCellId = "x".repeat(129);
      },
    },
    {
      bound: "document path",
      exceed: () => {
        const originalPath = window.location.pathname;
        window.history.replaceState(null, "", `/${"x".repeat(1025)}`);
        releases.push(() => window.history.replaceState(null, "", originalPath));
      },
    },
  ])("skips roots whose $bound exceeds its protocol bound", ({ exceed }) => {
    const section = visible(document.createElement("section"));
    section.dataset.feedbackTarget = "";
    exceed(section);
    document.body.append(section);

    expect(targetFromElement(section, "[data-feedback-target]", marimoSurface)).toBeNull();
    expect(listTargetSurfaces(document, "[data-feedback-target]", marimoSurface)).toEqual([]);
  });
});

function visible<T extends HTMLElement>(element: T): T {
  element.getBoundingClientRect = () => new DOMRect(0, 0, 400, 200);
  return element;
}

/** A page load of its own that shows `markup`, at the path every such page shares. */
function page(markup: string): Document {
  const frame = document.createElement("iframe");
  document.body.append(frame);
  const loaded = frame.contentDocument!;
  loaded.body.innerHTML = markup;
  loaded.body.querySelectorAll<HTMLElement>("*").forEach(visible);
  return loaded;
}

/** Name `cellId` on a host of its output, or nothing while the host shows nothing. */
function showCell(host: HTMLElement, cellId: string | null) {
  if (cellId === null) {
    host.removeAttribute("data-marimo-lens-output-cell-id");
  } else {
    host.setAttribute("data-marimo-lens-output-cell-id", cellId);
  }
}

/**
 * Rebuild a render host's regions as Studio does after a render: fresh hidden
 * source hosts for the whole file, and a region box named by what it shows
 * with its reads inside it.
 */
function renderRegions(host: HTMLElement, cellId: string, render: number): HTMLElement {
  host.replaceChildren();
  const source = cellInput(`marimo-render-source-${render}`, cellId, "summary");
  source.hidden = true;
  host.setAttribute("data-marimo-lens-inputs", source.id);
  const layer = document.createElement("div");
  layer.setAttribute("aria-hidden", "true");
  const region = visible(document.createElement("div"));
  region.id = "marimo-render-region-1-0-0";
  region.dataset.marimoLensTarget = "";
  const read = document.createElement("span");
  read.hidden = true;
  read.dataset.marimoLensCellId = cellId;
  read.dataset.marimoLensSelector = "summary.rooms";
  region.append(read);
  layer.append(region);
  host.append(source, layer);
  return region;
}

function pageElements() {
  return listTargetSurfaces(document, null, pageSurface).map(({ element }) => element);
}

function articleTargets() {
  return listTargetSurfaces(document, "article", marimoSurface);
}

function cellInput(id: string, cell: string, target: string) {
  const host = document.createElement("span");
  host.id = id;
  host.dataset.marimoLensCellId = cell;
  host.dataset.marimoLensSelector = target;
  return host;
}

function textTarget(text: string) {
  return getTargetSurface(
    document,
    { kind: "notebook", cellIds: ["cell-1"], text },
    null,
    marimoSurface,
  );
}
