import { create } from "@stylexjs/stylex";

import { colors, media, motion, radii } from "../../styles/tokens.stylex";

export const noticeStyles = create({
  line: {
    display: "flex",
    maxWidth: "100%",
    minHeight: 32,
    padding: "4px 4px 4px 10px",
    flexWrap: "wrap",
    alignItems: "center",
    columnGap: 8,
    rowGap: 4,
    color: colors.foreground,
    backgroundColor: { default: colors.surface, [media.forcedColors]: "Canvas" },
    borderWidth: 1,
    borderStyle: "solid",
    borderColor: { default: colors.border, [media.forcedColors]: "Highlight" },
    borderRadius: radii.panel,
    fontSize: 12,
    lineHeight: "16px",
    pointerEvents: "auto",
    opacity: { default: 1, "@starting-style": 0 },
    transitionProperty: "opacity",
    transitionDuration: { default: "160ms", [media.reducedMotion]: "0ms" },
    transitionTimingFunction: motion.easeOut,
  },
  // The words and what they offer wrap as one on a narrow screen, and the
  // close button keeps its corner.
  body: {
    display: "flex",
    minWidth: 0,
    flex: "1 1 0",
    flexWrap: "wrap",
    alignItems: "center",
    columnGap: 8,
    rowGap: 4,
  },
  icon: {
    flexShrink: 0,
    color: colors.mutedForeground,
  },
  iconError: {
    color: colors.destructive,
  },
  text: {
    minWidth: 0,
    overflowWrap: "anywhere",
  },
});
