import type { ReactElement } from "react";

import { initWasm, Resvg } from "@resvg/resvg-wasm";
import { mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { cloneElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import satori from "satori";

import type { Theme } from "./theme.ts";

import { Favicon, Square } from "./icons.tsx";
import { HorizontalLockup, VerticalLockup } from "./lockups.tsx";
import { Mark } from "./mark.tsx";
import { CARD, SocialCard } from "./social-card.tsx";
import { Wordmark } from "./wordmark.tsx";

// Writes every logo and the social card to dist/images, as the site and the
// READMEs link them. Each PNG holds four pixels for one of its SVG's.

const images = new URL("images/", import.meta.url);
const asset = (specifier: string) => readFile(fileURLToPath(import.meta.resolve(specifier)));

const logos = {
  "lockup-horizontal": <HorizontalLockup width={560} />,
  "lockup-vertical": <VerticalLockup width={400} />,
  mark: <Mark width={256} />,
  square: <Square width={256} />,
  wordmark: <Wordmark width={480} />,
};
const themes: Array<Theme> = ["light", "dark"];

const png = (svg: string, zoom: number) =>
  new Resvg(svg, { fitTo: { mode: "zoom", value: zoom } }).render().asPng();
const write = (name: string, data: string | Uint8Array) =>
  writeFile(new URL(`marimo-lens-${name}`, images), data);

async function writeLogo(name: string, logo: ReactElement) {
  const svg = renderToStaticMarkup(logo);
  await Promise.all([write(`${name}.svg`, svg), write(`${name}.png`, png(svg, 4))]);
}

async function writeCard(name: string, card: ReactElement) {
  const [rubik, ptSans] = await Promise.all([
    asset("@fontsource/rubik/files/rubik-latin-500-normal.woff"),
    asset("@fontsource/pt-sans/files/pt-sans-latin-700-normal.woff"),
  ]);
  const svg = await satori(card, {
    ...CARD,
    fonts: [
      { name: "Rubik", data: rubik, weight: 500 },
      { name: "PT Sans", data: ptSans, weight: 700 },
    ],
  });
  await write(`${name}.png`, png(svg, 2));
}

await rm(images, { force: true, recursive: true });
await mkdir(images, { recursive: true });
await initWasm(await asset("@resvg/resvg-wasm/index_bg.wasm"));
await Promise.all([
  ...themes.flatMap((theme) =>
    Object.entries(logos).map(([name, logo]) =>
      writeLogo(`${name}-${theme}`, cloneElement(logo, { theme })),
    ),
  ),
  writeLogo("favicon", <Favicon width={32} />),
  writeCard(
    "og",
    <SocialCard title={"Let your agent see\nwhat you see."} />,
  ),
]);
