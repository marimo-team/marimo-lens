import type { ComponentProps } from "react";

import type { LogoProps } from "./svg.tsx";

import { MARK, MarkShapes } from "./mark.tsx";
import { Logo } from "./svg.tsx";
import { palettes } from "./theme.ts";

/** The mark on a filled square, for an avatar or an app icon that its host rounds. */
export function Square({ theme = "light", ...props }: LogoProps) {
  const size = 96;
  const margin = (size - MARK) / 2;
  return (
    <Logo canvas={[size, size]} {...props}>
      <rect width={size} height={size} fill={palettes[theme].ground} />
      <g transform={`translate(${margin} ${margin})`}>
        <MarkShapes theme={theme} />
      </g>
    </Logo>
  );
}

/**
 * The mark redrawn for 16 pixels, as a solid ring between four corners. Its
 * style element follows the browser's color scheme, so use it as a file.
 */
export function Favicon(props: ComponentProps<"svg">) {
  const { light, dark } = palettes;
  return (
    <Logo canvas={[16, 16]} fill="none" {...props}>
      <style>
        {`@media (prefers-color-scheme: dark) { circle { stroke: ${dark.ring} } path { stroke: ${dark.frame} } }`}
      </style>
      <circle cx={8} cy={8} r={3.75} stroke={light.ring} strokeWidth={1.75} />
      <path
        d="M1 5V1h4M11 1h4v4M15 11v4h-4M5 15H1v-4"
        stroke={light.frame}
        strokeWidth={2}
        strokeLinejoin="round"
      />
    </Logo>
  );
}
