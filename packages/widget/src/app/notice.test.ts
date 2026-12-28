import { NO_AGENTS, WIDGET_TRANSPORT_VERSION } from "@marimo-lens/protocol";
import { act } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vite-plus/test";

import { bindViewIdentity } from "@/notebook/document-identity";
import { NotebookDomAdapter } from "@/notebook/notebook-dom";
import { pageSurface } from "@/notebook/page-surface";
import { whereabouts } from "@/selection/whereabouts";
import { readFixture, repliedFixture, selectionFixture } from "@/testing/fixtures";
import { modelWidget } from "@/testing/model-widget";

type Widget = ReturnType<typeof modelWidget>;

const S2 = readFixture({
  id: "selection-2",
  label: "S2",
  note: "Drop the refunds",
  question: {
    about: "answer",
    standing: "confirmed",
    quote: "Keep it",
    at: "2026-07-23T08:10:00Z",
    by: "Claude",
  },
});
const CLAUDE = { id: "agent-1", name: "Claude Code" };
const REFUSED = "The kernel refused this.";

let widget: Widget;

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.setItem("marimo-lens:dock-expanded:v1", "true");
});

afterEach(() => {
  widget.close();
  localStorage.clear();
  vi.useRealTimers();
});

describe("a refused action shows its error at the dock and in the live region", () => {
  const actions: Array<[string, () => Promise<void>, string]> = [
    ["remove", () => row("Remove S1"), "S1 could not be removed."],
    ["reopen", () => row("Reopen"), "S2 could not be reopened."],
    ["adjust", nudge, "S1 could not be adjusted."],
    ["mark read", () => row("Mark read"), "The reply could not be marked read."],
    ["answer", () => row("Still wanted"), "The answer for S2 could not be saved."],
    ["stop writing", stopWriting, "Lens could not stop writing."],
  ];
  test.each(actions)("%s", async (_name, act, failed) => {
    widget = modelWidget({
      _requests: [S2, repliedFixture({ id: "selection-3", label: "S3" })],
      _record: { keeps: "notebook", path: "__marimo__/lens/sales.py.jsonl" },
      _cell_names: { "cell-1": null },
    });
    await act();
    await refuse();
    expect(shown()).toContain(`${failed} ${REFUSED}`);
    expect(spoken()).toBe(`${failed} ${REFUSED}`);
    await press("Close message");
    expect(shown()).toBeUndefined();
  });
});

test("a pending answer on an earlier opening leaves the next reply unread", async () => {
  widget = modelWidget({ _requests: [S2] });
  await row("Still wanted");
  expect(widget.commands).toMatchObject([
    {
      type: "standing.set",
      payload: { requestId: S2.id, opening: S2.opening, standing: "confirmed" },
    },
  ]);
  const newer = repliedFixture({
    id: S2.id,
    label: S2.label,
    opening: "e-reopened",
    note: S2.note,
  });
  widget.set("_requests", [newer]);
  expect(buttons()).toContain("Mark read");
  await refuse();
  expect(buttons()).toContain("Mark read");
  expect(shown()).toContain("The answer for S2 could not be saved.");
});

test("a target on another page is named where the person looked for it", async () => {
  widget = modelWidget({ _cell_names: { "cell-1": "revenue" } });
  widget.publish({
    ...widget.state,
    revision: 5,
    selections: [
      selectionFixture({
        target: {
          kind: "dom",
          cellIds: ["cell-1"],
          sources: [{ cellId: "cell-1", selector: null }],
          domSelector: "#revenue",
          documentId: "document:b",
          documentPath: "/b",
          hostPage: true,
        },
      }),
    ],
  });
  await openSheet();
  const button = widget.root.querySelector<HTMLButtonElement>("[data-marimo-lens-row-target]")!;
  expect(button.textContent).toContain("On the page /b");
  await act(async () => button.click());
  expect(shown()).toContain("S1 is now current for your agent. It is on the page /b.");
});

test("a target made in marimo's editor is named so on a host page", () => {
  const editor = { ...S2.selection!.target, documentId: "document:editor", documentPath: "/" };
  const release = bindViewIdentity(document, { viewKey: "report", hostPage: true });
  const dom = new NotebookDomAdapter(document, pageSurface);
  try {
    expect(whereabouts(editor, dom)).toBe("in marimo's editor");
    expect(whereabouts({ ...editor, viewKey: "slides", hostPage: true }, dom)).toBe(
      "in the view slides",
    );
  } finally {
    dom.dispose();
    release();
  }
});

describe("after Done the dock says where the request is", () => {
  test("waiting for an agent, with the way to connect one, then sent to it", async () => {
    widget = modelWidget({
      _agents: { ...NO_AGENTS, messaging: true, pair: "Pair with notebook nb-1" },
    });
    await done();
    expect(shown()).toContain("S1 waits for an agent.");
    expect(spoken()).toBe("S1 waits for an agent.");
    expect(buttons()).toContain("Copy agent prompt");

    widget.set("_agents", {
      ...NO_AGENTS,
      messaging: true,
      agents: [CLAUDE],
      recipient: CLAUDE.id,
      deliveries: {
        "selection-1": { state: "sent", agent: "Claude Code", at: "2026-07-23T08:00:00Z" },
      },
    });
    expect(shown()).toContain("S1 sent to Claude Code.");
    expect(spoken()).toBe("S1 sent to Claude Code.");
    await advance(6100);
    expect(shown()).toBeUndefined();
  });

  test("nothing once the request closes", async () => {
    widget = modelWidget({ _agents: { ...NO_AGENTS, messaging: true } });
    await done();
    expect(shown()).toContain("S1 waits for an agent.");
    widget.publish({ ...widget.state, revision: 6, selections: [], currentSelectionId: null });
    expect(shown()).toBeUndefined();
    expect(spoken()).toBe("");
  });

  test.each(["beside its output", "behind a reveal"])(
    "nothing once an agent works on it %s",
    async (where) => {
      widget = modelWidget({ _agents: { ...NO_AGENTS, messaging: true } });
      await done();
      if (where === "behind a reveal") {
        widget.emit({
          protocol: "marimo-lens.event",
          version: WIDGET_TRANSPORT_VERSION,
          type: "attention.reveal",
          payload: { id: "held", steps: [{ address: { kind: "cell", cellId: "cell-1" } }] },
        });
      }
      expect(shown()).toContain("S1 waits for an agent.");
      widget.emit({
        protocol: "marimo-lens.event",
        version: WIDGET_TRANSPORT_VERSION,
        type: "attention.activity.start",
        payload: {
          activityId: widget.selection.opening!,
          address: {
            kind: "selection",
            selectionId: "selection-1",
            revision: widget.state.revision,
            label: "S1",
            target: widget.state.selections[0].target,
          },
        },
      });
      await advance(50);
      expect(shown()).toBeUndefined();
    },
  );

  test("what to tell an agent where Lens cannot message one", async () => {
    widget = modelWidget();
    await done();
    expect(shown()).toContain("S1 saved. Ask your agent to “address my Lens selection.”");
  });
});

test("a change the kernel has not answered says that it waits", async () => {
  widget = modelWidget();
  await openSheet();
  await press("Remove S1");
  expect(shown()).toBeUndefined();
  await advance(2100);
  expect(shown()).toContain("Waiting for the kernel.");
  await refuse();
  expect(shown()).toContain(`S1 could not be removed. ${REFUSED}`);
});

async function done() {
  const marker = widget.root.querySelector<HTMLButtonElement>("[data-marimo-lens-selection-id]")!;
  await act(async () => marker.click());
  await press("Done");
  const command = widget.commands.at(-1)!;
  widget.publish({ ...widget.state, revision: widget.state.revision + 1 });
  widget.emit({ ...envelope(command.requestId), ok: true, payload: {} });
  await advance(50);
}

async function refuse() {
  const command = widget.commands.at(-1)!;
  widget.emit({
    ...envelope(command.requestId),
    ok: false,
    payload: {},
    error: { code: "refused", message: REFUSED },
  });
  await advance(50);
}

function envelope(requestId: string) {
  return {
    protocol: "marimo-lens.response",
    version: WIDGET_TRANSPORT_VERSION,
    requestId,
    revision: widget.state.revision,
  } as const;
}

async function openSheet() {
  await act(async () => widget.root.querySelector<HTMLButtonElement>("[data-ml-list]")!.click());
}

async function row(name: string) {
  await openSheet();
  await press(name);
}

async function stopWriting() {
  await openSheet();
  await press("Stop writing");
  await act(async () =>
    widget.root.querySelector<HTMLButtonElement>("[data-marimo-lens-record-stop]")!.click(),
  );
}

/** Move the marker with the pointer. */
async function nudge() {
  const marker = widget.root.querySelector<HTMLButtonElement>("[data-marimo-lens-selection-id]")!;
  Object.assign(marker, {
    setPointerCapture: () => {},
    hasPointerCapture: () => true,
    releasePointerCapture: () => {},
  });
  for (const [type, x] of [
    ["pointerdown", 130],
    ["pointermove", 180],
    ["pointerup", 180],
  ] as const) {
    await act(async () => {
      marker.dispatchEvent(
        new PointerEvent(type, {
          bubbles: true,
          cancelable: true,
          composed: true,
          button: 0,
          clientX: x,
          clientY: 260,
          pointerId: 1,
          isPrimary: true,
        }),
      );
    });
  }
}

async function press(name: string) {
  const button = [...widget.root.querySelectorAll<HTMLButtonElement>("button")].find(
    (item) => (item.getAttribute("aria-label") ?? item.textContent) === name,
  );
  if (!button) {
    throw new Error(`No ${name} button among ${buttons().join(", ")}`);
  }
  await act(async () => button.click());
}

function buttons() {
  return [...widget.root.querySelectorAll("button")].map(
    (item) => item.getAttribute("aria-label") ?? item.textContent,
  );
}

async function advance(milliseconds: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(milliseconds);
  });
}

function shown() {
  return widget.root.querySelector("[data-marimo-lens-notice]")?.textContent ?? undefined;
}

function spoken() {
  return widget.root.querySelector("output[data-marimo-lens-status]")?.textContent;
}
