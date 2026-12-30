import { WIDGET_TRANSPORT_VERSION } from "@marimo-lens/protocol";
import { act } from "react";
import { expect, test, vi } from "vite-plus/test";

import { modelWidget } from "@/testing/model-widget";

type Widget = ReturnType<typeof modelWidget>;

async function edit(widget: Widget, draft = "") {
  await act(async () =>
    widget.root.querySelector<HTMLButtonElement>('[aria-label^="Current selection S1"]')!.click(),
  );
  if (draft) {
    const field = widget.root.querySelector<HTMLTextAreaElement>("dialog textarea")!;
    act(() => {
      field.setRangeText(draft);
      field.dispatchEvent(new Event("input", { bubbles: true }));
    });
  }
}

async function press(widget: Widget, name: string) {
  const button = [...widget.root.querySelectorAll<HTMLButtonElement>("dialog button")].find(
    (item) => item.textContent === name,
  )!;
  await act(async () => button.click());
}

async function advance(milliseconds: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(milliseconds);
  });
}

async function done(widget: Widget) {
  await press(widget, "Done");
}

async function save(widget: Widget, draft = "") {
  await edit(widget, draft);
  await done(widget);
}

function draftShown(widget: Widget) {
  return widget.root.querySelector<HTMLTextAreaElement>("dialog textarea")?.value;
}

function alertShown(widget: Widget) {
  return [...widget.root.querySelectorAll("dialog [role=alert]")].map((item) => item.textContent);
}

/** Open the notice's disclosure and return the note it shows. */
function readChangedNote(widget: Widget) {
  const details = widget.root.querySelector<HTMLDetailsElement>(
    "[data-marimo-lens-note-change] details",
  )!;
  act(() => {
    details.querySelector("summary")!.click();
  });
  expect(details.open).toBe(true);
  return details.querySelector("section")!.textContent;
}

function put(widget: Widget, index: number) {
  const command = widget.commands[index];
  expect(command).toMatchObject({
    type: "selection.put",
    payload: { commit: true, imageAction: "preserve" },
  });
  if (command.type !== "selection.put") {
    throw new Error("Expected selection.put");
  }
  return command;
}

function reply(widget: Widget, requestId: string, revision: number, ok: boolean) {
  const envelope = {
    protocol: "marimo-lens.response",
    version: WIDGET_TRANSPORT_VERSION,
    requestId,
    revision,
    payload: {},
  };
  widget.emit(
    ok
      ? { ...envelope, ok }
      : {
          ...envelope,
          ok,
          error: { code: "revision_conflict", message: "Selection revision changed" },
        },
  );
}

test("Done retries the commit when an unrelated revision leaves the note unchanged", async () => {
  const widget = modelWidget();
  try {
    await save(widget);
    const first = put(widget, 0);
    expect(first.payload.expectedRevision).toBe(4);
    widget.publish({ ...widget.state, revision: 5 });
    await act(async () => reply(widget, first.requestId, 5, false));
    const retry = put(widget, 1);
    expect(retry.payload.expectedRevision).toBe(5);
    expect(widget.root.querySelector("dialog")).not.toBeNull();
    widget.publish({ ...widget.state, revision: 6 });
    await act(async () => reply(widget, retry.requestId, 6, true));
    expect(widget.root.querySelector("dialog")).toBeNull();
  } finally {
    widget.close();
  }
});

test("Done waits for a busy kernel, and goes out again once another change took its revision", async () => {
  vi.useFakeTimers();
  const widget = modelWidget();
  try {
    await save(widget, "Check the March totals");
    await advance(600_000);
    expect(draftShown(widget)).toBe("Check the March totals");
    expect(widget.root.querySelector("dialog")?.textContent).toContain("Waiting for the kernel");
    expect(alertShown(widget)).toEqual([]);
    expect(widget.commands).toHaveLength(1);

    // The kernel can only refuse the first put now, and its refusal was lost.
    widget.publish({ ...widget.state, revision: 5 });
    await advance(6000);
    const second = put(widget, 1);
    expect(second.payload).toMatchObject({
      expectedRevision: 5,
      selection: { note: "Check the March totals" },
    });
    widget.publish({
      ...widget.state,
      revision: 6,
      selections: [{ ...widget.selection, note: "Check the March totals" }],
    });
    reply(widget, second.requestId, 6, true);
    await advance(50);
    expect(widget.root.querySelector("dialog")).toBeNull();
  } finally {
    widget.close();
    vi.useRealTimers();
  }
});

const CHANGED = "This note changed in another window. Replace saves your draft over it.";
const REOPENED =
  "S1 was reopened while you wrote. Replace sends your draft to the reopened request.";

test("another view's note shows beside the draft, which keeps focus", async () => {
  const widget = modelWidget();
  try {
    await edit(widget, "Check the March totals");
    const field = widget.root.querySelector("dialog textarea");
    expect(widget.root.activeElement).toBe(field);
    widget.publish({
      ...widget.state,
      revision: 5,
      selections: [{ ...widget.selection, note: "Compare with last year" }],
    });
    expect(draftShown(widget)).toBe("Check the March totals");
    expect(alertShown(widget)).toEqual([CHANGED]);
    expect(widget.root.activeElement).toBe(field);
    expect(readChangedNote(widget)).toBe("Compare with last year");
    expect(widget.root.querySelector("[data-marimo-lens-note-change] section")).toHaveProperty(
      "tabIndex",
      0,
    );
    expect(widget.commands).toHaveLength(0);
  } finally {
    widget.close();
  }
});

test("a draft the analyst left untouched follows another view's note", async () => {
  const widget = modelWidget();
  try {
    await edit(widget);
    widget.publish({
      ...widget.state,
      revision: 5,
      selections: [{ ...widget.selection, note: "Compare with last year" }],
    });
    expect(draftShown(widget)).toBe("Compare with last year");
    expect(alertShown(widget)).toEqual([]);
  } finally {
    widget.close();
  }
});

test("focus in the notice returns to the draft once another view's note matches it", async () => {
  const widget = modelWidget();
  try {
    await edit(widget, "Check the March totals");
    widget.publish({
      ...widget.state,
      revision: 5,
      selections: [{ ...widget.selection, note: "Compare with last year" }],
    });
    act(() =>
      widget.root.querySelector<HTMLElement>("[data-marimo-lens-note-change] summary")!.focus(),
    );
    widget.publish({
      ...widget.state,
      revision: 6,
      selections: [{ ...widget.selection, note: "Check the March totals" }],
    });
    expect(alertShown(widget)).toEqual([]);
    expect(widget.root.activeElement).toBe(widget.root.querySelector("dialog textarea"));
  } finally {
    widget.close();
  }
});

test("a selection takes the opening its request receives without a notice", async () => {
  const widget = modelWidget();
  try {
    const { opening: _opening, ...unopened } = widget.selection;
    widget.publish({ ...widget.state, revision: 5, selections: [unopened] });
    await edit(widget, "Check the March totals");
    widget.publish({ ...widget.state, revision: 6, selections: [widget.selection] });
    expect(alertShown(widget)).toEqual([]);
    await done(widget);
    expect(put(widget, 0).payload.expectedRevision).toBe(6);
  } finally {
    widget.close();
  }
});

test("a retry stops when another view saved a different note, and Replace saves over it", async () => {
  const widget = modelWidget();
  try {
    await save(widget, "Check the March totals");
    const first = put(widget, 0);
    const theirs = { ...widget.selection, note: "Compare with last year" };
    widget.publish({ ...widget.state, revision: 5, selections: [theirs] });
    await act(async () => reply(widget, first.requestId, 5, false));
    expect(widget.commands).toHaveLength(1);
    expect(draftShown(widget)).toBe("Check the March totals");
    expect(alertShown(widget)).toEqual([CHANGED]);

    await press(widget, "Replace");
    const second = put(widget, 1);
    expect(second.payload).toMatchObject({
      expectedRevision: 5,
      selection: { note: "Check the March totals" },
    });
    widget.publish({
      ...widget.state,
      revision: 6,
      selections: [{ ...theirs, note: "Check the March totals" }],
    });
    await act(async () => reply(widget, second.requestId, 6, true));
    expect(widget.root.querySelector("dialog")).toBeNull();
  } finally {
    widget.close();
  }
});

test("a retry stops when the request reopened within the same second", async () => {
  const widget = modelWidget();
  try {
    await save(widget, "Check the March totals");
    const first = put(widget, 0);
    // The resolution and the reopening reach this view as one trait, and the
    // kernel's clock gave the reopening the time the request first opened.
    const reopened = {
      ...widget.selection,
      opening: "e-opening-2",
      previousResolution: { opening: "e-opening-1", summary: "Totals checked" },
    };
    widget.publish({ ...widget.state, revision: 6, selections: [reopened] });
    await act(async () => reply(widget, first.requestId, 6, false));
    expect(widget.commands).toHaveLength(1);
    expect(draftShown(widget)).toBe("Check the March totals");
    expect(alertShown(widget)).toEqual([REOPENED]);
    expect(readChangedNote(widget)).toBe("No note");
  } finally {
    widget.close();
  }
});

test("a retry stops when the same resolution reopens again", async () => {
  const widget = modelWidget();
  const previousResolution = { opening: "e-resolution-1", summary: "Totals checked" };
  const reopened = { ...widget.selection, opening: "e-opening-2", previousResolution };
  try {
    widget.publish({ ...widget.state, revision: 5, selections: [reopened] });
    await save(widget, "Check the March totals");
    const first = put(widget, 0);
    // The analyst elsewhere closed this opening and reopened the same resolution.
    widget.publish({
      ...widget.state,
      revision: 7,
      selections: [{ ...reopened, opening: "e-opening-3" }],
    });
    await act(async () => reply(widget, first.requestId, 7, false));
    expect(widget.commands).toHaveLength(1);
    expect(draftShown(widget)).toBe("Check the March totals");
    expect(alertShown(widget)).toEqual([REOPENED]);
  } finally {
    widget.close();
  }
});

test("the editor closes with its request, and keeps the text the person wrote", async () => {
  const widget = modelWidget();
  const { state, selection } = widget;
  const closed = { ...state, revision: 5, selections: [], currentSelectionId: null };
  try {
    await edit(widget);
    widget.publish(closed);
    expect(widget.root.querySelector("dialog")).toBeNull();

    widget.publish({ ...state, revision: 6, selections: [selection] });
    await edit(widget, "Check the March totals");
    widget.publish({ ...closed, revision: 7 });
    expect(draftShown(widget)).toBe("Check the March totals");
    expect(widget.root.querySelector("dialog")?.textContent).toContain(
      "S1 is no longer open. Copy your note to keep it.",
    );
    await press(widget, "Cancel");
    await press(widget, "Discard");
    expect(widget.root.querySelector("dialog")).toBeNull();
  } finally {
    widget.close();
  }
});

test("a refused Done on an unchanged note ends with its request", async () => {
  const widget = modelWidget();
  try {
    await save(widget);
    const refused = put(widget, 0);
    widget.emit({
      protocol: "marimo-lens.response",
      version: WIDGET_TRANSPORT_VERSION,
      requestId: refused.requestId,
      revision: 4,
      payload: {},
      ok: false,
      error: { code: "record_full", message: "The record is full." },
    });
    await act(async () => {});
    expect(alertShown(widget)).toEqual(["The record is full."]);
    widget.publish({ ...widget.state, revision: 5, selections: [], currentSelectionId: null });
    await act(async () => {});
    expect(widget.root.querySelector("dialog")).toBeNull();
  } finally {
    widget.close();
  }
});
