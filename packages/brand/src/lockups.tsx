import type { LogoProps } from "./svg.tsx";

import { MARK, MarkShapes } from "./mark.tsx";
import { Logo } from "./svg.tsx";
import { WORDMARK, WordmarkShapes } from "./wordmark.tsx";

/** The mark with the name beside it, for headers and READMEs. */
export function HorizontalLockup({ theme = "light", ...props }: LogoProps) {
  const size = 35;
  const x = MARK + 12;
  return (
    <Logo canvas={[Math.ceil(x + WORDMARK.width * size), MARK]} {...props}>
      <MarkShapes theme={theme} />
      <WordmarkShapes
        theme={theme}
        x={x}
        baseline={(MARK + WORDMARK.xHeight * size) / 2}
        size={size}
      />
    </Logo>
  );
}

/** The mark above the name, for a hero or a cover. */
export function VerticalLockup({ theme = "light", ...props }: LogoProps) {
  const size = 18;
  const width = Math.ceil(WORDMARK.width * size);
  const baseline = MARK + 10 + WORDMARK.ascent * size;
  return (
    <Logo canvas={[width, Math.ceil(baseline + WORDMARK.descent * size)]} {...props}>
      <g transform={`translate(${(width - MARK) / 2} 0)`}>
        <MarkShapes theme={theme} />
      </g>
      <WordmarkShapes
        theme={theme}
        x={(width - WORDMARK.width * size) / 2}
        baseline={baseline}
        size={size}
      />
    </Logo>
  );
}
