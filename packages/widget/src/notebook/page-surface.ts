import type { NotebookSurface } from "./notebook-surface";

import { structuralOutput } from "./output-roots";
import { fullscreenElement, insertAfter } from "./surface-placement";

export const pageSurface: NotebookSurface = {
  topologySelector: "",
  topologyAttributes: new Set(),
  nativeOutputSelector: "",
  nativeOutputRoot: () => null,
  canonicalOutput: () => null,
  cell: (document, cellId) => structuralOutput(document, cellId, pageSurface)?.root ?? null,
  outputlessCell: () => null,
  cellName: () => null,
  codeAt: () => null,
  code: () => null,
  codeViews: () => [],
  codeContent: () => null,
  isEditor: () => false,
  createReceiptHost: (document) => document.createElement("div"),
  receiptEditorChanged: () => false,
  placeReceipt({ host }, output) {
    const root = output();
    if (root) {
      insertAfter(root, host);
    } else {
      host.remove();
    }
  },
  pane: () => null,
  fullscreen: fullscreenElement,
  controls: () => ({ column: null, row: null, outline: null, gap: 0 }),
  mutationKind: () => null,
};
