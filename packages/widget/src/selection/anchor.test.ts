import { describe, expect, test } from "vite-plus/test";

import {
  anchorToViewport,
  attachToNestedScroll,
  resizeRectAnchor,
  translateAnchor,
  visiblePart,
} from "@/selection/anchor";

function outputElement(): HTMLElement {
  const output = document.createElement("div");
  Object.defineProperties(output, {
    offsetWidth: { configurable: true, value: 200 },
    offsetHeight: { configurable: true, value: 150 },
    scrollWidth: { configurable: true, value: 400 },
    scrollHeight: { configurable: true, value: 300 },
    scrollLeft: { configurable: true, value: 40, writable: true },
    scrollTop: { configurable: true, value: 30, writable: true },
  });
  output.getBoundingClientRect = () => new DOMRect(100, 50, 200, 150);
  return output;
}

describe("selection anchor geometry", () => {
  test("maps normalized content coordinates through output scrolling", () => {
    expect(anchorToViewport(outputElement(), { kind: "point", x: 0.5, y: 0.5 })).toEqual({
      kind: "point",
      x: 260,
      y: 170,
    });
  });

  test("maps saved coordinates back through output scaling", () => {
    const output = outputElement();
    output.getBoundingClientRect = () => new DOMRect(100, 50, 100, 75);

    expect(anchorToViewport(output, { kind: "point", x: 0.5, y: 0.5 })).toEqual({
      kind: "point",
      x: 180,
      y: 110,
    });
    expect(
      translateAnchor(output, { kind: "rect", x: 0.2, y: 0.2, width: 0.2, height: 0.2 }, 40, 30),
    ).toEqual({
      kind: "rect",
      x: 0.4,
      y: 0.4,
      width: 0.2,
      height: 0.2,
    });
  });

  test("shows a point only inside the visible output", () => {
    const output = outputElement();
    const inside = { kind: "point", x: 260, y: 170 } as const;

    expect(visiblePart(output, inside)).toBe(inside);
    expect(visiblePart(output, { kind: "point", x: 100, y: 35 })).toBeNull();
  });

  test("clips a region to the visible output", () => {
    const output = outputElement();

    expect(visiblePart(output, { kind: "rect", x: 60, y: 35, width: 160, height: 120 })).toEqual({
      kind: "rect",
      x: 100,
      y: 50,
      width: 120,
      height: 105,
    });
    expect(visiblePart(output, { kind: "rect", x: 20, y: 20, width: 60, height: 20 })).toBeNull();
  });

  test("keeps a region flush with its output whole despite sub-pixel rounding", () => {
    const output = outputElement();
    const flush = { kind: "rect", x: 99.6, y: 50, width: 200.8, height: 150 } as const;

    expect(visiblePart(output, flush)).toBe(flush);
  });

  test("moves rectangles while keeping their extents inside the output", () => {
    expect(
      translateAnchor(
        outputElement(),
        { kind: "rect", x: 0.75, y: 0.7, width: 0.2, height: 0.25 },
        100,
        100,
      ),
    ).toEqual({ kind: "rect", x: 0.8, y: 0.75, width: 0.2, height: 0.25 });
  });

  test("resizes corners without crossing the opposite edge or output bounds", () => {
    const output = outputElement();
    expect(
      resizeRectAnchor(
        output,
        { kind: "rect", x: 0.2, y: 0.2, width: 0.4, height: 0.4 },
        "se",
        300,
        300,
      ),
    ).toEqual({ kind: "rect", x: 0.2, y: 0.2, width: 0.8, height: 0.8 });
    const collapsed = resizeRectAnchor(
      output,
      { kind: "rect", x: 0.2, y: 0.2, width: 0.4, height: 0.4 },
      "nw",
      300,
      300,
    );
    expect(collapsed.width).toBeCloseTo(12 / 400);
    expect(collapsed.height).toBeCloseTo(12 / 300);
  });

  test("attaches a region to a scroll frame only when the frame's content holds it", () => {
    const output = outputElement();
    const frame = document.createElement("div");
    const chart = document.createElement("canvas");
    frame.append(chart);
    output.append(frame);
    document.body.append(output);
    frame.style.overflowX = "auto";
    Object.defineProperties(frame, {
      offsetWidth: { configurable: true, value: 180 },
      offsetHeight: { configurable: true, value: 100 },
      clientWidth: { configurable: true, value: 180 },
      clientHeight: { configurable: true, value: 100 },
      scrollWidth: { configurable: true, value: 190 },
      scrollHeight: { configurable: true, value: 100 },
    });
    frame.getBoundingClientRect = () => new DOMRect(110, 60, 180, 100);

    const insideChart = { kind: "rect", x: 120, y: 70, width: 160, height: 80 } as const;
    const pastChart = { kind: "rect", x: 100, y: 50, width: 200, height: 40 } as const;

    expect(attachToNestedScroll(output, chart, insideChart).frames.map((f) => f.element)).toEqual([
      frame,
    ]);
    expect(attachToNestedScroll(output, chart, pastChart).frames).toEqual([]);
    output.remove();
  });
});
