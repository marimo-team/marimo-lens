import { create } from "@stylexjs/stylex";

import { colors, fonts, media, motion, radii } from "../../styles/tokens.stylex";

// The bar takes marimo's floating panel radius, 8 px, and its controls the
// 4 px of marimo's menu items and edge controls. In 4 px of padding the two
// curves are concentric. Touch screens get 44 px controls.
const CONTROL = { default: 32, [media.coarsePointer]: 44 };
const PAD = 4;
// Pressed and hover washes of the selection blue, which stay legible in
// both themes because they mix into the surface.
const pressedWash = `color-mix(in srgb, ${colors.primary} 14%, ${colors.surface})`;
const pressedHover = `color-mix(in srgb, ${colors.primary} 20%, ${colors.surface})`;

export const dockStyles = create({
  dock: {
    position: "fixed",
    zIndex: 10,
    top: 0,
    left: 0,
    display: "flex",
    width: "max-content",
    maxWidth: "calc(100vw - 24px)",
    justifyContent: "center",
    pointerEvents: "none",
  },
  // The surface paints on `::before`, so the collapse morph scales the
  // surface alone and leaves text and controls at their natural size.
  surface: {
    position: "relative",
    isolation: "isolate",
    display: "flex",
    alignItems: "center",
    color: colors.foreground,
    borderRadius: radii.panel,
    pointerEvents: "auto",
    "::before": {
      position: "absolute",
      zIndex: -1,
      inset: 0,
      borderWidth: 1,
      borderStyle: "solid",
      borderColor: { default: colors.border, [media.forcedColors]: "Highlight" },
      borderRadius: "inherit",
      backgroundColor: colors.surface,
      boxShadow: colors.shadow,
      transformOrigin: "top left",
      pointerEvents: "none",
      content: "",
    },
  },
  bar: {
    padding: PAD,
    gap: 3,
  },
  // The bar moves when dragged, and its controls keep their own cursor.
  dragHandle: {
    touchAction: "none",
    userSelect: "none",
    cursor: { default: "grab", ":active": "grabbing" },
    outlineOffset: { ":focus-visible": 2 },
  },
  control: {
    position: "relative",
    display: "inline-flex",
    height: CONTROL,
    minWidth: CONTROL,
    flexShrink: 0,
    alignItems: "center",
    justifyContent: "center",
    color: colors.mutedForeground,
    backgroundColor: {
      default: "transparent",
      [media.hover]: { ":not(:disabled):hover": colors.hover },
    },
    borderRadius: radii.label,
    transitionProperty: "background-color, color, transform",
    transitionDuration: { default: "120ms", [media.reducedMotion]: "0ms" },
    transitionTimingFunction: motion.ease,
  },
  hover: {
    color: {
      default: colors.mutedForeground,
      [media.hover]: { ":not(:disabled):hover": colors.foreground },
    },
  },
  icon: {
    width: CONTROL,
    padding: 0,
  },
  select: {
    width: 78,
    gap: 6,
    padding: "0 8px",
    color: colors.foreground,
    fontFamily: fonts.sans,
    fontSize: 13,
    fontWeight: 600,
    lineHeight: 1,
    whiteSpace: "nowrap",
  },
  separator: {
    width: 1,
    height: 16,
    backgroundColor: colors.border,
  },
  selectPressed: {
    color: { default: colors.accentForeground, [media.forcedColors]: "HighlightText" },
    backgroundColor: {
      default: pressedWash,
      [media.hover]: { ":hover": pressedHover },
      [media.forcedColors]: "Highlight",
    },
  },
  // The outlined and filled pointers share one cell and cross-fade.
  glyph: {
    display: "grid",
    width: 16,
    height: 16,
  },
  glyphLayer: {
    gridArea: "1 / 1",
    opacity: 1,
    transform: "none",
    transitionProperty: "opacity, transform",
    transitionDuration: { default: "120ms", [media.reducedMotion]: "0ms" },
    transitionTimingFunction: motion.easeOut,
  },
  glyphHidden: {
    opacity: 0,
    transform: { default: "scale(0.7)", [media.reducedMotion]: "none" },
  },
  grip: {
    color: colors.mutedForeground,
    pointerEvents: "none",
    marginLeft: 2,
  },
  active: {
    color: colors.foreground,
    backgroundColor: colors.hover,
  },
  badge: {
    position: "absolute",
    top: { default: 3, [media.coarsePointer]: 8 },
    right: { default: 3, [media.coarsePointer]: 8 },
    width: 6,
    height: 6,
    backgroundColor: { default: colors.foreground, [media.forcedColors]: "Highlight" },
    borderRadius: "50%",
    boxShadow: `0 0 0 2px ${colors.surface}`,
    pointerEvents: "none",
  },
  // The collapsed dock matches marimo's own floating controls, such as its
  // save button: their size, radius, border, surface, and solid shadow.
  // marimo sizes those buttons in rem, `px-3 py-2` around an 18 px icon in a
  // 1 px border, and rounds them `rounded`, so the tab follows marimo's root
  // font size as they do. Touch screens get the 44 px of the bar's controls.
  tab: {
    width: { default: "calc(1.5rem + 20px)", [media.coarsePointer]: 44 },
    height: { default: "calc(1rem + 20px)", [media.coarsePointer]: 44 },
    padding: 0,
    justifyContent: "center",
    backgroundColor: "transparent",
    borderRadius: "0.25rem",
    "::before": {
      borderColor: {
        default: colors.controlBorder,
        [media.hover]: {
          ":hover": { default: colors.controlBorderHover, [media.forcedColors]: "Highlight" },
        },
        [media.forcedColors]: "Highlight",
      },
      backgroundColor: {
        default: colors.controlSurface,
        [media.hover]: { ":hover": colors.controlHover },
      },
      boxShadow: {
        default: colors.controlShadow,
        ":active": "none",
      },
    },
  },
  // The grip hangs left of the tab, outside its box, so the tab lines up with
  // marimo's buttons and the grip shows where to drag.
  tabGrip: {
    position: "absolute",
    top: "50%",
    left: -15,
    display: "inline-flex",
    width: 14,
    height: 24,
    alignItems: "center",
    justifyContent: "center",
    color: {
      default: colors.mutedForeground,
      [media.hover]: { ":hover": colors.controlAccent },
      [media.forcedColors]: "CanvasText",
    },
    opacity: 0.64,
    transform: "translateY(-50%)",
    transitionProperty: "color",
    transitionDuration: { default: "120ms", [media.reducedMotion]: "0ms" },
    transitionTimingFunction: motion.ease,
  },
  tabBadge: {
    top: 3,
    right: 3,
  },
  // The sheet clips its own rows, so the panel leaves room for its shadow.
  panel: {
    zIndex: 2,
    overflow: "visible",
    pointerEvents: "auto",
  },
  panelNotice: {
    overflow: "auto",
    pointerEvents: "none",
  },
});
