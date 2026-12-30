import type { AnyModel } from "@anywidget/types";
import type { CaptureResult } from "@marimo-lens/image-capture";
import type {
  LensRequest,
  LensResponse,
  LensState,
  Selection,
  SelectionTarget,
  TargetSelector,
} from "@marimo-lens/protocol";

import { ANALYST, WIDGET_TRANSPORT_VERSION } from "@marimo-lens/protocol";
import { act, StrictMode, useLayoutEffect, useMemo, useReducer } from "react";
import { afterEach, describe, expect, test, vi } from "vite-plus/test";

import type { SelectionSnapshotCapture } from "@/selection/selection-capture";
import type { UiAction, UiState } from "@/selection/state";

import { LensProtocolClient } from "@/anywidget/client";
import { documentIdentity } from "@/notebook/document-identity";
import { marimoSurface } from "@/notebook/marimo-surface";
import { NotebookDomAdapter } from "@/notebook/notebook-dom";
import { targetFromElement } from "@/notebook/selection-target";
import { useSelectionActions } from "@/selection/selection-actions";
import { INITIAL_UI_STATE, uiReducer } from "@/selection/state";
import {
  deferred,
  interruptedFixture,
  outputFixture,
  readFixture,
  selectionFixture,
} from "@/testing/fixtures";
import { render } from "@/testing/render";

type Actions = ReturnType<typeof useSelectionActions>;
const NOTEBOOK_TARGET: SelectionTarget = {
  kind: "notebook",
  cellIds: ["cell-1"],
  documentId: documentIdentity(document),
  documentPath: "/",
};

const captureSnapshot = vi.fn<SelectionSnapshotCapture>();
const NO_SELECTIONS: Array<Selection> = [];
const NONE_AVAILABLE = new Set<string>();
let view: ReturnType<typeof render> | null = null;
let actions: Actions | null = null;
let latestUi: UiState | null = null;
let dispatchUi: ((action: UiAction) => void) | null = null;

afterEach(() => {
  view = null;
  actions = null;
  latestUi = null;
  dispatchUi = null;
  document.body.replaceChildren();
  captureSnapshot.mockReset();
  vi.unstubAllGlobals();
});

describe("selection mutations", () => {
  test("rejects a same-cell symbolic target change during capture", async () => {
    const { output, capture, stateRef } = setup();
    output.id = "revenue";
    output.dataset.marimoLensCellId = "cell-1";
    output.dataset.marimoLensSelector = "summary.revenue";
    const target = targetFromElement(output, "[data-marimo-lens-cell-id]", marimoSurface)!.target;
    act(() => actions?.beginSelection(target, output, { kind: "point", x: 0.4, y: 0.5 }, output));
    await flush();
    output.dataset.marimoLensSelector = "summary.cost";
    capture.resolve(availableCapture());
    await flush();
    await send();
    expect(stateRef.current.selections[0]?.snapshot.status).toBe("failed");
  });

  test("sends a drawing once, with its note and image", async () => {
    const { output, capture, stateRef, protocol } = setup();

    act(() => beginPointSelection(output));
    expect(latestUi?.workflow).toEqual({
      mode: "editingNote",
      selectionId: "selection-fixed",
      motion: "animate",
    });
    expect(latestUi?.drawings[0]).toMatchObject({ label: "S1", note: "" });
    capture.resolve(availableCapture());
    await flush();
    expect(protocol.putSelection).not.toHaveBeenCalled();

    await send("Check March");
    expect(protocol.createSelection.mock.calls).toEqual([
      [
        expect.objectContaining({
          label: "S1",
          note: "Check March",
          snapshot: expect.objectContaining({ status: "available" }),
        }),
        0,
        new Uint8Array([137, 80, 78, 71]),
      ],
    ]);
    expect(protocol.putSelection).toHaveBeenCalledOnce();
    expect(stateRef.current.currentSelectionId).toBe("selection-fixed");
    expect(latestUi?.drawings).toEqual([]);
  });

  test("adds the image to a selection sent before its capture finished", async () => {
    const { output, capture, stateRef, protocol } = setup();

    act(() => beginPointSelection(output));
    await send("Check March");
    expect(stateRef.current.selections[0]).toMatchObject({
      note: "Check March",
      snapshot: { status: "pending" },
    });

    capture.resolve(availableCapture());
    await flush();
    expect(protocol.putSelection.mock.calls[1]).toMatchObject([
      { note: "Check March", snapshot: { status: "available" } },
      "replace",
      1,
      new Uint8Array([137, 80, 78, 71]),
    ]);
  });

  test("captures again when the kernel gives a drawing another label than its image shows", async () => {
    const { output, stateRef } = setup();
    captureSnapshot.mockResolvedValue(availableCapture());
    act(() => beginPointSelection(output));
    await flush();
    stateRef.current = { ...stateRef.current, revision: 1, nextLabel: "S4" };

    await send();
    await flush();

    expect(captureSnapshot.mock.calls.map(([job]) => job.marker.label)).toEqual(["S1", "S4"]);
    expect(stateRef.current.selections[0]?.label).toBe("S4");
  });

  test("keeps a text-ready selection when initial capture fails", async () => {
    const { output, stateRef, protocol } = setup();
    captureSnapshot.mockResolvedValue(failedCapture());

    act(() => beginPointSelection(output));
    await flush();
    await send();

    expect(stateRef.current.selections[0]).toMatchObject({
      note: "",
      snapshot: { status: "failed" },
    });
    expect(protocol.putSelection.mock.calls.map(([, imageAction]) => imageAction)).toEqual([
      "clear",
    ]);
  });

  test("does not persist or announce an iframe-originated capture cancellation", async () => {
    const { output, stateRef, protocol } = setup();
    const frame = document.createElement("iframe");
    document.body.append(frame);
    const frameWindow = frame.contentWindow?.self;
    if (!frameWindow) {
      throw new Error("Iframe window must be available");
    }
    captureSnapshot.mockRejectedValue(
      new frameWindow.DOMException("Frame capture canceled", "AbortError"),
    );

    act(() => beginPointSelection(output));
    await flush();
    expect(latestUi?.announcement).toBe("S1 selected.");
    await send();

    expect(protocol.putSelection).toHaveBeenCalledTimes(1);
    expect(stateRef.current.selections[0]?.snapshot.status).toBe("pending");
    frame.remove();
  });

  test("settles a pending image after persistence fails", async () => {
    const { output, capture, stateRef, protocol } = setup();
    const persist = protocol.putSelection.getMockImplementation()!;
    protocol.putSelection
      .mockImplementationOnce(persist)
      .mockRejectedValueOnce(new Error("Image persistence failed"));

    act(() => beginPointSelection(output));
    await send();
    capture.resolve(availableCapture());
    await flush();

    expect(stateRef.current.selections[0]?.snapshot).toMatchObject({
      status: "failed",
      error: "Snapshot capture did not complete.",
    });
    expect(latestUi?.announcement).toBe("Image persistence failed");
  });

  test.each([
    {
      start: "an initial",
      loss: "disappears",
      status: "failed",
      persisted: [["failed", "clear"]],
    },
    {
      start: "an initial",
      loss: "is replaced",
      status: "failed",
      persisted: [["failed", "clear"]],
    },
    {
      start: "a repositioned",
      loss: "disappears",
      status: "outdated",
      persisted: [["outdated", "preserve"]],
    },
    {
      start: "a repositioned",
      loss: "is replaced",
      status: "outdated",
      persisted: [["outdated", "preserve"]],
    },
  ] as const)(
    "settles $start snapshot as $status when its output $loss",
    async ({ start, loss, status, persisted }) => {
      const prior = selectionFixture({ snapshot: availableCapture().snapshot.metadata });
      const initial = start === "an initial";
      const { output, capture, stateRef, protocol } = setup(
        initial ? lensState() : lensState(2, [prior], prior.id, "S2"),
      );

      act(() =>
        initial
          ? beginPointSelection(output)
          : actions?.repositionSelection(prior, { kind: "point", x: 0.7, y: 0.6 }),
      );
      await flush();
      const signal = captureSignal();
      if (loss === "disappears") {
        loseTargets(stateRef, protocol.client);
        await flush();
      } else {
        output.replaceWith(visibleOutput());
        capture.resolve(availableCapture());
        await flush();
      }
      if (initial) {
        await send();
      }

      expect(signal.aborted).toBe(initial && loss === "disappears");
      expect(stateRef.current.selections[0]?.snapshot.status).toBe(status);
      expect(
        protocol.putSelection.mock.calls.map(([selection, imageAction, , bytes]) => [
          selection.snapshot.status,
          imageAction,
          bytes,
        ]),
      ).toEqual(persisted.map(([snapshot, imageAction]) => [snapshot, imageAction, undefined]));
    },
  );

  test("leaves settled images and other documents' images alone when targets go away", async () => {
    const failed = selectionFixture({
      snapshot: { status: "failed", capturedAt: "2026-07-14T12:00:00Z", error: "Unavailable." },
    });
    const elsewhere = selectionFixture({
      id: "selection-2",
      label: "S2",
      target: { ...NOTEBOOK_TARGET, documentId: "other-document" },
      snapshot: { status: "pending" },
    });
    const { stateRef, protocol } = setup(lensState(2, [failed, elsewhere], failed.id, "S3"));

    loseTargets(stateRef, protocol.client);
    await flush();

    expect(protocol.putSelection).not.toHaveBeenCalled();
  });

  test("captures an agent's pending mark once, in its author's color, when this document shows it", async () => {
    const mark = agentMark();
    const { capture, stateRef, protocol } = setup(lensState(1, [mark], null, "S3"));
    await flush();
    expect(captureSnapshot).not.toHaveBeenCalled();

    for (const selections of [[mark], [{ ...mark }]]) {
      rerender(stateRef, protocol.client, { selections, available: new Set([mark.id]) });
      await flush();
    }
    expect(captureSnapshot).toHaveBeenCalledOnce();
    expect(captureSnapshot.mock.calls[0][0].marker).toEqual({ label: "S2", color: "#e93d82" });

    capture.resolve(availableCapture(mark.id));
    await flush();
    expect(stateRef.current.selections[0]?.snapshot.status).toBe("available");
    expect(protocol.putSelection.mock.calls[0]?.[1]).toBe("replace");
  });

  test("captures an agent's mark kept to one view only in that view", async () => {
    const here = { ...agentMark(), id: "mark-here", target: NOTEBOOK_TARGET };
    const elsewhere = {
      ...agentMark(),
      id: "mark-elsewhere",
      label: "S3",
      target: { ...NOTEBOOK_TARGET, viewKey: "other-view" },
    };
    const { capture, stateRef, protocol } = setup(lensState(1, [here, elsewhere], null, "S4"));

    rerender(stateRef, protocol.client, {
      selections: [here, elsewhere],
      available: new Set([here.id, elsewhere.id]),
    });
    await flush();
    capture.resolve(availableCapture(here.id));
    await flush();

    expect(captureSnapshot.mock.calls.map(([job]) => job.selectionId)).toEqual([here.id]);
    expect(protocol.putSelection.mock.calls.map(([selection]) => selection.id)).toEqual([here.id]);
    expect(stateRef.current.selections[1]?.snapshot).toEqual({ status: "pending" });
  });

  test("captures an agent's mark from an earlier page load and leaves the analyst's image to its own", async () => {
    const target = { ...NOTEBOOK_TARGET, documentId: "document:before-reload" };
    const mark = { ...agentMark(), target };
    const request = selectionFixture({ target, snapshot: { status: "pending" } });
    const { capture, stateRef, protocol } = setup(lensState(1, [mark, request], null, "S4"));

    rerender(stateRef, protocol.client, {
      selections: [mark, request],
      available: new Set([mark.id]),
    });
    await flush();
    capture.resolve(availableCapture(mark.id));
    await flush();

    expect(captureSnapshot.mock.calls.map(([job]) => job.selectionId)).toEqual([mark.id]);
    expect(protocol.putSelection.mock.calls.map(([selection]) => selection.id)).toEqual([mark.id]);
    expect(stateRef.current.selections[1]?.snapshot).toEqual({ status: "pending" });
  });

  test("records the authored output and part under a new mark beside the mark's geometry", async () => {
    const { output, capture, protocol } = setup();
    output.innerHTML =
      '<figure data-marimo-lens-output="revenue"><canvas data-marimo-lens-part="2012"></canvas></figure>';
    const canvas = output.querySelector("canvas")!;

    act(() =>
      actions?.beginSelection(NOTEBOOK_TARGET, output, { kind: "point", x: 0.4, y: 0.5 }, canvas),
    );
    capture.resolve(availableCapture());
    await flush();
    await send();

    const [put] = protocol.putSelection.mock.calls[0];
    expect(put.output).toBe("revenue");
    expect(put.part).toBe("2012");
    expect(put.anchor).toEqual({ kind: "point", x: 0.4, y: 0.5 });
    expect(put.target).toEqual(NOTEBOOK_TARGET);
  });

  test("drops the output and part when the analyst moves the mark off them", async () => {
    const { output, stateRef } = setup();
    captureSnapshot.mockResolvedValue(failedCapture());
    output.innerHTML =
      '<figure data-marimo-lens-output="revenue" data-marimo-lens-part="revenue-chart"><canvas></canvas></figure>';
    act(() =>
      actions?.beginSelection(
        NOTEBOOK_TARGET,
        output,
        { kind: "point", x: 0.4, y: 0.5 },
        output.querySelector("canvas")!,
      ),
    );
    await flush();
    await send();
    expect(stateRef.current.selections[0]).toMatchObject({
      output: "revenue",
      part: "revenue-chart",
    });

    act(() =>
      actions?.repositionSelection(stateRef.current.selections[0], {
        kind: "point",
        x: 0.9,
        y: 0.9,
      }),
    );
    await flush();

    expect(stateRef.current.selections[0]?.anchor).toMatchObject({ x: 0.9, y: 0.9 });
    expect(stateRef.current.selections[0]?.output).toBeUndefined();
    expect(stateRef.current.selections[0]?.part).toBeUndefined();
  });

  test("settles the part an agent's mark lands on with its first image", async () => {
    const mark = agentMark();
    const { output, capture, stateRef, protocol } = setup(lensState(1, [mark], null, "S3"));
    output.setAttribute("data-marimo-lens-output", "revenue");
    output.setAttribute("data-marimo-lens-part", "revenue-chart");

    rerender(stateRef, protocol.client, { selections: [mark], available: new Set([mark.id]) });
    await flush();
    capture.resolve(availableCapture(mark.id));
    await flush();

    expect(protocol.putSelection.mock.calls[0]?.[0]).toMatchObject({
      output: "revenue",
      part: "revenue-chart",
    });
    expect(stateRef.current.selections[0]).toMatchObject({
      output: "revenue",
      part: "revenue-chart",
    });
  });

  test("settles the analyst's interrupted image at mount and leaves an agent's mark waiting", async () => {
    const asked = selectionFixture({ snapshot: { status: "pending" } });
    const mark = agentMark();
    const { stateRef, protocol } = setup(lensState(2, [asked, mark], asked.id, "S3"));
    await flush();
    loseTargets(stateRef, protocol.client);
    await flush();

    const [settled, waiting] = stateRef.current.selections;
    expect(settled?.snapshot).toMatchObject({
      status: "failed",
      error: "Image capture was interrupted when the Lens view closed.",
    });
    expect(waiting?.snapshot.status).toBe("pending");
    expect(captureSnapshot).not.toHaveBeenCalled();
  });

  test.each([
    {
      text: "Melevir",
      reason:
        'The output shows "Melevir" in 2 places, in rows with "llama-8b True", ' +
        '"llama-70b False". Add a word from the one you mean.',
    },
    {
      text: "True llama-70b",
      reason:
        'The output shows the words of "True llama-70b" only across several rows. ' +
        "Quote words that one row shows.",
    },
    {
      text: "Azure",
      reason:
        'The output does not show "Azure" now. A table shows one page of rows, ' +
        "and printed output sits outside the output.",
    },
  ])("tells the agent why its mark on $text cannot show", async ({ text, reason }) => {
    const mark = {
      ...agentMark(),
      target: { kind: "notebook" as const, cellIds: ["cell-1"], text },
    };
    const { output, stateRef, protocol } = setup(lensState(1, [mark], null, "S3"));
    output.innerHTML =
      "<table><tbody><tr><td>Melevir</td><td>llama-8b</td><td>True</td></tr>" +
      "<tr><td>Melevir</td><td>llama-70b</td><td>False</td></tr></tbody></table>";
    output.querySelectorAll("table, tbody, tr, td").forEach((element) => {
      element.getBoundingClientRect = () => new DOMRect(0, 0, 100, 20);
    });

    rerender(stateRef, protocol.client, { selections: [mark] });
    await act(async () => {
      await new Promise<void>((resolve) => {
        window.setTimeout(resolve, 1050);
      });
    });

    expect(stateRef.current.selections[0]?.snapshot).toMatchObject({
      status: "failed",
      error: reason,
    });
  });

  test("keeps the image another view settled for an agent's mark", async () => {
    const mark = agentMark();
    const { capture, stateRef, protocol } = setup(lensState(1, [mark], null, "S3"));
    rerender(stateRef, protocol.client, { selections: [mark], available: new Set([mark.id]) });
    await flush();
    const settled = availableCapture(mark.id).snapshot.metadata;
    stateRef.current = {
      ...stateRef.current,
      revision: stateRef.current.revision + 1,
      selections: [{ ...mark, snapshot: settled }],
    };

    capture.resolve(availableCapture(mark.id));
    await flush();

    expect(protocol.putSelection).not.toHaveBeenCalled();
    expect(stateRef.current.selections[0]?.snapshot).toEqual(settled);
  });

  test("opens an agent's note without making the mark current", async () => {
    const asked = selectionFixture();
    const mark = agentMark();
    const { stateRef, protocol } = setup(lensState(2, [asked, mark], asked.id, "S3"));

    act(() => actions?.openNote(mark.id));
    await flush();

    expect(protocol.activateSelection).not.toHaveBeenCalled();
    expect(stateRef.current.currentSelectionId).toBe(asked.id);
  });

  test("records Done on an agent's mark through the kernel", async () => {
    const mark = agentMark();
    const { stateRef, protocol } = setup(lensState(2, [mark], null, "S3"));

    act(() => actions?.acknowledgeMark(mark));
    await flush();

    expect(protocol.acknowledgeMark).toHaveBeenCalledWith(mark.id, 2);
    expect(stateRef.current.selections[0]?.acknowledgedAt).toBe("2026-07-14T10:05:00Z");
    expect(latestUi?.announcement).toBe("S2 marked read.");
  });

  test("suppresses an automatic snapshot after its selection is resolved", async () => {
    const { output, capture, stateRef, protocol } = setup();

    act(() => beginPointSelection(output));
    await send();
    expect(protocol.putSelection).toHaveBeenCalledTimes(1);
    const signal = captureSignal();

    act(() => actions?.invalidateSnapshotCapture("selection-fixed"));
    expect(signal.aborted).toBe(true);
    stateRef.current = {
      ...stateRef.current,
      revision: 2,
      currentSelectionId: null,
      selections: [],
    };
    capture.resolve(availableCapture());
    await flush();

    expect(protocol.putSelection).toHaveBeenCalledTimes(1);
    expect(latestUi?.announcement).not.toBe("Image ready.");
  });

  test("suppresses a completed snapshot when canonical state removed the selection", async () => {
    const { output, capture, stateRef, protocol } = setup();

    act(() => beginPointSelection(output));
    await send();
    const signal = captureSignal();
    stateRef.current = {
      ...stateRef.current,
      revision: 2,
      currentSelectionId: null,
      selections: [],
    };
    rerender(stateRef, protocol.client);
    expect(signal.aborted).toBe(true);

    capture.resolve(availableCapture());
    await flush();

    expect(protocol.putSelection).toHaveBeenCalledTimes(1);
    expect(latestUi?.announcement).not.toBe("Image ready.");
  });

  test("drops the capture of a drawing the person leaves", async () => {
    const { output, capture, protocol } = setup();
    act(() => beginPointSelection(output));
    await flush();

    act(() => dispatchUi?.({ type: "leaveNote" }));
    expect(captureSignal().aborted).toBe(true);
    capture.resolve(availableCapture());
    await flush();

    expect(protocol.putSelection).not.toHaveBeenCalled();
  });

  test("commits a selection when development mode replays effects", async () => {
    const { output, stateRef, protocol } = setup(lensState(), { strict: true });
    captureSnapshot.mockResolvedValue(failedCapture());

    act(() => beginPointSelection(output));
    await flush();
    await send();

    expect(protocol.putSelection).toHaveBeenCalledOnce();
    expect(stateRef.current.selections).toHaveLength(1);
    expect(stateRef.current.currentSelectionId).toBe("selection-fixed");
  });

  test("settles a detached pending capture when deletion fails", async () => {
    const { output, capture, stateRef, protocol } = setup();
    protocol.deleteSelection.mockRejectedValueOnce(new Error("Mutation failed"));

    act(() => beginPointSelection(output));
    await send();
    output.remove();
    act(() => actions?.deleteSelection(stateRef.current.selections[0]));
    await flush();

    expect(captureSnapshot).toHaveBeenCalledTimes(1);
    expect(stateRef.current.selections[0]?.snapshot.status).toBe("pending");
    expect(captureSignal().aborted).toBe(false);

    capture.resolve(availableCapture());
    await flush();
    expect(protocol.putSelection).toHaveBeenCalledTimes(2);
    expect(stateRef.current.selections[0]?.snapshot.status).toBe("failed");
  });

  test("suppresses a pending capture after deletion succeeds", async () => {
    const { output, capture, stateRef, protocol } = setup();

    act(() => beginPointSelection(output));
    await send();
    const signal = captureSignal();
    act(() => actions?.deleteSelection(stateRef.current.selections[0]));
    await flush();

    expect(signal.aborted).toBe(true);
    capture.resolve(availableCapture());
    await flush();
    expect(stateRef.current.selections).toEqual([]);
    expect(protocol.putSelection).toHaveBeenCalledTimes(1);
    expect(latestUi?.announcement).not.toBe("Image ready.");
  });

  test("keeps the requests sheet open after removing one of several selections", async () => {
    const first = selectionFixture();
    const second = selectionFixture({ id: "selection-2", label: "S2" });
    setup(lensState(2, [first, second], first.id, "S3"));
    act(() => dispatchUi?.({ type: "toggleSheet" }));

    act(() => actions?.deleteSelection(first));
    await flush();

    expect(latestUi?.sheetOpen).toBe(true);
    expect(latestUi?.announcement).toBe("S1 removed.");
  });

  test("keeps another selection note open after deletion completes", async () => {
    const first = selectionFixture();
    const second = selectionFixture({ id: "selection-2", label: "S2" });
    setup(lensState(2, [first, second], second.id, "S3"));

    act(() => actions?.openNote(second.id, "instant"));
    expect(latestUi?.workflow).toMatchObject({
      mode: "editingNote",
      selectionId: second.id,
    });

    act(() => actions?.deleteSelection(first));
    await flush();

    expect(latestUi?.workflow).toMatchObject({
      mode: "editingNote",
      selectionId: second.id,
    });
  });

  test("aborts a pending raster when reposition starts its replacement", async () => {
    const { output, capture, stateRef, protocol } = setup();
    captureSnapshot.mockReturnValueOnce(capture.promise).mockResolvedValueOnce(failedCapture());

    act(() => beginPointSelection(output));
    await send();
    const firstSignal = captureSignal(0);

    act(() =>
      actions?.repositionSelection(stateRef.current.selections[0], {
        kind: "point",
        x: 0.7,
        y: 0.6,
      }),
    );
    await flush();

    expect(captureSnapshot).toHaveBeenCalledTimes(2);
    expect(firstSignal.aborted).toBe(true);
    expect(captureSignal(1).aborted).toBe(false);
    const committedCalls = protocol.putSelection.mock.calls.length;

    capture.resolve(availableCapture());
    await flush();
    expect(protocol.putSelection).toHaveBeenCalledTimes(committedCalls);
  });

  test("keeps the current raster when repositioning fails before replacement", async () => {
    const { output, capture, stateRef, protocol } = setup();

    act(() => beginPointSelection(output));
    await send();
    const signal = captureSignal();
    protocol.putSelection.mockRejectedValueOnce(new Error("Adjust failed"));

    act(() =>
      actions?.repositionSelection(stateRef.current.selections[0], {
        kind: "point",
        x: 0.7,
        y: 0.6,
      }),
    );
    await flush();

    expect(signal.aborted).toBe(false);
    capture.resolve(availableCapture());
    await flush();
    expect(stateRef.current.selections[0]).toMatchObject({
      anchor: { kind: "point", x: 0.4, y: 0.5 },
      snapshot: { status: "available" },
    });
  });

  test("aborts pending selection capture during teardown", async () => {
    const { output } = setup();

    act(() => beginPointSelection(output));
    await flush();
    const signal = captureSignal();

    view?.unmount();

    expect(signal.aborted).toBe(true);
  });

  test("keeps a pending capture running when the target selector changes", async () => {
    const { output, stateRef, protocol } = setup();
    act(() => beginPointSelection(output));
    await flush();

    rerender(stateRef, protocol.client, { selector: "[data-feedback-target]" });

    expect(captureSignal().aborted).toBe(false);
  });

  test("activates an older selection and saves an empty optional note", async () => {
    const first = selectionFixture({ id: "selection-1", label: "S1", note: "Original" });
    const second = selectionFixture({ id: "selection-2", label: "S2" });
    const { stateRef, protocol } = setup(lensState(4, [first, second], "selection-2", "S3"));

    act(() => actions?.openNote(first.id));
    await flush();
    expect(protocol.activateSelection).toHaveBeenCalledWith(first.id, 4);
    expect(stateRef.current.currentSelectionId).toBe(first.id);

    act(() => actions?.saveNote(first, "", false));
    await flush();
    expect(stateRef.current.selections.find(({ id }) => id === first.id)?.note).toBe("");
    expect(protocol.saveNote).toHaveBeenLastCalledWith(
      expect.objectContaining({ id: first.id, note: "" }),
      5,
    );
  });

  test("serializes same-view mutations against the latest revision", async () => {
    const first = selectionFixture({ id: "selection-1", label: "S1" });
    const second = selectionFixture({ id: "selection-2", label: "S2" });
    const stateRef = { current: lensState(1, [first, second], first.id, "S3") };
    let finishFirst!: () => void;
    const activateSelection = vi.fn<LensProtocolClient["activateSelection"]>(
      (selectionId: string, expectedRevision: number) => {
        if (activateSelection.mock.calls.length === 1) {
          return new Promise<LensResponse>((resolve) => {
            finishFirst = () => {
              stateRef.current = {
                ...stateRef.current,
                revision: expectedRevision + 1,
                currentSelectionId: selectionId,
              };
              resolve(successResponse(expectedRevision + 1));
            };
          });
        }
        stateRef.current = {
          ...stateRef.current,
          revision: expectedRevision + 1,
          currentSelectionId: selectionId,
        };
        return Promise.resolve(successResponse(expectedRevision + 1));
      },
    );
    const protocol = protocolClient();
    vi.spyOn(protocol, "activateSelection").mockImplementation(activateSelection);
    mount(stateRef, protocol);

    act(() => {
      actions?.activateSelection(second.id);
      actions?.activateSelection(first.id);
    });
    await Promise.resolve();
    expect(activateSelection).toHaveBeenCalledTimes(1);
    expect(activateSelection).toHaveBeenNthCalledWith(1, second.id, 1);

    finishFirst();
    await flush();
    expect(activateSelection).toHaveBeenCalledTimes(2);
    expect(activateSelection).toHaveBeenNthCalledWith(2, first.id, 2);
  });

  test("retains an outdated prior snapshot when reposition capture fails", async () => {
    const prior = selectionFixture({ snapshot: availableCapture().snapshot.metadata });
    const { capture, stateRef, protocol } = setup(lensState(2, [prior], prior.id, "S2"));

    act(() => actions?.repositionSelection(prior, { kind: "point", x: 0.7, y: 0.6 }));
    await flush();

    expect(protocol.putSelection).toHaveBeenCalledWith(
      expect.objectContaining({ snapshot: expect.objectContaining({ status: "outdated" }) }),
      "preserve",
      2,
    );
    capture.resolve(failedCapture());
    await flush();

    expect(protocol.putSelection).toHaveBeenCalledTimes(1);
    expect(stateRef.current.selections[0]?.snapshot.status).toBe("outdated");
    expect(latestUi?.announcement).toBe(
      "Previous image retained. Move or reselect to capture a new observation.",
    );
  });

  test("reopens a resolved request in this document and captures fresh pixels", async () => {
    const entry = readFixture();
    const { output, stateRef, protocol } = setup(lensState(4, [], null, "S2"), {
      resolved: [entry],
    });
    captureSnapshot.mockResolvedValue(availableCapture(entry.id));

    act(() => actions?.reopenSelection(entry));
    await flush();
    await flush();

    expect(protocol.reopenSelection).toHaveBeenCalledWith({
      selectionId: entry.id,
      opening: entry.opening,
      documentId: documentIdentity(document),
      documentPath: "/",
      expectedRevision: 4,
    });
    expect(stateRef.current.currentSelectionId).toBe(entry.id);
    expect(stateRef.current.selections[0]).toMatchObject({
      id: entry.id,
      label: entry.label,
      note: entry.note,
      target: entry.selection?.target,
      previousResolution: { opening: entry.opening, summary: entry.summary },
      snapshot: { status: "available" },
    });
    expect(captureSnapshot).toHaveBeenCalledWith(
      expect.objectContaining({ selectionId: entry.id, output }),
    );
    expect(latestUi?.announcement).toBe("Image ready.");
  });

  test("reopens an interrupted request as an opening with no earlier reply", async () => {
    const entry = interruptedFixture();
    const { stateRef, protocol } = setup(lensState(4, [], null, "S2"), { resolved: [entry] });
    captureSnapshot.mockResolvedValue(availableCapture(entry.id));

    act(() => actions?.reopenSelection(entry));
    await flush();
    await flush();

    expect(protocol.reopenSelection).toHaveBeenCalledWith({
      selectionId: entry.id,
      opening: entry.opening,
      documentId: documentIdentity(document),
      documentPath: "/",
      expectedRevision: 4,
    });
    expect(stateRef.current.currentSelectionId).toBe(entry.id);
    expect(stateRef.current.selections[0]).toMatchObject({
      id: entry.id,
      label: entry.label,
      target: entry.selection?.target,
      snapshot: { status: "available" },
    });
    expect(stateRef.current.selections[0]?.previousResolution).toBeUndefined();
    expect(latestUi?.announcement).toBe("Image ready.");
  });
});

type SetupOptions = { strict?: boolean; resolved?: Array<LensRequest> };

function setup(state = lensState(), { strict = false, resolved = [] }: SetupOptions = {}) {
  const output = visibleOutput();
  const capture = deferred<CaptureResult>();
  captureSnapshot.mockReturnValue(capture.promise);
  const stateRef = { current: state };
  const protocol = statefulProtocol(stateRef, resolved);
  mount(stateRef, protocol.client, strict);
  return { output, capture, stateRef, protocol };
}

function mount(
  stateRef: { current: LensState },
  protocol: LensProtocolClient,
  strict = false,
): void {
  vi.stubGlobal("crypto", { randomUUID: () => "selection-fixed" });
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    callback(0);
    return 1;
  });
  const harness = <Harness stateRef={stateRef} protocol={protocol} />;
  view = render(strict ? <StrictMode>{harness}</StrictMode> : harness);
}

function rerender(
  stateRef: { current: LensState },
  protocol: LensProtocolClient,
  options: Omit<HarnessProps, "stateRef" | "protocol"> = {},
): void {
  view?.rerender(<Harness stateRef={stateRef} protocol={protocol} {...options} />);
}

/** Render the selections and drawings as shown with targets this document no longer shows. */
function loseTargets(stateRef: { current: LensState }, protocol: LensProtocolClient): void {
  rerender(stateRef, protocol, {
    selections: [...stateRef.current.selections, ...(latestUi?.drawings ?? [])],
  });
}

type HarnessProps = {
  stateRef: { current: LensState };
  protocol: LensProtocolClient;
  selector?: TargetSelector;
  selections?: Array<Selection>;
  available?: ReadonlySet<string>;
};

/** The kernel's selections when a render reads them, as the model's trait gives them. */
function heldBy(stateRef: { current: LensState }): ReadonlyArray<Selection> {
  return stateRef.current.selections;
}

function Harness({
  stateRef,
  protocol,
  selector = "[data-marimo-lens-cell-id]",
  selections = NO_SELECTIONS,
  available = NONE_AVAILABLE,
}: HarnessProps) {
  const [ui, dispatch] = useReducer(uiReducer, INITIAL_UI_STATE);
  const dom = useMemo(() => new NotebookDomAdapter(document, marimoSurface), []);
  dom.setSelector(selector);
  const hookActions = useSelectionActions({
    stateRef,
    committedSelections: heldBy(stateRef),
    drawings: ui.drawings,
    dispatch,
    dom,
    protocol,
    // The harness says which targets show, as the target table would.
    targets: {
      selections,
      elements: selections.map((selection) =>
        available.has(selection.id) ? (dom.getTarget(selection.target)?.element ?? null) : null,
      ),
      regions: selections.map(() => null),
    },
    captureSnapshot,
  });
  useLayoutEffect(() => {
    actions = hookActions;
    latestUi = ui;
    dispatchUi = dispatch;
  }, [dispatch, hookActions, ui]);
  return null;
}

function statefulProtocol(stateRef: { current: LensState }, resolved: Array<LensRequest> = []) {
  const client = protocolClient();
  const putSelection = vi
    .spyOn(client, "putSelection")
    .mockImplementation(
      async (selection: Selection, _imageAction: string, expectedRevision: number) => {
        expect(expectedRevision).toBe(stateRef.current.revision);
        const index = stateRef.current.selections.findIndex(({ id }) => id === selection.id);
        const selections = [...stateRef.current.selections];
        if (index < 0) {
          selections.push(selection);
        } else {
          selections[index] = selection;
        }
        const created = index < 0;
        const revision = expectedRevision + 1;
        stateRef.current = {
          revision,
          nextLabel: created ? nextLabel(selection.label) : stateRef.current.nextLabel,
          currentSelectionId: created ? "selection-fixed" : stateRef.current.currentSelectionId,
          selections,
        };
        return successResponse(revision);
      },
    );
  const activateSelection = vi
    .spyOn(client, "activateSelection")
    .mockImplementation(async (selectionId: string, expectedRevision: number) => {
      const revision = expectedRevision + 1;
      stateRef.current = { ...stateRef.current, revision, currentSelectionId: selectionId };
      return successResponse(revision);
    });
  const deleteSelection = vi
    .spyOn(client, "deleteSelection")
    .mockImplementation(async (selectionId: string, expectedRevision: number) => {
      expect(expectedRevision).toBe(stateRef.current.revision);
      const revision = expectedRevision + 1;
      const selections = stateRef.current.selections.filter(({ id }) => id !== selectionId);
      stateRef.current = {
        ...stateRef.current,
        revision,
        currentSelectionId: selections.at(-1)?.id ?? null,
        selections,
      };
      return successResponse(revision);
    });
  const acknowledgeMark = vi
    .spyOn(client, "acknowledgeMark")
    .mockImplementation(async (selectionId: string, expectedRevision: number) => {
      expect(expectedRevision).toBe(stateRef.current.revision);
      const revision = expectedRevision + 1;
      stateRef.current = {
        ...stateRef.current,
        revision,
        selections: stateRef.current.selections.map((selection) =>
          selection.id === selectionId
            ? { ...selection, acknowledgedAt: "2026-07-14T10:05:00Z" }
            : selection,
        ),
      };
      return successResponse(revision);
    });
  const reopenSelection = vi
    .spyOn(client, "reopenSelection")
    .mockImplementation(async ({ selectionId, opening, expectedRevision }) => {
      expect(expectedRevision).toBe(stateRef.current.revision);
      const entry = resolved.find(
        (candidate) => candidate.id === selectionId && candidate.opening === opening,
      );
      if (!entry) {
        throw new Error("Resolved request fixture unavailable");
      }
      const revision = expectedRevision + 1;
      stateRef.current = {
        ...stateRef.current,
        revision,
        currentSelectionId: entry.id,
        selections: [...stateRef.current.selections, reopenedSelection(entry)],
      };
      return successResponse(revision);
    });
  // Saving a note is a put that commits the request, which a test's kernel takes the same way.
  const saveNote = vi
    .spyOn(client, "saveNote")
    .mockImplementation((selection: Selection, expectedRevision: number) =>
      client.putSelection(selection, "preserve", expectedRevision),
    );
  const createSelection = vi
    .spyOn(client, "createSelection")
    .mockImplementation((selection: Selection, expectedRevision: number, bytes?: Uint8Array) =>
      client.putSelection(selection, bytes ? "replace" : "clear", expectedRevision, bytes),
    );
  return {
    client,
    createSelection,
    reopenSelection,
    acknowledgeMark,
    putSelection,
    saveNote,
    activateSelection,
    deleteSelection,
  };
}

/** The selection the kernel opens again for `entry`. */
function reopenedSelection(entry: LensRequest): Selection {
  const recorded = entry.selection;
  if (!recorded || entry.label === undefined) {
    throw new Error("Recorded request cannot reopen");
  }
  const reopened: Selection = {
    id: entry.id,
    description: recorded.description,
    label: entry.label,
    note: entry.note,
    target: recorded.target,
    createdAt: "2026-07-23T07:58:00Z",
    anchor: recorded.anchor,
    snapshot: { status: "pending" },
    author: ANALYST,
    comments: [],
  };
  if (entry.state !== "open") {
    reopened.previousResolution = { opening: entry.opening, summary: entry.summary };
  }
  return reopened;
}

function protocolClient(): LensProtocolClient {
  const model = {
    get() {
      throw new Error("Protocol client model reads are not expected");
    },
    set() {},
    off() {},
    on() {},
    save_changes() {},
    send() {},
    widget_manager: {
      async get_model() {
        throw new Error("Nested model reads are not expected");
      },
    },
  } satisfies AnyModel;
  return new LensProtocolClient(model, window);
}

function lensState(
  revision = 0,
  selections: Array<Selection> = [],
  currentSelectionId: string | null = null,
  next = "S1",
): LensState {
  return { revision, nextLabel: next, currentSelectionId, selections };
}

function availableCapture(
  selectionId = "selection-fixed",
): Extract<CaptureResult, { status: "available" }> {
  return {
    status: "available",
    snapshot: {
      metadata: {
        status: "available",
        id: `image:${selectionId}`,
        mediaType: "image/png",
        width: 800,
        height: 600,
        sha256: "a".repeat(64),
        capturedAt: "2026-07-14T12:00:00Z",
      },
      bytes: new Uint8Array([137, 80, 78, 71]),
    },
  };
}

function captureSignal(index = 0): AbortSignal {
  const signal = captureSnapshot.mock.calls[index]?.[0].signal;
  if (!signal) {
    throw new Error(`Capture ${index + 1} has no abort signal`);
  }
  return signal;
}

function failedCapture(): Extract<CaptureResult, { status: "failed" }> {
  return {
    status: "failed",
    snapshot: {
      status: "failed",
      capturedAt: "2026-07-14T12:00:00Z",
      error: "Canvas blocked",
    },
  };
}

function nextLabel(label: string): string {
  return `S${Number(label.slice(1)) + 1}`;
}

function beginPointSelection(output: HTMLElement): void {
  actions?.beginSelection(NOTEBOOK_TARGET, output, { kind: "point", x: 0.4, y: 0.5 }, output);
}

/** Press Done on the drawing. */
async function send(note = ""): Promise<void> {
  act(() => actions?.saveNote(latestUi!.drawings[0], note, true));
  await flush();
}

function visibleOutput(): HTMLElement {
  const output = outputFixture();
  Object.defineProperty(document, "elementsFromPoint", {
    configurable: true,
    value: () => [output],
  });
  return output;
}

async function flush(): Promise<void> {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
    await new Promise<void>((resolve) => {
      window.setTimeout(resolve, 0);
    });
  });
}

function successResponse(revision: number): LensResponse {
  return {
    protocol: "marimo-lens.response",
    version: WIDGET_TRANSPORT_VERSION,
    requestId: "request-1",
    ok: true,
    revision,
    payload: {},
  };
}

/** A mark an agent made in Python, which names no document and waits for its image. */
function agentMark(): Selection {
  return selectionFixture({
    id: "mark-1",
    label: "S2",
    note: "Central dips here.",
    author: { kind: "agent", name: "Claude", color: "crimson" },
    target: { kind: "notebook", cellIds: ["cell-1"] },
    snapshot: { status: "pending" },
  });
}
