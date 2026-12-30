import type { DomHint, DomHintBounds, SelectionAnchor } from "@marimo-lens/protocol";

import { relativeOutputBounds } from "@marimo-lens/image-capture";
import { boundedUtf16 } from "@marimo-lens/protocol";

import { composedParent, descendantElements, isShadowRoot } from "@/notebook/open-tree";
import { itemText, normalizeText, shownText } from "@/notebook/output-text";
import { isHTMLElement, isLensUi } from "@/notebook/target-surface";

const MAX_TEXT_LENGTH = 240;
const MAX_LABEL_LENGTH = 160;
const MAX_PATH_LENGTH = 240;
const MAX_PATH_DEPTH = 6;
const MAX_SHORT_TEXT = 40;
// A box drawn around a row or a card overshoots it by a few pixels.
export const COVER_TOLERANCE = 0.02;

/**
 * Describe the element a selection is on: its text, the text around it, such
 * as the row of a table cell or the label beside a bar, and a table cell's
 * column heading, so the agent reads what the analyst saw.
 */
export function collectDomHint(element: Element, output: HTMLElement): DomHint {
  const role = boundedAttribute(element, "role");
  const ariaLabel = boundedAttribute(element, "aria-label");
  const title = boundedAttribute(element, "title");
  const text = boundedUtf16(normalizeText(contentText(element)), MAX_TEXT_LENGTH);
  const path = boundedUtf16(elementPath(element, output), MAX_PATH_LENGTH);
  return compact({
    tag: element.tagName.toLowerCase(),
    role,
    ariaLabel,
    title,
    text,
    context: surroundingText(element, output),
    column: columnHeading(element),
    path,
    bounds: storedBounds(relativeOutputBounds(element, output)),
  });
}

/**
 * Bounds as a selection stores them, floored to four decimals: a tenth of a
 * pixel on a 1,000 px output. Every open selection shares one state budget,
 * so the digits past that would cost room for selections.
 */
export function storedBounds(bounds: DomHintBounds): DomHintBounds {
  return {
    x: floorFraction(bounds.x),
    y: floorFraction(bounds.y),
    width: floorFraction(bounds.width),
    height: floorFraction(bounds.height),
  };
}

/**
 * The element a selection is on: for a point, the element under it, and for
 * a region, the smallest element around the element under its center that
 * holds the whole region, such as the table row a box is drawn around.
 */
export function selectedElement(
  under: Element,
  output: HTMLElement,
  anchor: SelectionAnchor,
): Element {
  if (anchor.kind === "point") {
    return under;
  }
  for (let current: Element | null = under; current && current !== output;) {
    if (holds(relativeOutputBounds(current, output), anchor, COVER_TOLERANCE)) {
      return current;
    }
    current = composedParent(current);
  }
  return output;
}

/** Whether `bounds`, in output fractions, hold all of `anchor` within `tolerance`. */
export function holds(bounds: DomHintBounds, anchor: SelectionAnchor, tolerance: number): boolean {
  if (bounds.width <= 0 || bounds.height <= 0) {
    return false;
  }
  const right = anchor.x + (anchor.kind === "rect" ? anchor.width : 0);
  const bottom = anchor.y + (anchor.kind === "rect" ? anchor.height : 0);
  return (
    anchor.x >= bounds.x - tolerance &&
    anchor.y >= bounds.y - tolerance &&
    right <= bounds.x + bounds.width + tolerance &&
    bottom <= bounds.y + bounds.height + tolerance
  );
}

/**
 * The smallest element inside `output` whose box holds a viewport point.
 * It reads layout boxes rather than hit testing, so it finds the element
 * while the output is scrolled out of view.
 */
export function elementUnder(output: HTMLElement, point: { x: number; y: number }) {
  let under: Element | null = null;
  let underArea = Number.POSITIVE_INFINITY;
  for (const element of descendantElements(output)) {
    if (isLensUi(element)) {
      continue;
    }
    const box = element.getBoundingClientRect();
    const area = box.width * box.height;
    if (
      area > 0 &&
      area <= underArea &&
      point.x >= box.left &&
      point.x <= box.right &&
      point.y >= box.top &&
      point.y <= box.bottom
    ) {
      under = element;
      underArea = area;
    }
  }
  return under;
}

/**
 * The text around an element whose own text is too short to say what it is,
 * such as a number, a bar, or a value on a card: the text of the nearest
 * repeated item around it that shows more, such as its table row, funnel
 * step, or card. A row or sentence names itself.
 */
function surroundingText(element: Element, output: HTMLElement): string | undefined {
  if (element === output || shownText(element, MAX_SHORT_TEXT).length > MAX_SHORT_TEXT) {
    return undefined;
  }
  return itemText(element, output, MAX_TEXT_LENGTH);
}

/** The heading of the table column that holds `element`, if any. */
function columnHeading(element: Element): string | undefined {
  const cell = element.closest("td, th");
  const row = cell?.parentElement;
  const table = cell?.closest("table");
  if (!cell || !row || !table || !("cellIndex" in cell)) {
    return undefined;
  }
  const heading = table.querySelector("thead tr")?.children[Number(cell.cellIndex)];
  if (!heading || heading === cell) {
    return undefined;
  }
  return boundedUtf16(shownText(heading), MAX_LABEL_LENGTH) || undefined;
}

function elementPath(element: Element, output: HTMLElement): string {
  if (element === output) {
    return output.tagName.toLowerCase();
  }
  const parts: Array<string> = [];
  let current: Element | null = element;
  while (current && current !== output && parts.length < MAX_PATH_DEPTH) {
    parts.unshift(pathPart(current));
    const root = current.getRootNode();
    if (current.parentElement) {
      current = current.parentElement;
    } else if (isShadowRoot(root)) {
      parts.unshift("::shadow");
      current = root.host;
    } else {
      current = null;
    }
  }
  return parts.join(" > ");
}

function pathPart(element: Element): string {
  const tag = element.tagName.toLowerCase();
  const parent = element.parentElement;
  if (!parent) {
    return tag;
  }
  const siblings = Array.from(parent.children).filter((child) => child.tagName === element.tagName);
  if (siblings.length <= 1) {
    return tag;
  }
  return `${tag}:nth-of-type(${siblings.indexOf(element) + 1})`;
}

function boundedAttribute(element: Element, name: string): string | undefined {
  const value = boundedUtf16(normalizeText(element.getAttribute(name) ?? ""), MAX_LABEL_LENGTH);
  return value || undefined;
}

/** The text the browser renders for `element`, or its shown text where it has no `innerText`, as SVG has. */
function contentText(element: Element): string {
  const renderedText = isHTMLElement(element) ? element.innerText : undefined;
  return renderedText ?? shownText(element);
}

function compact(hint: DomHint): DomHint {
  const compacted: DomHint = { tag: hint.tag };
  if (hint.role) {
    compacted.role = hint.role;
  }
  if (hint.ariaLabel) {
    compacted.ariaLabel = hint.ariaLabel;
  }
  if (hint.title) {
    compacted.title = hint.title;
  }
  if (hint.text) {
    compacted.text = hint.text;
  }
  if (hint.context) {
    compacted.context = hint.context;
  }
  if (hint.column) {
    compacted.column = hint.column;
  }
  if (hint.path) {
    compacted.path = hint.path;
  }
  if (hint.bounds) {
    compacted.bounds = hint.bounds;
  }
  return compacted;
}

function floorFraction(value: number) {
  return Math.floor(value * 10_000 + 1e-9) / 10_000;
}
