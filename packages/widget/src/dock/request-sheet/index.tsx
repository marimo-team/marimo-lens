import type { KeyboardEvent, ReactNode, Ref } from "react";

import { props as styleProps } from "@stylexjs/stylex";
import { X } from "lucide-react";
import { useId } from "react";

import type { SheetTab } from "@/selection/state";

import { useLens } from "@/context/lens-context";
import { ASK_AGENT, agentName } from "@/dock/agents";
import { PairPrompt } from "@/dock/pair-prompt";
import { useNotebookDom } from "@/notebook/notebook-dom-context";
import { ui } from "@/styles/primitives";
import { AgentIcon } from "@/ui/components/agent-icon";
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
        {state.sheetTab === "now" ? <AgentsNotice rows={rows.now} /> : null}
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
 * Where committed requests go, under the tabs. Outside a live editor notebook
 * the analyst asks their agent instead. With no agent connected open requests
 * wait, and the analyst can copy the prompt that connects one. With several agents
 * the analyst picks the one Lens sends to, once for the session. With one,
 * Lens sends to it and the sheet says nothing.
 */
function AgentsNotice({ rows }: { rows: ReadonlyArray<SheetRow> }) {
  const { state, actions } = useLens();
  const { agents } = state;
  const selectId = useId();
  let body: ReactNode = null;
  if (agents.agents.length === 0) {
    const open = rows.filter(isOpenRequest);
    // An agent can read the brief through code mode without pairing its inbox.
    if (open.length === 1) {
      const [row] = open;
      const request = row.kind === "selection" ? row.selection : row.request;
      if (request.opening === state.workingOpening) {
        return null;
      }
    }
    body = (
      <>
        {!agents.messaging
          ? ASK_AGENT
          : open.length > 0
            ? "Waiting for an agent"
            : "No agent connected"}
        {agents.pair === null ? null : <PairPrompt prompt={agents.pair} />}
      </>
    );
  } else if (agents.agents.length > 1) {
    const chosen = agents.agents.find((agent) => agent.id === agents.chosen);
    body = (
      <>
        <label htmlFor={selectId}>Send to</label>
        <span {...styleProps(sheetStyles.agentPicker)}>
          <AgentIcon name={chosen?.name} {...styleProps(sheetStyles.agentIcon)} />
          <select
            {...styleProps(ui.interactive, sheetStyles.agentSelect)}
            id={selectId}
            value={chosen?.id ?? ""}
            onChange={(event) => actions.chooseAgent(event.currentTarget.value || null)}
            data-marimo-lens-agent-choice
          >
            <option value="" disabled>
              Pick an agent
            </option>
            {agents.agents.map((agent) => (
              <option key={agent.id} value={agent.id}>
                {agentName(agent, agents.agents)}
              </option>
            ))}
          </select>
        </span>
      </>
    );
  }
  if (body === null) {
    return null;
  }
  return (
    <div {...styleProps(sheetStyles.agents)} data-marimo-lens-agents-notice>
      {body}
    </div>
  );
}
