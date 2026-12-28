import type { Locator } from "@playwright/test";

import { expect } from "@playwright/test";

import type { Kernel } from "../host/kernel";

import {
  applySettings,
  drag,
  editNote,
  expectInsideViewport,
  rowAction,
  screenshot,
  seedSelections,
  selectOutput,
  test,
} from "./support";

test("point and region attention survive note edits, resolution, and image recapture", async ({
  kernel,
  page,
}, testInfo) => {
  await selectOutput(page, "point", "S1", "Check February");
  await selectOutput(page, "region", "S2", "Compare the quarter");
  await expect
    .poll(async () => (await kernel.inspect()).selections.map(({ snapshot }) => snapshot.status))
    .toEqual(["available", "available"]);
  const before = await kernel.inspect();
  expect(before.selections).toMatchObject([
    {
      label: "S1",
      note: "Check February",
      anchor: { kind: "point" },
      target: { kind: "notebook" },
      snapshot: { status: "available" },
    },
    {
      label: "S2",
      note: "Compare the quarter",
      anchor: { kind: "rect" },
      snapshot: { status: "available" },
    },
  ]);
  for (const selection of before.selections) {
    expect(selection.target.cellIds).toHaveLength(1);
    const [cellId] = selection.target.cellIds;
    expect(selection.cells).toEqual([cellId]);
    expect(selection.etags).toEqual({ [cellId]: expect.stringMatching(/^[0-9a-f]{16}$/) });
    expect(before.images[selection.id].signature).toBe("89504e470d0a1a0a");
    expect(before.images[selection.id].bytes).toBeGreaterThan(100);
  }
  expect(before.brief).toContain("Revenue by month");
  expect(before.brief).toContain("Compare the quarter");
  await page.getByRole("button", { name: "Requests, 2 open" }).click();
  const sheet = page.getByRole("region", { name: "Requests", exact: true });
  await expectInsideViewport(page, sheet);
  // Both selections are on one unnamed cell, which each row names in its
  // description before the time it was made, and never by its ID.
  await expect(sheet.locator("[data-marimo-lens-row-target]").first()).toHaveAccessibleDescription(
    /^Unnamed cell, /,
  );
  // Now lists the newest selection first.
  const rowTargets = sheet.locator("[data-marimo-lens-row-target]");
  await expect(rowTargets.nth(0)).toHaveAccessibleName(/selection S2,/);
  await expect(rowTargets.nth(1)).toHaveAccessibleName(/selection S1,/);
  await expect(sheet).not.toContainText(before.selections[0].target.cellIds[0], {
    useInnerText: true,
  });
  await expect(sheet).toHaveCSS("opacity", "1");
  await screenshot(page, testInfo, "requests");
  const mark = page.locator(`button[data-marimo-lens-selection-id="${before.selections[0].id}"]`);
  const resting = await mark.evaluate((element) => getComputedStyle(element).backgroundColor);
  await rowTargets.nth(1).hover();
  await expect(mark).not.toHaveCSS("background-color", resting);
  await expect(rowTargets.nth(0)).toHaveAttribute("aria-current", "true");
  expect((await kernel.inspect()).revision).toBe(before.revision);
  await sheet.getByRole("button", { name: "Close panel" }).click();
  await expect(page.getByRole("button", { name: "Requests, 2 open" })).toBeFocused();
  await expect(mark).toHaveCSS("background-color", resting);
  await expect(sheet).toBeHidden();
  const editor = await editNote(page, "S1");
  await expectInsideViewport(page, editor);
  await editor.getByRole("textbox").fill("Explain the February increase");
  await screenshot(page, testInfo, "note-editor");
  await editor.getByRole("button", { name: "Done", exact: true }).click();
  await expect(editor).toBeHidden();
  expect(
    (
      await kernel.inspect(
        `_current.resolve(_current.open_request("Explain the revenue dip"), summary="The dip follows the March refunds")`,
      )
    ).error,
  ).toBeNull();
  const resolved = await kernel.resolve();
  expect(resolved.selections).toEqual([]);
  expect(resolved.images).toEqual({});
  await page.getByRole("button", { name: "Requests, 3 replied" }).click();
  await expectInsideViewport(page, sheet);
  const entries = sheet.getByRole("list", { name: "Now" }).getByRole("listitem");
  await expect(entries.filter({ hasText: "Compare the quarter" })).toBeVisible();
  // Mark read settles S1, whose changes are all still in the code, so it moves to Earlier.
  await rowAction(page, "S1", "Mark read").click();
  await expect(page.getByRole("button", { name: "Requests, 2 replied, 1 earlier" })).toBeVisible();
  await expect(sheet.getByRole("tab", { name: "Now 2" })).toHaveAttribute("aria-selected", "true");
  await sheet.getByRole("tab", { name: "Earlier" }).click();
  const earlierS1 = sheet
    .getByRole("list", { name: "Earlier" })
    .getByRole("listitem")
    .filter({ hasText: "Explain the February increase" });
  await expect(
    earlierS1.getByRole("button", { name: /^S1, Explain the February increase, / }),
  ).toBeVisible();
  await expect(earlierS1.locator("[data-marimo-lens-status]")).toHaveCount(0);
  await earlierS1.getByRole("button", { name: "View image of S1", exact: true }).click();
  const panel = page.getByRole("dialog", { name: "Selection image for S1" });
  await expect(panel).toContainText("Explain the February increase");
  await expect(panel).toContainText("This annotated image is available to vision-capable agents.");
  const recordedImage = panel.locator("[data-marimo-lens-image]");
  await expect
    .poll(() => recordedImage.evaluate((element: HTMLImageElement) => element.naturalWidth))
    .toBeGreaterThan(0);
  await screenshot(page, testInfo, "earlier");
  await page.keyboard.press("Escape");
  await expect(panel).toBeHidden();
  await expect(sheet).toBeVisible();
  await earlierS1.hover();
  await earlierS1.getByRole("button", { name: "Reopen", exact: true }).click();
  // A reopened request waits for the agent again, so it returns to Now.
  await expect(page.getByRole("button", { name: "Requests, 2 replied, 1 open" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect
    .poll(async () => (await kernel.inspect()).selections[0]?.snapshot.status)
    .toBe("available");
  const reopened = await kernel.inspect();
  expect(reopened.selections).toMatchObject([
    {
      id: before.selections[0].id,
      label: "S1",
      note: "Explain the February increase",
      anchor: before.selections[0].anchor,
      snapshot: { status: "available" },
    },
  ]);
  expect(reopened.images[before.selections[0].id].signature).toBe("89504e470d0a1a0a");
  expect(reopened.revision).toBeGreaterThan(before.revision);
  await page.getByRole("button", { name: "Collapse Lens" }).click();
  await expectInsideViewport(page, page.getByRole("button", { name: /^Expand Lens/ }));
  await screenshot(page, testInfo, "collapsed");
});

test("work waits for a reveal to close and ends with the reply", async ({
  kernel,
  page,
}, testInfo) => {
  await selectOutput(page, "point", "S1", "Check this month");
  const attention = page.locator("[data-marimo-lens-target-attention]");
  const before = await kernel.inspect();
  await expect(attention).toBeHidden();
  await kernel.inspect(`_current.brief("S1")`);
  await expect(attention).toHaveAttribute("data-kind", "activity");
  await expect(attention).toContainText("Working");
  await screenshot(page, testInfo, "working");
  const revealed = await kernel.inspect(
    `_current.reveal(_current.requests[0], duration_ms=None, message="Compare these months")`,
  );
  await expect(attention).toHaveAttribute("data-kind", "reveal");
  await expect(page.getByText("Compare these months", { exact: true })).toBeVisible();
  expect(revealed.revision).toBe(before.revision);
  expect(revealed.selections).toEqual(before.selections);
  await screenshot(page, testInfo, "reveal");
  await kernel.inspect(`_current.brief("S1")`);
  await expect(attention).toHaveAttribute("data-kind", "reveal");
  await page.getByRole("button", { name: "Dismiss reveal" }).click();
  await expect(attention).toHaveAttribute("data-kind", "activity");
  await kernel.inspect(`_current.resolve("S1", summary="Checked the month")`);
  await expect(attention).toBeHidden();
});

test(
  "keyboard selection reaches a scope containing only text",
  { tag: "@single-project" },
  async ({ kernel, page }) => {
    await page.evaluate(() => {
      const scope = document.createElement("section");
      scope.id = "text-only-scope";
      scope.dataset.marimoLensScope = "article";
      scope.textContent = "A scope without element descendants";
      scope.style.padding = "12px";
      document.body.prepend(scope);
    });
    await page.keyboard.press("Alt+l");
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog", { name: /Add note for S1/ });
    await dialog.getByRole("textbox").fill("Review this text-only region");
    await dialog.getByRole("button", { name: "Done", exact: true }).click();
    const report = await kernel.inspect();
    expect(report.selections).toMatchObject([
      { target: { kind: "dom", domSelector: "#text-only-scope", cellIds: [] } },
    ]);
  },
);

test("configured DOM targets retain attention while their output disappears and returns", async ({
  kernel,
  notebook,
  page,
}) => {
  await chooseDomTargets(kernel, notebook);
  await selectOutput(page, "region", "S1", "Compare these bars");
  const captured = await kernel.inspect();
  expect(captured.selections).toMatchObject([
    {
      target: { kind: "dom" },
      anchor: { kind: "rect" },
    },
  ]);
  const { target } = captured.selections[0];
  if (target.kind !== "dom") {
    throw new Error("Expected a DOM target");
  }
  const selector = target.domSelector;
  await expect(page.locator(selector)).toHaveAttribute("aria-label", "Revenue by month");
  await page.getByRole("checkbox", { name: "Show revenue" }).uncheck();
  await expect(page.getByRole("region", { name: "Revenue by month" })).toBeHidden();
  await page.getByRole("button", { name: "Requests, 1 open" }).click();
  await expect(
    page.getByRole("button", { name: /Current selection S1,.*not on this page now/ }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Requests, 1 open" }).click();
  await page.getByRole("checkbox", { name: "Show revenue" }).check();
  await expect(page.getByRole("region", { name: "Revenue by month" })).toBeVisible();
  await page.getByRole("button", { name: "Requests, 1 open" }).click();
  await expect(
    page.getByRole("button", { name: /Current selection S1,.*not on this page now/ }),
  ).toBeHidden();
  await expect(
    page.getByRole("button", { name: /Current selection S1, Compare these bars/ }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  const restored = await kernel.inspect();
  expect(restored.selections).toEqual(captured.selections);
  expect(restored.images).toEqual(captured.images);
});

async function contrastRatio(label: Locator): Promise<number> {
  return label.evaluate((element) => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 1;
    const context = canvas.getContext("2d");
    if (!context) {
      throw new Error("Canvas is unavailable");
    }
    const ancestors: Array<Element> = [];
    for (let ancestor: Element | null = element; ancestor; ancestor = ancestor.parentElement) {
      ancestors.unshift(ancestor);
    }
    context.fillStyle = "white";
    context.fillRect(0, 0, 1, 1);
    for (const ancestor of ancestors) {
      context.fillStyle = getComputedStyle(ancestor).backgroundColor;
      context.fillRect(0, 0, 1, 1);
    }
    const luminance = () => {
      const color = context.getImageData(0, 0, 1, 1).data;
      const linear = Array.from(color)
        .slice(0, 3)
        .map((channel) => {
          const value = channel / 255;
          return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
        });
      return linear[0] * 0.2126 + linear[1] * 0.7152 + linear[2] * 0.0722;
    };
    const first = luminance();
    context.fillStyle = getComputedStyle(element).color;
    context.fillRect(0, 0, 1, 1);
    const second = luminance();
    return (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05);
  });
}

test("live theme changes preserve attention and readable selection labels", async ({
  kernel,
  page,
  colorScheme,
}, testInfo) => {
  await selectOutput(page, "point", "S1", "Keep this selection");
  expect(
    (
      await kernel.inspect(
        `_current.resolve(_current.open_request("Explain the revenue dip"), summary="The dip follows the March refunds")`,
      )
    ).error,
  ).toBeNull();
  const before = await kernel.inspect();
  await page.getByRole("button", { name: "Requests, 1 replied, 1 open" }).click();
  const label = page
    .getByRole("button", { name: /Current selection S1, Keep this selection/ })
    .getByText("S1", { exact: true });
  await expect.poll(() => contrastRatio(label)).toBeGreaterThanOrEqual(4.5);
  const nextScheme = colorScheme === "dark" ? "light" : "dark";
  await page.emulateMedia({ colorScheme: nextScheme });
  await expect(page.locator("body")).toHaveAttribute("data-theme", nextScheme);
  await expect.poll(() => contrastRatio(label)).toBeGreaterThanOrEqual(4.5);
  await screenshot(page, testInfo, "theme-switch");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Collapse Lens" }).click();
  const collapsed = page.getByRole("button", { name: "Expand Lens, 1 replied, 1 open" });
  await expect(collapsed.locator("[data-marimo-lens-dock-badge]")).toBeVisible();
  await page.getByRole("button", { name: /^Expand Lens/ }).click();
  const after = await kernel.inspect();
  expect(after.selections).toEqual(before.selections);
  expect(after.revision).toBe(before.revision);
});

test(
  "custom regions retain symbolic sources through kernel context and reject retargeting",
  { tag: "@single-project" },
  async ({ kernel, notebook, page }) => {
    await chooseDomTargets(kernel, notebook);
    const cellId = await page
      .getByRole("checkbox", { name: "Show revenue" })
      .evaluate((control) => {
        let current: Element | null = control;
        let id: string | undefined;
        while (current) {
          if (current.id.startsWith("output-")) {
            id = current.id.slice("output-".length);
          }
          if (current.matches("marimo-island[data-cell-id]")) {
            id = current.getAttribute("data-cell-id") ?? undefined;
          }
          if (id) {
            break;
          }
          const root = current.getRootNode();
          current = current.parentElement ?? (root instanceof ShadowRoot ? root.host : null);
        }
        if (!id) {
          throw new Error("The control has no producing output");
        }
        const host = document.createElement("span");
        host.id = "visibility-input";
        host.hidden = true;
        host.dataset.marimoLensCellId = id;
        host.dataset.marimoLensSelector = "show_revenue.value";
        host.dataset.marimoLensLabel = "show_revenue.value";
        document.body.append(host);
        const region = document.getElementById("revenue-chart")!;
        region.setAttribute("data-marimo-lens-inputs", host.id);
        region.setAttribute("data-marimo-lens-label", "Revenue visibility");
        region.setAttribute(
          "data-marimo-lens-render-source",
          JSON.stringify({ path: "src/report.ts", symbol: "revenueCard", line: 12 }),
        );
        region.setAttribute(
          "data-marimo-lens-media",
          JSON.stringify({ path: "report.pdf", page: 2 }),
        );
        return id;
      });
    await page.getByRole("button", { name: "Select a target", exact: true }).click();
    await page.getByRole("region", { name: "Revenue by month" }).hover();
    const label = page.locator("[data-marimo-lens-target-label]");
    await expect(label).toHaveText("Revenue visibilityshow_revenue.value");
    await page.keyboard.press("Escape");
    await page.locator("#visibility-input").evaluate((host) => {
      host.setAttribute("data-marimo-lens-label", "Visibility control");
    });
    await selectOutput(page, "point", "S1", "Inspect the custom region input");
    const captured = await kernel.inspect();
    expect(captured.selections).toMatchObject([
      {
        target: {
          kind: "dom",
          cellIds: [cellId],
          sources: [{ cellId, selector: "show_revenue.value" }],
        },
        cells: [cellId],
        etags: {},
        snapshot: { status: "available" },
        description: {
          label: "Revenue visibility",
          detail: "Visibility control",
          renderSource: { path: "src/report.ts", symbol: "revenueCard", line: 12 },
          media: { path: "report.pdf", page: 2 },
        },
      },
    ]);
    expect(captured.brief).toContain("Part: a point on the DOM target");
    expect(captured.brief).toContain("Revenue visibility");
    await page
      .locator("#revenue-chart")
      .evaluate((element) => element.setAttribute("data-marimo-lens-label", "Updated label"));
    await page.getByRole("button", { name: "Requests, 1 open" }).click();
    await expect(page.getByRole("button", { name: /Current selection S1,/ })).toBeVisible();
    await page
      .locator("#visibility-input")
      .evaluate((element) => element.replaceWith(element.cloneNode(true)));
    await expect(
      page.getByRole("button", { name: /Current selection S1,.*not on this page now/ }),
    ).toHaveCount(0);
    await page.keyboard.press("Escape");
    await kernel.resolve();
    await page.getByRole("button", { name: "Requests, 1 replied" }).click();
    await rowAction(page, "S1", "Mark read").click();
    await page.getByRole("tab", { name: "Earlier" }).click();
    await page.getByRole("list", { name: "Earlier" }).getByRole("listitem").hover();
    await rowAction(page, "S1", "Reopen").click();
    // Reopen keeps the description the selection had when it was made.
    await expect
      .poll(async () => (await kernel.inspect()).selections[0]?.description?.label)
      .toBe("Revenue visibility");
    // A changed input signature invalidates the target even when its element stays mounted.
    await page.locator("#visibility-input").evaluate((host) => {
      host.setAttribute("data-marimo-lens-selector", "target_mode.value");
    });
    await expect(
      page.getByRole("button", { name: /Current selection S1,.*not on this page now/ }),
    ).toBeVisible();
  },
);

test(
  "selecting a link inside an output does not follow the link",
  { tag: "@app-view" },
  async ({ page }) => {
    const link = page.getByRole("link", { name: "Read the methodology" });
    const heading = page.getByRole("heading", { name: "Methodology" });
    await expect(link).toHaveAttribute("href", /#methodology$/);
    await link.click();
    await expect(page).toHaveURL(/#methodology$/);
    await expect(heading).toBeInViewport();
    await page.evaluate(() => history.replaceState(null, "", location.pathname + location.search));
    await link.scrollIntoViewIfNeeded();
    const url = page.url();
    await page
      .getByRole("button", { name: "Select a target", exact: true })
      .click({ noWaitAfter: true });
    await expect(
      page.getByRole("button", { name: "Cancel selection mode", exact: true }),
    ).toBeVisible();
    await link.click({ noWaitAfter: true });
    const editor = page.getByRole("dialog", { name: /Add note for S1/ });
    await expect(editor).toBeVisible();
    expect(page.url()).toBe(url);
    await editor.getByRole("button", { name: "Done", exact: true }).click({ noWaitAfter: true });
    await expect(editor).toBeHidden();
    expect(page.url()).toBe(url);
  },
);

test("target picking shows consumer labels at the element edge without intercepting selection", async ({
  kernel,
  notebook,
  page,
}, testInfo) => {
  await chooseDomTargets(kernel, notebook);
  const region = page.getByRole("region", { name: "Revenue by month" });
  await region.evaluate((element) => {
    element.setAttribute("data-marimo-lens-label", "Monthly revenue");
    element.setAttribute("data-marimo-lens-detail", "Query · finance.monthly");
  });
  const label = page.locator("[data-marimo-lens-target-label]");
  await region.hover();
  await expect(label).toBeHidden();
  await region.evaluate((element) => {
    element.style.pointerEvents = "none";
  });
  await page.getByRole("button", { name: "Select a target", exact: true }).click();
  await region.hover();
  await expect(label).toContainText("Monthly revenue");
  await expect(label).toContainText("Query · finance.monthly");
  const leaf = region.locator("strong").first();
  await leaf.evaluate((element) => {
    element.style.cursor = "text";
  });
  await leaf.hover();
  await expect(leaf).toHaveCSS("cursor", "crosshair");
  await leaf.evaluate((element) => {
    element.style.cursor = "wait";
  });
  await expect(leaf).toHaveCSS("cursor", "crosshair");
  await page.keyboard.press("Escape");
  await expect(leaf).toHaveCSS("cursor", "wait");
  await expect(region).toHaveCSS("pointer-events", "none");
  await expect(label).toBeHidden();
  await page.getByRole("button", { name: "Select a target", exact: true }).click();
  const nativeControl = page.getByRole("checkbox", { name: "Show revenue" });
  await nativeControl.hover();
  await expect(nativeControl).toHaveCSS("cursor", "crosshair");
  await page.getByRole("button", { name: "Cancel selection mode", exact: true }).hover();
  await expect(nativeControl).not.toHaveCSS("cursor", "crosshair");
  await region.hover();
  await expect.poll(() => contrastRatio(label)).toBeGreaterThanOrEqual(4.5);

  await expectInsideViewport(page, label);
  const targetBounds = await region.boundingBox();
  const labelBounds = await label.boundingBox();
  expect(targetBounds).not.toBeNull();
  expect(labelBounds).not.toBeNull();
  expect(labelBounds!.y + labelBounds!.height).toBeLessThanOrEqual(targetBounds!.y);
  await screenshot(page, testInfo, "target-label");

  // A stationary pointer sees refreshed consumer text, rendered as text rather than HTML.
  await region.evaluate((element) =>
    element.setAttribute("data-marimo-lens-label", "Revenue <img src=x>"),
  );
  await expect(label).toContainText("Revenue <img src=x>");
  await expect(label.locator("img")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(label).toBeHidden();

  const select = page.getByRole("button", { name: "Select a target", exact: true });
  await select.click();
  for (let index = 0; index < 12; index += 1) {
    await page.keyboard.press("ArrowDown");
    if ((await label.textContent())?.includes("finance.monthly")) {
      break;
    }
  }
  await expect(label).toContainText("finance.monthly");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog", { name: /Add note for/ })).toBeVisible();
  await expect(label).toBeHidden();
  await page
    .getByRole("dialog", { name: /Add note for/ })
    .getByRole("button", { name: "Cancel", exact: true })
    .click();

  // At the viewport edge the label sits inside the target. Clicking it still selects the content.
  await region.evaluate((element) => {
    element.ownerDocument.body.append(element);
    element.style.cssText += ";position:fixed;top:0;left:8px;width:calc(100vw - 32px);z-index:10";
  });
  await page.getByRole("button", { name: "Select a target", exact: true }).click();
  await region.hover();
  await expect(label).toBeVisible();
  await expectInsideViewport(page, label);
  await region.evaluate((element) => {
    element.style.display = "none";
  });
  await expect(label).toBeHidden();
  await page.locator("#revenue-chart").evaluate((element) => {
    element.style.display = "grid";
  });
  await region.hover();
  await expect(label).toBeVisible();
  const overlap = await label.boundingBox();
  await page.mouse.click(overlap!.x + overlap!.width / 2, overlap!.y + overlap!.height / 2);
  await expect(page.getByRole("dialog", { name: /Add note for/ })).toBeVisible();
  await expect(label).toBeHidden();
});

test("Lens controls retain their appearance and keyboard behavior under page styles", async ({
  kernel,
  page,
}, testInfo) => {
  const select = page.getByRole("button", { name: "Select a target", exact: true });
  const styleOf = () =>
    select.evaluate((button) => {
      const style = getComputedStyle(button);
      return {
        font: style.font,
        color: style.color,
        background: style.backgroundColor,
        padding: style.padding,
        height: style.height,
      };
    });
  const baseline = await styleOf();
  await page.addStyleTag({
    content: `
    :root { --muted: magenta; --foreground: lime; --background: red; }
    body { font: italic 48px serif; letter-spacing: 12px; text-transform: uppercase; }
    button, textarea { background: magenta !important; color: lime !important; font: italic 40px serif !important; padding: 40px !important; }
    header, footer { background: black !important; padding: 60px !important; }
    dialog { width: 90vw !important; border: 20px solid red !important; }
  `,
  });
  expect(await styleOf()).toEqual(baseline);
  await selectOutput(page, "point", "S1", "Scoped controls");
  const editor = await editNote(page, "S1");
  await expectInsideViewport(page, editor);
  const note = page.getByRole("textbox", { name: "Note for selection S1" });
  await expect(note).toBeFocused();
  await note.fill("Discard this draft");
  await screenshot(page, testInfo, "isolated-lens-controls");
  await page.keyboard.press("Escape");
  await expect(editor).toContainText("This note is not sent.");
  await page.keyboard.press("Escape");
  await expect(editor).toBeHidden();
  expect((await kernel.inspect()).selections[0].note).toBe("Scoped controls");
});

test(
  "Lens stacks between notebook content and application overlays",
  { tag: "@app-view" },
  async ({ page }) => {
    const select = page.getByRole("button", { name: "Select a target", exact: true });
    const bounds = await select.boundingBox();
    expect(bounds).not.toBeNull();
    if (!bounds) {
      return;
    }

    const point = { x: bounds.x + bounds.width / 2, y: bounds.y + bounds.height / 2 };
    const layers = await page.evaluate(({ x, y }) => {
      // Persistent pane controls (z-index 50) live in marimo's app pane, where Lens
      // stacks at 60. Application overlays portal to the body.
      const probe = (name: string, zIndex: number, parent: HTMLElement) => {
        const element = document.createElement("div");
        element.dataset.layerProbe = name;
        Object.assign(element.style, {
          position: "fixed",
          left: `${x - 10}px`,
          top: `${y - 10}px`,
          width: "20px",
          height: "20px",
          pointerEvents: "auto",
          zIndex: String(zIndex),
        });
        parent.append(element);
        return element;
      };

      const pane = document.getElementById("App") ?? document.body;
      const notebook = probe("notebook", 50, pane);
      const overNotebook = document.elementFromPoint(x, y)?.matches("[data-marimo-lens-portal]");
      const application = probe("application", 40, document.body);
      const underApplication = document.elementFromPoint(x, y) === application;
      notebook.remove();
      application.remove();
      // marimo's own in-pane chrome, such as its toolbars, stacks above Lens.
      const chrome = probe("chrome", 1000, pane);
      const underChrome = document.elementFromPoint(x, y) === chrome;
      chrome.remove();
      return { overNotebook, underApplication, underChrome };
    }, point);

    expect(layers).toEqual({ overNotebook: true, underApplication: true, underChrome: true });
  },
);

test(
  "Lens first shows as a tab on marimo's bottom-right buttons and stays open once opened",
  { tag: ["@app-view", "@app-view-narrow"] },
  async ({ page }, testInfo) => {
    // A browser that has not opened Lens before.
    await page.evaluate(() => localStorage.clear());
    await page.reload();
    const dock = page.locator("[data-marimo-lens-dock]");
    const tab = page.getByRole("button", { name: /^Expand Lens/ });
    await expect(tab).toBeVisible({ timeout: 30_000 });
    const column = page.getByTestId("chrome-controls-bottom-right");
    const viewport = page.viewportSize()!;
    const edge = viewport.width <= 640 ? 12 : 16;
    // Lens rests on marimo's button column like one more of its buttons:
    // flush with its right edge, one column gap above it. A view without the
    // column rests it in the bottom-right corner.
    const resting = async () => {
      const buttons = (await column.isVisible()) ? await column.boundingBox() : null;
      return buttons
        ? { right: buttons.x + buttons.width, bottom: buttons.y - (await columnGap(column)) }
        : { right: viewport.width - edge, bottom: viewport.height - edge };
    };
    const expectResting = async () => {
      const lens = (await dock.boundingBox())!;
      const place = await resting();
      expect(lens.x + lens.width).toBeCloseTo(place.right, 0);
      expect(lens.y + lens.height).toBeCloseTo(place.bottom, 0);
    };
    await expect(page.getByRole("button", { name: "Select a target", exact: true })).toHaveCount(0);
    await expectResting();
    await screenshot(page, testInfo, "lens-tab-at-rest");

    await tab.click();
    await expect(page.getByRole("button", { name: "Select a target", exact: true })).toBeFocused();
    await expect(async () => expectResting()).toPass({ timeout: 5000 });
    await page.reload();
    await expect(page.getByRole("button", { name: "Select a target", exact: true })).toBeVisible({
      timeout: 30_000,
    });
    await expect(async () => expectResting()).toPass({ timeout: 5000 });
  },
);

test(
  "dock movement survives reload and keeps click, cancel, and keyboard controls distinct",
  { tag: ["@app-view", "@app-view-narrow"] },
  async ({ page }, testInfo) => {
    const dock = page.locator("[data-marimo-lens-dock]");
    const grip = page.getByRole("toolbar", { name: "Lens", exact: true });
    const initial = (await dock.boundingBox())!;
    const handle = (await grip.boundingBox())!;
    await drag(page, handle, { x: handle.x + handle.width / 2 + 60, y: handle.y - 180 }, 20);
    const moved = (await dock.boundingBox())!;
    expect(moved.y).toBeLessThan(initial.y - 100);
    await expect(page.getByRole("button", { name: "Select a target", exact: true })).toBeVisible();
    await page.reload();
    await expect(grip).toBeVisible();
    await expect.poll(async () => (await dock.boundingBox())!.y).toBeCloseTo(moved.y, 0);
    await expect.poll(async () => (await dock.boundingBox())!.x).toBeCloseTo(moved.x, 0);

    await page.getByRole("button", { name: "Collapse Lens" }).click();
    const pill = page.getByRole("button", { name: "Expand Lens", exact: true });
    const closed = (await pill.boundingBox())!;
    await drag(page, closed, { x: closed.x + closed.width / 2 - 50, y: closed.y - 80 }, 12);
    await expect(pill).toBeVisible();
    await expectInsideViewport(page, pill);
    await screenshot(page, testInfo, "movable-collapsed");
    const beforeCancel = (await dock.boundingBox())!;
    await page.mouse.down();
    await page.mouse.move(closed.x, closed.y, { steps: 8 });
    await page.keyboard.press("Escape");
    await page.mouse.up();
    await expect.poll(async () => (await dock.boundingBox())!.y).toBeCloseTo(beforeCancel.y, 0);
    await pill.click();
    await expect(page.getByRole("button", { name: "Select a target", exact: true })).toBeFocused();
    await grip.focus();
    await page.keyboard.press("Home");
    await expect.poll(async () => (await dock.boundingBox())!.y).toBeCloseTo(initial.y, 0);
    await page.keyboard.press("Shift+ArrowUp");
    await expect.poll(async () => (await dock.boundingBox())!.y).toBeCloseTo(initial.y - 40, 0);
    await expect(grip).toBeFocused();
  },
);

test(
  "fast dock drags released outside the dock keep their final position",
  { tag: ["@app-view", "@app-view-narrow"] },
  async ({ page }) => {
    const dock = page.locator("[data-marimo-lens-dock]");
    for (const collapsed of [false, true]) {
      if (collapsed) {
        await page.getByRole("button", { name: "Collapse Lens" }).click();
      }
      const handle = collapsed
        ? page.getByRole("button", { name: "Expand Lens", exact: true })
        : page.getByRole("toolbar", { name: "Lens", exact: true });
      await handle.focus();
      await page.keyboard.press("Home");
      const start = (await handle.boundingBox())!;
      await page.mouse.move(start.x + start.width / 2, start.y + start.height / 2);
      await page.mouse.down();
      // A host can release capture while the pointer is still held down.
      await handle.evaluate((element: HTMLElement) => {
        element.addEventListener(
          "pointermove",
          (event) => {
            element.releasePointerCapture(event.pointerId);
          },
          { once: true },
        );
      });
      await page.mouse.move(start.x + start.width / 2, start.y - 40);
      await page.mouse.move(0, 0);
      await page.mouse.up();
      await expect.poll(async () => (await dock.boundingBox())!.y).toBeLessThan(20);
      await expect.poll(async () => (await dock.boundingBox())!.x).toBeLessThan(20);
      await expect(handle).toBeVisible();
    }
  },
);

test(
  "losing window focus keeps the last dock position and ends the drag",
  { tag: "@single-project" },
  async ({ page }) => {
    const dock = page.locator("[data-marimo-lens-dock]");
    const grip = page.getByRole("toolbar", { name: "Lens", exact: true });
    const handle = (await grip.boundingBox())!;
    await page.mouse.move(handle.x + handle.width / 2, handle.y + handle.height / 2);
    await page.mouse.down();
    await page.mouse.move(handle.x + handle.width / 2, handle.y - 150);
    await expect.poll(async () => (await dock.boundingBox())!.y).toBeLessThan(handle.y - 100);
    const moved = (await dock.boundingBox())!;
    await page.evaluate(() => window.dispatchEvent(new Event("blur")));
    await page.mouse.move(0, 0);
    await page.mouse.up();
    await expect.poll(async () => (await dock.boundingBox())!.y).toBeCloseTo(moved.y, 0);
    await expect.poll(async () => (await dock.boundingBox())!.x).toBeCloseTo(moved.x, 0);
  },
);

test("dock reaches the bottom of a notebook pane that grows after Lens loads", async ({ page }) => {
  // A marimo panel can hold the notebook pane short while Lens loads.
  await page.addInitScript(() => {
    document.addEventListener("DOMContentLoaded", () => {
      const style = document.createElement("style");
      style.id = "short-pane";
      style.textContent = "#App { flex: none !important; height: 40vh !important; }";
      document.head.append(style);
    });
  });
  await page.reload();
  const dock = page.locator("[data-marimo-lens-dock]");
  const grip = page.getByRole("toolbar", { name: "Lens", exact: true });
  await expect(grip).toBeVisible({ timeout: 30_000 });
  await page.evaluate(() => document.getElementById("short-pane")?.remove());

  const viewport = page.viewportSize()!;
  const pane = (await page.locator("#App").boundingBox())!;
  const paneBottom = Math.min(pane.y + pane.height, viewport.height);
  expect(paneBottom).toBeGreaterThan(viewport.height * 0.8);
  // Lens follows marimo's control column down the grown pane before the drag.
  const column = page.getByTestId("chrome-controls-bottom-right");
  await expect(async () => {
    const lens = (await dock.boundingBox())!;
    const buttons = (await column.boundingBox())!;
    expect(lens.y + lens.height).toBeCloseTo(buttons.y - (await columnGap(column)), 0);
  }).toPass({ timeout: 10_000 });
  const handle = (await grip.boundingBox())!;
  // The middle of the pane leaves marimo's control column at the right edge clear.
  await drag(page, handle, { x: viewport.width / 2, y: viewport.height - 1 }, 15);
  await expect(async () => {
    const bounds = (await dock.boundingBox())!;
    const gap = paneBottom - (bounds.y + bounds.height);
    expect(gap).toBeGreaterThanOrEqual(0);
    expect(gap).toBeLessThan(24);
  }).toPass({ timeout: 10_000 });
  await expectInsideViewport(page, dock);
});

test("moved dock keeps selections reachable at viewport edges and after resizing", async ({
  page,
}, testInfo) => {
  await selectOutput(page, "point", "S1", "Keep the panel reachable");
  await page.getByRole("button", { name: "Requests, 1 open" }).click();
  const grip = page.getByRole("toolbar", { name: "Lens", exact: true });
  const sheet = page.getByRole("region", { name: "Requests", exact: true });
  const viewport = page.viewportSize()!;
  for (const corner of [
    { x: 0, y: 0 },
    { x: viewport.width, y: viewport.height },
  ]) {
    await drag(page, (await grip.boundingBox())!, corner, 15);
    await expectInsideViewport(page, sheet);
    await expectInsideViewport(page, page.locator("[data-marimo-lens-dock]"));
    await screenshot(page, testInfo, corner.y === 0 ? "dock-top-left" : "dock-bottom-right");
  }
  await page.setViewportSize({ width: 320, height: 480 });
  await expectInsideViewport(page, sheet);
  await expectInsideViewport(page, page.locator("[data-marimo-lens-dock]"));
  // A press outside Lens closes the sheet.
  await page.mouse.click(160, 4);
  await expect(sheet).toBeHidden();
});

test(
  "expanding the pill at every corner keeps controls and long notes inside the viewport",
  { tag: "@single-project" },
  async ({ page }) => {
    const note = "Inspect this long annotation: " + "unbroken-label-".repeat(18);
    await selectOutput(page, "point", "S1", note);
    await page.setViewportSize({ width: 280, height: 480 });
    const dock = page.locator("[data-marimo-lens-dock]");
    for (const corner of [
      { x: 0, y: 0 },
      { x: 280, y: 0 },
      { x: 0, y: 480 },
      { x: 280, y: 480 },
    ]) {
      await page.getByRole("button", { name: "Collapse Lens" }).click();
      const pill = page.getByRole("button", { name: /^Expand Lens/ });
      await drag(page, (await pill.boundingBox())!, corner, 12);
      await expectInsideViewport(page, pill);
      await pill.click();
      await expectInsideViewport(page, dock);
      for (const name of ["Select a target", "Collapse Lens"]) {
        await expectInsideViewport(page, page.getByRole("button", { name, exact: true }));
      }
      await page.getByRole("button", { name: "Requests, 1 open" }).click();
      await expectInsideViewport(page, page.getByRole("region", { name: "Requests", exact: true }));
      await page.getByRole("button", { name: "Show more", exact: true }).click();
      const label = page.locator("[data-marimo-lens-row-note]");
      await expect(label).toHaveText(note);
      expect(await label.evaluate((element) => element.scrollHeight <= element.clientHeight)).toBe(
        true,
      );
      const remove = page.getByRole("button", { name: "Remove S1", exact: true });
      await remove.scrollIntoViewIfNeeded();
      await expectInsideViewport(page, remove);
      await page.getByRole("button", { name: "Requests, 1 open" }).click();
    }
  },
);

test(
  "short viewports keep every item in a full selection panel reachable",
  { tag: "@single-project" },
  async ({ kernel, page }, testInfo) => {
    await selectOutput(page, "point", "S1", "Review this selection");
    expect((await seedSelections(kernel)).selections).toHaveLength(63);
    // Keep the app-view layout at widths where the editor controls occupy the dock's space.
    await page.addStyleTag({ content: '[data-testid^="chrome-controls-"] { display: none; }' });
    for (const viewport of [
      { width: 240, height: 240 },
      { width: 320, height: 200 },
    ]) {
      await page.setViewportSize(viewport);
      await page.getByRole("toolbar", { name: "Lens", exact: true }).press("Home");
      await page.getByRole("button", { name: "Requests, 63 open" }).click();
      const sheet = page.getByRole("region", { name: "Requests", exact: true });
      await expectInsideViewport(page, sheet);
      const last = page.getByRole("button", { name: "Remove S63", exact: true });
      await last.scrollIntoViewIfNeeded();
      await expectInsideViewport(page, last);
      expect(await sheet.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      );
      await screenshot(page, testInfo, `short-panel-${viewport.width}`);
      await page.keyboard.press("Escape");
    }
    await page.setViewportSize({ width: 640, height: 600 });
    await kernel.resolve();
    await page.setViewportSize({ width: 240, height: 320 });
    await page.getByRole("button", { name: "Requests, 63 replied" }).click();
    const oldest = rowAction(page, "S1", "Mark read");
    await oldest.scrollIntoViewIfNeeded();
    await expectInsideViewport(page, oldest);
    const sheet = page.getByRole("region", { name: "Requests", exact: true });
    expect(await sheet.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
      true,
    );
    await screenshot(page, testInfo, "short-resolved");
    await oldest.click();
    await expect(
      page.getByRole("button", { name: "Requests, 62 replied, 1 earlier" }),
    ).toBeVisible();
  },
);

test(
  "a mark on a fixed-size chart stays on its spot when the output resizes",
  { tag: "@single-project" },
  async ({ page }) => {
    await page.setViewportSize({ width: 1400, height: 900 });
    const chart = page.getByRole("figure", { name: "Fixed-size chart" }).locator("svg");
    await selectOutput(page, "point", "S1", "This bar", chart);
    const marker = page.locator('[data-kind="point"][data-marimo-lens-selection-id]');
    const offset = async () => {
      const chartBounds = (await chart.boundingBox())!;
      const markerBounds = (await marker.boundingBox())!;
      return {
        x: markerBounds.x + markerBounds.width / 2 - chartBounds.x,
        y: markerBounds.y + markerBounds.height / 2 - chartBounds.y,
      };
    };
    const placed = await offset();

    await page.setViewportSize({ width: 900, height: 900 });

    await expect.poll(async () => Math.abs((await offset()).x - placed.x)).toBeLessThan(1.5);
    expect(Math.abs((await offset()).y - placed.y)).toBeLessThan(1.5);
  },
);

test("an agent's mark on text stays on the element that shows it when the output reorders", async ({
  kernel,
  page,
}) => {
  const chart = page.getByRole("region", { name: "Revenue by month" });
  await selectOutput(page, "point", "S1", "Why did March grow?");
  await kernel.inspect(
    `_current.mark(_current.requests[0].cells[0], "March grew most.", text="March")`,
  );

  const march = chart.getByText("March", { exact: true });
  const marker = page.locator("[data-marimo-lens-selection-id]").filter({ hasText: "S2" });
  const onMarch = async () => {
    const [text, mark] = await Promise.all([march.boundingBox(), marker.boundingBox()]);
    return Math.abs(text!.y - mark!.y) < 4 && Math.abs(text!.x - mark!.x) < 4;
  };
  await expect.poll(onMarch).toBe(true);

  await chart.evaluate((section) => {
    const row = [...section.querySelectorAll(":scope > div")].at(-1)!;
    section.querySelector("strong")!.after(row);
  });

  await expect.poll(onMarch).toBe(true);
});

test("a region drawn around a row describes that row", async ({ kernel, page }) => {
  const chart = page.getByRole("region", { name: "Revenue by month" });
  await chart.scrollIntoViewIfNeeded();
  const row = chart.locator(":scope > div").nth(1);
  await page.getByRole("button", { name: "Select a target", exact: true }).click();
  const bounds = (await row.boundingBox())!;
  await page.mouse.move(bounds.x + 2, bounds.y + 2);
  await page.mouse.down();
  await page.mouse.move(bounds.x + bounds.width - 2, bounds.y + bounds.height - 2, { steps: 8 });
  await page.mouse.up();
  const editor = page.getByRole("dialog", { name: /Add note for S1/ });
  await editor.getByRole("button", { name: "Done", exact: true }).click({ noWaitAfter: true });
  await expect(editor).toBeHidden();

  const [selection] = (await kernel.inspect()).selections;

  expect(selection.domHint).toMatchObject({ tag: "div", text: "February 58" });
});

function chooseDomTargets(kernel: Kernel, notebook: string) {
  return applySettings(kernel, notebook, `dom_selector = '[aria-label="Revenue by month"]'`);
}

/** The space marimo keeps between the buttons in its bottom-right column. */
function columnGap(column: Locator): Promise<number> {
  return column.evaluate((element) => Number.parseFloat(getComputedStyle(element).rowGap));
}
