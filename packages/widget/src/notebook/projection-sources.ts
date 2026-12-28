import type { NotebookSource } from "@marimo-lens/protocol";

import {
  SOURCE_CELL_ATTRIBUTE,
  SOURCE_SELECTOR_ATTRIBUTE,
  SOURCE_INPUTS_ATTRIBUTE,
} from "@marimo-lens/protocol";

import { DECLARED_OUTPUT_ATTRIBUTE, DECLARED_OUTPUT_SELECTOR } from "@/notebook/output-roots";

const SOURCE_SELECTOR = `[${SOURCE_CELL_ATTRIBUTE}], [${SOURCE_SELECTOR_ATTRIBUTE}], [${SOURCE_INPUTS_ATTRIBUTE}], ${DECLARED_OUTPUT_SELECTOR}`;

/**
 * Resolve declared notebook sources in the owning document. Every source
 * element must pass `inView`, so a region drawing on inputs outside its view,
 * or from another notebook source, resolves none.
 */
export function notebookSources(
  element: HTMLElement,
  inView: (host: Element) => boolean,
  documentIds?: ReadonlyMap<string, Element | null>,
): Array<NotebookSource> | null {
  const sources = new Map<string, NotebookSource>();
  const add = (host: Element): boolean => {
    if (!inView(host)) {
      return false;
    }
    const source = declaredSource(host);
    if (!source) {
      return false;
    }
    sources.set(JSON.stringify(source), source);
    return sources.size <= 64;
  };
  const candidates = element.matches(SOURCE_SELECTOR)
    ? [element]
    : [element, ...element.querySelectorAll(SOURCE_SELECTOR)];
  for (const candidate of candidates) {
    // Source elements are opaque; explicit regions declare their complete input set.
    const owner = candidate.parentElement?.closest(SOURCE_SELECTOR);
    if (candidate !== element && owner && (owner === element || element.contains(owner))) {
      continue;
    }
    if (candidate.hasAttribute(SOURCE_INPUTS_ATTRIBUTE)) {
      const hosts = referencedSources(candidate, documentIds);
      if (hosts === null || hosts.some((host) => !add(host))) {
        return null;
      }
    } else if (candidate.matches(SOURCE_SELECTOR) && !add(candidate)) {
      return null;
    }
  }
  return [...sources.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([, source]) => source);
}

/** What `host` shows: the whole output of a cell, or one value of it. */
function declaredSource(host: Element): NotebookSource | null {
  const output = host.getAttribute(DECLARED_OUTPUT_ATTRIBUTE)?.trim();
  if (output) {
    return { cellId: output, selector: null };
  }
  const cellId = host.getAttribute(SOURCE_CELL_ATTRIBUTE)?.trim();
  const selector = host.getAttribute(SOURCE_SELECTOR_ATTRIBUTE)?.trim() ?? null;
  return cellId && selector !== "" ? { cellId, selector } : null;
}

/** ID references are document-local, unique, and never followed recursively. */
export function referencedSources(
  element: Element,
  documentIds?: ReadonlyMap<string, Element | null>,
): Array<Element> | null {
  const references = element.getAttribute(SOURCE_INPUTS_ATTRIBUTE);
  if (!references?.trim() || references.length > 4096) {
    return null;
  }
  const ids = references.trim().split(/\s+/);
  if (ids.length > 64) {
    return null;
  }
  const byId = documentIds ?? indexDocumentIds(element.ownerDocument);
  const hosts = new Set<Element>();
  for (const id of ids) {
    const host = byId.get(id);
    if (!host || host.hasAttribute(SOURCE_INPUTS_ATTRIBUTE)) {
      return null;
    }
    hosts.add(host);
  }
  return [...hosts];
}

/** One synchronous DOM read, including duplicate IDs, shared by a discovery pass. */
export function indexDocumentIds(ownerDocument: Document): ReadonlyMap<string, Element | null> {
  const byId = new Map<string, Element | null>();
  for (const element of ownerDocument.querySelectorAll("[id]")) {
    byId.set(element.id, byId.has(element.id) ? null : element);
  }
  return byId;
}
