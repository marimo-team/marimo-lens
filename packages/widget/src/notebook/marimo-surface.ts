import type { CodeLines, LineRange, RectAnchor } from "@marimo-lens/protocol";
import type { InferOutput } from "valibot";

import { outputContentMetrics } from "@marimo-lens/image-capture";
import { MAX_CODE_TEXT, followLines } from "@marimo-lens/protocol";
import {
  custom,
  function as functionSchema,
  instance,
  is,
  looseObject,
  number,
  object,
} from "valibot";

import type { CodeView, NotebookSurface, ReceiptPlacement, OutputRoot } from "./notebook-surface";
import type { ViewportBounds } from "./viewport";

import { composedClosest, isElement } from "./open-tree";
import { outputRoots } from "./output-roots";
import { fullscreenElement, insertAfter } from "./surface-placement";
import { isHTMLElement, isVisible } from "./target-surface";

const OUTPUT_SELECTOR = '[id^="output-"], marimo-island[data-cell-id]';
const COLUMN_SELECTOR = '[data-testid="chrome-controls-bottom-right"]';
const ROW_SELECTOR = '[data-testid="chrome-controls-top-right"]';
// The bars of marimo's floating outline, one for each heading. They follow the
// list the outline slides out, and marimo's other outlines have a list alone.
const OUTLINE_SELECTOR = "[data-outline-list] + div";

const OUTPUT_ID_PREFIX = "output-";

function nativeOutputRoot(element: Element): OutputRoot | null {
  if (!isHTMLElement(element)) {
    return null;
  }

  if (element.id.startsWith(OUTPUT_ID_PREFIX)) {
    const id = element.id.slice(OUTPUT_ID_PREFIX.length);
    return id ? { id, root: element, element } : null;
  }

  if (element.matches("marimo-island[data-cell-id]")) {
    const id = element.getAttribute("data-cell-id")?.trim();
    return id ? { id, root: element, element: islandOutputElement(element) } : null;
  }

  return null;
}

function islandOutputElement(island: HTMLElement): HTMLElement {
  const output = island.querySelector(".output, marimo-cell-output");
  if (!isHTMLElement(output)) {
    return island;
  }

  const children = Array.from(output.children).filter(isHTMLElement);
  if (children.length !== 1) {
    return output;
  }

  const child = children[0];
  const ownerWindow = child?.ownerDocument.defaultView;
  return child && ownerWindow?.getComputedStyle(child).display !== "contents" ? child : output;
}

function cell(document: Document, cellId: string): HTMLElement | null {
  const element = document.getElementById(`cell-${cellId}`);
  return isHTMLElement(element) ? element : null;
}

function outputlessCell(element: Element) {
  const id = element.getAttribute("data-cell-id");
  if (!id || !isHTMLElement(element) || cell(element.ownerDocument, id) !== element) {
    return null;
  }
  if (element.ownerDocument.getElementById(`output-${id}`)) {
    return null;
  }
  for (const _root of outputRoots(element, marimoSurface)) {
    return null;
  }
  return { id, element };
}

function cellName(document: Document, cellId: string): string | null {
  for (const element of document.querySelectorAll<HTMLElement>("[data-cell-id][data-cell-name]")) {
    if (element.dataset.cellId === cellId) {
      const name = element.dataset.cellName?.replace(/^\*/, "");
      return name && name !== "_" && name !== "__" ? name : null;
    }
  }
  return null;
}

function containsEditor(node: Node): boolean {
  return (
    isElement(node) && (node.matches(".cm-editor") || node.querySelector(".cm-editor") !== null)
  );
}

function placeReceipt(
  { host, cellId, underCode }: ReceiptPlacement,
  output: () => HTMLElement | null,
): void {
  const document = host.ownerDocument;
  const container = cell(document, cellId);
  const editor = container?.querySelector<HTMLElement>(".cm-editor");
  const block = editor?.parentElement?.parentElement;
  if (underCode && editor && block && isVisible(editor)) {
    insertAfter(block, host);
    return;
  }
  const root = output();
  if (root) {
    insertAfter(root, host);
  } else if (container && editor && isVisible(editor)) {
    if (container.lastElementChild !== host) {
      container.append(host);
    }
  } else {
    host.remove();
  }
}

function toCodeView(editor: CodeEditor | null): CodeView | null {
  if (!editor) {
    return null;
  }
  return {
    cellId: editor.cellId,
    element: editor.element,
    currentLines: (lines) => currentLines(editor, lines),
    anchor: (range) => linesAnchor(editor, range),
    gesture: (start, end) => codeGesture(editor, start, end),
  };
}

function controlRect(document: Document, selector: string, bounds: ViewportBounds): DOMRect | null {
  const rect = document.querySelector(selector)?.getBoundingClientRect();
  return rect &&
    rect.width > 0 &&
    rect.height > 0 &&
    rect.left < bounds.right &&
    rect.right > bounds.left &&
    rect.top < bounds.bottom &&
    rect.bottom > bounds.top
    ? rect
    : null;
}

/**
 * The space marimo keeps between the buttons in its bottom-right column, its
 * `gap-2`, which follows marimo's root font size. Lens keeps the same space
 * from marimo's controls, and 8 px when the column sets none.
 */
function controlGap(document: Document): number {
  const column = document.querySelector(COLUMN_SELECTOR);
  const gap = column
    ? Number.parseFloat(document.defaultView?.getComputedStyle(column).rowGap ?? "")
    : Number.NaN;
  return Number.isFinite(gap) && gap > 0 ? gap : 8;
}

export function isMarimoHost(host: Element): boolean {
  return composedClosest(host, "#App, marimo-island") !== null;
}

export const marimoSurface: NotebookSurface = {
  topologySelector: '[id^="cell-"][data-cell-id]',
  topologyAttributes: new Set(["data-cell-id", "data-cell-name"]),
  nativeOutputSelector: OUTPUT_SELECTOR,
  nativeOutputRoot,
  canonicalOutput: (document, cellId) => document.getElementById(`output-${cellId}`),
  cell,
  outputlessCell,
  cellName,
  codeAt: (element) => toCodeView(codeEditorOf(element)),
  code: (document, cellId) => toCodeView(codeEditor(document, cellId)),
  codeViews: (document) => listCodeEditors(document).flatMap((editor) => toCodeView(editor) ?? []),
  codeContent: (cell) => cell.querySelector(".cm-content"),
  isEditor: (element) => element.closest(".cm-editor") !== null,
  createReceiptHost(document) {
    const host = document.createElement("div");
    // marimo skips this class when exporting a notebook image.
    host.classList.add("print:hidden");
    return host;
  },
  receiptEditorChanged(record) {
    if (record.type === "childList") {
      return [...record.addedNodes, ...record.removedNodes].some(containsEditor);
    }
    return (
      ["class", "style", "hidden"].includes(record.attributeName ?? "") &&
      containsEditor(record.target)
    );
  },
  placeReceipt,
  pane(host) {
    const pane = composedClosest(host, "#App");
    return isHTMLElement(pane) ? pane : null;
  },
  fullscreen: fullscreenElement,
  controls(document, bounds) {
    return {
      column: controlRect(document, COLUMN_SELECTOR, bounds),
      row: controlRect(document, ROW_SELECTOR, bounds),
      outline: controlRect(document, OUTLINE_SELECTOR, bounds),
      gap: controlGap(document),
    };
  },
  mutationKind(element) {
    if (composedClosest(element, OUTPUT_SELECTOR)) {
      return "content";
    }
    return composedClosest(
      element,
      `[id^="cell-"][data-cell-id], ${COLUMN_SELECTOR}, ${ROW_SELECTOR}`,
    )
      ? "chrome"
      : null;
  },
};

const callable = functionSchema();

/**
 * The parts of marimo's CodeMirror `EditorView` Lens reads. The view holds the
 * whole document and every line's height, also for lines CodeMirror has not
 * rendered because they are far from the viewport.
 */
const EditorViewSchema = looseObject({
  state: looseObject({
    doc: looseObject({
      lines: number(),
      line: custom<(number: number) => { from: number; to: number; text: string }>((value) =>
        is(callable, value),
      ),
      toString: custom<() => string>((value) => is(callable, value)),
    }),
  }),
  lineBlockAt: custom<(position: number) => { top: number; bottom: number }>((value) =>
    is(callable, value),
  ),
  documentTop: number(),
});

/**
 * CodeMirror links its content element to the view through `cmTile`, which
 * is how its own `EditorView.findFromDOM` finds the view.
 */
const LinkedContentSchema = looseObject({
  cmTile: looseObject({ root: looseObject({ view: EditorViewSchema }) }),
});

type EditorView = InferOutput<typeof EditorViewSchema> & { contentDOM: HTMLElement };

/** Read the `EditorView` of an editor, checked in place so its methods keep their view. */
function editorView(editor: HTMLElement): EditorView | null {
  const content = editor.querySelector(".cm-content");
  const win = editor.ownerDocument.defaultView;
  if (!win || !is(LinkedContentSchema, content)) {
    return null;
  }
  const { view } = content.cmTile.root;
  return is(object({ contentDOM: instance(win.HTMLElement) }), view) ? view : null;
}

/** A cell's code editor, and the cell it belongs to. */
type CodeEditor = { cellId: string; element: HTMLElement; view: EditorView };

/**
 * The code editor `element` sits in, or null outside one. A cell whose code
 * is hidden, as marimo's app view and `hide_code` hide it, has no visible
 * editor and so no code target.
 */
function codeEditorOf(element: Element): CodeEditor | null {
  const editor = element.closest(".cm-editor");
  if (!isHTMLElement(editor)) {
    return null;
  }
  const cell = editor.closest("[data-cell-id]");
  const cellId = cell?.getAttribute("data-cell-id");
  if (!cell || !cellId || cell.id !== `cell-${cellId}`) {
    return null;
  }
  if (editor.getRootNode() !== editor.ownerDocument || !isVisible(editor)) {
    return null;
  }
  const view = editorView(editor);
  return view ? { cellId, element: editor, view } : null;
}

/** The code editor of `cellId`, or null when the page shows none. */
function codeEditor(ownerDocument: Document, cellId: string): CodeEditor | null {
  const editor = ownerDocument.getElementById(`cell-${cellId}`)?.querySelector(".cm-editor");
  return editor ? codeEditorOf(editor) : null;
}

/** Every code editor the page shows, in document order. */
function listCodeEditors(ownerDocument: Document): Array<CodeEditor> {
  return [...ownerDocument.querySelectorAll('[id^="cell-"][data-cell-id] .cm-editor')].flatMap(
    (element) => codeEditorOf(element) ?? [],
  );
}

/** The lines a target selects now: all of them, or `lines` followed through edits. */
function currentLines(editor: CodeEditor, lines: CodeLines | undefined): LineRange | null {
  const { doc } = editor.view.state;
  return lines ? followLines(doc.toString(), lines) : { start: 1, end: doc.lines };
}

/**
 * The region of lines `range` as an anchor on the editor: the full width of
 * the code, beside the line numbers, from the top of the first line to the
 * bottom of the last.
 */
function linesAnchor(editor: CodeEditor, range: LineRange): RectAnchor {
  const { view, element } = editor;
  const { doc } = view.state;
  const first = view.lineBlockAt(doc.line(range.start).from);
  const last = view.lineBlockAt(doc.line(range.end).from);
  const left = view.contentDOM.getBoundingClientRect().left;
  const right = element.getBoundingClientRect().right;
  const start = contentPoint(element, left, view.documentTop + first.top);
  const end = contentPoint(element, right, view.documentTop + last.bottom);
  return {
    kind: "rect",
    x: start.x,
    y: start.y,
    width: Math.max(end.x - start.x, 0.001),
    height: Math.max(end.y - start.y, 0.001),
  };
}

/** A viewport point in fractions of the editor's content, as anchors take it. */
function contentPoint(element: HTMLElement, x: number, y: number) {
  const metrics = outputContentMetrics(element);
  return {
    x: fraction(((x - metrics.bounds.left) / metrics.scaleX + metrics.scrollLeft) / metrics.width),
    y: fraction(((y - metrics.bounds.top) / metrics.scaleY + metrics.scrollTop) / metrics.height),
  };
}

/**
 * The whole lines between two viewport heights, with their text. A press
 * that never moved selects the line under it. Returns null when the text
 * would exceed what a code target keeps.
 */
function linesBetween(editor: CodeEditor, top: number, bottom: number): CodeLines | null {
  const { view } = editor;
  const { doc } = view.state;
  const lineAt = (y: number) => {
    const height = y - view.documentTop;
    for (let number = 1; number <= doc.lines; number += 1) {
      if (view.lineBlockAt(doc.line(number).from).bottom > height) {
        return number;
      }
    }
    return doc.lines;
  };
  const start = lineAt(Math.min(top, bottom));
  const end = lineAt(Math.max(top, bottom));
  const text = Array.from(
    { length: end - start + 1 },
    (_, index) => doc.line(start + index).text,
  ).join("\n");
  return text.length > MAX_CODE_TEXT ? null : { start, end, text };
}

/**
 * What a press or drag on a code editor selects: a press that never moved
 * selects the whole cell, and a drag the whole lines it crossed. `anchor`
 * covers them on the editor. Returns null when the lines hold more text than
 * a code target keeps.
 */
function codeGesture(
  editor: CodeEditor,
  start: { x: number; y: number },
  end: { x: number; y: number },
): { lines?: CodeLines; anchor: RectAnchor } | null {
  const { doc } = editor.view.state;
  if (Math.abs(end.x - start.x) < 4 && Math.abs(end.y - start.y) < 4) {
    return { anchor: linesAnchor(editor, { start: 1, end: doc.lines }) };
  }
  const lines = linesBetween(editor, start.y, end.y);
  return lines ? { lines, anchor: linesAnchor(editor, lines) } : null;
}

function fraction(value: number) {
  return Math.min(Math.max(value, 0), 1);
}
