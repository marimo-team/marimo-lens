import { create } from "@stylexjs/stylex";

import { colors, media, radii } from "../../styles/tokens.stylex";

const small = {
  margin: 0,
  fontSize: 13,
  lineHeight: "18px",
  overflowWrap: "anywhere",
} as const;

export const relatedStyles = create({
  // Aligned with the note, below the chip, as a resolved request's details are.
  disclosure: {
    display: "grid",
    gap: 4,
    padding: "0 8px 8px 44px",
  },
  summary: {
    justifySelf: "start",
    minHeight: { default: 24, [media.coarsePointer]: 44 },
    padding: "0 4px",
    color: colors.mutedForeground,
    backgroundColor: {
      default: "transparent",
      [media.hover]: { ":hover": colors.hover },
    },
    borderRadius: radii.label,
    cursor: "pointer",
    fontSize: 13,
    fontWeight: 600,
    lineHeight: "24px",
  },
  panel: {
    display: "grid",
    gap: 8,
    padding: "8px 4px",
    borderTopWidth: 1,
    borderTopStyle: "solid",
    borderTopColor: colors.border,
  },
  list: {
    display: "grid",
    gap: 8,
    margin: 0,
    padding: 0,
    listStyle: "none",
  },
  item: {
    display: "grid",
    gridTemplateColumns: "minmax(30px, max-content) minmax(0, 1fr)",
    alignItems: "start",
    columnGap: 6,
  },
  body: {
    display: "grid",
    gap: 2,
    minWidth: 0,
  },
  text: {
    ...small,
  },
  muted: {
    ...small,
    color: colors.mutedForeground,
  },
  block: {
    display: "block",
  },
  failure: {
    display: "grid",
    gap: 4,
    justifyItems: "start",
  },
  linkButton: {
    justifySelf: "start",
    padding: 0,
    color: { default: colors.link, [media.forcedColors]: "LinkText" },
    backgroundColor: "transparent",
    fontSize: 13,
    fontWeight: 600,
    lineHeight: "18px",
    minHeight: { default: 0, [media.coarsePointer]: 44 },
  },
});
