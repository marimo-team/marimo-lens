import type { SVGProps } from "react";

import type { Theme } from "./theme.ts";

export type LogoProps = SVGProps<SVGSVGElement> & {
  /** The ground the logo stands on. */
  theme?: Theme;
};

/**
 * An SVG on a canvas of its own units. From a width or a height in pixels, the
 * other follows. It reads as the project's name, so pass `aria-hidden` beside
 * text that says it.
 */
export function Logo({
  canvas: [across, down],
  width,
  height,
  ...props
}: SVGProps<SVGSVGElement> & { canvas: [across: number, down: number] }) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox={`0 0 ${across} ${down}`}
      width={width ?? (typeof height === "number" ? (height * across) / down : undefined)}
      height={height ?? (typeof width === "number" ? (width * down) / across : undefined)}
      role="img"
      aria-label="marimo-lens"
      {...props}
    />
  );
}
