import type { CodeLines, LineRange, RectAnchor } from "@marimo-lens/protocol";

import type { OutputCell, ViewportPoint } from "./types";
import type { ViewportBounds } from "./viewport";

export type CodeView = {
  cellId: string;
  element: HTMLElement;
  currentLines(lines?: CodeLines): LineRange | null;
  anchor(range: LineRange): RectAnchor;
  gesture(
    start: ViewportPoint,
    end: ViewportPoint,
  ): { lines?: CodeLines; anchor: RectAnchor } | null;
};

export type OutputRoot = OutputCell & { root: HTMLElement };

export type ReceiptPlacement = {
  host: HTMLElement;
  cellId: string;
  underCode: boolean;
};

export interface NotebookSurface {
  readonly topologySelector: string;
  readonly topologyAttributes: ReadonlySet<string>;
  readonly nativeOutputSelector: string;
  nativeOutputRoot(element: Element): OutputRoot | null;
  canonicalOutput(document: Document, cellId: string): Element | null;
  cell(document: Document, cellId: string): HTMLElement | null;
  outputlessCell(element: Element): OutputCell | null;
  cellName(document: Document, cellId: string): string | null;
  codeAt(element: Element): CodeView | null;
  code(document: Document, cellId: string): CodeView | null;
  codeViews(document: Document): Array<CodeView>;
  codeContent(cell: HTMLElement): Element | null;
  isEditor(element: Element): boolean;
  createReceiptHost(document: Document): HTMLElement;
  receiptEditorChanged(record: MutationRecord): boolean;
  placeReceipt(placement: ReceiptPlacement, output: () => HTMLElement | null): void;
  pane(host: Element): HTMLElement | null;
  fullscreen(document: Document): HTMLElement | null;
  controls(
    document: Document,
    bounds: ViewportBounds,
  ): {
    column: DOMRect | null;
    row: DOMRect | null;
    outline: DOMRect | null;
    gap: number;
  };
  mutationKind(element: HTMLElement): "content" | "chrome" | null;
}
