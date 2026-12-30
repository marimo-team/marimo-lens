import type { KeyboardEvent, ReactNode, Ref } from "react";

import { props as styleProps } from "@stylexjs/stylex";
import { X } from "lucide-react";

import type { SheetTab } from "@/selection/state";

import { useLens } from "@/context/lens-context";
import { ASK_AGENT } from "@/dock/agents";
import { useNotebookDom } from "@/notebook/notebook-dom-context";
import { ui } from "@/styles/primitives";
import { focusListTrigger } from "@/ui/focus";

import type { SheetRow } from "./sheet-rows";

import { RecordFooter } from "./record-footer";
import { EarlierList, NowList } from "./request-list";
import { isOpenRequest, sheetRows } from "./sheet-rows";
import { sheetStyles } from "./styles";

const TABS: ReadonlyArray<SheetTab> = ["now", "earlier"];
const NAMES: Record<SheetTab, string> = { now: "Now", earlier: "Earlier" };

export function RequestSheet({
  ref,
  open,
  notice,
  animated,
}: {
  ref: Ref<HTMLElement>;
  open: boolean;
  notice: ReactNode;
  /** A sheet opened from the keyboard shows at once. */
  animated: boolean;
}) {
  const { state, actions } = useLens();
  const dom = useNotebookDom();
  const rows = sheetRows(state);
  const available: Record<SheetTab, boolean> = { now: true, earlier: rows.earlier.length > 0 };
  return (
    <section
      ref={ref}
      id="marimo-lens-requests"
      {...styleProps(sheetStyles.sheet, !animated && sheetStyles.instant)}
      inert={!open}
      data-marimo-lens-requests
      data-marimo-lens-ui
      aria-label="Requests"
    >
      <div {...styleProps(sheetStyles.header)}>
        <div {...styleProps(sheetStyles.tabs)} role="tablist" aria-label="Requests by time">
          {TABS.map((tab) => (
            <Tab
              key={tab}
              tab={tab}
              count={tab === "now" ? rows.now.length : 0}
              available={available}
            />
          ))}
        </div>
        <button
          type="button"
          {...styleProps(ui.interactive, sheetStyles.close)}
          aria-label="Close panel"
          onClick={() => {
            actions.toggleSheet();
            focusListTrigger(dom);
          }}
        >
          <X size={16} aria-hidden />
        </button>
      </div>
      <div
        id={`marimo-lens-${state.sheetTab}-panel`}
        {...styleProps(sheetStyles.panel)}
        role="tabpanel"
        aria-labelledby={`marimo-lens-${state.sheetTab}-tab`}
      >
        {state.sheetTab === "now" ? <AskNotice rows={rows.now} /> : null}
        {notice ? (
          <div {...styleProps(sheetStyles.notice)} data-marimo-lens-sheet-notice>
            {notice}
          </div>
        ) : null}
        {state.sheetTab === "now" ? <NowList /> : <EarlierList />}
        <RecordFooter />
      </div>
    </section>
  );
}

function Tab({
  tab,
  count,
  available,
}: {
  tab: SheetTab;
  count: number;
  available: Record<SheetTab, boolean>;
}) {
  const { state, actions } = useLens();
  const selected = state.sheetTab === tab;
  // Arrow keys move between the two tabs, as a tablist does.
  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") {
      return;
    }
    event.preventDefault();
    const next = tab === "now" ? "earlier" : "now";
    if (!available[next]) {
      return;
    }
    actions.setSheetTab(next);
    event.currentTarget
      .closest('[role="tablist"]')
      ?.querySelector<HTMLButtonElement>(`#marimo-lens-${next}-tab`)
      ?.focus();
  };
  return (
    <button
      id={`marimo-lens-${tab}-tab`}
      {...styleProps(ui.interactive, sheetStyles.tab, selected && sheetStyles.tabSelected)}
      type="button"
      role="tab"
      aria-selected={selected}
      aria-controls={`marimo-lens-${tab}-panel`}
      tabIndex={selected ? 0 : -1}
      disabled={!available[tab]}
      onClick={() => actions.setSheetTab(tab)}
      onKeyDown={onKeyDown}
      data-marimo-lens-tab={tab}
    >
      {NAMES[tab]}
      {count > 0 ? (
        <>
          {" "}
          <span {...styleProps(sheetStyles.tabCount)} data-marimo-lens-tab-count>
            {count}
          </span>
        </>
      ) : null}
    </button>
  );
}

/**
 * What to tell an agent, under the tabs. It hides while an agent works on the
 * only open request.
 */
function AskNotice({ rows }: { rows: ReadonlyArray<SheetRow> }) {
  const { state } = useLens();
  const open = rows.filter(isOpenRequest);
  if (open.length === 1) {
    const [row] = open;
    const request = row.kind === "selection" ? row.selection : row.request;
    if (request.opening === state.workingOpening) {
      return null;
    }
  }
  return (
    <div {...styleProps(sheetStyles.ask)} data-marimo-lens-ask-agent>
      {ASK_AGENT}
    </div>
  );
}
