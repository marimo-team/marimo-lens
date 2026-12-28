import type {
  LensRequest,
  LensState,
  Selection,
  SelectionAnchor,
  SelectionTarget,
} from "@marimo-lens/protocol";
import type { Dispatch, RefObject } from "react";

import { ANALYST, isAbortCause, isAgentMark, isRequest } from "@marimo-lens/protocol";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef } from "react";

import type { LensProtocol } from "@/anywidget/lens-protocol";
import type { NotebookDomAdapter } from "@/notebook/notebook-dom";
import type { SelectionSnapshotCapture } from "@/selection/selection-capture";
import type { SelectionCaptureJob } from "@/selection/selection-capture";
import type { SelectionMotion, UiAction } from "@/selection/state";
import type { TargetTable } from "@/selection/target-table";

import { errorMessage } from "@/anywidget/error";
import {
  documentTargetFields,
  targetBelongsToDocument,
  targetMadeInDocument,
} from "@/notebook/document-identity";
import {
  elementsShowing,
  itemText,
  normalizeText,
  shownText,
  showsOnlyAcrossRecords,
} from "@/notebook/output-text";
import { partIdentity } from "@/notebook/part-identity";
import { anchorCenter, sameAnchor } from "@/selection/anchor";
import { framedAnchor } from "@/selection/anchor-frame";
import { collectDomHint, selectedElement } from "@/selection/dom-hint";
import { noteChange, noteChangeMessage } from "@/selection/draft";
import { revealSelection } from "@/selection/reveal";
import { SelectionCapture } from "@/selection/selection-capture";
import { whereabouts } from "@/selection/whereabouts";
import { focusDock, focusSelectionOrDock } from "@/ui/focus";

import { useRevisionedMutations } from "./revisioned-mutations";

export function useSelectionActions(options: {
  stateRef: RefObject<LensState>;
  committedSelections: ReadonlyArray<Selection>;
  /** The selections drawn here that the kernel does not hold yet. */
  drawings: ReadonlyArray<Selection>;
  dispatch: Dispatch<UiAction>;
  dom: NotebookDomAdapter;
  protocol: LensProtocol;
  /** The open selections this view shows, and where their targets show. */
  targets: TargetTable;
  captureSnapshot?: SelectionSnapshotCapture;
}) {
  const {
    stateRef,
    committedSelections,
    drawings,
    dispatch,
    dom,
    protocol,
    targets,
    captureSnapshot,
  } = options;
  const { selections } = targets;
  const { currentSignal, revise, mutate } = useRevisionedMutations(stateRef, dom.window, dispatch);

  const selectionCapture = useMemo(
    () =>
      new SelectionCapture({
        stateRef,
        dom,
        protocol,
        currentSignal,
        revise,
        mutate,
        announce: (message) => dispatch({ type: "announce", message }),
        captureSnapshot,
      }),
    [captureSnapshot, currentSignal, dispatch, dom, mutate, protocol, revise, stateRef],
  );

  // A layout effect runs in the commit that changed these, so no older list
  // drops a drawing made since.
  useLayoutEffect(() => {
    selectionCapture.reconcile(new Set([...committedSelections, ...drawings].map(({ id }) => id)));
  }, [committedSelections, drawings, selectionCapture]);

  useEffect(() => {
    // Pending images at mount belong to capture jobs from the previous view,
    // except an agent's marks, which wait for a view that shows them.
    for (const selection of stateRef.current.selections) {
      if (
        selection.snapshot.status === "pending" &&
        !isAgentMark(selection) &&
        targetMadeInDocument(selection.target, dom.document)
      ) {
        selectionCapture.settleUnavailable(
          selection.id,
          "Image capture was interrupted when the Lens view closed.",
        );
      }
    }
    return () => selectionCapture.dispose();
  }, [dom, selectionCapture, stateRef]);

  const invalidateSnapshotCapture = useCallback(
    (selectionId: string) => selectionCapture.invalidate(selectionId),
    [selectionCapture],
  );

  /** Capture fresh pixels for a selection the state holds or this view drew. */
  const recapture = useCallback(
    (
      selection: Selection,
      output: HTMLElement,
      detail: Element,
      job: SelectionCaptureJob = selectionCapture.reserve(selection.id),
    ) => {
      const signal = currentSignal();
      void selectionCapture.capture(selection, output, detail, job).catch((error: unknown) => {
        if (signal.aborted || isAbortCause(error)) {
          return;
        }
        dispatch({ type: "announce", message: errorMessage(error, "Snapshot capture failed") });
      });
    },
    [currentSignal, dispatch, selectionCapture],
  );

  // A pending image whose target this document no longer shows cannot arrive,
  // so the kernel stops waiting for it. An agent's mark waits until its
  // output shows, then this view captures it once. The analyst's image comes
  // from the page load they selected in. Any page that shows an agent's mark
  // captures it, and the kernel keeps the first image a view settles.
  const capturedMarks = useRef(new Set<string>());
  const missingTexts = useRef(new Set<string>());
  useEffect(() => {
    const open = new Set(selections.map(({ id }) => id));
    for (const ids of [capturedMarks.current, missingTexts.current]) {
      for (const id of ids) {
        if (!open.has(id)) {
          ids.delete(id);
        }
      }
    }
    for (const [index, selection] of selections.entries()) {
      const agent = isAgentMark(selection);
      // An agent's mark settled as unavailable captures when its text shows.
      const awaitsImage =
        selection.snapshot.status === "pending" ||
        (agent && selection.snapshot.status === "failed");
      const captures = agent ? targetBelongsToDocument : targetMadeInDocument;
      if (!awaitsImage || !captures(selection.target, dom.document)) {
        continue;
      }
      const output = targets.elements[index];
      if (!agent) {
        if (!output) {
          selectionCapture.settleUnavailable(selection.id);
        }
      } else if (output && !capturedMarks.current.has(selection.id)) {
        capturedMarks.current.add(selection.id);
        recapture(selection, output, detailElement(dom, selection.anchor, output));
      } else if (
        !output &&
        selection.snapshot.status === "pending" &&
        !missingTexts.current.has(selection.id)
      ) {
        // An agent's mark names text its output does not show once. A widget
        // renders after its output mounts, so the text gets a second to
        // appear before the mark settles as unavailable, which tells the
        // agent why.
        if (missingText(dom, selection) === null) {
          continue;
        }
        missingTexts.current.add(selection.id);
        const signal = currentSignal();
        dom.window.setTimeout(() => {
          const reason = signal.aborted ? null : missingText(dom, selection);
          if (reason === null) {
            missingTexts.current.delete(selection.id);
            return;
          }
          selectionCapture.settleUnavailable(selection.id, reason);
        }, 1000);
      }
    }
  }, [currentSignal, dom, recapture, selectionCapture, selections, targets]);

  /**
   * Draw a selection and open its note. The kernel hears of it once, with its
   * note and image, when the person presses Done, so a drawing they leave or
   * a kernel that answers late makes no request without its note.
   */
  const beginSelection = useCallback(
    (
      target: SelectionTarget,
      output: HTMLElement,
      anchor: SelectionAnchor,
      detailElement: Element,
      motion: SelectionMotion = "animate",
    ) => {
      currentSignal().throwIfAborted();
      // Code lines follow the code itself, so they keep no frame and no hint.
      const code = target.kind === "code";
      const selected = selectedElement(detailElement, output, anchor);
      const selection: Selection = {
        id: createSelectionId(dom.window),
        label: stateRef.current.nextLabel,
        note: "",
        target,
        createdAt: new dom.window.Date().toISOString(),
        anchor: code ? anchor : framedAnchor(anchor, selected, output),
        description: dom.describeTarget({ target, element: output }),
        snapshot: { status: "pending" },
        author: ANALYST,
        comments: [],
      };
      if (!code) {
        selection.domHint = collectDomHint(selected, output);
        Object.assign(selection, partIdentity(selected, output));
      }
      dispatch({ type: "selectionDrawn", selection, motion });
      const job = selectionCapture.draw(selection, output, detailElement);
      recapture(selection, output, detailElement, job);
    },
    [currentSignal, dispatch, dom, recapture, selectionCapture, stateRef],
  );

  const activateSelection = useCallback(
    (selectionId: string) => {
      mutate({
        run: (state) =>
          state.currentSelectionId === selectionId
            ? Promise.resolve({ revision: state.revision })
            : protocol.activateSelection(selectionId, state.revision),
        until: (latest) => latest.currentSelectionId === selectionId,
        done: () => dispatch({ type: "activationSettled", selectionId }),
        failed: "Selection could not be activated",
        onFailure: (failure) => dispatch({ type: "activationSettled", selectionId, failure }),
      });
      dispatch({ type: "selectionActivated", selectionId });
    },
    [dispatch, mutate, protocol],
  );

  const openNote = useCallback(
    (selectionId: string, motion: SelectionMotion = "animate") => {
      const selection = stateRef.current.selections.find(({ id }) => id === selectionId);
      // An agent's mark asks nothing, so it never becomes current.
      const activates = !selection || isRequest(selection);
      if (activates) {
        activateSelection(selectionId);
      }
      dispatch({ type: "editNote", selectionId, motion, activates });
    },
    [activateSelection, dispatch, stateRef],
  );

  /**
   * Commit `note` on the selection the editor `shown`. A drawing the kernel
   * does not hold yet is created with it. On a selection the kernel holds,
   * each attempt, a retry after a conflict included, stops when another view
   * changed the note or reopened the request.
   */
  const saveNote = useCallback(
    (shown: Selection, note: string, drawn: boolean) => {
      const { id: selectionId } = shown;
      // A drawing becomes a request when the person sends it.
      const drawing = { ...shown, note, createdAt: new dom.window.Date().toISOString() };
      let label = shown.label;
      let sent = note;
      mutate({
        requiresReply: !drawn,
        busyId: selectionId,
        run: (state) => {
          const current = state.selections.find(({ id }) => id === selectionId);
          if (!current && drawn) {
            const image = selectionCapture.drawnImage(selectionId);
            const label = state.nextLabel;
            return image?.status === "available"
              ? protocol.createSelection(
                  { ...drawing, label, snapshot: image.snapshot.metadata },
                  state.revision,
                  image.snapshot.bytes,
                )
              : protocol.createSelection(
                  { ...drawing, label, snapshot: image?.snapshot ?? drawing.snapshot },
                  state.revision,
                );
          }
          if (!current) {
            throw new Error(`${shown.label} is no longer open.`);
          }
          label = current.label;
          // Done on a note the person left as it was sends what the request holds.
          sent = note === shown.note ? current.note : note;
          const change = sent === current.note ? null : noteChange(shown, current);
          if (change) {
            throw new Error(noteChangeMessage(change, current));
          }
          return protocol.saveNote({ ...current, note: sent }, state.revision);
        },
        until: (latest) =>
          latest.selections.some(
            (selection) => selection.id === selectionId && selection.note === sent,
          ),
        done: () => {
          const saved = stateRef.current.selections.find(({ id }) => id === selectionId);
          dispatch({ type: "noteSaveSucceeded", selectionId, label: saved?.label ?? label });
          focusSelectionOrDock(dom, selectionId);
          const place = drawn && saved ? selectionCapture.release(saved) : null;
          if (saved && place) {
            recapture(saved, place.output, place.detailElement);
          }
        },
        failed: "Note could not be saved",
        onFailure: (message) =>
          dispatch({ type: "noteSaveFailed", selection: shown, note, message }),
      });
    },
    [dispatch, dom, mutate, protocol, recapture, selectionCapture, stateRef],
  );

  const deleteSelection = useCallback(
    (selection: Selection) => {
      // Focus moves to the selection beside the removed one, so removing
      // several in a row keeps the person in the list.
      const open = stateRef.current.selections;
      const index = open.findIndex(({ id }) => id === selection.id);
      const neighbor = open[index + 1] ?? open[index - 1];
      mutate({
        busyId: selection.id,
        run: (state) =>
          state.selections.some(({ id }) => id === selection.id)
            ? protocol.deleteSelection(selection.id, state.revision)
            : Promise.resolve({ revision: state.revision }),
        until: (latest) => !latest.selections.some(({ id }) => id === selection.id),
        done: () => {
          invalidateSnapshotCapture(selection.id);
          dispatch({ type: "announce", message: `${selection.label} removed.` });
          if (neighbor && stateRef.current.selections.some(({ id }) => id === neighbor.id)) {
            focusSelectionOrDock(dom, neighbor.id);
          } else {
            focusDock(dom);
          }
        },
        failed: `${selection.label} could not be removed`,
      });
    },
    [dispatch, dom, invalidateSnapshotCapture, mutate, protocol, stateRef],
  );

  const acknowledgeMark = useCallback(
    (selection: Selection) => {
      const acknowledged = (state: { selections: ReadonlyArray<Selection> }) =>
        state.selections.find(({ id }) => id === selection.id)?.acknowledgedAt !== undefined;
      mutate({
        busyId: selection.id,
        run: (state) =>
          state.selections.some(({ id }) => id === selection.id) && !acknowledged(state)
            ? protocol.acknowledgeMark(selection.id, state.revision)
            : Promise.resolve({ revision: state.revision }),
        until: (latest) =>
          acknowledged(latest) || !latest.selections.some(({ id }) => id === selection.id),
        done: () => {
          dispatch({ type: "markAcknowledged", selectionId: selection.id });
          dispatch({ type: "announce", message: `${selection.label} marked read.` });
          focusSelectionOrDock(dom, selection.id);
        },
        failed: `${selection.label} could not be marked read`,
      });
    },
    [dispatch, dom, mutate, protocol],
  );

  const reopenSelection = useCallback(
    (entry: LensRequest) => {
      mutate({
        busyId: entry.id,
        run: (state) => {
          const existing = state.selections.find(({ id }) => id === entry.id);
          return existing && selectionMatchesEntry(existing, entry)
            ? Promise.resolve({ revision: state.revision })
            : protocol.reopenSelection({
                selectionId: entry.id,
                opening: entry.opening,
                ...documentTargetFields(dom.document),
                expectedRevision: state.revision,
              });
        },
        until: (latest) => {
          const reopened = latest.selections.find(({ id }) => id === entry.id);
          return (
            latest.currentSelectionId === entry.id &&
            reopened !== undefined &&
            selectionMatchesEntry(reopened, entry)
          );
        },
        done: () => {
          const reopened = requireSelection(stateRef.current, entry.id);
          dispatch({ type: "reopened", label: reopened.label });
          const output = dom.getTarget(reopened.target)?.element;
          if (output) {
            revealSelection(dom, reopened, "smooth");
            recapture(reopened, output, detailElement(dom, reopened.anchor, output));
          } else {
            dispatch({
              type: "announce",
              message: `${reopened.label} reopened. ${notShown(reopened, dom)}`,
              tone: "error",
            });
          }
          focusSelectionOrDock(dom, reopened.id);
        },
        failed: `${entry.label} could not be reopened`,
      });
    },
    [dispatch, dom, mutate, protocol, recapture, stateRef],
  );

  const repositionSelection = useCallback(
    (selection: Selection, adjusted: SelectionAnchor) => {
      currentSignal().throwIfAborted();
      const output = dom.getTarget(selection.target)?.element;
      if (!output) {
        dispatch({ type: "announce", message: notShown(selection, dom), tone: "error" });
        return;
      }
      const detail = detailElement(dom, adjusted, output);
      const selected = selectedElement(detail, output, adjusted);
      const anchor = framedAnchor(adjusted, selected, output);
      const domHint = collectDomHint(selected, output);
      const named = partIdentity(selected, output);
      mutate({
        busyId: selection.id,
        run: (state) => {
          const current = requireSelection(state, selection.id);
          const prior = current.snapshot;
          const snapshot: Selection["snapshot"] =
            prior.status === "available"
              ? { ...prior, status: "outdated" }
              : prior.status === "outdated"
                ? prior
                : { status: "pending" };
          return protocol.putSelection(
            { ...current, anchor, domHint, output: named.output, part: named.part, snapshot },
            prior.status === "available" || prior.status === "outdated" ? "preserve" : "clear",
            state.revision,
          );
        },
        until: (latest) =>
          latest.selections.some(
            (candidate) => candidate.id === selection.id && sameAnchor(candidate.anchor, anchor),
          ),
        done: () => {
          const saved = stateRef.current.selections.find(({ id }) => id === selection.id);
          if (!saved) {
            return;
          }
          const job = selectionCapture.reserve(selection.id);
          dispatch({ type: "announce", message: `${saved.label} adjusted.` });
          recapture(saved, output, detail, job);
        },
        failed: `${selection.label} could not be adjusted`,
      });
    },
    [currentSignal, dispatch, dom, mutate, protocol, recapture, selectionCapture, stateRef],
  );

  return {
    beginSelection,
    activateSelection,
    openNote,
    saveNote,
    deleteSelection,
    acknowledgeMark,
    reopenSelection,
    repositionSelection,
    invalidateSnapshotCapture,
  };
}

function notShown({ label, target }: Selection, dom: NotebookDomAdapter): string {
  return `${label} is ${whereabouts(target, dom)}.`;
}

/** The element under an anchor's center, which describes and frames the selection. */
function detailElement(dom: NotebookDomAdapter, anchor: SelectionAnchor, output: HTMLElement) {
  const point = anchorCenter(output, anchor);
  return dom.deepestElementAtPoint(point.x, point.y) ?? output;
}

/** Whether `selection` is `entry` reopened, which names no previous resolution when it was interrupted. */
/** Whether `selection` is `entry` reopened: after its reply, or from a kernel that stopped. */
function selectionMatchesEntry(selection: Selection, entry: LensRequest): boolean {
  return (
    selection.previousResolution?.opening === (entry.state === "open" ? undefined : entry.opening)
  );
}

function createSelectionId(ownerWindow: Window & typeof globalThis): string {
  return (
    ownerWindow.crypto.randomUUID?.() ??
    `selection-${ownerWindow.Date.now().toString(36)}-${ownerWindow.Math.random().toString(36).slice(2, 10)}`
  );
}

function requireSelection(state: LensState, selectionId: string): Selection {
  const selection = state.selections.find((candidate) => candidate.id === selectionId);
  if (!selection) {
    throw new Error("Selection is no longer available");
  }
  return selection;
}

/**
 * Why an agent's mark on text cannot show, in words that let the agent fix
 * it: the output shows the text nowhere, or in several places, which the
 * reason quotes by their rows. Null when it shows once or the output is
 * absent.
 */
function missingText(dom: NotebookDomAdapter, selection: Selection): string | null {
  const { target } = selection;
  if (target.kind !== "notebook" || target.text === undefined) {
    return null;
  }
  const output = dom.getOutputCell(target.cellIds[0]);
  if (output === null) {
    return null;
  }
  const matches = elementsShowing(output.element, target.text);
  if (matches.length === 1) {
    return null;
  }
  const text = clipped(target.text, 80);
  if (matches.length === 0) {
    return showsOnlyAcrossRecords(output.element, target.text)
      ? `The output shows the words of "${text}" only across several rows. ` +
          "Quote words that one row shows."
      : `The output does not show "${text}" now. A table shows one page of rows, ` +
          "and printed output sits outside the output.";
  }
  // Each place is quoted by what its row shows besides the text, which is
  // what tells the places apart.
  const words = target.text.split(/\s+/).filter(Boolean);
  const places = matches.slice(0, 3).map((match) => {
    const row = itemText(match, output.element, 4000) ?? shownText(match);
    const rest = words.reduce(
      (left, word) => left.replace(new RegExp(escaped(word), "i"), ""),
      row,
    );
    return `"${clipped(normalizeText(rest), 50)}"`;
  });
  return (
    `The output shows "${text}" in ${matches.length} places, in rows with ${places.join(", ")}. ` +
    "Add a word from the one you mean."
  );
}

function escaped(word: string): string {
  return word.replaceAll(/[.*+?^${}()|[\]\\]/g, String.raw`\$&`);
}

function clipped(text: string, length: number): string {
  return text.length <= length ? text : `${text.slice(0, length - 1)}…`;
}
