import type {
  Agents,
  AnsweredRequest,
  CellNames,
  LensRequest,
  RecordKeeping,
  RelatedRequests,
  Selection,
  Standing,
} from "@marimo-lens/protocol";

import { createContext, use } from "react";

import type { RevealMotion } from "@/selection/reveal";
import type { Notice, SheetTab } from "@/selection/state";
import type { TargetTable } from "@/selection/target-table";

export type LensState = {
  selections: ReadonlyArray<Selection>;
  currentSelectionId: string | null;
  /** The agent's mark the analyst last opened, which shows as current. */
  shownMarkId: string | null;
  /** Where each open selection's target shows in this view. */
  targets: TargetTable;
  busySelectionIds: ReadonlySet<string>;
  /** The opening whose brief the agent last read. */
  workingOpening: string | null;
  /** Every request without a mark on the page, oldest asked first. */
  requests: ReadonlyArray<LensRequest>;
  armed: boolean;
  interactionLocked: boolean;
  /** Whether the requests sheet is open. It opens only while it has something to list. */
  sheetOpen: boolean;
  /** The sheet's tab: Now, or Earlier, the requests whose reply the person read. */
  sheetTab: SheetTab;
  /** Every cell of the notebook by ID, with the name row tooltips show, or null. */
  cellNames: CellNames;
  /** The agents connected to the notebook and where each committed request stands. */
  agents: Agents;
  /** Where the record is. */
  record: RecordKeeping;
  /** The error or the sent request the dock's line is about. */
  notice: Notice | null;
  /** Whether a change the analyst made has gone unanswered for a while. */
  waiting: boolean;
};

export type LensActions = {
  toggleArmed: () => void;
  /** Close the open note. Returns false when it asks first, since closing would discard text. */
  leaveNote: () => boolean;
  dismissNotice: () => void;
  toggleSheet: () => void;
  setSheetTab: (tab: SheetTab) => void;
  /** Close the sheet and scroll to the receipt the page shows, or say it is not on the page. */
  showReceipt: (request: AnsweredRequest) => void;
  activateSelection: (selection: Selection, motion: RevealMotion) => void;
  deleteSelection: (selection: Selection) => void;
  acknowledgeMark: (selection: Selection) => void;
  /** Mark a reply read. */
  readRequest: (request: AnsweredRequest) => void;
  /** Answer a request's question, or leave it without a standing for now with null. */
  answer: (request: AnsweredRequest, standing: Standing | null) => void;
  /** Reopen a request that holds its selection. */
  reopen: (request: LensRequest) => void;
  /** Write nothing more to disk until the kernel restarts. */
  stopRecord: () => void;
  /** Send committed requests to the agent `agentId` from now on, or let Lens pick with null. */
  chooseAgent: (agentId: string | null) => void;
  /** Read the annotated PNG the record keeps for a resolved request. */
  loadImage: (sha256: string) => Promise<Uint8Array<ArrayBuffer>>;
  /** Read the earlier requests related to an open selection request from the kernel. */
  loadRelated: (selectionId: string) => Promise<RelatedRequests>;
};

export type LensContextValue = {
  state: LensState;
  actions: LensActions;
};

/**
 * The Lens's state and actions. The app provides it, and the dock, the
 * requests sheet, and receipts read it, so they render the same requests however the provider
 * produces them.
 */
export const LensContext = createContext<LensContextValue | null>(null);

export function useLens(): LensContextValue {
  const value = use(LensContext);
  if (!value) {
    throw new Error("Lens components need a LensContext provider");
  }
  return value;
}
