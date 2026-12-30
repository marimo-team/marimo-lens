import type { DomSelectionTarget } from "@marimo-lens/protocol";

import type { NotebookDomAdapter } from "@/notebook/notebook-dom";

import { insertAfter } from "@/notebook/surface-placement";
import { isHTMLElement } from "@/notebook/target-surface";

// Parents whose content model or layout breaks under an added block: table
// parts, lists, form option lists, and phrasing containers.
const UNSAFE_PARENTS = new Set([
  "TABLE",
  "THEAD",
  "TBODY",
  "TFOOT",
  "TR",
  "COLGROUP",
  "UL",
  "OL",
  "DL",
  "MENU",
  "SELECT",
  "OPTGROUP",
  "DATALIST",
  "PICTURE",
  "P",
  "BUTTON",
  "LABEL",
  "A",
]);

// A block placed in these parents starts a line of its own below the target.
const FLOW_DISPLAYS = new Set(["block", "flow-root", "list-item", "inline-block"]);

// How far a receipt climbs from a target it cannot follow, as a table row or an
// inline label, before it shows in the requests sheet alone.
const MAX_CLIMB = 4;

/**
 * Place `host` after the live element of a receipt's DOM `target`, or remove
 * it when this document does not show that target in the view it was made in.
 * A target inside a table, a list, an SVG, or an inline
 * run places the receipt after its nearest ancestor a block can follow, at
 * most a few levels up. The receipt goes only into a parent inside the view's
 * content root and notebook source, so it never climbs past them, past a
 * `data-marimo-lens-output` render region around the target, or to the
 * document body. Placement
 * only moves the host when its place changed, so a pass that finds it placed
 * changes nothing and schedules no further pass.
 */
export function placeTargetReceipt(
  dom: NotebookDomAdapter,
  host: HTMLElement,
  target: DomSelectionTarget,
): void {
  const element = dom.getTarget(target)?.element;
  const anchor = element ? receiptAnchor(dom, element) : null;
  if (anchor) {
    insertAfter(anchor, host);
  } else {
    host.remove();
  }
}

function receiptAnchor(dom: NotebookDomAdapter, element: HTMLElement): HTMLElement | null {
  const { body, documentElement } = element.ownerDocument;
  let current: HTMLElement = element;
  for (let level = 0; level <= MAX_CLIMB; level += 1) {
    const parent = current.parentElement;
    if (
      current === body ||
      current === documentElement ||
      !isHTMLElement(parent) ||
      !dom.inView(parent)
    ) {
      return null;
    }
    if (followable(current, parent)) {
      return current;
    }
    // A render region around the target keeps its receipt. The target can be
    // one itself, such as a value inside a sentence.
    if (level > 0 && current.matches("[data-marimo-lens-output]")) {
      return null;
    }
    current = parent;
  }
  return null;
}

/** Whether a block placed right after `element` in `parent` sits below it. */
function followable(element: HTMLElement, parent: HTMLElement): boolean {
  if (UNSAFE_PARENTS.has(parent.tagName)) {
    return false;
  }
  const view = element.ownerDocument.defaultView;
  if (!view) {
    return false;
  }
  const own = view.getComputedStyle(element).display;
  return (
    !own.startsWith("inline") &&
    !own.startsWith("table-") &&
    own !== "contents" &&
    stacksBelow(view.getComputedStyle(parent))
  );
}

/**
 * Whether `parent` lays a block added after a child out below that child: in
 * normal flow, as the next item of a flex column that does not wrap, or as
 * the next row of a grid with one column that fills rows first, as a page
 * that lays out its results in a single-column grid does.
 */
function stacksBelow(parent: CSSStyleDeclaration): boolean {
  const value = (property: string) => parent.getPropertyValue(property).trim();
  const display = value("display");
  if (display === "" || FLOW_DISPLAYS.has(display)) {
    return true;
  }
  const layout = display.replace(/^inline-/, "");
  if (layout === "flex") {
    return value("flex-direction") === "column" && (value("flex-wrap") || "nowrap") === "nowrap";
  }
  if (layout === "grid") {
    return (
      !value("grid-auto-flow").startsWith("column") && oneTrack(value("grid-template-columns"))
    );
  }
  return false;
}

/** Whether a computed `grid-template-columns` value lists at most one track. */
function oneTrack(columns: string): boolean {
  // Drop line names, then the arguments of track functions such as minmax().
  let tracks = columns.replaceAll(/\[[^\]]*\]/g, " ");
  while (/\([^()]*\)/.test(tracks)) {
    tracks = tracks.replaceAll(/\([^()]*\)/g, "");
  }
  const listed = tracks.trim().split(/\s+/).filter(Boolean);
  return (
    listed.length === 0 ||
    (listed.length === 1 && (listed[0] === "none" || !listed[0].startsWith("repeat")))
  );
}
