import type { SelectionTarget } from "@marimo-lens/protocol";

import type { NotebookDomAdapter } from "@/notebook/notebook-dom";

import { documentPath, targetBelongsToDocument, viewIdentity } from "@/notebook/document-identity";

/**
 * Where a target is when the page of `dom` does not show it, in words that
 * follow "S1 is": another view, marimo's editor, another page, another notebook
 * source on this page, on text that changed, or nowhere on the page now, as
 * after its cell stopped showing it.
 */
export function whereabouts(target: SelectionTarget, dom: NotebookDomAdapter): string {
  const ownerDocument = dom.document;
  const view = viewIdentity(ownerDocument);
  if (target.viewKey !== undefined && target.viewKey !== view.viewKey) {
    return `in the view ${target.viewKey}`;
  }
  if (targetBelongsToDocument(target, ownerDocument)) {
    // Its output or element still shows, so the text it marks is what is gone.
    const shows =
      target.kind === "notebook" ? dom.getOutputCell(target.cellIds[0]) : dom.getTarget(target);
    return shows ? "on text this page does not show now" : "not on this page now";
  }
  if (view.hostPage && !target.hostPage) {
    return "in marimo's editor";
  }
  return target.documentPath === undefined || target.documentPath === documentPath(ownerDocument)
    ? "in another notebook on this page"
    : `on the page ${target.documentPath}`;
}
