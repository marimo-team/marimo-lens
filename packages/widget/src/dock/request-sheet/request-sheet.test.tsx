import type { LensRequest } from "@marimo-lens/protocol";

import { RequestsSchema } from "@marimo-lens/protocol";
import { act } from "react";
import { parse } from "valibot";
import { afterEach, beforeEach, describe, expect, onTestFinished, test, vi } from "vite-plus/test";

import type { LensActions, LensState } from "@/context/lens-context";

import { documentIdentity } from "@/notebook/document-identity";
import { marimoSurface } from "@/notebook/marimo-surface";
import { NotebookDomAdapter } from "@/notebook/notebook-dom";
import { NotebookDomProvider } from "@/notebook/notebook-dom-context";
import { registerReceipt } from "@/receipts/receipt-registry";
import {
  chatFixture,
  interruptedFixture,
  readFixture,
  repliedFixture,
  selectionFixture,
} from "@/testing/fixtures";
import { LensTestProvider, lensActions, lensState } from "@/testing/lens";
import { render, unmountAll } from "@/testing/render";

import { RequestSheet } from ".";
import states from "../../../../protocol/tests/requests.json";

/** The requests the protocol's tests read, one in every state. */
const EVERY_STATE = parse(RequestsSchema, Object.values(states));

let dom: NotebookDomAdapter;

beforeEach(() => {
  vi.useFakeTimers({ now: new Date(2026, 6, 23, 15, 0) });
  dom = new NotebookDomAdapter(document, marimoSurface);
});

afterEach(() => {
  unmountAll();
  dom.dispose();
  document.body.replaceChildren();
  vi.useRealTimers();
});

describe("which tab lists a request", () => {
  test("lists every state once, by whether the person read it and whether it asks", () => {
    renderSheet({ requests: EVERY_STATE });
    const now = rowIds();
    renderSheet({ requests: EVERY_STATE, sheetTab: "earlier" });
    const earlier = rowIds();

    expect(new Set(now)).toEqual(
      new Set(ids(EVERY_STATE.filter((request) => request.state !== "read" || request.question))),
    );
    expect(now.length + earlier.length).toBe(EVERY_STATE.length);
    // The one read last is first.
    expect(earlier).toEqual([
      "chat-000000000008",
      "selection-7",
      "selection-6",
      "selection-2",
      "selection-1",
    ]);
  });

  test("puts replies to read and questions first, then the newest", () => {
    const mark = selectionFixture({
      id: "mark-1",
      label: "S4",
      author: { kind: "agent", name: "Claude", color: "crimson" },
      createdAt: "2026-07-23T10:30:00Z",
    });
    renderSheet({
      selections: [selectionFixture({ createdAt: "2026-07-23T10:20:00Z" }), mark],
      requests: [
        readFixture({
          id: "asks",
          openedAt: "2026-07-23T07:00:00Z",
          code: { lost: "all" },
          question: { about: "undone" },
        }),
        repliedFixture({ id: "replied", openedAt: "2026-07-23T08:00:00Z" }),
        interruptedFixture({ openedAt: "2026-07-23T10:25:00Z" }),
        chatFixture({ openedAt: "2026-07-23T10:10:00Z" }),
      ],
    });

    expect(rowIds()).toEqual([
      "replied",
      "asks",
      "mark-1",
      "interrupted-1",
      "selection-1",
      "chat-1",
    ]);
  });

  test("keeps one row's element while its request changes state", () => {
    const update = renderSheet({ selections: [selectionFixture()] });
    const first = row("selection-1");

    update({ requests: [repliedFixture()] });
    expect(row("selection-1")).toBe(first);
    update({
      requests: [readFixture({ code: { lost: "all" }, question: { about: "undone" } })],
    });
    expect(row("selection-1")).toBe(first);
  });

  test("lists a long Earlier ten rows first, then 25 more at a time", () => {
    const requests = Array.from({ length: 40 }, (_, index) => readFixture({ id: `read-${index}` }));
    renderSheet({ requests, sheetTab: "earlier" });

    expect(rowIds()).toHaveLength(10);
    act(() => button("Show 25 more").click());
    expect(rowIds()).toHaveLength(35);
    act(() => button("Show 5 more").click());
    expect(rowIds()).toHaveLength(40);
  });

  test("describes where each row lives, without a raw cell ID", () => {
    renderSheet({
      cellNames: { "cell-net": null, "cell-chart": "chart" },
      selections: [
        selectionFixture({
          id: "code",
          target: {
            kind: "code",
            cellIds: ["cell-chart"],
            lines: { start: 3, end: 4, text: "alt.Chart(net)\n.mark_line()" },
            documentId: documentIdentity(document),
            documentPath: "/",
          },
        }),
      ],
      requests: [
        repliedFixture({ id: "at-cell", receipt: { cellId: "cell-net" } }),
        interruptedFixture({ id: "deleted" }),
      ],
    });

    // Each description ends with the exact time in the browser's time zone.
    expect(place("at-cell")).toMatch(/^Unnamed cell, Jul 23, /);
    expect(place("code")).toMatch(/^chart · lines 3 to 4, Jul 14, /);
    expect(place("deleted")).toMatch(/^Jul 23, /);
  });
});

describe("a request's row", () => {
  test("leads to its receipt while the page shows it, and expands in place when it does not", () => {
    const request = repliedFixture();
    const showReceipt = vi.fn<LensActions["showReceipt"]>();
    const placed = showOnPage(request);
    renderSheet({ requests: [request] }, { showReceipt });

    expect(target("selection-1").getAttribute("aria-label")).toMatch(
      /^Show the reply to S1 at its output, Align this label, Replied, /,
    );
    act(() => target("selection-1").click());
    expect(showReceipt).toHaveBeenCalledExactlyOnceWith(request);
    expect(target("selection-1").hasAttribute("aria-expanded")).toBe(false);

    act(() => placed.leave());

    act(() => target("selection-1").click());
    expect(target("selection-1").getAttribute("aria-expanded")).toBe("true");
    expect(summary("selection-1")).toBe(request.summary);
    expect(showReceipt).toHaveBeenCalledOnce();
  });

  test.each([
    {
      name: "code Lens cannot judge",
      request: { code: { unknown: { count: 1, reason: "The cell no longer parses." } } },
      facts: ["Lens cannot tell whether 1 change still holds: The cell no longer parses."],
    },
    {
      name: "kept changes that may not reach the output",
      request: { code: { unreached: { count: 2, reason: "A later statement rebinds `net`." } } },
      facts: ["2 kept changes may not reach the output: A later statement rebinds `net`."],
    },
    {
      name: "a lost change a person still wants",
      request: {
        code: { lost: "all", lostBy: { kind: "file", at: today(13, 30) } },
        standing: { value: "confirmed", by: "Ana", at: today(13, 35) },
      },
      facts: [
        "S1's change was undone by a change to the notebook file.",
        "Ana said at 1:35 PM that this is still wanted.",
      ],
    },
    {
      name: "an earlier request it undid",
      request: { undid: [{ request: "selection-0", label: "S0", author: "Ben" }] },
      facts: ["This undid S0 from Ben."],
    },
  ] satisfies Array<{ name: string; request: Partial<Read>; facts: Array<string> }>)(
    "says in its details about $name",
    ({ request, facts }) => {
      renderSheet({ requests: [readFixture(request)], sheetTab: "earlier" });

      act(() => target("selection-1").click());

      expect(
        Array.from(
          document.querySelectorAll("[data-marimo-lens-request-fact]"),
          (fact) => fact.textContent,
        ),
      ).toEqual(facts);
    },
  );

  test("reopens what still has its selection, and names who left an interrupted one", () => {
    const interrupted = interruptedFixture();
    const reopen = vi.fn<LensActions["reopen"]>();
    renderSheet(
      { requests: [interrupted, readFixture({ selection: undefined, ...ASKS })] },
      { reopen },
    );

    expect(row("selection-1").querySelector("[data-marimo-lens-reopen]")).toBeNull();
    act(() =>
      row("interrupted-1").querySelector<HTMLElement>("[data-marimo-lens-reopen]")?.click(),
    );
    expect(reopen).toHaveBeenCalledExactlyOnceWith(interrupted);
    expect(row("interrupted-1").querySelector("[data-marimo-lens-status]")?.textContent).toBe(
      "Interrupted",
    );
    act(() => {
      row("interrupted-1")
        .querySelector("[data-marimo-lens-row-note]")!
        .dispatchEvent(new MouseEvent("pointerover", { bubbles: true }));
      vi.advanceTimersByTime(400);
    });
    expect(document.querySelector('[role="tooltip"]')?.textContent).toMatch(
      /\nAsked by Ana in a kernel that stopped$/,
    );
  });
});

describe("the question whether a request is still wanted", () => {
  test.each([
    ["selection-3", "S3's change was undone by “Put the refunds back”. Is S3 still wanted?"],
    ["selection-4", "Claude took “put the cents back” as no longer wanted. Is that right for S4?"],
    ["selection-5", "Ana still wants S5, Ben does not. Is it still wanted?"],
    [
      "selection-12",
      "S12's change was partly undone by an edit in the notebook. Is S12 still wanted?",
    ],
  ])("says why Lens asks about %s", (id, text) => {
    renderSheet({ requests: EVERY_STATE });

    expect(question(id)?.querySelector("p")?.textContent).toBe(text);
  });

  test("names standings recorded apart, whatever each person said", () => {
    const at = "2026-07-23T08:00:00Z";
    renderSheet({
      requests: [
        readFixture({
          question: {
            about: "disagreement",
            said: [
              { standing: null, by: "Cy", at },
              { standing: "withdrawn", by: "Ben", at },
            ],
          },
        }),
      ],
    });

    expect(question("selection-1")?.textContent).toMatch(
      /^Ben no longer wants S1, Cy left it open\. Is it still wanted\?/,
    );
  });

  test.each([
    ["Still wanted", "confirmed"],
    ["No longer wanted", "withdrawn"],
    ["Not now", null],
  ] as const)("answers %s with %s", (text, standing) => {
    const request = readFixture(ASKS);
    const answer = vi.fn<LensActions["answer"]>();
    renderSheet({ requests: [request] }, { answer });

    act(() => button(text).click());

    expect(answer).toHaveBeenCalledExactlyOnceWith(request, standing);
  });

  test("shows the undone request's own question on the reply that undid it", () => {
    const answer = vi.fn<LensActions["answer"]>();
    renderSheet({ requests: EVERY_STATE }, { answer });
    const undoing = "chat-00000000000a";
    expect(row(undoing).querySelector("[data-marimo-lens-status]")?.textContent).toBe("Undid S3");

    act(() => target(undoing).click());

    const shown = row(undoing).querySelector("[data-marimo-lens-question]");
    expect(shown?.textContent).toBe(question("selection-3")?.textContent);
    act(() =>
      shown?.querySelector<HTMLButtonElement>('[data-marimo-lens-answer="confirmed"]')?.click(),
    );
    expect(answer).toHaveBeenCalledExactlyOnceWith(
      EVERY_STATE.find(({ id }) => id === "selection-3"),
      "confirmed",
    );
  });
});

test("focus moves to the row beside one that leaves, and to the tab after the last", () => {
  const first = repliedFixture({ id: "first", openedAt: "2026-07-23T09:00:00Z" });
  const second = repliedFixture({ id: "second", openedAt: "2026-07-23T08:00:00Z" });
  const update = renderSheet({ requests: [first, second] });

  act(() => markRead("first").focus());
  update({ requests: [readFixture({ id: "first" }), second] });
  expect(document.activeElement).toBe(target("second"));

  act(() => markRead("second").focus());
  update({ requests: [readFixture({ id: "first" }), readFixture({ id: "second" })] });
  expect(document.activeElement).toBe(document.querySelector('[data-marimo-lens-tab="now"]'));

  act(() => void vi.advanceTimersByTime(200));
  expect(rowIds()).toEqual([]);
});

type Read = Extract<LensRequest, { state: "read" }>;

const ASKS: Partial<Read> = { code: { lost: "all" }, question: { about: "undone" } };

/** Today at a local time. */
function today(hour: number, minute: number): string {
  return new Date(2026, 6, 23, hour, minute).toISOString();
}

/** Render the sheet. The returned function renders it again with another state. */
function renderSheet(state: Partial<LensState>, actions: Partial<LensActions> = {}) {
  unmountAll();
  const sheet = (next: Partial<LensState>) => (
    <NotebookDomProvider adapter={dom}>
      <LensTestProvider
        state={lensState({ ...next, sheetOpen: true })}
        actions={lensActions(actions)}
      >
        <RequestSheet ref={null} open notice={null} animated={false} />
      </LensTestProvider>
    </NotebookDomProvider>
  );
  const { rerender } = render(sheet(state));
  return (next: Partial<LensState>) => rerender(sheet(next));
}

/** Show the receipt of `request` on the page until the returned `leave` runs. */
function showOnPage(request: LensRequest) {
  const card = document.createElement("article");
  card.getBoundingClientRect = () => new DOMRect(0, 0, 320, 48);
  document.body.append(card);
  const release = registerReceipt(document, request.opening, { element: card, open: () => {} });
  onTestFinished(release);
  return {
    leave: () => {
      card.remove();
      release();
    },
  };
}

function ids(requests: ReadonlyArray<LensRequest>): Array<string> {
  return requests.map(({ id }) => id);
}

/** The requests the open tab lists in order, without rows on their way out. */
function rowIds(): Array<string | undefined> {
  return Array.from(
    document.querySelectorAll<HTMLElement>("[data-marimo-lens-request-id]:not([aria-hidden])"),
    (item) => item.dataset.marimoLensRequestId,
  );
}

function row(id: string): HTMLElement {
  const found = document.querySelector<HTMLElement>(`[data-marimo-lens-request-id="${id}"]`);
  if (!found) {
    throw new Error(`The sheet lists no ${id}`);
  }
  return found;
}

function markRead(id: string): HTMLButtonElement {
  return row(id).querySelector<HTMLButtonElement>("[data-marimo-lens-mark-read]")!;
}

/** Where the row's description says its request lives, and when it was made. */
function place(id: string) {
  const described = row(id).querySelector("[aria-describedby]")?.getAttribute("aria-describedby");
  return document.getElementById(described ?? "")?.textContent;
}

function target(id: string): HTMLButtonElement {
  return row(id).querySelector<HTMLButtonElement>("[data-marimo-lens-row-target]")!;
}

function summary(id: string) {
  return row(id).querySelector("[data-marimo-lens-request-summary]")?.textContent;
}

function question(id: string): HTMLElement | null {
  return row(id).querySelector<HTMLElement>(`[data-marimo-lens-question="${id}"]`);
}

function button(text: string): HTMLButtonElement {
  const found = Array.from(document.querySelectorAll("button")).find(
    (candidate) => candidate.textContent === text,
  );
  if (!found) {
    throw new Error(`No button reads ${text}`);
  }
  return found;
}
