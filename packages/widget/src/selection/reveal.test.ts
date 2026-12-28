import { afterEach, describe, expect, test, vi } from "vite-plus/test";

import { marimoSurface } from "@/notebook/marimo-surface";
import { NotebookDomAdapter } from "@/notebook/notebook-dom";
import { revealSelection } from "@/selection/reveal";
import { selectionFixture } from "@/testing/fixtures";

afterEach(() => {
  document.body.replaceChildren();
  vi.unstubAllGlobals();
});

describe("selection reveal", () => {
  test("scrolls an offscreen output and leaves a visible output in place", () => {
    const scrollIntoView = vi.fn<HTMLElement["scrollIntoView"]>();
    const output = setupOutput(new DOMRect(0, 1200, 400, 200), scrollIntoView);
    const selection = selectionFixture();
    const dom = new NotebookDomAdapter(document, marimoSurface);

    expect(revealSelection(dom, selection, "smooth")).toBe(true);
    expect(scrollIntoView).toHaveBeenCalledWith({
      block: "center",
      inline: "nearest",
      behavior: "smooth",
    });

    output.getBoundingClientRect = () => new DOMRect(0, 100, 400, 200);
    expect(revealSelection(dom, selection, "smooth")).toBe(false);
    expect(scrollIntoView).toHaveBeenCalledTimes(1);
  });

  test("uses immediate scrolling for keyboard and reduced-motion activation", () => {
    const scrollIntoView = vi.fn<HTMLElement["scrollIntoView"]>();
    setupOutput(new DOMRect(0, 1200, 400, 200), scrollIntoView);
    const selection = selectionFixture();
    const dom = new NotebookDomAdapter(document, marimoSurface);

    revealSelection(dom, selection, "instant");
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    revealSelection(dom, selection, "smooth");

    expect(scrollIntoView).toHaveBeenNthCalledWith(1, {
      block: "center",
      inline: "nearest",
      behavior: "auto",
    });
    expect(scrollIntoView).toHaveBeenNthCalledWith(2, {
      block: "center",
      inline: "nearest",
      behavior: "auto",
    });
  });

  test("scrolls a window-visible output hidden behind marimo chrome", () => {
    const scrollIntoView = vi.fn<HTMLElement["scrollIntoView"]>();
    const output = setupOutput(new DOMRect(50, 100, 300, 200), scrollIntoView);
    const app = document.createElement("main");
    app.id = "App";
    app.getBoundingClientRect = () => new DOMRect(320, 0, 900, 680);
    const host = document.createElement("span");
    app.append(output, host);
    document.body.append(app);
    const dom = new NotebookDomAdapter(document, marimoSurface);
    const release = dom.registerHost(host);

    expect(revealSelection(dom, selectionFixture(), "smooth")).toBe(true);
    expect(scrollIntoView).toHaveBeenCalledWith({
      block: "center",
      inline: "nearest",
      behavior: "smooth",
    });
    release();
  });
});

function setupOutput(rect: DOMRect, scrollIntoView: HTMLElement["scrollIntoView"]): HTMLElement {
  const output = document.createElement("div");
  output.id = "output-cell-1";
  output.getBoundingClientRect = () => rect;
  output.scrollIntoView = scrollIntoView;
  document.body.append(output);
  return output;
}
