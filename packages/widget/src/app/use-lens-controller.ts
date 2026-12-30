import type { Selection } from "@marimo-lens/protocol";
import type { Dispatch, RefObject } from "react";

import { captureOutputSnapshot } from "@marimo-lens/image-capture";
import { isRequest } from "@marimo-lens/protocol";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useReducer,
  useRef,
  useSyncExternalStore,
} from "react";

import type { LensModel } from "@/anywidget/model";
import type { LensActions, LensContextValue, LensState } from "@/context/lens-context";
import type { NotebookDomAdapter } from "@/notebook/notebook-dom";
import type { NoteInProgress } from "@/selection/components/selection-note-editor";
import type { RevealMotion } from "@/selection/reveal";
import type { UiAction, UiState } from "@/selection/state";

import { failureMessage } from "@/anywidget/error";
import { useLensModel } from "@/anywidget/model";
import { useLatestCommitted } from "@/app/committed-ref";
import { useAdjustmentSlot } from "@/app/use-adjustment-slot";
import { useOutputCapture } from "@/app/use-output-capture";
import { useRequestActions } from "@/app/use-request-actions";
import { canPair } from "@/dock/agents";
import { sheetRows } from "@/dock/request-sheet/sheet-rows";
import { useNotebookDom } from "@/notebook/notebook-dom-context";
import { showReceipt } from "@/receipts/receipt-registry";
import { useDocumentInteractions } from "@/selection/document-interactions";
import { hasText } from "@/selection/draft";
import { revealSelection } from "@/selection/reveal";
import { useSelectionActions } from "@/selection/selection-actions";
import { discardsText, INITIAL_UI_STATE, uiReducer } from "@/selection/state";
import { useTargetTable } from "@/selection/target-table";
import { whereabouts } from "@/selection/whereabouts";
import { useTargetAttention } from "@/transient/use-target-attention";
import { focusDock, focusSelectionOrDock } from "@/ui/focus";

export type LensDependencies = {
  captureOutputSnapshot: typeof captureOutputSnapshot;
  useLensModel: typeof useLensModel;
  useSelectionActions: typeof useSelectionActions;
};

export const defaultDependencies: LensDependencies = {
  captureOutputSnapshot,
  useLensModel,
  useSelectionActions,
};

type SelectionActions = ReturnType<typeof useSelectionActions>;

/**
 * Run one Lens view: its interaction state, selection and request actions,
 * and attention, published as the Lens context plus what the overlay
 * layers draw.
 */
export function useLensController(dependencies: LensDependencies) {
  const dom = useNotebookDom();
  const model = dependencies.useLensModel(dom.window);
  // Availability and capture settlement read targets in this render and its
  // effects, so the adapter takes the selector before they do.
  dom.setSelector(model.selector);
  useLayoutEffect(() => dom.publishSelector(), [dom, model.selector]);
  const [ui, dispatch] = useReducer(uiReducer, INITIAL_UI_STATE);
  const uiRef = useLatestCommitted(ui);
  const stateRef = useLatestCommitted(model.state);
  const adjustment = useAdjustmentSlot();
  const open = useOpenSelections(model, ui);
  const selectionActions = dependencies.useSelectionActions({
    stateRef,
    committedSelections: model.state.selections,
    drawings: ui.drawings,
    dispatch,
    dom,
    protocol: model.protocol,
    targets: open.targets,
  });
  const waiting = useSyncExternalStore(
    model.protocol.waiting.subscribe,
    model.protocol.waiting.get,
  );
  useOutputCapture(model.protocol, dom, dependencies.captureOutputSnapshot, stateRef);
  const attention = useTargetAttention(model.protocol, dom, model.state);
  useCloseSheetForTrail(attention.presentation?.trail?.id, dispatch);
  useEndSentNotice(ui.notice, attention, model.state.selections, dispatch);
  useFocusAfterResolve(dom, open.selections, open.currentSelectionId);
  const requestActions = useRequestActions({
    protocol: model.protocol,
    dispatch,
    requests: model.requests,
  });
  const leaveNote = useLeaveNote(uiRef, stateRef, dispatch, dom);
  useDocumentInteractions({
    workflow: ui.workflow,
    uiRef,
    dispatch,
    dom,
    beginSelection: selectionActions.beginSelection,
    leaveNote,
    cancelAdjustment: adjustment.cancelAdjustment,
  });

  const { requests } = requestActions;
  // The sheet lists what the kernel holds. A drawing shows on its output.
  const rows = sheetRows({ selections: model.state.selections, targets: open.targets, requests });
  const hasRows = rows.now.length > 0 || rows.earlier.length > 0;
  const sheetOpen = ui.sheetOpen && (hasRows || canPair(model.agents));
  // An empty Earlier is not selectable, so the sheet shows Now.
  const sheetTab = rows.earlier.length === 0 ? "now" : ui.sheetTab;
  const note = noteInProgress(ui, model.state.selections, open.selections);
  useSettleUi(ui, open.selections, sheetOpen, hasRows, note !== null, dispatch);
  const actions = useLensActions({
    dispatch,
    dom,
    leaveNote,
    protocol: model.protocol,
    selectionActions,
    requestActions,
  });

  const armed = ui.workflow.mode === "armed" || ui.workflow.mode === "dragging";
  const noteOpen = note !== null;
  const { selections, currentSelectionId, targets, busySelectionIds } = open;
  const { workingOpening } = attention;
  // Keep the value stable across drags and other interaction-only renders, so
  // context consumers render when what they read changes.
  const { shownMarkId } = ui;
  // The line about a sent request ends with the request, as when it is answered.
  const notice =
    ui.notice?.kind === "sent" && !held(model.state.selections, ui.notice.selectionId)
      ? null
      : ui.notice;
  // The note editor says itself that its note waits.
  const changeWaits = waiting && !noteOpen && (busySelectionIds.size > 0 || requestActions.pending);
  const state = useMemo<LensState>(
    () => ({
      selections,
      currentSelectionId,
      shownMarkId,
      targets,
      busySelectionIds,
      workingOpening,
      requests,
      armed,
      interactionLocked: noteOpen,
      sheetOpen,
      sheetTab,
      cellNames: model.cellNames,
      agents: model.agents,
      record: model.record,
      notice,
      waiting: changeWaits,
    }),
    [
      notice,
      changeWaits,
      selections,
      currentSelectionId,
      shownMarkId,
      targets,
      busySelectionIds,
      workingOpening,
      requests,
      armed,
      noteOpen,
      sheetOpen,
      sheetTab,
      model.cellNames,
      model.agents,
      model.record,
    ],
  );
  const context = useMemo<LensContextValue>(() => ({ state, actions }), [state, actions]);

  return {
    context,
    css: model.css,
    ui,
    dispatch,
    dom,
    note,
    waiting,
    leaveNote,
    attention,
    adjustment,
    selectionActions,
  };
}

/**
 * Leave the open note, as Escape, Cancel, and closing the dock do. Returns
 * whether it closed: the first attempt on text the person has not sent only
 * says that leaving discards it.
 */
function useLeaveNote(
  uiRef: RefObject<UiState>,
  stateRef: RefObject<LensModel["state"]>,
  dispatch: Dispatch<UiAction>,
  dom: NotebookDomAdapter,
): () => boolean {
  return useCallback(() => {
    const ui = uiRef.current;
    if (ui.workflow.mode !== "editingNote") {
      return true;
    }
    dispatch({ type: "leaveNote" });
    if (discardsText(ui) && !ui.workflow.leaving) {
      return false;
    }
    const { selectionId } = ui.workflow;
    if (held(stateRef.current.selections, selectionId)) {
      focusSelectionOrDock(dom, selectionId);
    } else {
      focusDock(dom);
    }
    return true;
  }, [dispatch, dom, stateRef, uiRef]);
}

/**
 * Move focus to the current selection, or the dock, when the selection that
 * held it leaves the state, as a resolved one does. Focus elsewhere stays.
 */
function useFocusAfterResolve(
  dom: NotebookDomAdapter,
  selections: ReadonlyArray<Selection>,
  currentSelectionId: string | null,
) {
  const focused = useRef<string | null>(null);
  useEffect(() => {
    const track = () => {
      const active = dom.activeElement;
      focused.current =
        active?.closest<HTMLElement>("[data-marimo-lens-selection-cluster]")?.dataset
          .marimoLensSelectionCluster ?? null;
    };
    track();
    // Focus moving inside the Lens root reaches the root's listeners, and
    // focus moving into the notebook reaches the document's.
    const roots = new Set<Document | ShadowRoot>([dom.document, dom.uiRoot]);
    for (const root of roots) {
      root.addEventListener("focusin", track);
    }
    return () => {
      for (const root of roots) {
        root.removeEventListener("focusin", track);
      }
    };
  }, [dom]);
  useLayoutEffect(() => {
    const selectionId = focused.current;
    if (selectionId === null || selections.some(({ id }) => id === selectionId)) {
      return;
    }
    focused.current = null;
    const active = dom.activeElement;
    if (
      active === null ||
      active === dom.document.body ||
      active.matches("[data-marimo-lens-portal]")
    ) {
      focusSelectionOrDock(dom, currentSelectionId ?? selectionId);
    }
  }, [currentSelectionId, dom, selections]);
}

/** A Trail takes over the dock, so starting one closes the requests sheet. */
function useCloseSheetForTrail(trailId: string | undefined, dispatch: Dispatch<UiAction>) {
  useEffect(() => {
    if (trailId) {
      dispatch({ type: "setSheetOpen", open: false });
    }
  }, [dispatch, trailId]);
}

/** An agent that points at a sent request has it, so the line about where it is ends. */
function useEndSentNotice(
  notice: UiState["notice"],
  { presentation, workingOpening }: ReturnType<typeof useTargetAttention>,
  selections: ReadonlyArray<Selection>,
  dispatch: Dispatch<UiAction>,
) {
  const locator = presentation?.locator;
  const reached =
    notice?.kind === "sent" &&
    ((locator?.kind === "selection" && locator.label === notice.label) ||
      selections.some(
        ({ id, opening }) => id === notice.selectionId && opening === workingOpening,
      ));
  useEffect(() => {
    if (reached) {
      dispatch({ type: "dismissNotice" });
    }
  }, [dispatch, reached]);
}

/**
 * Settle the interaction state after requests change underneath it. A note
 * whose selection closed ends unless it holds text, a note the kernel refused
 * opens again, and a sheet with nothing left to list closes.
 */
function useSettleUi(
  ui: UiState,
  selections: ReadonlyArray<Selection>,
  sheetOpen: boolean,
  hasRows: boolean,
  noteOpen: boolean,
  dispatch: Dispatch<UiAction>,
) {
  const noteGone = ui.workflow.mode === "editingNote" && !noteOpen;
  const refused =
    ui.workflow.mode === "idle" && !sheetOpen
      ? [...ui.drafts].find(
          ([id, draft]) =>
            draft.refusal !== undefined &&
            !ui.busySelectionIds.has(id) &&
            (held(selections, id) || hasText(draft)),
        )?.[0]
      : undefined;
  const hadRows = useRef(hasRows);
  useEffect(() => {
    if (refused !== undefined) {
      dispatch({ type: "editNote", selectionId: refused });
    }
  }, [dispatch, refused]);
  useEffect(() => {
    if (noteGone) {
      dispatch({ type: "closeNote" });
    }
  }, [dispatch, noteGone]);
  useEffect(() => {
    // Opening the pairing prompt starts empty. Clearing the last row closes the sheet.
    if (ui.sheetOpen && (!sheetOpen || (hadRows.current && !hasRows))) {
      dispatch({ type: "setSheetOpen", open: false });
    }
    hadRows.current = hasRows;
  }, [dispatch, ui.sheetOpen, sheetOpen, hasRows]);
}

/** The open selections as this view shows them, with the drawings the kernel does not hold yet. */
function useOpenSelections(model: LensModel, ui: UiState) {
  const { selections: stored, nextLabel } = model.state;
  const selections = useMemo(
    () => withDrawings(stored, ui.drawings, nextLabel),
    [stored, ui.drawings, nextLabel],
  );
  const targets = useTargetTable(selections);
  return {
    selections,
    currentSelectionId: ui.optimisticCurrentSelectionId ?? model.state.currentSelectionId,
    targets,
    busySelectionIds: ui.busySelectionIds,
  };
}

/**
 * The note being written. It stays while its selection is open, and while it
 * holds text the person has not discarded.
 */
function noteInProgress(
  ui: UiState,
  stored: ReadonlyArray<Selection>,
  selections: ReadonlyArray<Selection>,
): NoteInProgress | null {
  const { workflow, drafts } = ui;
  if (workflow.mode !== "editingNote") {
    return null;
  }
  const { selectionId } = workflow;
  const open = selections.find(({ id }) => id === selectionId);
  const draft = drafts.get(selectionId);
  const selection = open ?? (hasText(draft) ? draft?.selection : undefined);
  return selection
    ? {
        selection,
        draft,
        motion: workflow.motion,
        drawn: open !== undefined && !held(stored, selectionId),
        closed: open === undefined,
        leaving: workflow.leaving === true,
      }
    : null;
}

function useLensActions({
  dispatch,
  dom,
  leaveNote,
  protocol,
  selectionActions,
  requestActions,
}: {
  dispatch: Dispatch<UiAction>;
  dom: NotebookDomAdapter;
  leaveNote: () => boolean;
  protocol: LensModel["protocol"];
  selectionActions: SelectionActions;
  requestActions: ReturnType<typeof useRequestActions>;
}): LensActions {
  const { readRequest, answer } = requestActions;
  const { activateSelection, deleteSelection, acknowledgeMark, reopenSelection } = selectionActions;
  return useMemo<LensActions>(
    () => ({
      toggleArmed: () =>
        dispatch({
          type: "toggleArm",
          touch: dom.window.matchMedia("(pointer: coarse)").matches,
        }),
      leaveNote,
      dismissNotice: () => dispatch({ type: "dismissNotice" }),
      toggleSheet: () => dispatch({ type: "toggleSheet" }),
      setSheetTab: (tab) => dispatch({ type: "setSheetTab", tab }),
      showReceipt: (request) => {
        if (showReceipt(dom.document, request.opening)) {
          dispatch({ type: "setSheetOpen", open: false });
        } else {
          dispatch({
            type: "announce",
            message: "The reply is not on this page now.",
            tone: "error",
          });
        }
      },
      activateSelection: (selection: Selection, motion: RevealMotion) => {
        const shown = dom.getTarget(selection.target) !== null;
        if (shown) {
          revealSelection(dom, selection, motion);
        }
        // An agent's mark asks nothing, so it never becomes current. It
        // shows as current instead, so the analyst sees which one they opened.
        if (isRequest(selection)) {
          activateSelection(selection.id);
        } else {
          dispatch({ type: "showMark", selectionId: selection.id });
        }
        if (!shown) {
          const { label, target } = selection;
          const place = whereabouts(target, dom);
          dispatch({
            type: "announce",
            message: isRequest(selection)
              ? `${label} is now current for your agent. It is ${place}.`
              : `${label} is ${place}.`,
            tone: "info",
          });
        }
      },
      deleteSelection,
      acknowledgeMark,
      readRequest,
      answer,
      stopRecord: () => {
        protocol.stopRecord().then(
          () =>
            dispatch({
              type: "announce",
              message: "Lens writes nothing more to disk until the kernel restarts.",
            }),
          (error: unknown) =>
            dispatch({
              type: "announce",
              message: failureMessage(error, "Lens could not stop writing"),
              tone: "error",
            }),
        );
      },
      reopen: (request) => {
        // Python leaves the selection out when one of its cells is gone.
        const target = request.selection?.target;
        if (target && dom.getTarget(target)) {
          reopenSelection(request);
        } else {
          const place = request.selection
            ? whereabouts(request.selection.target, dom)
            : "not on this page now";
          dispatch({
            type: "announce",
            message: `${request.label ?? "This request"} cannot be reopened here. It is ${place}.`,
            tone: "error",
          });
        }
      },
      loadImage: (sha256) => protocol.getImage(sha256),
      loadRelated: (selectionId) => protocol.getRelated(selectionId),
      chooseAgent: (agentId) => {
        protocol.chooseAgent(agentId).catch((error: unknown) => {
          dispatch({
            type: "announce",
            message: failureMessage(error, "The agent could not be chosen"),
            tone: "error",
          });
        });
      },
    }),
    [
      acknowledgeMark,
      activateSelection,
      answer,
      deleteSelection,
      dispatch,
      dom,
      leaveNote,
      protocol,
      readRequest,
      reopenSelection,
    ],
  );
}

/**
 * The kernel's selections, then each drawing it does not hold, under the
 * label it would get if it were sent next.
 */
function withDrawings(
  stored: ReadonlyArray<Selection>,
  drawings: ReadonlyArray<Selection>,
  nextLabel: string,
): ReadonlyArray<Selection> {
  const next = Number(nextLabel.slice(1));
  const drawn = drawings.filter((drawing) => !held(stored, drawing.id));
  return drawn.length === 0
    ? stored
    : [...stored, ...drawn.map((drawing, index) => ({ ...drawing, label: `S${next + index}` }))];
}

function held(selections: ReadonlyArray<Selection>, selectionId: string): boolean {
  return selections.some(({ id }) => id === selectionId);
}
