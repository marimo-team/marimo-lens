import type { Page } from "@playwright/test";

import { expect } from "@playwright/test";

import { openKernel } from "../host/kernel";
import { openLens, openNotebook, selectOutput, test } from "./support";

test("separate notebook sessions keep annotations and images isolated", async ({
  page,
  browser,
  kernel,
}, testInfo) => {
  await selectOutput(page, "point", "S1", "First notebook session");
  const first = await kernel.inspect();
  const otherContext = await browser.newContext({ baseURL: new URL(page.url()).origin });
  try {
    const other = await otherContext.newPage();
    const errors: Array<string> = [];
    other.on("pageerror", (error) => errors.push(error.message));
    const file = testInfo.outputPath("other.py");
    await openNotebook(other, file);
    await expect(other.getByRole("button", { name: "Select a target", exact: true })).toBeVisible({
      timeout: 30_000,
    });
    const otherKernel = await openKernel(new URL(other.url()).origin, file);
    try {
      expect((await otherKernel.inspect()).selections).toEqual([]);
      await selectOutput(other, "region", "S1", "Second notebook session");
      const second = await otherKernel.inspect();
      expect(second.selections[0].id).not.toBe(first.selections[0].id);
      expect(Object.keys(second.images)).not.toContain(first.selections[0].id);
      await otherKernel.resolve();
      expect(await kernel.inspect()).toMatchObject({
        revision: first.revision,
        selections: first.selections,
      });
      expect(errors).toEqual([]);
    } finally {
      await otherKernel.close();
    }
  } finally {
    await otherContext.close();
  }
  expect((await kernel.inspect()).images).toEqual(first.images);
});

test(
  "people opening the same published notebook keep their requests and images isolated",
  { tag: "@app-view" },
  async ({ page, browser }) => {
    const otherContext = await browser.newContext();
    try {
      const other = await otherContext.newPage();
      await other.goto(page.url());
      expect(other.url()).toBe(page.url());
      await openLens(other);

      const firstNote = "Check February in this session";
      const secondNote = "Compare the months in this session";
      await selectOutput(page, "point", "S1", firstNote);
      await selectOutput(other, "region", "S1", secondNote);

      const first = await requestImage(page, firstNote);
      const second = await requestImage(other, secondNote);
      expect(first).not.toEqual(second);
    } finally {
      await otherContext.close();
    }
  },
);

async function requestImage(page: Page, note: string): Promise<Array<number>> {
  await page.getByRole("button", { name: "Requests, 1 open", exact: true }).click();
  const sheet = page.getByRole("region", { name: "Requests", exact: true });
  const row = sheet.locator("[data-marimo-lens-request-row]");
  await expect(row).toHaveCount(1);
  await expect(row.getByText(note, { exact: true })).toBeVisible();

  const viewImage = row.getByRole("button", { name: "View image of S1", exact: true });
  await viewImage.hover();
  await viewImage.click();
  const panel = page.getByRole("dialog", { name: "Selection image for S1" });
  await expect(panel).toContainText(note);
  const image = panel.getByRole("img");
  await expect(image).toBeVisible();
  return image.evaluate(async (element: HTMLImageElement) => {
    await element.decode();
    const response = await fetch(element.src);
    const digest = await crypto.subtle.digest("SHA-256", await response.arrayBuffer());
    return Array.from(new Uint8Array(digest));
  });
}
