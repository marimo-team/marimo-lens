import { afterEach, describe, expect, test, vi } from "vite-plus/test";

import { elementsShowing, elementsWithText, itemText, shownText } from "@/notebook/output-text";

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

describe("the text an element shows", () => {
  test("leaves out a closed menu and hidden elements", () => {
    const chart = output(`<canvas></canvas>
      <details><summary>Menu</summary><div><a>Save as SVG</a> <a>Save as PNG</a></div></details>
      <span hidden>hidden</span><span style="display:none">gone</span>
      <span style="visibility:hidden">unseen <b style="visibility:visible">seen</b></span>`);
    expect(shownText(chart)).toBe("Menu seen");
    chart.querySelector("details")!.open = true;
    expect(shownText(chart)).toBe("Menu Save as SVG Save as PNG seen");
  });

  test("leaves out hidden parts of an open shadow tree", () => {
    const host = output("<div></div>").firstElementChild!;
    host.attachShadow({ mode: "open" }).innerHTML = "<p>114</p><p hidden>Export</p>";
    expect(shownText(host)).toBe("114");
  });

  test("reads no further than the limit asked for", () => {
    const table = output(`<ul>${"<li><b>West</b><i>114</i></li>".repeat(2000)}</ul>`);
    const checks = vi.spyOn(Element.prototype, "checkVisibility");
    const cell = table.querySelector("b")!;
    expect(itemText(cell, table, 4000)).toBe("West 114");
    expect(checks.mock.calls.length).toBeLessThan(50);
  });
});

test("a mark names only text a person can see", () => {
  const chart = output("<details><summary>Menu</summary><a>Save as SVG</a></details><p>Sales</p>");
  expect(elementsShowing(chart, "Save as SVG")).toEqual([]);
});

test("a row recorded with text that shows only under the pointer is found again", () => {
  const table = output(
    "<table><tbody><tr><td>West</td><td>114</td><td hidden>Copy</td></tr></tbody></table>",
  );
  const row = table.querySelector("tr")!;
  expect(elementsWithText(table, "tr", "West 114")).toEqual([row]);
  expect(elementsWithText(table, "tr", "West 114 Copy")).toEqual([row]);
  expect(elementsWithText(table, "tr", "West 115")).toEqual([]);
});

function output(html: string): HTMLElement {
  const element = document.createElement("div");
  element.innerHTML = html;
  document.body.append(element);
  return element;
}
