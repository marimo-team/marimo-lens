import { WIDGET_TRANSPORT_VERSION } from "@marimo-lens/protocol";
import fc from "fast-check";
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

type SaveEvent =
  | "other write"
  | "handle put"
  | "deliver trait"
  | "deliver reply"
  | "busy kernel"
  | "trait timeout";
type SaveModel = {
  phase: "sent" | "accepted" | "refused" | "sync" | "conflict" | "saved" | "error";
  kernel: number;
  visible: number;
  expected: number;
  replyAt: number;
  attempts: number;
  draft: string;
  committedAt?: number;
};
type NoteKernel = {
  widget: Widget;
  state: Widget["state"];
  response?: { requestId: string; ok: boolean; revision: number };
};

function noteCommand(event: SaveEvent): fc.AsyncCommand<SaveModel, NoteKernel> {
  return {
    toString: () => event,
    check(model) {
      switch (event) {
        case "other write":
          return model.phase !== "saved" && model.phase !== "error";
        case "handle put":
          return model.phase === "sent";
        case "deliver trait":
          return model.visible < model.kernel;
        case "deliver reply":
          return model.phase === "accepted" || model.phase === "refused";
        case "trait timeout":
          return model.phase === "sync" || model.phase === "conflict";
        case "busy kernel":
          return ["sent", "accepted", "refused"].includes(model.phase);
      }
    },
    async run(model, real) {
      const { widget } = real;
      switch (event) {
        case "other write":
          model.kernel++;
          real.state = { ...real.state, revision: real.state.revision + 1 };
          break;
        case "handle put": {
          const message = put(widget, widget.commands.length - 1);
          const ok = message.payload.expectedRevision === real.state.revision;
          if (ok) {
            real.state = {
              ...real.state,
              selections: [{ ...widget.selection, note: message.payload.selection.note }],
              revision: real.state.revision + 1,
            };
          }
          real.response = { requestId: message.requestId, ok, revision: real.state.revision };
          model.phase = model.expected === model.kernel ? "accepted" : "refused";
          if (model.phase === "accepted") {
            model.kernel++;
            model.committedAt ??= model.kernel;
          }
          model.replyAt = model.kernel;
          break;
        }
        case "deliver trait":
          model.visible = model.kernel;
          widget.publish(real.state);
          break;
        case "deliver reply": {
          const response = real.response!;
          reply(widget, response.requestId, response.revision, response.ok);
          model.phase = model.phase === "accepted" ? "sync" : "conflict";
          break;
        }
        case "trait timeout":
          await act(async () => {
            await vi.advanceTimersByTimeAsync(5050);
          });
          model.phase = "error";
          break;
        case "busy kernel":
          // However long the reply takes, the note stays on its way. It goes
          // out again only when the state left the revision it named.
          await act(async () => {
            await vi.advanceTimersByTimeAsync(20_001);
          });
          if (model.visible > model.expected) {
            model.phase = "sent";
            model.attempts++;
            model.expected = model.visible;
          }
          break;
      }
      await act(async () => {
        await vi.advanceTimersByTimeAsync(26);
      });
      if (model.visible >= model.replyAt) {
        if (model.phase === "sync") {
          model.phase = "saved";
        }
        if (model.phase === "conflict") {
          model.phase = "sent";
          model.attempts++;
          model.expected = model.visible;
        }
      }
      expect(real.state.revision).toBe(model.kernel);
      expect(widget.state.revision).toBe(model.visible);
      expect(widget.state.selections[0]?.note).toBe(
        model.committedAt !== undefined && model.visible >= model.committedAt ? model.draft : "",
      );
      expect(widget.commands).toHaveLength(model.attempts);
      expect(put(widget, model.attempts - 1).payload).toMatchObject({
        expectedRevision: model.expected,
        selection: { note: model.draft },
      });
      expect(widget.root.querySelector("dialog") === null).toBe(model.phase === "saved");
      expect(widget.root.querySelector("dialog [role=alert]") !== null).toBe(
        model.phase === "error",
      );
    },
  };
}

test("note saves follow the committing put through trait and reply interleavings", async () => {
  const events = fc.constantFrom<SaveEvent>(
    "other write",
    "handle put",
    "deliver trait",
    "deliver reply",
    "busy kernel",
    "trait timeout",
  );
  const commands = fc.commands([events.map(noteCommand)], { maxCommands: 18, size: "large" });
  vi.useFakeTimers();
  try {
    await fc.assert(
      fc.asyncProperty(
        commands,
        fc.constantFrom("", "Review the February totals"),
        async (steps, draft) => {
          const widget = modelWidget();
          try {
            await save(widget, draft);
            const model: SaveModel = {
              phase: "sent",
              kernel: 4,
              visible: 4,
              expected: 4,
              replyAt: 0,
              attempts: 1,
              draft,
            };
            await fc.asyncModelRun(() => ({ model, real: { widget, state: widget.state } }), steps);
          } finally {
            widget.close();
          }
        },
      ),
      { seed: 29_124, numRuns: process.env.LENS_MODEL_DEEP ? 250 : 24 },
    );
  } finally {
    vi.useRealTimers();
  }
}, 60_000);
