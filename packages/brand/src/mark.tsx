import type { LogoProps } from "./svg.tsx";
import type { Theme } from "./theme.ts";

import { ring } from "./outlines.ts";
import { Logo } from "./svg.tsx";
import { palettes } from "./theme.ts";

/** marimo's ring inside the frame of a Lens selection. */
export function Mark({ theme = "light", ...props }: LogoProps) {
  return (
    <Logo canvas={[MARK, MARK]} {...props}>
      <MarkShapes theme={theme} />
    </Logo>
  );
}

export const MARK = 64;
const EDGES = [6, 58];
const DASHES = "M11.25 0h7.5M28.25 0h7.5M45.25 0h7.5";

/** The shapes of the mark, for a logo that places them on its own canvas. */
export function MarkShapes({ theme }: { theme: Theme }) {
  const { ring: ringColor, frame } = palettes[theme];
  return (
    <>
      <path d={ring} fill={ringColor} />
      <g stroke={frame} strokeWidth={1.25} strokeLinecap="round">
        {EDGES.map((edge) => (
          <path key={`row-${edge}`} d={DASHES} transform={`translate(0 ${edge})`} />
        ))}
        {EDGES.map((edge) => (
          <path key={`column-${edge}`} d={DASHES} transform={`matrix(0 1 1 0 ${edge} 0)`} />
        ))}
      </g>
      <g fill={frame}>
        {EDGES.flatMap((x) =>
          EDGES.map((y) => (
            <rect key={`${x}-${y}`} x={x - 3.5} y={y - 3.5} width={7} height={7} rx={0.875} />
          )),
        )}
      </g>
    </>
  );
}
