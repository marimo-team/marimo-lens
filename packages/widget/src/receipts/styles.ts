import { create } from "@stylexjs/stylex";

import { colors, media, motion, radii } from "../styles/tokens.stylex";

// The chip's column and the gap after it, so expanded text lines up with the note.
const NOTE_INSET = 10 + 24 + 8;

export const receiptStyles = create({
  root: {
    display: "block",
  },
  // The Lens content of one cell, in the notebook's flow below its output.
  cell: {
    display: "grid",
    gap: 4,
    margin: "4px 8px 8px",
  },
  // Mark read folds an entry to nothing, so the cells below close the gap.
  entry: {
    display: "grid",
    gridTemplateRows: "1fr",
    opacity: 1,
    transitionProperty: "grid-template-rows, opacity",
    transitionDuration: { default: "180ms", [media.reducedMotion]: "0ms" },
    transitionTimingFunction: motion.easeOut,
  },
  leaving: {
    gridTemplateRows: "0fr",
    opacity: 0,
  },
  fold: {
    minHeight: 0,
    overflow: "hidden",
  },
  card: {
    minWidth: 0,
    color: { default: colors.foreground, [media.forcedColors]: "CanvasText" },
    backgroundColor: { default: colors.surface, [media.forcedColors]: "Canvas" },
    borderWidth: 1,
    borderStyle: "solid",
    borderColor: { default: colors.border, [media.forcedColors]: "CanvasText" },
    borderRadius: radii.control,
    fontSize: 13,
    lineHeight: "18px",
    // The highlight that marks a receipt the analyst asked to see.
    outlineWidth: 2,
    outlineStyle: "solid",
    outlineColor: "transparent",
    outlineOffset: 2,
  },
  // The collapsed row: chip, status, note, and chevron. The status keeps to the
  // left, since the dock can rest over the right end of a cell. Narrow cells
  // move it below the note so the note keeps its width.
  toggle: {
    display: "grid",
    gridTemplateColumns: {
      default: "auto auto minmax(0, 1fr) 16px",
      [media.mobile]: "auto minmax(0, 1fr) 16px",
    },
    width: "100%",
    minHeight: { default: 32, [media.coarsePointer]: 44 },
    margin: 0,
    padding: "6px 8px 6px 10px",
    alignItems: "center",
    columnGap: 8,
    rowGap: 2,
    color: "inherit",
    backgroundColor: {
      default: "transparent",
      [media.hover]: { ":hover": colors.rowHover },
    },
    borderWidth: 0,
    borderRadius: radii.control,
    cursor: "pointer",
    font: "inherit",
    textAlign: "start",
    WebkitTapHighlightColor: "transparent",
    outline: { ":focus-visible": `2px solid ${colors.focus}` },
    outlineOffset: { ":focus-visible": "-2px" },
  },
  note: {
    gridColumn: { default: 3, [media.mobile]: 2 },
    gridRow: 1,
    minWidth: 0,
    overflow: "hidden",
    fontWeight: 600,
    textOverflow: "ellipsis",
    whiteSpace: "nowrap",
  },
  noteExpanded: {
    overflowWrap: "anywhere",
    whiteSpace: "normal",
  },
  status: {
    gridColumn: 2,
    gridRow: { default: 1, [media.mobile]: 2 },
    color: { default: colors.mutedForeground, [media.forcedColors]: "CanvasText" },
    fontSize: 12,
    whiteSpace: "nowrap",
  },
  // A question stays legible while the card is collapsed.
  statusAsks: {
    color: { default: colors.foreground, [media.forcedColors]: "CanvasText" },
    fontWeight: 600,
  },
  chevron: {
    gridColumn: { default: 4, [media.mobile]: 3 },
    gridRow: 1,
    color: { default: colors.mutedForeground, [media.forcedColors]: "CanvasText" },
  },
  chevronExpanded: {
    transform: "rotate(90deg)",
  },
  details: {
    display: "grid",
    gap: 8,
    padding: `2px 8px 8px ${NOTE_INSET}px`,
  },
  actions: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 6,
  },
  outline: {
    minHeight: { default: 28, [media.coarsePointer]: 44 },
    color: { default: colors.foreground, [media.forcedColors]: "ButtonText" },
    borderWidth: 1,
    borderStyle: "solid",
    borderColor: { default: colors.border, [media.forcedColors]: "ButtonText" },
    fontSize: 12,
  },
  subtle: {
    minHeight: { default: 28, [media.coarsePointer]: 44 },
    color: { default: colors.mutedForeground, [media.forcedColors]: "ButtonText" },
    fontSize: 12,
  },
});
