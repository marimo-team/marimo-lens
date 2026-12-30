import { props as styleProps } from "@stylexjs/stylex";
import { CircleAlert, Clock3, Info, Send, X } from "lucide-react";
import { useEffect } from "react";

import type { LensState } from "@/context/lens-context";

import { useLens } from "@/context/lens-context";
import { canPair, sentStatus } from "@/dock/agents";
import { PairPrompt } from "@/dock/pair-prompt";
import { iconButtonStyles } from "@/styles/primitives";

import { noticeStyles } from "./styles";

// Long enough to read one short line once the agent has the request.
const SENT_MS = 6000;

type Line = {
  kind: "error" | "info" | "sent" | "waiting" | "busy";
  text: string;
};

/**
 * What the dock says in one line: an error, where the request the person just
 * sent is, or that the kernel has not answered yet. Null when it has nothing
 * to say.
 */
export function noticeLine({
  notice,
  agents,
  waiting,
}: Pick<LensState, "notice" | "agents" | "waiting">): Line | null {
  if (notice) {
    return notice.kind === "sent"
      ? sentStatus(notice.label, agents, agents.deliveries[notice.selectionId])
      : notice;
  }
  return waiting
    ? { kind: "busy", text: "Waiting for the kernel. Your change applies when it answers." }
    : null;
}

const ICONS = { error: CircleAlert, info: Info, sent: Send, waiting: Clock3, busy: Clock3 };

/** The dock's one-line notice, which offers to connect an agent while a sent request waits for one. */
export function NoticeLine() {
  const { state, actions } = useLens();
  const line = noticeLine(state);
  const { dismissNotice } = actions;
  const arrived = line?.kind === "sent";
  useEffect(() => {
    if (!arrived) {
      return undefined;
    }
    const timer = window.setTimeout(dismissNotice, SENT_MS);
    return () => window.clearTimeout(timer);
  }, [arrived, dismissNotice]);
  if (!line) {
    return null;
  }
  const Icon = ICONS[line.kind];
  const pair = line.kind === "waiting" && canPair(state.agents) ? state.agents.pair : null;
  return (
    <div {...styleProps(noticeStyles.line)} data-marimo-lens-notice={line.kind}>
      <Icon
        {...styleProps(noticeStyles.icon, line.kind === "error" && noticeStyles.iconError)}
        size={14}
        aria-hidden
      />
      <span {...styleProps(noticeStyles.body)}>
        <span {...styleProps(noticeStyles.text)}>{line.text}</span>
        {pair === null ? null : <PairPrompt prompt={pair} />}
      </span>
      {line.kind === "busy" ? null : (
        <button
          {...styleProps(...iconButtonStyles)}
          type="button"
          onClick={dismissNotice}
          aria-label="Close message"
        >
          <X size={14} aria-hidden />
        </button>
      )}
    </div>
  );
}
