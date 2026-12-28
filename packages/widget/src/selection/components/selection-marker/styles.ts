import { create } from "@stylexjs/stylex";

import { colors, fonts, markColors, media, radii } from "../../../styles/tokens.stylex";

/** How far a point's label sits above and right of the point. */
const POINT_LABEL_OFFSET = 8;
const POINT_DOT = 8;

export const markerStyles = create({
  marker: {
    touchAction: "none",
    userSelect: "none",
    opacity: 1,
    borderColor: { default: markColors.color, [media.forcedColors]: "Highlight" },
  },
  quiet: {
    borderColor: { default: colors.faintForeground, [media.forcedColors]: "Highlight" },
    color: colors.foreground,
    backgroundColor: { default: colors.surface, ":is([data-kind=rect])": "transparent" },
  },
  markerBlocked: {
    pointerEvents: "none",
  },
  label: {
    display: "inline-flex",
    alignItems: "center",
    justifyContent: "center",
    gap: 2,
  },
  agentIcon: {
    flex: "0 0 auto",
    marginLeft: -1,
  },
  point: {
    position: "fixed",
    // A point stays reachable inside a region drawn over the same output.
    zIndex: 4,
    minWidth: 30,
    height: 24,
    padding: "0 6px",
    pointerEvents: "auto",
    color: markColors.ink,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderStyle: "solid",
    borderRadius: radii.label,
    boxShadow: "0 1px 3px rgb(15 23 42 / 14%)",
    fontFamily: fonts.mono,
    fontSize: 10,
    fontWeight: 600,
    // The label sits above and right of the point, so the dot marks the spot
    // and the label leaves the content under it readable.
    transform: `translate(${POINT_LABEL_OFFSET}px, calc(-100% - ${POINT_LABEL_OFFSET}px))`,
    "::before": {
      position: { [media.coarsePointer]: "absolute" },
      inset: { [media.coarsePointer]: -10 },
      content: { [media.coarsePointer]: "" },
    },
  },
  pointDot: {
    position: "absolute",
    // Centers the dot, with its 2px ring, on the point: the label's 1px border
    // and the offset away from the label's padding box.
    left: -(POINT_LABEL_OFFSET + 1 + POINT_DOT / 2 + 2),
    bottom: -(POINT_LABEL_OFFSET + 1 + POINT_DOT / 2 + 2),
    width: POINT_DOT,
    height: POINT_DOT,
    backgroundColor: markColors.color,
    borderWidth: 2,
    borderStyle: "solid",
    borderColor: colors.surface,
    borderRadius: "50%",
    boxShadow: "0 0 0 1px rgb(15 23 42 / 24%)",
    boxSizing: "content-box",
  },
  // A label shifted right past another keeps its dot on the point.
  pointShift: (shift: number) => ({
    transform: `translate(${POINT_LABEL_OFFSET + shift}px, calc(-100% - ${POINT_LABEL_OFFSET}px))`,
  }),
  pointDotShift: (shift: number) => ({
    left: -(POINT_LABEL_OFFSET + 1 + POINT_DOT / 2 + 2) - shift,
  }),
  rectLabelShift: (shift: number) => ({
    transform: `translateX(${shift}px)`,
  }),
  pointCurrent: {
    color: markColors.on,
    backgroundColor: markColors.solid,
    boxShadow: "0 1px 3px rgb(15 23 42 / 18%)",
  },
  rectContainer: {
    position: "fixed",
    zIndex: 3,
    pointerEvents: "none",
  },
  rect: {
    position: "absolute",
    inset: 0,
    minWidth: 22,
    minHeight: 22,
    padding: 0,
    pointerEvents: "auto",
    backgroundColor: `color-mix(in srgb, ${markColors.color} 3%, transparent)`,
    borderWidth: 1,
    borderStyle: "solid",
    borderRadius: radii.label,
  },
  rectPassThrough: {
    pointerEvents: "none",
  },
  // A frame on code leaves the code clear: no fill, and presses reach the editor.
  codeRect: {
    backgroundColor: "transparent",
  },
  rectLabelInteractive: {
    pointerEvents: "auto",
    cursor: "pointer",
  },
  rectCurrent: {
    borderWidth: 2,
  },
  // A region's label is a tab on its top edge, so in dense content such as
  // table rows or list items it reads as part of its own box.
  rectLabel: {
    position: "absolute",
    top: -18,
    left: -1,
    minWidth: 30,
    height: 18,
    padding: "1px 6px",
    color: markColors.ink,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderStyle: "solid",
    borderColor: markColors.color,
    borderRadius: radii.label,
    borderBottomLeftRadius: 0,
    borderBottomRightRadius: 0,
    fontFamily: fonts.mono,
    fontSize: 10,
    fontWeight: 600,
  },
  // A code selection's label sits in the line-number gutter, left of the
  // code, so it covers no code text.
  codeLabel: {
    top: -1,
    right: "100%",
    left: "auto",
    borderRadius: radii.label,
    borderTopRightRadius: 0,
    borderBottomRightRadius: 0,
  },
  rectLabelCurrent: {
    color: markColors.on,
    backgroundColor: markColors.solid,
  },
  busy: {
    opacity: 0.6,
  },
  capturing: {
    "::after": {
      position: "absolute",
      right: -4,
      bottom: -4,
      width: 8,
      height: 8,
      backgroundColor: colors.surface,
      borderWidth: 2,
      borderStyle: "solid",
      borderColor: markColors.color,
      borderRadius: "50%",
      content: "",
    },
  },
});
