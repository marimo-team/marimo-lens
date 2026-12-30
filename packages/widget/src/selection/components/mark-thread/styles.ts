import { create } from "@stylexjs/stylex";

import { colors, markColors } from "../../../styles/tokens.stylex";

export const markThreadStyles = create({
  author: {
    display: "inline-flex",
    minWidth: 0,
    alignItems: "center",
    gap: 3,
    overflow: "hidden",
    color: markColors.ink,
    fontWeight: 600,
    textOverflow: "ellipsis",
    whiteSpace: "nowrap",
  },
  agentIcon: {
    flex: "0 0 auto",
  },
  comments: {
    display: "grid",
    margin: "8px 0 0",
    padding: 0,
    gap: 6,
    listStyle: "none",
  },
  comment: {
    paddingBlock: 2,
    paddingInline: "9px 0",
    borderLeftWidth: 2,
    borderLeftStyle: "solid",
    borderLeftColor: markColors.color,
  },
  commentHeader: {
    display: "flex",
    minWidth: 0,
    alignItems: "baseline",
    gap: 6,
    fontSize: 11,
    lineHeight: 1.3,
  },
  time: {
    flex: "0 0 auto",
    color: colors.mutedForeground,
  },
  text: {
    margin: "2px 0 0",
    color: colors.foreground,
    fontSize: 13,
    lineHeight: 1.45,
    overflowWrap: "anywhere",
    whiteSpace: "pre-wrap",
  },
});
