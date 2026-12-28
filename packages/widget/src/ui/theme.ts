import { createContext, useContext } from "react";

export type LensTheme = "light" | "dark";

export const LensThemeContext = createContext<LensTheme>("light");

export function useLensTheme(): LensTheme {
  return useContext(LensThemeContext);
}

const DARK_THEME =
  '.dark, .dark-mode, [data-theme="dark"], [data-mode="dark"], [data-vscode-theme-kind="vscode-dark"], [data-vscode-theme-kind="vscode-high-contrast"]';
const LIGHT_THEME =
  '.light, .light-mode, [data-theme="light"], [data-mode="light"], [data-vscode-theme-kind="vscode-light"], [data-vscode-theme-kind="vscode-high-contrast-light"]';

/**
 * The style of the element that `observeLensTheme` watches. The browser
 * resolves `Canvas` with the color scheme the page uses there, whether a
 * `color-scheme` rule, a meta tag, or the person's preference decides it.
 */
export const PAGE_CANVAS = { color: "Canvas" } as const;

/**
 * Report the theme of the page around `host`: the one its root or body names,
 * or the color scheme the browser draws it in when they name none.
 */
export function observeLensTheme(host: HTMLElement, onChange: (theme: LensTheme) => void) {
  const { ownerDocument } = host;
  const view = ownerDocument.defaultView;
  if (!view) {
    throw new Error("Lens theme observation requires a browser window");
  }
  const elements = [ownerDocument.documentElement, ownerDocument.body];
  const names = (theme: string) => elements.some((element) => element.matches(theme));
  let previous: LensTheme | undefined;
  const update = () => {
    const dark = names(DARK_THEME) || (!names(LIGHT_THEME) && drawnDark(view, host));
    const theme = dark ? "dark" : "light";
    if (theme === previous) {
      return;
    }
    previous = theme;
    onChange(theme);
  };
  const observer = new view.MutationObserver(update);
  for (const element of elements) {
    observer.observe(element, {
      attributes: true,
      attributeFilter: ["class", "style", "data-theme", "data-mode", "data-vscode-theme-kind"],
    });
  }
  const preference = view.matchMedia("(prefers-color-scheme: dark)");
  preference.addEventListener("change", update);
  update();
  return () => {
    observer.disconnect();
    preference.removeEventListener("change", update);
  };
}

/** Whether the browser's own page color at `host` is a dark one. */
function drawnDark(view: Window, host: HTMLElement): boolean {
  const channels = view.getComputedStyle(host).color.match(/\d+/g)?.slice(0, 3).map(Number) ?? [];
  return channels.length === 3 && channels.every((channel) => channel < 128);
}
