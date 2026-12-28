import { create } from "@stylexjs/stylex";

import { colors, media, motion, radii } from "../../styles/tokens.stylex";

export const sheetStyles = create({
  sheet: {
    position: "relative",
    inset: "auto",
    display: "flex",
    width: "100%",
    maxHeight: "inherit",
    overflow: "hidden",
    flexDirection: "column",
    containerType: "inline-size",
    color: colors.foreground,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderStyle: "solid",
    borderColor: colors.border,
    borderRadius: radii.panel,
    boxShadow: colors.shadow,
    pointerEvents: { default: "none", ":is([data-open])": "auto" },
    // Closed, the sheet sits a little toward the dock, slightly smaller and
    // transparent. `widget.css` points the shift and origin at the dock.
    opacity: { default: 0, ":is([data-open])": 1 },
    transform: {
      default: "translateY(var(--ml-sheet-shift, 4px)) scale(0.98)",
      ":is([data-open])": "none",
      [media.reducedMotion]: "none",
    },
    transformOrigin: "var(--ml-sheet-origin, bottom center)",
    transitionProperty: "opacity, transform",
    transitionDuration: {
      default: "120ms",
      ":is([data-open])": "150ms",
      [media.reducedMotion]: "0ms",
    },
    transitionTimingFunction: motion.easeOut,
  },
  instant: {
    transitionDuration: "0ms",
  },
  header: {
    display: "flex",
    flex: "0 0 auto",
    justifyContent: "space-between",
    padding: "0 8px 0 16px",
    minHeight: { default: 42, [media.coarsePointer]: 48 },
    borderBottomWidth: 1,
    borderBottomStyle: "solid",
    borderBottomColor: colors.border,
  },
  tabs: {
    display: "flex",
    gap: 22,
  },
  close: {
    alignSelf: "center",
    display: "grid",
    placeItems: "center",
    width: { default: 32, [media.coarsePointer]: 44 },
    height: { default: 32, [media.coarsePointer]: 44 },
    borderRadius: radii.label,
    backgroundColor: { default: "transparent", [media.hover]: { ":hover": colors.hover } },
    color: colors.mutedForeground,
  },
  tab: {
    position: "relative",
    display: "inline-flex",
    margin: 0,
    padding: "0 1px",
    alignItems: "center",
    justifyContent: "center",
    gap: 6,
    color: colors.mutedForeground,
    backgroundColor: "transparent",
    borderWidth: 0,
    fontSize: 14,
    fontWeight: 600,
    cursor: { default: "pointer", ":disabled": "default" },
    opacity: { default: 1, ":disabled": 0.45 },
    outlineOffset: { ":focus-visible": -2 },
    "::after": {
      position: "absolute",
      right: 0,
      bottom: -1,
      left: 0,
      height: 2,
      backgroundColor: "transparent",
      content: "",
    },
  },
  tabSelected: {
    color: { default: colors.foreground, [media.forcedColors]: "HighlightText" },
    backgroundColor: { default: "transparent", [media.forcedColors]: "Highlight" },
    "::after": {
      backgroundColor: colors.foreground,
    },
  },
  tabCount: {
    color: colors.mutedForeground,
    fontWeight: 400,
    fontVariantNumeric: "tabular-nums",
  },
  // In a short pane, the agent notice and record path can fill the entire
  // sheet. They scroll with the rows so each control stays reachable.
  panel: {
    minHeight: 0,
    overflow: "auto",
    overscrollBehavior: "contain",
  },
  // What to tell an agent: one quiet line under the tabs.
  ask: {
    padding: "6px 12px",
    color: colors.mutedForeground,
    fontSize: 12,
    lineHeight: "16px",
  },
  notice: {
    maxHeight: "min(168px, 30dvh)",
    padding: "4px 12px 0",
    overflow: "auto",
  },
});
