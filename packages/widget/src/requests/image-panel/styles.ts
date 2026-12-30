import { create } from "@stylexjs/stylex";

import { colors, fonts, media, motion, radii } from "../../styles/tokens.stylex";

export const PANEL_WIDTH = 360;

export const panelStyles = create({
  wrapper: {
    display: "inline-flex",
    alignSelf: "start",
  },
  panel: {
    position: "fixed",
    zIndex: 14,
    display: "block",
    width: PANEL_WIDTH,
    maxWidth: "calc(100vw - 24px)",
    maxHeight: "calc(100dvh - 24px)",
    margin: 0,
    padding: 0,
    overflow: "hidden",
    pointerEvents: { default: "none", ":is([data-open])": "auto" },
    color: colors.foreground,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderStyle: "solid",
    borderColor: { default: colors.border, [media.forcedColors]: "Highlight" },
    borderRadius: radii.surface,
    boxShadow: colors.shadow,
    // Closed, the panel sits a little toward its image button, slightly
    // smaller and transparent, and it grows from the button's side.
    opacity: { default: 0, ":is([data-open])": 1 },
    transform: {
      default: "translateY(4px) scale(0.97)",
      ":is([data-placement='below'])": "translateY(-4px) scale(0.97)",
      ":is([data-open])": "none",
      [media.reducedMotion]: "none",
    },
    transformOrigin: {
      default: "bottom center",
      ":is([data-placement='below'])": "top center",
    },
    transitionProperty: "opacity, transform",
    transitionDuration: {
      default: "120ms",
      ":is([data-open])": "150ms",
      [media.reducedMotion]: "0ms",
    },
    transitionTimingFunction: motion.easeOut,
  },
  header: {
    display: "flex",
    minHeight: 44,
    padding: "5px 6px 5px 11px",
    alignItems: "center",
    justifyContent: "space-between",
  },
  heading: {
    display: "grid",
    gap: 1,
  },
  title: {
    fontSize: 12,
    fontWeight: 600,
  },
  metadata: {
    color: colors.mutedForeground,
    fontFamily: fonts.mono,
    fontSize: 10,
  },
  note: {
    margin: 0,
    padding: "0 11px 8px",
    fontSize: 12,
    lineHeight: "16px",
    overflowWrap: "anywhere",
    whiteSpace: "pre-line",
    borderBottomWidth: 1,
    borderBottomStyle: "solid",
    borderBottomColor: colors.border,
  },
  noteEmpty: {
    color: colors.mutedForeground,
  },
  image: {
    display: "grid",
    minHeight: 96,
    maxHeight: "min(420px, calc(100dvh - 180px))",
    placeItems: "center",
    overflow: "auto",
    backgroundColor: colors.surfaceSubtle,
  },
  bitmap: {
    display: "block",
    width: "auto",
    maxWidth: "100%",
    height: "auto",
    maxHeight: "min(420px, calc(100dvh - 180px))",
    objectFit: "contain",
  },
  status: {
    display: "flex",
    padding: 12,
    alignItems: "center",
    gap: 6,
    color: colors.mutedForeground,
    fontSize: 11,
  },
  error: {
    color: colors.destructive,
  },
  caption: {
    display: "grid",
    gap: 2,
    padding: "8px 11px",
    color: colors.mutedForeground,
    fontSize: 10,
  },
  warning: {
    color: colors.foreground,
    fontWeight: 600,
  },
});
