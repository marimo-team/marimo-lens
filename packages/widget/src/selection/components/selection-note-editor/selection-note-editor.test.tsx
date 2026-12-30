import type { Selection } from "@marimo-lens/protocol";

import { act, useState } from "react";
import { afterEach, describe, expect, test, vi } from "vite-plus/test";

import type { NoteInProgress } from "@/selection/components/selection-note-editor";
import type { Draft } from "@/selection/draft";

import { marimoSurface } from "@/notebook/marimo-surface";
import { NotebookDomAdapter } from "@/notebook/notebook-dom";
import { NotebookDomProvider } from "@/notebook/notebook-dom-context";
import { SelectionNoteEditor } from "@/selection/components/selection-note-editor";
import { writtenDraft } from "@/selection/draft";
import { selectionFixture } from "@/testing/fixtures";
import { render } from "@/testing/render";

let notebookDom: NotebookDomAdapter | null = null;

afterEach(() => {
  notebookDom?.dispose();
  notebookDom = null;
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

const claude = { kind: "agent", name: "Claude", color: "crimson" } as const;

describe("a mark's note and comments", () => {
  test("an agent's mark opens as its note, with Close and Mark read and nothing to edit", () => {
    const onLeave = vi.fn<() => void>();
    const onDelete = vi.fn<() => void>();
    const onAcknowledge = vi.fn<() => void>();
    const onSave = vi.fn<(note: string) => void>();
    renderEditor(
      selectionFixture({ label: "S2", note: "Central dips here.", author: claude }),
      onSave,
      { onLeave, onDelete, onAcknowledge },
    );

    const dialog = document.querySelector("dialog")!;
    expect(dialog.getAttribute("aria-label")).toContain("Note by Claude for S2");
    expect(dialog.querySelector("header")?.textContent).toContain("Claude");
    expect(dialog.textContent).toContain("Central dips here.");
    expect(dialog.querySelector("textarea")).toBeNull();
    expect(buttonTexts(dialog)).toEqual(["Close", "Mark read"]);
    const close = button(dialog, "Close");
    expect(document.activeElement).toBe(close);

    act(() => close.click());
    act(() => button(dialog, "Mark read").click());
    expect(onLeave).toHaveBeenCalledOnce();
    expect(onAcknowledge).toHaveBeenCalledOnce();
    expect(onDelete).not.toHaveBeenCalled();
    expect(onSave).not.toHaveBeenCalled();
  });

  test("a mark marked done offers only Close", () => {
    renderEditor(
      selectionFixture({
        label: "S2",
        note: "Central dips here.",
        author: claude,
        acknowledgedAt: "2026-07-14T10:05:00Z",
      }),
      vi.fn<(note: string) => void>(),
    );

    const dialog = document.querySelector("dialog")!;
    expect(buttonTexts(dialog)).toEqual(["Close"]);
  });

  test("a selection's comments follow its editable note, oldest first, each by its author", () => {
    renderEditor(
      selectionFixture({
        comments: [
          {
            id: "comment-1",
            author: claude,
            text: "Refunds spike in June.",
            createdAt: "2026-07-14T10:02:00Z",
          },
          {
            id: "comment-2",
            author: { kind: "agent", name: "Reviewer", color: "cyan" },
            text: "Confirmed against the raw column.",
            createdAt: "2026-07-14T10:03:00Z",
          },
        ],
      }),
      vi.fn<(note: string) => void>(),
    );

    const dialog = document.querySelector("dialog")!;
    const textarea = dialog.querySelector("textarea")!;
    const comments = Array.from(
      dialog.querySelectorAll('[aria-label="Comments"] > li'),
      (comment) => comment.textContent,
    );
    expect(comments).toHaveLength(2);
    expect(comments[0]).toMatch(/^Claude.*Refunds spike in June\.$/);
    expect(comments[1]).toMatch(/^Reviewer.*Confirmed against the raw column\.$/);
    const list = dialog.querySelector('[aria-label="Comments"]')!;
    expect(textarea.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(dialog.querySelector("time")?.dateTime).toBe("2026-07-14T10:02:00Z");
  });
});

describe("selection note editor", () => {
  test("keeps the note optional", () => {
    const onSave = vi.fn<(note: string) => void>();
    renderEditor(selectionFixture({ note: "" }), onSave);

    const done = Array.from(document.querySelectorAll<HTMLButtonElement>("button")).find(
      (button) => button.textContent === "Done",
    );
    expect(done?.disabled).toBe(false);
    act(() => done?.click());
    expect(onSave).toHaveBeenCalledWith("");
  });

  test("names the selection's cell in the header as marimo's editor names it", () => {
    const cell = document.createElement("div");
    cell.dataset.cellId = "cell-1";
    cell.dataset.cellName = "revenue_chart";
    document.body.append(cell);
    renderEditor(
      selectionFixture({
        description: { label: "Vega visualization", detail: "revenue_chart" },
      }),
      vi.fn<(note: string) => void>(),
    );

    expect(document.querySelector("header")?.textContent).toBe("S1·revenue_chart");
  });

  test("names an unnamed cell's selection by what it shows", () => {
    renderEditor(
      selectionFixture({ description: { label: "Vega visualization" } }),
      vi.fn<(note: string) => void>(),
    );

    expect(document.querySelector("header")?.textContent).toBe("S1·Vega visualization");
  });

  test("offers Cancel and Done for a selection made just now, with nothing to remove", () => {
    const onLeave = vi.fn<() => void>();
    renderEditor(selectionFixture({ note: "" }), () => {}, { drawn: true, onLeave });

    const dialog = document.querySelector("dialog")!;
    expect(buttonTexts(dialog)).toEqual(["Cancel", "Done"]);
    act(() => button(dialog, "Cancel").click());
    expect(onLeave).toHaveBeenCalledOnce();
  });

  // Browsers move focus to the page when the focused control becomes disabled.
  test("keeps the note field focusable and its actions inert while a save is pending", () => {
    const onSave = vi.fn<(note: string) => void>();
    const selection = selectionFixture({ note: "" });
    const { rerender } = renderEditor(selection, onSave);
    const textarea = document.querySelector("textarea")!;
    expect(document.activeElement).toBe(textarea);

    rerender(withNotebookDom(editor(selection, onSave, { saving: true })));
    const done = Array.from(document.querySelectorAll<HTMLButtonElement>("button")).find(
      (button) => button.textContent === "Saving…",
    )!;
    act(() => done.click());

    expect(textarea.disabled).toBe(false);
    expect(textarea.readOnly).toBe(true);
    expect(done.disabled).toBe(false);
    expect(done.getAttribute("aria-disabled")).toBe("true");
    expect(onSave).not.toHaveBeenCalled();
  });

  test("saves the draft once per Control+Enter or Meta+Enter press from any editor control", () => {
    const onSave = vi.fn<(note: string) => void>();
    const onLeave = vi.fn<() => void>();
    renderEditor(selectionFixture({ note: "" }), onSave, { onLeave });
    const textarea = document.querySelector<HTMLTextAreaElement>("textarea")!;
    const cancel = Array.from(document.querySelectorAll<HTMLButtonElement>("button")).find(
      (button) => button.textContent === "Cancel",
    )!;
    act(() => setTextareaValue(textarea, "Line one\nLine two"));

    act(() => {
      textarea.dispatchEvent(enter({}));
    });
    expect(onSave).not.toHaveBeenCalled();

    const shortcut = enter({ ctrlKey: true });
    act(() => {
      textarea.dispatchEvent(shortcut);
      textarea.dispatchEvent(enter({ ctrlKey: true, repeat: true }));
      cancel.dispatchEvent(enter({ metaKey: true }));
    });
    expect(shortcut.defaultPrevented).toBe(true);
    expect(onLeave).not.toHaveBeenCalled();
    expect(onSave.mock.calls).toEqual([["Line one\nLine two"], ["Line one\nLine two"]]);
  });

  test("preserves local typing while the selection state changes", () => {
    const onSave = vi.fn<(note: string) => void>();
    const selection = selectionFixture({ note: "", snapshot: { status: "pending" } });
    const { rerender } = renderEditor(selection, onSave);
    const textarea = document.querySelector<HTMLTextAreaElement>("textarea")!;
    act(() => setTextareaValue(textarea, "Compare this peak with the threshold"));

    rerender(
      withNotebookDom(
        editor(
          { ...selection, snapshot: { status: "failed", capturedAt: "2026-07-14T12:00:00Z" } },
          onSave,
        ),
      ),
    );

    expect(textarea.value).toBe("Compare this peak with the threshold");
  });

  test("opens the saved note with focus at the end of the draft", () => {
    const selection = selectionFixture({ note: "Compare these values" });
    renderEditor(selection, () => {});

    const editor = document.querySelector<HTMLDialogElement>("[data-marimo-lens-note-editor]")!;
    const textarea = editor.querySelector<HTMLTextAreaElement>("textarea")!;
    expect(editor.getAttribute("aria-label")).toBe("Edit note for S1, Unnamed cell");
    expect(textarea.value).toBe(selection.note);
    expect(document.activeElement).toBe(textarea);
    expect(textarea.selectionStart).toBe(selection.note.length);
  });

  test("keeps Tab within the note editor", () => {
    renderEditor(selectionFixture(), () => {});
    const editor = document.querySelector<HTMLElement>("[data-marimo-lens-note-editor]")!;
    const textarea = editor.querySelector<HTMLTextAreaElement>("textarea")!;
    const done = Array.from(editor.querySelectorAll<HTMLButtonElement>("button")).find(
      (button) => button.textContent === "Done",
    )!;

    act(() => {
      done.focus();
      done.dispatchEvent(
        new KeyboardEvent("keydown", { key: "Tab", bubbles: true, cancelable: true }),
      );
    });
    expect(document.activeElement).toBe(textarea);

    act(() => {
      textarea.dispatchEvent(
        new KeyboardEvent("keydown", {
          key: "Tab",
          shiftKey: true,
          bubbles: true,
          cancelable: true,
        }),
      );
    });
    expect(document.activeElement).toBe(done);
  });

  test("routes cancel and removal through the note workflow", () => {
    const onLeave = vi.fn<() => void>();
    const onDelete = vi.fn<() => void>();
    renderEditor(selectionFixture(), () => {}, { onLeave, onDelete });

    const editor = document.querySelector<HTMLElement>("[data-marimo-lens-note-editor]")!;
    const cancel = Array.from(editor.querySelectorAll<HTMLButtonElement>("button")).find(
      (button) => button.textContent === "Cancel",
    );
    const remove = editor.querySelector<HTMLButtonElement>(
      'button[aria-label="Remove selection S1"]',
    );
    act(() => {
      cancel?.click();
      remove?.click();
    });
    expect(onLeave).toHaveBeenCalledOnce();
    expect(onDelete).toHaveBeenCalledOnce();
  });

  test("keeps the draft open and focused after a backdrop press", () => {
    renderEditor(selectionFixture({ note: "Keep this draft" }), () => {});
    const editor = document.querySelector<HTMLDialogElement>("[data-marimo-lens-note-editor]")!;
    const textarea = document.querySelector<HTMLTextAreaElement>("textarea")!;
    const outside = document.createElement("button");
    document.body.append(outside);

    act(() => {
      outside.focus();
      editor.dispatchEvent(new Event("pointerdown", { bubbles: true, cancelable: true }));
    });

    expect(textarea.value).toBe("Keep this draft");
    expect(document.activeElement).toBe(textarea);
  });
});

function renderEditor(
  selection: Selection,
  onSave: (note: string) => void,
  overrides: EditorOverrides = {},
) {
  const output = document.createElement("div");
  output.id = "output-cell-1";
  output.getBoundingClientRect = () => new DOMRect(0, 0, 400, 240);
  document.body.append(output);
  notebookDom = new NotebookDomAdapter(document, marimoSurface);
  return render(withNotebookDom(editor(selection, onSave, overrides)));
}

type EditorOverrides = Partial<
  Omit<React.ComponentProps<typeof SelectionNoteEditor>, "note"> & Pick<NoteInProgress, "drawn">
>;

function editor(
  selection: Selection,
  onSave: (note: string) => void,
  overrides: EditorOverrides = {},
) {
  return <EditorWithDraft selection={selection} onSave={onSave} {...overrides} />;
}

/** Keep the draft beside the editor, as the Lens state does. */
function EditorWithDraft({
  selection,
  drawn = false,
  ...props
}: EditorOverrides & { selection: Selection; onSave: (note: string) => void }) {
  const [draft, setDraft] = useState<Draft>();
  return (
    <SelectionNoteEditor
      note={{ selection, draft, drawn, motion: "instant", closed: false, leaving: false }}
      saving={false}
      waiting={false}
      onWrite={(note) => setDraft((current) => writtenDraft(current, selection, note) ?? undefined)}
      onLeave={() => {}}
      onDelete={() => {}}
      onAcknowledge={() => {}}
      {...props}
    />
  );
}

function withNotebookDom(children: React.ReactNode) {
  if (!notebookDom) {
    throw new Error("Notebook DOM fixture is unavailable");
  }
  return <NotebookDomProvider adapter={notebookDom}>{children}</NotebookDomProvider>;
}

function setTextareaValue(textarea: HTMLTextAreaElement, value: string): void {
  const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
  setter?.call(textarea, value);
  textarea.dispatchEvent(new Event("input", { bubbles: true }));
}

function buttonTexts(root: ParentNode): Array<string> {
  return Array.from(root.querySelectorAll("button"), (candidate) => candidate.textContent ?? "");
}

function button(root: ParentNode, text: string): HTMLButtonElement {
  const found = Array.from(root.querySelectorAll<HTMLButtonElement>("button")).find(
    (candidate) => candidate.textContent === text,
  );
  if (!found) {
    throw new Error(`No ${text} button`);
  }
  return found;
}

function enter(init: KeyboardEventInit) {
  return new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true, ...init });
}
