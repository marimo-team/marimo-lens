import type { CaptureViewIdentity, SelectionTarget } from "@marimo-lens/protocol";

type BrowserDocument = Omit<CaptureViewIdentity, "viewId">;
export type ViewIdentity = Pick<BrowserDocument, "viewKey" | "sourceKey" | "hostPage">;

// Separate AnyWidget modules in one page must agree on the document, its
// owning view and the element IDs that survive a widget remount.
const DOCUMENT_KEYS: unique symbol = Symbol.for("marimo-lens.document-keys.v1");

type DocumentKeys = {
  id?: string;
  view?: ViewIdentity;
  targets: WeakMap<HTMLElement, string>;
};

declare global {
  interface Document {
    [DOCUMENT_KEYS]?: DocumentKeys;
  }
}

function documentKeys(ownerDocument: Document): DocumentKeys {
  const existing = ownerDocument[DOCUMENT_KEYS];
  if (existing) {
    return existing;
  }
  const keys: DocumentKeys = { targets: new WeakMap() };
  Object.defineProperty(ownerDocument, DOCUMENT_KEYS, { value: keys });
  return keys;
}

export function documentIdentity(ownerDocument: Document): string {
  const keys = documentKeys(ownerDocument);
  if (keys.id) {
    return keys.id;
  }
  const ownerWindow = ownerDocument.defaultView;
  if (!ownerWindow) {
    throw new Error("Lens requires a browser window");
  }
  const id =
    ownerWindow.crypto.randomUUID?.() ??
    `${ownerWindow.Date.now().toString(36)}-${ownerWindow.Math.random().toString(36).slice(2, 10)}`;
  keys.id = `document:${id}`;
  return keys.id;
}

export function documentTargetId(element: HTMLElement): string {
  const { targets } = documentKeys(element.ownerDocument);
  let id = targets.get(element);
  if (!id) {
    id = Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
    targets.set(element, id);
  }
  return id;
}

export function documentPath(ownerDocument: Document): string {
  return ownerDocument.location?.pathname || "/";
}

export function viewIdentity(ownerDocument: Document): ViewIdentity {
  return { ...ownerDocument[DOCUMENT_KEYS]?.view };
}

export function bindViewIdentity(ownerDocument: Document, identity: ViewIdentity): () => void {
  const keys = documentKeys(ownerDocument);
  // The host also passes its content root and selector. Keep those off the wire.
  const { viewKey, sourceKey, hostPage } = identity;
  const bound: ViewIdentity = {
    ...(viewKey !== undefined && { viewKey }),
    ...(sourceKey !== undefined && { sourceKey }),
    ...(hostPage && { hostPage }),
  };
  keys.view = bound;
  return () => {
    if (keys.view === bound) {
      delete keys.view;
    }
  };
}

export function documentTargetFields(ownerDocument: Document): BrowserDocument {
  return {
    documentId: documentIdentity(ownerDocument),
    documentPath: documentPath(ownerDocument),
    ...ownerDocument[DOCUMENT_KEYS]?.view,
  };
}

// Python applies the same rule in document_shows(). Named views survive a
// reload. An unnamed page's DOM selectors depend on its path, as do its
// notebook sources after a reload.
export function targetBelongsToDocument(target: SelectionTarget, ownerDocument: Document): boolean {
  const { viewKey, sourceKey } = ownerDocument[DOCUMENT_KEYS]?.view ?? {};
  if (target.documentId === undefined) {
    return (
      (target.viewKey === undefined || target.viewKey === viewKey) &&
      (target.sourceKey === undefined || target.sourceKey === sourceKey)
    );
  }
  if (target.viewKey !== viewKey || target.sourceKey !== sourceKey) {
    return false;
  }
  const boundToPage =
    viewKey === undefined &&
    (target.kind === "dom" ||
      (sourceKey !== undefined && !targetMadeInDocument(target, ownerDocument)));
  return !boundToPage || target.documentPath === documentPath(ownerDocument);
}

/** Whether `target` was made, or reopened, in this page load of `ownerDocument`. */
export function targetMadeInDocument(target: SelectionTarget, ownerDocument: Document): boolean {
  return target.documentId === documentIdentity(ownerDocument);
}
