import type { Selection, SelectionAnchor, TargetSelector } from "@marimo-lens/protocol";

import { act } from "react";
import { afterEach, beforeEach, describe, expect, onTestFinished, test, vi } from "vite-plus/test";

import { marimoSurface } from "@/notebook/marimo-surface";
import { targetFromElement } from "@/notebook/selection-target";
import { SelectionOverlay } from "@/selection/components/selection-overlay";
import { useTargetTable } from "@/selection/target-table";
import { selectionFixture } from "@/testing/fixtures";
import { NotebookDomTestProvider } from "@/testing/notebook-dom";
import { render } from "@/testing/render";

beforeEach(() => vi.useFakeTimers());

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("selection overlay", () => {
  test("keeps a hovered DOM target highlighted while producer metadata updates", () => {
    const target = document.createElement("section");
    target.id = "summary";
    target.dataset.feedbackTarget = "";
    target.dataset.marimoLensCellId = "cell-1";
    target.getBoundingClientRect = () => new DOMRect(20, 30, 400, 240);
    document.body.append(target);
    const selector = "[data-feedback-target]";
    const activeTarget = targetFromElement(target, selector, marimoSurface);
    expect(activeTarget).not.toBeNull();

    target.dataset.marimoLensCellId = "cell-2";
    renderOverlay([], null, { workflow: { mode: "armed", activeTarget: activeTarget! } }, selector);

    const highlight = document.querySelector<HTMLElement>("[data-marimo-lens-output-highlight]");
    expect(highlight).not.toBeNull();
  });

  test("renders markers only inside the visible output viewport", () => {
    setupOutput({ scrollHeight: 800, scrollTop: 400 });
    const hidden = selectionFixture({ anchor: { kind: "point", x: 0.5, y: 0.1 } });
    const visible = selectionFixture({
      id: "selection-2",
      label: "S2",
      anchor: { kind: "point", x: 0.5, y: 0.6 },
    });
    renderOverlay([hidden, visible], visible.id);

    expect(document.querySelector('[data-marimo-lens-selection-id="selection-1"]')).toBeNull();
    expect(document.querySelector('[data-marimo-lens-selection-id="selection-2"]')).not.toBeNull();
  });

  test("attaches a marker to nested scroll content rendered after mount", async () => {
    const output = setupOutput();
    const stream = document.createElement("div");
    document.body.append(stream);
    const hitTest = vi.spyOn(document, "elementsFromPoint");
    const selection = selectionFixture({
      anchor: { kind: "rect", x: 0.2, y: 0.2, width: 0.2, height: 0.3 },
    });
    renderOverlay([selection], selection.id);

    const reads = hitTest.mock.calls.length;
    await act(async () => {
      stream.textContent = "Unrelated output update";
      await Promise.resolve();
      vi.advanceTimersToNextFrame();
    });
    expect(hitTest).toHaveBeenCalledTimes(reads);

    expect(document.querySelector<HTMLElement>("[data-marimo-lens-rect-marker]")?.style.left).toBe(
      "100px",
    );
    const { scroller } = setupNestedScroller(output);
    scroller.scrollLeft = 120;
    await act(async () => {
      await Promise.resolve();
      vi.advanceTimersToNextFrame();
    });

    expect(document.querySelector<HTMLElement>("[data-marimo-lens-rect-marker]")?.style.left).toBe(
      "100px",
    );
    scroller.scrollLeft = 160;
    await act(async () => {
      scroller.dispatchEvent(new Event("scroll"));
      await Promise.resolve();
      vi.advanceTimersToNextFrame();
    });

    expect(document.querySelector<HTMLElement>("[data-marimo-lens-rect-marker]")?.style.left).toBe(
      "60px",
    );
    scroller.scrollLeft = 180;
    await act(async () => {
      scroller.dispatchEvent(new Event("scroll"));
      await Promise.resolve();
      vi.advanceTimersToNextFrame();
    });

    expect(document.querySelector<HTMLElement>("[data-marimo-lens-rect-marker]")?.style.left).toBe(
      "40px",
    );
  });

  test("moves a marker on the first scroll after its ancestor becomes scrollable", async () => {
    const { scroller } = setupNestedScroller();
    Object.defineProperty(scroller, "scrollWidth", { configurable: true, value: 400 });
    const selection = selectionFixture({
      anchor: { kind: "rect", x: 0.2, y: 0.2, width: 0.2, height: 0.3 },
    });
    renderOverlay([selection], selection.id);
    expect(markerLeft()).toBe("100px");

    Object.defineProperty(scroller, "scrollWidth", { configurable: true, value: 800 });
    scroller.scrollLeft = 40;
    await act(async () => {
      scroller.dispatchEvent(new Event("scroll"));
      await Promise.resolve();
      vi.advanceTimersToNextFrame();
    });

    expect(markerLeft()).toBe("60px");
  });

  test("discovers newly hittable nested content on scroll", async () => {
    const output = setupOutput();
    const { scroller } = setupNestedScroller(output);
    const hitTest = document.elementsFromPoint.bind(document);
    let hittable = false;
    Object.defineProperty(document, "elementsFromPoint", {
      configurable: true,
      value: (x: number, y: number) => (hittable ? hitTest(x, y) : [output]),
    });
    const selection = selectionFixture({
      anchor: { kind: "rect", x: 0.2, y: 0.2, width: 0.2, height: 0.3 },
    });
    renderOverlay([selection], selection.id);
    for (const [scroll, left] of [
      [40, "100px"],
      [60, "80px"],
    ] as const) {
      await act(async () => {
        hittable = true;
        scroller.scrollLeft = scroll;
        scroller.dispatchEvent(new Event("scroll"));
        await Promise.resolve();
        vi.advanceTimersToNextFrame();
      });
      expect(
        document.querySelector<HTMLElement>("[data-marimo-lens-rect-marker]")?.style.left,
      ).toBe(left);
    }
  });

  test("marks the current selection and exposes resize handles for its region", () => {
    setupOutput();
    const current = selectionFixture({
      anchor: { kind: "rect", x: 0.2, y: 0.2, width: 0.3, height: 0.3 },
    });
    const other = selectionFixture({
      id: "selection-2",
      label: "S2",
      anchor: { kind: "rect", x: 0.6, y: 0.2, width: 0.2, height: 0.3 },
    });
    renderOverlay([current, other], current.id);

    const marker = document.querySelector<HTMLButtonElement>(
      '[data-marimo-lens-selection-id="selection-1"]',
    );
    expect(marker?.getAttribute("aria-current")).toBe("true");
    const handles = Array.from(
      document.querySelectorAll<HTMLButtonElement>("[data-marimo-lens-resize-handle]"),
    );
    expect(handles.map((handle) => handle.getAttribute("aria-label"))).toEqual([
      "Resize selection S1 from top left. Use arrow keys.",
      "Resize selection S1 from top right. Use arrow keys.",
      "Resize selection S1 from bottom left. Use arrow keys.",
      "Resize selection S1 from bottom right. Use arrow keys.",
    ]);
  });

  test("makes existing markers inert while selecting another output", () => {
    const output = setupOutput();
    const selection = selectionFixture({
      anchor: { kind: "rect", x: 0.2, y: 0.2, width: 0.3, height: 0.3 },
    });
    const rerender = renderOverlay([selection], selection.id);

    rerender({
      workflow: { mode: "armed", activeTarget: targetFromElement(output, null, marimoSurface) },
    });

    expect(
      document.querySelector<HTMLButtonElement>(`[data-marimo-lens-selection-id="${selection.id}"]`)
        ?.disabled,
    ).toBe(true);
    expect(document.querySelector("[data-marimo-lens-resize-handle]")).toBeNull();
  });

  test("opens note editing when a marker is activated", () => {
    setupOutput();
    const selection = selectionFixture();
    const onEditNote = vi.fn<React.ComponentProps<typeof SelectionOverlay>["onEditNote"]>();
    renderOverlay([selection], null, { onEditNote });

    const marker = document.querySelector<HTMLButtonElement>(
      '[data-marimo-lens-selection-id="selection-1"]',
    );
    act(() => marker?.focus());
    expect(onEditNote).not.toHaveBeenCalled();

    act(() => marker?.click());
    expect(onEditNote).toHaveBeenCalledWith(selection, "instant");
  });

  test("an agent's mark names its author, shows in every document, and keeps its place", () => {
    stubPointerCapture();
    setupOutput();
    const mark = selectionFixture({
      id: "mark-1",
      label: "S2",
      author: { kind: "agent", name: "Claude", color: "crimson" },
      target: { kind: "notebook", cellIds: ["cell-1"] },
      anchor: { kind: "rect", x: 0.2, y: 0.2, width: 0.3, height: 0.3 },
    });
    const onActivate = vi.fn<React.ComponentProps<typeof SelectionOverlay>["onActivate"]>();
    const onEditNote = vi.fn<React.ComponentProps<typeof SelectionOverlay>["onEditNote"]>();
    const onReposition = vi.fn<React.ComponentProps<typeof SelectionOverlay>["onReposition"]>();
    renderOverlay([mark], mark.id, { onActivate, onEditNote, onReposition });

    const marker = document.querySelector<HTMLButtonElement>(
      '[data-marimo-lens-selection-id="mark-1"]',
    )!;
    expect(marker.getAttribute("aria-label")).toBe("Mark S2 by Claude. Open its note.");
    expect(document.querySelector("[data-marimo-lens-resize-handle]")).toBeNull();

    act(() => {
      marker.dispatchEvent(pointer("pointerdown", 220, 140, 7));
      marker.dispatchEvent(pointer("pointermove", 260, 160, 7));
      marker.dispatchEvent(pointer("pointerup", 260, 160, 7));
      marker.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, detail: 1 }));
    });
    expect(onReposition).not.toHaveBeenCalled();
    expect(onActivate).not.toHaveBeenCalled();
    expect(onEditNote).toHaveBeenCalledWith(mark, "animate");
  });

  test("shows the agent's mark the analyst opened as current, and an acknowledged one only then", () => {
    setupOutput();
    const claude = { kind: "agent", name: "Claude", color: "crimson" } as const;
    const open = selectionFixture({
      id: "mark-1",
      label: "S1",
      author: claude,
      anchor: { kind: "point", x: 0.2, y: 0.2 },
    });
    const seen = selectionFixture({
      id: "mark-2",
      label: "S2",
      author: claude,
      anchor: { kind: "point", x: 0.6, y: 0.6 },
      acknowledgedAt: "2026-07-14T10:05:00Z",
    });
    const rerender = renderOverlay([open, seen], null, { shownMarkId: open.id });

    expect(markerById("mark-1")?.getAttribute("data-current")).toBe("true");
    expect(markerById("mark-2")).toBeNull();

    rerender({ shownMarkId: seen.id });
    expect(markerById("mark-1")?.getAttribute("data-current")).toBe("false");
    expect(markerById("mark-2")?.getAttribute("data-current")).toBe("true");
  });

  test("commits keyboard resizing once", () => {
    setupOutput();
    const selection = selectionFixture({
      anchor: { kind: "rect", x: 0.2, y: 0.2, width: 0.3, height: 0.3 },
    });
    const onReposition = vi.fn<(selection: Selection, anchor: SelectionAnchor) => void>();
    renderOverlay([selection], selection.id, { onReposition });

    const southeast = document.querySelector<HTMLButtonElement>('[data-handle="se"]');
    act(() => {
      southeast?.focus();
      southeast?.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
      southeast?.dispatchEvent(new KeyboardEvent("keyup", { key: "ArrowRight", bubbles: true }));
    });

    expect(onReposition).toHaveBeenCalledTimes(1);
    expect(onReposition.mock.calls[0]?.[1]).toMatchObject({
      kind: "rect",
      x: 0.2,
      y: 0.2,
      width: 0.31,
      height: 0.3,
    });
  });

  test("cancels a pointer resize when its handles unmount", () => {
    stubPointerCapture();
    setupOutput();
    const selection = selectionFixture({
      anchor: { kind: "rect", x: 0.2, y: 0.2, width: 0.3, height: 0.3 },
    });
    const registerAdjustment =
      vi.fn<React.ComponentProps<typeof SelectionOverlay>["registerAdjustment"]>();
    const releaseAdjustment =
      vi.fn<React.ComponentProps<typeof SelectionOverlay>["releaseAdjustment"]>();
    const rerender = renderOverlay([selection], selection.id, {
      registerAdjustment,
      releaseAdjustment,
    });

    const southeast = document.querySelector<HTMLButtonElement>('[data-handle="se"]')!;
    act(() => {
      southeast.dispatchEvent(pointer("pointerdown", 200, 150, 7));
      southeast.dispatchEvent(pointer("pointermove", 240, 150, 7));
    });
    expect(rectMarker()?.style.width).toBe("160px");

    rerender({ currentSelectionId: null });

    expect(document.querySelector("[data-marimo-lens-resize-handle]")).toBeNull();
    expect(rectMarker()?.style.width).toBe("120px");
    expect(releaseAdjustment).toHaveBeenCalledWith(registerAdjustment.mock.calls[0]?.[0]);
  });

  test("keeps a resize handle focusable while its keyboard step saves", () => {
    setupOutput();
    const selection = selectionFixture({
      anchor: { kind: "rect", x: 0.2, y: 0.2, width: 0.3, height: 0.3 },
    });
    const onReposition = vi.fn<React.ComponentProps<typeof SelectionOverlay>["onReposition"]>();
    const render = renderOverlay([selection], selection.id, { onReposition });
    act(() => {
      southeastHandle().focus();
      southeastHandle().dispatchEvent(
        new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }),
      );
      southeastHandle().dispatchEvent(
        new KeyboardEvent("keyup", { key: "ArrowRight", bubbles: true }),
      );
    });
    expect(onReposition).toHaveBeenCalledOnce();

    render({ busySelectionIds: new Set([selection.id]) });
    const step = new KeyboardEvent("keydown", {
      key: "ArrowRight",
      bubbles: true,
      cancelable: true,
    });
    act(() => void southeastHandle().dispatchEvent(step));

    expect(southeastHandle().disabled).toBe(false);
    expect(southeastHandle().getAttribute("aria-disabled")).toBe("true");
    expect(step.defaultPrevented).toBe(true);
  });

  test("opens no note when a marker move canceled with Escape is released", () => {
    stubPointerCapture();
    setupOutput();
    const selection = selectionFixture({ anchor: { kind: "point", x: 0.5, y: 0.5 } });
    const registerAdjustment = vi.fn<(cancel: () => void) => void>();
    const onEditNote = vi.fn<React.ComponentProps<typeof SelectionOverlay>["onEditNote"]>();
    const onReposition = vi.fn<React.ComponentProps<typeof SelectionOverlay>["onReposition"]>();
    renderOverlay([selection], selection.id, { registerAdjustment, onEditNote, onReposition });
    const marker = document.querySelector<HTMLButtonElement>(
      '[data-marimo-lens-selection-id="selection-1"]',
    )!;
    act(() => {
      marker.dispatchEvent(pointer("pointerdown", 220, 140, 7));
      marker.dispatchEvent(pointer("pointermove", 228, 140, 7));
    });

    // Escape cancels the adjustment that the press registered.
    act(() => registerAdjustment.mock.calls[0][0]());
    act(() => {
      marker.dispatchEvent(pointer("pointerup", 228, 140, 7));
      marker.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, detail: 1 }));
    });

    expect(onReposition).not.toHaveBeenCalled();
    expect(onEditNote).not.toHaveBeenCalled();
  });

  test("cancels a marker drag when the dragged marker leaves the visible output", () => {
    stubPointerCapture();
    setupOutput({ scrollHeight: 800 });
    const selection = selectionFixture({
      anchor: { kind: "rect", x: 0.2, y: 0.1, width: 0.3, height: 0.1 },
    });
    const registerAdjustment =
      vi.fn<React.ComponentProps<typeof SelectionOverlay>["registerAdjustment"]>();
    const releaseAdjustment =
      vi.fn<React.ComponentProps<typeof SelectionOverlay>["releaseAdjustment"]>();
    renderOverlay([selection], selection.id, { registerAdjustment, releaseAdjustment });

    const dragged = firstMarker()!;
    act(() => {
      dragged.dispatchEvent(pointer("pointerdown", 150, 120, 7));
      dragged.dispatchEvent(pointer("pointermove", 150, 320, 7));
    });

    expect(releaseAdjustment).toHaveBeenCalledWith(registerAdjustment.mock.calls[0]?.[0]);
    expect(firstMarker()).not.toBeNull();
    expect(document.querySelector<HTMLElement>("[data-marimo-lens-rect-marker]")?.style.top).toBe(
      "100px",
    );
  });
});

// jsdom leaves pointer capture unimplemented.
function stubPointerCapture() {
  const captured = new Set<number>();
  const methods = {
    setPointerCapture: (id: number) => void captured.add(id),
    hasPointerCapture: (id: number) => captured.has(id),
    releasePointerCapture: (id: number) => void captured.delete(id),
  };
  for (const [name, value] of Object.entries(methods)) {
    Object.defineProperty(HTMLElement.prototype, name, { configurable: true, value });
  }
  onTestFinished(() => {
    for (const name of Object.keys(methods)) {
      Reflect.deleteProperty(HTMLElement.prototype, name);
    }
  });
}

function pointer(type: string, clientX: number, clientY: number, pointerId: number) {
  return new PointerEvent(type, {
    bubbles: true,
    cancelable: true,
    button: 0,
    clientX,
    clientY,
    pointerId,
  });
}

function setupOutput({ scrollHeight = 240, scrollTop = 0 } = {}) {
  const output = document.createElement("div");
  output.id = "output-cell-1";
  output.getBoundingClientRect = () => new DOMRect(20, 20, 400, 240);
  Object.defineProperties(output, {
    scrollWidth: { configurable: true, value: 400 },
    scrollHeight: { configurable: true, value: scrollHeight },
    scrollTop: { configurable: true, value: scrollTop },
  });
  document.body.append(output);
  Object.defineProperty(document, "elementsFromPoint", {
    configurable: true,
    value: () => [output],
  });
  return output;
}

function setupNestedScroller(output = setupOutput()) {
  const host = document.createElement("div");
  const shadow = host.attachShadow({ mode: "open" });
  const scroller = document.createElement("div");
  const content = document.createElement("div");
  scroller.style.overflow = "auto";
  scroller.append(content);
  shadow.append(scroller);
  output.append(host);
  Object.defineProperties(scroller, {
    offsetWidth: { configurable: true, value: 400 },
    offsetHeight: { configurable: true, value: 240 },
    clientWidth: { configurable: true, value: 400 },
    clientHeight: { configurable: true, value: 240 },
    scrollWidth: { configurable: true, value: 800 },
    scrollHeight: { configurable: true, value: 240 },
    scrollLeft: { configurable: true, value: 0, writable: true },
    scrollTop: { configurable: true, value: 0, writable: true },
  });
  scroller.getBoundingClientRect = () => new DOMRect(20, 20, 400, 240);
  Object.defineProperty(document, "elementsFromPoint", {
    configurable: true,
    value: () => [host, output],
  });
  Object.defineProperty(shadow, "elementsFromPoint", {
    configurable: true,
    value: () => [content],
  });
  return { scroller };
}

function renderOverlay(
  selections: Array<Selection>,
  currentSelectionId: string | null,
  overrides: Partial<React.ComponentProps<typeof TabledOverlay>> = {},
  selector: TargetSelector = null,
) {
  const overlay = (next: Partial<React.ComponentProps<typeof TabledOverlay>> = {}) => (
    <NotebookDomTestProvider selector={selector}>
      <TabledOverlay
        selections={selections}
        currentSelectionId={currentSelectionId}
        shownMarkId={null}
        workflow={{ mode: "idle" }}
        busySelectionIds={new Set()}
        drawings={[]}
        onActivate={() => {}}
        onEditNote={() => {}}
        onReposition={() => {}}
        registerAdjustment={() => {}}
        releaseAdjustment={() => {}}
        {...overrides}
        {...next}
      />
    </NotebookDomTestProvider>
  );
  const { rerender } = render(overlay());
  return (next: Partial<React.ComponentProps<typeof TabledOverlay>> = {}) =>
    rerender(overlay(next));
}

/** The overlay with the target table a Lens view resolves for `selections`. */
function TabledOverlay({
  selections,
  ...props
}: Omit<React.ComponentProps<typeof SelectionOverlay>, "targets"> & {
  selections: ReadonlyArray<Selection>;
}) {
  return <SelectionOverlay targets={useTargetTable(selections)} {...props} />;
}

function markerLeft() {
  return document.querySelector<HTMLElement>("[data-marimo-lens-rect-marker]")?.style.left;
}

function markerById(id: string) {
  return document.querySelector(`[data-marimo-lens-selection-id="${id}"]`);
}

function rectMarker() {
  return document.querySelector<HTMLElement>("[data-marimo-lens-rect-marker]");
}

function southeastHandle() {
  return document.querySelector<HTMLButtonElement>('[data-handle="se"]')!;
}

function firstMarker() {
  return document.querySelector<HTMLButtonElement>('[data-marimo-lens-selection-id="selection-1"]');
}
