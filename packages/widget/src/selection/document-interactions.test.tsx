import { act, useCallback, useLayoutEffect, useMemo, useReducer, useRef } from "react";
import { afterEach, describe, expect, test, vi } from "vite-plus/test";

import type { BeginSelection } from "@/selection/document-interactions";
import type { UiState } from "@/selection/state";

import { documentIdentity } from "@/notebook/document-identity";
import { marimoSurface } from "@/notebook/marimo-surface";
import { NotebookDomAdapter } from "@/notebook/notebook-dom";
import { useDocumentInteractions } from "@/selection/document-interactions";
import { INITIAL_UI_STATE, uiReducer } from "@/selection/state";
import { outputFixture } from "@/testing/fixtures";
import { render } from "@/testing/render";
import { LensStatus } from "@/ui/components/lens-status";

afterEach(() => {
  vi.useRealTimers();
  document.body.replaceChildren();
  Reflect.deleteProperty(document, "elementsFromPoint");
  delete document.documentElement.dataset.marimoLensArmed;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("document selection interactions", () => {
  test("a canceled drag's lost release lets a later notebook release through", () => {
    const output = visibleOutput();
    const button = document.createElement("button");
    output.append(button);
    const notebookPointerUp = vi.fn<(event: PointerEvent) => void>();
    button.addEventListener("pointerup", notebookPointerUp);
    mount(vi.fn<BeginSelection>());
    arm();
    void act(() => button.dispatchEvent(pointer("pointerdown", 40, 50, 1)));
    pressSelectKey("Escape");
    expect(workflowMode()).toBe("idle");
    // Released outside the window, so this document sees no pointerup.
    void act(() => button.dispatchEvent(pointer("pointerdown", 40, 50, 1)));
    void act(() => button.dispatchEvent(pointer("pointerup", 40, 50, 1)));
    expect(notebookPointerUp).toHaveBeenCalledOnce();
  });

  test("a drag canceled with Escape does not click the pressed notebook control", () => {
    const output = visibleOutput();
    const button = document.createElement("button");
    output.append(button);
    const notebookClick = vi.fn<(event: MouseEvent) => void>();
    button.addEventListener("click", notebookClick);
    mount(vi.fn<BeginSelection>());
    arm();
    void act(() => button.dispatchEvent(pointer("pointerdown", 40, 50, 7)));
    pressSelectKey("Escape");
    void act(() => button.dispatchEvent(pointer("pointerup", 40, 50, 7)));
    void act(() =>
      button.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true })),
    );
    expect(notebookClick).not.toHaveBeenCalled();
  });

  test("creates a centered point from the armed Select button", () => {
    visibleOutput();
    const beginSelection = vi.fn<BeginSelection>();
    mount(beginSelection);
    const select = document.querySelector<HTMLButtonElement>("[data-ml-select]")!;

    act(() => {
      select.focus();
      select.click();
    });
    act(() => {
      select.dispatchEvent(
        new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }),
      );
    });

    expect(beginSelection).toHaveBeenCalledWith(
      {
        kind: "notebook",
        cellIds: ["cell-1"],
        documentId: documentIdentity(document),
        documentPath: "/",
      },
      expect.any(HTMLElement),
      { kind: "point", x: 0.5, y: 0.5 },
      expect.any(Element),
      "instant",
    );
  });

  test("leaves notebook keyboard behavior unchanged while Select is idle", () => {
    const output = visibleOutput();
    mount(vi.fn<BeginSelection>());
    const event = new KeyboardEvent("keydown", {
      key: "ArrowDown",
      bubbles: true,
      cancelable: true,
    });

    void act(() => output.dispatchEvent(event));

    expect(event.defaultPrevented).toBe(false);
    expect(output.scrollIntoView).not.toHaveBeenCalled();
  });

  test("leaves Escape to notebook controls while the note editor is open", () => {
    const cell = document.createElement("textarea");
    document.body.append(cell);
    mount(vi.fn<BeginSelection>(), {
      initialState: {
        ...INITIAL_UI_STATE,
        workflow: { mode: "editingNote", selectionId: "selection-1", motion: "instant" },
      },
    });

    const fromNotebook = escape();
    void act(() => cell.dispatchEvent(fromNotebook));
    expect(workflowMode()).toBe("editingNote");
    const fromLens = pressSelectKey("Escape");

    expect(fromNotebook.defaultPrevented).toBe(false);
    expect(fromLens.defaultPrevented).toBe(true);
    expect(workflowMode()).toBe("idle");
  });

  test.each([
    {
      name: "cancels an adjustment before anything else",
      state: { ...INITIAL_UI_STATE, workflow: { mode: "armed", activeTarget: null } },
      adjusting: true,
      mode: "armed",
      sheetOpen: false,
      focus: null,
    },
    {
      name: "leaves the note",
      state: {
        ...INITIAL_UI_STATE,
        workflow: { mode: "editingNote", selectionId: "selection-1", motion: "instant" },
      },
      adjusting: false,
      mode: "idle",
      sheetOpen: false,
      focus: null,
    },
    {
      name: "closes the requests sheet and focuses Requests",
      state: { ...INITIAL_UI_STATE, sheetOpen: true },
      adjusting: false,
      mode: "idle",
      sheetOpen: false,
      focus: "[data-ml-list]",
    },
    {
      name: "leaves selection mode and focuses Select",
      state: { ...INITIAL_UI_STATE, workflow: { mode: "armed", activeTarget: null } },
      adjusting: false,
      mode: "idle",
      sheetOpen: false,
      focus: "[data-ml-select]",
    },
  ] satisfies Array<{
    name: string;
    state: UiState;
    adjusting: boolean;
    mode: string;
    sheetOpen: boolean;
    focus: string | null;
  }>)("Escape $name", ({ state, adjusting, mode, sheetOpen, focus }) => {
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
      callback(0);
      return 1;
    });
    mount(vi.fn<BeginSelection>(), { initialState: state, adjusting });

    const event = pressSelectKey("Escape");

    expect(event.defaultPrevented).toBe(true);
    expect(workflowMode()).toBe(mode);
    expect(document.querySelector<HTMLElement>("[data-sheet-open]")?.dataset.sheetOpen).toBe(
      String(sheetOpen),
    );
    expect(document.activeElement).toBe(focus ? document.querySelector(focus) : document.body);
  });

  test("leaves Escape inside an image panel to the panel, so the sheet stays open", () => {
    mount(vi.fn<BeginSelection>(), { initialState: { ...INITIAL_UI_STATE, sheetOpen: true } });
    const panel = document.createElement("dialog");
    panel.setAttribute("data-marimo-lens-ui", "");
    panel.setAttribute("data-marimo-lens-image-panel", "");
    const close = document.createElement("button");
    panel.append(close);
    document.body.append(panel);

    const event = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true });
    act(() => {
      close.dispatchEvent(event);
    });

    expect(event.defaultPrevented).toBe(false);
    expect(document.querySelector<HTMLElement>("[data-sheet-open]")?.dataset.sheetOpen).toBe(
      "true",
    );
  });

  test("a press outside Lens closes the requests sheet, and a press on Lens keeps it", () => {
    mount(vi.fn<BeginSelection>(), { initialState: { ...INITIAL_UI_STATE, sheetOpen: true } });
    const output = visibleOutput();

    act(() => {
      document
        .querySelector("[data-marimo-lens-selection-id]")!
        .dispatchEvent(pointer("pointerdown", 10, 10, 1));
    });
    expect(sheetOpen()).toBe("true");

    act(() => {
      output.dispatchEvent(pointer("pointerdown", 10, 10, 2));
    });
    expect(sheetOpen()).toBe("false");
  });

  test.each([
    ["a field in a dialog", '<div role="dialog"><input data-focus /></div>'],
    ["a button in a dialog", '<div role="dialog"><button data-focus></button></div>'],
    ["a notebook text area", "<textarea data-focus></textarea>"],
    ["a control inside a target", '<div id="output-cell-2"><button data-focus></button></div>'],
  ])("leaves the keys of %s alone while Select is on", (_, html) => {
    const beginSelection = vi.fn<BeginSelection>();
    visibleOutput();
    const holder = document.createElement("div");
    holder.innerHTML = html;
    document.body.append(holder);
    mount(beginSelection);
    arm();
    const focused = holder.querySelector<HTMLElement>("[data-focus]")!;
    focused.focus();

    for (const key of ["ArrowDown", "ArrowUp", "Enter", "Escape", "Tab"]) {
      expect([key, pressKey(focused, key).defaultPrevented]).toEqual([key, false]);
      expect(workflowMode()).toBe("armed");
    }
    expect(beginSelection).not.toHaveBeenCalled();

    // On the page itself the same keys are Lens's.
    expect(pressKey(document.body, "ArrowDown").defaultPrevented).toBe(true);
    expect(pressKey(document.body, "Escape").defaultPrevented).toBe(true);
    expect(workflowMode()).toBe("idle");
  });

  test("cycles outputs with vertical keys while keeping Select focused", () => {
    const first = visibleOutput({ id: "cell-1", title: "Regional revenue" });
    const second = visibleOutput({ id: "cell-2", title: "Region" });
    const third = visibleOutput({ id: "cell-3", title: "All revenue" });
    mount(vi.fn<BeginSelection>());
    const select = document.querySelector<HTMLButtonElement>("[data-ml-select]")!;

    act(() => {
      select.focus();
      select.click();
    });

    pressSelectKey("ArrowDown");
    expect(first.scrollIntoView).toHaveBeenCalledOnce();
    expect(announcement()).toBe("Target 1 of 3, Regional revenue.");
    expect(document.activeElement).toBe(select);

    pressSelectKey("ArrowDown");
    expect(second.scrollIntoView).toHaveBeenCalledOnce();
    expect(announcement()).toBe("Target 2 of 3, Region.");

    pressSelectKey("ArrowUp");
    expect(first.scrollIntoView).toHaveBeenCalledTimes(2);
    expect(announcement()).toBe("Target 1 of 3, Regional revenue.");

    pressSelectKey("ArrowUp");
    expect(third.scrollIntoView).toHaveBeenCalledOnce();
    expect(announcement()).toBe("Target 3 of 3, All revenue.");
  });

  test("disarms Select on Tab and leaves native focus movement available", () => {
    mount(vi.fn<BeginSelection>());
    const select = document.querySelector<HTMLButtonElement>("[data-ml-select]")!;
    act(() => {
      select.focus();
      select.click();
    });
    const event = new KeyboardEvent("keydown", {
      key: "Tab",
      bubbles: true,
      cancelable: true,
    });

    void act(() => select.dispatchEvent(event));

    expect(event.defaultPrevented).toBe(false);
    expect(select.getAttribute("aria-pressed")).toBe("false");
  });

  test("tracks a point gesture inside a same-origin iframe", () => {
    const output = visibleOutput();
    const frame = document.createElement("iframe");
    frame.getBoundingClientRect = () => new DOMRect(100, 50, 200, 100);
    output.append(frame);
    const target = iframeButton(frame);
    const beginSelection = vi.fn<BeginSelection>();
    mount(beginSelection);
    arm();

    void act(() => target.dispatchEvent(pointer("pointerdown", 20, 30, 7)));
    void act(() => target.dispatchEvent(pointer("pointerup", 20, 30, 7)));

    expect(beginSelection).toHaveBeenCalledWith(
      {
        kind: "notebook",
        cellIds: ["cell-1"],
        documentId: documentIdentity(document),
        documentPath: "/",
      },
      output,
      { kind: "point", x: 0.3, y: 0.4 },
      frame,
    );
  });

  test("uses an inaccessible iframe as the snapshot detail boundary", () => {
    const output = visibleOutput();
    const frame = document.createElement("iframe");
    frame.getBoundingClientRect = () => new DOMRect(100, 50, 200, 100);
    Object.defineProperty(frame, "contentDocument", { configurable: true, value: null });
    output.append(frame);
    const beginSelection = vi.fn<BeginSelection>();
    mount(beginSelection);
    arm();

    void act(() => output.dispatchEvent(pointer("pointerdown", 150, 80, 9)));
    void act(() => output.dispatchEvent(pointer("pointerup", 150, 80, 9)));

    expect(beginSelection).toHaveBeenCalledWith(
      {
        kind: "notebook",
        cellIds: ["cell-1"],
        documentId: documentIdentity(document),
        documentPath: "/",
      },
      output,
      { kind: "point", x: 0.375, y: 0.4 },
      frame,
    );
  });

  test("moving over a target lists targets for no move and writes to no element", async () => {
    vi.useFakeTimers();
    const output = visibleOutput();
    const leaves = Array.from({ length: 40 }, () => {
      const leaf = document.createElement("span");
      output.append(leaf);
      return leaf;
    });
    mount(vi.fn<BeginSelection>());
    arm();
    await nextFrame();
    const list = vi.spyOn(NotebookDomAdapter.prototype, "listTargets");
    const written = new MutationObserver(() => {});
    written.observe(output, { attributes: true, subtree: true });

    for (const [index, leaf] of leaves.entries()) {
      void act(() => leaf.dispatchEvent(pointer("pointermove", 40 + index, 50, 3)));
      await nextFrame();
    }

    expect(list).toHaveBeenCalledTimes(0);
    expect(written.takeRecords()).toEqual([]);
    written.disconnect();
  });

  test("owns touch gestures while armed and restores document styles", () => {
    const output = visibleOutput();
    output.style.setProperty("touch-action", "pan-y");
    mount(vi.fn<BeginSelection>());

    arm();
    expect(output.style.getPropertyValue("touch-action")).toBe("manipulation");
    expect(output.style.getPropertyPriority("touch-action")).toBe("important");

    disarm();
    expect(output.style.getPropertyValue("touch-action")).toBe("pan-y");
    expect(output.style.getPropertyPriority("touch-action")).toBe("");
  });

  test("keeps one interaction surface and releases mouse capture after a drag", () => {
    const output = visibleOutput();
    vi.mocked(output.hasPointerCapture).mockReturnValue(true);
    const addEventListener = vi.spyOn(document, "addEventListener");
    const pointerMoveRegistrations = () =>
      addEventListener.mock.calls.filter(([type]) => type === "pointermove").length;
    mount(vi.fn<BeginSelection>());
    arm();
    const armedRegistrations = pointerMoveRegistrations();

    void act(() => output.dispatchEvent(pointer("pointerdown", 40, 50, 11)));
    void act(() => output.dispatchEvent(pointer("pointermove", 80, 90, 11)));
    void act(() => output.dispatchEvent(pointer("pointermove", 120, 110, 11)));
    void act(() => output.dispatchEvent(pointer("pointerup", 120, 110, 11)));

    expect(pointerMoveRegistrations()).toBe(armedRegistrations);
    expect(output.setPointerCapture).toHaveBeenCalledWith(11);
    expect(output.releasePointerCapture).toHaveBeenCalledWith(11);
  });

  test("suppresses the trailing click after selection mode deactivates", () => {
    const output = visibleOutput();
    const link = document.createElement("a");
    link.href = "#methodology";
    output.append(link);
    const earlierDocumentHandler = vi.fn<(event: MouseEvent) => void>();
    const listener = new AbortController();
    document.addEventListener("click", earlierDocumentHandler, {
      capture: true,
      signal: listener.signal,
    });
    mount(vi.fn<BeginSelection>(), { deactivateAfterSelection: true });
    arm();
    earlierDocumentHandler.mockClear();

    try {
      void act(() => link.dispatchEvent(pointer("pointerdown", 40, 50, 12)));
      void act(() => link.dispatchEvent(pointer("pointerup", 40, 50, 12)));
      const trailingClick = new MouseEvent("click", { bubbles: true, cancelable: true });
      const nextClick = new MouseEvent("click", { bubbles: true, cancelable: true });

      void act(() => link.dispatchEvent(trailingClick));
      expect(trailingClick.defaultPrevented).toBe(true);
      expect(earlierDocumentHandler).not.toHaveBeenCalled();

      void act(() => link.dispatchEvent(nextClick));
      expect(nextClick.defaultPrevented).toBe(false);
      expect(earlierDocumentHandler).toHaveBeenCalledOnce();
    } finally {
      listener.abort();
    }
  });

  test("expires the trailing click guard when the browser dispatches no click", () => {
    vi.useFakeTimers();
    const output = visibleOutput();
    const link = document.createElement("a");
    link.href = "#methodology";
    output.append(link);
    mount(vi.fn<BeginSelection>(), { deactivateAfterSelection: true });
    arm();

    void act(() => link.dispatchEvent(pointer("pointerdown", 40, 50, 12)));
    void act(() => link.dispatchEvent(pointer("pointerup", 40, 50, 12)));
    void act(() => vi.runAllTimers());
    const laterClick = new MouseEvent("click", { bubbles: true, cancelable: true });

    void act(() => link.dispatchEvent(laterClick));

    expect(laterClick.defaultPrevented).toBe(false);
  });

  test("a tap selects the point it pressed, and cancels the click that follows", () => {
    const output = visibleOutput();
    const beginSelection = vi.fn<BeginSelection>();
    mount(beginSelection);
    arm();

    void act(() => output.dispatchEvent(pointer("pointerdown", 100, 50, 13, "touch")));
    void act(() => output.dispatchEvent(pointer("pointermove", 104, 53, 13, "touch")));
    void act(() => output.dispatchEvent(pointer("pointerup", 104, 53, 13, "touch")));

    expect(beginSelection.mock.calls[0]?.[2]).toEqual({ kind: "point", x: 0.25, y: 0.25 });
    expect(touch(output, "touchend").defaultPrevented).toBe(true);
    expect(touch(output, "touchend").defaultPrevented).toBe(false);
  });

  test("a swipe leaves the page to scroll and selects nothing", () => {
    vi.useFakeTimers();
    const output = visibleOutput();
    const beginSelection = vi.fn<BeginSelection>();
    mount(beginSelection);
    arm();

    void act(() => output.dispatchEvent(pointer("pointerdown", 100, 150, 13, "touch")));
    expect(touch(output, "touchmove").defaultPrevented).toBe(false);
    void act(() => output.dispatchEvent(pointer("pointermove", 100, 110, 13, "touch")));
    // The browser takes the finger over once it scrolls.
    void act(() => output.dispatchEvent(pointer("pointercancel", 100, 110, 13, "touch")));
    act(() => {
      vi.advanceTimersByTime(1000);
    });

    expect(workflowMode()).toBe("armed");
    expect(beginSelection).not.toHaveBeenCalled();
  });

  test("a second finger pinches instead of drawing", () => {
    vi.useFakeTimers();
    const output = visibleOutput();
    mount(vi.fn<BeginSelection>());
    arm();
    void act(() => output.dispatchEvent(pointer("pointerdown", 100, 150, 13, "touch")));
    void act(() => output.dispatchEvent(pointer("pointerdown", 200, 150, 14, "touch")));
    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(workflowMode()).toBe("armed");
  });

  test("a press that holds draws a region from its center, without scrolling", () => {
    vi.useFakeTimers();
    const output = visibleOutput();
    const selectedMark = document.createElement("rect");
    const axisTick = document.createElement("text");
    axisTick.textContent = "1950";
    output.append(selectedMark, axisTick);
    Object.defineProperty(document, "elementsFromPoint", {
      configurable: true,
      value: (x: number, y: number) =>
        x === 286 && y === 140 ? [selectedMark, output] : [axisTick, output],
    });
    const beginSelection = vi.fn<BeginSelection>();
    mount(beginSelection);
    arm();

    void act(() => axisTick.dispatchEvent(pointer("pointerdown", 280, 100, 13, "touch")));
    act(() => {
      vi.advanceTimersByTime(400);
    });
    expect(workflowMode()).toBe("dragging");
    expect(touch(output, "touchmove").defaultPrevented).toBe(true);
    void act(() => axisTick.dispatchEvent(pointer("pointermove", 290, 170, 13, "touch")));
    void act(() => axisTick.dispatchEvent(pointer("pointerup", 292, 180, 13, "touch")));

    expect(output.setPointerCapture).not.toHaveBeenCalled();
    expect(beginSelection).toHaveBeenCalledWith(
      {
        kind: "notebook",
        cellIds: ["cell-1"],
        documentId: documentIdentity(document),
        documentPath: "/",
      },
      output,
      expect.objectContaining({ kind: "rect" }),
      selectedMark,
    );
  });

  test("keeps one iframe interaction surface throughout a pointer gesture", () => {
    const output = visibleOutput();
    const frame = document.createElement("iframe");
    frame.getBoundingClientRect = () => new DOMRect(100, 50, 200, 100);
    output.append(frame);
    const target = iframeButton(frame);
    const addEventListener = vi.spyOn(frame.contentDocument!, "addEventListener");
    const pointerMoveRegistrations = () =>
      addEventListener.mock.calls.filter(([type]) => type === "pointermove").length;
    mount(vi.fn<BeginSelection>());
    arm();
    const armedRegistrations = pointerMoveRegistrations();

    void act(() => target.dispatchEvent(pointer("pointerdown", 20, 30, 12)));
    void act(() => target.dispatchEvent(pointer("pointermove", 40, 40, 12)));
    void act(() => target.dispatchEvent(pointer("pointermove", 60, 50, 12)));

    expect(pointerMoveRegistrations()).toBe(armedRegistrations);
  });
});

type MountOptions = {
  deactivateAfterSelection?: boolean;
  initialState?: UiState;
  /** Whether a marker or handle adjustment is in progress for Escape to cancel. */
  adjusting?: boolean;
};

function mount(beginSelection: BeginSelection, options: MountOptions = {}): void {
  render(
    <Harness
      beginSelection={beginSelection}
      deactivateAfterSelection={options.deactivateAfterSelection ?? false}
      initialState={options.initialState ?? INITIAL_UI_STATE}
      adjusting={options.adjusting ?? false}
    />,
  );
}

function Harness({
  beginSelection,
  deactivateAfterSelection,
  initialState,
  adjusting,
}: {
  beginSelection: BeginSelection;
  deactivateAfterSelection: boolean;
  initialState: UiState;
  adjusting: boolean;
}) {
  const [ui, dispatch] = useReducer(uiReducer, initialState);
  const uiRef = useRef(ui);
  const cancelAdjustment = useCallback(() => adjusting, [adjusting]);
  const dom = useMemo(() => new NotebookDomAdapter(document, marimoSurface), []);
  useLayoutEffect(() => {
    uiRef.current = ui;
  }, [ui]);
  const leaveNote = useCallback(() => {
    dispatch({ type: "leaveNote" });
    return true;
  }, []);
  const handleSelection = useCallback<BeginSelection>(
    (...args) => {
      beginSelection(...args);
      if (deactivateAfterSelection) {
        dispatch({ type: "disarm" });
      }
    },
    [beginSelection, deactivateAfterSelection],
  );
  useDocumentInteractions({
    workflow: ui.workflow,
    uiRef,
    dispatch,
    dom,
    beginSelection: handleSelection,
    leaveNote,
    cancelAdjustment,
  });
  return (
    <>
      <button
        type="button"
        data-marimo-lens-ui
        data-ml-select
        aria-pressed={ui.workflow.mode === "armed"}
        onClick={() =>
          dispatch(ui.workflow.mode === "armed" ? { type: "disarm" } : { type: "arm" })
        }
      >
        Select
      </button>
      <button type="button" data-marimo-lens-ui data-ml-list>
        Requests
      </button>
      <button type="button" data-marimo-lens-ui data-marimo-lens-selection-id="selection-1">
        S1
      </button>
      <LensStatus message={ui.announcement} />
      <output data-workflow-mode={ui.workflow.mode} data-sheet-open={ui.sheetOpen} />
    </>
  );
}

function arm(): void {
  act(() => document.querySelector<HTMLButtonElement>("[data-ml-select]")?.click());
}

function disarm(): void {
  act(() => document.querySelector<HTMLButtonElement>("[data-ml-select]")?.click());
}

type VisibleOutputOptions = {
  id?: string;
  title?: string;
};

function visibleOutput({ id = "cell-1", title }: VisibleOutputOptions = {}): HTMLElement {
  const output = outputFixture(id, new DOMRect(0, 0, 400, 200));
  if (title) {
    const heading = document.createElement("h2");
    heading.textContent = title;
    output.append(heading);
  }
  Object.assign(output, {
    scrollIntoView: vi.fn<HTMLElement["scrollIntoView"]>(),
    setPointerCapture: vi.fn<HTMLElement["setPointerCapture"]>(),
    hasPointerCapture: vi.fn<HTMLElement["hasPointerCapture"]>(() => false),
    releasePointerCapture: vi.fn<HTMLElement["releasePointerCapture"]>(),
  });
  Object.defineProperty(document, "elementsFromPoint", {
    configurable: true,
    value: () => [output],
  });
  return output;
}

function pressSelectKey(key: string): KeyboardEvent {
  return pressKey(document.querySelector<HTMLButtonElement>("[data-ml-select]")!, key);
}

function pressKey(target: HTMLElement, key: string): KeyboardEvent {
  const event = new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true });
  void act(() => target.dispatchEvent(event));
  return event;
}

function workflowMode(): string | undefined {
  return document.querySelector<HTMLElement>("[data-workflow-mode]")?.dataset.workflowMode;
}

function announcement(): string {
  return document.querySelector("[data-marimo-lens-status]")?.textContent ?? "";
}

function pointer(
  type: string,
  clientX: number,
  clientY: number,
  pointerId: number,
  pointerType = "mouse",
): PointerEvent {
  return new PointerEvent(type, {
    bubbles: true,
    cancelable: true,
    button: 0,
    clientX,
    clientY,
    pointerId,
    pointerType,
  });
}

async function nextFrame() {
  await act(async () => {
    await vi.advanceTimersToNextTimerAsync();
    vi.advanceTimersToNextFrame();
  });
}

function touch(target: HTMLElement, type: string): Event {
  const event = new Event(type, { bubbles: true, cancelable: true });
  void act(() => target.dispatchEvent(event));
  return event;
}

function escape() {
  return new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true });
}

function sheetOpen() {
  return document.querySelector<HTMLElement>("[data-sheet-open]")?.dataset.sheetOpen;
}

function iframeButton(frame: HTMLIFrameElement) {
  const document = frame.contentDocument;
  if (!document) {
    throw new Error("Expected an attached iframe");
  }
  const button = document.createElement("button");
  button.type = "button";
  document.body.append(button);
  return button;
}
