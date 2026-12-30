import { createTheme, defineConsts, defineVars } from "@stylexjs/stylex";

const light = {
  surface: "var(--slate-1, #ffffff)",
  surfaceSubtle: "var(--slate-3, #f1f5f9)",
  foreground: "var(--slate-12, #0f172a)",
  mutedForeground: "var(--slate-11, #64748b)",
  faintForeground: "var(--slate-9, #8b8d98)",
  border: "var(--slate-6, #e2e8f0)",
  controlSurface: "var(--background, #ffffff)",
  controlHover: "var(--grass-2, #f5fbf5)",
  controlBorder: "var(--slate-7, #cdced6)",
  controlBorderHover: "var(--grass-7, #94ce9a)",
  controlAccent: "var(--grass-11, #2a7e3b)",
  // marimo's `shadow-xs-solid`, which its build inlines into each button, so
  // Lens composes it from marimo's shadow color.
  controlShadow:
    "1px 1px 0 0 var(--base-shadow-darker, rgb(128 128 128 / 40%)), 0 0 2px 0 rgb(128 128 128 / 20%)",
  primary: "#0880ea",
  primarySolid: "#0b68cb",
  accentForeground: "#095eb8",
  link: "var(--link, hsl(211deg 90% 42%))",
  // marimo's tooltip: its popover surface, border, and smallest shadow.
  popover: "var(--popover, #ffffff)",
  popoverForeground: "var(--popover-foreground, #0f172a)",
  popoverBorder: "var(--border, #e2e8f0)",
  popoverShadow: "var(--shadow-xs, 1px 1px 2px 0 rgb(15 23 42 / 12%))",
  onPrimary: "#f8fafc",
  destructive: "var(--red-9, #ea5d5d)",
  destructiveSoft: "#fef2f2",
  focus: "#0880ea",
  hover: "color-mix(in srgb, var(--slate-12, #0f172a) 6%, transparent)",
  // marimo's list hover, `bg-accent/50`, as its file search and outline rows use it.
  rowHover: "color-mix(in srgb, var(--accent, hsl(209deg 100% 96.5%)) 50%, transparent)",
  // A floating surface: a tight contact shadow under a soft lift.
  shadow: "0 1px 2px rgb(15 23 42 / 6%), 0 6px 20px rgb(15 23 42 / 10%)",
  colorScheme: "light",
};

export const colors = defineVars(light);

export const lightTheme = createTheme(colors, light);

export const darkTheme = createTheme(colors, {
  ...light,
  surface: "var(--slate-1, #101412)",
  surfaceSubtle: "#181c1a",
  foreground: "var(--slate-12, #f1f5f3)",
  mutedForeground: "var(--slate-11, #aab2af)",
  faintForeground: "var(--slate-9, #696e77)",
  border: "var(--slate-6, #3b403e)",
  controlSurface: "var(--background, #181c1a)",
  controlHover: "var(--grass-2, #141a15)",
  controlBorder: "var(--slate-7, #43484e)",
  controlBorderHover: "var(--grass-7, #366740)",
  controlAccent: "var(--grass-11, #71d083)",
  controlShadow:
    "1px 1px 0 0 var(--base-shadow-darker, rgb(128 128 128 / 60%)), 0 0 2px 0 rgb(128 128 128 / 20%)",
  accentForeground: "#8cc6ff",
  link: "var(--link, hsl(211deg 90% 62%))",
  popover: "var(--popover, #252a27)",
  popoverForeground: "var(--popover-foreground, #a9b0ad)",
  popoverBorder: "var(--border, #3b403e)",
  popoverShadow: "var(--shadow-xs, 1px 1px 2px 0 rgb(0 0 0 / 30%))",
  destructiveSoft: "#451f22",
  hover: "color-mix(in srgb, var(--slate-12, #f1f5f3) 6%, transparent)",
  rowHover: "color-mix(in srgb, var(--accent, hsl(192deg 56.6% 26.5%)) 50%, transparent)",
  shadow: "0 1px 2px rgb(0 0 0 / 36%), 0 8px 24px rgb(0 0 0 / 36%)",
  colorScheme: "dark",
});

/**
 * The colors of one mark: its outline, its filled label, the label's text
 * on the surface, and text on the fill. A mark sets them from its author's
 * color, so its marker and note read in that color. The
 * analyst's marks keep the theme's selection emphasis, which `markTheme`
 * points them at. Lens renders in a shadow root, where the defaults that
 * `defineVars` puts on `:root` never apply, so the Lens root applies it.
 */
export const markColors = defineVars({
  color: "#0880ea",
  solid: "#0b68cb",
  ink: "#095eb8",
  on: "#f8fafc",
});

export const markTheme = createTheme(markColors, {
  color: colors.primary,
  solid: colors.primarySolid,
  ink: colors.accentForeground,
  on: colors.onPrimary,
});

export const media = defineConsts({
  // The requests sheet is the container: marimo's side panels and controls
  // narrow it well below the viewport width on a phone.
  compact: "@container (max-width: 320px)",
  mobile: "@media (max-width: 640px)",
  hover: "@media (hover: hover) and (pointer: fine)",
  coarsePointer: "@media (pointer: coarse)",
  reducedMotion: "@media (prefers-reduced-motion: reduce)",
  forcedColors: "@media (forced-colors: active)",
});

/**
 * marimo's radii, from its `--radius` of 8 px: `rounded-lg` for floating
 * panels such as its outline, `rounded-md` for popovers, tooltips, and
 * buttons, and `rounded-sm` for menu items, its edge controls, and cell tags.
 */
export const radii = defineConsts({
  panel: "8px",
  surface: "6px",
  control: "6px",
  label: "4px",
});

export const motion = defineConsts({
  ease: "cubic-bezier(0.25, 0.1, 0.25, 1)",
  easeOut: "cubic-bezier(0.23, 1, 0.32, 1)",
});

export const fonts = defineConsts({
  sans: '"PT Sans", ui-sans-serif, system-ui, sans-serif',
  mono: '"Fira Mono", ui-monospace, monospace',
});
