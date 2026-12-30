import type { ReactNode } from "react";
import type { Root } from "react-dom/client";

import { StrictMode, useLayoutEffect } from "react";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, test, vi } from "vite-plus/test";

import { LensViewOwner } from "@/app/lens-view-owner";
import { viewIdentity } from "@/notebook/document-identity";
import { NotebookDomAdapter } from "@/notebook/notebook-dom";
import { useNotebookDom } from "@/notebook/notebook-dom-context";
import { pageSurface } from "@/notebook/page-surface";
import { LensPortal } from "@/ui/components/lens-portal";

const roots = new Set<Root>();

afterEach(() => {
  for (const root of roots) {
    act(() => root.unmount());
  }
  roots.clear();
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

describe("Lens view ownership", () => {
  test("warns on duplicate views, transfers ownership, and releases it after teardown", async () => {
    const warning = vi.spyOn(console, "warn").mockImplementation(() => {});
    const first = renderView("first");
    const second = renderView("second");
    const third = renderView("third");

    expect(activeViews()).toEqual(["first"]);
    expect(warning).toHaveBeenCalledTimes(2);
    expect(warning).toHaveBeenCalledWith(expect.stringContaining("marimo_lens.connect()"));

    await unmountAsync(first);
    expect(activeViews()).toEqual(["second"]);

    await unmountAsync(second);
    expect(activeViews()).toEqual(["third"]);

    await unmountAsync(third);
    renderView("next");
    expect(activeViews()).toEqual(["next"]);
  });

  test("gives the dock back to a Lens whose cell reruns above another Lens", async () => {
    vi.spyOn(console, "warn").mockImplementation(() => {});
    const recorded = renderView("recorded", document, [], "lens-recorded");
    renderView("plain", document, [], "lens-plain");
    const plainContainer = document.body.lastElementChild!;

    await unmountAsync(recorded);
    expect(activeViews()).toEqual(["plain"]);
    renderView("rerun", document, [], "lens-rerun", plainContainer);

    expect(activeViews()).toEqual(["rerun"]);
  });

  test("keeps another view of the owning Lens quiet", () => {
    const warning = vi.spyOn(console, "warn").mockImplementation(() => {});
    renderView("notebook", document, [], "lens-1");
    renderView("preview", document, [], "lens-1");

    expect(activeViews()).toEqual(["notebook"]);
    expect(warning).not.toHaveBeenCalled();

    renderView("other", document, [], "lens-2");
    expect(warning).toHaveBeenCalledOnce();
  });

  test("views released in the same teardown never take ownership on the way out", async () => {
    vi.spyOn(console, "warn").mockImplementation(() => {});
    const mounted: Array<string> = [];
    const first = renderView("first", document, mounted);
    const second = renderView("second", document, mounted);

    // A cleared output tears down all of its Lens views in one task.
    await act(async () => {
      first.unmount();
      second.unmount();
    });
    roots.delete(first);
    roots.delete(second);

    expect(mounted).toEqual(["first"]);
    expect(activeViews()).toEqual([]);
  });

  test("keeps the document's notebook targets through an ownership handoff and remount", async () => {
    const notebook = iframeDocument();
    notebook.body.innerHTML =
      '<marimo-island><span></span></marimo-island><div id="output-sales"></div>';
    const anchor = notebook.querySelector("marimo-island > span")!;
    const output = notebook.getElementById("output-sales")!;
    output.getBoundingClientRect = () => new DOMRect(0, 0, 320, 180);

    const island = renderView("notebook", notebook, [], "lens", anchor, <ReportTarget />);
    const page = renderView("preview", notebook, [], "lens", undefined, <ReportTarget />);
    expect(activeViews(notebook)).toEqual(["notebook"]);
    expect(notebook.querySelector("output")?.textContent).toBe("sales");

    await unmountAsync(island);
    expect(activeViews(notebook)).toEqual(["preview"]);
    expect(notebook.querySelector("output")?.textContent).toBe("sales");

    await unmountAsync(page);
    expect(activeViews(notebook)).toEqual([]);
    renderView("page", notebook, [], "lens", undefined, <ReportTarget />);
    expect(notebook.querySelector("output")?.textContent).toBe("sales");
  });

  test("names the owning view's keys for its document and hands them over with ownership", async () => {
    vi.spyOn(console, "warn").mockImplementation(() => {});
    const report = renderView("report", document, [], "lens", undefined, undefined, {
      "data-marimo-lens-view": "report",
      "data-marimo-lens-source": "sales.py",
    });
    const dashboard = renderView("dashboard", document, [], "lens", undefined, undefined, {
      "data-marimo-lens-view": "dashboard",
    });
    expect(viewIdentity(document)).toEqual({
      viewKey: "report",
      sourceKey: "sales.py",
      hostPage: true,
    });

    await unmountAsync(report);
    expect(activeViews()).toEqual(["dashboard"]);
    expect(viewIdentity(document)).toEqual({ viewKey: "dashboard", hostPage: true });

    await unmountAsync(dashboard);
    expect(viewIdentity(document)).toEqual({});
  });

  test("owns views independently in separate documents", () => {
    const secondaryDocument = iframeDocument();
    renderView("primary", document);
    renderView("secondary", secondaryDocument);

    expect(activeViews(document)).toEqual(["primary"]);
    expect(activeViews(secondaryDocument)).toEqual(["secondary"]);
  });

  test("owns the portal surface and stylesheet through host-document teardown", () => {
    const secondaryDocument = iframeDocument();
    const container = secondaryDocument.createElement("div");
    secondaryDocument.body.append(container);
    const root = createRoot(container);
    roots.add(root);

    act(() =>
      root.render(
        <LensViewOwner>
          <LensPortal css=".marimo_lens { color: blue; }">
            <span data-secondary-lens>Lens</span>
          </LensPortal>
        </LensViewOwner>,
      ),
    );

    expect(document.querySelector("[data-secondary-lens]")).toBeNull();
    const shadow = secondaryDocument.querySelector("[data-marimo-lens-portal]")!.shadowRoot!;
    expect(shadow.querySelector("[data-secondary-lens]")?.textContent).toBe("Lens");
    expect(shadow.ownerDocument).toBe(secondaryDocument);
    expect(shadow.querySelector("style")?.textContent).toBe(".marimo_lens { color: blue; }");
    expect(shadow.querySelector(".marimo_lens")).toBe(
      shadow.querySelector("[data-marimo-lens-root]"),
    );

    unmount(root);
    expect(shadow.host.isConnected).toBe(false);
    expect(secondaryDocument.getElementById("marimo-lens-global-styles")).toBeNull();
  });

  test("keeps the page from bouncing at its scroll ends while the portal is mounted", () => {
    const container = document.createElement("div");
    document.body.append(container);
    const root = createRoot(container);
    roots.add(root);
    const bounce = overscroll();

    act(() =>
      root.render(
        <LensViewOwner>
          <LensPortal css="">
            <span>Lens</span>
          </LensPortal>
        </LensViewOwner>,
      ),
    );
    expect(overscroll()).toBe("none");

    unmount(root);
    expect(overscroll()).toBe(bounce);
  });

  test("registers its owning output across an open shadow root", () => {
    const output = document.createElement("div");
    output.dataset.marimoLensOutputCellId = "lens-cell";
    const dom = new NotebookDomAdapter(document, pageSurface);
    output.getBoundingClientRect = () => new DOMRect(0, 0, 320, 180);
    const widget = document.createElement("marimo-anywidget");
    const shadow = widget.attachShadow({ mode: "open" });
    const container = document.createElement("div");
    shadow.append(container);
    output.append(widget);
    document.body.append(output);
    const root = createRoot(container);
    roots.add(root);

    act(() =>
      root.render(
        <LensViewOwner>
          <span>Lens</span>
        </LensViewOwner>,
      ),
    );

    expect(dom.getOutputCell("lens-cell")).toBeNull();

    act(() => root.unmount());
    roots.delete(root);
    expect(dom.getOutputCell("lens-cell")).toMatchObject({
      id: "lens-cell",
      element: output,
    });
  });
});

function renderView(
  label: string,
  ownerDocument = document,
  mounted: Array<string> = [],
  lensId?: string,
  before?: Element,
  children?: ReactNode,
  attributes: Record<string, string> = {},
): Root {
  const container = ownerDocument.createElement("div");
  for (const [name, value] of Object.entries(attributes)) {
    container.setAttribute(name, value);
  }
  (before?.parentElement ?? ownerDocument.body).insertBefore(container, before ?? null);
  const root = createRoot(container);
  roots.add(root);
  act(() =>
    root.render(
      <StrictMode>
        <LensViewOwner lensId={lensId}>
          <ActiveView label={label} mounted={mounted} />
          {children}
        </LensViewOwner>
      </StrictMode>,
    ),
  );
  return root;
}

function ReportTarget() {
  const dom = useNotebookDom();
  return <output>{dom.getOutputCell("sales")?.id ?? "Unavailable"}</output>;
}

function ActiveView({ label, mounted }: { label: string; mounted: Array<string> }) {
  useLayoutEffect(() => {
    if (!mounted.includes(label)) {
      mounted.push(label);
    }
  }, [label, mounted]);
  return <span data-active-lens-view>{label}</span>;
}

function unmount(root: Root): void {
  act(() => root.unmount());
  roots.delete(root);
}

async function unmountAsync(root: Root): Promise<void> {
  await act(async () => root.unmount());
  roots.delete(root);
}

function activeViews(ownerDocument = document): Array<string> {
  return [...ownerDocument.querySelectorAll("[data-active-lens-view]")].map(
    (element) => element.textContent ?? "",
  );
}

function iframeDocument(): Document {
  const frame = document.createElement("iframe");
  document.body.append(frame);
  return frame.contentDocument!;
}

function overscroll() {
  return getComputedStyle(document.documentElement).overscrollBehaviorY;
}
