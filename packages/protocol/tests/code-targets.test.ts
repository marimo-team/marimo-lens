import { describe, expect, test } from "vite-plus/test";

import type { CodeSelectionTarget } from "../src/index";

import { SelectionSchema, followLines, parseContract } from "../src/index";
import { selectionFixture } from "./fixtures";

const CODE = ["import polars as pl", "", "sales = load()", "net = sales.sum()", "net"].join("\n");

function codeSelection(target: Partial<CodeSelectionTarget>) {
  return selectionFixture({
    target: {
      kind: "code",
      cellIds: ["cell-1"],
      documentId: "document-1",
      documentPath: "/",
      ...target,
    },
    anchor: { kind: "rect", x: 0, y: 0, width: 1, height: 1 },
  });
}

describe("code targets", () => {
  test("reads a whole cell and a line range with the text it held", () => {
    const whole = codeSelection({});
    const range = codeSelection({
      lines: { start: 3, end: 4, text: "sales = load()\nnet = sales.sum()" },
    });

    expect(parseContract(SelectionSchema, whole, "selection").target).toEqual(whole.target);
    expect(parseContract(SelectionSchema, range, "selection").target).toEqual(range.target);
  });

  test.each([
    {
      name: "an end before its start",
      error: "Code lines end before they start",
      lines: { start: 4, end: 3, text: "net" },
    },
    {
      name: "text with another line count",
      error: "one line per selected line",
      lines: { start: 3, end: 4, text: "sales = load()" },
    },
    { name: "a line zero", error: "Expected >=1", lines: { start: 0, end: 0, text: "x" } },
  ])("rejects $name", ({ lines, error }) => {
    expect(() => parseContract(SelectionSchema, codeSelection({ lines }), "selection")).toThrow(
      error,
    );
  });

  test("rejects a code target on two cells or without its document", () => {
    expect(() =>
      parseContract(SelectionSchema, codeSelection({ cellIds: ["cell-1", "cell-2"] }), "selection"),
    ).toThrow("Code targets require one cell id");
    // A wire message can omit what the type requires.
    const detached = {
      ...codeSelection({}),
      target: { kind: "code", cellIds: ["cell-1"], documentPath: "/" },
    };
    expect(() => parseContract(SelectionSchema, detached, "selection")).toThrow(
      'Expected "documentId"',
    );
  });
});

describe("following selected lines", () => {
  const selected = { start: 3, end: 4, text: "sales = load()\nnet = sales.sum()" };

  test("keeps lines that did not move", () => {
    expect(followLines(CODE, selected)).toEqual({ start: 3, end: 4 });
  });

  test("follows lines that moved down", () => {
    expect(followLines(`# Sales\n# by region\n${CODE}`, selected)).toEqual({ start: 5, end: 6 });
  });

  test("takes the occurrence nearest the recorded start", () => {
    const twice = [selected.text, "pass", "pass", selected.text].join("\n");
    expect(followLines(twice, { ...selected, start: 6, end: 7 })).toEqual({ start: 5, end: 6 });
    expect(followLines(twice, { ...selected, start: 1, end: 2 })).toEqual({ start: 1, end: 2 });
  });

  test("holds the recorded range after an edit inside it", () => {
    const edited = CODE.replace("net = sales.sum()", "net = sales.sum() * 2");
    expect(followLines(edited, selected)).toEqual({ start: 3, end: 4 });
  });

  test("finds no lines once they are deleted", () => {
    const deleted = ["import polars as pl", "", "net", "print(net)", "done"].join("\n");
    expect(followLines(deleted, selected)).toBeNull();
  });

  test("finds no lines past the end of a shorter cell", () => {
    expect(followLines("import polars as pl", selected)).toBeNull();
  });
});
