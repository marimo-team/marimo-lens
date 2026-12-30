import type { captureOutputSnapshot } from "@marimo-lens/image-capture";
import type {
  AttentionActivityStartEvent,
  AttentionEvent,
  AttentionRevealEvent,
  ClientCommand,
  LensState,
  OutputCaptureCommand,
  Selection,
} from "@marimo-lens/protocol";
import type { Mock } from "vite-plus/test";

import { NO_AGENTS, WIDGET_TRANSPORT_VERSION } from "@marimo-lens/protocol";
import { act } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vite-plus/test";

import type { LensModel } from "@/anywidget/model";
import type {
  LensWidgetModel,
  OutputCaptureHandler,
  OutputCaptureView,
} from "@/anywidget/transport";
import type { LensDependencies } from "@/app/use-lens-controller";
import type { UiAction } from "@/selection/state";

import { LensProtocolClient } from "@/anywidget/client";
import { MarimoLensContent as Content } from "@/app/marimo-lens-content";
import { documentIdentity, documentPath } from "@/notebook/document-identity";
import { marimoSurface } from "@/notebook/marimo-surface";
import { NotebookDomAdapter } from "@/notebook/notebook-dom";
import { targetElement } from "@/selection/target-table";
import {
  chatFixture,
  codeCellFixture,
  deferred,
  readFixture,
  repliedFixture,
  selectionFixture,
} from "@/testing/fixtures";
import { NotebookDomTestProvider } from "@/testing/notebook-dom";
import { render } from "@/testing/render";

let lens: ReturnType<typeof render> | null = null;
let currentModel: LensModel;

type SelectionActions = ReturnType<LensDependencies["useSelectionActions"]>;

type ActionFactory = (dispatch: (action: UiAction) => void) => ReturnType<typeof actionsFor>;

let currentActionsFor: ActionFactory = actionsFor;
/** What each render passed to the selection actions. */
let actionInputs: Array<Parameters<LensDependencies["useSelectionActions"]>[0]> = [];
const captureOutput = vi.fn<typeof captureOutputSnapshot>();
const dependencies: LensDependencies = {
  captureOutputSnapshot: captureOutput,
  useLensModel: () => currentModel,
  useSelectionActions: (options) => {
    actionInputs.push(options);
    return currentActionsFor(options.dispatch);
  },
};

function MarimoLensContent() {
  return (
    <NotebookDomTestProvider>
      <Content dependencies={dependencies} />
    </NotebookDomTestProvider>
  );
}

function mountContentInDocument(ownerDocument: Document) {
  const content = () => (
    <NotebookDomTestProvider ownerDocument={ownerDocument}>
      <Content dependencies={dependencies} />
    </NotebookDomTestProvider>
  );
  const documentView = render(content(), ownerDocument);
  return { render: () => documentView.rerender(content()), unmount: documentView.unmount };
}

// These scenarios start from the dock's bar, as when the analyst left Lens open.
beforeEach(() => localStorage.setItem("marimo-lens:dock-expanded:v1", "true"));

afterEach(() => {
  localStorage.clear();
  lens = null;
  document.body.replaceChildren();
  vi.clearAllMocks();
  captureOutput.mockReset();
  currentActionsFor = actionsFor;
  actionInputs = [];
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function actionsFor(dispatch: (action: UiAction) => void) {
  return {
    beginSelection: vi.fn<SelectionActions["beginSelection"]>(),
    activateSelection: (selectionId: string) =>
      dispatch({ type: "selectionActivated", selectionId }),
    openNote: (selectionId: string) => dispatch({ type: "editNote", selectionId }),
    saveNote: vi.fn<SelectionActions["saveNote"]>(),
    deleteSelection: vi.fn<SelectionActions["deleteSelection"]>(),
    acknowledgeMark: vi.fn<SelectionActions["acknowledgeMark"]>(),
    reopenSelection: vi.fn<SelectionActions["reopenSelection"]>(),
    repositionSelection: vi.fn<SelectionActions["repositionSelection"]>(),
    invalidateSnapshotCapture: vi.fn<SelectionActions["invalidateSnapshotCapture"]>(),
  };
}

describe("marimo-lens content", () => {
  test("navigates transient Trail events and ignores stale cancellation", () => {
    vi.useFakeTimers();
    const trail = {
      id: "tour",
      steps: [
        {
          address: { kind: "cell" as const, cellId: "first" },
          label: "Question",
          message: "Start here.",
        },
        { address: { kind: "cell" as const, cellId: "second" }, label: "Answer" },
      ],
    };
    for (const id of ["first", "second"]) {
      target(`cell-${id}`, new DOMRect(20, 200, 500, 200));
    }
    const view = mount({ state: canonicalState({ revision: 0 }) });
    view.emit(reveal(trail));
    const next = button("Next trail step");
    expect(indicator()!.contains(next)).toBe(true);
    expect(indicator()!.dataset.targetLabel).toBe("first");
    expect(next.closest('[aria-hidden="true"]')).toBeNull();
    expect(button("Previous trail step").getAttribute("aria-disabled")).toBe("true");
    act(() => button("Previous trail step").click());
    expect(indicator()!.dataset.targetLabel).toBe("first");
    act(() => {
      vi.advanceTimersByTime(60_000);
    });
    expect(button("Next trail step")).not.toBeNull();
    act(() => next.click());
    expect(uiRoot().activeElement).toBe(next);
    expect(indicator()!.dataset.targetLabel).toBe("second");
    expect(document.getElementById("cell-second")?.scrollIntoView).toHaveBeenCalled();
    expect(button("Next trail step").getAttribute("aria-disabled")).toBe("true");
    act(() => next.click());
    expect(indicator()!.dataset.targetLabel).toBe("second");
    act(() => {
      button("Previous trail step").dispatchEvent(
        new KeyboardEvent("keydown", { key: "ArrowLeft", bubbles: true }),
      );
    });
    expect(button("Previous trail step").getAttribute("aria-disabled")).toBe("true");
    expect(indicator()!.dataset.targetLabel).toBe("first");
    act(() => button("End trail").click());
    expect(button("Next trail step")).toBeNull();
    view.emit(reveal({ ...trail, id: "fresh" }));
    view.emit(trailStop("tour"));
    expect(button("Next trail step")).not.toBeNull();
    view.emit(trailStop("fresh"));
    expect(button("Next trail step")).toBeNull();
    view.emit(reveal({ id: "held", steps: [trail.steps[0]] }));
    expect(button("Next trail step")).toBeNull();
    expect(button("Previous trail step")).toBeNull();
    expect(button("Dismiss reveal")).not.toBeNull();
    act(() => {
      vi.advanceTimersByTime(60_000);
    });
    expect(button("Dismiss reveal")).not.toBeNull();
    act(() => button("Dismiss reveal").click());
    expect(indicator()).toBeNull();
  });

  test("captures the exact canonical output for a reverse protocol request", async () => {
    const frames = controlledAnimationFrames();
    const release = vi.fn<() => void>();
    const output = document.createElement("div");
    output.id = "output-cell-1";
    output.getBoundingClientRect = () => new DOMRect(20, 20, 400, 240);
    Object.defineProperties(output, {
      scrollWidth: { configurable: true, value: 400 },
      scrollHeight: { configurable: true, value: 240 },
    });
    captureOutput.mockResolvedValue(availableCapture("image:capture-1"));
    const capture = mountCapture(release);
    expect(capture.view()).toEqual({
      documentId: documentIdentity(document),
      documentPath: document.location.pathname || "/",
    });
    const controller = new AbortController();
    const pending = capture(controller.signal);

    expect(captureOutput).not.toHaveBeenCalled();
    document.body.append(output);
    frames.flushNext();
    await expect(pending).resolves.toEqual({
      image: expect.objectContaining({ id: "image:capture-1" }),
      bytes: new Uint8Array([137, 80, 78, 71]),
    });
    expect(captureOutput).toHaveBeenCalledWith({
      imageId: "image:capture-1",
      output,
      marks: [],
      signal: controller.signal,
    });

    lens?.unmount();
    expect(release).toHaveBeenCalledOnce();
  });

  test("draws the open marks on a captured output in their authors' colors", async () => {
    const frames = controlledAnimationFrames();
    target("output-cell-1", new DOMRect(20, 20, 400, 240));
    target("output-cell-2", new DOMRect(20, 300, 400, 240));
    const request = selectionFixture();
    const agentMark = selectionFixture({
      id: "mark-2",
      label: "S2",
      target: { kind: "notebook", cellIds: ["cell-1"] },
      anchor: { kind: "rect", x: 0.4, y: 0.4, width: 0.5, height: 0.2 },
      author: { kind: "agent", name: "Copilot", color: "grass" },
    });
    const elsewhere = selectionFixture({
      id: "mark-3",
      label: "S3",
      target: { kind: "notebook", cellIds: ["cell-2"] },
      author: { kind: "agent", name: "Copilot", color: "grass" },
    });
    const otherView = selectionFixture({
      id: "mark-4",
      label: "S4",
      target: {
        kind: "notebook",
        cellIds: ["cell-1"],
        documentId: "other-document",
        documentPath: "/",
        viewKey: "costs",
      },
      author: { kind: "agent", name: "Copilot", color: "grass" },
    });
    captureOutput.mockResolvedValue(availableCapture("image:capture-1"));
    const capture = mountCapture(vi.fn<() => void>(), [request, agentMark, elsewhere, otherView]);

    const pending = capture();
    frames.flushNext();
    await pending;

    expect(captureOutput.mock.calls[0]?.[0].marks).toEqual([
      { anchor: request.anchor, marker: { label: "S1", color: "#0880ea" } },
      { anchor: agentMark.anchor, marker: { label: "S2", color: "#46a758" } },
    ]);
  });

  test("reports missing and failed output capture through stable protocol errors", async () => {
    const frames = controlledAnimationFrames();
    const capture = mountCapture();

    const missing = capture();
    frames.flushNext();
    await expect(missing).rejects.toMatchObject({ code: "output_unavailable" });

    target("output-cell-1", new DOMRect(20, 20, 400, 240));
    captureOutput.mockRejectedValue(new Error("Canvas rendering is unavailable"));

    const failed = capture();
    frames.flushNext();
    await expect(failed).rejects.toMatchObject({
      message: "Canvas rendering is unavailable",
    });
  });

  test("cancels the next-paint barrier when the active view unmounts", async () => {
    const frames = controlledAnimationFrames();
    const controller = new AbortController();
    const capture = mountCapture(() =>
      controller.abort(new DOMException("Lens view released", "AbortError")),
    );
    const pending = capture(controller.signal);

    lens?.unmount();

    expect(controller.signal.aborted).toBe(true);
    expect(frames.cancel).toHaveBeenCalledOnce();
    expect(captureOutput).not.toHaveBeenCalled();
    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
  });

  test("rejects a capture when the canonical output root changes", async () => {
    const frames = controlledAnimationFrames();
    const output = target("output-cell-1", new DOMRect(20, 20, 400, 240));
    const pending = deferred<Awaited<ReturnType<typeof captureOutputSnapshot>>>();
    captureOutput.mockImplementationOnce(() => pending.promise);
    const capture = mountCapture();

    const result = capture();
    await advanceToCapture(frames, 1);
    const replacement = document.createElement("div");
    replacement.id = "output-cell-1";
    replacement.getBoundingClientRect = () => new DOMRect(20, 20, 400, 240);
    await act(async () => {
      output.replaceWith(replacement);
      await Promise.resolve();
    });
    await act(async () => {
      pending.resolve(availableCapture("image:capture-1"));
      await expect(result).rejects.toMatchObject({ code: "capture_failed" });
    });
  });

  test("activates a detached selection and announces its unavailable output", async () => {
    const selection = selectionFixture();
    const activateSelection = vi.fn<SelectionActions["activateSelection"]>();
    currentActionsFor = (dispatch) => ({
      ...actionsFor(dispatch),
      activateSelection: (selectionId: string) => {
        activateSelection(selectionId);
        dispatch({ type: "selectionActivated", selectionId });
      },
    });
    mount({ state: canonicalState({ selections: [selection], current: null }) });

    await act(async () => {
      query<HTMLButtonElement>("[data-ml-list]")?.click();
      await Promise.resolve();
      await Promise.resolve();
    });
    const row = query<HTMLButtonElement>('[aria-label^="Show selection S1"]');
    act(() => row?.click());

    expect(activateSelection).toHaveBeenCalledWith(selection.id);
    expect(row?.getAttribute("aria-current")).toBe("true");
    expect(query("output[data-marimo-lens-status]")?.textContent).toBe(
      "S1 is now current for your agent. It is not on this page now.",
    );
  });

  test("shows an agent's mark from its dock row without making it current", async () => {
    const asked = selectionFixture();
    const mark = selectionFixture({
      id: "mark-1",
      label: "S2",
      note: "Central dips here.",
      author: { kind: "agent", name: "Claude", color: "crimson" },
      target: { kind: "notebook", cellIds: ["cell-1"] },
    });
    const activateSelection = vi.fn<SelectionActions["activateSelection"]>();
    currentActionsFor = (dispatch) => ({
      ...actionsFor(dispatch),
      activateSelection: (selectionId: string) => {
        activateSelection(selectionId);
        dispatch({ type: "selectionActivated", selectionId });
      },
    });
    mount({ state: canonicalState({ selections: [asked, mark], current: asked.id }) });

    await act(async () => {
      query<HTMLButtonElement>("[data-ml-list]")?.click();
      await Promise.resolve();
      await Promise.resolve();
    });
    act(() => query<HTMLButtonElement>('[aria-label^="Show mark S2 by Claude"]')?.click());

    expect(activateSelection).not.toHaveBeenCalled();
  });

  test("resolves targets with a selector that changes after mount", () => {
    target("summary", new DOMRect(20, 20, 400, 240));
    const selection = selectionFixture({
      target: domTarget("#summary"),
      snapshot: { status: "failed", capturedAt: "2026-07-14T12:00:00Z", error: "Unavailable." },
    });
    const view = mount({ state: canonicalState({ revision: 1, selections: [selection] }) });
    const marker = () => query(`[data-marimo-lens-selection-id="${selection.id}"]`);
    expect(marker()).toBeNull();

    view.update({ selector: "#summary" });
    expect(marker()).not.toBeNull();

    view.update({ selector: null });
    expect(marker()).toBeNull();
  });

  test("reveals a waiting selection once a new selector matches its target", () => {
    const summary = target("summary");
    const selection = selectionFixture({ target: domTarget("#summary") });
    const view = mount({ state: canonicalState({ selections: [selection] }) });
    view.emit(selectionReveal(selection));
    expect(indicator()).toBeNull();

    view.update({ selector: "#summary" });

    expect(summary.scrollIntoView).toHaveBeenCalledOnce();
    expect(indicator()?.dataset.targetLabel).toBe("S1");
  });

  test("routes a cell reveal and preserves dock state and focus", () => {
    vi.useFakeTimers();
    const cell = target("cell-BYtC", new DOMRect(20, 80, 400, 300));
    const outside = document.createElement("button");
    document.body.append(outside);
    const view = mount({ state: canonicalState({ revision: 7 }) });
    outside.focus();

    view.emit(
      reveal({
        id: "reveal-1",
        steps: [{ address: { kind: "cell", cellId: "BYtC" }, message: "Updated the aggregation." }],
        durationMs: 4000,
      }),
    );

    expect(query("[data-marimo-lens-dock]")?.getAttribute("data-expanded")).toBe("true");
    expect(cell.scrollIntoView).toHaveBeenCalledOnce();
    expect(new NotebookDomAdapter(document, marimoSurface).activeElement).toBe(outside);
    expect(query("[data-marimo-lens-target-attention-notice]")).toBeNull();
    expect(indicator()?.dataset.targetKind).toBe("cell");
    expect(indicator()?.dataset.targetLabel).toBe("BYtC");
    expect(query("[data-marimo-lens-target-attention-status]")?.textContent).toBe(
      "Revealed cell BYtC. Updated the aggregation.",
    );
  });

  test("reveals the selected projection when one cell backs two visible targets", () => {
    const rect = new DOMRect(20, 80, 400, 240);
    const first = target("projection-first", rect, { className: "lens-target" });
    first.dataset.marimoLensCellId = "cell-shared";
    const selected = target("projection-selected", new DOMRect(460, 80, 400, 240), {
      className: "lens-target",
    });
    for (const cellId of ["cell-shared", "cell-detail"]) {
      const producer = document.createElement("span");
      producer.dataset.marimoLensCellId = cellId;
      selected.append(producer);
    }
    const selection = selectionFixture({
      target: {
        ...domTarget("#projection-selected"),
        sources: [
          { cellId: "cell-detail", selector: null },
          { cellId: "cell-shared", selector: null },
        ],
        cellIds: ["cell-detail", "cell-shared"],
      },
    });
    const view = mount({
      state: canonicalState({ selections: [selection] }),
      selector: ".lens-target",
    });

    view.emit(selectionReveal(selection));

    expect(selected.scrollIntoView).toHaveBeenCalledOnce();
    expect(first.scrollIntoView).not.toHaveBeenCalled();
    expect(indicator()?.dataset.targetKind).toBe("selection");
    expect(indicator()?.dataset.targetLabel).toBe("S1");
  });

  test("preserves attention order while waiting for selection state", () => {
    target("authored-summary", new DOMRect(20, 80, 400, 240), { className: "lens-target" });
    target("cell-newer", new DOMRect(20, 360, 400, 240));
    const selection = selectionFixture({
      opening: "activity-authored",
      target: domTarget("#authored-summary"),
    });
    const view = mount({ state: canonicalState({ revision: 2 }), selector: ".lens-target" });

    view.emit(activity({ activityId: "activity-authored", address: selectionAddress(selection) }));
    view.emit(cellActivity("newer"));
    expect(indicator()).toBeNull();

    view.update({ state: canonicalState({ selections: [selection] }) });

    expect(indicator()?.dataset.targetKind).toBe("cell");
    expect(indicator()?.dataset.targetLabel).toBe("newer");
  });

  test("work that expired waiting for a selection revision never shows", () => {
    vi.useFakeTimers();
    const selection = selectionFixture({ opening: "e-old" });
    const view = mountHeldReveal(canonicalState({ revision: 2 }));
    view.emit(
      activity({ activityId: "e-old", address: selectionAddress(selection), durationMs: 300_000 }),
    );
    act(() => {
      vi.advanceTimersByTime(300_001);
    });
    view.update({ state: canonicalState({ selections: [selection] }) });
    expect(indicator()).toBeNull();
    expect(view.output.scrollIntoView).not.toHaveBeenCalled();
  });

  test("a late brief from the previous opening cannot show on the reopened selection", () => {
    const selection = selectionFixture({ opening: "e-new" });
    const view = mountHeldReveal(canonicalState({ selections: [selection] }));
    view.emit(activity({ activityId: "e-old", address: selectionAddress(selection) }));
    expect(indicator()).toBeNull();
  });

  test("preserves pending attention for each document", () => {
    const primaryFrame = document.createElement("iframe");
    const secondaryFrame = document.createElement("iframe");
    document.body.append(primaryFrame, secondaryFrame);
    const primaryDocument = primaryFrame.contentDocument!;
    const secondaryDocument = secondaryFrame.contentDocument!;
    expect(primaryDocument.location.pathname).toBe(secondaryDocument.location.pathname);
    const rect = new DOMRect(20, 80, 400, 240);
    target("primary-target", rect, { className: "lens-target", ownerDocument: primaryDocument });
    target("secondary-target", rect, {
      className: "lens-target",
      ownerDocument: secondaryDocument,
    });
    const primarySelection = selectionFixture({
      id: "selection-primary",
      opening: "activity-primary",
      label: "S1",
      target: domTarget("#primary-target", primaryDocument),
    });
    const secondarySelection = selectionFixture({
      id: "selection-secondary",
      opening: "activity-secondary",
      label: "S2",
      target: domTarget("#secondary-target", secondaryDocument),
    });
    const attention = eventStream<AttentionEvent>();
    currentModel = lensModel({
      state: canonicalState({ revision: 2 }),
      selector: ".lens-target",
      protocol: protocolClient({ onAttention: attention.subscribe }),
    });
    const primary = mountContentInDocument(primaryDocument);
    const secondary = mountContentInDocument(secondaryDocument);

    act(() => {
      attention.emit(
        activity({
          activityId: "activity-primary",
          address: selectionAddress(primarySelection),
        }),
      );
      attention.emit(
        activity({
          activityId: "activity-secondary",
          address: selectionAddress(secondarySelection),
        }),
      );
    });
    expect(indicator(primaryDocument)).toBeNull();
    expect(indicator(secondaryDocument)).toBeNull();

    currentModel = {
      ...currentModel,
      state: canonicalState({
        selections: [primarySelection, secondarySelection],
        current: secondarySelection.id,
      }),
    };
    primary.render();
    secondary.render();

    expect(indicator(primaryDocument)?.dataset.targetLabel).toBe("S1");
    expect(query("[data-marimo-lens-target-attention-notice]", primaryDocument)).toBeNull();
    expect(indicator(secondaryDocument)?.dataset.targetLabel).toBe("S2");
    primary.unmount();
    secondary.unmount();
  });

  test.each([
    { name: "stops showing a target whose output disappears", configured: false, removed: true },
    { name: "shows a configured target from the first render", configured: true, removed: false },
  ])("$name", async ({ configured, removed }) => {
    vi.useFakeTimers();
    const output = target(configured ? "summary" : "output-cell-1", new DOMRect(20, 20, 400, 240));
    const selection = selectionFixture({
      target: configured ? domTarget("#summary") : selectionFixture().target,
      snapshot: { status: "pending" },
    });
    mount({
      state: canonicalState({ revision: 1, selections: [selection] }),
      selector: configured ? "#summary" : null,
    });
    if (removed) {
      // The next layout frame finds the output gone.
      await act(async () => {
        output.remove();
        await Promise.resolve();
        vi.advanceTimersToNextFrame();
      });
    }

    // Capture settlement reads the target table of the render it runs after.
    const shown = actionInputs.map(({ targets }) => targetElement(targets, selection.id) !== null);
    expect(shown[0]).toBe(true);
    expect(shown.at(-1)).toBe(!removed);
    expect(query(`[data-marimo-lens-selection-id="${selection.id}"]`) !== null).toBe(!removed);
  });

  test("shows a receipt below its cell's output with its label, note, and summary", () => {
    const net = target("output-cell-net", new DOMRect(20, 100, 400, 60));
    const receipt = repliedFixture({ receipt: { cellId: "cell-net" } });
    mount({ state: canonicalState({ revision: 4 }), requests: [receipt] });

    expect(net.nextElementSibling).toBe(cellHost("cell-net"));
    expect(cellHosts()).toHaveLength(1);
    const card = inHost("cell-net", "[data-marimo-lens-receipt]");
    expect(card?.querySelector("[data-marimo-lens-chip]")?.textContent).toBe("S1");
    expect(card?.textContent).toContain(receipt.note);
    act(() => inHost<HTMLButtonElement>("cell-net", "[data-marimo-lens-receipt-toggle]")?.click());
    expect(card?.querySelector("[data-marimo-lens-request-summary]")?.textContent).toBe(
      receipt.summary,
    );
  });
  test("asks about the request a reply undid on its receipt, and answers through the kernel", async () => {
    target("output-cell-1");
    const send = vi.fn<LensWidgetModel["send"]>();
    const protocol = protocolClient({ send });
    protocol.start();
    const undone = readFixture({
      id: "selection-0",
      label: "S0",
      code: {
        lost: "all",
        lostBy: {
          kind: "request",
          request: "selection-1",
          label: "S1",
          at: "2026-07-23T08:00:00Z",
        },
      },
      question: { about: "undone" },
    });
    const undoing = repliedFixture({
      undid: [{ request: "selection-0", label: "S0", author: "Ana" }],
    });
    mount({ state: canonicalState({ revision: 4 }), requests: [undone, undoing], protocol });
    const toggle = inHost<HTMLButtonElement>("cell-1", "[data-marimo-lens-receipt-toggle]");
    expect(toggle?.textContent).toBe("S1Align this labelUndid S0");
    act(() => toggle?.click());
    expect(inHost("cell-1", "[data-marimo-lens-question] p")?.textContent).toBe(
      "S0's change was undone by S1. Is S0 still wanted?",
    );
    const answer = inHost<HTMLButtonElement>("cell-1", '[data-marimo-lens-answer="withdrawn"]');
    act(() => answer?.focus());
    act(() => answer?.click());

    expect(sentCommands(send)).toMatchObject([
      {
        type: "standing.set",
        payload: { requestId: undone.id, opening: undone.opening, standing: "withdrawn" },
      },
    ]);
    // The question leaves at once, its focus goes to the receipt, and the reply stays unread.
    expect(inHost("cell-1", "[data-marimo-lens-question]")).toBeNull();
    expect(cellHost("cell-1")?.shadowRoot?.activeElement).toBe(toggle);
    expect(inHost("cell-1", "[data-marimo-lens-receipt-leaving]")).toBeNull();

    // A kernel that never answers puts the question back.
    await act(async () => {
      protocol.dispose();
      await Promise.resolve();
    });
    expect(inHost("cell-1", "[data-marimo-lens-question]")).not.toBeNull();
  });

  test("shows a chat reply without a place in the sheet alone", () => {
    target("output-cell-1");
    const {
      label: _label,
      receipt: _receipt,
      ...chat
    } = repliedFixture({
      id: "chat-1",
      channel: "chat",
      note: "Why is Central low?",
      summary: "Central excludes refunds, so it reads low.",
    });
    mount({ state: canonicalState({ revision: 4 }), requests: [repliedFixture(), chat] });

    expect(cellHosts().map((host) => host.dataset.marimoLensCellHost)).toEqual(["cell-1"]);
    expect(query("[data-ml-list]")?.getAttribute("aria-label")).toBe("Requests, 2 replied");

    click("[data-ml-list]");
    click('[data-marimo-lens-request-id="chat-1"] [data-marimo-lens-row-target]');
    expect(query("[data-marimo-lens-request-summary]")?.textContent).toBe(
      "Central excludes refunds, so it reads low.",
    );
  });

  test("takes a receipt's row to the receipt at its output, expanded and focused, and closes the sheet", () => {
    target("output-cell-1");
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
      new DOMRect(20, 300, 400, 60),
    );
    const scrollIntoView = vi.fn<HTMLElement["scrollIntoView"]>();
    vi.stubGlobal("scrollIntoViewCalls", scrollIntoView);
    Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
      configurable: true,
      value: scrollIntoView,
    });
    try {
      mount({ state: canonicalState({ revision: 4 }), requests: [repliedFixture()] });
      click("[data-ml-list]");

      click('[aria-label^="Show the reply to S1 at its output"]');

      expect(scrollIntoView).toHaveBeenCalledOnce();
      expect(query("[data-marimo-lens-requests]")).toBeNull();
      const toggle = inHost("cell-1", "[data-marimo-lens-receipt-toggle]");
      expect(toggle?.getAttribute("aria-expanded")).toBe("true");
      expect(cellHost("cell-1")?.shadowRoot?.activeElement).toBe(toggle);
    } finally {
      // SAFETY: the test defined scrollIntoView on the prototype above, which jsdom leaves out.
      delete (HTMLElement.prototype as { scrollIntoView?: unknown }).scrollIntoView;
    }
  });

  test("keeps the reply and Mark read in the sheet while the page does not show the receipt", () => {
    const send = vi.fn<LensWidgetModel["send"]>();
    const protocol = protocolClient({ send });
    protocol.start();
    const receipt = repliedFixture({ summary: "Aligned the label." });
    mount({ state: canonicalState({ revision: 4 }), requests: [receipt], protocol });
    click("[data-ml-list]");

    expect(query('[aria-label^="Show the reply to S1"]')).toBeNull();
    click("[data-marimo-lens-row-target]");
    expect(query("[data-marimo-lens-request-summary]")?.textContent).toBe("Aligned the label.");
    click("[data-marimo-lens-mark-read]");

    expect(sentCommands(send)).toMatchObject([
      { type: "request.read", payload: { opening: receipt.opening } },
    ]);
    protocol.dispose();
  });

  test("leads a DOM target's receipt row to the card beside that target", () => {
    const report = target("report");
    report.setAttribute("data-marimo-lens-cell-id", "cell-1");
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
      new DOMRect(20, 300, 400, 60),
    );
    const receipt = repliedFixture({
      receipt: {
        target: {
          kind: "dom",
          cellIds: ["cell-1"],
          sources: [{ cellId: "cell-1", selector: null }],
          documentId: documentIdentity(document),
          documentPath: documentPath(document),
          domSelector: "#report",
        },
      },
    });
    mount({
      state: canonicalState({ revision: 4 }),
      requests: [receipt],
      selector: "#report",
    });
    const host = document.querySelector('[data-marimo-lens-receipt-host="target"]');
    expect(host?.previousElementSibling).toBe(report);
    expect(host?.hasAttribute("data-marimo-lens-cell-host")).toBe(false);
    click("[data-ml-list]");

    expect(query('[aria-label^="Show the reply to S1 at its target"]')).not.toBeNull();
  });
  test("keeps the receipts of one cell together, oldest first", () => {
    target("output-cell-1");
    const first = repliedFixture();
    const second = repliedFixture({
      id: "selection-2",
      label: "S2",
      resolvedAt: "2026-07-23T09:00:00Z",
    });
    mount({ state: canonicalState({ revision: 4 }), requests: [second, first] });

    expect(cellHosts()).toHaveLength(1);
    expect(
      [
        ...cellHost("cell-1")!.shadowRoot!.querySelectorAll<HTMLElement>(
          "[data-marimo-lens-receipt]",
        ),
      ].map((card) => card.dataset.marimoLensReceipt),
    ).toEqual([first.opening, second.opening]);
  });

  test("records Mark read on a receipt through the kernel and folds it away", async () => {
    vi.useFakeTimers();
    target("output-cell-1");
    const send = vi.fn<LensWidgetModel["send"]>();
    const protocol = protocolClient({ send });
    protocol.start();
    const receipt = repliedFixture();
    mount({ state: canonicalState({ revision: 4 }), requests: [receipt], protocol });

    act(() => inHost<HTMLButtonElement>("cell-1", "[data-marimo-lens-receipt-toggle]")?.click());
    act(() => inHost<HTMLButtonElement>("cell-1", "[data-marimo-lens-mark-read]")?.click());

    expect(sentCommands(send)).toMatchObject([
      {
        type: "request.read",
        payload: { opening: receipt.opening },
      },
    ]);
    expect(inHost("cell-1", "[data-marimo-lens-receipt-leaving]")).not.toBeNull();
    await act(async () => {
      vi.advanceTimersByTime(200);
      await Promise.resolve();
    });
    expect(cellHost("cell-1")).toBeNull();

    // A kernel that never answers puts the receipt back where it was.
    await act(async () => {
      protocol.dispose();
      await Promise.resolve();
    });
    expect(inHost("cell-1", "[data-marimo-lens-receipt]")).not.toBeNull();
  });
  test("shows a code request's receipt below the code, above the cell's output", () => {
    const { cell, editor } = codeCellFixture("rates", "rate = 0.07");
    const output = target("output-rates");
    cell.append(output);

    mount({
      state: canonicalState({ revision: 4 }),
      requests: [repliedFixture({ receipt: { cellId: "rates", at: "code" } })],
    });

    const host = cellHost("rates")!;
    expect(host.previousElementSibling).toBe(editor.parentElement!.parentElement);
    expect(host.compareDocumentPosition(output) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  test("shares receipt output lookups and reattaches when output or editor nodes change", async () => {
    vi.useFakeTimers();
    const cell = codeCellFixture("rates", "rate = 0.07").cell;
    cell.firstElementChild!.remove();
    const output = target("output-rates");
    cell.append(output);
    const lookup = vi.spyOn(document, "getElementById");
    try {
      mount({
        state: canonicalState({ revision: 4 }),
        requests: [
          repliedFixture({ receipt: { cellId: "rates" } }),
          repliedFixture({ id: "code", receipt: { cellId: "rates", at: "code" } }),
        ],
      });
      expect(cellHosts()).toHaveLength(2);
      expect(lookup.mock.calls.filter(([id]) => id === "output-rates")).toHaveLength(1);
      await advanceFrame(() => {});
      lookup.mockClear();
      await advanceFrame(() => window.dispatchEvent(new Event("scroll")));
      expect(lookup.mock.calls.filter(([id]) => id === "output-rates")).toHaveLength(0);

      const replacement = document.createElement("div");
      replacement.id = output.id;
      await advanceFrame(() => output.replaceWith(replacement));
      expect(replacement.nextElementSibling).toBe(cellHost("rates"));

      const { cell: anotherCell, editor } = codeCellFixture("other", "rate = 0.08");
      const block = editor.parentElement!.parentElement!;
      await advanceFrame(() => {
        cell.prepend(block);
        anotherCell.remove();
      });
      expect(block.nextElementSibling).toBe(cellHost("rates"));
      await advanceFrame(() => block.remove());
      expect(cellHosts()).toHaveLength(2);
      expect(replacement.nextElementSibling).toBe(cellHost("rates"));
    } finally {
      lookup.mockRestore();
    }
  });

  test("keeps the sheet open on Now while its last request moves to Earlier", () => {
    const protocol = protocolClient();
    protocol.start();
    mount({
      state: canonicalState({ revision: 4 }),
      requests: [repliedFixture({ receipt: undefined })],
      protocol,
    });
    click("[data-ml-list]");
    const read = query<HTMLButtonElement>("[data-marimo-lens-mark-read]");
    act(() => read?.focus());

    act(() => read?.click());

    expect(query("[data-marimo-lens-requests]")).not.toBeNull();
    expect(query('[data-marimo-lens-tab="now"]')?.getAttribute("aria-selected")).toBe("true");
    expect(query<HTMLButtonElement>('[data-marimo-lens-tab="earlier"]')?.disabled).toBe(false);
    // The row leaves with the button that had focus.
    expect(uiRoot().activeElement).toBe(query('[data-marimo-lens-tab="now"]'));
  });

  test("announces a reply that arrives while the view is open", () => {
    const view = mount({
      state: canonicalState({ revision: 4 }),
      requests: [repliedFixture({ id: "selection-0", label: "S9" })],
    });
    expect(receiptStatus()).toBe("");

    view.update({
      requests: [
        repliedFixture({ id: "selection-0", label: "S9" }),
        repliedFixture({ summary: "Updated the chart." }),
      ],
    });

    expect(receiptStatus()).toBe("Reply to S1. Updated the chart.");
  });

  test("announces the earlier requests an arriving reply undid", () => {
    const view = mount({ state: canonicalState({ revision: 4 }) });

    view.update({
      requests: [
        repliedFixture({
          summary: "Restored all sales.",
          undid: [{ request: "selection-0", label: "S0", author: "Ana" }],
        }),
      ],
    });

    expect(receiptStatus()).toBe("Reply to S1. Restored all sales. This undid S0 from Ana.");
  });

  test("a chat request without a cell shows Working in its row until the work expires", () => {
    vi.useFakeTimers();
    const request = chatFixture();
    const view = mount({ requests: [request] });
    click("[data-ml-list]");
    view.emit(activity({ activityId: request.opening, durationMs: 300_000 }));
    expect(query("[data-marimo-lens-request-row] [data-marimo-lens-status]")?.textContent).toBe(
      "Working",
    );
    expect(indicator()).toBeNull();
    act(() => {
      vi.advanceTimersByTime(300_000);
    });
    expect(query("[data-marimo-lens-request-row] [data-marimo-lens-status]")).toBeNull();
  });

  test("Working identifies an opening while a reveal shows", () => {
    const request = chatFixture();
    target("cell-first");
    const view = mount({ requests: [request] });
    view.emit(tour());
    view.emit(
      activity({ activityId: request.opening, address: { kind: "cell", cellId: "first" } }),
    );
    expect(indicator()?.dataset.kind).toBe("reveal");
    click("[data-ml-list]");
    expect(query("[data-marimo-lens-request-row] [data-marimo-lens-status]")?.textContent).toBe(
      "Working",
    );
    view.update({ requests: [chatFixture({ opening: "e-new" })] });
    expect(query("[data-marimo-lens-request-row] [data-marimo-lens-status]")).toBeNull();
  });

  test("a row says Working while an agent's activity shows on its request", () => {
    target("output-cell-1");
    const selection = selectionFixture({ opening: "activity-1" });
    const view = mount({
      state: canonicalState({ selections: [selection] }),
      agents: {
        ...NO_AGENTS,
        messaging: true,
        deliveries: { [selection.id]: { state: "sent", agent: "Claude Code" } },
      },
    });
    click("[data-ml-list]");
    const caption = () => query("[data-marimo-lens-row-time]")?.firstElementChild?.textContent;
    expect(caption()).toBe("Sent to Claude Code");

    view.emit({
      protocol: "marimo-lens.event",
      version: WIDGET_TRANSPORT_VERSION,
      type: "attention.activity.start",
      payload: {
        activityId: "activity-1",
        address: {
          kind: "selection",
          selectionId: selection.id,
          revision: 3,
          label: selection.label,
          target: selection.target,
        },
        durationMs: 300_000,
      },
    });
    expect(caption()).toBe("Working");
    expect(query("[data-marimo-lens-row-target]")?.getAttribute("aria-label")).toMatch(
      /, working$/,
    );

    view.emit({
      protocol: "marimo-lens.event",
      version: WIDGET_TRANSPORT_VERSION,
      type: "attention.activity.stop",
      payload: { activityId: "activity-1" },
    });
    expect(caption()).toBe("Sent to Claude Code");
  });

  test("announces a delivery that fails after the note is saved", () => {
    target("output-cell-1");
    const selection = selectionFixture();
    const agents = { ...NO_AGENTS, messaging: true };
    const view = mount({ state: canonicalState({ selections: [selection] }), agents });
    act(() =>
      actionInputs.at(-1)!.dispatch({
        type: "noteSaveSucceeded",
        selectionId: selection.id,
        label: "S1",
      }),
    );
    const status = "output[data-marimo-lens-status]";
    expect(query(status)?.textContent).toBe("S1 waits for an agent.");

    view.update({
      agents: {
        ...agents,
        deliveries: { [selection.id]: { state: "failed", agent: "Claude Code" } },
      },
    });
    expect(query(status)?.textContent).toBe(
      "S1 could not reach Claude Code. It waits for an agent.",
    );
  });

  test("the record footer names the file once the notebook is saved", () => {
    const view = mount({ requests: [readFixture()], record: { keeps: "notebook", path: null } });
    click("[data-ml-list]");
    const footer = query<HTMLElement>("[data-marimo-lens-record]");
    expect(footer?.textContent).toContain("Save this notebook so Lens can write its record.");
    expect(footer?.querySelector("button")?.textContent).toBe("Stop writing");
    view.update({ record: { keeps: "notebook", path: "__marimo__/lens/sales.py.jsonl" } });
    expect(footer?.textContent).toContain("Recorded in __marimo__/lens/sales.py.jsonl");
  });

  test("stops writing after saying what that means, and keeps focus in the footer", async () => {
    const send = vi.fn<LensWidgetModel["send"]>();
    const protocol = protocolClient({ send });
    protocol.start();
    const view = mount({ requests: [readFixture()], protocol });
    click("[data-ml-list]");
    const footer = query<HTMLElement>("[data-marimo-lens-record]");
    expect(footer?.textContent).toContain("Recorded in __marimo__/lens/sales.py.jsonl");
    const [ask, stop] = footer!.querySelectorAll("button");
    expect(ask.textContent).toBe("Stop writing");
    expect(stop.parentElement?.hidden).toBe(true);

    act(() => ask.click());
    expect(sentCommands(send)).toEqual([]);
    expect(stop.parentElement?.hidden).toBe(false);
    act(() => stop.click());
    expect(sentCommands(send)).toMatchObject([{ type: "record.stop", payload: {} }]);

    view.update({ record: { keeps: "session" } });
    expect(footer?.textContent).toBe(
      "These requests stay in this session and end with the kernel.",
    );
    expect(uiRoot().activeElement).toBe(footer);
    await act(async () => protocol.dispose());
  });

  test("keeps a receipt in place while the analyst selects", () => {
    const output = target("output-cell-1");
    mount({ state: canonicalState({ revision: 4 }), requests: [repliedFixture()] });
    const host = cellHost("cell-1");

    click("[data-ml-select]");

    expect(output.nextElementSibling).toBe(host);
    expect(inHost("cell-1", "[data-marimo-lens-receipt]")).not.toBeNull();
  });

  test.each([
    { name: "completed activity", kind: "activity", owned: true },
    { name: "another document", kind: "reveal", owned: false },
  ] as const)(
    "ignores attention that arrives after its selection left for $name",
    ({ kind, owned }) => {
      vi.useFakeTimers();
      const selection = owned
        ? selectionFixture()
        : selectionFixture({
            target: { ...selectionFixture().target, viewKey: "another-view" },
          });
      const view = mountHeldReveal(canonicalState({ selections: [selection] }), "output-cell-1");
      view.update({ state: canonicalState({ revision: 4 }) });
      view.emit(
        kind === "activity"
          ? activity({ address: selectionAddress(selection), activityId: "completed-activity" })
          : selectionReveal(selection),
      );
      act(() => {
        vi.advanceTimersByTime(1000);
      });
      expect(view.output.scrollIntoView).not.toHaveBeenCalled();
      expect(indicator()).toBeNull();
    },
  );
  test("reveals a selection that resolve() closed in the same update as the reveal", () => {
    const selection = selectionFixture();
    const view = mountHeldReveal(canonicalState({ selections: [selection] }), "output-cell-1");

    view.set({ state: canonicalState({ revision: 4 }) });
    act(() => {
      view.attention.emit(selectionReveal(selection));
      lens?.root.render(<MarimoLensContent />);
    });

    expect(view.output.scrollIntoView).toHaveBeenCalledOnce();
    expect(indicator()?.dataset.targetLabel).toBe("S1");
  });
  test("a later cell activity waits for a reveal of a closed selection to expire", () => {
    vi.useFakeTimers();
    const selection = selectionFixture();
    const view = mountHeldReveal(canonicalState({ revision: 4 }), "output-cell-later");
    view.emit(selectionReveal(selection));

    view.set({ state: canonicalState({ revision: 5 }) });
    act(() => {
      view.attention.emit(cellActivity("cell-later"));
      lens?.root.render(<MarimoLensContent />);
    });

    expect(indicator()).toBeNull();
    act(() => {
      vi.advanceTimersByTime(4200);
    });
    expect(indicator()?.dataset.targetKind).toBe("cell");
    expect(indicator()?.dataset.targetLabel).toBe("cell-later");
  });

  test("moves focus from a resolved selection to the current fallback", async () => {
    const frames = queuedFrames();
    const first = selectionFixture();
    const second = selectionFixture({ id: "selection-2", label: "S2" });
    const view = mount({ state: canonicalState({ selections: [first, second] }) });
    await openRequests();
    act(() =>
      query<HTMLButtonElement>(`[data-marimo-lens-selection-focus="${first.id}"]`)?.focus(),
    );

    view.set({ state: canonicalState({ revision: 4, selections: [second] }) });
    await act(async () => {
      lens?.root.render(<MarimoLensContent />);
      await Promise.resolve();
      await Promise.resolve();
    });
    await act(async () => {
      frames.flush();
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(new NotebookDomAdapter(document, marimoSurface).activeElement).toBe(
      query(`[data-marimo-lens-selection-focus="${second.id}"]`),
    );
  });

  test("moves focus from a resolved marker to the collapsed dock while a reveal plays", () => {
    const frames = queuedFrames();
    const selection = selectionFixture();
    const cellId = selection.target.cellIds[0];
    const output = document.createElement("div");
    let outputTop = 20;
    output.id = `output-${cellId}`;
    output.getBoundingClientRect = () => new DOMRect(20, outputTop, 400, 240);
    output.scrollIntoView = vi.fn<HTMLElement["scrollIntoView"]>(() => {
      outputTop = 300;
    });
    Object.defineProperties(output, {
      scrollWidth: { configurable: true, value: 400 },
      scrollHeight: { configurable: true, value: 240 },
    });
    document.body.append(output);
    const view = mount({ state: canonicalState({ selections: [selection] }) });
    act(() => query<HTMLButtonElement>('[aria-label="Collapse Lens"]')?.click());
    act(() => frames.flush());
    act(() =>
      query<HTMLButtonElement>(`[data-marimo-lens-selection-id="${selection.id}"]`)?.focus(),
    );
    view.emit(
      reveal({
        id: "reveal-1",
        steps: [{ address: { kind: "cell", cellId }, message: "Showing the completed output." }],
        durationMs: 4000,
      }),
    );

    view.update({ state: canonicalState({ revision: 4 }) });
    act(() => frames.flush());

    expect(
      query("[data-marimo-lens-target-attention], [data-marimo-lens-target-attention-notice]"),
    ).not.toBeNull();
    expect(new NotebookDomAdapter(document, marimoSurface).activeElement).toBe(
      query("[data-ml-dock-tab]"),
    );
  });

  test("preserves focus outside the resolved selection", () => {
    const unrelated = document.createElement("button");
    document.body.append(unrelated);
    const view = mount({ state: canonicalState({ selections: [selectionFixture()] }) });
    unrelated.focus();

    view.update({ state: canonicalState({ revision: 4 }) });

    expect(new NotebookDomAdapter(document, marimoSurface).activeElement).toBe(unrelated);
  });

  test("keeps focus on a trail control when the step's caption moves into the dock", () => {
    vi.useFakeTimers();
    target("cell-first", new DOMRect(20, 200, 500, 200));
    // A cell taller than the viewport keeps its top above the gutter.
    target("cell-second", new DOMRect(20, -400, 500, 2000));
    const view = mount({ state: canonicalState({ revision: 0 }) });
    view.emit(tour());
    click('[aria-label="Next trail step"]');
    expect(uiRoot().activeElement?.getAttribute("aria-label")).toBe("Next trail step");
    act(() => {
      vi.advanceTimersByTime(2100);
    });
    expect(query("[data-marimo-lens-target-attention-notice]")).not.toBeNull();
    expect(uiRoot().activeElement?.getAttribute("aria-label")).toBe("Next trail step");
  });

  test("returns focus to the dock when a timed trail ends under a focused control", () => {
    vi.useFakeTimers();
    for (const id of ["first", "second"]) {
      target(`cell-${id}`, new DOMRect(20, 200, 500, 200));
    }
    const view = mount({ state: canonicalState({ revision: 0 }) });
    view.emit(tour(3000));
    click('[aria-label="Next trail step"]');
    expect(uiRoot().activeElement?.getAttribute("aria-label")).toBe("Next trail step");
    act(() => {
      vi.advanceTimersByTime(4000);
    });
    expect(query('[aria-label="Next trail step"]')).toBeNull();
    act(() => {
      vi.advanceTimersByTime(50);
    });
    expect(uiRoot().activeElement?.matches("[data-ml-select]")).toBe(true);
  });

  test("ends the note when its selection closes, and opens none when the selection returns", () => {
    target("output-cell-1", new DOMRect(0, 0, 400, 240));
    const withSelection = canonicalState({ selections: [selectionFixture()] });
    const view = mount({ state: withSelection });
    click('[data-marimo-lens-selection-id="selection-1"]');
    expect(query("[data-marimo-lens-note-editor]")).not.toBeNull();

    view.update({ state: canonicalState({ revision: 4 }) });
    expect(query("[data-marimo-lens-note-editor]")).toBeNull();
    expect(query<HTMLButtonElement>("[data-ml-select]")?.disabled).toBe(false);

    view.update({ state: { ...withSelection, revision: 5 } });
    expect(query("[data-marimo-lens-note-editor]")).toBeNull();
  });

  test("keeps a saved selection when its note is cancelled", () => {
    target("output-cell-1", new DOMRect(0, 0, 400, 240));
    const selection = selectionFixture();
    const deleteSelection = vi.fn<SelectionActions["deleteSelection"]>();
    currentActionsFor = (dispatch) => ({ ...actionsFor(dispatch), deleteSelection });
    mount({ state: canonicalState({ selections: [selection] }) });
    click('[data-marimo-lens-selection-id="selection-1"]');
    expect(query('[aria-label="Remove selection S1"]')).not.toBeNull();

    const cancel = [...uiRoot().querySelectorAll<HTMLButtonElement>("dialog button")].find(
      (button) => button.textContent === "Cancel",
    );
    act(() => cancel?.click());

    expect(deleteSelection).not.toHaveBeenCalled();
    expect(query("[data-marimo-lens-note-editor]")).toBeNull();
  });
  test("keeps the requests sheet closed after its final row disappears", () => {
    const selection = selectionFixture();
    const view = mount({ state: canonicalState({ selections: [selection] }) });
    click("[data-ml-list]");
    expect(query("[data-marimo-lens-requests]")).not.toBeNull();

    view.update({ state: canonicalState({ revision: 4 }) });
    view.update({ state: canonicalState({ revision: 5, selections: [selection] }) });

    expect(query("[data-marimo-lens-requests]")).toBeNull();
  });

  test("offers pairing before the first selection and explains manual delivery", async () => {
    const view = mount({ agents: { ...NO_AGENTS, pair: "Pair with notebook nb-1" } });
    await openRequests();

    expect(query("[data-marimo-lens-pair-copy]")?.textContent).toBe("Copy agent prompt");
    expect(query("[data-marimo-lens-agents-notice]")?.textContent).toContain(
      "Ask your agent to “address my Lens selection.”",
    );
    view.update({ agents: NO_AGENTS });
    expect(query("[data-marimo-lens-requests]")).toBeNull();
  });

  test("opens on Now when every request is in Earlier", async () => {
    mount({ requests: [readFixture()] });

    const toggle = query<HTMLButtonElement>('[aria-label="Requests, 1 earlier"]');
    await act(async () => toggle?.click());
    expect(query('[data-marimo-lens-tab="now"]')?.getAttribute("aria-selected")).toBe("true");
    expect(query("[data-marimo-lens-now-empty]")).not.toBeNull();
  });

  test("closes the requests sheet on a press outside Lens", () => {
    mount({ state: canonicalState({ selections: [selectionFixture()] }) });
    click("[data-ml-list]");
    expect(query("[data-marimo-lens-requests]")).not.toBeNull();

    act(() => {
      document.body.dispatchEvent(
        new PointerEvent("pointerdown", { bubbles: true, composed: true, button: 0 }),
      );
    });

    expect(query("[data-marimo-lens-requests]")).toBeNull();
  });
});

type CanonicalStateOptions = {
  revision?: number;
  selections?: Array<Selection>;
  current?: string | null;
};

function canonicalState({
  revision = 3,
  selections = [],
  current = selections[0]?.id ?? null,
}: CanonicalStateOptions = {}): LensState {
  return {
    revision,
    nextLabel: `S${selections.length + 1}`,
    currentSelectionId: current,
    selections,
  };
}

function lensModel(overrides: Partial<LensModel> = {}): LensModel {
  return {
    state: canonicalState(),
    requests: [],
    record: { keeps: "notebook", path: "__marimo__/lens/sales.py.jsonl" },
    css: "",
    cellNames: {},
    agents: NO_AGENTS,
    selector: null,
    protocol: protocolClient(),
    ...overrides,
  };
}

/**
 * Render Lens with a model whose protocol delivers the returned attention
 * stream. `set` replaces model fields for a render the caller performs inside
 * its own `act`.
 */
function mount(initial: Partial<LensModel> = {}) {
  const attention = eventStream<AttentionEvent>();
  const protocol = initial.protocol ?? protocolClient();
  vi.spyOn(protocol, "onAttention").mockImplementation(attention.subscribe);
  currentModel = lensModel({ ...initial, protocol });
  const set = (next: Partial<LensModel>) => {
    currentModel = { ...currentModel, ...next };
  };
  const mounted = render(<MarimoLensContent />);
  lens = mounted;
  const rerender = () => mounted.rerender(<MarimoLensContent />);
  return {
    attention,
    render: rerender,
    set,
    update: (next: Partial<LensModel>) => {
      set(next);
      rerender();
    },
    emit: (event: AttentionEvent) => act(() => attention.emit(event)),
  };
}

/** Mount a Lens beside the output that a held reveal scrolls to. */
function mountHeldReveal(state: LensState, outputId = "output-cell-1") {
  const output = target(outputId);
  return { ...mount({ state }), output };
}

function mountCapture(
  release: () => void = vi.fn<() => void>(),
  selections: Array<Selection> = [],
) {
  let handler: OutputCaptureHandler | undefined;
  let view: OutputCaptureView | undefined;
  mount({
    state: canonicalState({ revision: 7, selections, current: null }),
    protocol: protocolClient({
      onOutputCapture: vi.fn<LensProtocolClient["onOutputCapture"]>(
        (nextView: OutputCaptureView, next: OutputCaptureHandler) => {
          view = nextView;
          handler = next;
          return release;
        },
      ),
    }),
  });
  const capture = (signal = new AbortController().signal) => {
    if (!handler) {
      throw new Error("Expected output capture handler registration");
    }
    return handler(outputCaptureCommand(), signal);
  };
  return Object.assign(capture, { view: () => view?.() });
}

type TargetOptions = { className?: string; ownerDocument?: Document };

function target(
  id: string,
  rect = new DOMRect(20, 300, 400, 240),
  { className, ownerDocument = document }: TargetOptions = {},
): HTMLElement {
  const element = ownerDocument.createElement("section");
  element.id = id;
  if (className) {
    element.className = className;
  }
  element.getBoundingClientRect = () => rect;
  element.scrollIntoView = vi.fn<HTMLElement["scrollIntoView"]>();
  ownerDocument.body.append(element);
  return element;
}

function domTarget(
  domSelector: string,
  ownerDocument = document,
): Extract<Selection["target"], { kind: "dom" }> {
  return {
    kind: "dom",
    sources: [],
    cellIds: [],
    documentId: documentIdentity(ownerDocument),
    documentPath: ownerDocument.location.pathname || "/",
    domSelector,
  };
}

const eventEnvelope = { protocol: "marimo-lens.event", version: WIDGET_TRANSPORT_VERSION } as const;

function reveal(payload: AttentionRevealEvent["payload"]): AttentionEvent {
  return { ...eventEnvelope, type: "attention.reveal", payload };
}

function activity(payload: AttentionActivityStartEvent["payload"]): AttentionEvent {
  return { ...eventEnvelope, type: "attention.activity.start", payload };
}

function trailStop(trailId: string): AttentionEvent {
  return { ...eventEnvelope, type: "attention.trail.stop", payload: { trailId } };
}

function selectionAddress({ id, label, target }: Selection) {
  return { kind: "selection" as const, selectionId: id, revision: 3, label, target };
}

function selectionReveal(selection: Selection): AttentionEvent {
  return reveal({
    id: "reveal-1",
    steps: [{ address: selectionAddress(selection) }],
    durationMs: 4000,
  });
}

function cellActivity(cellId: string): AttentionEvent {
  return activity({ activityId: "activity-cell", address: { kind: "cell", cellId } });
}

function tour(durationMs?: number): AttentionEvent {
  const payload: AttentionRevealEvent["payload"] = {
    id: "tour",
    steps: [
      { address: { kind: "cell", cellId: "first" }, label: "Question" },
      { address: { kind: "cell", cellId: "second" }, label: "Answer" },
    ],
  };
  if (durationMs !== undefined) {
    payload.durationMs = durationMs;
  }
  return reveal(payload);
}

function eventStream<Event>() {
  const listeners = new Set<(event: Event) => void>();
  return {
    subscribe: (listener: (event: Event) => void) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    emit: (event: Event) => {
      for (const listener of listeners) {
        listener(event);
      }
    },
  };
}

type ProtocolOverrides = {
  onAttention?: LensProtocolClient["onAttention"];
  onOutputCapture?: LensProtocolClient["onOutputCapture"];
  send?: LensWidgetModel["send"];
};

function protocolClient(overrides: ProtocolOverrides = {}): LensProtocolClient {
  const model: LensWidgetModel = {
    get: () => canonicalState({ revision: 0 }),
    on: vi.fn<LensWidgetModel["on"]>(),
    off: vi.fn<LensWidgetModel["off"]>(),
    send: overrides.send ?? vi.fn<LensWidgetModel["send"]>(),
  };
  const protocol = new LensProtocolClient(model, window);
  vi.spyOn(protocol, "onAttention").mockImplementation(
    overrides.onAttention ?? (() => () => undefined),
  );
  vi.spyOn(protocol, "onOutputCapture").mockImplementation(
    overrides.onOutputCapture ?? (() => () => undefined),
  );
  return protocol;
}

function outputCaptureCommand(): OutputCaptureCommand {
  return {
    protocol: "marimo-lens.command",
    version: WIDGET_TRANSPORT_VERSION,
    requestId: "capture-1",
    type: "output.capture",
    payload: { viewId: "view-1", outputCellId: "cell-1" },
  };
}

function controlledAnimationFrames() {
  const callbacks = new Map<number, FrameRequestCallback>();
  let nextId = 1;
  vi.stubGlobal(
    "requestAnimationFrame",
    vi.fn<typeof requestAnimationFrame>((callback: FrameRequestCallback) => {
      const id = nextId++;
      callbacks.set(id, callback);
      return id;
    }),
  );
  const cancel = vi.fn<typeof cancelAnimationFrame>((id: number) => callbacks.delete(id));
  vi.stubGlobal("cancelAnimationFrame", cancel);
  return {
    cancel,
    flushNext() {
      const entry = callbacks.entries().next().value;
      if (!entry) {
        throw new Error("No animation frame is pending");
      }
      const [id, callback] = entry;
      callbacks.delete(id);
      callback(0);
    },
  };
}

function queuedFrames() {
  const frames: Array<FrameRequestCallback> = [];
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    frames.push(callback);
    return frames.length;
  });
  return {
    flush: () => {
      for (const callback of frames.splice(0)) {
        callback(0);
      }
    },
  };
}

function availableCapture(imageId: string): Awaited<ReturnType<typeof captureOutputSnapshot>> {
  return {
    metadata: {
      status: "available",
      id: imageId,
      mediaType: "image/png",
      width: 400,
      height: 240,
      sha256: "a".repeat(64),
      capturedAt: "2026-07-18T10:01:00Z",
    },
    bytes: new Uint8Array([137, 80, 78, 71]),
  };
}

async function advanceFrame(change: () => void): Promise<void> {
  await act(async () => {
    change();
    await Promise.resolve();
    vi.advanceTimersToNextFrame();
  });
}

async function advanceToCapture(
  frames: ReturnType<typeof controlledAnimationFrames>,
  callCount: number,
): Promise<void> {
  for (let index = 0; index < 10 && captureOutput.mock.calls.length < callCount; index += 1) {
    frames.flushNext();
    await Promise.resolve();
  }
  expect(captureOutput).toHaveBeenCalledTimes(callCount);
}

async function openRequests() {
  await act(async () => {
    query<HTMLButtonElement>("[data-ml-list]")?.click();
    await Promise.resolve();
    await Promise.resolve();
  });
}

function click(selector: string) {
  act(() => query<HTMLButtonElement>(selector)?.click());
}

function query<E extends Element = HTMLElement>(selector: string, ownerDocument = document) {
  return uiRoot(ownerDocument).querySelector<E>(selector);
}

function indicator(ownerDocument = document) {
  return query("[data-marimo-lens-target-attention]", ownerDocument);
}

function cellHosts() {
  return [...document.querySelectorAll<HTMLElement>("[data-marimo-lens-cell-host]")];
}

function cellHost(cellId: string) {
  return document.querySelector<HTMLElement>(`[data-marimo-lens-cell-host="${cellId}"]`);
}

function inHost<E extends Element = HTMLElement>(cellId: string, selector: string) {
  return cellHost(cellId)?.shadowRoot?.querySelector<E>(selector) ?? null;
}

/** The commands a started protocol client sent through its model. */
function sentCommands(send: Mock<LensWidgetModel["send"]>): Array<ClientCommand> {
  return send.mock.calls.flatMap(([message]) =>
    message.protocol === "marimo-lens.command" ? [message] : [],
  );
}

function uiRoot(ownerDocument = document) {
  return ownerDocument.querySelector("[data-marimo-lens-portal]")?.shadowRoot ?? ownerDocument;
}

function button(label: string) {
  return query<HTMLButtonElement>(`[aria-label="${label}"]`)!;
}

function receiptStatus() {
  return query("[data-marimo-lens-receipt-status]")?.textContent;
}
