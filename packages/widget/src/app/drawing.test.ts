import type { ClientCommand } from "@marimo-lens/protocol";

import { ANALYST, WIDGET_TRANSPORT_VERSION } from "@marimo-lens/protocol";
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vite-plus/test";

import { modelWidget } from "@/testing/model-widget";

type Widget = ReturnType<typeof modelWidget>;
type Put = Extract<ClientCommand, { type: "selection.put" }>;

let widget: Widget;

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.setItem("marimo-lens:dock-expanded:v1", "true");
  widget = modelWidget();
});

afterEach(() => {
  widget.close();
  localStorage.clear();
  vi.useRealTimers();
});

test("a note typed while the kernel is silent stays, and goes with its selection", async () => {
  await draw();
  type("Why is March so high?");
  await advance(60_000);
  expect(note()?.value).toBe("Why is March so high?");
  expect(puts()).toEqual([]);

  await press("Done");
  await advance(60_000);
  expect(note()?.value).toBe("Why is March so high?");
  expect(dialog()?.textContent).toContain("Waiting for the kernel");
  expect(puts()).toHaveLength(1);
  expect(puts()[0].payload).toMatchObject({
    commit: true,
    expectedRevision: 4,
    selection: { label: "S2", note: "Why is March so high?" },
  });

  await accept(puts()[0]);
  expect(dialog()).toBeNull();
  expect(widget.state.selections[1].note).toBe("Why is March so high?");
  expect(puts()).toHaveLength(1);
});

test("a drawing shows no capture in progress while the person writes", async () => {
  await draw();
  expect(marker("S2")!.dataset.capturing).toBe("false");
});

test("a drawing the kernel refuses keeps its text, and goes out on the next try", async () => {
  await draw();
  type("Why is March so high?");
  await press("Done");
  await refuse(puts()[0], "selection_limit_reached", "Lens supports up to 64 selections.");
  expect(note()?.value).toBe("Why is March so high?");
  expect(dialog()?.textContent).toContain("Lens supports up to 64 selections.");
  expect(widget.state.selections).toHaveLength(1);

  await press("Try again");
  await accept(puts()[1]);
  expect(dialog()).toBeNull();
  expect(widget.state.selections[1].note).toBe("Why is March so high?");
});

test("a note marimo could not deliver stays in the editor", async () => {
  await draw();
  type("Why is March so high?");
  widget.delivery.fails = true;
  await press("Done");
  await advance(50);
  expect(note()?.value).toBe("Why is March so high?");
  expect(dialog()?.textContent).toContain("Lens could not reach the kernel. Try again.");
});

test("a sent note arrives with its editor closed, and a refusal opens the editor again", async () => {
  await draw();
  type("Why is March so high?");
  await press("Done");
  await advance(2100);
  await press("Close");
  expect(dialog()).toBeNull();
  expect(marker("S2")).not.toBeNull();

  await refuse(puts()[0], "selection_limit_reached", "Lens supports up to 64 selections.");
  expect(note()?.value).toBe("Why is March so high?");
  await press("Try again");
  await advance(2100);
  await press("Close");
  await accept(puts()[1]);
  expect(dialog()).toBeNull();
  expect(puts()).toHaveLength(2);
  expect(widget.state.selections[1].note).toBe("Why is March so high?");
});

test("the state settles a drawing whose reply is lost", async () => {
  await draw();
  type("Why is March so high?");
  await press("Done");
  hold(puts()[0]);
  await advance(6000);
  expect(dialog()).toBeNull();
  expect(puts()).toHaveLength(1);
});

const WAYS_OUT = {
  Escape: () => key("Escape"),
  Cancel: () => press(leaving() ? "Discard" : "Cancel"),
  "closing the dock": () =>
    act(async () => widget.root.querySelector<HTMLButtonElement>("[data-ml-dock-toggle]")!.click()),
};

for (const [name, leave] of Object.entries(WAYS_OUT)) {
  test(`${name} on an empty drawing leaves no request`, async () => {
    await draw();
    await leave();
    expect(dialog()).toBeNull();
    expect(marker("S2")).toBeNull();
    await advance(60_000);
    expect(widget.commands).toEqual([]);
  });

  test(`${name} on a written drawing asks once before it discards the text`, async () => {
    await draw();
    type("Why is March so high?");
    await leave();
    expect(note()?.value).toBe("Why is March so high?");
    expect(dialog()?.textContent).toContain("This note is not sent.");

    type("Why is March so high? Check refunds.");
    expect(dialog()?.textContent).not.toContain("This note is not sent.");

    await leave();
    await leave();
    expect(dialog()).toBeNull();
    await advance(60_000);
    expect(widget.commands).toEqual([]);
  });

  test(`${name} asks once before it discards a change to a saved note`, async () => {
    await act(async () => marker("S1")!.click());
    type("Check refunds");
    await leave();
    expect(note()?.value).toBe("Check refunds");
    await leave();
    expect(dialog()).toBeNull();

    await act(async () => marker("S1")!.click());
    expect(note()?.value).toBe("");
  });
}

test("a drawing takes the label the kernel gives next", async () => {
  await draw();
  type("Why is March so high?");
  widget.publish({ ...widget.state, revision: 5, nextLabel: "S7" });
  expect(marker("S7")).not.toBeNull();
  await press("Done");
  expect(puts()[0].payload).toMatchObject({ expectedRevision: 5, selection: { label: "S7" } });
});

/** Draw a point on the output with Select, as a person does. */
async function draw() {
  act(() => widget.root.querySelector<HTMLButtonElement>("[data-ml-select]")!.click());
  for (const type of ["pointerdown", "pointerup"]) {
    await act(async () => {
      widget.output.dispatchEvent(
        new PointerEvent(type, {
          bubbles: true,
          cancelable: true,
          button: 0,
          clientX: 130,
          clientY: 260,
          pointerId: 1,
          pointerType: "mouse",
        }),
      );
    });
  }
  await advance(1000);
}

function type(text: string) {
  const field = note()!;
  act(() => {
    field.setRangeText(text, 0, field.value.length, "end");
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

async function press(name: string) {
  const button = [...widget.root.querySelectorAll<HTMLButtonElement>("dialog button")].find(
    (item) => item.textContent === name,
  )!;
  await act(async () => button.click());
}

async function key(name: string) {
  await act(async () => {
    note()!.dispatchEvent(
      new KeyboardEvent("keydown", {
        key: name,
        bubbles: true,
        cancelable: true,
        composed: true,
      }),
    );
  });
}

async function advance(milliseconds: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(milliseconds);
  });
}

/** Commit `put` as the kernel does: the trait first, then the reply. */
async function accept(put: Put) {
  hold(put);
  widget.emit({ ...envelope(put), ok: true, revision: widget.state.revision, payload: {} });
  await advance(50);
}

/** Publish the state that holds `put`, without its reply. */
function hold(put: Put) {
  const { selection } = put.payload;
  widget.publish({
    revision: widget.state.revision + 1,
    nextLabel: `S${Number(selection.label.slice(1)) + 1}`,
    currentSelectionId: selection.id,
    selections: [
      ...widget.state.selections.filter(({ id }) => id !== selection.id),
      { ...selection, author: ANALYST, comments: [], opening: "e-opening-2" },
    ],
  });
}

async function refuse(put: Put, code: string, message: string) {
  const { revision } = widget.state;
  widget.emit({ ...envelope(put), ok: false, revision, payload: {}, error: { code, message } });
  await advance(50);
}

function envelope({ requestId }: Put) {
  return {
    protocol: "marimo-lens.response",
    version: WIDGET_TRANSPORT_VERSION,
    requestId,
  } as const;
}

function puts() {
  return widget.commands.filter((command): command is Put => command.type === "selection.put");
}

function leaving() {
  return dialog()?.textContent.includes("This note is not sent.");
}

function marker(label: string) {
  return (
    [...widget.root.querySelectorAll<HTMLButtonElement>("[data-marimo-lens-selection-id]")].find(
      (item) => item.textContent === label,
    ) ?? null
  );
}

function dialog() {
  return widget.root.querySelector("dialog");
}

function note() {
  return widget.root.querySelector<HTMLTextAreaElement>("dialog textarea");
}
