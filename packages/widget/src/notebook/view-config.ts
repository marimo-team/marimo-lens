import type { TargetSelector } from "@marimo-lens/protocol";

import { BoundedIdentifierSchema } from "@marimo-lens/protocol";
import { is } from "valibot";

import type { ViewIdentity } from "./document-identity";

import { composedClosest, containsOpenTree, isShadowRoot } from "./open-tree";

/** CSS selector for the one element whose subtree holds every target of the view. */
const VIEW_CONTENT_ATTRIBUTE = "data-marimo-lens-content";
/** CSS selector this view picks targets with, in place of the Lens `dom_selector`. */
const VIEW_PICK_ATTRIBUTE = "data-marimo-lens-pick";
/** Stable logical name of the view, kept by the targets made in it. */
const VIEW_KEY_ATTRIBUTE = "data-marimo-lens-view";
/** The notebook source a subtree renders, kept by the targets made in it. */
export const VIEW_SOURCE_ATTRIBUTE = "data-marimo-lens-source";

const MAX_VIEW_SELECTOR = 1024;
const VIEW_KEY_BOUND = "nonblank text of at most 128 UTF-16 code units";

/**
 * How one rendered Lens view bounds its targets, read from the nearest
 * ancestor of the widget carrying each view attribute when the view mounts.
 */
export type ViewConfig = Pick<ViewIdentity, "viewKey" | "sourceKey"> & {
  /** The content root, or null when the whole document is the content. */
  root: { selector: string; scope: Document | ShadowRoot } | null;
  /** Replaces the Lens `dom_selector` when set. Null picks with no selector. */
  pick?: TargetSelector;
  /** A malformed view attribute. The view then resolves no target. */
  error?: Error;
};

/** The view of a widget no view attribute configures: the whole document, unqualified. */
export const WHOLE_DOCUMENT: ViewConfig = { root: null };

/** The elements one view may resolve targets on, read once per synchronous pass. */
export type ViewBounds = {
  /** The content root. Null when the configured root matches no single element. */
  root: Element | Document | null;
  contains: (element: Element) => boolean;
};

export function readViewConfig(host: Element): ViewConfig {
  try {
    const declared = (attribute: string) => {
      const element = composedClosest(host, `[${attribute}]`);
      return element ? { element, value: element.getAttribute(attribute) ?? "" } : null;
    };
    const config: ViewConfig = { root: null };

    const root = declared(VIEW_CONTENT_ATTRIBUTE);
    if (root) {
      const selector = viewSelector(VIEW_CONTENT_ATTRIBUTE, root.value, host.ownerDocument);
      if (!selector) {
        throw new Error(`${VIEW_CONTENT_ATTRIBUTE} needs a CSS selector`);
      }
      // The selector matches in the tree that declares it, so a view inside a
      // shadow root can name content in that same shadow root.
      const tree = root.element.getRootNode();
      config.root = { selector, scope: isShadowRoot(tree) ? tree : root.element.ownerDocument };
    }

    const pick = declared(VIEW_PICK_ATTRIBUTE);
    if (pick) {
      config.pick = viewSelector(VIEW_PICK_ATTRIBUTE, pick.value, host.ownerDocument);
    }

    const view = declared(VIEW_KEY_ATTRIBUTE);
    if (view) {
      if (!is(BoundedIdentifierSchema, view.value)) {
        throw new Error(`${VIEW_KEY_ATTRIBUTE} must be ${VIEW_KEY_BOUND}`);
      }
      config.viewKey = view.value;
    }

    const source = sourceOwner(host);
    if (source === null) {
      throw new Error(`${VIEW_SOURCE_ATTRIBUTE} must be ${VIEW_KEY_BOUND}`);
    }
    if (source !== undefined) {
      config.sourceKey = source;
    }
    return config;
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    return {
      root: null,
      error: new Error(`Lens view configuration is invalid: ${message}`, { cause: error }),
    };
  }
}

export function viewBounds(config: ViewConfig, ownerDocument: Document): ViewBounds {
  if (config.error) {
    return { root: null, contains: () => false };
  }
  const owned =
    config.sourceKey === undefined
      ? unqualified
      : (element: Element) => sourceOwner(element) === config.sourceKey;
  if (!config.root) {
    return { root: ownerDocument, contains: owned };
  }
  const matches = config.root.scope.querySelectorAll(config.root.selector);
  const root = matches.length === 1 ? matches[0] : null;
  return root
    ? { root, contains: (element) => containsOpenTree(root, element) && owned(element) }
    : { root: null, contains: () => false };
}

/**
 * The source key of the nearest element at or above `element` across open
 * shadow roots that declares one. Undefined when none does, and null when the
 * nearest declaration is blank or too long, which matches no view.
 */
function sourceOwner(element: Element): string | null | undefined {
  const owner = composedClosest(element, `[${VIEW_SOURCE_ATTRIBUTE}]`);
  if (!owner) {
    return undefined;
  }
  const value = owner.getAttribute(VIEW_SOURCE_ATTRIBUTE);
  return is(BoundedIdentifierSchema, value) ? value : null;
}

/** Whether no element at or above `element` names a notebook source. */
export function unqualified(element: Element): boolean {
  return sourceOwner(element) === undefined;
}

function viewSelector(attribute: string, value: string, ownerDocument: Document): TargetSelector {
  const selector = value.trim();
  if (!selector) {
    return null;
  }
  if (selector.length > MAX_VIEW_SELECTOR) {
    throw new Error(`${attribute} must hold at most ${MAX_VIEW_SELECTOR} characters`);
  }
  try {
    ownerDocument.querySelector(selector);
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    throw new Error(`${attribute} is not a valid CSS selector: ${message}`, { cause: error });
  }
  return selector;
}
