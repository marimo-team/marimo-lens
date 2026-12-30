import {
  composedClosest,
  composedParent,
  containsOpenTree,
  descendantElements,
  isElement,
  isShadowRoot,
} from "@/notebook/open-tree";

import type { NotebookSurface, OutputRoot } from "./notebook-surface";
import type { OutputCell } from "./types";

import { isHTMLElement, isVisible } from "./target-surface";

export const DECLARED_OUTPUT_ATTRIBUTE = "data-marimo-lens-output-cell-id";
export const DECLARED_OUTPUT_SELECTOR = `[${DECLARED_OUTPUT_ATTRIBUTE}]`;

export function outputRoot(element: Element, notebook: NotebookSurface): OutputRoot | null {
  const id = element.getAttribute(DECLARED_OUTPUT_ATTRIBUTE)?.trim();
  return id && isHTMLElement(element)
    ? { id, root: element, element }
    : notebook.nativeOutputRoot(element);
}

export function outputRoots(scope: ParentNode, notebook: NotebookSurface): Iterable<OutputRoot> {
  const selector = [DECLARED_OUTPUT_SELECTOR, notebook.nativeOutputSelector]
    .filter(Boolean)
    .join(", ");
  return scanOutputs(scope, selector, (element) => outputRoot(element, notebook));
}

function* outputsForCell(
  document: Document,
  cellId: string,
  notebook: NotebookSurface,
): Generator<OutputRoot, void> {
  const canonical = notebook.canonicalOutput(document, cellId);
  const preferred = canonical && outputRoot(canonical, notebook);
  if (preferred?.id === cellId) {
    yield preferred;
  }
  for (const output of outputRoots(document, notebook)) {
    if (output.id === cellId && output.root !== preferred?.root) {
      yield output;
    }
  }
}

export function structuralOutput(
  document: Document,
  cellId: string,
  notebook: NotebookSurface,
): OutputRoot | null {
  return outputsForCell(document, cellId, notebook).next().value ?? null;
}

export function structuralOutputLookup(
  document: Document,
  notebook: NotebookSurface,
  includes: (element: HTMLElement) => boolean,
): (cellId: string) => HTMLElement | null {
  let scanned: Map<string, HTMLElement> | undefined;
  const roots = new Map<string, HTMLElement | null>();
  return (cellId) => {
    if (!roots.has(cellId)) {
      const canonical = notebook.canonicalOutput(document, cellId);
      const preferred = canonical && outputRoot(canonical, notebook);
      if (preferred?.id === cellId && includes(preferred.root)) {
        roots.set(cellId, preferred.root);
      } else {
        if (!scanned) {
          scanned = new Map();
          for (const { id, root } of outputRoots(document, notebook)) {
            if (!scanned.has(id) && includes(root)) {
              scanned.set(id, root);
            }
          }
        }
        roots.set(cellId, scanned.get(cellId) ?? null);
      }
    }
    return roots.get(cellId) ?? null;
  };
}

export function selectableOutput(output: OutputRoot | null): OutputCell | null {
  return output && !containsLensHost(output.root)
    ? { id: output.id, element: output.element }
    : null;
}

export function visibleOutput(
  document: Document,
  cellId: string,
  notebook: NotebookSurface,
  includes: (element: HTMLElement) => boolean = () => true,
): OutputCell | null {
  for (const output of outputsForCell(document, cellId, notebook)) {
    const cell = selectableOutput(output);
    if (cell && isVisible(cell.element) && includes(cell.element)) {
      return cell;
    }
  }
  return null;
}

const LENS_OUTPUT_REGISTRY: unique symbol = Symbol.for("marimo-lens.output-registry.v2");

type LensOutputRegistry = Map<HTMLElement, number>;

declare global {
  interface Document {
    [LENS_OUTPUT_REGISTRY]?: LensOutputRegistry;
  }
}

export function registerLensHostOutput(host: Element, surface: NotebookSurface): () => void {
  const root = owningOutputRoot(host, surface);
  if (!root) {
    return () => {};
  }

  const ownerDocument = root.ownerDocument;
  const registry = lensOutputRegistry(ownerDocument);
  registry.set(root, (registry.get(root) ?? 0) + 1);

  let released = false;
  return () => {
    if (released) {
      return;
    }
    released = true;
    const owners = registry.get(root) ?? 0;
    if (owners <= 1) {
      registry.delete(root);
    } else {
      registry.set(root, owners - 1);
    }
    if (registry.size === 0 && ownerDocument[LENS_OUTPUT_REGISTRY] === registry) {
      delete ownerDocument[LENS_OUTPUT_REGISTRY];
    }
  };
}

function* scanOutputs(
  root: ParentNode,
  selector: string,
  resolve: (element: Element) => OutputRoot | null,
): Generator<OutputRoot> {
  const candidates = new Set(root.querySelectorAll(selector));
  for (const element of descendantElements(root)) {
    if (candidates.has(element)) {
      const output = resolve(element);
      if (output) {
        yield output;
      }
    }
    if (element.shadowRoot) {
      yield* scanOutputs(element.shadowRoot, selector, resolve);
    }
  }
}

export function deepestElementAtPoint(
  ownerDocument: Document,
  x: number,
  y: number,
): Element | null {
  const candidates = ownerDocument.elementsFromPoint(x, y);
  for (const candidate of candidates) {
    if (isLensUi(candidate)) {
      continue;
    }
    const deepest = descendOpenShadowRoots(candidate, x, y);
    if (!isLensUi(deepest)) {
      return deepest;
    }
  }
  return null;
}

export function deepestElementFromEvent(event: Event, output: HTMLElement): Element {
  for (const item of event.composedPath()) {
    if (!isElement(item)) {
      continue;
    }
    if (item.closest("[data-marimo-lens-ui]")) {
      continue;
    }
    if (item === output || output.contains(item) || isInsideShadowHost(item, output)) {
      return item;
    }
  }
  return output;
}

export function containsLensHost(root: HTMLElement): boolean {
  const registry = root.ownerDocument[LENS_OUTPUT_REGISTRY];
  if (!registry) {
    return false;
  }
  for (const output of registry.keys()) {
    if (containsOpenTree(root, output)) {
      return true;
    }
  }
  return false;
}

function owningOutputRoot(element: Element, surface: NotebookSurface): HTMLElement | null {
  let current: Element | null = element;
  while (current) {
    const resolved = outputRoot(current, surface);
    if (resolved) {
      return resolved.root;
    }
    current = composedParent(current);
  }
  return null;
}

function lensOutputRegistry(ownerDocument: Document): LensOutputRegistry {
  const existing = ownerDocument[LENS_OUTPUT_REGISTRY];
  if (existing) {
    return existing;
  }

  const registry: LensOutputRegistry = new Map();
  Object.defineProperty(ownerDocument, LENS_OUTPUT_REGISTRY, {
    configurable: true,
    value: registry,
  });
  return registry;
}

function descendOpenShadowRoots(element: Element, x: number, y: number): Element {
  let current = element;
  while (current.shadowRoot) {
    const shadow = current.shadowRoot;
    const child = shadow
      .elementsFromPoint(x, y)
      .find((candidate) => candidate.getRootNode() === shadow && !isLensUi(candidate));
    if (!child || child === current) {
      break;
    }
    current = child;
  }
  return current;
}

function isInsideShadowHost(element: Element, output: HTMLElement): boolean {
  let root = element.getRootNode();
  while (isShadowRoot(root)) {
    if (output.contains(root.host)) {
      return true;
    }
    root = root.host.getRootNode();
  }
  return false;
}

function isLensUi(element: Element): boolean {
  return composedClosest(element, "[data-marimo-lens-ui]") !== null;
}
