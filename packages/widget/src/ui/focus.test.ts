import { afterEach, beforeEach, describe, expect, test, vi } from "vite-plus/test";

import { marimoSurface } from "@/notebook/marimo-surface";
import { NotebookDomAdapter } from "@/notebook/notebook-dom";
import { focusDock, focusSelectionOrDock } from "@/ui/focus";

let dom: NotebookDomAdapter;

beforeEach(() => {
  dom = new NotebookDomAdapter(document, marimoSurface);
  vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => {
    callback(0);
    return 1;
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  document.body.replaceChildren();
});

describe("focus restoration", () => {
  test("returns to the marker when it remains mounted", () => {
    const dock = document.createElement("button");
    dock.setAttribute("data-ml-select", "");
    const marker = document.createElement("button");
    marker.setAttribute("data-marimo-lens-selection-id", "selection-1");
    document.body.append(dock, marker);

    focusSelectionOrDock(dom, "selection-1");

    expect(document.activeElement).toBe(marker);
  });

  test("returns to the stable Select control after removal", () => {
    const container = document.createElement("aside");
    container.setAttribute("data-marimo-lens-dock", "");
    const dock = document.createElement("button");
    dock.setAttribute("data-ml-select", "");
    container.append(dock);
    document.body.append(container);

    focusDock(dom);

    expect(document.activeElement).toBe(dock);
  });

  test("does not let a stale frame target a later Lens instance", () => {
    let scheduled: FrameRequestCallback | undefined;
    vi.mocked(window.requestAnimationFrame).mockImplementation((callback) => {
      scheduled = callback;
      return 1;
    });

    focusDock(dom);
    const container = document.createElement("aside");
    container.setAttribute("data-marimo-lens-dock", "");
    const laterDock = document.createElement("button");
    laterDock.setAttribute("data-ml-select", "");
    container.append(laterDock);
    document.body.append(container);
    scheduled?.(0);

    expect(document.activeElement).not.toBe(laterDock);
  });

  test("does not let stale selection focus target a replacement marker", () => {
    let scheduled: FrameRequestCallback | undefined;
    vi.mocked(window.requestAnimationFrame).mockImplementation((callback) => {
      scheduled = callback;
      return 1;
    });
    const original = document.createElement("button");
    original.setAttribute("data-marimo-lens-selection-id", "selection-1");
    document.body.append(original);

    focusSelectionOrDock(dom, "selection-1");
    original.remove();
    const replacement = document.createElement("button");
    replacement.setAttribute("data-marimo-lens-selection-id", "selection-1");
    document.body.append(replacement);
    scheduled?.(0);

    expect(document.activeElement).not.toBe(replacement);
  });

  test.each([
    {
      dock: "collapsed",
      fallback: "its tab",
      controls: '<button disabled></button><button data-ml-dock-tab id="fallback"></button>',
    },
    {
      dock: "expanded",
      fallback: "its first enabled control",
      controls: '<button disabled></button><button id="fallback"></button><button></button>',
    },
  ])("returns to $fallback of the $dock dock after a selection disappears", ({ controls }) => {
    const dock = document.createElement("aside");
    dock.setAttribute("data-marimo-lens-dock", "");
    dock.innerHTML = controls;
    document.body.append(dock);

    focusSelectionOrDock(dom, "selection-1");

    expect(document.activeElement).toBe(document.getElementById("fallback"));
  });

  test("restores focus inside the mounted notebook document", () => {
    const frame = document.createElement("iframe");
    document.body.append(frame);
    const secondaryDocument = frame.contentDocument!;
    const primary = document.createElement("button");
    primary.setAttribute("data-marimo-lens-selection-id", "selection-1");
    document.body.append(primary);
    const secondary = secondaryDocument.createElement("button");
    secondary.setAttribute("data-marimo-lens-selection-id", "selection-1");
    secondary.focus = vi.fn<HTMLElement["focus"]>();
    secondaryDocument.body.append(secondary);
    vi.spyOn(frame.contentWindow!, "requestAnimationFrame").mockImplementation((callback) => {
      callback(0);
      return 1;
    });

    focusSelectionOrDock(new NotebookDomAdapter(secondaryDocument, marimoSurface), "selection-1");

    expect(secondary.focus).toHaveBeenCalledOnce();
    expect(document.activeElement).not.toBe(primary);
  });
});
