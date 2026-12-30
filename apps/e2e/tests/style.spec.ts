import type { Page } from "@playwright/test";

import { expect } from "@playwright/test";

import {
  applySettings,
  editNote,
  expectInsideViewport,
  rowAction,
  screenshot,
  selectOutput,
  test,
} from "./support";

test("reduced motion preserves control geometry while pressed", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.getByRole("button", { name: "Select a target", exact: true }).click();
  await page.getByRole("region", { name: "Revenue by month" }).click();
  await page.getByRole("dialog", { name: /Add note for S1/ }).evaluate(async (dialog) => {
    await Promise.all(
      dialog.getAnimations({ subtree: true }).map((animation) => animation.finished),
    );
  });
  const control = page.getByRole("button", { name: "Done", exact: true });
  const resting = await control.boundingBox();
  if (!resting) {
    throw new Error("Selection control is unavailable");
  }
  await page.mouse.move(resting.x + resting.width / 2, resting.y + resting.height / 2);
  await page.mouse.down();
  try {
    await expect(control).toHaveJSProperty("disabled", false);
    expect(await control.evaluate((element) => element.matches(":active"))).toBe(true);
    await control.evaluate(async (element) => {
      await Promise.all(element.getAnimations().map((animation) => animation.finished));
    });
    const pressed = await control.boundingBox();
    expect(pressed).toEqual(resting);
  } finally {
    await page.mouse.up();
  }
});

test("render-error notices follow live theme changes", async ({
  page,
  browserErrors,
  kernel,
  notebook,
}) => {
  await applySettings(kernel, notebook, 'dom_selector = "["');
  const error = page.getByRole("alert").filter({ hasText: "Lens dom_selector is invalid" });
  await expect(error).toBeVisible();
  await expect.poll(() => browserErrors.length).toBeGreaterThan(0);
  expect(browserErrors.every((message) => message.includes("Lens dom_selector is invalid"))).toBe(
    true,
  );
  browserErrors.length = 0;
  for (const colorScheme of ["dark", "light"] as const) {
    await page.emulateMedia({ colorScheme });
    await expect(page.locator("body")).toHaveAttribute("data-theme", colorScheme);
    await expect(error).toHaveCSS("color-scheme", colorScheme);
  }
});

test.describe("touch controls", () => {
  test.use({ hasTouch: true });

  test("collapsed, remove, and reopen controls retain usable touch targets", async ({
    kernel,
    page,
  }) => {
    expect(await page.evaluate(() => matchMedia("(pointer: coarse)").matches)).toBe(true);
    await page.getByRole("button", { name: "Collapse Lens" }).click();
    const collapsed = page.getByRole("button", { name: "Expand Lens", exact: true });
    expect((await collapsed.boundingBox())?.height).toBeGreaterThanOrEqual(44);
    await collapsed.click();
    await selectOutput(page, "point", "S1", "Check this month");
    await selectOutput(page, "point", "S2", "Check the next month");
    await page.getByRole("button", { name: "Requests, 2 open" }).click();
    await settledSheet(page);
    const remove = page.getByRole("button", { name: "Remove S2", exact: true });
    await expect(remove).toBeVisible();
    expect((await remove.boundingBox())?.height).toBeGreaterThanOrEqual(44);
    await page.getByRole("button", { name: "Requests, 2 open" }).click();
    await kernel.resolve();
    await page.getByRole("button", { name: "Requests, 2 replied" }).click();
    await settledSheet(page);
    const done = rowAction(page, "S1", "Mark read");
    expect((await done.boundingBox())?.height).toBeGreaterThanOrEqual(44);
    await done.click();
    await page.getByRole("tab", { name: "Earlier" }).click();
    const reopen = rowAction(page, "S1", "Reopen");
    await expect(reopen).toBeVisible();
    expect((await reopen.boundingBox())?.height).toBeGreaterThanOrEqual(44);
  });
});

test("current and inactive selection rows retain visible keyboard focus", async ({ page }) => {
  await selectOutput(page, "point", "S1", "First month");
  await selectOutput(page, "point", "S2", "Second month");
  await page.getByRole("button", { name: "Requests, 2 open" }).click();
  // Now lists the newest selection first, so S1 sits below the current S2.
  const current = page.getByRole("button", { name: /^Current selection S2,/ });
  await expect(current).toBeFocused();
  await page.keyboard.press("ArrowDown");
  const inactive = page.getByRole("button", { name: /^Show selection S1,/ });
  await expect(inactive).toBeFocused();
  await expect(inactive).not.toHaveCSS("outline-style", "none");
  await page.keyboard.press("ArrowUp");
  await expect(current).toBeFocused();
  await expect(current).not.toHaveCSS("outline-style", "none");
});

test("dark collapsed controls retain their palette without native host tokens", async ({
  page,
}, testInfo) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await expect(page.locator("body")).toHaveAttribute("data-theme", "dark");
  await page.locator("[data-marimo-lens-portal]").evaluate((host) => {
    for (const name of [
      "--background",
      "--slate-1",
      "--slate-3",
      "--slate-6",
      "--slate-7",
      "--slate-11",
      "--slate-12",
      "--grass-2",
      "--grass-7",
      "--grass-11",
    ]) {
      host.style.setProperty(name, "initial");
    }
  });
  await page.getByRole("button", { name: "Collapse Lens" }).click();
  const tab = page.getByRole("button", { name: "Expand Lens", exact: true });
  for (const hovered of [false, true]) {
    if (hovered) {
      await tab.hover();
    }
    const channels = await tab.evaluate(async (element) => {
      await Promise.all(
        element.getAnimations({ subtree: true }).map((animation) => animation.finished),
      );
      const canvas = document.createElement("canvas");
      const context = canvas.getContext("2d")!;
      context.fillStyle = getComputedStyle(element, "::before").backgroundColor;
      context.fillRect(0, 0, 1, 1);
      return [...context.getImageData(0, 0, 1, 1).data];
    });
    expect(channels[3]).toBe(255);
    expect(Math.max(...channels.slice(0, 3))).toBeLessThan(128);
  }
  await screenshot(page, testInfo, "dark-host-collapsed");
});

test("selection borders and the collapsed dock follow forced colors", async ({ page }) => {
  await selectOutput(page, "point", "S1", "First month");
  await selectOutput(page, "region", "S2", "Quarter");
  await page.emulateMedia({ forcedColors: "active" });
  const highlight = await page.evaluate(() => {
    const probe = document.createElement("span");
    probe.style.color = "Highlight";
    document.body.append(probe);
    const color = getComputedStyle(probe).color;
    probe.remove();
    return color;
  });
  for (const kind of ["point", "rect"]) {
    await expect(
      page.locator(`button[data-marimo-lens-selection-id][data-kind="${kind}"]`),
    ).toHaveCSS("border-top-color", highlight);
  }
  await page.getByRole("button", { name: "Collapse Lens" }).click();
  const tab = page.getByRole("button", { name: /^Expand Lens/ });
  await expect
    .poll(() => tab.evaluate((element) => getComputedStyle(element, "::before").borderTopColor))
    .toBe(highlight);
});

test("long attention notices scroll inside and outside the requests sheet", async ({
  kernel,
  page,
}, testInfo) => {
  await selectOutput(page, "point", "S1", "Inspect progress");
  await kernel.inspect(`_current.brief("S1")`);
  await page.getByRole("checkbox", { name: "Show revenue" }).uncheck();
  const notice = page.locator("[data-marimo-lens-target-attention-notice]");
  // The working state moves here from beside its output once the output is gone.
  await expect(notice).toContainText("Working");
  await page.setViewportSize({ width: 390, height: 400 });
  await kernel.inspect(
    `_current.reveal(_current.requests[0], duration_ms=300_000, message="\\n".join(f"Step {i}" for i in range(1, 31)))`,
  );
  await expect(notice).toContainText("Step 30");
  for (const open of [false, true]) {
    if (open) {
      await page.getByRole("button", { name: "Requests, 1 open" }).click();
    }
    const scroll = page.locator(
      open ? "[data-marimo-lens-sheet-notice]" : "[data-marimo-lens-dock-panel]",
    );
    await expect(scroll.locator(notice)).toBeVisible();
    await expectInsideViewport(page, scroll);
    expect(await scroll.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(
      true,
    );
    await scroll.hover();
    await page.mouse.wheel(0, 600);
    await expect.poll(() => scroll.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
    await screenshot(page, testInfo, open ? "long-sheet-notice" : "long-dock-notice");
  }
});

test("busy point and region markers dim consistently during note saves", async ({ page }) => {
  await selectOutput(page, "point", "S1", "Check this month");
  await selectOutput(page, "region", "S2", "Check the quarter");
  const opacities: Array<number> = [];
  for (const label of ["S1", "S2"]) {
    const editor = await editNote(page, label);
    await editor.getByRole("textbox").fill(`Updated ${label}`);
    // Hold the command before it reaches Python so the actual pending UI stays visible.
    let release!: () => void;
    const pending = new Promise<void>((resolve) => {
      release = resolve;
    });
    const endpoint = "**/api/kernel/set_model_value";
    await page.route(endpoint, async (route) => {
      await pending;
      await route.continue();
    });
    try {
      await editor.getByRole("button", { name: "Done", exact: true }).click({ noWaitAfter: true });
      const marker = page.getByRole("button", {
        name: `Current selection ${label}. Drag to adjust.`,
        exact: true,
        includeHidden: true,
      });
      await expect(marker).toBeDisabled();
      const opacity = await marker.evaluate((element) => {
        let effective = 1;
        for (let ancestor: Element | null = element; ancestor; ancestor = ancestor.parentElement) {
          effective *= Number(getComputedStyle(ancestor).opacity);
        }
        return effective;
      });
      expect(opacity).toBeGreaterThan(0);
      expect(opacity).toBeLessThan(1);
      opacities.push(opacity);
    } finally {
      release();
      await page.unrouteAll({ behavior: "wait" });
    }
    await expect(editor).toBeHidden();
  }
  expect(opacities[1]).toBeCloseTo(opacities[0]);
});

/** Wait until the requests sheet has finished rising in, so it is measured at rest. */
async function settledSheet(page: Page) {
  await page.getByRole("region", { name: "Requests", exact: true }).evaluate(async (sheet) => {
    await Promise.all(
      sheet.getAnimations({ subtree: true }).map((animation) => animation.finished),
    );
  });
}
