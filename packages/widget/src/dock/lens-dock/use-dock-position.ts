import type { RefObject } from "react";

import { useLayoutEffect, useRef } from "react";

import type { ViewportBounds } from "@/notebook/viewport";

import { useNotebookDom } from "@/notebook/notebook-dom-context";
import { isElement, isShadowRoot } from "@/notebook/open-tree";
import { observeVisibleViewport } from "@/notebook/viewport";

const POSITION_KEY = "marimo-lens:dock-position:v2";
/** Overlap below this is rounding, as a dock resting against a control has. */
const SUBPIXEL = 0.1;
type Position = { x: number; y: number };
type Drag = {
  id: number;
  handle: HTMLElement;
  start: Position;
  origin: Position;
  previous: Position | null;
  moved: boolean;
};

/**
 * Place the dock and let the analyst move it. Position is a browser
 * preference, independent of notebook and selection state. When the dock
 * expands or collapses, it lays out again before the browser paints, so it
 * never shows a frame at the other shape's place.
 */
export function useDockPosition(ref: RefObject<HTMLElement | null>, expanded: boolean) {
  const dom = useNotebookDom();
  const relayout = useRef<(() => void) | null>(null);
  useLayoutEffect(() => relayout.current?.(), [expanded]);
  useLayoutEffect(() => {
    const dock = ref.current;
    if (!dock) {
      return;
    }
    const win = dom.window;
    // The analyst's position as fractions of the dock's travel, or null while
    // the dock rests on top of marimo's controls.
    let position = readPosition(win);
    let point = { x: 0, y: 0 };
    let visibleBounds = { left: 0, top: 0, right: win.innerWidth, bottom: win.innerHeight };
    // The dock moves anywhere in `area` outside marimo's floating controls,
    // which draw above it. Its panels lay out in `bounds`, which keeps them
    // clear of those controls too.
    let area = visibleBounds;
    let bounds = visibleBounds;
    let column = dom.controlColumn();
    let controls = dom.floatingControls();
    let edge = 16;
    let width = 0;
    let height = 0;
    let frame = 0;
    let drag: Drag | null = null;
    let suppressClick = false;

    const travel = () => ({
      x: Math.max(0, area.right - area.left - width - edge * 2),
      y: Math.max(0, area.bottom - area.top - height - edge * 2),
    });
    const paint = () => {
      frame = 0;
      if (drag?.moved) {
        dock.style.transform = `translate3d(${point.x - drag.origin.x}px, ${point.y - drag.origin.y}px, 0)`;
      } else {
        dock.style.left = `${point.x}px`;
        dock.style.top = `${point.y}px`;
        dock.style.transform = "";
      }
      dock.style.setProperty("--ml-dock-x", `${point.x}px`);
      // The dock's half of the viewport decides the sheet's side, and nothing
      // the sheet lists does, so it never flips while open or as rows come
      // and go: a dock in the lower half opens it above, in the upper half below.
      const above = point.y - bounds.top - edge - 8;
      const below = bounds.bottom - point.y - height - edge - 8;
      const lower = point.y + height / 2 > (bounds.top + bounds.bottom) / 2;
      dock.dataset.placement = lower ? "above" : "below";
      dock.dataset.side = point.x + width / 2 > (bounds.left + bounds.right) / 2 ? "right" : "left";
      dock.style.setProperty("--ml-dock-space", `${Math.max(0, lower ? above : below)}px`);
    };
    // Until the analyst moves it, the dock rests on top of marimo's
    // bottom-right control column, right-aligned with it like one more of its
    // buttons, so the expanded bar grows to the left. A page without the
    // column rests it in the bottom-right corner.
    const rest = (): Position =>
      column
        ? { x: column.rect.right - width, y: column.rect.top - column.gap - height }
        : { x: area.right - edge - width, y: area.bottom - edge - height };
    const onControl = ({ x, y }: Position) =>
      controls.some(
        (control) =>
          x < control.right - SUBPIXEL &&
          x + width > control.left + SUBPIXEL &&
          y < control.bottom - SUBPIXEL &&
          y + height > control.top + SUBPIXEL,
      );
    // A dock placed on marimo's floating controls leaves them the shortest
    // way that stays in `area`, so it rests beside them, never under them.
    // The way out ends at the edge of a control, or in a corner between two.
    const clear = (next: Position): Position => {
      if (!onControl(next)) {
        return next;
      }
      const range = travel();
      const distance = ({ x, y }: Position) => Math.abs(x - next.x) + Math.abs(y - next.y);
      const columns = [next.x, ...controls.flatMap(({ left, right }) => [left - width, right])];
      const rows = [next.y, ...controls.flatMap(({ top, bottom }) => [top - height, bottom])];
      const exits = columns
        .flatMap((x) => rows.map((y) => ({ x, y })))
        .filter(
          ({ x, y }) =>
            x >= area.left + edge &&
            x <= area.left + edge + range.x &&
            y >= area.top + edge &&
            y <= area.top + edge + range.y,
        )
        .filter((exit) => !onControl(exit));
      return exits.sort((one, other) => distance(one) - distance(other))[0] ?? next;
    };
    const move = (next: Position, immediate = false) => {
      const range = travel();
      point = clear({
        x: Math.max(area.left + edge, Math.min(area.left + edge + range.x, next.x)),
        y: Math.max(area.top + edge, Math.min(area.top + edge + range.y, next.y)),
      });
      if (immediate) {
        if (frame) {
          win.cancelAnimationFrame(frame);
        }
        paint();
      } else if (!frame) {
        frame = win.requestAnimationFrame(paint);
      }
    };
    const save = () => {
      const range = travel();
      position = {
        x: range.x ? (point.x - area.left - edge) / range.x : (position?.x ?? 1),
        y: range.y ? (point.y - area.top - edge) / range.y : (position?.y ?? 1),
      };
      try {
        win.localStorage.setItem(POSITION_KEY, JSON.stringify(position));
      } catch {
        // Storage may be disabled in an embedded notebook; movement still works.
      }
    };
    const forget = () => {
      try {
        win.localStorage.removeItem(POSITION_KEY);
      } catch {
        // Storage may be disabled in an embedded notebook; the dock still rests.
      }
    };
    // marimo adds and removes buttons in its column, and its outline grows
    // with the notebook's headings, which can reach a dock at rest.
    const follow = () => {
      const next = dom.floatingControls();
      if (
        !drag &&
        (next.length !== controls.length ||
          next.some((control, index) => !sameRect(control, controls[index])))
      ) {
        layout();
      }
    };
    const layout = () => {
      edge = win.innerWidth <= 640 ? 12 : 16;
      const safeBottom =
        Number.parseFloat(win.getComputedStyle(dock).getPropertyValue("--ml-safe-area-bottom")) ||
        0;
      const visible = (rect: ViewportBounds) => ({
        left: Math.max(visibleBounds.left, rect.left),
        top: Math.max(visibleBounds.top, rect.top),
        right: Math.min(visibleBounds.right, rect.right),
        bottom: Math.min(visibleBounds.bottom, rect.bottom) - Math.max(0, safeBottom - edge),
      });
      area = visible(dom.viewportBounds());
      bounds = visible(dom.layoutBounds());
      column = dom.controlColumn();
      controls = dom.floatingControls();
      // The fractional size, as marimo's rem-sized buttons have one, so the
      // dock lines up with them to the subpixel.
      ({ width, height } = dock.getBoundingClientRect());
      dock.style.setProperty("--ml-dock-viewport-right", `${bounds.right}px`);
      dock.style.setProperty("--ml-dock-viewport-width", `${bounds.right - bounds.left}px`);
      dock.style.setProperty("--ml-dock-viewport-left", `${bounds.left}px`);
      if (!drag) {
        const range = travel();
        point = position
          ? {
              x: area.left + edge + position.x * range.x,
              y: area.top + edge + position.y * range.y,
            }
          : rest();
      }
      move(point, true);
    };
    const finish = (cancelled: boolean) => {
      if (!drag) {
        return;
      }
      const ended = drag;
      drag = null;
      dock.removeAttribute("data-dragging");
      if (ended.moved) {
        suppressClick = true;
        if (cancelled) {
          position = ended.previous;
          layout();
        } else {
          save();
          move(point, true);
        }
      }
      if (ended.handle.hasPointerCapture(ended.id)) {
        ended.handle.releasePointerCapture(ended.id);
      }
    };
    const down = (event: PointerEvent) => {
      if (!drag) {
        suppressClick = false;
      }
      const handle = isElement(event.target)
        ? event.target.closest<HTMLElement>("[data-ml-dock-drag]")
        : null;
      if (!handle || event.button !== 0 || !event.isPrimary || drag) {
        return;
      }
      layout();
      drag = {
        id: event.pointerId,
        handle,
        start: { x: event.clientX, y: event.clientY },
        origin: point,
        previous: position,
        moved: false,
      };
    };
    const pointerMove = (event: PointerEvent) => {
      if (!drag || event.pointerId !== drag.id) {
        return;
      }
      const dx = event.clientX - drag.start.x;
      const dy = event.clientY - drag.start.y;
      if (!drag.moved) {
        if (Math.hypot(dx, dy) < 4) {
          return;
        }
        drag.moved = true;
        dock.dataset.dragging = "true";
        // Capture only once the pointer moves, so a press on one of the
        // bar's controls still clicks it.
        drag.handle.setPointerCapture(drag.id);
      }
      move({ x: drag.origin.x + dx, y: drag.origin.y + dy });
    };
    const up = (event: PointerEvent) => {
      if (event.pointerId !== drag?.id) {
        return;
      }
      if (event.type === "pointerup") {
        pointerMove(event);
      }
      finish(event.type === "pointercancel");
    };
    const click = (event: MouseEvent) => {
      if (!suppressClick || event.detail === 0) {
        return;
      }
      suppressClick = false;
      event.preventDefault();
      event.stopPropagation();
    };
    const keydown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && drag) {
        event.preventDefault();
        event.stopPropagation();
        finish(true);
        return;
      }
      // Arrow keys move the dock while the bar or the collapsed tab itself
      // has focus, and leave the arrow keys of its controls alone.
      if (!isElement(event.target) || !event.target.matches("[data-ml-dock-drag]")) {
        return;
      }
      const step = event.shiftKey ? 40 : 10;
      const delta = new Map([
        ["ArrowLeft", { x: -step, y: 0 }],
        ["ArrowRight", { x: step, y: 0 }],
        ["ArrowUp", { x: 0, y: -step }],
        ["ArrowDown", { x: 0, y: step }],
      ]).get(event.key);
      if (event.key !== "Home" && !delta) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      finish(true);
      if (event.key === "Home") {
        position = null;
        forget();
        layout();
      } else if (delta) {
        move({ x: point.x + delta.x, y: point.y + delta.y });
        save();
      }
    };
    const blur = () => finish(false);
    const resize = () => {
      visibleBounds = { left: 0, top: 0, right: win.innerWidth, bottom: win.innerHeight };
      finish(true);
      layout();
    };
    layout();
    const observer = new win.ResizeObserver(layout);
    observer.observe(dock);
    const root = dom.uiRoot;
    const stopViewport = isShadowRoot(root)
      ? observeVisibleViewport(root.host, (rect) => {
          visibleBounds = rect;
          layout();
        })
      : () => {};
    relayout.current = layout;
    const stopPane = dom.subscribeViewport(layout);
    const stopFollow = dom.subscribeLayout(follow);
    dock.addEventListener("pointerdown", down);
    // Keep tracking outside the dock even if the host releases pointer capture.
    win.addEventListener("pointermove", pointerMove, true);
    win.addEventListener("pointerup", up, true);
    win.addEventListener("pointercancel", up, true);
    dock.addEventListener("click", click, true);
    dock.addEventListener("keydown", keydown, true);
    win.addEventListener("blur", blur);
    win.addEventListener("resize", resize);
    return () => {
      relayout.current = null;
      finish(true);
      if (frame) {
        win.cancelAnimationFrame(frame);
      }
      observer.disconnect();
      stopViewport();
      stopPane();
      stopFollow();
      dock.removeEventListener("pointerdown", down);
      win.removeEventListener("pointermove", pointerMove, true);
      win.removeEventListener("pointerup", up, true);
      win.removeEventListener("pointercancel", up, true);
      dock.removeEventListener("click", click, true);
      dock.removeEventListener("keydown", keydown, true);
      win.removeEventListener("blur", blur);
      win.removeEventListener("resize", resize);
    };
  }, [dom, ref]);
}

function sameRect(one: DOMRect, other: DOMRect): boolean {
  return (
    one.x === other.x &&
    one.y === other.y &&
    one.width === other.width &&
    one.height === other.height
  );
}

function readPosition(win: Window): Position | null {
  try {
    const saved: unknown = JSON.parse(win.localStorage.getItem(POSITION_KEY) ?? "null");
    if (
      saved &&
      typeof saved === "object" &&
      "x" in saved &&
      "y" in saved &&
      typeof saved.x === "number" &&
      typeof saved.y === "number" &&
      Number.isFinite(saved.x) &&
      Number.isFinite(saved.y) &&
      saved.x >= 0 &&
      saved.x <= 1 &&
      saved.y >= 0 &&
      saved.y <= 1
    ) {
      return { x: saved.x, y: saved.y };
    }
  } catch {
    // A missing, malformed, or inaccessible preference rests the dock.
  }
  return null;
}
