import { create } from "@stylexjs/stylex";

import { colors, media, motion, radii } from "../../../styles/tokens.stylex";

export const listStyles = create({
  // Rows sit 4 px in from the sheet's edge, as marimo's menu items do, so
  // their hover background has rounded ends and their chips align at 12 px.
  list: {
    display: "flex",
    margin: 0,
    padding: 4,
    flexDirection: "column",
    listStyle: "none",
  },
  // Mark read collapses a row, so the rows below close the gap.
  item: {
    display: "grid",
    gridTemplateRows: "1fr",
    flexShrink: 0,
    opacity: 1,
    transitionProperty: "grid-template-rows, opacity",
    transitionDuration: { default: "140ms", [media.reducedMotion]: "0ms" },
    transitionTimingFunction: motion.easeOut,
  },
  leaving: {
    gridTemplateRows: "0fr",
    opacity: 0,
    pointerEvents: "none",
  },
  fold: {
    minHeight: 0,
    overflow: "hidden",
  },
  empty: {
    margin: 0,
    padding: "10px 12px",
    color: colors.mutedForeground,
    fontSize: 13,
    lineHeight: "20px",
  },
  more: {
    display: "flex",
    width: "100%",
    minHeight: { default: 32, [media.coarsePointer]: 44 },
    padding: "0 8px 0 48px",
    alignItems: "center",
    color: colors.mutedForeground,
    backgroundColor: {
      default: "transparent",
      [media.hover]: { ":hover": colors.rowHover },
    },
    borderRadius: radii.label,
    fontSize: 12,
    textAlign: "left",
    outlineOffset: { ":focus-visible": -2 },
  },
  row: {
    display: "grid",
    gridTemplateColumns: "minmax(0, 1fr) auto auto",
    alignItems: "start",
    paddingRight: 4,
    backgroundColor: {
      default: "transparent",
      ":has([data-marimo-lens-row-target]:focus-visible)": colors.rowHover,
      [media.hover]: { ":hover": colors.rowHover },
    },
    borderRadius: radii.label,
  },
  highlighted: { backgroundColor: colors.rowHover },
  target: {
    display: "grid",
    gridTemplateColumns: "minmax(24px, max-content) minmax(0, 1fr)",
    minWidth: 0,
    minHeight: 44,
    padding: "10px 4px 10px 10px",
    alignItems: "start",
    columnGap: 8,
    rowGap: 2,
    color: colors.foreground,
    backgroundColor: "transparent",
    borderRadius: radii.label,
    textAlign: "left",
    outlineOffset: { ":focus-visible": -2 },
  },
  chip: {
    justifySelf: "start",
  },
  time: {
    gridColumn: 2,
    display: "flex",
    alignItems: "baseline",
    justifyContent: "space-between",
    flexWrap: "wrap",
    columnGap: 8,
    color: colors.mutedForeground,
    fontSize: 12,
    fontVariantNumeric: "tabular-nums",
    lineHeight: "16px",
    overflowWrap: "anywhere",
  },
  note: {
    fontSize: 14,
    fontWeight: 400,
    lineHeight: "20px",
    overflowWrap: "anywhere",
    whiteSpace: "pre-line",
  },
  noteMuted: {
    color: colors.mutedForeground,
  },
  moreText: {
    gridColumn: "1 / -1",
    justifySelf: "start",
    padding: "0 6px",
    margin: "0 0 6px 42px",
    minHeight: { default: 26, [media.coarsePointer]: 44 },
    backgroundColor: "transparent",
    color: colors.link,
    fontSize: 12,
    fontWeight: 600,
  },
  slot: {
    position: "relative",
    display: "flex",
    marginTop: { default: 4, [media.coarsePointer]: 0 },
    alignItems: "center",
  },
  actionAct: {
    color: { default: colors.mutedForeground, [media.forcedColors]: "LinkText" },
  },
  actionQuiet: {
    color: { default: colors.mutedForeground, [media.forcedColors]: "ButtonText" },
  },
  icon: {
    flexShrink: 0,
  },
});
