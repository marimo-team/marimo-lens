import { afterEach, beforeEach, expect, test, vi } from "vite-plus/test";

import type { LensTheme } from "@/ui/theme";

import { observeLensTheme } from "@/ui/theme";

let host: HTMLElement;
let themes: Array<LensTheme>;

beforeEach(() => {
  host = document.createElement("span");
  // jsdom resolves no system color, so the page's canvas is spelled out.
  host.style.color = "rgb(255, 255, 255)";
  document.body.append(host);
  themes = [];
});

afterEach(() => {
  document.body.replaceChildren();
  document.body.className = "";
  delete document.documentElement.dataset.theme;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

test("reports resolved theme changes and releases its document observer", async () => {
  const release = observeLensTheme(host, (theme) => themes.push(theme));
  expect(themes).toEqual(["light"]);
  document.body.classList.add("dragging");
  await Promise.resolve();
  expect(themes).toEqual(["light"]);
  document.documentElement.dataset.theme = "dark";
  await Promise.resolve();
  expect(themes).toEqual(["light", "dark"]);
  document.body.classList.add("dark");
  await Promise.resolve();
  expect(themes).toEqual(["light", "dark"]);
  release();
  document.documentElement.dataset.theme = "light";
  document.body.className = "";
  await Promise.resolve();
  expect(themes).toEqual(["light", "dark"]);
});

test("follows the color scheme the browser draws until the page names a theme", async () => {
  const prefersDark = new EventTarget();
  vi.stubGlobal("matchMedia", () => prefersDark);
  let canvas = "rgb(18, 18, 18)";
  const computed = window.getComputedStyle.bind(window);
  vi.spyOn(window, "getComputedStyle").mockImplementation((element) =>
    element === host
      ? Object.assign(document.createElement("i").style, { color: canvas })
      : computed(element),
  );
  const release = observeLensTheme(host, (theme) => themes.push(theme));
  expect(themes).toEqual(["dark"]);

  canvas = "rgb(255, 255, 255)";
  prefersDark.dispatchEvent(new Event("change"));
  expect(themes).toEqual(["dark", "light"]);

  canvas = "rgb(18, 18, 18)";
  prefersDark.dispatchEvent(new Event("change"));
  document.body.classList.add("light");
  await Promise.resolve();
  expect(themes).toEqual(["dark", "light", "dark", "light"]);
  release();
});
