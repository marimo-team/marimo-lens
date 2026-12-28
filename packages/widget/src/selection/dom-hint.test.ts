import { describe, expect, test } from "vite-plus/test";

import { collectDomHint, elementUnder, selectedElement } from "@/selection/dom-hint";

// An output 400x100 with a table: a heading row and the rows East and West.
function regionTable() {
  const output = document.createElement("div");
  output.innerHTML =
    "<table><thead><tr><th>region</th><th>q4</th></tr></thead><tbody>" +
    "<tr><td>East</td><td>480</td></tr><tr><td>West</td><td><div>114</div></td></tr>" +
    "</tbody></table>";
  output.getBoundingClientRect = () => new DOMRect(0, 0, 400, 100);
  const rows = output.querySelectorAll("tr");
  rows.forEach((row, index) => {
    row.getBoundingClientRect = () => new DOMRect(0, index * 30, 400, 30);
    Array.from(row.children).forEach((cell, column) => {
      cell.getBoundingClientRect = () => new DOMRect(column * 200, index * 30, 200, 30);
    });
  });
  const value = output.querySelector("div")!;
  value.getBoundingClientRect = () => new DOMRect(200, 60, 200, 30);
  document.body.append(output);
  return { output, westRow: rows[2], value };
}

describe("generic DOM hints", () => {
  test("names the row and column of the table cell a point is on", () => {
    const { output, value } = regionTable();

    expect(collectDomHint(value, output)).toMatchObject({
      text: "114",
      context: "West 114",
      column: "q4",
    });
  });

  test("names the card a value sits on and the step a bar belongs to", () => {
    const output = document.createElement("div");
    output.innerHTML =
      '<div class="cards"><div class="card"><h3>Revenue</h3><div><b>$1.8M</b><p>-3%</p></div></div>' +
      '<div class="card"><h3>Refunds</h3><div><b>61k</b><p>+7%</p></div></div></div>' +
      '<div class="steps"><div><span>Cart</span><i></i><span>6,400</span></div>' +
      "<div><span>Checkout</span><i></i><span>2,900</span></div></div>";
    output.getBoundingClientRect = () => new DOMRect(0, 0, 400, 100);
    const [, refunds] = output.querySelectorAll("b");
    const [, checkoutBar] = output.querySelectorAll("i");

    expect(collectDomHint(refunds, output).context).toBe("Refunds 61k +7%");
    expect(collectDomHint(checkoutBar, output).context).toBe("Checkout 2,900");
  });

  test("describes the row a region is drawn around, not the cell at its center", () => {
    const { output, westRow, value } = regionTable();
    const region = { kind: "rect", x: 0, y: 0.6, width: 1, height: 0.3 } as const;

    expect(selectedElement(value, output, region)).toBe(westRow);
    expect(selectedElement(value, output, { kind: "point", x: 0.75, y: 0.75 })).toBe(value);
  });

  test("finds the smallest element under a point while the output is off screen", () => {
    const output = document.createElement("div");
    const chart = document.createElement("svg");
    const label = document.createElement("text");
    label.textContent = "swe-agent-llama-405b";
    chart.append(label);
    output.append(chart);
    // Below the fold: hit testing at these coordinates would find nothing.
    output.getBoundingClientRect = () => new DOMRect(0, 2000, 800, 300);
    chart.getBoundingClientRect = () => new DOMRect(20, 2000, 700, 300);
    label.getBoundingClientRect = () => new DOMRect(40, 2060, 160, 14);

    expect(elementUnder(output, { x: 100, y: 2066 })).toBe(label);
    expect(elementUnder(output, { x: 600, y: 2200 })).toBe(chart);
    expect(elementUnder(output, { x: 900, y: 2200 })).toBeNull();
  });

  test("collects bounded accessible evidence with a generic path", () => {
    const output = document.createElement("div");
    const wrapper = document.createElement("section");
    const button = document.createElement("button");
    button.className = "library-private generated-9281";
    button.setAttribute("role", "switch");
    button.setAttribute("aria-label", "Toggle forecast");
    button.textContent = `Forecast ${"detail ".repeat(80)}`;
    wrapper.append(button);
    output.append(wrapper);
    Object.defineProperties(output, {
      scrollWidth: { configurable: true, value: 400 },
      scrollHeight: { configurable: true, value: 200 },
    });
    output.getBoundingClientRect = () => new DOMRect(10, 20, 400, 200);
    button.getBoundingClientRect = () => new DOMRect(110, 70, 100, 40);

    const hint = collectDomHint(button, output);

    expect(hint).toMatchObject({
      tag: "button",
      role: "switch",
      ariaLabel: "Toggle forecast",
      path: "section > button",
      bounds: { x: 0.25, y: 0.25, width: 0.25, height: 0.2 },
    });
  });

  test("records open shadow boundaries generically", () => {
    const output = document.createElement("div");
    const host = document.createElement("div");
    const shadow = host.attachShadow({ mode: "open" });
    const mark = document.createElement("svg");
    shadow.append(mark);
    output.append(host);
    output.getBoundingClientRect = () => new DOMRect(0, 0, 100, 100);
    mark.getBoundingClientRect = () => new DOMRect(10, 10, 50, 50);

    expect(collectDomHint(mark, output).path).toContain("::shadow");
  });

  test("collects readable labels from styled output", () => {
    const output = document.createElement("div");
    const legend = document.createElement("div");
    legend.className = "plot-swatches";
    legend.innerHTML = [
      "<style>:where(.plot-swatches) { display: flex; }</style>",
      "<span>Public</span> ",
      "<span>Private</span>",
    ].join("");
    output.append(legend);
    output.getBoundingClientRect = () => new DOMRect(0, 0, 400, 200);
    legend.getBoundingClientRect = () => new DOMRect(0, 0, 200, 40);

    expect(collectDomHint(legend, output).text).toBe("Public Private");
  });

  test("does not split emoji at UTF-16 evidence limits", () => {
    const output = document.createElement("div");
    const button = document.createElement("button");
    button.setAttribute("aria-label", `${"a".repeat(159)}😀`);
    button.textContent = `${"b".repeat(239)}😀`;
    output.append(button);
    output.getBoundingClientRect = () => new DOMRect(0, 0, 400, 200);
    button.getBoundingClientRect = () => new DOMRect(0, 0, 100, 40);

    const hint = collectDomHint(button, output);

    expect(hint.ariaLabel).toBe("a".repeat(159));
    expect(hint.text).toBe("b".repeat(239));
  });
});
