import { create } from "@stylexjs/stylex";

import { colors, fonts, media } from "../../styles/tokens.stylex";

export const pairStyles = create({
  action: {
    display: "inline-flex",
    minHeight: { default: 24, [media.coarsePointer]: 44 },
    padding: "0 8px",
    alignItems: "center",
    gap: 4,
    color: colors.foreground,
    backgroundColor: {
      default: colors.controlSurface,
      [media.hover]: { ":hover": colors.controlHover },
    },
    borderColor: colors.controlBorder,
    borderRadius: 4,
    borderStyle: "solid",
    borderWidth: 1,
    fontSize: 12,
    fontWeight: 600,
  },
  prompt: {
    width: "100%",
    minHeight: 96,
    padding: 6,
    color: colors.foreground,
    backgroundColor: colors.controlSurface,
    borderColor: colors.controlBorder,
    borderRadius: 4,
    borderStyle: "solid",
    borderWidth: 1,
    fontFamily: fonts.mono,
    fontSize: 11,
    resize: "vertical",
  },
});
