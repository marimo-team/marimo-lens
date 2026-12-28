import type { SelectionTarget, TargetSelector } from "@marimo-lens/protocol";

import type { CodeView, NotebookSurface } from "@/notebook/notebook-surface";
import type { OutputCell } from "@/notebook/types";

import { composedParent, isElement } from "@/notebook/open-tree";
import {
  containsLensHost,
  outputRoot,
  outputRoots,
  selectableOutput,
  visibleOutput,
} from "@/notebook/output-roots";
import { findEachText } from "@/notebook/output-text";
import { indexDocumentIds, notebookSources } from "@/notebook/projection-sources";

import type { TargetSurface } from "./target-surface";

import {
  documentTargetFields,
  documentTargetId,
  targetBelongsToDocument,
} from "./document-identity";
import {
  DECLARED_TARGET_SELECTOR,
  REGION_SELECTOR,
  TARGET_SCOPE,
  isHTMLElement,
  isLensUi,
  isVisible,
  matchesSelector,
  queryTarget,
  queryTargets,
  surface,
} from "./target-surface";
import { unqualified } from "./view-config";

const DOCUMENT_POSITION_FOLLOWING = 4;

/**
 * Whether the rendered view may resolve a target on an element. The Lens view
 * passes its bounds, and the default takes the whole document's unqualified
 * content, as a widget without view attributes does.
 */
type InView = (element: Element) => boolean;

type NotebookTarget = Extract<SelectionTarget, { kind: "notebook" }>;

export function targetFromEvent(
  event: Event,
  selector: TargetSelector,
  notebook: NotebookSurface,
  inView: InView = unqualified,
): TargetSurface | null {
  if (event.composedPath().some((item) => isElement(item) && isLensUi(item))) {
    return null;
  }
  return bestTarget(event.composedPath().filter(isElement), selector, notebook, inView);
}

export function targetFromElement(
  element: Element | null,
  selector: TargetSelector,
  notebook: NotebookSurface,
  inView: InView = unqualified,
): TargetSurface | null {
  const elements: Array<Element> = [];
  for (let node = element; node; node = composedParent(node)) {
    if (isLensUi(node)) {
      return null;
    }
    elements.push(node);
  }
  return bestTarget(elements, selector, notebook, inView);
}

export function getTargetSurface(
  ownerDocument: Document,
  target: SelectionTarget,
  selector: TargetSelector,
  notebook: NotebookSurface,
  inView: InView = unqualified,
): TargetSurface | null {
  if (!targetBelongsToDocument(target, ownerDocument)) {
    return null;
  }
  if (target.kind === "code") {
    const editor = notebook.code(ownerDocument, target.cellIds[0]);
    const range = editor && inView(editor.element) ? editor.currentLines(target.lines) : null;
    return editor && range ? surface(target, editor.element, editor.anchor(range)) : null;
  }
  if (target.kind === "notebook") {
    return cellSurfaces(ownerDocument, [target], notebook, inView)[0];
  }
  const element = queryTarget(ownerDocument, target.domSelector);
  if (!element) {
    return null;
  }
  const current =
    configuredDomTarget(element, selector, notebook, inView) ??
    domTarget(scopedDomRoot(element, notebook), inView);
  // The live target names this document, whichever page load made `target`.
  // An element without an authored ID gets a new locator in each document, so
  // a locator from another document names nothing here.
  const { hostPage: _, ...named } = target;
  const here = surface({ ...named, ...documentTargetFields(ownerDocument) }, element);
  return current?.element === element && current.key === here?.key ? current : null;
}

/**
 * Resolve every target in one pass, in order. Targets on one cell share the
 * lookup of its output, which walks the whole page while the output is hidden.
 */
export function resolveTargetSurfaces(
  ownerDocument: Document,
  targets: ReadonlyArray<SelectionTarget>,
  selector: TargetSelector,
  notebook: NotebookSurface,
  inView: InView = unqualified,
): Array<TargetSurface | null> {
  const surfaces: Array<TargetSurface | null> = Array.from({ length: targets.length }, () => null);
  const byCell = new Map<string, { indices: Array<number>; targets: Array<NotebookTarget> }>();
  for (const [index, target] of targets.entries()) {
    if (target.kind !== "notebook") {
      surfaces[index] = getTargetSurface(ownerDocument, target, selector, notebook, inView);
    } else if (targetBelongsToDocument(target, ownerDocument)) {
      const cellId = target.cellIds[0];
      const group = byCell.get(cellId) ?? { indices: [], targets: [] };
      group.indices.push(index);
      group.targets.push(target);
      byCell.set(cellId, group);
    }
  }
  for (const { indices, targets } of byCell.values()) {
    const found = cellSurfaces(ownerDocument, targets, notebook, inView);
    for (const [position, index] of indices.entries()) {
      surfaces[index] = found[position];
    }
  }
  return surfaces;
}

/**
 * Resolve targets on one cell, in order. A target with text is the element of
 * the cell's output that shows it. Any other target is the output, or the cell
 * itself when it has none, as for an agent's mark.
 */
function cellSurfaces(
  ownerDocument: Document,
  targets: ReadonlyArray<NotebookTarget>,
  notebook: NotebookSurface,
  inView: InView,
): Array<TargetSurface | null> {
  const cellId = targets[0].cellIds[0];
  const output = visibleOutput(ownerDocument, cellId, notebook, inView);
  const texts = targets.flatMap(({ text }) => text ?? []);
  const shown = output && texts.length > 0 ? findEachText(output.element, texts) : [];
  let whole = output?.element ?? null;
  if (!output && texts.length < targets.length) {
    const container = notebook.cell(ownerDocument, cellId);
    whole =
      container && isVisible(container) && inView(container)
        ? (notebook.outputlessCell(container)?.element ?? null)
        : null;
  }
  let next = 0;
  return targets.map((target) => {
    const element = target.text === undefined ? whole : (shown[next++] ?? null);
    return element ? surface(target, element) : null;
  });
}

export function listTargetSurfaces(
  ownerDocument: Document,
  selector: TargetSelector,
  notebook: NotebookSurface,
  inView: InView = unqualified,
): Array<TargetSurface> {
  const strongest = new Map<HTMLElement, { priority: number; surface: TargetSurface }>();
  let ids: ReadonlyMap<string, Element | null> | undefined;
  const configured = new Set(queryTargets(ownerDocument, DECLARED_TARGET_SELECTOR));
  if (selector) {
    queryTargets(ownerDocument, selector).forEach((element) => configured.add(element));
  }
  for (const element of configured) {
    if (outputRoot(element, notebook)) {
      continue;
    }
    const candidate = domTarget(element, inView, (ids ??= indexDocumentIds(ownerDocument)));
    if (candidate) {
      strongest.set(element, {
        priority: matchesSelector(element, REGION_SELECTOR) ? 3 : 2,
        surface: candidate,
      });
    }
  }
  const scopedRoots = new Set<HTMLElement>();
  const positions = new Map<Element, ScopedPosition | null>();
  for (const scope of ownerDocument.querySelectorAll(TARGET_SCOPE)) {
    const grouping = scopeSelector(scope);
    const groups = new Set(
      grouping
        ? [...scope.querySelectorAll("*")].filter(
            (node) => isHTMLElement(node) && matchesSelector(node, grouping),
          )
        : [],
    );
    for (const group of groups) {
      const root = scopedDomRoot(group, notebook, positions);
      if (root) {
        scopedRoots.add(root);
      }
    }
    const walker = ownerDocument.createTreeWalker(scope, NodeFilter.SHOW_ELEMENT, {
      acceptNode: (node) =>
        isElement(node) &&
        (isLensUi(node) ||
          outputRoot(node, notebook) ||
          matchesSelector(node, DECLARED_TARGET_SELECTOR) ||
          groups.has(node))
          ? NodeFilter.FILTER_REJECT
          : NodeFilter.FILTER_ACCEPT,
    });
    for (let node: Node | null = scope; node; node = walker.nextNode()) {
      if (!isElement(node)) {
        continue;
      }
      const root = scopedDomRoot(node, notebook, positions);
      if (root) {
        scopedRoots.add(root);
      }
    }
  }
  for (const root of scopedRoots) {
    if (strongest.has(root)) {
      continue;
    }
    const candidate = domTarget(root, inView, (ids ??= indexDocumentIds(ownerDocument)));
    if (candidate) {
      strongest.set(root, { priority: 0, surface: candidate });
    }
  }
  for (const candidate of [
    ...[...outputRoots(ownerDocument, notebook)].map((output) => {
      const cell = selectableOutput(output);
      return cell && inView(cell.element) && !isBusy(cell.element) ? notebookSurface(cell) : null;
    }),
    ...notebook
      .codeViews(ownerDocument)
      .map((editor) => (inView(editor.element) ? codeSurface(editor) : null)),
  ]) {
    if (!candidate || (strongest.get(candidate.element)?.priority ?? -1) >= 1) {
      continue;
    }
    strongest.set(candidate.element, { priority: 1, surface: candidate });
  }

  return [...strongest.values()]
    .flatMap(({ priority, surface }) => {
      for (let parent = composedParent(surface.element); parent; parent = composedParent(parent)) {
        const ancestor = isHTMLElement(parent) ? strongest.get(parent) : undefined;
        if (ancestor && ancestor.priority > priority) {
          return [];
        }
      }
      return [surface];
    })
    .sort((left, right) => documentOrder(left.element, right.element));
}

export function validateTargetSelector(ownerDocument: Document, selector: TargetSelector): void {
  if (!selector) {
    return;
  }
  try {
    ownerDocument.querySelector(selector);
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    throw new Error(`Lens dom_selector is invalid: ${message}`, { cause: error });
  }
}

function bestTarget(
  path: Array<Element>,
  selector: TargetSelector,
  notebook: NotebookSurface,
  inView: InView,
): TargetSurface | null {
  if (path.some((element) => element.getAttribute("aria-busy") === "true")) {
    return null;
  }
  // Candidates outside the view neither resolve nor outrank one inside it.
  const elements = path.filter(inView);
  let best: { priority: number; surface: TargetSurface } | null = null;
  for (const element of elements) {
    const priority = matchesSelector(element, REGION_SELECTOR) ? 3 : 2;
    if (!best || priority > best.priority) {
      const candidate = configuredDomTarget(element, selector, notebook, inView);
      if (candidate) {
        if (priority === 3) {
          return candidate;
        }
        best = { priority, surface: candidate };
      }
    }
    if (!best) {
      const candidate = notebookTarget(element, notebook) ?? codeTarget(element, notebook);
      if (candidate) {
        best = { priority: 1, surface: candidate };
      }
    }
  }
  if (best) {
    return best.surface;
  }
  const positions = new Map<Element, ScopedPosition | null>();
  for (const element of elements) {
    const fallback = domTarget(scopedDomRoot(element, notebook, positions), inView);
    if (fallback) {
      return fallback;
    }
  }
  return null;
}

function notebookTarget(element: Element, notebook: NotebookSurface): TargetSurface | null {
  const cell = selectableOutput(outputRoot(element, notebook));
  return cell ? notebookSurface(cell) : null;
}

function codeTarget(element: Element, notebook: NotebookSurface): TargetSurface | null {
  const editor = notebook.codeAt(element);
  return editor?.element === element ? codeSurface(editor) : null;
}

function codeSurface(editor: CodeView): TargetSurface | null {
  const range = editor.currentLines();
  return range
    ? surface(
        {
          kind: "code",
          cellIds: [editor.cellId],
          ...documentTargetFields(editor.element.ownerDocument),
        },
        editor.element,
        editor.anchor(range),
      )
    : null;
}

function notebookSurface(cell: OutputCell): TargetSurface | null {
  if (!isVisible(cell.element)) {
    return null;
  }
  const fields = documentTargetFields(cell.element.ownerDocument);
  return surface({ kind: "notebook", cellIds: [cell.id], ...fields }, cell.element);
}

// An output keeps its cell identity even when a DOM selector also matches it.
function configuredDomTarget(
  element: Element,
  selector: TargetSelector,
  notebook: NotebookSurface,
  inView: InView,
): TargetSurface | null {
  const configured =
    matchesSelector(element, DECLARED_TARGET_SELECTOR) ||
    (selector && matchesSelector(element, selector));
  return configured && !outputRoot(element, notebook) ? domTarget(element, inView) : null;
}

/** Whether the page is still rendering `element`, whose content is then no evidence. */
function isBusy(element: Element): boolean {
  return element.closest('[aria-busy="true"]') !== null;
}

function documentOrder(left: Element, right: Element): number {
  if (left === right) {
    return 0;
  }
  return left.compareDocumentPosition(right) & DOCUMENT_POSITION_FOLLOWING ? -1 : 1;
}

type ScopedPosition = {
  scope: HTMLElement;
  selector: string;
  group: HTMLElement | null;
  block: HTMLElement | null;
};

/** Share ancestor work within a synchronous read, never across DOM changes. */
function scopedDomRoot(
  element: Element,
  notebook: NotebookSurface,
  positions = new Map<Element, ScopedPosition | null>(),
): HTMLElement | null {
  if (!isHTMLElement(element)) {
    return null;
  }
  const pending: Array<Element> = [];
  let current: Element | null = element;
  while (current && !positions.has(current)) {
    pending.push(current);
    if (current.hasAttribute("data-marimo-lens-scope")) {
      break;
    }
    current = current.parentElement;
  }
  let position = current ? (positions.get(current) ?? null) : null;
  for (const node of pending.reverse()) {
    if (isHTMLElement(node) && node.hasAttribute("data-marimo-lens-scope")) {
      position = { scope: node, selector: scopeSelector(node), group: null, block: null };
    } else if (
      !position ||
      isLensUi(node) ||
      outputRoot(node, notebook) ||
      matchesSelector(node, `${DECLARED_TARGET_SELECTOR}, script, style, template, noscript`)
    ) {
      position = null;
    } else if (isHTMLElement(node)) {
      const group: HTMLElement | null =
        position.selector && matchesSelector(node, position.selector) ? node : position.group;
      let block: HTMLElement | null = position.block;
      if (!group) {
        const display = node.ownerDocument.defaultView?.getComputedStyle(node).display;
        if (display !== "inline" && display !== "contents" && display !== "none") {
          block = node;
        }
      }
      if (group !== position.group || block !== position.block) {
        position = { ...position, group, block };
      }
    }
    positions.set(node, position);
  }
  return position ? (position.group ?? position.block ?? position.scope) : null;
}

function scopeSelector(scope: Element): string {
  const selector = scope.getAttribute("data-marimo-lens-scope")?.trim() ?? "";
  if (!selector) {
    return "";
  }
  try {
    scope.matches(selector);
    return selector;
  } catch {
    return "";
  }
}

function domTarget(
  element: Element | null,
  inView: InView,
  ids?: ReadonlyMap<string, Element | null>,
): TargetSurface | null {
  if (
    !isHTMLElement(element) ||
    element.getRootNode() !== element.ownerDocument ||
    !inView(element)
  ) {
    return null;
  }
  if (isLensUi(element) || containsLensHost(element) || !isVisible(element) || isBusy(element)) {
    return null;
  }
  const sources = notebookSources(element, inView, ids);
  if (sources === null) {
    return null;
  }
  return surface(
    {
      kind: "dom",
      cellIds: [...new Set(sources.map((source) => source.cellId))].sort(),
      sources,
      ...documentTargetFields(element.ownerDocument),
      domSelector: domSelector(element, ids),
    },
    element,
  );
}

function domSelector(
  element: HTMLElement,
  documentIds?: ReadonlyMap<string, Element | null>,
): string {
  const ownerDocument = element.ownerDocument;
  if (element.id) {
    const selector = `#${CSS.escape(element.id)}`;
    if (
      selector.length <= 1024 &&
      (documentIds?.get(element.id) === element ||
        ((!documentIds || documentIds.get(element.id) === null) &&
          queryTarget(ownerDocument, selector) === element))
    ) {
      return selector;
    }
  }
  const id = documentTargetId(element);
  const attribute = "data-marimo-lens-target-id";
  if (element.getAttribute(attribute) !== id) {
    element.setAttribute(attribute, id);
  }
  return `[${attribute}="${id}"]`;
}
