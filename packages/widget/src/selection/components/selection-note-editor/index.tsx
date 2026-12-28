import type { Selection } from "@marimo-lens/protocol";
import type { KeyboardEvent, RefObject } from "react";

import { isAgentMark } from "@marimo-lens/protocol";
import { props as styleProps } from "@stylexjs/stylex";
import { Trash2 } from "lucide-react";
import { useEffect, useId, useRef } from "react";

import type { NotebookDomAdapter } from "@/notebook/notebook-dom";
import type { ViewportBounds } from "@/notebook/viewport";
import type { Draft, NoteChange } from "@/selection/draft";
import type { AnchoredSurfaceAnchor } from "@/ui/anchored-surface";

import { useNotebookDom } from "@/notebook/notebook-dom-context";
import { UNNAMED_CELL } from "@/notebook/target-info";
import { anchorToViewport } from "@/selection/anchor";
import { MarkAuthor, MarkComments } from "@/selection/components/mark-thread";
import { draftConflict, editedNote, noteChangeMessage } from "@/selection/draft";
import { markerExtent } from "@/selection/label-layout";
import { markColor } from "@/selection/mark-color";
import { UNSENT_NOTE } from "@/selection/state";
import { buttonStyles, iconButtonStyles, ui } from "@/styles/primitives";
import { useAnchoredSurface } from "@/ui/anchored-surface";

import { noteEditorStyles } from "./styles";

// The height of an editor with an empty note, and the space it needs beside a
// marker, with the gap to it and to the edge.
const EDITOR_HEIGHT = 190;
const EDITOR_ROOM = EDITOR_HEIGHT + 20;

/** The note open in the editor, and what the person wrote on it. */
export type NoteInProgress = {
  selection: Selection;
  draft: Draft | undefined;
  motion: "animate" | "instant";
  /** Drawn here and not sent yet, so leaving discards the selection too. */
  drawn: boolean;
  /** The request closed while the person wrote, so only the text is left. */
  closed: boolean;
  /** The person asked to leave, and leaving again discards the text. */
  leaving: boolean;
};

type SelectionNoteEditorProps = {
  note: NoteInProgress;
  /** The kernel has not answered the last change to this selection. */
  saving: boolean;
  /** That answer is taking a while. */
  waiting: boolean;
  onWrite: (note: string) => void;
  onSave: (note: string) => void;
  onLeave: () => void;
  onDelete: () => void;
  /** Mark an agent's mark read, which takes it off the output. */
  onAcknowledge: () => void;
};

export function SelectionNoteEditor({
  note: { selection, draft, motion, drawn, closed, leaving },
  saving,
  waiting,
  onWrite,
  onSave,
  onLeave,
  onDelete,
  onAcknowledge,
}: SelectionNoteEditorProps) {
  const surfaceRef = useRef<HTMLDialogElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  // An agent's mark changes only through the agent, so its note reads here.
  const agent = isAgentMark(selection);
  const text = editedNote(draft, selection);
  const conflict = closed || waiting ? null : draftConflict(draft, selection);
  const conflictMessage = conflict ? noteChangeMessage(conflict, selection) : null;
  const status = noteStatus({ selection, closed, waiting, leaving });
  // A retry the change stopped reports the same message the notice shows.
  const refusal = saving || closed || draft?.refusal === conflictMessage ? null : draft?.refusal;
  const fieldId = useId();
  const statusId = useId();
  const errorId = useId();
  const changeId = useId();
  const described = [status && statusId, refusal && errorId, conflict && changeId]
    .filter(Boolean)
    .join(" ");
  // Focus inside the notice returns to the draft when the notice goes away.
  const changeFocusedRef = useRef(false);
  useEffect(() => {
    if (!conflict && changeFocusedRef.current) {
      changeFocusedRef.current = false;
      textareaRef.current?.focus({ preventScroll: true });
    }
  }, [conflict]);
  // Busy controls stay focusable, so a click while a mutation runs does nothing.
  const unlessSaving = (action: () => void) => () => {
    if (!saving) {
      action();
    }
  };
  const save = unlessSaving(() => {
    if (!closed) {
      onSave(text);
    }
  });
  const dom = useNotebookDom();
  // A code selection's editor opens beside its lines where they are now.
  const placed = dom.getTarget(selection.target);
  const anchor = editorAnchor(
    placed?.element ?? null,
    placed?.region ? { ...selection, anchor: placed.region } : selection,
    dom.layoutBounds(),
  );
  const position = useAnchoredSurface({
    anchor,
    open: true,
    preferredPlacement: anchor && anchor.rect.top < 300 ? "below" : "above",
    gap: 8,
    width: 320,
    surfaceHeight: EDITOR_HEIGHT,
    surfaceRef,
    fallback: { inset: { right: 16, bottom: 72 }, placement: "above" },
  });

  useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) {
      closeRef.current?.focus({ preventScroll: true });
      return;
    }
    textarea.focus({ preventScroll: true });
    textarea.setSelectionRange(textarea.value.length, textarea.value.length);
  }, []);

  const title = agent
    ? `Note by ${selection.author.name}`
    : selection.note
      ? "Edit note"
      : "Add note";
  return (
    <dialog
      ref={surfaceRef}
      open
      {...styleProps(
        noteEditorStyles.editor,
        position.placement === "above" ? noteEditorStyles.above : noteEditorStyles.below,
        motion === "instant" ? noteEditorStyles.instant : noteEditorStyles.animated,
      )}
      style={{ ...markColor(selection.author), inset: "auto", ...position.style }}
      data-placement={position.placement}
      data-instant={motion === "instant" ? "true" : "false"}
      data-marimo-lens-note-editor
      data-marimo-lens-selection-cluster={selection.id}
      data-marimo-lens-ui
      aria-label={`${title} for ${selection.label}, ${targetName(dom, selection)}`}
      onPointerDown={(event) => {
        if (event.target !== event.currentTarget) {
          return;
        }
        event.preventDefault();
        (textareaRef.current ?? closeRef.current)?.focus({ preventScroll: true });
      }}
      onKeyDown={(event) => {
        if (!agent && isSaveShortcut(event.nativeEvent)) {
          event.preventDefault();
          event.stopPropagation();
          save();
          return;
        }
        keepTabInside(event, dom.activeElement);
      }}
    >
      <NoteEditorHeader selection={selection} />

      {agent ? (
        <p {...styleProps(noteEditorStyles.note)}>{selection.note}</p>
      ) : (
        <>
          <label {...styleProps(ui.visuallyHidden)} htmlFor={fieldId}>
            Note for selection {selection.label}
          </label>
          <textarea
            id={fieldId}
            ref={textareaRef}
            {...styleProps(noteEditorStyles.input)}
            value={text}
            maxLength={4000}
            rows={3}
            placeholder="Add a note (optional)"
            readOnly={saving || closed}
            aria-invalid={refusal ? "true" : undefined}
            aria-describedby={described || undefined}
            onChange={(event) => onWrite(event.currentTarget.value)}
          />
        </>
      )}

      {status ? (
        <p {...styleProps(noteEditorStyles.status)} id={statusId}>
          {status}
        </p>
      ) : null}

      {refusal ? (
        <p {...styleProps(noteEditorStyles.error)} id={errorId} role="alert">
          {refusal}
        </p>
      ) : null}

      {conflict && conflictMessage ? (
        <NoteChangeNotice
          id={changeId}
          change={conflict}
          message={conflictMessage}
          selection={selection}
          focusedRef={changeFocusedRef}
        />
      ) : null}

      <MarkComments comments={selection.comments} />

      <footer {...styleProps(noteEditorStyles.footer)}>
        {!agent && !drawn && !closed ? (
          <button
            {...styleProps(...iconButtonStyles, ui.danger)}
            type="button"
            onClick={unlessSaving(onDelete)}
            aria-disabled={saving || undefined}
            aria-label={`Remove selection ${selection.label}`}
            title="Remove selection"
          >
            <Trash2 size={14} aria-hidden="true" />
          </button>
        ) : (
          <span />
        )}
        {agent ? (
          <span {...styleProps(noteEditorStyles.actions)}>
            <button ref={closeRef} {...styleProps(...buttonStyles)} type="button" onClick={onLeave}>
              Close
            </button>
            {selection.acknowledgedAt === undefined ? (
              <button
                {...styleProps(...buttonStyles, ui.primary)}
                type="button"
                onClick={unlessSaving(onAcknowledge)}
                aria-disabled={saving || undefined}
                aria-label={`Mark read: take ${selection.label} off the output and tell its agent you saw it`}
              >
                Mark read
              </button>
            ) : null}
          </span>
        ) : (
          <span {...styleProps(noteEditorStyles.actions)}>
            <button
              {...styleProps(...buttonStyles, leaving && ui.danger)}
              type="button"
              onClick={onLeave}
            >
              {waiting ? "Close" : leaving ? "Discard" : "Cancel"}
            </button>
            {closed ? null : (
              <button
                {...styleProps(...buttonStyles, ui.primary)}
                type="button"
                onClick={save}
                aria-disabled={saving || undefined}
                aria-describedby={conflict ? changeId : undefined}
                aria-keyshortcuts="Control+Enter Meta+Enter"
              >
                {saving ? "Saving…" : conflict ? "Replace" : refusal ? "Try again" : "Done"}
              </button>
            )}
          </span>
        )}
      </footer>
    </dialog>
  );
}

/** One line on where the note stands, or null while the person writes. */
function noteStatus({
  selection,
  closed,
  waiting,
  leaving,
}: Pick<NoteInProgress, "selection" | "closed" | "leaving"> & { waiting: boolean }): string | null {
  if (closed) {
    return `${selection.label} is no longer open. Copy your note to keep it.`;
  }
  if (waiting) {
    return "Waiting for the kernel. Your note is sent when it answers.";
  }
  return leaving ? UNSENT_NOTE : null;
}

/**
 * What changed under the analyst's draft, with the note the request holds now
 * behind a disclosure, so the analyst can read it before Replace saves over it.
 */
function NoteChangeNotice({
  id,
  change,
  message,
  selection,
  focusedRef,
}: {
  id: string;
  change: NoteChange;
  message: string;
  selection: Selection;
  focusedRef: RefObject<boolean>;
}) {
  const name =
    change === "reopened"
      ? `Note on reopened ${selection.label}`
      : `Current note on ${selection.label}`;
  return (
    <div
      {...styleProps(noteEditorStyles.change)}
      data-marimo-lens-note-change={change}
      onFocus={() => {
        focusedRef.current = true;
      }}
      onBlur={() => {
        focusedRef.current = false;
      }}
    >
      <p {...styleProps(noteEditorStyles.changeMessage)} id={id} role="alert">
        {message}
      </p>
      <details {...styleProps(noteEditorStyles.changeDetails)}>
        <summary {...styleProps(ui.interactive, noteEditorStyles.changeSummary)}>
          {change === "reopened" ? "Show the reopened note" : "Show the current note"}
        </summary>
        <section
          {...styleProps(noteEditorStyles.current, !selection.note && noteEditorStyles.empty)}
          aria-label={name}
          // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- A long note scrolls here, so the keyboard can focus and scroll it.
          tabIndex={0}
        >
          {selection.note || "No note"}
        </section>
      </details>
    </div>
  );
}

function NoteEditorHeader({ selection }: { selection: Selection }) {
  const dom = useNotebookDom();
  const agent = isAgentMark(selection);
  return (
    <header {...styleProps(noteEditorStyles.header)}>
      <span
        {...styleProps(
          ui.mono,
          noteEditorStyles.selection,
          agent && noteEditorStyles.selectionAuthored,
        )}
      >
        {selection.label}
      </span>
      <span aria-hidden="true">·</span>
      {agent ? (
        <>
          <MarkAuthor author={selection.author} />
          <span aria-hidden="true">·</span>
        </>
      ) : null}
      <span {...styleProps(ui.mono, noteEditorStyles.target)}>{targetName(dom, selection)}</span>
    </header>
  );
}

/**
 * Name what a selection points at by its cells' names, as marimo's editor
 * shows them, or by its description when no cell has a name. An agent's mark
 * can carry its cell's ID as its description, which a person does not read.
 */
function targetName(dom: NotebookDomAdapter, selection: Selection): string {
  const names = selection.target.cellIds.flatMap((cellId) => {
    const name = dom.cellName(cellId);
    return name === null ? [] : [name];
  });
  if (names.length > 0) {
    return names.join(", ");
  }
  const { target, description } = selection;
  return target.cellIds.some((cellId) => description.label === `Cell ${cellId}`)
    ? UNNAMED_CELL
    : description.label;
}

/** Cycle Tab through the editor's own controls, as a modal dialog does. */
function keepTabInside(event: KeyboardEvent<HTMLDialogElement>, active: Element | null): void {
  if (event.key !== "Tab") {
    return;
  }
  const controls = Array.from(
    event.currentTarget.querySelectorAll<HTMLElement>(
      "textarea:not(:disabled), button:not(:disabled)",
    ),
  );
  const first = controls[0];
  const last = controls.at(-1);
  if (event.shiftKey && active === first) {
    event.preventDefault();
    last?.focus({ preventScroll: true });
  } else if (!event.shiftKey && active === last) {
    event.preventDefault();
    first?.focus({ preventScroll: true });
  }
}

function isSaveShortcut(event: globalThis.KeyboardEvent): boolean {
  return (
    event.key === "Enter" &&
    (event.ctrlKey || event.metaKey) &&
    !event.altKey &&
    !event.shiftKey &&
    !event.isComposing &&
    !event.repeat
  );
}

/**
 * What the editor opens above or below, so it covers neither the marker nor
 * what the marker selects. A region with no room on either side keeps its
 * label clear, and the editor opens over its lower part.
 */
function editorAnchor(
  output: HTMLElement | null,
  selection: Selection,
  bounds: ViewportBounds,
): AnchoredSurfaceAnchor | null {
  if (!output) {
    return null;
  }
  const viewport = anchorToViewport(output, selection.anchor);
  const extent = markerExtent(viewport);
  // A code selection's label sits in the gutter beside its first line.
  const top = selection.target.kind === "code" ? viewport.y : extent.top;
  const fits = bounds.bottom - extent.bottom >= EDITOR_ROOM || top - bounds.top >= EDITOR_ROOM;
  const bottom = fits ? extent.bottom : viewport.y;
  return {
    element: output,
    rect: { left: viewport.x, right: viewport.x, top, bottom, width: 0, height: bottom - top },
  };
}
