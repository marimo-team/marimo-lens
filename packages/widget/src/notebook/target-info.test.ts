import { afterEach, expect, test } from "vite-plus/test";

import { marimoSurface } from "@/notebook/marimo-surface";
import { targetFromElement } from "@/notebook/selection-target";
import { targetInfo } from "@/notebook/target-info";
import { codeCellFixture } from "@/testing/fixtures";

afterEach(() => document.body.replaceChildren());

test("composed source labels respect the name and detail bounds", () => {
  document.body.innerHTML = `
    <span id="a" data-marimo-lens-cell-id="data" data-marimo-lens-label="${"a".repeat(200)}"
      data-marimo-lens-detail="${"c".repeat(300)}"></span>
    <span id="b" data-marimo-lens-cell-id="data" data-marimo-lens-label="${"b".repeat(200)}"
      data-marimo-lens-detail="${"d".repeat(300)}"></span>
    <section data-marimo-lens-inputs="a b"></section>
  `;
  const region = document.querySelector("section")!;
  region.getBoundingClientRect = () => new DOMRect(10, 10, 100, 100);
  const target = targetFromElement(region, "section", marimoSurface)!;
  expect(targetInfo(target, marimoSurface)).toEqual({
    label: `${"a".repeat(200)} · ${"b".repeat(53)}`,
    detail: `${"c".repeat(300)} · ${"d".repeat(209)}`,
  });
});

test.each([
  { name: "discount_rates", lines: undefined, label: "Code of discount_rates" },
  { name: "*net_by_store", lines: undefined, label: "Code of net_by_store" },
  { name: "_", lines: undefined, label: "Code of an unnamed cell" },
  {
    name: "discount_rates",
    lines: { start: 2, end: 3, text: "low = 0.03\nhigh = 0.09" },
    label: "Lines 2 to 3 of discount_rates",
  },
  {
    name: "discount_rates",
    lines: { start: 2, end: 2, text: "low = 0.03" },
    label: "Line 2 of discount_rates",
  },
])(
  "code in a cell marimo names $name with lines $lines is labeled $label",
  ({ name, lines, label }) => {
    codeCellFixture("rates", "rate = 0.07\nlow = 0.03\nhigh = 0.09", { name });
    const surface = targetFromElement(document.querySelector(".cm-line"), null, marimoSurface)!;
    const target = lines ? { ...surface.target, lines } : surface.target;

    expect(targetInfo({ target, element: surface.element }, marimoSurface)).toEqual({ label });
  },
);

test("a target is labeled by its cell's name over the controls inside its output", () => {
  document.body.innerHTML = `
    <div data-cell-id="vGiW" data-cell-name="network">
      <div id="output-vGiW">
        <div class="tree">
          <button aria-label="Collapse root"></button>
          <table><tbody><tr><td>children</td></tr></tbody></table>
        </div>
      </div>
    </div>
  `;
  const output = document.getElementById("output-vGiW")!;
  output.getBoundingClientRect = () => new DOMRect(0, 0, 400, 240);
  const target = targetFromElement(document.querySelector("td"), null, marimoSurface)!;

  expect(targetInfo(target, marimoSurface).label).toBe("network");
});

test("a target names the part of a media file it shows", () => {
  document.body.innerHTML = `
    <div id="square" data-marimo-lens-target data-marimo-lens-label="Square"
      data-marimo-lens-media='{"path":"animation.mp4","start":3.2,"end":4}'></div>
    <div id="chart" data-marimo-lens-target data-marimo-lens-label="Chart"
      data-marimo-lens-media='{"path":"report.pdf","page":0}'></div>
    <div id="table" data-marimo-lens-target data-marimo-lens-label="Table"
      data-marimo-lens-media='{"path":"report.pdf",'></div>
  `;

  expect(describeTarget("square")).toEqual({
    label: "Square",
    media: { path: "animation.mp4", start: 3.2, end: 4 },
  });
  // Media that breaks its rules or is not JSON is left out, and the label stays.
  expect(describeTarget("chart")).toEqual({ label: "Chart" });
  expect(describeTarget("table")).toEqual({ label: "Table" });
});

function describeTarget(id: string) {
  const element = document.getElementById(id)!;
  element.getBoundingClientRect = () => new DOMRect(0, 0, 100, 100);
  return targetInfo(targetFromElement(element, null, marimoSurface)!, marimoSurface);
}
