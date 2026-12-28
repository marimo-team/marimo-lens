import type { LensRequest, Selection } from "@marimo-lens/protocol";

import { ANALYST } from "@marimo-lens/protocol";

import { documentIdentity } from "@/notebook/document-identity";

export function selectionFixture(overrides: Partial<Selection> = {}): Selection {
  return {
    id: "selection-1",
    label: "S1",
    note: "Align this label",
    description: { label: "Cell cell-1" },
    target: {
      kind: "notebook",
      cellIds: ["cell-1"],
      documentId: documentIdentity(document),
      documentPath: "/",
    },
    createdAt: "2026-07-14T10:00:00Z",
    anchor: { kind: "point", x: 0.25, y: 0.5 },
    snapshot: {
      status: "available",
      id: `image:${overrides.id ?? "selection-1"}`,
      mediaType: "image/png",
      width: 800,
      height: 600,
      sha256: "a".repeat(64),
      capturedAt: "2026-07-14T10:01:00Z",
    },
    author: ANALYST,
    comments: [],
    ...overrides,
  };
}

type State<Name extends LensRequest["state"]> = Extract<LensRequest, { state: Name }>;

/** An unread reply to S1 with its receipt below the output of `cell-1`, and an opening of its own per ID. */
export function repliedFixture(overrides: Partial<State<"replied">> = {}): State<"replied"> {
  const id = overrides.id ?? "selection-1";
  return {
    id,
    opening: `e-opening-${id}`,
    channel: "selection",
    label: "S1",
    note: "Align this label",
    openedAt: "2026-07-23T07:30:00Z",
    state: "replied",
    resolvedAt: "2026-07-23T08:00:00Z",
    summary: "Aligned the label and checked the rendered chart.",
    receipt: { cellId: "cell-1" },
    ...overrides,
  };
}

/** S1 after the person read its reply, which can reopen. */
export function readFixture(overrides: Partial<State<"read">> = {}): State<"read"> {
  const { id = "selection-1" } = overrides;
  const { receipt: _receipt, ...replied } = repliedFixture({ id });
  return {
    ...replied,
    state: "read",
    readAt: "2026-07-23T09:00:00Z",
    selection: selectionOf("cell-1"),
    ...overrides,
  };
}

/** S2, which a kernel that stopped left open, made by Ana. */
export function interruptedFixture(overrides: Partial<State<"open">> = {}): State<"open"> {
  return {
    id: "interrupted-1",
    opening: "e-opening-interrupted-1",
    channel: "selection",
    label: "S2",
    note: "Why is Central low?",
    openedAt: "2026-07-23T08:00:00Z",
    state: "open",
    interrupted: true,
    author: "Ana",
    selection: selectionOf("cell-1"),
    ...overrides,
  };
}

/** A chat request that waits for an agent. */
export function chatFixture(overrides: Partial<State<"open">> = {}): State<"open"> {
  return {
    id: "chat-1",
    opening: "e-opening-chat-1",
    channel: "chat",
    note: "Is Central's drop real, or did the refactor lose something?",
    openedAt: "2026-07-23T07:50:00Z",
    state: "open",
    ...overrides,
  };
}

/** What a request pointed at on `cellId`, as it reopens. */
export function selectionOf(cellId: string): NonNullable<LensRequest["selection"]> {
  return {
    target: { kind: "notebook", cellIds: [cellId] },
    anchor: { kind: "point", x: 0.5, y: 0.5 },
    description: { label: `Cell ${cellId}` },
  };
}

/** A rendered marimo output for `cellId`, laid out at `rect` with no overflow. */
export function outputFixture(cellId = "cell-1", rect = new DOMRect(0, 0, 400, 240)): HTMLElement {
  const output = document.createElement("div");
  output.id = `output-${cellId}`;
  output.getBoundingClientRect = () => rect;
  Object.defineProperties(output, {
    scrollWidth: { configurable: true, value: rect.width },
    scrollHeight: { configurable: true, value: rect.height },
  });
  document.body.append(output);
  return output;
}

/** A promise with its resolver, for a test that settles it at a chosen point. */
export function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((settle) => {
    resolve = settle;
  });
  return { promise, resolve };
}

const LINE_HEIGHT = 20;

/**
 * A marimo cell whose code shows in a CodeMirror editor at `top`, 20 pixels a
 * line. jsdom runs no CodeMirror, so the editor's content links to a view
 * that answers what Lens reads: the code, its lines, and their heights.
 * `setCode` edits the code as typing would.
 */
type CodeCellOptions = { name?: string; top?: number; ownerDocument?: Document };

export function codeCellFixture(cellId: string, code: string, options: CodeCellOptions = {}) {
  const { name, top = 0, ownerDocument = document } = options;
  const cell = ownerDocument.createElement("div");
  cell.id = `cell-${cellId}`;
  cell.dataset.cellId = cellId;
  if (name !== undefined) {
    cell.dataset.cellName = name;
  }
  cell.innerHTML =
    '<div class="relative"><div class="cm"><div class="cm-editor"><div class="cm-scroller">' +
    '<div class="cm-gutters"></div><div class="cm-content"></div></div></div></div></div>';
  const editor = cell.querySelector<HTMLElement>(".cm-editor");
  const content = cell.querySelector<HTMLElement>(".cm-content");
  if (!editor || !content) {
    throw new Error("The fixture requires a CodeMirror editor and content element");
  }
  let lines = code.split("\n");
  const render = () => {
    content.replaceChildren(
      ...lines.map((text) => {
        const line = ownerDocument.createElement("div");
        line.className = "cm-line";
        line.textContent = text;
        return line;
      }),
    );
  };
  render();
  const height = () => lines.length * LINE_HEIGHT;
  cell.getBoundingClientRect = () => new DOMRect(0, top, 400, height());
  editor.getBoundingClientRect = () => new DOMRect(0, top, 400, height());
  content.getBoundingClientRect = () => new DOMRect(30, top, 370, height());
  Object.defineProperty(editor, "scrollHeight", { configurable: true, get: height });
  Object.defineProperty(editor, "scrollWidth", { configurable: true, value: 400 });
  const offsets = () => {
    const starts: Array<number> = [];
    let start = 0;
    for (const text of lines) {
      starts.push(start);
      start += text.length + 1;
    }
    return starts;
  };
  const view = {
    state: {
      doc: {
        get lines() {
          return lines.length;
        },
        line: (number: number) => {
          const from = offsets()[number - 1];
          return { from, to: from + lines[number - 1].length, text: lines[number - 1] };
        },
        toString: () => lines.join("\n"),
      },
    },
    lineBlockAt: (position: number) => {
      const index = offsets().findLastIndex((start) => start <= position);
      return { top: index * LINE_HEIGHT, bottom: (index + 1) * LINE_HEIGHT };
    },
    documentTop: top,
    contentDOM: content,
  };
  Object.defineProperty(content, "cmTile", { configurable: true, value: { root: { view } } });
  ownerDocument.body.append(cell);
  return {
    cell,
    editor,
    setCode: (next: string) => {
      lines = next.split("\n");
      render();
    },
  };
}
