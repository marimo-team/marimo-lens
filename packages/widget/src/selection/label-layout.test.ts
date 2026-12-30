import { describe, expect, test } from "vite-plus/test";

import { labelShifts } from "@/selection/label-layout";

const region = (x: number, y: number) => ({ kind: "rect", x, y, width: 400, height: 200 }) as const;
const point = (x: number, y: number) => ({ kind: "point", x, y }) as const;

describe("marker label layout", () => {
  test("shifts each label that shares a corner past the label before it", () => {
    const shifts = labelShifts([
      { id: "a", viewport: region(100, 300), label: "S2", agent: true },
      { id: "b", viewport: region(100, 300), label: "S3", agent: true },
      { id: "c", viewport: region(101, 302), label: "S4", agent: true },
    ]);

    expect(shifts.get("a")).toBeUndefined();
    expect(shifts.get("b")).toBeGreaterThan(0);
    expect(shifts.get("c")).toBeGreaterThan(shifts.get("b")!);
  });

  test.each([
    {
      name: "a region label off a point marker",
      first: point(110, 286),
      covered: region(100, 300),
    },
    {
      name: "a point's label off the point beside it",
      first: point(200, 300),
      covered: point(210, 302),
    },
  ])("moves $name and keeps the point in place", ({ first, covered }) => {
    const shifts = labelShifts([
      { id: "point", viewport: first, label: "S1", agent: false },
      { id: "covered", viewport: covered, label: "S2", agent: false },
    ]);

    expect(shifts.get("point")).toBeUndefined();
    expect(shifts.get("covered")).toBeGreaterThan(0);
  });

  test("leaves labels that do not touch where they are", () => {
    expect(
      labelShifts([
        { id: "a", viewport: region(100, 300), label: "S1", agent: true },
        { id: "b", viewport: region(300, 300), label: "S2", agent: true },
        { id: "c", viewport: region(100, 420), label: "S3", agent: true },
      ]).size,
    ).toBe(0);
  });
});
