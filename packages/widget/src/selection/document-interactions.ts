import type { SelectionAnchor, SelectionTarget } from "@marimo-lens/protocol";
import type { Dispatch, RefObject } from "react";

import { MAX_CODE_TEXT } from "@marimo-lens/protocol";
import { useCallback, useEffect, useRef } from "react";

import type { NotebookDomAdapter } from "@/notebook/notebook-dom";
import type { TargetSurface } from "@/notebook/target-surface";
import type { ViewportPoint } from "@/notebook/types";
import type { SelectionMotion, UiAction, UiState, WorkflowState } from "@/selection/state";

import { parentViewportPoint } from "@/notebook/interaction-documents";
import { keyTarget } from "@/notebook/key-focus";
import { isElement } from "@/notebook/open-tree";
import { deepestElementFromEvent } from "@/notebook/output-roots";
import { selectionCursor } from "@/notebook/selection-cursor";
import { anchorCenter, viewportToContent } from "@/selection/anchor";
import { gestureAnchor } from "@/selection/state";
import { focusDock, focusListTrigger } from "@/ui/focus";

export type BeginSelection = (
  target: SelectionTarget,
  element: HTMLElement,
  anchor: SelectionAnchor,
  detailElement: Element,
  motion?: SelectionMotion,
) => void;

export function useDocumentInteractions(options: {
  workflow: WorkflowState;
  uiRef: RefObject<UiState>;
  dispatch: Dispatch<UiAction>;
  dom: NotebookDomAdapter;
  beginSelection: BeginSelection;
  /** Close the open note, or ask first when that discards text. */
  leaveNote: () => boolean;
  cancelAdjustment: () => boolean;
}): void {
  const { workflow, uiRef, dispatch, dom, beginSelection, leaveNote, cancelAdjustment } = options;
  // Escape cancels a drag before its release, which must not select.
  const canceledPointerIds = useRef(new Set<number>());
  const interactionActive = workflow.mode === "armed" || workflow.mode === "dragging";
  const hold = useRef<TouchHold | null>(null);
  const clickGuardCleanup = useRef<(() => void) | null>(null);
  const clearClickGuard = useCallback(() => {
    clickGuardCleanup.current?.();
    clickGuardCleanup.current = null;
  }, []);
  const guardNextClick = useCallback(
    (document: Document) => {
      clearClickGuard();
      const window = document.defaultView;
      let fallback: number | null = null;
      const onClick = (event: Event) => {
        clearClickGuard();
        event.preventDefault();
        event.stopPropagation();
      };
      const clickTarget = window ?? document;
      clickTarget.addEventListener("click", onClick, true);
      window?.addEventListener("blur", clearClickGuard, { once: true });
      clickGuardCleanup.current = () => {
        clickTarget.removeEventListener("click", onClick, true);
        window?.removeEventListener("blur", clearClickGuard);
        if (fallback !== null) {
          window?.clearTimeout(fallback);
        }
      };
      // A completed pointer sequence normally dispatches click before the next
      // task. Expire the guard if the browser synthesizes no click.
      fallback = window?.setTimeout(clearClickGuard, 0) ?? null;
    },
    [clearClickGuard],
  );

  const onPointerCancel = useCallback(
    (event: PointerEvent) => {
      canceledPointerIds.current.delete(event.pointerId);
      releaseHold(hold);
      const workflow = uiRef.current.workflow;
      if (workflow.mode !== "dragging" || workflow.pointerId !== event.pointerId) {
        return;
      }
      dispatch({ type: "arm" });
    },
    [dispatch, uiRef],
  );

  useEffect(() => () => clearClickGuard(), [clearClickGuard]);
  useEffect(() => () => releaseHold(hold), []);

  useEffect(() => {
    markArmed(dom.document, interactionActive);
    // Selecting never edits code: a code editor with focus gives it up, and
    // presses on code select instead of placing a caret.
    if (interactionActive) {
      dom.releaseEditorFocus();
    }

    // The browser scrolls with a moving finger unless its first move is
    // canceled, which a press that already draws does.
    const onTouchMove = (event: TouchEvent) => {
      if (uiRef.current.workflow.mode === "dragging" && event.cancelable) {
        event.preventDefault();
      }
    };
    // A long press opens the browser's menu, which would end the drawing.
    const onContextMenu = (event: MouseEvent) => {
      if (hold.current || uiRef.current.workflow.mode === "dragging") {
        event.preventDefault();
      }
    };

    const surfaceOptions = {
      includeTargetFrames: interactionActive,
      lockSelectionGestures: interactionActive,
    };
    const detachSurfaces = dom.observeInteractionSurfaces(surfaceOptions, (surface) => {
      const targetForEvent = (event: Event) =>
        surface.frame ? dom.targetFromElement(surface.frame) : dom.targetFromEvent(event);

      const setCursor = selectionCursor(surface.document);
      let cursorElement: Element | null = null;
      const clearCursor = () => {
        cursorElement = null;
        setCursor(null);
      };
      const onPointerOut = (event: PointerEvent) => {
        if (!event.relatedTarget) {
          clearCursor();
        }
      };
      const stopCursorLayout = interactionActive
        ? dom.subscribeLayout(() => {
            if (!cursorElement) {
              return;
            }
            const target = dom.targetFromElement(surface.frame ?? cursorElement);
            setCursor(target ? cursorElement : null);
          })
        : () => {};
      const onPointerDown = (event: PointerEvent) => {
        // A new press starts a new gesture. Clear a canceled drag's pointer ID
        // so it cannot swallow this press's release.
        canceledPointerIds.current.delete(event.pointerId);
        // A press outside Lens closes the requests sheet. Presses on the
        // dock, the sheet, markers, and receipts keep it open.
        if (uiRef.current.sheetOpen && !insideLens(event)) {
          dispatch({ type: "setSheetOpen", open: false });
        }
        const workflow = uiRef.current.workflow;
        if (workflow.mode !== "armed" || event.button !== 0) {
          return;
        }
        const target = targetForEvent(event);
        if (!target) {
          return;
        }
        const point = parentViewportPoint(event, surface.frame);
        const start = () =>
          dispatch({ type: "startDrag", target, pointerId: event.pointerId, point });
        event.stopPropagation();
        if (event.pointerType === "touch") {
          // The press can still become a scroll, so it draws only once it has
          // held still. A second finger pinches.
          const pinching = hold.current !== null;
          releaseHold(hold);
          if (!pinching) {
            const { pointerId } = event;
            const timer = dom.window.setTimeout(() => {
              hold.current = null;
              start();
            }, HOLD_MS);
            const cancel = () => dom.window.clearTimeout(timer);
            hold.current = { pointerId, target, point, cancel };
          }
          return;
        }
        event.preventDefault();
        // The target captures the pointer, except from inside its frame.
        cursorElement = surface.frame ? cursorElement : target.element;
        setCursor(cursorElement);
        try {
          target.element.setPointerCapture(event.pointerId);
        } catch {
          // Cross-document pointers remain tracked by listeners on both documents.
        }
        start();
      };

      const onPointerMove = (event: PointerEvent) => {
        const workflow = uiRef.current.workflow;
        if (event.pointerType === "touch" && workflow.mode === "armed") {
          const held = hold.current;
          const point = parentViewportPoint(event, surface.frame);
          if (held && Math.hypot(point.x - held.point.x, point.y - held.point.y) > TAP_SLOP) {
            releaseHold(hold);
          }
        } else if (workflow.mode === "armed") {
          const target = targetForEvent(event);
          const window = surface.document.defaultView;
          cursorElement = window ? (event.composedPath().find(isElement) ?? null) : null;
          setCursor(target ? cursorElement : null);
          dispatch({ type: "focusTarget", target });
        } else if (workflow.mode === "dragging" && workflow.pointerId === event.pointerId) {
          event.preventDefault();
          dispatch({
            type: "moveDrag",
            pointerId: event.pointerId,
            point: parentViewportPoint(event, surface.frame),
          });
        }
      };

      const onPointerUp = (event: PointerEvent) => {
        if (canceledPointerIds.current.delete(event.pointerId)) {
          event.preventDefault();
          event.stopPropagation();
          // The canceled press would still click what lies under the pointer.
          guardNextClick(surface.document);
          return;
        }
        const tap = hold.current?.pointerId === event.pointerId ? hold.current : null;
        releaseHold(hold);
        const { workflow } = uiRef.current;
        const drawn = workflow.mode === "dragging" && workflow.pointerId === event.pointerId;
        const gesture = drawn ? workflow : tap && { target: tap.target, start: tap.point };
        if (!gesture) {
          return;
        }
        event.preventDefault();
        event.stopPropagation();
        if (event.pointerType === "touch") {
          swallowTouchEnd(surface.document);
        }
        // A tap stays the point it pressed, however the finger rolled.
        const end = tap ? tap.point : parentViewportPoint(event, surface.frame);
        if (gesture.target.target.kind === "code") {
          guardNextClick(surface.document);
          selectCode(dom, dispatch, beginSelection, gesture.target, gesture.start, end);
          if (gesture.target.element.hasPointerCapture(event.pointerId)) {
            gesture.target.element.releasePointerCapture(event.pointerId);
          }
          return;
        }
        const anchor = gestureAnchor(gesture.target.element, gesture.start, end);
        const detailPoint = anchorCenter(gesture.target.element, anchor);
        const frame = surface.frame ?? dom.iframeAtPoint(detailPoint, gesture.target);
        const candidate = frame ?? dom.deepestElementAtPoint(detailPoint.x, detailPoint.y);
        const detail =
          candidate && dom.targetFromElement(candidate)?.key === gesture.target.key
            ? candidate
            : surface.frame
              ? surface.frame
              : deepestElementFromEvent(event, gesture.target.element);
        // This hook-owned listener survives the state update in beginSelection(),
        // which deactivates and tears down the active-interaction effect before
        // the browser dispatches the trailing click.
        guardNextClick(surface.document);
        beginSelection(gesture.target.target, gesture.target.element, anchor, detail);
        if (gesture.target.element.hasPointerCapture(event.pointerId)) {
          gesture.target.element.releasePointerCapture(event.pointerId);
        }
      };

      // Escape ends the innermost Lens interaction and returns focus to where
      // it began. A canceled adjustment keeps focus on its marker or handle.
      const escape = (workflow: WorkflowState): boolean => {
        if (cancelAdjustment()) {
          return true;
        }
        if (workflow.mode === "editingNote") {
          leaveNote();
        } else if (uiRef.current.sheetOpen) {
          dispatch({ type: "setSheetOpen", open: false });
          focusListTrigger(dom);
        } else if (workflow.mode === "armed" || workflow.mode === "dragging") {
          releaseHold(hold);
          if (workflow.mode === "dragging") {
            const { pointerId, target } = workflow;
            canceledPointerIds.current.add(pointerId);
            if (target.element.hasPointerCapture(pointerId)) {
              target.element.releasePointerCapture(pointerId);
            }
          }
          dispatch({ type: "disarm" });
          focusDock(dom);
        } else {
          return false;
        }
        return true;
      };

      const onKeyDown = (event: KeyboardEvent) => {
        const workflow = uiRef.current.workflow;
        const focused = keyTarget(event);
        // A dialog, a field, or any other control the notebook has focused
        // keeps its keys.
        if (!lensHasKeys(focused, surface.document, dom)) {
          return;
        }
        // An open image panel closes itself on Escape and leaves the sheet open.
        if (
          event.key === "Escape" &&
          event
            .composedPath()
            .some((item) => isElement(item) && item.hasAttribute("data-marimo-lens-image-panel"))
        ) {
          return;
        }
        if (event.key === "Escape" && escape(workflow)) {
          event.preventDefault();
          event.stopImmediatePropagation();
          return;
        }
        if (event.defaultPrevented || workflow.mode !== "armed") {
          return;
        }
        if (event.key === "Tab") {
          dispatch({ type: "disarm" });
          return;
        }
        if (focused?.closest("[data-marimo-lens-ui]") && !focused.closest("[data-ml-select]")) {
          return;
        }
        navigateTargets(dom, event, workflow, beginSelection, dispatch);
      };

      surface.document.addEventListener("pointerout", onPointerOut, true);
      surface.document.defaultView?.addEventListener("blur", clearCursor);
      surface.document.addEventListener("pointerdown", onPointerDown, true);
      surface.document.addEventListener("pointermove", onPointerMove, true);
      surface.document.addEventListener("pointerup", onPointerUp, true);
      surface.document.addEventListener("pointercancel", onPointerCancel, true);
      surface.document.addEventListener("keydown", onKeyDown, true);
      if (interactionActive) {
        surface.document.addEventListener("touchmove", onTouchMove, UNPASSIVE);
        surface.document.addEventListener("contextmenu", onContextMenu, true);
      }
      return () => {
        clearCursor();

        stopCursorLayout();
        surface.document.removeEventListener("pointerout", onPointerOut, true);
        surface.document.defaultView?.removeEventListener("blur", clearCursor);
        surface.document.removeEventListener("pointerdown", onPointerDown, true);
        surface.document.removeEventListener("pointermove", onPointerMove, true);
        surface.document.removeEventListener("pointerup", onPointerUp, true);
        surface.document.removeEventListener("pointercancel", onPointerCancel, true);
        surface.document.removeEventListener("keydown", onKeyDown, true);
        surface.document.removeEventListener("touchmove", onTouchMove, true);
        surface.document.removeEventListener("contextmenu", onContextMenu, true);
      };
    });

    return () => {
      detachSurfaces();
      if (interactionActive) {
        markArmed(dom.document, false);
      }
    };
  }, [
    beginSelection,
    cancelAdjustment,
    dispatch,
    dom,
    guardNextClick,
    interactionActive,
    leaveNote,
    onPointerCancel,
    uiRef,
  ]);
}

/** A finger on a target that has neither moved nor held long enough to draw. */
type TouchHold = {
  pointerId: number;
  target: TargetSurface;
  point: ViewportPoint;
  cancel: () => void;
};

// Shorter than the browser's own long press, so its menu never comes first.
const HOLD_MS = 350;
const TAP_SLOP = 10;

const UNPASSIVE = { capture: true, passive: false };

/**
 * Keep the browser from clicking what a finger that drew a selection was on.
 * The `touchend` that would click follows its `pointerup` after selection
 * mode has ended, so this listener outlives the mode's own.
 */
function swallowTouchEnd(ownerDocument: Document): void {
  ownerDocument.addEventListener("touchend", (event) => event.preventDefault(), {
    ...UNPASSIVE,
    once: true,
  });
}

function releaseHold(hold: RefObject<TouchHold | null>): void {
  hold.current?.cancel();
  hold.current = null;
}

const TOO_MUCH_CODE = `Select at most ${MAX_CODE_TEXT.toLocaleString("en-US")} characters of code, or press to select the whole cell.`;

function navigateTargets(
  dom: NotebookDomAdapter,
  event: KeyboardEvent,
  workflow: Extract<WorkflowState, { mode: "armed" }>,
  beginSelection: BeginSelection,
  dispatch: Dispatch<UiAction>,
): void {
  const targets = dom.listTargets();
  if (targets.length === 0) {
    return;
  }
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    const current = targets.findIndex(
      (target) => target.element === workflow.activeTarget?.element,
    );
    const backwards = event.key === "ArrowUp";
    const next =
      current < 0
        ? backwards
          ? targets.length - 1
          : 0
        : (current + (backwards ? -1 : 1) + targets.length) % targets.length;
    const target = targets[next];
    if (!target) {
      return;
    }
    target.element.scrollIntoView({ block: "nearest" });
    dispatch({ type: "focusTarget", target });
    dispatch({
      type: "announce",
      message: targetAnnouncement(dom, target, next, targets.length),
    });
  } else if (event.key === "Enter") {
    event.preventDefault();
    const target =
      targets.find((candidate) => candidate.element === workflow.activeTarget?.element) ??
      targets[0];
    if (!target) {
      return;
    }
    if (target.target.kind === "code" && target.region) {
      beginSelection(target.target, target.element, target.region, target.element, "instant");
      return;
    }
    const rect = target.element.getBoundingClientRect();
    const point = { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
    const detail =
      dom.iframeAtPoint(point, target) ??
      dom.deepestElementAtPoint(point.x, point.y) ??
      target.element;
    beginSelection(
      target.target,
      target.element,
      {
        kind: "point",
        ...viewportToContent(target.element, point.x, point.y),
      },
      detail,
      "instant",
    );
  }
}

function targetAnnouncement(
  dom: NotebookDomAdapter,
  target: TargetSurface,
  index: number,
  count: number,
): string {
  const info = dom.describeTarget(target);
  return `Target ${index + 1} of ${count}, ${info.label}${info.detail ? `, ${info.detail}` : ""}.`;
}

/** Whether focus is where Lens takes keys: the page itself, Lens's own controls, or a target. */
function lensHasKeys(
  focused: Element | null,
  surfaceDocument: Document,
  dom: NotebookDomAdapter,
): boolean {
  return (
    focused === null ||
    focused === surfaceDocument.body ||
    focused === surfaceDocument.documentElement ||
    focused.closest("[data-marimo-lens-ui]") !== null ||
    dom.targetFromElement(focused)?.element === focused
  );
}

function insideLens(event: Event): boolean {
  return event
    .composedPath()
    .some((item) => isElement(item) && item.hasAttribute("data-marimo-lens-ui"));
}

// The armed attribute lets the surface styles turn off pointer events on
// notebook iframes while a selection gesture is in progress.
function markArmed(document: Document, armed: boolean): void {
  if (armed) {
    document.documentElement.dataset.marimoLensArmed = "true";
  } else {
    delete document.documentElement.dataset.marimoLensArmed;
  }
}

// A press on code selects the cell's code, and a drag the lines it crossed.
function selectCode(
  dom: NotebookDomAdapter,
  dispatch: Dispatch<UiAction>,
  beginSelection: BeginSelection,
  target: TargetSurface,
  start: { x: number; y: number },
  end: { x: number; y: number },
) {
  const gesture = target.target.kind === "code" && dom.codeGesture(target.element, start, end);
  if (!gesture || target.target.kind !== "code") {
    dispatch({ type: "arm" });
    dispatch({ type: "announce", message: TOO_MUCH_CODE, tone: "error" });
    return;
  }
  const code = gesture.lines ? { ...target.target, lines: gesture.lines } : target.target;
  beginSelection(code, target.element, gesture.anchor, target.element);
}
