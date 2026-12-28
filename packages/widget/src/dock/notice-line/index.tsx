import { props as styleProps } from "@stylexjs/stylex";
import { CircleAlert, Clock3, Info, X } from "lucide-react";

import type { LensState } from "@/context/lens-context";

import { useLens } from "@/context/lens-context";
import { ASK_AGENT } from "@/dock/agents";
import { iconButtonStyles } from "@/styles/primitives";

import { noticeStyles } from "./styles";

type Line = {
  kind: "error" | "info" | "waiting" | "busy";
  text: string;
};

/**
 * What the dock says in one line: an error, how the request the person just
 * sent reaches an agent, or that the kernel has not answered yet. Null when
 * it has nothing to say.
 */
export function noticeLine({
  notice,
  waiting,
}: Pick<LensState, "notice" | "waiting">): Line | null {
  if (notice) {
    return notice.kind === "sent"
      ? { kind: "waiting", text: `${notice.label} saved. ${ASK_AGENT}` }
      : notice;
  }
  return waiting
    ? { kind: "busy", text: "Waiting for the kernel. Your change applies when it answers." }
    : null;
}

const ICONS = { error: CircleAlert, info: Info, waiting: Clock3, busy: Clock3 };

/** The dock's one-line notice. */
export function NoticeLine() {
  const { state, actions } = useLens();
  const line = noticeLine(state);
  const { dismissNotice } = actions;
  if (!line) {
    return null;
  }
  const Icon = ICONS[line.kind];
  return (
    <div {...styleProps(noticeStyles.line)} data-marimo-lens-notice={line.kind}>
      <Icon
        {...styleProps(noticeStyles.icon, line.kind === "error" && noticeStyles.iconError)}
        size={14}
        aria-hidden
      />
      <span {...styleProps(noticeStyles.text)}>{line.text}</span>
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
