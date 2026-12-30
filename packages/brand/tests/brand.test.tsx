import type { ReactElement } from "react";

import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vite-plus/test";

import {
  Favicon,
  HorizontalLockup,
  Mark,
  palettes,
  Square,
  VerticalLockup,
  Wordmark,
} from "../src/index.ts";

const logos: Array<[string, (props: { theme: "light" | "dark" }) => ReactElement]> = [
  ["horizontal lockup", HorizontalLockup],
  ["vertical lockup", VerticalLockup],
  ["mark", Mark],
  ["square", Square],
  ["wordmark", Wordmark],
];

test.each(logos)("the %s stands alone as a file on either ground", (_name, Logo) => {
  for (const theme of ["light", "dark"] as const) {
    const svg = renderToStaticMarkup(<Logo theme={theme} />);

    expect(svg).toContain('xmlns="http://www.w3.org/2000/svg"');
    expect(svg).toContain('aria-label="marimo-lens"');
    expect(svg).toContain(palettes[theme].frame);
    expect(svg).not.toMatch(/<text|font-family/);
  }
});

test("a logo keeps its proportions from a width or a height", () => {
  expect(renderToStaticMarkup(<Mark width={26} />)).toContain('width="26" height="26"');
  expect(renderToStaticMarkup(<Square height={48} />)).toContain('width="48" height="48"');
  expect(renderToStaticMarkup(<Mark />)).not.toMatch(/<svg[^>]* (width|height)=/);
});

test("the favicon follows the browser's color scheme", () => {
  const svg = renderToStaticMarkup(<Favicon />);

  expect(svg).toContain("prefers-color-scheme: dark");
  expect(svg).toContain(palettes.light.ring);
  expect(svg).toContain(palettes.dark.ring);
});
