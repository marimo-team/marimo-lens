import type { AnchorFrame, SelectionAnchor } from "@marimo-lens/protocol";

import { relativeOutputBounds } from "@marimo-lens/image-capture";

import { composedParent, descendantElements, isShadowRoot } from "@/notebook/open-tree";
import { compactText, elementsWithText, shownText, showsText } from "@/notebook/output-text";

import { COVER_TOLERANCE, holds, storedBounds } from "./dom-hint";

// Elements that keep their own size while the output around them reflows, so
// a mark placed on them stays on the same part when the output resizes.
const FRAME_TAGS = new Set(["canvas", "img", "video", "iframe"]);
const MAX_PATH_LENGTH = 240;
const MAX_PATH_DEPTH = 16;
const MAX_FRAME_TEXT = 240;
// Rounding in layout can put a mark's edge a hair outside its frame.
const TOLERANCE = 0.002;
const SHADOW = "::shadow";

/**
 * Return the frame of a mark: the canvas, image, video, iframe, or outermost
 * SVG under it that contains the whole mark, or else the nearest element
 * around it that shows text and holds the mark, such as a table row, list
 * item, or card. A mark on no such element keeps its place in the output.
 */
function anchorFrame(
  detail: Element,
  output: HTMLElement,
  anchor: SelectionAnchor,
): AnchorFrame | undefined {
  let graphic: Element | null = null;
  for (let current: Element | null = detail; current && current !== output;) {
    if (current.localName === "svg") {
      graphic = current;
    } else if (graphic === null && FRAME_TAGS.has(current.localName)) {
      graphic = current;
      break;
    }
    current = composedParent(current);
  }
  if (graphic) {
    const path = framePath(graphic, output);
    const bounds = relativeOutputBounds(graphic, output);
    return path && holds(bounds, anchor, TOLERANCE)
      ? { path, bounds: storedBounds(bounds) }
      : undefined;
  }
  for (let current: Element | null = detail; current && current !== output;) {
    const text = shownText(current, MAX_FRAME_TEXT);
    if (text.length > MAX_FRAME_TEXT) {
      return undefined;
    }
    const bounds = relativeOutputBounds(current, output);
    if (compactText(text) && holds(bounds, anchor, COVER_TOLERANCE)) {
      const path = framePath(current, output);
      return path ? { path, bounds: storedBounds(bounds), text } : undefined;
    }
    current = composedParent(current);
  }
  return undefined;
}

/** Return `anchor` on the frame of the element under it, or on the output alone. */
export function framedAnchor(
  anchor: SelectionAnchor,
  detail: Element,
  output: HTMLElement,
): SelectionAnchor {
  const bare: SelectionAnchor =
    anchor.kind === "point"
      ? { kind: "point", x: anchor.x, y: anchor.y }
      : { kind: "rect", x: anchor.x, y: anchor.y, width: anchor.width, height: anchor.height };
  const frame = anchorFrame(detail, output, bare);
  return frame ? { ...bare, frame } : bare;
}

/**
 * Return an agent's `anchor` on the smallest chart or image inside `output`
 * that holds it, found by geometry, or else on the row, card, or other
 * element around `selected` that shows text and holds it. The mark then
 * follows that element when the output reflows or reorders.
 */
export function anchorOnFrameIn(
  anchor: SelectionAnchor,
  output: HTMLElement,
  selected: Element | null,
): SelectionAnchor {
  const frames: Array<{ frame: AnchorFrame; area: number }> = [];
  for (const element of descendantElements(output)) {
    if (element.localName !== "svg" && !FRAME_TAGS.has(element.localName)) {
      continue;
    }
    const frame = anchorFrame(element, output, anchor);
    if (frame) {
      frames.push({ frame, area: frame.bounds.width * frame.bounds.height });
    }
  }
  const smallest = frames.sort((left, right) => left.area - right.area)[0]?.frame;
  const frame = smallest ?? (selected ? anchorFrame(selected, output, anchor) : undefined);
  return frame ? { ...anchor, frame } : anchor;
}

/**
 * Find a frame's element under `output`: the element its path names, or,
 * when that element shows other text because the output reordered, the one
 * element of the same kind that shows the frame's text. A frame whose text
 * the output no longer shows has no element.
 */
export function resolveFrame(output: HTMLElement, frame: AnchorFrame): Element | null {
  const element = elementAtPath(output, frame.path);
  if (frame.text === undefined) {
    return element;
  }
  const text = compactText(frame.text);
  if (element && showsText(element, text)) {
    return element;
  }
  const tag = frame.path.split(" > ").at(-1)?.replace(/:.*$/, "");
  if (!tag) {
    return null;
  }
  const [match, ...others] = elementsWithText(output, tag, frame.text);
  return match && others.length === 0 ? match : null;
}

function elementAtPath(output: HTMLElement, path: string): Element | null {
  let node: Element | ShadowRoot = output;
  for (const part of path.split(" > ")) {
    if (part === SHADOW) {
      if (!("shadowRoot" in node) || !node.shadowRoot) {
        return null;
      }
      node = node.shadowRoot;
      continue;
    }
    const match = /^([a-z][\w-]*)(?::nth-of-type\((\d+)\))?$/.exec(part);
    if (!match) {
      return null;
    }
    const [, tag, nth] = match;
    const element: Element | undefined = Array.from(node.children).filter(
      (child) => child.localName === tag,
    )[Number(nth ?? 1) - 1];
    if (!element) {
      return null;
    }
    node = element;
  }
  return node === output || isShadowRoot(node) ? null : node;
}

/** The path of `frame` under `output`, or null when it is too deep or long. */
export function framePath(frame: Element, output: HTMLElement): string | null {
  const parts: Array<string> = [];
  let current: Element = frame;
  while (current !== output) {
    if (parts.length >= MAX_PATH_DEPTH) {
      return null;
    }
    const root = current.getRootNode();
    const parent = current.parentElement ?? (isShadowRoot(root) ? root : null);
    if (!parent) {
      return null;
    }
    parts.unshift(pathPart(current, parent));
    if (isShadowRoot(parent)) {
      parts.unshift(SHADOW);
      current = parent.host;
    } else {
      current = parent;
    }
  }
  const path = parts.join(" > ");
  return path && path.length <= MAX_PATH_LENGTH ? path : null;
}

function pathPart(element: Element, parent: Element | ShadowRoot): string {
  const tag = element.localName;
  const siblings = Array.from(parent.children).filter((child) => child.localName === tag);
  return siblings.length <= 1 ? tag : `${tag}:nth-of-type(${siblings.indexOf(element) + 1})`;
}
