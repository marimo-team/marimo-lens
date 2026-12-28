import type { RefObject } from "react";

import { useLayoutEffect, useRef } from "react";

/** Focus the first actionable row so opening the sheet keeps pending reviews in view. */
export function useSheetFocus(dockRef: RefObject<HTMLElement | null>, open: boolean): void {
  const wasOpen = useRef(false);
  useLayoutEffect(() => {
    const opened = open && !wasOpen.current;
    wasOpen.current = open;
    if (!opened) {
      return;
    }
    const sheet = dockRef.current?.querySelector<HTMLElement>("[data-marimo-lens-requests]");
    const target =
      sheet?.querySelector<HTMLElement>("[data-marimo-lens-row-target]:not(:disabled)") ??
      sheet?.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]');
    target?.focus();
  }, [dockRef, open]);
}
