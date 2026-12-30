import type { DomHintBounds, RectAnchor, SelectionAnchor } from "@marimo-lens/protocol";

import { outputContentMetrics, relativeOutputBounds } from "@marimo-lens/image-capture";

import { composedParent } from "@/notebook/open-tree";
import { isHTMLElement } from "@/notebook/target-surface";

import { framePath, resolveFrame } from "./anchor-frame";
import { storedBounds } from "./dom-hint";

export type ViewportAnchor =
  | { kind: "point"; x: number; y: number }
  | { kind: "rect"; x: number; y: number; width: number; height: number };

export type ResizeHandle = "nw" | "ne" | "sw" | "se";

type ScrollFrame = {
  element: HTMLElement;
  scrollLeft: number;
  scrollTop: number;
};

export type ScrollAttachment = {
  frames: Array<ScrollFrame>;
  ancestorBaselines: Array<ScrollFrame>;
};

/**
 * Place an anchor in the viewport. An anchor on a frame, such as a chart's
 * canvas or a table row, follows that element wherever the output's layout
 * moves, resizes, or reorders it. Other anchors keep their place in the
 * output's content.
 */
export function anchorToViewport(
  output: HTMLElement,
  anchor: SelectionAnchor,
  attachment?: ScrollAttachment,
): ViewportAnchor {
  const framed = framedRect(output, anchor);
  if (framed && anchor.frame) {
    return onFrame(anchor, framed.rect, anchor.frame.bounds);
  }
  const metrics = outputContentMetrics(output);
  const nestedScroll = attachmentOffset(attachment);
  const x =
    metrics.bounds.left +
    (anchor.x * metrics.width - metrics.scrollLeft) * metrics.scaleX -
    nestedScroll.x;
  const y =
    metrics.bounds.top +
    (anchor.y * metrics.height - metrics.scrollTop) * metrics.scaleY -
    nestedScroll.y;
  if (anchor.kind === "point") {
    return { kind: "point", x, y };
  }
  return {
    kind: "rect",
    x,
    y,
    width: anchor.width * metrics.width * metrics.scaleX,
    height: anchor.height * metrics.height * metrics.scaleY,
  };
}

/** The viewport point at the center of an anchor. */
export function anchorCenter(
  output: HTMLElement,
  anchor: SelectionAnchor,
): { x: number; y: number } {
  const viewport = anchorToViewport(output, anchor);
  return viewport.kind === "point"
    ? viewport
    : { x: viewport.x + viewport.width / 2, y: viewport.y + viewport.height / 2 };
}

/**
 * Restate an anchor in the output's current layout, so moving or resizing it
 * starts from where its marker shows now.
 */
export function currentAnchor(output: HTMLElement, anchor: SelectionAnchor): SelectionAnchor {
  const framed = framedRect(output, anchor);
  if (!anchor.frame || !framed) {
    return anchor;
  }
  const viewport = onFrame(anchor, framed.rect, anchor.frame.bounds);
  const frame = {
    ...anchor.frame,
    path: framePath(framed.element, output) ?? anchor.frame.path,
    bounds: storedBounds(relativeOutputBounds(framed.element, output)),
  };
  const start = viewportToContent(output, viewport.x, viewport.y);
  if (viewport.kind === "point") {
    return { kind: "point", ...start, frame };
  }
  const end = viewportToContent(output, viewport.x + viewport.width, viewport.y + viewport.height);
  const width = end.x - start.x;
  const height = end.y - start.y;
  if (width <= 0 || height <= 0) {
    return anchor;
  }
  return { kind: "rect", ...start, width, height, frame };
}

/** Convert a viewport point to fractions of the output's scrollable content. */
export function viewportToContent(output: HTMLElement, x: number, y: number) {
  const metrics = outputContentMetrics(output);
  return {
    x: clamp(
      ((x - metrics.bounds.left) / metrics.scaleX + metrics.scrollLeft) / metrics.width,
      0,
      1,
    ),
    y: clamp(
      ((y - metrics.bounds.top) / metrics.scaleY + metrics.scrollTop) / metrics.height,
      0,
      1,
    ),
  };
}

function framedRect(
  output: HTMLElement,
  anchor: SelectionAnchor,
): { element: Element; rect: DOMRect } | null {
  const frame = anchor.frame;
  if (!frame || frame.bounds.width <= 0 || frame.bounds.height <= 0) {
    return null;
  }
  const element = resolveFrame(output, frame);
  const rect = element?.getBoundingClientRect();
  return element && rect && rect.width > 0 && rect.height > 0 ? { element, rect } : null;
}

function onFrame(anchor: SelectionAnchor, rect: DOMRect, bounds: DomHintBounds): ViewportAnchor {
  const x = rect.left + ((anchor.x - bounds.x) / bounds.width) * rect.width;
  const y = rect.top + ((anchor.y - bounds.y) / bounds.height) * rect.height;
  if (anchor.kind === "point") {
    return { kind: "point", x, y };
  }
  return {
    kind: "rect",
    x,
    y,
    width: (anchor.width / bounds.width) * rect.width,
    height: (anchor.height / bounds.height) * rect.height,
  };
}

/**
 * The part of a marker that shows inside its output and the scroll frames it
 * moves with, or null when none of it shows. A rect clips to the visible part
 * of its region, so a region wider than a narrow output still marks what shows.
 * A region that shows whole, give or take sub-pixel rounding, comes back as is.
 */
export function visiblePart(
  output: HTMLElement,
  viewport: ViewportAnchor,
  attachment?: ScrollAttachment,
): ViewportAnchor | null {
  const clipBounds = [
    output.getBoundingClientRect(),
    ...(attachment?.frames.map(({ element }) => element.getBoundingClientRect()) ?? []),
  ];
  if (viewport.kind === "point") {
    return clipBounds.every((bounds) => contains(bounds, viewport.x, viewport.y, 0, 0))
      ? viewport
      : null;
  }
  let left = viewport.x;
  let top = viewport.y;
  let right = viewport.x + viewport.width;
  let bottom = viewport.y + viewport.height;
  for (const bounds of clipBounds) {
    left = Math.max(left, bounds.left);
    top = Math.max(top, bounds.top);
    right = Math.min(right, bounds.right);
    bottom = Math.min(bottom, bounds.bottom);
  }
  if (right - left < MIN_VISIBLE || bottom - top < MIN_VISIBLE) {
    return null;
  }
  const whole =
    left - viewport.x <= EDGE_TOLERANCE &&
    top - viewport.y <= EDGE_TOLERANCE &&
    viewport.x + viewport.width - right <= EDGE_TOLERANCE &&
    viewport.y + viewport.height - bottom <= EDGE_TOLERANCE;
  return whole
    ? viewport
    : { kind: "rect", x: left, y: top, width: right - left, height: bottom - top };
}

/**
 * Attach a marker to the scroll frames between `element` and the output whose
 * scrollable content holds its whole region, so it moves with them. A frame
 * the region extends past neither moves nor clips the marker. `region` is the
 * anchor placed with every frame at its baseline scroll, as
 * `anchorToViewport(output, anchor)` places it.
 */
export function attachToNestedScroll(
  output: HTMLElement,
  element: Element,
  region: ViewportAnchor,
  previous?: ScrollAttachment,
): ScrollAttachment {
  const frames: Array<ScrollFrame> = [];
  const ancestorBaselines: Array<ScrollFrame> = [];
  const previousBaselines = new Map(
    previous?.ancestorBaselines.map((baseline) => [baseline.element, baseline]),
  );
  let current: Element | null = element;
  while (current && current !== output) {
    if (isHTMLElement(current)) {
      const previousBaseline = previousBaselines.get(current);
      const baseline = {
        element: current,
        scrollLeft: previousBaseline?.scrollLeft ?? current.scrollLeft,
        scrollTop: previousBaseline?.scrollTop ?? current.scrollTop,
      };
      ancestorBaselines.push(baseline);
      if (isScrollFrame(current) && holdsRegion(baseline, region)) {
        frames.push(baseline);
      }
    }
    current = composedParent(current);
  }
  return current === output ? { frames, ancestorBaselines } : { frames: [], ancestorBaselines: [] };
}

export function translateAnchor(
  output: HTMLElement,
  anchor: SelectionAnchor,
  deltaX: number,
  deltaY: number,
): SelectionAnchor {
  const metrics = outputContentMetrics(output);
  const dx = deltaX / metrics.scaleX / metrics.width;
  const dy = deltaY / metrics.scaleY / metrics.height;
  if (anchor.kind === "point") {
    return {
      kind: "point",
      x: clamp(anchor.x + dx, 0, 1),
      y: clamp(anchor.y + dy, 0, 1),
    };
  }
  return {
    ...anchor,
    x: clamp(anchor.x + dx, 0, 1 - anchor.width),
    y: clamp(anchor.y + dy, 0, 1 - anchor.height),
  } satisfies RectAnchor;
}

export function resizeRectAnchor(
  output: HTMLElement,
  anchor: RectAnchor,
  handle: ResizeHandle,
  deltaX: number,
  deltaY: number,
): RectAnchor {
  const metrics = outputContentMetrics(output);
  const dx = deltaX / metrics.scaleX / metrics.width;
  const dy = deltaY / metrics.scaleY / metrics.height;
  let left = anchor.x;
  let right = anchor.x + anchor.width;
  let top = anchor.y;
  let bottom = anchor.y + anchor.height;
  const minimumWidth = Math.max(Number.EPSILON, 12 / metrics.width);
  const minimumHeight = Math.max(Number.EPSILON, 12 / metrics.height);

  if (handle.endsWith("w")) {
    const width = Math.min(minimumWidth, right);
    left = clamp(left + dx, 0, right - width);
  } else {
    const width = Math.min(minimumWidth, 1 - left);
    right = clamp(right + dx, left + width, 1);
  }
  if (handle.startsWith("n")) {
    const height = Math.min(minimumHeight, bottom);
    top = clamp(top + dy, 0, bottom - height);
  } else {
    const height = Math.min(minimumHeight, 1 - top);
    bottom = clamp(bottom + dy, top + height, 1);
  }

  return {
    kind: "rect",
    x: left,
    y: top,
    width: right - left,
    height: bottom - top,
  };
}

function clamp(value: number, minimum: number, maximum: number): number {
  return Math.min(maximum, Math.max(minimum, value));
}

// Sub-pixel layout rounding leaves a region flush with its output a fraction
// of a pixel outside it, so containment allows one pixel.
const EDGE_TOLERANCE = 1;
const MIN_VISIBLE = 2;

function contains(bounds: DOMRect, x: number, y: number, width: number, height: number) {
  return (
    x >= bounds.left - EDGE_TOLERANCE &&
    y >= bounds.top - EDGE_TOLERANCE &&
    x + width <= bounds.right + EDGE_TOLERANCE &&
    y + height <= bounds.bottom + EDGE_TOLERANCE
  );
}

/** Whether a frame's scrollable content, at its baseline scroll, holds the region. */
function holdsRegion(
  { element: frame, scrollLeft, scrollTop }: ScrollFrame,
  region: ViewportAnchor,
) {
  const bounds = frame.getBoundingClientRect();
  const scaleX = frame.offsetWidth > 0 && bounds.width > 0 ? bounds.width / frame.offsetWidth : 1;
  const scaleY =
    frame.offsetHeight > 0 && bounds.height > 0 ? bounds.height / frame.offsetHeight : 1;
  const content = new DOMRect(
    bounds.left + (frame.clientLeft - scrollLeft) * scaleX,
    bounds.top + (frame.clientTop - scrollTop) * scaleY,
    Math.max(frame.scrollWidth, frame.clientWidth) * scaleX,
    Math.max(frame.scrollHeight, frame.clientHeight) * scaleY,
  );
  return region.kind === "point"
    ? contains(content, region.x, region.y, 0, 0)
    : contains(content, region.x, region.y, region.width, region.height);
}

function attachmentOffset(attachment?: ScrollAttachment) {
  let x = 0;
  let y = 0;
  for (const frame of attachment?.frames ?? []) {
    const bounds = frame.element.getBoundingClientRect();
    const scaleX =
      frame.element.offsetWidth > 0 && bounds.width > 0
        ? bounds.width / frame.element.offsetWidth
        : 1;
    const scaleY =
      frame.element.offsetHeight > 0 && bounds.height > 0
        ? bounds.height / frame.element.offsetHeight
        : 1;
    x += (frame.element.scrollLeft - frame.scrollLeft) * scaleX;
    y += (frame.element.scrollTop - frame.scrollTop) * scaleY;
  }
  return { x, y };
}

function isScrollFrame(element: HTMLElement): boolean {
  const ownerWindow = element.ownerDocument.defaultView;
  if (!ownerWindow) {
    return false;
  }
  const style = ownerWindow.getComputedStyle(element);
  return (
    (element.scrollWidth > element.clientWidth &&
      (acceptsScroll(style.overflowX) || acceptsScroll(style.overflow))) ||
    (element.scrollHeight > element.clientHeight &&
      (acceptsScroll(style.overflowY) || acceptsScroll(style.overflow)))
  );
}

function acceptsScroll(overflow: string): boolean {
  return overflow === "auto" || overflow === "scroll";
}

export function sameAnchor(left: SelectionAnchor, right: SelectionAnchor): boolean {
  return JSON.stringify(left) === JSON.stringify(right);
}
