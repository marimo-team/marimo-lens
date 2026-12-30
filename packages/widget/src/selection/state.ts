import type { Selection, SelectionAnchor } from "@marimo-lens/protocol";

import type { NotebookDomAdapter } from "@/notebook/notebook-dom";
import type { TargetSurface } from "@/notebook/target-surface";
import type { ViewportPoint } from "@/notebook/types";
import type { Draft } from "@/selection/draft";

import { viewportToContent } from "@/selection/anchor";
import { hasText, writtenDraft } from "@/selection/draft";

export type SelectionMotion = "animate" | "instant";
/** The requests sheet's tabs: Now, the live requests, and Earlier, the settled ones. */
export type SheetTab = "now" | "earlier";

export type WorkflowState =
  | { mode: "idle" }
  | { mode: "armed"; activeTarget: TargetSurface | null }
  | {
      mode: "dragging";
      target: TargetSurface;
      pointerId: number;
      start: ViewportPoint;
      current: ViewportPoint;
    }
  | {
      mode: "editingNote";
      selectionId: string;
      motion: SelectionMotion;
      /** The person asked to leave a note they have not sent. Asking again discards it. */
      leaving?: boolean;
    };

/**
 * The line the dock shows: what went wrong, or the request the person just
 * sent, whose delivery the line follows. The live region reads it too.
 */
export type Notice =
  | { kind: "error" | "info"; text: string }
  | { kind: "sent"; selectionId: string; label: string };

export type UiState = {
  workflow: WorkflowState;
  /**
   * The selections drawn here that the kernel does not hold yet. A drawing
   * reaches the kernel once, with its note, when the person presses Done.
   */
  drawings: ReadonlyArray<Selection>;
  /** What the person wrote, by selection ID, until the kernel holds it or they discard it. */
  drafts: ReadonlyMap<string, Draft>;
  optimisticCurrentSelectionId: string | null;
  busySelectionIds: ReadonlySet<string>;
  sheetOpen: boolean;
  sheetTab: SheetTab;
  /**
   * The agent's mark the analyst last opened. It never becomes current, so
   * the dock and its marker show it as current while it stays shown.
   */
  shownMarkId: string | null;
  /** What the live region reads. */
  announcement: string;
  notice: Notice | null;
};

export type UiAction =
  /** `touch` tells how a finger draws, which no tooltip shows there. */
  | { type: "arm"; touch?: boolean }
  | { type: "disarm" }
  | { type: "toggleArm"; touch?: boolean }
  | { type: "focusTarget"; target: TargetSurface | null }
  | {
      type: "startDrag";
      target: TargetSurface;
      pointerId: number;
      point: ViewportPoint;
    }
  | { type: "moveDrag"; pointerId: number; point: ViewportPoint }
  | { type: "selectionDrawn"; selection: Selection; motion?: SelectionMotion }
  | { type: "selectionActivated"; selectionId: string }
  | { type: "activationSettled"; selectionId: string; failure?: string }
  /** `activates` is false for an agent's mark, which never becomes current. */
  | { type: "editNote"; selectionId: string; motion?: SelectionMotion; activates?: boolean }
  | { type: "closeNote" }
  /** Close the note, or ask first when that would discard text. See `discardsText`. */
  | { type: "leaveNote" }
  | { type: "writeNote"; selection: Selection; note: string }
  | { type: "noteSaveSucceeded"; selectionId: string; label: string }
  | { type: "noteSaveFailed"; selection: Selection; note: string; message: string }
  | { type: "mutationStarted"; selectionId: string }
  | { type: "mutationFinished"; selectionId: string }
  | { type: "reopened"; label: string }
  | { type: "setSheetOpen"; open: boolean }
  | { type: "toggleSheet" }
  | { type: "setSheetTab"; tab: SheetTab }
  | { type: "showMark"; selectionId: string }
  | { type: "markAcknowledged"; selectionId: string }
  /** Say `message` in the live region, and with a tone in the dock too. */
  | { type: "announce"; message: string; tone?: "error" | "info" }
  | { type: "dismissNotice" };

export const INITIAL_UI_STATE: UiState = {
  workflow: { mode: "idle" },
  drawings: [],
  drafts: new Map(),
  optimisticCurrentSelectionId: null,
  busySelectionIds: new Set(),
  sheetOpen: false,
  sheetTab: "now",
  shownMarkId: null,
  announcement: "",
  notice: null,
};

export function uiReducer(state: UiState, action: UiAction): UiState {
  switch (action.type) {
    case "toggleArm":
      return uiReducer(
        state,
        state.workflow.mode === "armed" || state.workflow.mode === "dragging"
          ? { type: "disarm" }
          : { type: "arm", touch: action.touch },
      );
    case "arm":
      return {
        ...state,
        workflow: { mode: "armed", activeTarget: null },
        sheetOpen: false,
        shownMarkId: null,
        notice: action.touch ? { kind: "info", text: TOUCH_HINT } : null,
        announcement: `Select mode active. ${action.touch ? TOUCH_HINT : "Click a point or drag a region."}`,
      };
    case "disarm":
      return {
        ...state,
        workflow: { mode: "idle" },
        announcement: "Select mode closed.",
        notice: null,
      };
    case "focusTarget":
      if (state.workflow.mode !== "armed") {
        return state;
      }
      if (
        state.workflow.activeTarget?.key === action.target?.key &&
        state.workflow.activeTarget?.element === action.target?.element
      ) {
        return state;
      }
      return {
        ...state,
        workflow: {
          ...state.workflow,
          activeTarget: action.target,
        },
      };
    case "startDrag":
      if (state.workflow.mode !== "armed") {
        return state;
      }
      return {
        ...state,
        workflow: {
          mode: "dragging",
          target: action.target,
          pointerId: action.pointerId,
          start: action.point,
          current: action.point,
        },
      };
    case "moveDrag":
      if (state.workflow.mode !== "dragging" || state.workflow.pointerId !== action.pointerId) {
        return state;
      }
      return {
        ...state,
        workflow: { ...state.workflow, current: action.point },
      };
    case "selectionDrawn":
      return {
        ...state,
        workflow: {
          mode: "editingNote",
          selectionId: action.selection.id,
          motion: action.motion ?? "animate",
        },
        drawings: [...state.drawings, action.selection],
        optimisticCurrentSelectionId: action.selection.id,
        announcement: `${action.selection.label} selected.`,
        notice: null,
      };
    case "selectionActivated":
      return {
        ...state,
        optimisticCurrentSelectionId: action.selectionId,
        shownMarkId: null,
      };
    case "activationSettled":
      return {
        ...(action.failure === undefined
          ? state
          : uiReducer(state, { type: "announce", message: action.failure, tone: "error" })),
        optimisticCurrentSelectionId: releaseOptimistic(state, action.selectionId),
      };
    case "editNote":
      return {
        ...state,
        workflow: {
          mode: "editingNote",
          selectionId: action.selectionId,
          motion: action.motion ?? "animate",
        },
        optimisticCurrentSelectionId:
          action.activates === false ? state.optimisticCurrentSelectionId : action.selectionId,
        shownMarkId: action.activates === false ? action.selectionId : null,
        sheetOpen: false,
        notice: null,
      };
    case "closeNote":
      return { ...state, workflow: { mode: "idle" } };
    case "leaveNote": {
      if (state.workflow.mode !== "editingNote") {
        return state;
      }
      if (discardsText(state) && !state.workflow.leaving) {
        return {
          ...state,
          workflow: { ...state.workflow, leaving: true },
          announcement: UNSENT_NOTE,
        };
      }
      const { selectionId } = state.workflow;
      const closed: UiState = { ...state, workflow: { mode: "idle" } };
      // A note on its way to the kernel arrives with the editor closed too.
      return state.busySelectionIds.has(selectionId) ? closed : dropDraft(closed, selectionId);
    }
    case "writeNote": {
      const { id } = action.selection;
      const draft = writtenDraft(state.drafts.get(id), action.selection, action.note);
      const workflow = state.workflow;
      return {
        ...state,
        workflow:
          workflow.mode === "editingNote" && workflow.leaving
            ? { ...workflow, leaving: false }
            : workflow,
        drafts:
          draft === null ? withoutKey(state.drafts, id) : new Map(state.drafts).set(id, draft),
      };
    }
    case "noteSaveSucceeded":
      return {
        ...dropDraft(state, action.selectionId),
        workflow:
          state.workflow.mode === "editingNote" && state.workflow.selectionId === action.selectionId
            ? { mode: "idle" }
            : state.workflow,
        busySelectionIds: without(state.busySelectionIds, action.selectionId),
        announcement: "",
        notice: { kind: "sent", selectionId: action.selectionId, label: action.label },
      };
    case "noteSaveFailed": {
      const { selection, note, message } = action;
      const began = state.drafts.get(selection.id)?.selection ?? selection;
      return {
        ...state,
        drafts: new Map(state.drafts).set(selection.id, {
          selection: began,
          note,
          refusal: message,
        }),
        busySelectionIds: without(state.busySelectionIds, selection.id),
        announcement: message,
      };
    }
    case "mutationStarted":
      return {
        ...state,
        notice: null,
        busySelectionIds: new Set(state.busySelectionIds).add(action.selectionId),
      };
    case "mutationFinished":
      return {
        ...state,
        busySelectionIds: without(state.busySelectionIds, action.selectionId),
      };
    case "reopened":
      return { ...state, announcement: `${action.label} reopened.` };
    case "setSheetOpen":
      return { ...state, sheetOpen: action.open, notice: action.open ? null : state.notice };
    case "toggleSheet":
      // The sheet opens on Now.
      return state.sheetOpen
        ? { ...state, sheetOpen: false }
        : { ...state, sheetOpen: true, sheetTab: "now", notice: null };
    case "setSheetTab":
      return { ...state, sheetTab: action.tab };
    case "showMark":
      return { ...state, shownMarkId: action.selectionId };
    // An acknowledged mark leaves the output, so it stops showing.
    case "markAcknowledged":
      return state.shownMarkId === action.selectionId ? { ...state, shownMarkId: null } : state;
    case "announce":
      return {
        ...state,
        announcement: action.message,
        notice: action.tone ? { kind: action.tone, text: action.message } : state.notice,
      };
    case "dismissNotice":
      return { ...state, notice: null };
  }
}

const TOUCH_HINT = "Tap a point, or hold and drag a region.";

/** What the editor says when leaving would discard text. */
export const UNSENT_NOTE = "This note is not sent. Escape or Discard drops it.";

/**
 * Whether leaving the open note discards text the person wrote. A note being
 * sent stays on its way, so leaving it discards nothing.
 */
export function discardsText(state: UiState): boolean {
  const { workflow, busySelectionIds, drafts } = state;
  return (
    workflow.mode === "editingNote" &&
    !busySelectionIds.has(workflow.selectionId) &&
    hasText(drafts.get(workflow.selectionId))
  );
}

/** The region a drag would select now. On code it snaps to whole lines. */
export function previewAnchor(
  workflow: WorkflowState,
  dom: NotebookDomAdapter,
): SelectionAnchor | null {
  if (workflow.mode !== "dragging") {
    return null;
  }
  if (workflow.target.target.kind === "code") {
    return (
      dom.codeGesture(workflow.target.element, workflow.start, workflow.current)?.anchor ?? null
    );
  }
  return gestureAnchor(workflow.target.element, workflow.start, workflow.current);
}

export function gestureAnchor(
  output: HTMLElement,
  start: ViewportPoint,
  end: ViewportPoint,
): SelectionAnchor {
  const deltaX = Math.abs(end.x - start.x);
  const deltaY = Math.abs(end.y - start.y);
  const first = viewportToContent(output, start.x, start.y);
  if (deltaX < 5 || deltaY < 5) {
    return { kind: "point", ...first };
  }
  const last = viewportToContent(output, end.x, end.y);
  const width = Math.abs(last.x - first.x);
  const height = Math.abs(last.y - first.y);
  if (width === 0 || height === 0) {
    return { kind: "point", ...first };
  }
  return {
    kind: "rect",
    x: Math.min(first.x, last.x),
    y: Math.min(first.y, last.y),
    width,
    height,
  };
}

/** Forget what the person wrote or drew under `selectionId`. */
function dropDraft(state: UiState, selectionId: string): UiState {
  return {
    ...state,
    drawings: state.drawings.filter(({ id }) => id !== selectionId),
    drafts: withoutKey(state.drafts, selectionId),
    optimisticCurrentSelectionId: releaseOptimistic(state, selectionId),
  };
}

/** Drop the optimistic current selection once `selectionId` settles, unless another took its place. */
function releaseOptimistic(state: UiState, selectionId: string): string | null {
  return state.optimisticCurrentSelectionId === selectionId
    ? null
    : state.optimisticCurrentSelectionId;
}

function withoutKey<Value>(
  values: ReadonlyMap<string, Value>,
  key: string,
): ReadonlyMap<string, Value> {
  if (!values.has(key)) {
    return values;
  }
  const next = new Map(values);
  next.delete(key);
  return next;
}

function without(values: ReadonlySet<string>, value: string): ReadonlySet<string> {
  const next = new Set(values);
  next.delete(value);
  return next;
}
