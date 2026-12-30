import { describe, expect, test } from "vite-plus/test";

import { INITIAL_UI_STATE, gestureAnchor, uiReducer } from "@/selection/state";
import { selectionFixture } from "@/testing/fixtures";

describe("selection workflow", () => {
  test("toggles the requests sheet open and closed", () => {
    const opened = uiReducer(INITIAL_UI_STATE, { type: "toggleSheet" });

    expect(opened.sheetOpen).toBe(true);
    expect(uiReducer(opened, { type: "toggleSheet" }).sheetOpen).toBe(false);
  });

  test.each([
    { gesture: "pointer release", motion: undefined, expected: "animate" },
    { gesture: "keyboard selection", motion: "instant", expected: "instant" },
  ] as const)(
    "opens optional note editing as soon as a $gesture draws a selection",
    ({ motion, expected }) => {
      const selection = selectionFixture({ note: "", snapshot: { status: "pending" } });
      const armed = uiReducer(INITIAL_UI_STATE, { type: "arm" });

      const drawn = uiReducer(armed, { type: "selectionDrawn", selection, motion });

      expect(drawn.workflow).toEqual({
        mode: "editingNote",
        selectionId: selection.id,
        motion: expected,
      });
      expect(drawn.drawings).toEqual([selection]);
      expect(drawn.optimisticCurrentSelectionId).toBe(selection.id);
      expect(drawn.announcement).toBe("S1 selected.");
    },
  );

  test("opens optional note editing without changing selection identity", () => {
    const editing = uiReducer(INITIAL_UI_STATE, {
      type: "editNote",
      selectionId: "selection-1",
    });
    expect(editing.workflow).toEqual({
      mode: "editingNote",
      selectionId: "selection-1",
      motion: "animate",
    });
    expect(uiReducer(editing, { type: "closeNote" }).workflow).toEqual({ mode: "idle" });
  });

  test("opens an agent's note without making its mark current", () => {
    const activated = uiReducer(INITIAL_UI_STATE, {
      type: "selectionActivated",
      selectionId: "selection-1",
    });

    const reading = uiReducer(activated, {
      type: "editNote",
      selectionId: "mark-1",
      activates: false,
    });

    expect(reading.workflow).toMatchObject({ mode: "editingNote", selectionId: "mark-1" });
    expect(reading.optimisticCurrentSelectionId).toBe("selection-1");
  });

  test("tells a finger how to draw while Select is on", () => {
    const armed = uiReducer(INITIAL_UI_STATE, { type: "toggleArm", touch: true });
    expect(armed.notice).toEqual({ kind: "info", text: "Tap a point, or hold and drag a region." });
    expect(uiReducer(armed, { type: "toggleArm", touch: true }).notice).toBeNull();
    expect(uiReducer(INITIAL_UI_STATE, { type: "toggleArm" }).notice).toBeNull();
  });

  test("keeps armed output focus stable across repeated pointer moves", () => {
    const target = {
      key: "cell-1",
      target: {
        kind: "notebook" as const,
        cellIds: ["cell-1"],
        documentId: "document-1",
        documentPath: "/",
      },
      element: document.createElement("div"),
    };
    const armed = uiReducer(INITIAL_UI_STATE, { type: "arm" });
    const focused = uiReducer(armed, {
      type: "focusTarget",
      target,
    });

    expect(
      uiReducer(focused, {
        type: "focusTarget",
        target,
      }),
    ).toBe(focused);
  });

  test("preserves another note draft when an earlier save completes", () => {
    const saving = uiReducer(INITIAL_UI_STATE, {
      type: "mutationStarted",
      selectionId: "selection-1",
    });
    const editing = uiReducer(saving, {
      type: "editNote",
      selectionId: "selection-2",
    });

    const succeeded = uiReducer(editing, {
      type: "noteSaveSucceeded",
      selectionId: "selection-1",
      label: "S1",
    });
    expect(succeeded.workflow).toEqual(editing.workflow);
    expect(succeeded.busySelectionIds.size).toBe(0);

    const failed = uiReducer(editing, {
      type: "noteSaveFailed",
      selection: selectionFixture(),
      note: "Check March",
      message: "Connection lost",
    });
    expect(failed.workflow).toEqual(editing.workflow);
    expect(failed.busySelectionIds.size).toBe(0);
    expect(failed.announcement).toBe("Connection lost");
    expect(failed.drafts.get("selection-1")).toMatchObject({
      note: "Check March",
      refusal: "Connection lost",
    });
  });

  test("treats a one-axis gesture as a point and a two-axis drag as a rectangle", () => {
    const output = document.createElement("div");
    output.getBoundingClientRect = () => new DOMRect(0, 0, 200, 100);
    Object.defineProperties(output, {
      scrollWidth: { value: 200 },
      scrollHeight: { value: 100 },
    });
    expect(gestureAnchor(output, { x: 10, y: 10 }, { x: 80, y: 12 })).toMatchObject({
      kind: "point",
    });
    const rectangle = gestureAnchor(output, { x: 10, y: 10 }, { x: 80, y: 60 });
    expect(rectangle).toMatchObject({
      kind: "rect",
      x: 0.05,
      y: 0.1,
      height: 0.5,
    });
    expect(rectangle.kind === "rect" ? rectangle.width : 0).toBeCloseTo(0.35);
  });

  test("normalizes a drag from viewport pixels into scaled output coordinates", () => {
    const output = document.createElement("div");
    output.getBoundingClientRect = () => new DOMRect(100, 50, 200, 100);
    Object.defineProperties(output, {
      offsetWidth: { value: 400 },
      offsetHeight: { value: 200 },
      scrollWidth: { value: 400 },
      scrollHeight: { value: 200 },
    });

    expect(gestureAnchor(output, { x: 150, y: 75 }, { x: 250, y: 125 })).toEqual({
      kind: "rect",
      x: 0.25,
      y: 0.25,
      width: 0.5,
      height: 0.5,
    });
  });
});
