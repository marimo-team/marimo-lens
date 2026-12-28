import { afterEach, describe, expect, test } from "vite-plus/test";

import { partIdentity } from "@/notebook/part-identity";

afterEach(() => {
  document.body.replaceChildren();
});

function root(html: string): HTMLElement {
  const output = document.createElement("div");
  output.innerHTML = html;
  document.body.append(output);
  return output;
}

describe("part identity", () => {
  test("names the nearest authored part around the element under the mark", () => {
    const output = root(`
      <section data-marimo-lens-part="report">
        <figure data-marimo-lens-part="revenue-chart"><canvas></canvas></figure>
        <h2>Revenue</h2>
      </section>`);

    expect(partIdentity(output.querySelector("canvas")!, output)).toEqual({
      part: "revenue-chart",
    });
    expect(partIdentity(output.querySelector("h2")!, output)).toEqual({ part: "report" });
  });

  test("names the target itself when its root carries the part", () => {
    const output = root("<canvas></canvas>");
    output.setAttribute("data-marimo-lens-part", " revenue-chart ");

    expect(partIdentity(output.querySelector("canvas")!, output)).toEqual({
      part: "revenue-chart",
    });
  });

  test("ignores identities outside the target root", () => {
    const page = root('<div class="target"><canvas></canvas></div>');
    page.setAttribute("data-marimo-lens-output", "page");
    page.setAttribute("data-marimo-lens-part", "page");
    const target = page.querySelector<HTMLElement>(".target")!;

    expect(partIdentity(target.querySelector("canvas")!, target)).toEqual({});
    expect(partIdentity(page, target)).toEqual({});
  });

  test.each([
    ["a blank value", "   "],
    ["an over-long value", "p".repeat(129)],
  ])("%s names no part and hides the enclosing one", (_name, value) => {
    const output = root(`<div data-marimo-lens-part="report"><span>Total</span></div>`);
    const span = output.querySelector("span")!;
    span.setAttribute("data-marimo-lens-part", value);

    expect(partIdentity(span, output)).toEqual({});
  });

  test("crosses an open shadow root to the part around its host", () => {
    const output = root('<div data-marimo-lens-part="widget-chart"></div>');
    const host = output.firstElementChild!;
    const canvas = document.createElement("canvas");
    host.attachShadow({ mode: "open" }).append(canvas);

    expect(partIdentity(canvas, output)).toEqual({ part: "widget-chart" });
  });

  test("scopes one part ID to each of two outputs of a cell", () => {
    const output = root(`
      <figure data-marimo-lens-output="revenue"><rect data-marimo-lens-part="2012"></rect></figure>
      <figure data-marimo-lens-output="cost"><rect data-marimo-lens-part="2012"></rect></figure>`);
    const [revenue, cost] = output.querySelectorAll("rect");

    expect(partIdentity(revenue, output)).toEqual({ output: "revenue", part: "2012" });
    expect(partIdentity(cost, output)).toEqual({ output: "cost", part: "2012" });
  });

  test("names the whole output when no part inside it is named", () => {
    const output = root(`
      <section data-marimo-lens-part="dashboard">
        <figure data-marimo-lens-output="revenue"><canvas></canvas></figure>
      </section>`);

    expect(partIdentity(output.querySelector("canvas")!, output)).toEqual({ output: "revenue" });
  });

  test("an element can name both its output and its part", () => {
    const output = root(
      '<figure data-marimo-lens-output="revenue" data-marimo-lens-part="bars"></figure>',
    );

    expect(partIdentity(output.querySelector("figure")!, output)).toEqual({
      output: "revenue",
      part: "bars",
    });
  });

  test("a malformed output names neither the output nor the part inside it", () => {
    const output = root(`
      <div data-marimo-lens-output="report">
        <figure data-marimo-lens-output="  "><rect data-marimo-lens-part="2012"></rect></figure>
      </div>`);

    expect(partIdentity(output.querySelector("rect")!, output)).toEqual({});
  });
});
