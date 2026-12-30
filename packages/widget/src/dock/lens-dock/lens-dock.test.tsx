import type { Agents, LensRequest } from "@marimo-lens/protocol";
import type { ReactNode } from "react";

import { NO_AGENTS } from "@marimo-lens/protocol";
import { act, useState } from "react";
import { afterEach, beforeEach, describe, expect, onTestFinished, test, vi } from "vite-plus/test";

import type { LensActions, LensState } from "@/context/lens-context";

import { LensDock } from "@/dock/lens-dock";
import { documentIdentity } from "@/notebook/document-identity";
import { marimoSurface } from "@/notebook/marimo-surface";
import { NotebookDomAdapter } from "@/notebook/notebook-dom";
import { NotebookDomProvider } from "@/notebook/notebook-dom-context";
import { registerReceipt } from "@/receipts/receipt-registry";
import {
  chatFixture,
  deferred,
  interruptedFixture,
  readFixture,
  repliedFixture,
  selectionFixture,
} from "@/testing/fixtures";
import { LensTestProvider, lensActions, lensState } from "@/testing/lens";
import { render, unmountAll } from "@/testing/render";

let notebookDom: NotebookDomAdapter | null = null;

const EXPANDED = "marimo-lens:dock-expanded:v1";

// Most scenarios start from the bar, as when the analyst left Lens open.
beforeEach(() => localStorage.setItem(EXPANDED, "true"));

afterEach(() => {
  notebookDom?.dispose();
  notebookDom = null;
  document.body.replaceChildren();
  localStorage.clear();
  vi.unstubAllGlobals();
});

describe("Lens dock position", () => {
  test("starts as a tab on top of marimo's control column, right-aligned with it", () => {
    localStorage.removeItem(EXPANDED);
    const release = paneWithControls();
    // marimo's buttons are 41.6 by 34.4 px at its 14.4 px root font size.
    const restore = dockSize(41.6, 34.4);
    try {
      renderDock();
      expect(findButton("Expand Lens")).not.toBeNull();
      expect(findButton("Select a target")).toBeNull();
      // The column spans 964 to 1004 across and starts at 300, its 6 px gap below the tab.
      expect(dockCorner()).toEqual({ x: 1004 - 41.6, y: 300 - 6 - 34.4 });
    } finally {
      restore();
      release();
    }
  });

  test("opens into a bar that keeps the tab's right and bottom edges", () => {
    localStorage.removeItem(EXPANDED);
    const release = paneWithControls();
    const restore = dockSize(
      (dock) => (dock.getAttribute("data-expanded") === "true" ? 158 : 42),
      (dock) => (dock.getAttribute("data-expanded") === "true" ? 40 : 34),
    );
    try {
      renderDock();
      expect(dockCorner()).toEqual({ x: 1004 - 42, y: 300 - 6 - 34 });
      act(() => findButton("Expand Lens")!.click());
      expect(dockCorner()).toEqual({ x: 1004 - 158, y: 300 - 6 - 40 });
      act(() => findButton("Collapse Lens")!.click());
      expect(dockCorner()).toEqual({ x: 1004 - 42, y: 300 - 6 - 34 });
    } finally {
      restore();
      release();
    }
  });

  test("rests in the bottom-right corner of a page without marimo's controls", () => {
    localStorage.removeItem(EXPANDED);
    const restore = dockSize(44, 36);
    try {
      renderDock();
      // jsdom's window is 1024 by 768, and the dock keeps 16 px from its edges.
      expect(dockCorner()).toEqual({ x: 1024 - 16 - 44, y: 768 - 16 - 36 });
    } finally {
      restore();
    }
  });

  test("returns to its resting place on Home after the analyst moved it", () => {
    const release = paneWithControls();
    const restore = dockSize(158, 40);
    try {
      renderDock();
      const rest = dockCorner();
      expect(rest).toEqual({ x: 1004 - 158, y: 300 - 6 - 40 });
      dragDock({ x: 200, y: 200 });
      expect(dockCorner()).toEqual({ x: 200, y: 200 });

      unmountAll();
      renderDock();
      expect(dockCorner()).toEqual({ x: 200, y: 200 });
      const bar = dockBar();
      act(() => bar.focus());
      pressKey(bar, "Home");
      expect(dockCorner()).toEqual(rest);

      unmountAll();
      renderDock();
      expect(dockCorner()).toEqual(rest);
    } finally {
      restore();
      release();
    }
  });

  test("remembers whether the analyst left Lens open", () => {
    localStorage.removeItem(EXPANDED);
    renderDock();
    act(() => findButton("Expand Lens")!.click());
    expect(findButton("Select a target")).not.toBeNull();

    unmountAll();
    renderDock();
    expect(findButton("Select a target")).not.toBeNull();
    act(() => findButton("Collapse Lens")!.click());

    unmountAll();
    renderDock();
    expect(findButton("Expand Lens")).not.toBeNull();
  });

  test("rests beside marimo's outline once its bars reach the resting place", async () => {
    localStorage.removeItem(EXPANDED);
    const release = paneWithControls();
    const restore = dockSize(40, 34);
    const outline = document.createElement("div");
    outline.innerHTML = "<div data-outline-list></div><div></div>";
    let bottom = 220;
    outline.lastElementChild!.getBoundingClientRect = () => new DOMRect(972, 180, 20, bottom - 180);
    document.getElementById("App")!.append(outline);
    try {
      renderDock();
      expect(dockCorner()).toEqual({ x: 1004 - 40, y: 300 - 6 - 34 });

      bottom = 280;
      await act(async () => {
        outline.lastElementChild!.append(document.createElement("button"));
        await nextFrame();
      });
      // The outline with its 6 px gap starts at 966, and the column below it at 958.
      expect(dockCorner()).toEqual({ x: 966 - 40, y: 300 - 6 - 34 });
    } finally {
      restore();
      release();
    }
  });

  test("keeps a dropped dock beside marimo's floating controls, never under them", () => {
    const release = paneWithControls();
    const restore = dockSize(158, 40);
    try {
      renderDock();
      dragDock({ x: 900, y: 600 });
      // The column with its 6 px gap spans 958 to 1010 across, 294 to 706 down.
      expect(dockCorner()).toEqual({ x: 958 - 158, y: 600 });

      unmountAll();
      renderDock();
      expect(dockCorner()).toEqual({ x: 958 - 158, y: 600 });
    } finally {
      restore();
      release();
    }
  });
});

/**
 * A marimo pane filling jsdom's 1024 by 768 window, with marimo's control
 * column 20 px from its right edge, where marimo places it. Returns the
 * host's release.
 */
function paneWithControls() {
  const app = document.createElement("main");
  app.id = "App";
  app.getBoundingClientRect = () => new DOMRect(0, 0, 1024, 768);
  const host = document.createElement("span");
  app.append(host);
  const controls = document.createElement("div");
  controls.dataset.testid = "chrome-controls-bottom-right";
  controls.getBoundingClientRect = () => new DOMRect(964, 300, 40, 400);
  // marimo spaces its buttons `gap-2`, which Lens keeps from the column too.
  controls.style.rowGap = "6px";
  document.body.append(app, controls);
  notebookDom = new NotebookDomAdapter(document, marimoSurface);
  return notebookDom.registerHost(host);
}

function nextFrame() {
  return new Promise<void>((resolve) => {
    requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
  });
}

type DockSize = number | ((dock: Element) => number);

/** Give the dock the size the browser lays it out at, which jsdom does not. */
function dockSize(width: DockSize, height: DockSize) {
  const original = Object.getOwnPropertyDescriptor(Element.prototype, "getBoundingClientRect")!;
  const rect = Element.prototype.getBoundingClientRect;
  const size = (value: DockSize, dock: Element) =>
    typeof value === "number" ? value : value(dock);
  Object.defineProperty(Element.prototype, "getBoundingClientRect", {
    configurable: true,
    writable: true,
    value(this: Element) {
      if (!this.hasAttribute("data-marimo-lens-dock")) {
        return rect.call(this);
      }
      return new DOMRect(0, 0, size(width, this), size(height, this));
    },
  });
  return () => {
    Object.defineProperty(Element.prototype, "getBoundingClientRect", original);
  };
}

type StateOverrides = Partial<LensState>;

const claude = { kind: "agent", name: "Claude", color: "crimson" } as const;

/**
 * One of every kind of row, each made at its own time: a mark at 07:59, a
 * selection at 07:57, a reply at a cell at 07:55, a chat at 07:50, and a chat
 * reply without a place at 07:45.
 */
function everyKind(): StateOverrides {
  const mark = selectionFixture({
    id: "mark-1",
    label: "S2",
    note: "Central dips here.",
    author: claude,
    createdAt: "2026-07-23T07:59:00Z",
  });
  const asked = selectionFixture({
    id: "selection-3",
    label: "S3",
    note: "Sort by name",
    createdAt: "2026-07-23T07:57:00Z",
  });
  return {
    selections: [mark, asked],
    requests: [
      repliedFixture({
        id: "chat-2",
        channel: "chat",
        label: undefined,
        receipt: undefined,
        note: "Why is Central low?",
        openedAt: "2026-07-23T07:45:00Z",
      }),
      chatFixture(),
      repliedFixture({ openedAt: "2026-07-23T07:55:00Z" }),
    ],
    cellNames: { "cell-1": "revenue" },
    sheetOpen: true,
  };
}

/** Every kind of row with a question about undone code, and a request in Earlier. */
function everyRow(): StateOverrides {
  const state = everyKind();
  return {
    ...state,
    requests: [
      readFixture({ id: "read", label: "S4", note: "Label the axis" }),
      readFixture({
        id: "undone",
        label: "S5",
        note: "Drop refunds",
        code: { lost: "all" },
        question: { about: "undone" },
      }),
      ...(state.requests ?? []),
    ],
  };
}

describe("Lens dock", () => {
  test.each<{ state: StateOverrides; label: string; waiting: boolean }>([
    {
      state: { selections: [selectionFixture()], requests: [chatFixture()] },
      label: "2 open",
      waiting: false,
    },
    { state: { requests: [repliedFixture()] }, label: "1 replied", waiting: true },
    { state: { requests: [readFixture()] }, label: "1 earlier", waiting: false },
    { state: { requests: [interruptedFixture()] }, label: "1 interrupted", waiting: false },
    {
      state: { requests: [readFixture({ code: { lost: "all" }, question: { about: "undone" } })] },
      label: "1 to answer",
      waiting: true,
    },
    {
      state: everyRow(),
      label: "1 to answer, 2 replied, 1 agent mark, 2 open, 1 earlier",
      waiting: true,
    },
  ])(
    "names the items and signals a reply to read or a question to answer on $label",
    ({ state, label, waiting }) => {
      renderDock({ ...state, sheetOpen: false });

      expect(requestsTrigger()?.getAttribute("aria-label")).toBe(`Requests, ${label}`);
      expect(document.querySelector("[data-marimo-lens-dock-badge]") !== null).toBe(waiting);
      act(() => findButton("Collapse Lens")?.click());
      expect(findButton(`Expand Lens, ${label}`)).not.toBeNull();
      expect(document.querySelector("[data-marimo-lens-dock-badge]") !== null).toBe(waiting);
    },
  );

  test("keeps the requests button in place, disabled while the sheet has nothing to list", () => {
    const placing = selectionFixture({
      id: "mark-1",
      author: claude,
      snapshot: { status: "pending" },
    });
    renderDock({ selections: [placing] });

    expect(requestsTrigger()?.disabled).toBe(true);
    expect(requestsTrigger()?.getAttribute("aria-label")).toBe("Requests");
    expect(document.querySelector("[data-marimo-lens-dock-badge]")).toBeNull();
    act(() => findButton("Collapse Lens")?.click());
    expect(findButton("Expand Lens")).not.toBeNull();
  });

  test("moves focus between the expanded and collapsed entry points without arming", () => {
    renderStatefulDock();

    act(() => findButton("Collapse Lens")!.click());

    const open = findButton("Expand Lens")!;
    expect(document.activeElement).toBe(open);
    act(() => open.click());

    const select = findButton("Select a target");
    expect(document.activeElement).toBe(select);
    expect(select?.getAttribute("aria-pressed")).toBe("false");
  });

  test("keeps Option or Alt+L as a one-way entry into selection mode", () => {
    const cell = document.createElement("button");
    cell.type = "button";
    document.body.append(cell);
    renderStatefulDock();
    cell.focus();

    const enter = pressLensShortcut(cell);
    expect(enter.defaultPrevented).toBe(true);
    let select = findButton("Cancel selection mode")!;
    expect(document.activeElement).toBe(select);
    expect(select.getAttribute("aria-pressed")).toBe("true");
    expect(select.getAttribute("aria-keyshortcuts")).toContain("Alt+L");

    const repeat = pressLensShortcut(select, { repeat: true });
    expect(repeat.defaultPrevented).toBe(true);
    expect(select.getAttribute("aria-pressed")).toBe("true");

    cell.focus();
    const refocus = pressLensShortcut(cell);
    expect(refocus.defaultPrevented).toBe(true);
    select = findButton("Cancel selection mode")!;
    expect(document.activeElement).toBe(select);

    act(() => findButton("Collapse Lens")?.click());
    const open = findButton("Expand Lens")!;
    expect(document.activeElement).toBe(open);

    pressLensShortcut(open);
    select = findButton("Cancel selection mode")!;
    expect(document.activeElement).toBe(select);
  });

  test("leaves Option or Alt+L to a field where it types a letter", () => {
    const field = document.createElement("textarea");
    document.body.append(field);
    renderStatefulDock();
    field.focus();

    const typed = pressLensShortcut(field);
    expect(typed.defaultPrevented).toBe(false);
    expect(document.activeElement).toBe(field);
    expect(findButton("Select a target")).not.toBeNull();
  });

  test("enters selection mode from a same-origin output iframe", () => {
    const output = document.createElement("div");
    output.id = "output-cell-1";
    output.getBoundingClientRect = () => new DOMRect(0, 0, 400, 240);
    const iframe = document.createElement("iframe");
    output.append(iframe);
    document.body.append(output);
    const body = iframe.contentDocument?.body;
    if (!body) {
      throw new Error("Iframe fixture unavailable");
    }
    body.innerHTML = '<a href="#top">Top</a>';
    const link = body.querySelector("a")!;

    renderStatefulDock();
    link.focus();

    const enter = pressLensShortcut(link);
    expect(enter.defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(findButton("Cancel selection mode"));
  });

  test("leaves the selection shortcut untouched while interactions are locked", () => {
    const toggleArmed = vi.fn<LensActions["toggleArmed"]>();
    renderDock({ interactionLocked: true }, { toggleArmed });
    act(() => findButton("Collapse Lens")?.click());
    const input = document.createElement("input");
    document.body.append(input);
    input.focus();

    const enter = pressLensShortcut(input);

    expect(enter.defaultPrevented).toBe(false);
    expect(findButton("Expand Lens")).not.toBeNull();
    expect(document.activeElement).toBe(input);
    expect(toggleArmed).not.toHaveBeenCalled();
  });

  test("leaves other Alt combinations available to marimo", () => {
    renderDock();

    expect(pressKey(document.body, "l", { code: "KeyL" }).defaultPrevented).toBe(false);
    expect(
      pressKey(document.body, "L", { altKey: true, code: "KeyL", shiftKey: true }).defaultPrevented,
    ).toBe(false);
  });

  test("opens on the first selection and closes with the list button", () => {
    renderStatefulDock({
      selections: [selectionFixture({ note: "" })],
      currentSelectionId: "selection-1",
    });

    const listTrigger = requestsTrigger()!;
    act(() => listTrigger.click());
    expect(document.activeElement?.getAttribute("aria-current")).toBe("true");
    expect(document.activeElement?.getAttribute("aria-label")).toBe(
      "Current selection S1, No note added, not on this page now",
    );

    act(() => listTrigger.click());
    expect(document.querySelector("[data-marimo-lens-requests]")).toBeNull();
  });

  test.each(["now", "earlier"] as const)(
    "keeps the image and action columns on every %s row, with each action in its column",
    (tab) => {
      renderDock({ ...everyRow(), sheetTab: tab });
      const rows = Array.from(
        document.querySelectorAll<HTMLElement>("[data-marimo-lens-request-row]"),
      );

      expect(rows.length).toBeGreaterThan(0);
      const columns = rows.map((row) => {
        const action = row.querySelector<HTMLElement>("[data-marimo-lens-row-action]");
        return {
          images: row.querySelectorAll("[data-marimo-lens-row-image]").length,
          actions: row.querySelectorAll("[data-marimo-lens-row-action]").length,
          action: action?.querySelector("button")?.getAttribute("aria-label") ?? null,
        };
      });
      expect(columns.every(({ images, actions }) => images === 1 && actions === 1)).toBe(true);
      expect(columns.map(({ action }) => action)).toEqual(
        tab === "now"
          ? ["Mark read", "Mark read", "Reopen", "Mark read", "Remove S3", null]
          : ["Reopen"],
      );
    },
  );

  test.each(["now", "earlier"] as const)(
    "describes each %s Mark read and Reopen by the row it acts on",
    (tab) => {
      renderDock({ ...everyRow(), sheetTab: tab });
      const controls = Array.from(
        document.querySelectorAll<HTMLButtonElement>("[data-marimo-lens-row-action] button"),
      ).filter((button) =>
        ["Mark read", "Reopen"].includes(button.getAttribute("aria-label") ?? ""),
      );

      expect(controls.length).toBeGreaterThan(0);
      expect(
        controls.map((button) => {
          const target = button
            .closest("[data-marimo-lens-request-row]")
            ?.querySelector(`[id="${button.getAttribute("aria-describedby")}"]`);
          return target?.hasAttribute("data-marimo-lens-row-target") ? "own row" : null;
        }),
      ).toEqual(controls.map(() => "own row"));
    },
  );

  test("says on the requests button which agent receives requests", () => {
    const update = renderDock({ agents: agentsView([CLAUDE]) });
    const trigger = requestsTrigger()!;
    const description = () =>
      document.getElementById(trigger.getAttribute("aria-describedby") ?? "")?.textContent;

    expect(description()).toBe("Claude Code connected");

    update({ agents: agentsView([CLAUDE, CODEX]) });
    expect(description()).toBe("2 agents connected");

    update({ agents: agentsView([]) });
    expect(description()).toBe("No agent connected");
  });

  test("lets the analyst choose the agent once several are connected", () => {
    const chooseAgent = vi.fn<LensActions["chooseAgent"]>();
    const update = renderDock(
      { selections: [selectionFixture()], sheetOpen: true, agents: agentsView([CLAUDE]) },
      { chooseAgent },
    );
    expect(document.querySelector("[data-marimo-lens-agents-notice]")).toBeNull();

    update({
      selections: [selectionFixture()],
      sheetOpen: true,
      agents: agentsView([CLAUDE, CODEX]),
    });
    const choice = document.querySelector<HTMLSelectElement>("[data-marimo-lens-agent-choice]")!;
    expect(Array.from(choice.options, (option) => option.text)).toEqual([
      "Pick an agent",
      "Claude Code",
      "Codex",
    ]);
    act(() => {
      choice.value = CODEX.id;
      choice.dispatchEvent(new Event("change", { bubbles: true }));
    });

    expect(chooseAgent).toHaveBeenCalledWith(CODEX.id);
  });

  test("shows the chosen agent's icon and keeps same-name recipients distinct", () => {
    const other = { ...CODEX, id: "second" };
    renderDock({
      selections: [selectionFixture()],
      sheetOpen: true,
      agents: { ...agentsView([CODEX, other]), chosen: other.id, recipient: other.id },
    });

    const choice = document.querySelector<HTMLSelectElement>("[data-marimo-lens-agent-choice]")!;
    expect(choice.selectedOptions[0]?.text).toBe("Codex (second)");
    expect(choice.labels?.[0]?.textContent).toBe("Send to");
    expect(
      document.querySelector(
        '[data-marimo-lens-agents-notice] [data-marimo-lens-agent-icon="codex"]',
      ),
    ).not.toBeNull();
  });

  test("says where requests wait when no agent can receive them", () => {
    const update = renderDock({
      selections: [selectionFixture()],
      sheetOpen: true,
      agents: agentsView([]),
    });
    expect(agentNotice()).toBe("Waiting for an agent");

    update({ requests: [repliedFixture()], sheetOpen: true, agents: agentsView([]) });
    expect(agentNotice()).toBe("No agent connected");

    update({ selections: [selectionFixture()], sheetOpen: true, agents: NO_AGENTS });
    expect(agentNotice()).toBe("Ask your agent to “address my Lens selection.”");
  });

  test("waits for another agent only while a different request needs one", () => {
    const working = { workingOpening: "e-active", sheetOpen: true, agents: agentsView([]) };
    const selection = selectionFixture({ opening: "e-active" });
    const update = renderDock({ ...working, selections: [selection] });
    expect(agentNotice()).toBeNull();
    expect(requestsTrigger()?.getAttribute("aria-label")).toBe("Requests, 1 open");

    update({ ...working, requests: [chatFixture({ opening: "e-active" })] });
    expect(agentNotice()).toBeNull();

    update({ ...working, selections: [selection], requests: [chatFixture()] });
    expect(agentNotice()).toBe("Waiting for an agent");
  });

  test("copies the prompt that connects an agent while none is connected", async () => {
    const writeText = vi.fn<Clipboard["writeText"]>().mockResolvedValue();
    stubClipboard(writeText);
    renderStatefulDock({ agents: { ...agentsView([]), pair: PAIR } });
    act(() => requestsTrigger()!.click());
    const copy = document.querySelector<HTMLButtonElement>("[data-marimo-lens-pair-copy]")!;
    expect(copy.textContent).toBe("Copy agent prompt");

    await act(async () => copy.click());

    expect(writeText).toHaveBeenCalledWith(PAIR);
    expect(copy.textContent).toBe("Copied");
  });

  test("shows the agent prompt selected where the browser refuses the clipboard", async () => {
    const writeText = vi.fn<Clipboard["writeText"]>().mockRejectedValue(new Error("denied"));
    stubClipboard(writeText);
    renderDock({
      selections: [selectionFixture()],
      sheetOpen: true,
      agents: { ...agentsView([]), pair: PAIR },
    });

    await act(async () =>
      document.querySelector<HTMLButtonElement>("[data-marimo-lens-pair-copy]")!.click(),
    );

    const prompt = document.querySelector<HTMLTextAreaElement>("[data-marimo-lens-pair-prompt]")!;
    expect(prompt.value).toBe(PAIR);
    expect(prompt.value.slice(prompt.selectionStart, prompt.selectionEnd)).toBe(PAIR);
  });

  test("tells where each committed request went in its row", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 6, 23, 15, 0));
    const at = new Date(2026, 6, 23, 13, 35).toISOString();
    const sent = selectionFixture();
    const waiting = selectionFixture({ id: "selection-2", label: "S2" });
    const failed = selectionFixture({ id: "selection-3", label: "S3" });
    renderDock({
      selections: [sent, waiting, failed],
      sheetOpen: true,
      agents: {
        ...agentsView([CLAUDE]),
        deliveries: {
          [sent.id]: { state: "sent", agent: "Claude Code", at },
          [waiting.id]: { state: "waiting" },
          [failed.id]: { state: "failed", agent: "Claude Code", at, error: "HTTP 503" },
        },
      },
    });

    expect(rowTarget("S1").getAttribute("aria-label")).toMatch(/, sent to Claude Code$/);
    expect(
      rowTarget("S1").querySelector('[data-marimo-lens-agent-icon="claudecode"]'),
    ).not.toBeNull();
    expect(rowTarget("S2").getAttribute("aria-label")).toMatch(/, waits for an agent$/);
    expect(rowTarget("S3").getAttribute("aria-label")).toMatch(
      /, could not send to Claude Code, waits for an agent$/,
    );
    act(() => pointer("pointerover", rowTarget("S1")));
    act(() => {
      vi.advanceTimersByTime(400);
    });
    expect(tooltips().map((text) => text.split("\n").at(-1))).toEqual([
      "Sent to Claude Code at 1:35 PM",
    ]);
    act(() => pointer("pointerout", rowTarget("S1")));
    vi.runOnlyPendingTimers();
    vi.useRealTimers();
  });

  test("marks read, removes, and takes each row to its item", () => {
    const state = everyKind();
    const [answered, , atCell] = state.requests!;
    const [mark, asked] = state.selections!;
    const actions = {
      readRequest: vi.fn<LensActions["readRequest"]>(),
      acknowledgeMark: vi.fn<LensActions["acknowledgeMark"]>(),
      deleteSelection: vi.fn<LensActions["deleteSelection"]>(),
      showReceipt: vi.fn<LensActions["showReceipt"]>(),
      activateSelection: vi.fn<LensActions["activateSelection"]>(),
    };
    showOnPage(atCell);
    renderDock(state, actions);

    act(() => rowAction("S1", "Mark read")?.click());
    act(() => rowAction("Why is Central low?", "Mark read")?.click());
    act(() => rowAction("S2", "Mark read")?.click());
    act(() => findButton("Remove S3")?.click());
    expect(actions.readRequest.mock.calls).toEqual([[atCell], [answered]]);
    expect(actions.acknowledgeMark).toHaveBeenCalledWith(mark);
    expect(actions.deleteSelection).toHaveBeenCalledWith(asked);

    act(() => rowTarget("S1").click());
    act(() => rowTarget("S2").click());
    act(() => rowTarget("S3").click());
    expect(actions.showReceipt).toHaveBeenCalledWith(atCell);
    expect(actions.activateSelection.mock.calls).toEqual([
      [mark, "instant"],
      [asked, "instant"],
    ]);
  });

  test("shows the mark the analyst opened as current", () => {
    const mark = selectionFixture({ id: "mark-1", label: "S2", author: claude });
    renderDock({ selections: [mark], shownMarkId: mark.id, sheetOpen: true });

    const row = findButton("Show mark S2 by Claude, Align this label, not on this page now");
    expect(row?.getAttribute("aria-current")).toBe("true");
  });

  test("lists a mark once it has shown on an output and until the analyst marks it done", () => {
    const shown = selectionFixture({ id: "mark-1", label: "S1", author: claude });
    const neverPlaced = selectionFixture({
      id: "mark-2",
      label: "S2",
      author: claude,
      target: { kind: "notebook", cellIds: ["cell-1"], text: "Azure" },
      snapshot: {
        status: "failed",
        capturedAt: "2026-07-14T10:00:00Z",
        error: 'The output does not show "Azure" now.',
      },
    });
    const placing = selectionFixture({
      id: "mark-3",
      label: "S3",
      author: claude,
      snapshot: { status: "pending" },
    });
    const done = selectionFixture({
      id: "mark-4",
      label: "S4",
      author: claude,
      acknowledgedAt: "2026-07-14T10:05:00Z",
    });
    renderDock({ selections: [shown, neverPlaced, placing, done], sheetOpen: true });

    expect(requestsTrigger()?.getAttribute("aria-label")).toBe("Requests, 1 agent mark");
    expect(
      Array.from(document.querySelectorAll("[data-marimo-lens-selection-cluster]"), (row) =>
        row.getAttribute("data-marimo-lens-selection-cluster"),
      ),
    ).toEqual(["mark-1"]);
  });

  test("focuses rows without activation and activates through an explicit command", () => {
    const first = selectionFixture();
    const second = selectionFixture({ id: "selection-2", label: "S2" });
    const activateSelection = vi.fn<LensActions["activateSelection"]>();
    renderDock(
      { selections: [first, second], currentSelectionId: first.id, sheetOpen: true },
      { activateSelection },
    );

    const secondRow = document.querySelector<HTMLButtonElement>(
      '[data-marimo-lens-selection-focus="selection-2"]',
    )!;
    act(() => secondRow.focus());
    expect(activateSelection).not.toHaveBeenCalled();
    act(() => secondRow.click());
    expect(activateSelection).toHaveBeenCalledWith(second, "instant");
  });

  test("moves focus between rows of every kind with the arrow keys", () => {
    renderDock({ ...everyKind(), currentSelectionId: "selection-3" });

    const rows = Array.from(
      document.querySelectorAll<HTMLButtonElement>("[data-marimo-lens-row-target]"),
    );
    for (const row of rows) {
      Object.assign(row, { scrollIntoView: vi.fn<HTMLElement["scrollIntoView"]>() });
    }
    // The open chat request has nowhere to go.
    expect(rows.map((row) => row.closest("li")?.dataset.marimoLensRequestId)).toEqual([
      "selection-1",
      "chat-2",
      "mark-1",
      "selection-3",
    ]);
    expect(document.activeElement).toBe(rows[0]);
    expect(pressKey(rows[0], "ArrowDown").defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(rows[1]);
    expect(pressKey(rows[1], "ArrowDown").defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(rows[2]);
    act(() => rows[3].focus());
    expect(pressKey(rows[3], "ArrowDown").defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(rows[3]);
    expect(pressKey(rows[3], "ArrowUp").defaultPrevented).toBe(true);
    expect(pressKey(rows[2], "ArrowUp").defaultPrevented).toBe(true);
    expect(pressKey(rows[1], "ArrowUp").defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(rows[0]);
  });

  test("leaves Tab and a row control's keys to the control", () => {
    renderDock({
      selections: [selectionFixture()],
      currentSelectionId: "selection-1",
      sheetOpen: true,
    });

    const row = document.querySelector<HTMLButtonElement>("[data-marimo-lens-row-target]")!;
    const remove = findButton("Remove S1")!;
    expect(pressKey(row, "Tab").defaultPrevented).toBe(false);

    act(() => remove.focus());
    expect(pressKey(remove, "ArrowDown").defaultPrevented).toBe(false);
    expect(document.activeElement).toBe(remove);
  });

  test("keeps a selection without a note the same row, with a quiet placeholder", () => {
    renderDock({
      selections: [
        selectionFixture({ note: "Make this red" }),
        selectionFixture({ id: "selection-2", label: "S2", note: "" }),
      ],
      sheetOpen: true,
    });

    expect(sheetRows().map(({ note, controls }) => ({ note, controls }))).toEqual([
      { note: "Make this red", controls: ["View image of S1", "Remove S1"] },
      { note: "No note added", controls: ["View image of S2", "Remove S2"] },
    ]);
  });

  test("moves the dock with the arrow keys while the bar has focus, and Home resets it", () => {
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
      callback(0);
      return 1;
    });
    renderDock();
    const start = dockCorner();
    const bar = dockBar();

    act(() => bar.focus());
    expect(pressKey(bar, "ArrowLeft").defaultPrevented).toBe(true);
    expect(dockCorner()).toEqual({ x: start.x - 10, y: start.y });

    const select = findButton("Select a target")!;
    act(() => select.focus());
    expect(pressKey(select, "ArrowLeft").defaultPrevented).toBe(false);
    expect(dockCorner()).toEqual({ x: start.x - 10, y: start.y });

    act(() => bar.focus());
    pressKey(bar, "Home");
    expect(dockCorner()).toEqual(start);
  });

  test("gives the external notice slot to current cell attention", () => {
    renderDock({}, {}, <div data-test-attention-notice>Cell cell-1</div>);

    expect(
      document.querySelector("[data-marimo-lens-dock-panel] [data-test-attention-notice]"),
    ).not.toBeNull();
  });
});

const available = {
  status: "available",
  id: "image:selection-1",
  mediaType: "image/png",
  sha256: "a".repeat(64),
  width: 40,
  height: 20,
  capturedAt: "2026-07-23T07:59:00Z",
} as const;

/**
 * Show the receipt of `request` on the page, as the notebook does when its output or
 * target is there. The returned `leave` takes the card off the page.
 */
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

describe("the requests sheet", () => {
  test("opens on Now with Earlier and a close button", () => {
    renderDock(everyRow());

    const sheet = document.querySelector<HTMLElement>("[data-marimo-lens-requests]");
    expect(sheet?.getAttribute("aria-label")).toBe("Requests");
    expect(findButton("Close panel")).not.toBeNull();
    expect(
      Array.from(sheet!.querySelectorAll('[role="tablist"] [role="tab"]'), (tab) => tab.id),
    ).toEqual(["marimo-lens-now-tab", "marimo-lens-earlier-tab"]);
    expect(tabState("now")).toEqual({ name: "Now", count: "6", selected: true, disabled: false });
    expect(tabState("earlier")).toEqual({
      name: "Earlier",
      count: undefined,
      selected: false,
      disabled: false,
    });
    expect(sheet?.querySelector('[role="tabpanel"]')?.getAttribute("aria-labelledby")).toBe(
      "marimo-lens-now-tab",
    );
  });

  test("shows the Now count inside an open sheet", () => {
    renderDock({ ...everyRow(), sheetOpen: true });

    expect(sheetRows()).toHaveLength(6);
    expect(tabState("now").count).toBe("6");
    expect(document.querySelector("[data-marimo-lens-dock-badge]")).toBeNull();
  });

  test("counts an own selection on Now without a badge, and no count for an empty tab", () => {
    renderDock({ selections: [selectionFixture({ note: "hi" })], sheetOpen: true });

    expect(tabState("now").count).toBe("1");
    expect(tabState("earlier").count).toBeUndefined();
    expect(document.querySelector("[data-marimo-lens-dock-badge]")).toBeNull();
  });

  test("dims an empty Earlier, which a press or an arrow key leaves unselected", () => {
    renderStatefulDock({ selections: [selectionFixture()], sheetOpen: true });

    expect(tabState("earlier")).toEqual({
      name: "Earlier",
      count: undefined,
      selected: false,
      disabled: true,
    });
    act(() => tab("earlier").click());
    expect(pressKey(tab("now"), "ArrowRight").defaultPrevented).toBe(true);
    expect(tabState("now").selected).toBe(true);
  });

  test("switches tabs with a press and the arrow keys, and opens again on Now", () => {
    renderStatefulDock({
      selections: [selectionFixture()],
      requests: [readFixture({ id: "read" })],
    });
    act(() => requestsTrigger()!.click());
    expect(tabState("now").selected).toBe(true);

    act(() => tab("earlier").click());
    expect(tabState("earlier").selected).toBe(true);
    expect(document.querySelector('ul[aria-label="Earlier"]')).not.toBeNull();
    act(() => tab("earlier").focus());
    expect(pressKey(tab("earlier"), "ArrowLeft").defaultPrevented).toBe(true);
    expect(tabState("now").selected).toBe(true);
    expect(document.activeElement).toBe(tab("now"));
    expect(pressKey(tab("now"), "ArrowRight").defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(tab("earlier"));

    act(() => requestsTrigger()!.click());
    act(() => requestsTrigger()!.click());
    expect(tabState("now").selected).toBe(true);
  });

  test("names no place for a row whose cell the notebook no longer has", () => {
    renderDock({
      cellNames: { "cell-chart": "chart" },
      selections: [selectionFixture({ note: "On a deleted cell" })],
      sheetOpen: true,
    });

    // The description holds only the exact time, in the browser's time zone.
    expect(nowPlaces()).toEqual([["selection-1", expect.stringMatching(/^Jul 14, \d/)]]);
  });

  test("shows each row's age, and a new request at the top", () => {
    vi.useFakeTimers({ now: Date.parse("2026-07-23T13:00:00Z") });
    const older = selectionFixture({ id: "older", createdAt: "2026-07-23T10:00:00Z" });
    const newer = selectionFixture({
      id: "newer",
      label: "S2",
      createdAt: "2026-07-23T12:58:00Z",
    });
    const update = renderDock({ selections: [older], sheetOpen: true });
    expect(rowAges()).toEqual(["3 hr"]);

    update({ selections: [older, newer], sheetOpen: true });

    expect(rowAges()).toEqual(["2 min", "3 hr"]);
    vi.useRealTimers();
  });

  test("shows where a row lives in its tooltip, without a raw cell id", () => {
    vi.useFakeTimers();
    const code = selectionFixture({
      id: "code",
      label: "S2",
      target: {
        kind: "code",
        cellIds: ["cell-chart"],
        lines: { start: 3, end: 4, text: "alt.Chart(net)\n.mark_line()" },
        documentId: documentIdentity(document),
        documentPath: "/",
      },
    });
    renderDock({
      cellNames: { "cell-1": null, "cell-chart": "chart" },
      selections: [selectionFixture({ createdAt: "2026-07-14T09:00:00Z" }), code],
      sheetOpen: true,
    });
    const [onCode, unnamed] = document.querySelectorAll("[data-marimo-lens-row-target]");

    act(() => pointer("pointerover", unnamed));
    act(() => {
      vi.advanceTimersByTime(400);
    });
    // The second line is the exact time in the browser's time zone.
    expect(tooltip()).toMatch(/^Unnamed cell\nJul 14, \d{1,2}:\d{2}\s?[AP]M$/);
    act(() => pointer("pointerout", unnamed));
    act(() => pointer("pointerover", onCode));
    expect(tooltip()).toMatch(/^chart · lines 3 to 4\nJul 14, /);
    act(() => pointer("pointerout", onCode));
    vi.runOnlyPendingTimers();
    vi.useRealTimers();
  });

  test("removes a selection from a trash button whose tooltip and name say so", () => {
    vi.useFakeTimers();
    const deleteSelection = vi.fn<LensActions["deleteSelection"]>();
    const selection = selectionFixture();
    renderDock({ selections: [selection], sheetOpen: true }, { deleteSelection });
    const trash = findButton("Remove S1")!;

    act(() => pointer("pointerover", trash));
    act(() => {
      vi.advanceTimersByTime(400);
    });
    expect(tooltip()).toBe("Remove S1");
    act(() => pointer("pointerout", trash));
    const view = findButton("View image of S1")!;
    act(() => pointer("pointerover", view));
    expect(tooltip()).toBe("View image");
    act(() => pointer("pointerout", view));
    act(() => trash.click());

    expect(trash.textContent).toBe("");
    expect(deleteSelection).toHaveBeenCalledWith(selection);
    vi.runOnlyPendingTimers();
    vi.useRealTimers();
  });

  test.each([
    {
      name: "an open selection",
      state: {
        selections: [selectionFixture({ note: "Check February", snapshot: { ...available } })],
      },
    },
    {
      name: "a request in Earlier",
      state: {
        requests: [
          readFixture({
            note: "Check February",
            image: {
              sha256: available.sha256,
              width: available.width,
              height: available.height,
              capturedAt: available.capturedAt,
              outdated: false,
            },
          }),
        ],
        sheetTab: "earlier" as const,
      },
    },
  ])("opens the annotated image of $name from its image button", async ({ state }) => {
    const loadImage = vi.fn<LensActions["loadImage"]>(() =>
      Promise.resolve(new Uint8Array([137, 80, 78, 71])),
    );
    vi.stubGlobal("URL", { ...URL, createObjectURL: () => "blob:image", revokeObjectURL() {} });
    renderDock({ ...state, sheetOpen: true }, { loadImage });

    act(() => findButton("View image of S1")?.click());
    await act(async () => {});

    const panel = document.querySelector<HTMLElement>("[data-marimo-lens-image-panel]")!;
    expect(panel.getAttribute("aria-label")).toBe("Selection image for S1");
    expect(panel.querySelector("header")?.textContent).toBe("Selection imageS1 · 40 × 20");
    expect(panel.textContent).toContain("Check February");
    expect(panel.querySelector("img")?.getAttribute("src")).toBe("blob:image");
    expect(panel.textContent).toContain(
      "This annotated image is available to vision-capable agents.",
    );
    expect(loadImage).toHaveBeenCalledWith("a".repeat(64));

    act(() => {
      panel.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    });
    expect(document.querySelector("[data-marimo-lens-image-panel]")).toBeNull();
  });
});

describe("the dock bar", () => {
  test("offers Cancel while selection mode is active", () => {
    renderStatefulDock({ selections: [selectionFixture()] });
    const select = document.querySelector<HTMLButtonElement>("[data-ml-select]")!;
    expect(select.textContent).toBe("Select");

    act(() => select.click());

    expect(select.textContent).toBe("Cancel");
    expect(select.getAttribute("aria-pressed")).toBe("true");
    expect(select.getAttribute("aria-label")).toBe("Cancel selection mode");
    act(() => select.click());
    expect(select.textContent).toBe("Select");
  });

  test("names each control in a tooltip after a pause, hidden by a press until the pointer leaves", () => {
    vi.useFakeTimers();
    renderDock({ selections: [selectionFixture()] });
    const requests = requestsTrigger()!;

    act(() => pointer("pointerover", requests));
    expect(tooltip()).toBeNull();
    act(() => {
      vi.advanceTimersByTime(400);
    });
    expect(tooltip()).toBe("Requests");

    act(() => {
      requests.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true }));
    });
    act(() => {
      vi.advanceTimersByTime(400);
    });
    expect(tooltip()).toBeNull();

    act(() => pointer("pointerout", requests));
    act(() => pointer("pointerover", findButton("Collapse Lens")!));
    act(() => {
      vi.advanceTimersByTime(400);
    });
    expect(tooltip()).toBe("Collapse Lens");
    act(() => pointer("pointerout", findButton("Collapse Lens")!));
    vi.runOnlyPendingTimers();
    vi.useRealTimers();
  });

  test("shows a focused control's tooltip after a pause until a press or a blur", () => {
    vi.useFakeTimers();
    renderDock({ selections: [selectionFixture()] });
    const select = document.querySelector<HTMLButtonElement>("[data-ml-select]")!;
    act(() => select.focus());
    // A screen reader reads the description as the focus arrives.
    const guidance = document.getElementById(select.getAttribute("aria-describedby")!)?.textContent;
    expect(guidance).toMatch(/^Select a target · /);
    expect(tooltip()).toBeNull();
    waitForTooltip();
    expect(tooltip()).toBe(guidance);

    act(() => key(select, "Control"));
    expect(tooltip()).toBe(guidance);
    act(() => key(select, "Enter"));
    expect(tooltip()).toBeNull();

    act(() => requestsTrigger()!.focus());
    waitForTooltip();
    expect(tooltip()).toBe("Requests");
    act(() => requestsTrigger()!.blur());
    expect(tooltip()).toBeNull();
    vi.runOnlyPendingTimers();
    vi.useRealTimers();
  });

  test("shows one tooltip at a time, which takes the first Escape", () => {
    vi.useFakeTimers();
    renderDock({ selections: [selectionFixture()] });
    act(() => findButton("Collapse Lens")!.focus());
    act(() => pointer("pointerover", requestsTrigger()!));
    act(() => {
      vi.advanceTimersByTime(400);
    });
    expect(document.querySelectorAll('[role="tooltip"]')).toHaveLength(1);
    expect(tooltip()).toBe("Requests");
    const heard = vi.fn<() => void>();
    document.addEventListener("keydown", heard, true);
    onTestFinished(() => document.removeEventListener("keydown", heard, true));

    act(() => key(document.body, "Escape"));
    expect(tooltip()).toBeNull();
    expect(heard).not.toHaveBeenCalled();
    act(() => key(document.body, "Escape"));
    expect(heard).toHaveBeenCalledOnce();
    vi.runOnlyPendingTimers();
    vi.useRealTimers();
  });

  test("leaves Escape to a notebook field and to the selection its tooltip says it stops", () => {
    vi.useFakeTimers();
    renderStatefulDock({ selections: [selectionFixture()] });
    const field = document.createElement("input");
    document.body.append(field);
    dockBar().parentElement!.dataset.marimoLensRoot = "";
    const heard = vi.fn<() => void>();
    document.addEventListener("keydown", heard, true);
    onTestFinished(() => {
      document.removeEventListener("keydown", heard, true);
      field.remove();
    });
    const select = document.querySelector<HTMLButtonElement>("[data-ml-select]")!;

    act(() => pointer("pointerover", requestsTrigger()!));
    waitForTooltip();
    act(() => key(field, "Escape"));
    expect(tooltip()).toBeNull();
    expect(heard).toHaveBeenCalledTimes(1);
    act(() => pointer("pointerout", requestsTrigger()!));

    act(() => select.click());
    act(() => pointer("pointerover", select));
    waitForTooltip();
    expect(tooltip()).toMatch(/Escape to stop$/);
    act(() => key(document.body, "Escape"));
    expect(tooltip()).toBeNull();
    expect(heard).toHaveBeenCalledTimes(2);
    vi.runOnlyPendingTimers();
    vi.useRealTimers();
  });

  test("keeps the closing sheet on screen, inert, until its exit transition ends", async () => {
    const exits: Array<ReturnType<typeof deferred<void>>> = [];
    // jsdom runs no transitions, so each closing element reports one.
    Object.defineProperty(HTMLElement.prototype, "getAnimations", {
      configurable: true,
      value: () => {
        const exit = deferred<void>();
        exits.push(exit);
        return [{ finished: exit.promise }];
      },
    });
    try {
      renderStatefulDock({ selections: [selectionFixture()] });
      act(() => requestsTrigger()!.click());
      const sheet = document.querySelector<HTMLElement>("[data-marimo-lens-requests]")!;
      expect(sheet.dataset.open).toBe("true");

      act(() => requestsTrigger()!.click());
      expect(document.querySelector("[data-marimo-lens-requests]")).toBe(sheet);
      expect(sheet.dataset.open).toBeUndefined();
      expect(sheet.hasAttribute("inert")).toBe(true);

      await act(async () => exits.at(-1)!.resolve());
      expect(document.querySelector("[data-marimo-lens-requests]")).toBeNull();
    } finally {
      Reflect.deleteProperty(HTMLElement.prototype, "getAnimations");
    }
  });
});

/** A dock whose arming and sheet change the way the app changes them. */
function StatefulDock({ initial, children }: { initial: StateOverrides; children?: ReactNode }) {
  const [armed, setArmed] = useState(initial?.armed ?? false);
  const [sheetOpen, setSheetOpen] = useState(initial?.sheetOpen ?? false);
  const [sheetTab, setSheetTab] = useState(initial?.sheetTab ?? "now");
  const state = lensState({ ...initial, armed, sheetOpen, sheetTab });
  const actions = lensActions({
    toggleArmed: () => setArmed((active) => !active),
    toggleSheet: () => {
      setSheetOpen((open) => !open);
      setSheetTab("now");
    },
    setSheetTab,
  });
  return (
    <LensTestProvider state={state} actions={actions}>
      <LensDock />
      {children}
    </LensTestProvider>
  );
}

function renderStatefulDock(initial: StateOverrides = {}, children?: ReactNode) {
  mount(<StatefulDock initial={initial}>{children}</StatefulDock>);
}

/** Render the dock. The returned function renders it again with another state. */
function renderDock(
  state: StateOverrides = {},
  actions: Partial<LensActions> = {},
  notice?: ReactNode,
) {
  const dock = (next: StateOverrides) => (
    <LensTestProvider state={lensState(next)} actions={lensActions(actions)}>
      <LensDock notice={notice} />
    </LensTestProvider>
  );
  const { rerender } = mount(dock(state));
  return (next: StateOverrides) => rerender(wrap(dock(next)));
}

function mount(children: ReactNode) {
  return render(wrap(children));
}

function wrap(children: ReactNode) {
  notebookDom ??= new NotebookDomAdapter(document, marimoSurface);
  return <NotebookDomProvider adapter={notebookDom}>{children}</NotebookDomProvider>;
}

function requestsTrigger(): HTMLButtonElement | null {
  return document.querySelector<HTMLButtonElement>('button[aria-controls="marimo-lens-requests"]');
}

function findButton(label: string): HTMLButtonElement | null {
  return (
    Array.from(document.querySelectorAll<HTMLButtonElement>("button")).find(
      (button) =>
        button.textContent?.trim() === label || button.getAttribute("aria-label") === label,
    ) ?? null
  );
}

function pressKey(
  target: HTMLElement,
  key: string,
  init: Omit<KeyboardEventInit, "bubbles" | "cancelable" | "key"> = {},
): KeyboardEvent {
  const event = new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...init });
  void act(() => target.dispatchEvent(event));
  return event;
}

function pressLensShortcut(
  target: HTMLElement,
  init: Omit<KeyboardEventInit, "altKey" | "bubbles" | "cancelable" | "code" | "key"> = {},
): KeyboardEvent {
  return pressKey(target, "¬", { altKey: true, code: "KeyL", ...init });
}

type Point = { x: number; y: number };

/** The dock's top-left corner in client coordinates. */
function dockCorner(): Point {
  const { style } = document.querySelector<HTMLElement>("[data-marimo-lens-dock]")!;
  return { x: Number.parseFloat(style.left), y: Number.parseFloat(style.top) };
}

/** Drag the dock bar so the dock's top-left corner lands at `to`. */
function dragDock(to: Point) {
  const handle = dockBar();
  // jsdom implements pointer events without pointer capture.
  Object.assign(handle, {
    setPointerCapture() {},
    hasPointerCapture: () => false,
    releasePointerCapture() {},
  });
  const from = dockCorner();
  const pointer = (type: string, at: Point) =>
    act(() => {
      handle.dispatchEvent(
        new PointerEvent(type, {
          bubbles: true,
          button: 0,
          clientX: at.x,
          clientY: at.y,
          isPrimary: true,
          pointerId: 1,
        }),
      );
    });
  pointer("pointerdown", from);
  pointer("pointermove", to);
  pointer("pointerup", to);
}

function dockBar(): HTMLElement {
  const bar = document.querySelector<HTMLElement>("[data-marimo-lens-dockbar]");
  if (!bar) {
    throw new Error("The dock bar is not rendered");
  }
  return bar;
}

function tab(name: "now" | "earlier"): HTMLButtonElement {
  const button = document.querySelector<HTMLButtonElement>(`[data-marimo-lens-tab="${name}"]`);
  if (!button) {
    throw new Error(`The sheet shows no ${name} tab`);
  }
  return button;
}

/** A tab as its name, count, and whether it is selected and can be selected. */
function tabState(name: "now" | "earlier") {
  const button = tab(name);
  return {
    name: button.firstChild?.textContent,
    count: button.querySelector("[data-marimo-lens-tab-count]")?.textContent,
    selected: button.getAttribute("aria-selected") === "true",
    disabled: button.disabled,
  };
}

/** Each Now row as its request ID and where its description says it lives. */
function nowPlaces() {
  return Array.from(
    document.querySelectorAll<HTMLElement>("[data-marimo-lens-request-id]"),
    (row) => {
      const described = row.querySelector("[aria-describedby]")?.getAttribute("aria-describedby");
      return [
        row.dataset.marimoLensRequestId,
        described ? (document.getElementById(described)?.textContent ?? null) : null,
      ];
    },
  );
}

/** Each Now row's age as it prints. */
function rowAges() {
  return Array.from(
    document.querySelectorAll('ul[aria-label="Now"] > li:not([aria-hidden]) time'),
    (time) => time.textContent,
  );
}

/**
 * The control named `name` on the sheet row whose chip or note reads `row`.
 * Every Mark read and Reopen shares its name, so a test finds one by its row.
 */
function rowAction(row: string, name: string): HTMLButtonElement | null {
  return (
    Array.from(document.querySelectorAll<HTMLElement>("[data-marimo-lens-request-row]"))
      .find(
        (item) =>
          item.querySelector("[data-marimo-lens-chip]")?.textContent === row ||
          item.querySelector("[data-marimo-lens-row-note]")?.textContent === row,
      )
      ?.querySelector<HTMLButtonElement>(
        `[data-marimo-lens-row-action] button[aria-label="${name}"]`,
      ) ?? null
  );
}

/** The text of every tooltip on the page. */
function tooltips(): Array<string> {
  return Array.from(document.querySelectorAll('[role="tooltip"]'), (tip) => tip.textContent ?? "");
}

/** Move the pointer onto or off an element, as a mouse does. */
function pointer(type: "pointerover" | "pointerout", target: Element) {
  target.dispatchEvent(new MouseEvent(type, { bubbles: true, relatedTarget: null }));
}

/** Let the pause before a tooltip pass, under fake timers. */
function waitForTooltip() {
  act(() => {
    vi.advanceTimersByTime(400);
  });
}

function key(target: Element, name: string) {
  target.dispatchEvent(
    new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true, composed: true }),
  );
}

/** The sheet's rows in order, each as its kind, chip, note, and controls. */
function sheetRows() {
  return Array.from(
    document.querySelectorAll<HTMLElement>("[data-marimo-lens-request-row]"),
    (row) => ({
      kind: row.dataset.marimoLensRequestRow,
      chip: row.querySelector<HTMLElement>("[data-marimo-lens-chip]")?.dataset.marimoLensChip,
      note: row.querySelector("[data-marimo-lens-row-note]")?.textContent,
      controls: Array.from(
        row.querySelectorAll("button:not([data-marimo-lens-row-target])"),
        // An icon control reads by its accessible name.
        (button) => button.textContent?.trim() || button.getAttribute("aria-label"),
      ),
    }),
  );
}

const CLAUDE = { id: "p1-claude", name: "Claude Code" };
const CODEX = { id: "p1-codex", name: "Codex" };
const PAIR = "Pair with me on this running marimo notebook.\n\nURL: http://127.0.0.1:2718";

/** Messaging available with `agents` connected and nothing sent yet. */
function agentsView(agents: Agents["agents"]): Agents {
  return {
    ...NO_AGENTS,
    messaging: true,
    agents,
    recipient: agents.length === 1 ? (agents[0]?.id ?? null) : null,
  };
}

/** jsdom has no clipboard, so a test gives `navigator` one for its duration. */
function stubClipboard(writeText: Clipboard["writeText"]) {
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
  onTestFinished(() => {
    Reflect.deleteProperty(navigator, "clipboard");
  });
}

function agentNotice() {
  return document.querySelector("[data-marimo-lens-agents-notice]")?.textContent ?? null;
}

function rowTarget(label: string) {
  return Array.from(document.querySelectorAll<HTMLElement>("[data-marimo-lens-row-target]")).find(
    (row) => row.querySelector("[data-marimo-lens-chip]")?.textContent === label,
  )!;
}

function tooltip() {
  return document.querySelector('[role="tooltip"]')?.textContent ?? null;
}
