import { create, keyframes } from "@stylexjs/stylex";

import { colors, media, motion, radii } from "../../../styles/tokens.stylex";

const fadeIn = keyframes({
  from: { opacity: 0 },
  to: { opacity: 1 },
});

export const styles = create({
  bubble: {
    position: "fixed",
    zIndex: 20,
    boxSizing: "border-box",
    padding: "6px 12px",
    overflow: "hidden",
    borderWidth: 1,
    borderStyle: "solid",
    borderColor: colors.popoverBorder,
    borderRadius: radii.control,
    color: colors.popoverForeground,
    backgroundColor: colors.popover,
    boxShadow: colors.popoverShadow,
    fontSize: 14,
    lineHeight: "20px",
    // A row's tooltip puts its full note above where the request lives.
    whiteSpace: "pre-line",
    overflowWrap: "anywhere",
    pointerEvents: "none",
    animationName: { default: fadeIn, [media.reducedMotion]: "none" },
    animationDuration: "100ms",
    animationTimingFunction: motion.easeOut,
  },
  sized: (width: number) => ({
    maxWidth: Math.min(width, 360),
  }),
  measuring: {
    top: 0,
    left: 0,
    visibility: "hidden",
  },
  placed: (top: number, left: number) => ({
    top,
    left,
  }),
});
