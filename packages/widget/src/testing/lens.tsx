import type { ReactNode } from "react";

import { NO_AGENTS } from "@marimo-lens/protocol";

import type { LensActions, LensState } from "@/context/lens-context";

import { LensContext } from "@/context/lens-context";

/** A Lens state with no requests. */
export function lensState(overrides: Partial<LensState> = {}): LensState {
  return {
    selections: [],
    currentSelectionId: null,
    shownMarkId: null,
    busySelectionIds: new Set(),
    workingOpening: null,
    requests: [],
    armed: false,
    interactionLocked: false,
    sheetOpen: false,
    record: { keeps: "notebook", path: "__marimo__/lens/sales.py.jsonl" },
    notice: null,
    waiting: false,
    sheetTab: "now",
    cellNames: {},
    agents: NO_AGENTS,
    ...overrides,
    targets: overrides.targets ?? {
      selections: overrides.selections ?? [],
      elements: (overrides.selections ?? []).map(() => null),
      regions: (overrides.selections ?? []).map(() => null),
    },
  };
}

export function lensActions(overrides: Partial<LensActions> = {}): LensActions {
  return {
    toggleArmed: ignore,
    leaveNote: () => true,
    dismissNotice: ignore,
    toggleSheet: ignore,
    setSheetTab: ignore,
    showReceipt: ignore,
    activateSelection: ignore,
    deleteSelection: ignore,
    acknowledgeMark: ignore,
    readRequest: ignore,
    answer: ignore,
    stopRecord: ignore,
    reopen: ignore,
    chooseAgent: ignore,
    loadImage: () => new Promise(() => {}),
    loadRelated: () => new Promise(() => {}),
    ...overrides,
  };
}

export function LensTestProvider({
  state,
  actions = lensActions(),
  children,
}: {
  state: LensState;
  actions?: LensActions;
  children: ReactNode;
}) {
  return <LensContext value={{ state, actions }}>{children}</LensContext>;
}

function ignore() {}
