import type { CSSProperties, ReactNode, RefObject } from "react";

import { props as styleProps } from "@stylexjs/stylex";
import { useLayoutEffect, useRef, useState } from "react";

import { useLens } from "@/context/lens-context";
import { NoticeLine, noticeLine } from "@/dock/notice-line";
import { RequestSheet } from "@/dock/request-sheet";
import { useSheetFocus } from "@/dock/request-sheet/use-sheet-focus";
import { usePresence } from "@/hooks/use-presence";
import { useNotebookDom } from "@/notebook/notebook-dom-context";
import { targetElement } from "@/selection/target-table";

import { DockBar } from "./dock-bar";
import { DockTab } from "./dock-tab";
import { dockStyles } from "./styles";
import { useDockMotion } from "./use-dock-motion";
import { useDockPosition } from "./use-dock-position";
import { useSelectionShortcut } from "./use-selection-shortcut";

const dockVariables: CSSProperties & Record<`--${string}`, string> = {
  "--ml-safe-area-bottom": "env(safe-area-inset-bottom, 0px)",
};

const SELECT = "[data-ml-select]";
const TAB = "[data-ml-dock-tab]";
const EXPANDED_KEY = "marimo-lens:dock-expanded:v1";

/**
 * The document's Lens dock. Cell attention that cannot show beside its cell
 * comes as `notice`, and shares the panel beside the dock with Lens's own
 * line, an error or where a sent request is. The requests sheet enters
 * and exits through `usePresence`, so it stays on screen while it fades out.
 */
export function LensDock({ notice }: { notice?: ReactNode }) {
  const { state, actions } = useLens();
  const dockRef = useRef<HTMLElement>(null);
  const [expanded, setExpanded] = useExpanded();
  useDockPosition(dockRef, expanded);
  useDockMotion(dockRef);
  // A sheet opened from the keyboard shows at once, without its entrance.
  const [sheetAnimated, setSheetAnimated] = useState(false);
  const focus = useDockFocus(dockRef);
  const { armed, interactionLocked } = state;
  const enterSelectionMode = () => {
    setExpanded(true);
    if (!armed && !interactionLocked) {
      actions.toggleArmed();
    }
    focus(SELECT);
  };
  const sheetOpen = expanded && state.sheetOpen;
  const { ref: sheetRef, mounted: sheetMounted } = usePresence<HTMLElement>(sheetOpen);
  useSheetFocus(dockRef, sheetOpen);
  const dom = useNotebookDom();
  const current =
    sheetOpen && state.sheetTab === "now" && state.currentSelectionId
      ? targetElement(state.targets, state.currentSelectionId)
      : null;
  // Keep the selected output visible as the sheet opens and details expand.
  useLayoutEffect(() => {
    const sheet = sheetRef.current;
    if (!sheet || !current) {
      return;
    }
    const observer = new dom.window.ResizeObserver(() => {
      if (dom.window.innerWidth <= 640) {
        dom.revealBesideSheet(current, sheet.getBoundingClientRect());
      }
    });
    observer.observe(sheet);
    return () => observer.disconnect();
  }, [current, dom, sheetRef]);
  useSelectionShortcut(interactionLocked, enterSelectionMode);
  const attention = notice !== null && notice !== undefined;
  const line = noticeLine(state) !== null;
  const notices =
    attention || line ? (
      <>
        {attention ? notice : null}
        {line ? <NoticeLine /> : null}
      </>
    ) : null;

  return (
    <aside
      ref={dockRef}
      {...styleProps(dockStyles.dock)}
      style={dockVariables}
      data-expanded={expanded ? "true" : "false"}
      data-marimo-lens-dock
      data-marimo-lens-ui
      aria-label="marimo-lens"
    >
      <span id="ml-dock-move-help" hidden>
        Drag or use arrow keys to move. Shift moves faster. Home resets position.
      </span>
      {sheetMounted || notices ? (
        <div
          {...styleProps(dockStyles.panel, !sheetMounted && dockStyles.panelNotice)}
          data-marimo-lens-dock-panel
          data-content={sheetMounted ? "requests" : "notice"}
        >
          {sheetMounted ? (
            <RequestSheet
              ref={sheetRef}
              open={sheetOpen}
              notice={notices}
              animated={sheetAnimated}
            />
          ) : (
            notices
          )}
        </div>
      ) : null}
      {expanded ? (
        <DockBar
          onToggleSheet={(byPointer) => {
            setSheetAnimated(byPointer);
            actions.toggleSheet();
          }}
          onCollapse={() => {
            if (!actions.leaveNote()) {
              return;
            }
            if (state.sheetOpen) {
              actions.toggleSheet();
            }
            if (armed) {
              actions.toggleArmed();
            }
            setExpanded(false);
            focus(TAB);
          }}
        />
      ) : (
        <DockTab
          onExpand={() => {
            setExpanded(true);
            focus(SELECT);
          }}
        />
      )}
    </aside>
  );
}

/**
 * Whether the dock shows its bar or its tab. It starts as the tab, and the
 * browser remembers the analyst's last choice, as it does the dock's position.
 */
function useExpanded(): [boolean, (expanded: boolean) => void] {
  const { window: win } = useNotebookDom();
  const [expanded, setExpanded] = useState(() => {
    try {
      return win.localStorage.getItem(EXPANDED_KEY) === "true";
    } catch {
      return false;
    }
  });
  const update = (next: boolean) => {
    setExpanded(next);
    try {
      win.localStorage.setItem(EXPANDED_KEY, String(next));
    } catch {
      // Storage may be disabled in an embedded notebook; the dock still opens.
    }
  };
  return [expanded, update];
}

/**
 * Focus a dock control by selector. A control that the same state change
 * mounts, such as the collapsed tab, takes focus once that change commits.
 */
function useDockFocus(dockRef: RefObject<HTMLElement | null>) {
  const pending = useRef<string | null>(null);
  useLayoutEffect(() => {
    const selector = pending.current;
    if (selector === null) {
      return;
    }
    pending.current = null;
    dockRef.current?.querySelector<HTMLElement>(selector)?.focus();
  });
  return (selector: string) => {
    const control = dockRef.current?.querySelector<HTMLElement>(selector);
    if (control) {
      control.focus();
    } else {
      pending.current = selector;
    }
  };
}
