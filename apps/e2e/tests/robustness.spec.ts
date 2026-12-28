import type { Page } from "@playwright/test";

import { expect } from "@playwright/test";

import { editNote, openLens, rowAction, seedSelections, selectOutput, test } from "./support";

declare global {
  interface Window {
    encodingGate: { started: number; release: () => void };
  }
}

async function interceptEncoding(page: Page, mode: "fail" | "hold") {
  await page.evaluate((mode) => {
    const native = HTMLCanvasElement.prototype.toBlob;
    const pending: Array<() => void> = [];
    window.encodingGate = {
      started: 0,
      release: () => {
        HTMLCanvasElement.prototype.toBlob = native;
        for (const encode of pending.splice(0)) {
          encode();
        }
      },
    };
    // Hold the real browser encoder to make the capture/mutation ordering deterministic.
    HTMLCanvasElement.prototype.toBlob = function (callback, type, quality) {
      window.encodingGate.started += 1;
      if (mode === "fail") {
        callback(null);
      } else {
        pending.push(() => native.call(this, callback, type, quality));
      }
    };
  }, mode);
}

async function openSelections(page: Page) {
  await page.getByRole("button", { name: /^Requests,/ }).click();
  await expect(page.getByRole("region", { name: "Requests", exact: true })).toBeVisible();
}

/** Mark the receipt of `label` as read, which settles it, and reopen it from Earlier. */
async function reopen(page: Page, label: string) {
  await openSelections(page);
  const sheet = page.getByRole("region", { name: "Requests", exact: true });
  await rowAction(page, label, "Mark read").click();
  await sheet.getByRole("tab", { name: "Earlier" }).click();
  await rowAction(page, label, "Reopen").first().click();
  await page.keyboard.press("Escape");
}

test("stale and partially invalid agent resolutions preserve the current annotations atomically", async ({
  kernel,
  page,
}) => {
  await selectOutput(page, "point", "S1", "Original request");
  await kernel.inspect(`held["requests"] = _current.requests`);
  const editor = await editNote(page, "S1");
  await editor.getByRole("textbox").fill("User changed the request");
  await editor.getByRole("button", { name: "Done", exact: true }).click();
  const current = await kernel.inspect();
  const stale = await kernel.inspect(`try:
    _current.resolve(*held["requests"], summary="Checked the revenue totals")
except _lens_api.LensError as _caught:
    _error = {"code": _caught.code, "revision": _caught.revision}`);
  expect(stale.error).toEqual({ code: "revision_conflict", revision: current.revision });
  expect(stale).toMatchObject({
    revision: current.revision,
    selections: current.selections,
  });
  expect(stale.images).toEqual(current.images);
  const invalid = await kernel.inspect(`import dataclasses as _dataclasses
_requests = _current.requests
try:
    _current.resolve(*_requests, _dataclasses.replace(_requests[0], id="missing-selection"), summary="Checked the revenue totals")
except _lens_api.LensError as _caught:
    _error = {"code": _caught.code, "revision": _caught.revision}`);
  expect(invalid.error?.code).toBe("request_not_found");
  expect(invalid).toMatchObject({
    revision: current.revision,
    selections: current.selections,
  });
  expect(invalid.images).toEqual(current.images);
  expect((await kernel.resolve()).selections).toEqual([]);
  await expect(page.getByRole("button", { name: "Requests, 1 replied" })).toBeVisible();
});

test("an encoder failure preserves the request and reopening captures fresh evidence", async ({
  kernel,
  page,
}) => {
  await interceptEncoding(page, "fail");
  await selectOutput(page, "region", "S1", "Keep this request even if the image fails");
  await expect.poll(() => page.evaluate(() => window.encodingGate.started)).toBeGreaterThan(0);
  await expect
    .poll(async () => (await kernel.inspect()).selections[0].snapshot.status)
    .toBe("failed");
  const failed = await kernel.inspect();
  expect(failed.images).toEqual({});
  expect(failed.brief).toContain("Keep this request even if the image fails");
  expect(failed.brief).toContain("Image: none (failed).");
  await page.evaluate(() => window.encodingGate.release());
  await kernel.resolve();
  await reopen(page, "S1");
  await expect
    .poll(async () => (await kernel.inspect()).selections[0].snapshot.status)
    .toBe("available");
  const recovered = await kernel.inspect();
  expect(recovered.selections[0]).toMatchObject({
    id: failed.selections[0].id,
    note: failed.selections[0].note,
    anchor: failed.selections[0].anchor,
  });
  expect(recovered.images[failed.selections[0].id].signature).toBe("89504e470d0a1a0a");
});

test("deleting a selection while PNG encoding is pending cannot resurrect it or its image", async ({
  kernel,
  page,
}) => {
  await interceptEncoding(page, "hold");
  await selectOutput(page, "point", "S1", "Delete before encoding completes");
  await expect.poll(() => page.evaluate(() => window.encodingGate.started)).toBeGreaterThan(0);
  const pending = await kernel.inspect();
  expect(pending.selections[0].snapshot.status).toBe("pending");
  await openSelections(page);
  await page.getByRole("button", { name: "Remove S1", exact: true }).click();
  // Removing the last open request empties the sheet, which closes it.
  await expect(page.getByRole("region", { name: "Requests", exact: true })).toBeHidden();
  await page.evaluate(() => window.encodingGate.release());
  await selectOutput(page, "region", "S2", "The next request still works");
  const result = await kernel.inspect();
  expect(result.selections.map(({ label }) => label)).toEqual(["S2"]);
  expect(Object.keys(result.images)).toEqual([result.selections[0].id]);
  expect(result.images[pending.selections[0].id]).toBeUndefined();
});

test("output replacement during capture rejects the old pixels and supports a new annotation", async ({
  kernel,
  page,
}) => {
  await interceptEncoding(page, "hold");
  await selectOutput(page, "point", "S1", "Output is about to rerun");
  await expect.poll(() => page.evaluate(() => window.encodingGate.started)).toBeGreaterThan(0);
  await page.getByRole("checkbox", { name: "Show revenue" }).uncheck();
  await expect(page.getByRole("region", { name: "Revenue by month" })).toBeHidden();
  await page.getByRole("checkbox", { name: "Show revenue" }).check();
  await expect(page.getByRole("region", { name: "Revenue by month" })).toBeVisible();
  await page.evaluate(() => window.encodingGate.release());
  await expect
    .poll(async () => (await kernel.inspect()).selections[0].snapshot.status)
    .toBe("failed");
  await selectOutput(page, "point", "S2", "Observe the replacement output");
  const result = await kernel.inspect();
  expect(result.selections.map(({ snapshot }) => snapshot.status)).toEqual(["failed", "available"]);
  expect(Object.keys(result.images)).toEqual([result.selections[1].id]);
  expect(result.selections[0].target.cellIds).toEqual(result.selections[1].target.cellIds);
});

test("cancelling a region drag leaves no annotation and releases notebook controls", async ({
  kernel,
  page,
}) => {
  const target = page.getByRole("region", { name: "Revenue by month" });
  await target.scrollIntoViewIfNeeded();
  await page.getByRole("button", { name: "Select a target", exact: true }).click();
  const bounds = await target.boundingBox();
  if (!bounds) {
    throw new Error("Revenue output is unavailable");
  }
  await page.mouse.move(bounds.x + 30, bounds.y + 40);
  await page.mouse.down();
  await page.mouse.move(bounds.x + 150, bounds.y + 100, { steps: 6 });
  await page.keyboard.press("Escape");
  await page.mouse.up();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect((await kernel.inspect()).selections).toEqual([]);
  await page.getByRole("checkbox", { name: "Show revenue" }).uncheck();
  await expect(target).toBeHidden();
  await page.getByRole("checkbox", { name: "Show revenue" }).check();
  await selectOutput(page, "region", "S1", "Region after cancellation");
  expect((await kernel.inspect()).selections[0].anchor.kind).toBe("rect");
});

test("duplicate views retain one owner and the same kernel selections", async ({
  kernel,
  page,
}) => {
  await selectOutput(page, "point", "S1", "Survive view replacement");
  const before = await kernel.inspect();
  const views = page.getByRole("combobox", { name: "Lens views" });
  await views.selectOption({ label: "Duplicate" });
  await expect(page.getByText("Lens is already active", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Select a target", exact: true })).toHaveCount(1);
  const connected = await kernel.connectReport();
  expect(connected.connected).toBe(true);
  expect(connected.selections).toEqual(before.selections);
  await views.selectOption({ label: "Hidden" });
  await expect(page.getByRole("button", { name: "Select a target", exact: true })).toHaveCount(0);
  // The mounted Lens stays connected while no view shows it.
  const hidden = await kernel.connectReport();
  expect(hidden.connected).toBe(true);
  expect(hidden.selections).toEqual(before.selections);
  await views.selectOption({ label: "Single" });
  await expect(page.getByRole("button", { name: "Select a target", exact: true })).toHaveCount(1);
  const after = await kernel.inspect();
  expect(after).toMatchObject({
    revision: before.revision,
    selections: before.selections,
  });
  expect(after.images).toEqual(before.images);
  await selectOutput(page, "region", "S2", "Exactly one new annotation");
  expect((await kernel.inspect()).selections.map(({ label }) => label)).toEqual(["S1", "S2"]);
});

test("the selection limit rejects overflow and deletion restores capacity", async ({
  kernel,
  page,
}) => {
  await interceptEncoding(page, "fail");
  await selectOutput(page, "point", "S1", "First selection");
  expect((await seedSelections(kernel)).selections).toHaveLength(63);
  await expect(page.getByRole("button", { name: "Requests, 63 open" })).toBeVisible();
  await selectOutput(page, "point", "S64", "Last available selection");
  const full = await kernel.inspect();
  expect(full.selections).toHaveLength(64);
  await page.getByRole("region", { name: "Revenue by month" }).scrollIntoViewIfNeeded();
  await page.getByRole("button", { name: "Select a target", exact: true }).click();
  await page
    .getByRole("region", { name: "Revenue by month" })
    .click({ position: { x: 40, y: 40 } });
  const refused = page.getByRole("dialog", { name: /Add note for S65/ });
  await refused.getByRole("textbox").fill("One too many");
  await refused.getByRole("button", { name: "Done", exact: true }).click();
  await expect(refused.getByRole("alert")).toHaveText("Lens supports up to 64 selections.");
  await expect(refused.getByRole("textbox")).toHaveValue("One too many");
  expect(await kernel.inspect()).toMatchObject({
    revision: full.revision,
    selections: full.selections,
  });
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await expect(refused).toBeHidden();
  await openSelections(page);
  await page.getByRole("button", { name: "Remove S1", exact: true }).click();
  const sheet = page.getByRole("region", { name: "Requests", exact: true });
  await expect(sheet.getByRole("button", { name: "Remove S1", exact: true })).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(sheet).toBeHidden();
  await page.evaluate(() => window.encodingGate.release());
  await selectOutput(page, "region", "S65", "Capacity is available again");
  const recovered = await kernel.inspect();
  expect(recovered.selections).toHaveLength(64);
  expect(recovered.selections.map(({ label }) => label)).not.toContain("S1");
  expect(recovered.selections.at(-1)?.snapshot.status).toBe("available");
});

test("unmounting during capture settles the interrupted image after remount", async ({
  kernel,
  page,
}) => {
  await interceptEncoding(page, "hold");
  await selectOutput(page, "point", "S1", "Retain the request across a view rerun");
  await expect.poll(() => page.evaluate(() => window.encodingGate.started)).toBeGreaterThan(0);
  const pending = await kernel.inspect();
  const views = page.getByRole("combobox", { name: "Lens views" });
  await views.selectOption({ label: "Hidden" });
  await expect(page.getByRole("button", { name: "Select a target", exact: true })).toHaveCount(0);
  await page.evaluate(() => window.encodingGate.release());
  await views.selectOption({ label: "Single" });
  await expect(page.getByRole("button", { name: "Select a target", exact: true })).toBeVisible();
  await expect
    .poll(async () => (await kernel.inspect()).selections[0].snapshot.status)
    .toBe("failed");
  const interrupted = await kernel.inspect();
  expect(interrupted.selections[0]).toMatchObject({
    id: pending.selections[0].id,
    note: pending.selections[0].note,
  });
  expect(interrupted.images).toEqual({});
  await kernel.resolve();
  await reopen(page, "S1");
  await expect
    .poll(async () => (await kernel.inspect()).selections[0].snapshot.status)
    .toBe("available");
});

test(
  "touch dragging and cancellation leave the next dock action usable",
  { tag: "@single-project" },
  async ({ page }) => {
    const session = await page.context().newCDPSession(page);
    const grip = page.getByRole("toolbar", { name: "Lens", exact: true });
    const start = (await grip.boundingBox())!;
    const dock = page.locator("[data-marimo-lens-dock]");
    const before = (await dock.boundingBox())!;
    const x = start.x + start.width / 2;
    const y = start.y + start.height / 2;
    await session.send("Input.dispatchTouchEvent", {
      type: "touchStart",
      touchPoints: [{ x, y, id: 1 }],
    });
    await session.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: [{ x: x + 40, y: y - 120, id: 1 }],
    });
    await session.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await expect.poll(async () => (await dock.boundingBox())!.y).toBeCloseTo(before.y - 120, 0);
    await page.getByRole("button", { name: "Collapse Lens" }).click();
    const pill = page.getByRole("button", { name: "Expand Lens", exact: true });
    // The dock's resize observer re-anchors the collapsed pill before the next paint.
    await page.evaluate(
      () =>
        new Promise<void>((resolve) => {
          requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
        }),
    );
    const closed = (await pill.boundingBox())!;
    await session.send("Input.dispatchTouchEvent", {
      type: "touchStart",
      touchPoints: [{ x: closed.x + 20, y: closed.y + 20, id: 1 }],
    });
    await session.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: [{ x: closed.x + 40, y: closed.y - 80, id: 1 }],
    });
    await session.send("Input.dispatchTouchEvent", { type: "touchCancel", touchPoints: [] });
    await expect.poll(async () => (await dock.boundingBox())!.y).toBeCloseTo(closed.y, 0);
    await pill.click();
    await expect(grip).toBeVisible();
    await session.detach();
  },
);

test(
  "touch dragging creates a region selection",
  { tag: "@single-project" },
  async ({ kernel, page }) => {
    const session = await page.context().newCDPSession(page);
    const target = page.getByRole("region", { name: "Revenue by month" });
    await target.scrollIntoViewIfNeeded();
    await page
      .getByRole("button", { name: "Select a target", exact: true })
      .click({ noWaitAfter: true });
    await expect(
      page.getByRole("button", { name: "Cancel selection mode", exact: true }),
    ).toBeVisible();
    const bounds = await target.boundingBox();
    if (!bounds) {
      throw new Error("Revenue output is unavailable");
    }
    const x = bounds.x + bounds.width * 0.3;
    const y = bounds.y + bounds.height * 0.35;
    await session.send("Input.dispatchTouchEvent", {
      type: "touchStart",
      touchPoints: [{ x, y, id: 1 }],
    });
    // Holding still for a moment starts a region. Moving at once scrolls.
    await expect(page.locator('[data-kind="point"][aria-hidden]')).toBeVisible();
    await session.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: [{ x: x + bounds.width * 0.35, y: y + bounds.height * 0.45, id: 1 }],
    });
    await session.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });

    const editor = page.getByRole("dialog", { name: /Add note for S1/ });
    await expect(editor).toBeVisible();
    await editor.getByRole("button", { name: "Done", exact: true }).click({ noWaitAfter: true });
    await expect(editor).toBeHidden();
    expect((await kernel.inspect()).selections[0].anchor.kind).toBe("rect");
    await session.detach();
  },
);

test(
  "invalid or unavailable position storage preserves dock controls",
  { tag: "@single-project" },
  async ({ page }) => {
    const grip = page.getByRole("toolbar", { name: "Lens", exact: true });
    const dock = page.locator("[data-marimo-lens-dock]");
    const views = page.getByRole("combobox", { name: "Lens views" });
    const remount = async () => {
      await views.selectOption("Hidden");
      await expect(dock).toHaveCount(0);
      await views.selectOption("Single");
      await expect(dock).toBeVisible();
    };
    await page.evaluate(() =>
      localStorage.setItem("marimo-lens:dock-position:v2", '{"x":null,"y":1e999}'),
    );
    await remount();
    await expect(grip).toBeVisible();
    const initial = (await dock.boundingBox())!;
    expect(initial.y + initial.height).toBeLessThan(page.viewportSize()!.height);
    await page.evaluate(() => {
      const get = Storage.prototype.getItem;
      const set = Storage.prototype.setItem;
      Storage.prototype.getItem = function (key) {
        if (key.startsWith("marimo-lens:")) {
          throw new DOMException("Denied", "SecurityError");
        }
        return get.call(this, key);
      };
      Storage.prototype.setItem = function (key, value) {
        if (key.startsWith("marimo-lens:")) {
          throw new DOMException("Denied", "SecurityError");
        }
        return set.call(this, key, value);
      };
    });
    await remount();
    // Without storage Lens cannot recall that it was open.
    await openLens(page);
    await grip.press("Shift+ArrowUp");
    await expect.poll(async () => (await dock.boundingBox())!.y).toBeCloseTo(initial.y - 40, 0);
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.getByRole("button", { name: "Collapse Lens" }).click();
    await expect(page.getByRole("button", { name: "Expand Lens", exact: true })).toBeVisible();
    expect(
      await dock.evaluate(
        (element) =>
          element
            .getAnimations({ subtree: true })
            .filter((animation) => animation.playState === "running").length,
      ),
    ).toBe(0);
  },
);
