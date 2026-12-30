import type { LogoProps } from "./svg.tsx";
import type { Theme } from "./theme.ts";

import { letters } from "./outlines.ts";
import { Logo } from "./svg.tsx";
import { palettes } from "./theme.ts";

/** The name alone. Its letters are outlines, so it needs no font. */
export function Wordmark({ theme = "light", ...props }: LogoProps) {
  return (
    <Logo canvas={[WORDMARK.width, WORDMARK.ascent + WORDMARK.descent]} {...props}>
      <WordmarkShapes theme={theme} x={0} baseline={WORDMARK.ascent} size={1} />
    </Logo>
  );
}

/** The letters' extent, and the height of an x, for a wordmark of size 1. */
export const WORDMARK = { width: 5.844, ascent: 0.726, descent: 0.01, xHeight: 0.52 };
const LEFT_BEARING = 66;

/** The letters of the wordmark at a font size, from their left edge and baseline. */
export function WordmarkShapes({
  theme,
  x,
  baseline,
  size,
}: {
  theme: Theme;
  x: number;
  baseline: number;
  size: number;
}) {
  const { ring, muted, frame } = palettes[theme];
  return (
    <g
      transform={`translate(${x} ${baseline}) scale(${size / 1000}) translate(${-LEFT_BEARING} 0)`}
    >
      <path d={letters.marimo} fill={ring} />
      <path d={letters.hyphen} fill={muted} />
      <path d={letters.lens} fill={frame} />
    </g>
  );
}
