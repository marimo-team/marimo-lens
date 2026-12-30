import type { Selection } from "@marimo-lens/protocol";

/**
 * What a person wrote on a selection. The view keeps it by selection ID, so
 * it outlives the editor until the kernel holds the note or the person
 * discards it.
 */
export type Draft = {
  /** The selection as the editor showed it when the draft began. A save replaces only that note. */
  selection: Selection;
  note: string;
  /** Why the kernel did not take the note, until the person writes or sends again. */
  refusal?: string;
};

/** How a selection differs from the one a draft began on. */
export type NoteChange = "reopened" | "changed";

/** Whether the draft holds text that discarding would lose. */
export function hasText(draft: Draft | undefined): boolean {
  return draft !== undefined && !untouched(draft) && draft.note.trim() !== "";
}

/** The note the editor of `current` shows: the draft, or what the selection holds now. */
export function editedNote(draft: Draft | undefined, current: Selection): string {
  return draft && !untouched(draft) ? draft.note : current.note;
}

/** Whether the person changed nothing, as after a refused Done on the note as it was. */
function untouched(draft: Draft): boolean {
  return draft.note === draft.selection.note;
}

/**
 * The draft after the person wrote `note` in the editor of `selection`, or
 * null when it says what the selection holds. No draft means the editor
 * shows the selection's own note, and follows another view's change to it.
 */
export function writtenDraft(
  draft: Draft | undefined,
  selection: Selection,
  note: string,
): Draft | null {
  // A draft that matched another view's note goes on from that note.
  const began = draft && draft.note !== selection.note ? draft.selection : selection;
  return note === began.note ? null : { selection: began, note };
}

/**
 * How `current` no longer holds the note `shown` had, or null when it does.
 * The kernel names each opening of a request, so a reopened request has a new
 * `opening` even when its note and times match the earlier one. A selection
 * drawn in this view has none until the kernel opens its request.
 */
export function noteChange(shown: Selection, current: Selection): NoteChange | null {
  if (shown.opening !== undefined && current.opening !== shown.opening) {
    return "reopened";
  }
  return current.note === shown.note ? null : "changed";
}

/** What saving `draft` would replace on `current` without the person having seen it, or null. */
export function draftConflict(draft: Draft | undefined, current: Selection): NoteChange | null {
  if (!draft || untouched(draft)) {
    return null;
  }
  const change = noteChange(draft.selection, current);
  return change === "changed" && draft.note === current.note ? null : change;
}

/** What a save stopped by `change` tells the person about `current`. */
export function noteChangeMessage(change: NoteChange, current: Selection): string {
  return change === "reopened"
    ? `${current.label} was reopened while you wrote. Replace sends your draft to the reopened request.`
    : "This note changed in another window. Replace saves your draft over it.";
}
