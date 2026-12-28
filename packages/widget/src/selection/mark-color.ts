import type { Author, MarkColor } from "@marimo-lens/protocol";
import type { CSSProperties } from "react";

import { markColors } from "../styles/tokens.stylex";

type AgentColor = Exclude<MarkColor, "blue">;

/**
 * The Radix steps an agent's mark draws with. Step 9 fills chips and draws
 * the outline on an output, step 11 colors text on the sheet, and `on` is
 * the chip text, white or near-black, whichever reads at 4.5:1 or more on
 * step 9. marimo loads these scales, so a Lens inside marimo follows its
 * theme, and the hex values are the Radix light and dark values for a host
 * without them.
 */
const PALETTE: Record<AgentColor, { solid: string; ink: [string, string]; on: string }> = {
  purple: { solid: "#8e4ec6", ink: ["#8145b5", "#d19dff"], on: "#ffffff" },
  crimson: { solid: "#e93d82", ink: ["#cb1d63", "#ff92ad"], on: "#111113" },
  cyan: { solid: "#00a2c7", ink: ["#107d98", "#4ccce6"], on: "#111113" },
  grass: { solid: "#46a758", ink: ["#2a7e3b", "#71d083"], on: "#111113" },
};

/** The selection blue, which people's marks and the image capture draw in. */
const SELECTION_BLUE = "#0880ea";

/**
 * The inline style that draws a mark, and everything that names it, in its
 * author's color, or undefined for a person, whose blue the theme's selection
 * emphasis already draws. It sets the mark color variables, so merge it into
 * an element's `style`.
 */
export function markColor(author: Author): CSSProperties | undefined {
  if (author.color === "blue") {
    return undefined;
  }
  const scale = author.color;
  const { solid, ink, on } = PALETTE[scale];
  // SAFETY: every key is a CSS custom property, which React sets with style.setProperty.
  return {
    [property(markColors.color)]: `var(--${scale}-9, ${solid})`,
    [property(markColors.solid)]: `var(--${scale}-9, ${solid})`,
    [property(markColors.ink)]: `var(--${scale}-11, light-dark(${ink[0]}, ${ink[1]}))`,
    [property(markColors.on)]: on,
  };
}

/** The hex color a captured image draws a mark of `color` in. */
export function markHex(color: MarkColor): string {
  return color === "blue" ? SELECTION_BLUE : PALETTE[color].solid;
}

/** The custom property a StyleX variable reads, `--x` of `var(--x)`. */
function property(variable: string): string {
  return variable.slice("var(".length, -1);
}
