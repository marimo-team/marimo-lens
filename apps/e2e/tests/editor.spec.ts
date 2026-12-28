import type { Locator, Page } from "@playwright/test";

import { expect } from "@playwright/test";
import { access } from "node:fs/promises";
import { dirname, join } from "node:path";

import type { Kernel } from "../host/kernel";

import { drag, screenshot, selectOutput, test } from "./support";

test.describe("a session record", () => {
  test.use({ settings: 'record = "session"' });

  test("keeps a resolved selection's receipt at its output until done and writes no file", async ({
    kernel,
    page,
    notebook,
  }, testInfo) => {
    await selectOutput(page, "point", "S1", "Explain February this session");
    const report = await kernel.inspect();
    expect(report.record).toBeNull();
    await page.getByRole("button", { name: "Requests, 1 open", exact: true }).click();
    const sheet = page.getByRole("region", { name: "Requests", exact: true });
    await expect(sheet.getByRole("button", { name: /^Current selection S1,/ })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(sheet).toBeHidden();

    const resolved = await kernel.resolve();
    expect(resolved.error).toBeNull();
    expect(resolved.selections).toEqual([]);
    const receipt = receiptAt(page, report.selections[0].target.cellIds[0]);
    await receipt.scrollIntoViewIfNeeded();
    await expect(receipt).toBeVisible();
    await receipt.getByRole("button", { name: /^S1,/ }).click();
    await expect(receipt).toContainText("Checked the revenue totals");
    await screenshot(page, testInfo, "receipt-in-a-session-record");
    await receipt.getByRole("button", { name: "Mark read", exact: true }).click();
    await expect(receipt).toBeHidden();
    await expect(sheet).toBeHidden();
    await expect(access(join(dirname(notebook), "__marimo__", "lens"))).rejects.toThrow();
  });
});

test.describe("code", () => {
  test("selects a cell's whole code without editing it and answers below the code", async ({
    kernel,
    page,
  }, testInfo) => {
    const code = page.locator(".cm-editor").filter({ hasText: "reporting_months" });
    const before = await code.locator(".cm-content").textContent();

    await selectOutput(page, "point", "S1", "Read the months from the data", code);
    const report = await kernel.inspect();

    const [selection] = report.selections;
    expect(selection.target).toMatchObject({ kind: "code", documentPath: "/" });
    expect(selection.target).not.toHaveProperty("lines");
    expect(selection.description?.label).toMatch(/^Code of /);
    expect(selection.snapshot.status).toBe("available");
    expect(await code.locator(".cm-content").textContent()).toBe(before);
    await expect(
      page.getByRole("button", { name: /^(Current|Activate) selection S1\. Open its note\.$/ }),
    ).toBeVisible();
    await screenshot(page, testInfo, "code-selection");

    await kernel.resolve();
    const receipt = receiptAt(page, selection.target.cellIds[0]);
    await receipt.getByRole("button", { name: /^S1,/ }).click();
    await expect(receipt).toContainText("Checked the revenue totals");
    const [card, editor] = await Promise.all([receipt.boundingBox(), code.boundingBox()]);
    expect(card!.y).toBeGreaterThanOrEqual(editor!.y + editor!.height - 1);
  });
});

test("scrolling with a code selection leaves text marks on their resolved elements", async ({
  kernel,
  page,
}) => {
  const code = page.locator(".cm-editor").filter({ hasText: "reporting_months" });
  await selectOutput(page, "point", "S1", "Read the reporting months", code);
  const chart = page.getByRole("region", { name: "Revenue by month" });
  const output = chart.locator('xpath=ancestor::*[starts-with(@id, "output-")][1]');
  const id = (await output.getAttribute("id"))!;
  await kernel.execute(`
from marimo_lens import connect
connect().mark(${JSON.stringify(id.slice("output-".length))}, "March grew", text="March")
`);
  const marker = page.locator("[data-marimo-lens-selection-id]").filter({ hasText: "S2" });
  await marker.scrollIntoViewIfNeeded();
  await expect(marker).toBeVisible();

  const walks = await output.evaluateHandle((root) => {
    const original = document.createTreeWalker;
    let count = 0;
    document.createTreeWalker = function (node, show, filter) {
      if (node === root && show === NodeFilter.SHOW_TEXT) {
        count += 1;
      }
      return original.call(document, node, show, filter);
    };
    return {
      count: () => count,
      stop: () => {
        document.createTreeWalker = original;
      },
    };
  });

  try {
    const before = (await chart.boundingBox())!.y;
    await output.evaluate((element) => {
      for (let parent = element.parentElement; parent; parent = parent.parentElement) {
        if (
          parent.scrollHeight > parent.clientHeight &&
          /auto|scroll/.test(getComputedStyle(parent).overflowY)
        ) {
          parent.scrollBy(0, 160);
          return;
        }
      }
      window.scrollBy(0, 160);
    });
    await expect.poll(async () => (await chart.boundingBox())!.y).not.toBe(before);
    await page.evaluate(
      () =>
        new Promise<void>((done) => {
          requestAnimationFrame(() => requestAnimationFrame(() => done()));
        }),
    );
    expect(await walks.evaluate((probe) => probe.count())).toBe(0);
    const [text, mark] = await Promise.all([
      chart.getByText("March", { exact: true }).boundingBox(),
      marker.boundingBox(),
    ]);
    expect(Math.abs(text!.y - mark!.y)).toBeLessThan(4);
  } finally {
    await walks.evaluate((probe) => probe.stop());
    await walks.dispose();
  }
});

test("cell_image captures in the tab a request names while another tab shows the Lens", async ({
  context,
  kernel,
  page,
}) => {
  await selectOutput(page, "point", "S1", "Check the revenue totals");
  const revenue = page.getByRole("region", { name: "Revenue by month" });
  const output = revenue.locator('xpath=ancestor::*[starts-with(@id, "output-")][1]');
  const id = (await output.getAttribute("id"))!;
  const cell = JSON.stringify(id.slice("output-".length));
  const capture = (view = "") =>
    kernel.execute(`
from marimo_lens import connect, LensError
try:
    print(connect().cell_image(${cell}${view})[:8].hex())
except LensError as error:
    print(error.code)
`);

  const other = await context.newPage();
  try {
    await other.goto(page.url());
    await expect(other.getByRole("button", { name: "Select a target", exact: true })).toBeVisible();
    // The other tab cannot render the cell, so a capture there would fail.
    await other.locator(`[id="${id}"]`).evaluate((element: HTMLElement) => {
      element.hidden = true;
    });
    await expect(other.getByRole("region", { name: "Revenue by month" })).toBeHidden();
    await expect.poll(() => capture()).toBe("view_ambiguous\n");

    await kernel.execute(`
from marimo_lens import connect
_widget = connect()
_widget.capture_replies = []
def _capture_reply(widget, content, buffers):
    payload = content.get("payload", {})
    if payload.get("outputCellId") == ${cell}:
        widget.capture_replies.append("png" if content.get("ok") else content["error"]["code"])
_widget.on_msg(_capture_reply)
`);
    const request = ', view=connect().requests["S1"]';
    expect(await capture(request)).toBe("capture_pending\n");
    await expect.poll(() => capture(request)).toBe("89504e470d0a1a0a\n");
    expect(
      await kernel.execute("from marimo_lens import connect; print(connect().capture_replies)"),
    ).toBe("['png']\n");
  } finally {
    await other.close();
  }

  await expect.poll(() => capture()).toBe("capture_pending\n");
  await expect.poll(() => capture()).toBe("89504e470d0a1a0a\n");
});

test("cell_image captures in a reloaded tab while the kernel keeps running", async ({
  kernel,
  page,
}) => {
  await selectOutput(page, "point", "S1", "Check the revenue totals");
  const revenue = page.getByRole("region", { name: "Revenue by month" });
  const output = revenue.locator('xpath=ancestor::*[starts-with(@id, "output-")][1]');
  const cell = JSON.stringify((await output.getAttribute("id"))!.slice("output-".length));
  // A reload unloads the page without unmounting the Lens view.
  await page.reload();
  await expect(revenue).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Select a target", exact: true })).toBeVisible();

  for (const view of ["", ', view=connect().requests["S1"]']) {
    const capture = () =>
      kernel.execute(`
from marimo_lens import connect, LensError
try:
    print(connect().cell_image(${cell}${view})[:8].hex())
except LensError as error:
    print(error.code)
`);
    expect(await capture(), `cell_image(${cell}${view})`).toBe("capture_pending\n");
    await expect
      .poll(capture, { message: `cell_image(${cell}${view})` })
      .toBe("89504e470d0a1a0a\n");
  }
});

test("a tab whose reload never reached the kernel keeps its selection and captures", async ({
  kernel,
  page,
}) => {
  // The listener runs before Lens's own, so the page sends no goodbye.
  await page.addInitScript(() => {
    window.addEventListener("pagehide", (event) => event.stopImmediatePropagation(), true);
  });
  await page.reload();
  const revenue = page.getByRole("region", { name: "Revenue by month" });
  await expect(revenue).toBeVisible({ timeout: 30_000 });
  await selectOutput(page, "point", "S1", "Check the revenue totals");
  const marker = page.locator("[data-marimo-lens-selection-id]");
  await expect(marker).toBeVisible();
  const output = revenue.locator('xpath=ancestor::*[starts-with(@id, "output-")][1]');
  const cell = JSON.stringify((await output.getAttribute("id"))!.slice("output-".length));

  await page.reload();

  await expect(revenue).toBeVisible({ timeout: 30_000 });
  await expect(marker).toBeVisible();
  for (const view of ["", ', view=connect().requests["S1"]']) {
    const capture = () =>
      kernel.execute(`
from marimo_lens import connect, LensError
try:
    print(connect().cell_image(${cell}${view})[:8].hex())
except LensError as error:
    print(error.code)
`);
    await expect.poll(capture, { timeout: 8000 }).toBe("89504e470d0a1a0a\n");
  }
});

test.describe("a receipt", () => {
  test("keeps its place below its output while the page scrolls", async ({ kernel, page }) => {
    const receipt = await resolvedReceipt(page, kernel);
    const output = page.locator("#output-" + (await receiptCell(receipt)));
    await receipt.scrollIntoViewIfNeeded();
    const offset = async () => {
      const [card, box] = await Promise.all([receipt.boundingBox(), output.boundingBox()]);
      return { below: card!.y - (box!.y + box!.height), left: card!.x - box!.x };
    };
    const start = await offset();
    expect(start.below).toBeGreaterThanOrEqual(0);
    expect(start.below).toBeLessThan(16);
    const top = async () => (await receipt.boundingBox())!.y;
    await page.mouse.move(640, 360);
    for (const delta of [-240, -240, 480, 480, -480]) {
      const before = await top();
      await page.mouse.wheel(0, delta);
      await expect.poll(top).not.toBe(before);
      expect(await offset()).toEqual(start);
    }
  });

  test("covers no cell's code or output at any width", async ({ kernel, page }) => {
    const receipt = await resolvedReceipt(page, kernel);
    for (const width of [1280, 1000, 760]) {
      await page.setViewportSize({ width, height: 800 });
      await receipt.scrollIntoViewIfNeeded();
      const covered = await receipt.evaluate((card) => {
        const own = card.getBoundingClientRect();
        const root = card.getRootNode();
        if (!(root instanceof ShadowRoot)) {
          throw new Error("A receipt renders in a shadow root");
        }
        const host = root.host;
        return [
          ...document.querySelectorAll<HTMLElement>('[id^="cell-"], [id^="output-"]'),
        ].flatMap((element) => {
          if (element.contains(host)) {
            return [];
          }
          const other = element.getBoundingClientRect();
          const x = Math.min(own.right, other.right) - Math.max(own.left, other.left);
          const y = Math.min(own.bottom, other.bottom) - Math.max(own.top, other.top);
          return x > 0.5 && y > 0.5 ? [element.id] : [];
        });
      });
      expect(covered, `covered at ${width}px`).toEqual([]);
    }
  });

  test("stays through a rerun, a hidden output, and a kernel restart", async ({
    browserErrors,
    kernel,
    page,
  }) => {
    const receipt = await resolvedReceipt(page, kernel);
    const cellId = await receiptCell(receipt);
    const showRevenue = page.getByRole("checkbox", { name: "Show revenue" });
    await showRevenue.uncheck();
    await page.getByRole("button", { name: "Requests, 1 replied" }).click();
    await expect(page.getByRole("list", { name: "Now" }).getByRole("listitem")).toContainText(
      "Check the revenue totals",
    );
    await page.keyboard.press("Escape");
    await showRevenue.check();
    await expect(receiptAt(page, cellId)).toContainText("Check the revenue totals");

    expect(browserErrors).toEqual([]);
    await kernel.restart();
    // marimo 0.26.1 can close an attached tab for good when a host restarts
    // its kernel. A tab reloads after a restart, as marimo's own restart does.
    await page.reload();
    // Until the reload, marimo refuses what the old page sends to the ended session.
    browserErrors.length = 0;
    await kernel.run();
    await expect(page.getByRole("region", { name: "Revenue by month" })).toBeVisible({
      timeout: 30_000,
    });
    await expect(receiptAt(page, cellId)).toContainText("Check the revenue totals");
  });

  test("is one dock action away, scrolled into view and highlighted", async ({ kernel, page }) => {
    const receipt = await resolvedReceipt(page, kernel);
    await page.locator("#App").evaluate((app) => app.scrollTo(0, app.scrollHeight));
    await expect(receipt).not.toBeInViewport();
    await page.getByRole("button", { name: "Requests, 1 replied" }).click();
    await page.getByRole("button", { name: "Show the reply to S1 at its output" }).click();
    await expect(receipt).toBeInViewport();
    await expect(receipt).toContainText("Checked the revenue totals");
    await expect(page.getByRole("region", { name: "Requests", exact: true })).toBeHidden();
    await expect
      .poll(() => receipt.evaluate((card) => getComputedStyle(card).outlineColor))
      .not.toBe("rgba(0, 0, 0, 0)");
  });
});

test("runs a host edit in the notebook's code cell", async ({ kernel, page }) => {
  const editor = page.locator(".cm-editor").filter({ hasText: "reporting_months" });
  const cellId = await editor.evaluate((element) =>
    element.closest("[data-cell-id]")?.getAttribute("data-cell-id"),
  );
  expect(cellId).toBeTruthy();
  const code = 'reporting_months = ["January", "February", "March", "April"]';
  await kernel.edit([{ id: cellId!, code }]);
  await kernel.run([cellId!]);
  expect(await kernel.execute("print(reporting_months[-1])")).toBe("April\n");
  await expect(editor.locator(".cm-content")).toHaveText(code);
});

test("shows the earlier note on the same part of an output", async ({ kernel, page }, testInfo) => {
  await selectOutput(page, "point", "S1", "Check the revenue totals");
  expect((await kernel.resolve()).error).toBeNull();
  await selectOutput(page, "point", "S2", "Why does March lead?");
  await page.getByRole("button", { name: /^Requests, / }).click();
  const sheet = page.getByRole("region", { name: "Requests", exact: true });
  const related = sheet.getByText("Related requests", { exact: true });
  await related.click();
  await expect(sheet.locator("[data-marimo-lens-related-request]")).toContainText(
    "Check the revenue totals",
  );
  await screenshot(page, testInfo, "related-requests");
  expect((await kernel.resolve()).error).toBeNull();
  await expect(related).toHaveCount(0);
});

test("answering for S1 on the reply to S2 leaves S2 unread", async ({ kernel, page }) => {
  const editor = page.locator(".cm-editor").filter({ hasText: "reporting_months" });
  await selectOutput(page, "point", "S1", "Add April", editor);
  const id = (await kernel.inspect()).selections[0].target.cellIds[0];
  const initial = 'reporting_months = ["January", "February", "March"]';
  await kernel.edit([{ id, code: 'reporting_months = ["January", "February", "March", "April"]' }]);
  await kernel.run([id]);
  expect((await kernel.resolve()).error).toBeNull();
  await page.getByRole("button", { name: /^S1, Add April/ }).click();
  await page.getByRole("button", { name: "Mark read", exact: true }).click();

  await selectOutput(page, "point", "S2", "Keep the first quarter", editor);
  await kernel.edit([{ id, code: initial }]);
  await kernel.run([id]);
  await kernel.execute(`
from marimo_lens import connect
lens = connect()
lens.resolve(lens.requests["S2"], summary="Restored the first quarter.", undoes=["S1"])
`);
  const receipt = receiptAt(page, id);
  const answer = receipt.getByRole("button", { name: "No longer wanted" });
  await expect(answer).toBeHidden();
  await receipt.getByRole("button", { name: /^S2, .*Undid S1/ }).click();
  await expect(receipt).toContainText("Is S1 still wanted?");
  await answer.click();
  await expect(answer).toBeHidden();
  await expect(receipt).toContainText("This undid S1");
  expect(
    await kernel.execute(`
from marimo_lens import connect
rows = {row["label"]: row for row in connect().history() if row["channel"] == "selection"}
print(rows["S1"]["standing"]["value"], rows["S1"]["state"], rows["S2"]["state"])
`),
  ).toBe("withdrawn read replied\n");
  await receipt.getByRole("button", { name: "Mark read" }).click();
  await expect(receipt).toBeHidden();
});

test("a delayed answer cannot mark the next reply to the same request read", async ({
  kernel,
  page,
}) => {
  const receipt = await resolvedReceipt(page, kernel);
  await kernel.inspect(
    `_current.propose_standing("S1", "confirmed", quote="Keep the monthly totals.")`,
  );
  await receipt.getByRole("button", { name: /^S1, .*Still wanted/ }).click();
  // The server accepts the answer before the busy kernel handles it. Deliver
  // that same command once the reopened request has a second reply.
  const endpoint = "**/api/kernel/set_model_value";
  const queued = page.waitForRequest(endpoint);
  await page.route(endpoint, (route) => route.fulfill({ json: { success: true } }), { times: 1 });
  await receipt.getByRole("button", { name: "Still wanted", exact: true }).click();
  const answer = await queued;
  await page.getByRole("button", { name: "Requests, 1 earlier" }).click();
  await page.getByRole("tab", { name: "Earlier" }).click();
  await page.getByRole("button", { name: "Reopen", exact: true }).click();
  await expect(page.getByRole("button", { name: "Requests, 1 open" })).toBeVisible();
  await kernel.resolve();
  await expect(receipt).toBeVisible();
  await expect(await page.request.fetch(answer)).toBeOK();
  await expect(page.locator("[data-marimo-lens-notice]")).toContainText("The reply changed.");
  await expect(receipt).toBeVisible();
  expect(
    await kernel.execute(`
from marimo_lens import connect
row = [r for r in connect().history() if r["channel"] == "selection"][-1]
print(row["state"], row["standing"])
`),
  ).toBe("replied None\n");
});

test("delivers a committed request to an attached host agent", async ({ kernel, page }) => {
  const agent = await kernel.agent("Notebook reviewer");
  await expect(
    page.getByRole("button", { name: "Paired with Notebook reviewer", exact: true }),
  ).toBeVisible();
  await selectOutput(page, "point", "S1", "Check March revenue");
  await expect
    .poll(agent.messages)
    .toEqual([expect.objectContaining({ kind: "marimo-lens.request" })]);
});

test("editor selections reference a cell without output through its code", async ({
  kernel,
  page,
}) => {
  const line = page.locator(".cm-line", { hasText: "reporting_months = " });
  await selectOutput(page, "point", "S1", "In this cell, add April", line);
  const report = await kernel.inspect();
  const selection = report.selections[0];
  expect(selection).toMatchObject({
    label: "S1",
    target: { kind: "code" },
    anchor: { kind: "rect" },
    snapshot: { status: "available" },
  });
  const cellId = selection.target.cellIds[0];
  expect(selection.cells).toEqual([cellId]);
  expect(selection.etags).toEqual({ [cellId]: expect.stringMatching(/^[0-9a-f]{16}$/) });
  expect(report.brief).toContain("In this cell, add April");
  expect(report.brief).toContain("defines reporting_months");
});

test("dragging across code lines records their range and text", async ({ kernel, page }) => {
  const editor = page.locator(".cm-editor").filter({ hasText: "reporting_months" });
  const cellId = await editor.evaluate((element) =>
    element.closest("[data-cell-id]")?.getAttribute("data-cell-id"),
  );
  expect(cellId).toBeTruthy();
  await kernel.edit([
    {
      id: cellId!,
      code: 'reporting_months = [\n    "January",\n    "February",\n    "March",\n]',
    },
  ]);

  const start = editor.locator(".cm-line").filter({ hasText: '"January",' });
  const end = editor.locator(".cm-line").filter({ hasText: '"February",' });
  await start.scrollIntoViewIfNeeded();
  await expect(end).toBeInViewport();
  await page.getByRole("button", { name: "Select a target", exact: true }).click();
  await expect(page.getByRole("button", { name: "Cancel selection mode" })).toBeVisible();
  const startBox = (await start.boundingBox())!;
  const endBox = (await end.boundingBox())!;
  await drag(
    page,
    startBox,
    { x: startBox.x + startBox.width / 2, y: endBox.y + endBox.height / 2 },
    8,
  );

  const dialog = page.getByRole("dialog", { name: /^Add note for S1,/ });
  const note = dialog.getByRole("textbox", { name: "Note for selection S1" });
  await note.fill("Compare the first two months");
  await dialog.getByRole("button", { name: "Done", exact: true }).click({ noWaitAfter: true });
  await expect(dialog).toBeHidden();

  expect((await kernel.inspect()).selections).toMatchObject([
    {
      label: "S1",
      note: "Compare the first two months",
      target: {
        kind: "code",
        cellIds: [cellId],
        lines: { start: 2, end: 3, text: '    "January",\n    "February",' },
      },
    },
  ]);
});

test("fullscreen region selections keep the inline cell, note, and image", async ({
  kernel,
  page,
}, testInfo) => {
  const chart = page.getByRole("region", { name: "Revenue by month" });
  const output = page.locator('[id^="output-"]', { has: chart });
  const cellId = (await output.getAttribute("id"))!.slice("output-".length);
  const cell = page.locator("[data-cell-id]", { has: chart });
  await selectOutput(page, "point", "S1", "Inline attention");
  await chart.hover();
  await cell.getByTestId("fullscreen-output-button").click();
  await expect(page.getByRole("button", { name: "Exit fullscreen", exact: true })).toBeVisible();

  await selectOutput(page, "region", "S2", "Review this fullscreen region");
  await page.getByRole("button", { name: "Requests, 2 open" }).click();
  await expect(page.getByText("Review this fullscreen region", { exact: true })).toBeVisible();
  await screenshot(page, testInfo, "fullscreen-region-selection");
  await page.getByRole("button", { name: "Exit fullscreen", exact: true }).click();

  await expect(page.getByRole("button", { name: "Exit fullscreen", exact: true })).toBeHidden();
  await expect(page.locator("[data-marimo-lens-selection-id]")).toHaveCount(2);
  const report = await kernel.inspect();
  expect(report.selections).toHaveLength(2);
  const [inline, fullscreen] = report.selections;
  expect(fullscreen).toMatchObject({
    label: "S2",
    note: "Review this fullscreen region",
    target: { kind: "notebook", cellIds: [cellId] },
    anchor: { kind: "rect" },
    snapshot: { status: "available" },
  });
  expect(fullscreen.target).toEqual(inline.target);
  expect(fullscreen.cells).toEqual([cellId]);
  expect(fullscreen.etags).toEqual({ [cellId]: expect.stringMatching(/^[0-9a-f]{16}$/) });
  expect(report.images[fullscreen.id].signature).toBe("89504e470d0a1a0a");
  expect(report.images[fullscreen.id].bytes).toBeGreaterThan(100);

  await chart.evaluate((target) => target.scrollIntoView({ block: "center" }));
  // S2 stays on the chart content it was drawn over, across the chart's
  // center, and its marker takes the pointer there.
  await chart.hover({ position: { x: 8, y: 8 } });
  await cell.getByTestId("fullscreen-output-button").click();
  await page.getByRole("button", { name: "Select a target", exact: true }).click();
  await page.getByRole("button", { name: "Cancel selection mode", exact: true }).click();
  await expect(page.getByRole("button", { name: "Select a target", exact: true })).toBeEnabled();
  await expect(page.getByRole("button", { name: "Exit fullscreen", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Exit fullscreen", exact: true }).click();
});

test("fullscreen hides other cells' markers and keeps keyboard selection on its output", async ({
  kernel,
  page,
}) => {
  const chart = page.getByRole("region", { name: "Revenue by month" });
  const output = page.locator('[id^="output-"]', { has: chart });
  const cellId = (await output.getAttribute("id"))!.slice("output-".length);
  await selectOutput(
    page,
    "point",
    "S1",
    "Keep this inline note",
    page.getByRole("heading", { name: "Regional revenue", exact: true }),
  );
  await chart.evaluate((target) => target.scrollIntoView({ block: "center" }));
  await chart.hover();
  await page
    .locator("[data-cell-id]", { has: chart })
    .getByTestId("fullscreen-output-button")
    .click();
  await expect(page.getByRole("button", { name: "Exit fullscreen", exact: true })).toBeVisible();
  await expect(page.locator("[data-marimo-lens-selection-id]")).toHaveCount(0);

  await page.getByRole("button", { name: "Select a target", exact: true }).click();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  const editor = page.getByRole("dialog", { name: /Add note for S2/ });
  await expect(editor).toBeVisible();
  await editor.getByRole("textbox").fill("Keyboard attention on the fullscreen output");
  await editor.getByRole("button", { name: "Done", exact: true }).click();
  await expect(editor).toBeHidden();
  await expect(page.locator("[data-marimo-lens-selection-id]")).toHaveCount(1);
  await page.getByRole("button", { name: "Exit fullscreen", exact: true }).click();
  await expect(page.locator("[data-marimo-lens-selection-id]")).toHaveCount(2);

  const report = await kernel.inspect();
  expect(report.selections).toHaveLength(2);
  expect(report.selections[0].note).toBe("Keep this inline note");
  expect(report.selections[0].target.cellIds).not.toEqual([cellId]);
  expect(report.selections[1]).toMatchObject({
    note: "Keyboard attention on the fullscreen output",
    target: { kind: "notebook", cellIds: [cellId] },
    anchor: { kind: "point" },
    snapshot: { status: "available" },
  });
});

test("Marimo dialogs cover Lens selection markers", async ({ page }, testInfo) => {
  await selectOutput(page, "point", "S1", "Check dialog stacking");
  await page.getByRole("region", { name: "Revenue by month" }).evaluate((target) => {
    target.scrollIntoView({ block: "center" });
  });
  await page.getByTestId("notebook-menu-dropdown").click();
  await page.getByRole("menuitem", { name: "Pair an agent" }).click();

  const dialog = page.getByRole("dialog", { name: "Pair an agent" });
  const marker = page.locator("[data-marimo-lens-selection-id]");
  await expect(dialog).toBeVisible();
  await expect(marker).toBeVisible();
  await dialog.evaluate(async (surface) => {
    await Promise.all(
      surface.getAnimations({ subtree: true }).map((animation) => animation.finished),
    );
  });

  const dialogBounds = (await dialog.boundingBox())!;
  const markerBounds = (await marker.boundingBox())!;
  const x = markerBounds.x + markerBounds.width / 2;
  const y = markerBounds.y + markerBounds.height / 2;
  expect(x).toBeGreaterThan(dialogBounds.x);
  expect(x).toBeLessThan(dialogBounds.x + dialogBounds.width);
  expect(y).toBeGreaterThan(dialogBounds.y);
  expect(y).toBeLessThan(dialogBounds.y + dialogBounds.height);
  expect(
    await page.evaluate(
      ({ x, y }) => Boolean(document.elementFromPoint(x, y)?.closest('[role="dialog"]')),
      { x, y },
    ),
  ).toBe(true);
  await screenshot(page, testInfo, "dialog-over-selection");
});

test("Marimo sidebar clips a straddling region and its handles", async ({ page }, testInfo) => {
  await selectOutput(page, "region", "S1", "Check application chrome");
  await openSidebarAndStraddleSelection(page, "rect");
  await expectLensClippedByApp(page, "rect");
  await screenshot(page, testInfo, "sidebar-bounds-lens");
});

test("Marimo sidebar clips a point marker at the pane edge", async ({ page }, testInfo) => {
  await selectOutput(page, "point", "S1", "Check point clipping");
  await openSidebarAndStraddleSelection(page, "point");
  await expectLensClippedByApp(page, "point");
  await screenshot(page, testInfo, "sidebar-bounds-point");
});

test("collapsed Lens matches Marimo controls while remaining draggable", async ({
  page,
}, testInfo) => {
  await page.getByRole("button", { name: "Collapse Lens" }).click();
  const lens = page.getByRole("button", { name: "Expand Lens", exact: true });
  await expect(lens).toBeVisible();
  // The tab takes the collapse control's place, under the pointer. Compare it at rest.
  await page.mouse.move(0, 0);
  const save = page.locator('[data-testid="save-button"]');
  const styles = await Promise.all([
    lens.evaluate((element) => {
      const surface = getComputedStyle(element, "::before");
      const bounds = element.getBoundingClientRect();
      return {
        width: bounds.width,
        height: bounds.height,
        borderColor: surface.borderColor,
        borderRadius: surface.borderRadius,
        shadow: surface.boxShadow,
      };
    }),
    save.evaluate((element) => {
      const style = getComputedStyle(element);
      const bounds = element.getBoundingClientRect();
      return {
        width: bounds.width,
        height: bounds.height,
        borderColor: style.borderColor,
        borderRadius: style.borderRadius,
        shadow: style.boxShadow,
      };
    }),
  ]);
  const [lensStyle, marimoStyle] = styles;

  expect(lensStyle.width).toBeCloseTo(marimoStyle.width, 1);
  expect(lensStyle.height).toBeCloseTo(marimoStyle.height, 1);
  expect(Number.parseFloat(lensStyle.borderRadius)).toBeCloseTo(
    Number.parseFloat(marimoStyle.borderRadius),
    1,
  );
  expect(lensStyle).toMatchObject({
    borderColor: marimoStyle.borderColor,
  });
  expect(marimoStyle.shadow).toContain(lensStyle.shadow);
  await screenshot(page, testInfo, "collapsed-native-control");
  const dock = page.locator("[data-marimo-lens-dock]");
  const before = (await dock.boundingBox())!;
  // The grip hangs left of the tab, outside the box that lines up with marimo's.
  const handle = (await lens.locator("[data-ml-dock-grip]").boundingBox())!;
  expect(handle.x + handle.width).toBeLessThanOrEqual(before.x);
  await drag(page, handle, { x: handle.x + handle.width / 2 - 90, y: handle.y - 100 }, 10);
  await expect.poll(async () => (await dock.boundingBox())!.x).toBeLessThan(before.x - 70);
  await expect.poll(async () => (await dock.boundingBox())!.y).toBeLessThan(before.y - 70);
  await expect(lens).toBeVisible();
  await lens.click();
  await expect(page.getByRole("toolbar", { name: "Lens", exact: true })).toBeVisible();
});

async function openSidebarAndStraddleSelection(page: Page, kind: "point" | "rect") {
  await page
    .locator('[aria-label="Sidebar panels"] [role="option"]')
    .first()
    .click({ noWaitAfter: true });
  await expect
    .poll(async () => (await page.getByTestId("helper").boundingBox())?.width ?? 0)
    .toBeGreaterThan(200);
  await page.getByRole("region", { name: "Revenue by month" }).evaluate(
    (target, shift) => {
      const output = target.closest<HTMLElement>('[id^="output-"]');
      if (!output) {
        throw new Error("Revenue output root is unavailable");
      }
      output.style.width = `calc(100% + ${shift}px)`;
      output.style.transform = `translateX(-${shift}px)`;
    },
    // A point's label sits up and right of its dot, so the point goes a little
    // further left for the label to straddle the pane edge.
    kind === "rect" ? 450 : 435,
  );
}

async function expectLensClippedByApp(page: Page, kind: "point" | "rect") {
  await expect
    .poll(async () =>
      page.evaluate(() => {
        const app = document.getElementById("App");
        const portal = document.querySelector<HTMLElement>("[data-marimo-lens-portal]");
        const shadow = portal?.shadowRoot;
        const dock = shadow?.querySelector<HTMLElement>("[data-marimo-lens-dock]");
        const marker = shadow?.querySelector<HTMLElement>("[data-marimo-lens-selection-id]");
        if (!app || !portal || !shadow || !dock || !marker) {
          return null;
        }
        const pane = app.getBoundingClientRect();
        const dockBounds = dock.getBoundingClientRect();
        const markerBounds = marker.getBoundingClientRect();
        const y = markerBounds.top + markerBounds.height / 2;
        const lensOwns = (x: number, atY: number) =>
          Boolean(portal.ownerDocument.elementFromPoint(x, atY)?.closest("[data-marimo-lens-ui]"));
        const handles = [...shadow.querySelectorAll<HTMLElement>("[data-handle]")].map((handle) => {
          const bounds = handle.getBoundingClientRect();
          const x = bounds.left + bounds.width / 2;
          const handleY = bounds.top + bounds.height / 2;
          return { x, y: handleY, inPane: x > pane.left && x < pane.right };
        });
        return {
          portalInApp: portal.parentElement === app,
          dockInside:
            dockBounds.left >= pane.left &&
            dockBounds.right <= pane.right &&
            dockBounds.top >= pane.top &&
            dockBounds.bottom <= pane.bottom,
          straddles: markerBounds.left < pane.left && markerBounds.right > pane.left,
          chromeOwnsHiddenSide: !lensOwns(pane.left - 4, y),
          hiddenHandlesClipped: handles
            .filter(({ inPane }) => !inPane)
            .every(({ x, y: handleY }) => !lensOwns(x, handleY)),
          hiddenHandles: handles.filter(({ inPane }) => !inPane).length,
        };
      }),
    )
    .toEqual({
      portalInApp: true,
      dockInside: true,
      straddles: true,
      chromeOwnsHiddenSide: true,
      hiddenHandlesClipped: true,
      hiddenHandles: kind === "rect" ? 2 : 0,
    });

  // Lens UI outside the pane misses hit testing even where it paints, so
  // compare pixels: the sidebar strip at the pane edge renders the same with
  // the Lens root transparent.
  const strip = await page.evaluate(() => {
    const pane = document.getElementById("App")!.getBoundingClientRect();
    const marker = document
      .querySelector("[data-marimo-lens-portal]")!
      .shadowRoot!.querySelector("[data-marimo-lens-selection-id]")!
      .getBoundingClientRect();
    const y = Math.floor(marker.top) - 24;
    return {
      x: Math.floor(pane.left) - 21,
      y,
      width: 20,
      height: Math.ceil(marker.bottom) + 8 - y,
    };
  });
  const root = page.locator("[data-marimo-lens-root]");
  const withLens = await page.screenshot({ clip: strip });
  await root.evaluate((element: HTMLElement) =>
    element.style.setProperty("opacity", "0", "important"),
  );
  const withoutLens = await page.screenshot({ clip: strip });
  await root.evaluate((element: HTMLElement) => element.style.removeProperty("opacity"));
  expect(withLens.equals(withoutLens)).toBe(true);
}

/** Resolve a selection on the revenue chart and return its receipt. */
async function resolvedReceipt(page: Page, kernel: Kernel): Promise<Locator> {
  await selectOutput(page, "point", "S1", "Check the revenue totals");
  const report = await kernel.inspect();
  await kernel.resolve();
  const receipt = receiptAt(page, report.selections[0].target.cellIds[0]);
  await expect(receipt).toContainText("Check the revenue totals");
  return receipt;
}

function receiptAt(page: Page, cellId: string): Locator {
  return page.locator(`[data-marimo-lens-cell-host="${cellId}"] [data-marimo-lens-receipt]`);
}

async function receiptCell(receipt: Locator): Promise<string> {
  return receipt.evaluate((card) => {
    const root = card.getRootNode();
    const cellId =
      root instanceof ShadowRoot ? root.host.getAttribute("data-marimo-lens-cell-host") : null;
    if (!cellId) {
      throw new Error("A receipt renders in a cell host");
    }
    return cellId;
  });
}
