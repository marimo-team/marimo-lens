import type { Locator, Page } from "@playwright/test";

import { expect, test } from "@playwright/test";

import { drag, editNote, openLens, screenshot, selectOutput } from "./support";

test(
  "keeps the dock inside a clipped notebook webview while scrolling and resizing",
  { tag: "@app-view" },
  async ({ page, baseURL }, testInfo) => {
    await page.route("**/embedded-host", (route) =>
      route.fulfill({
        contentType: "text/html",
        body: `<style>
        body { margin: 0; }
        #pane { position: relative; width: 800px; height: 500px; overflow: hidden; }
        iframe { position: absolute; top: -6000px; width: 100%; height: 12489px; border: 0; }
      </style><div id="pane"><iframe src="${baseURL}"></iframe></div>`,
      }),
    );
    await page.goto("/embedded-host");
    const notebook = page.frameLocator("iframe");
    const dock = notebook.locator("[data-marimo-lens-dock]");
    await expect(dock).toBeVisible({ timeout: 30_000 });

    const expectDockInPane = async (height: number, gap = 16) => {
      await expect(async () => {
        const bounds = await dock.boundingBox();
        expect(bounds).not.toBeNull();
        expect(bounds!.y).toBeGreaterThan(0);
        expect(bounds!.y + bounds!.height).toBeCloseTo(height - gap, 0);
      }).toPass({ timeout: 10_000 });
    };

    await expectDockInPane(500);
    await notebook.getByRole("button", { name: "Expand Lens", exact: true }).click();
    await expectDockInPane(500);

    // VS Code moves the oversized webview and publishes scroll updates to it.
    await page.evaluate(() => {
      const frame = document.querySelector("iframe")!;
      frame.style.top = "-6400px";
      frame.contentWindow!.postMessage({ type: "view-scroll", widgets: [], markupCells: [] }, "*");
    });
    await expectDockInPane(500);

    await page.evaluate(() => {
      document.getElementById("pane")!.style.height = "350px";
      document.getElementById("pane")!.style.width = "390px";
      document.querySelector("iframe")!.contentWindow!.postMessage({ type: "view-scroll" }, "*");
    });
    await expectDockInPane(350, 12);
    await notebook.getByRole("button", { name: "Collapse Lens" }).click();
    const collapsed = notebook.getByRole("button", { name: "Expand Lens", exact: true });
    const grip = collapsed;
    const initial = (await grip.boundingBox())!;
    await drag(page, initial, { x: 0, y: initial.y }, 10);
    await expect.poll(async () => (await grip.boundingBox())!.x).toBeGreaterThanOrEqual(0);
    const edge = (await grip.boundingBox())!;
    await drag(page, edge, { x: edge.x + 100, y: edge.y - 40 }, 10);
    await expect.poll(async () => (await grip.boundingBox())!.x).toBeGreaterThan(edge.x + 70);
    await expect(collapsed).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath("embedded-dock.png") });
  },
);

test(
  "keeps the dock in the visible part of an embedded notebook as the page scrolls",
  { tag: "@app-view" },
  async ({ page, baseURL }) => {
    await page.route("**/scrolling-host", (route) =>
      route.fulfill({
        contentType: "text/html",
        body: `<style>
        body { margin: 0; }
        iframe { display: block; width: 100%; height: 600px; margin: 500px 0 1200px; border: 0; }
      </style><iframe src="${baseURL}"></iframe>`,
      }),
    );
    await page.goto("/scrolling-host");
    const notebook = page.frameLocator("iframe");
    const dock = notebook.locator("[data-marimo-lens-dock]");
    const viewport = page.viewportSize()!;
    // The page shows the top slice of the notebook, and the dock settles in it.
    await expect
      .poll(async () => {
        const bounds = await dock.boundingBox();
        return bounds ? bounds.y + bounds.height : Number.POSITIVE_INFINITY;
      })
      .toBeLessThan(viewport.height);

    await page.evaluate(() => window.scrollTo(0, 400));
    const frame = (await page.locator("iframe").boundingBox())!;
    const frameBottom = frame.y + frame.height;
    expect(frameBottom).toBeLessThan(viewport.height);
    await expect(async () => {
      const bounds = (await dock.boundingBox())!;
      const gap = frameBottom - (bounds.y + bounds.height);
      expect(gap).toBeGreaterThanOrEqual(0);
      expect(gap).toBeLessThan(24);
    }).toPass({ timeout: 10_000 });

    const settled = (await dock.boundingBox())!;
    await notebook.getByRole("button", { name: "Expand Lens", exact: true }).focus();
    await page.keyboard.press("ArrowUp");
    await expect.poll(async () => (await dock.boundingBox())!.y).toBeCloseTo(settled.y - 10, 0);
  },
);

test(
  "selects and captures declared Studio results and places their receipt",
  { tag: "@studio-page" },
  async ({ page }, testInfo) => {
    await page.goto("/studio.html");
    const portal = page.locator("body > [data-marimo-lens-portal]");
    await openLens(page);
    await expect(portal.getByRole("toolbar", { name: "Lens", exact: true })).toBeVisible();

    const result = page.locator("#monthly-result");
    const scoped = page.locator("#comparison");
    await selectOutput(page, "point", "S1", "Check the monthly result", result);
    await selectOutput(page, "region", "S2", "Compare the bars", result);
    await selectOutput(page, "point", "S3", "Check the linked result", scoped);
    await selectOutput(page, "region", "S4", "Compare the slope", scoped);
    await selectOutput(page, "point", "S5", "Check the linked drawing", page.locator("#trend"));
    const drawingNote = await editNote(page, "S5");
    await expect(drawingNote).toHaveAccessibleName("Edit note for S5, Revenue trend");
    await page.keyboard.press("Escape");
    await selectOutput(page, "point", "S6", "Say net of refunds", page.locator("#total"));
    const totalNote = await editNote(page, "S6");
    await expect(totalNote).toHaveAccessibleName("Edit note for S6, summary.revenue");
    await page.keyboard.press("Escape");
    await expect(page.locator("[data-marimo-lens-selection-id]")).toHaveCount(6);

    await page.getByRole("button", { name: "Requests, 6 open" }).click();
    for (const label of ["S1", "S2", "S3", "S4", "S5", "S6"]) {
      await expect(page.getByRole("button", { name: `View image of ${label}` })).toBeAttached();
    }
    const viewImage = page.getByRole("button", { name: "View image of S1" });
    await viewImage.hover();
    await viewImage.click();
    const image = page.getByRole("dialog", { name: "Selection image for S1" }).getByRole("img");
    await expect(image).toBeVisible();
    const evidence = await image.evaluate(async (element: HTMLImageElement) => {
      await element.decode();
      const response = await fetch(element.src);
      const signature = Array.from(new Uint8Array(await response.arrayBuffer()).slice(0, 8));
      const canvas = document.createElement("canvas");
      canvas.width = element.naturalWidth;
      canvas.height = element.naturalHeight;
      const paint = canvas.getContext("2d")!;
      paint.drawImage(element, 0, 0);
      const pixels = paint.getImageData(0, 0, canvas.width, canvas.height).data;
      let barPixels = 0;
      for (let index = 0; index < pixels.length; index += 4) {
        if (pixels[index] === 8 && pixels[index + 1] === 128 && pixels[index + 2] === 234) {
          barPixels += 1;
        }
      }
      return { signature, barPixels };
    });
    expect(evidence.signature).toEqual([137, 80, 78, 71, 13, 10, 26, 10]);
    expect(evidence.barPixels).toBeGreaterThan(5000);

    await page.getByRole("button", { name: "Next: Resolve result" }).click();
    const receipt = page
      .locator("#monthly-result + *")
      .getByRole("article", { name: "Reply to S1" });
    await receipt.getByRole("button", { name: /^S1,/ }).click();
    await expect(receipt).toContainText("Checked the result");
    await expect(receipt).toContainText("Check the monthly result");
    await screenshot(page, testInfo, "studio-result-receipt");
  },
);

test(
  "keeps a selection on a cell's output when the host shows the cell in another element",
  { tag: "@studio-page" },
  async ({ page }) => {
    await page.goto("/studio.html");
    await openLens(page);
    const result = page.locator("#monthly-result");
    await selectOutput(page, "point", "S1", "Check the monthly result", result);
    const marker = page.getByRole("button", { name: /^(Current|Activate) selection S1\. / });
    const before = (await marker.boundingBox())!;

    // The new element shares nothing with the old one but the cell it shows.
    await result.evaluate((element) => {
      const shown = document.createElement("section");
      shown.setAttribute("data-marimo-lens-output-cell-id", "PKri");
      shown.innerHTML = element.innerHTML;
      shown.style.marginTop = "80px";
      element.replaceWith(shown);
    });

    await expect(result).toHaveCount(0);
    await expect.poll(async () => (await marker.boundingBox())!.y - before.y).toBeGreaterThan(60);
  },
);

test(
  "keeps the selected chart visible while reading related requests on a phone",
  { tag: "@studio-page" },
  async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/?scenario=related");
    await openLens(page);
    await page.getByRole("button", { name: /^Requests,/ }).click();
    const chart = page.getByRole("img", { name: "Net sales by region" });
    const sheet = page.getByRole("region", { name: "Requests", exact: true });
    const expectChartClear = async () => {
      await expect(chart).toBeInViewport({ ratio: 1 });
      await expect
        .poll(async () => {
          const bounds = (await chart.boundingBox())!;
          return bounds.y + bounds.height <= (await sheet.boundingBox())!.y;
        })
        .toBe(true);
    };
    await expectChartClear();
    await page.getByText("Related requests", { exact: true }).click();
    const related = page.locator("[data-marimo-lens-related-request]");
    await expect(related).toHaveCount(2);
    await expect(related.filter({ hasText: "Show every month on the chart" })).toContainText("Ana");
    await expectChartClear();
    await screenshot(page, testInfo, "mobile-related");
  },
);

test(
  "shows the connected agent and its full name inside the notebook pane",
  { tag: "@studio-page" },
  async ({ page }) => {
    await page.goto("/?scenario=one-agent");
    await openLens(page);
    await page.getByRole("button", { name: /^Requests,/ }).hover();
    const tooltip = page.getByRole("tooltip");
    await expect(tooltip).toHaveText("Requests · Claude Code connected");
    await expect(tooltip.locator('[data-marimo-lens-agent-icon="claudecode"]')).toBeVisible();
    const pane = (await page.getByRole("main").boundingBox())!;
    const bounds = (await tooltip.boundingBox())!;
    expect(bounds.x).toBeGreaterThanOrEqual(pane.x);
    expect(bounds.x + bounds.width).toBeLessThanOrEqual(pane.x + pane.width);
  },
);

// report.html renders reports/sales.py inside #sales-report beside a preview of
// reports/churn.py. The Lens picks figures and paragraphs, and the report's view
// picks figures and region rows inside #sales-report alone.
const pressMiddle = async (page: Page, target: Locator) => {
  const bounds = (await target.boundingBox())!;
  await page.mouse.click(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);
};

test(
  "selects only the report's own targets inside the view's content root",
  { tag: "@studio-page" },
  async ({ page }) => {
    await page.goto("/report.html");
    await openLens(page);
    await page.getByRole("button", { name: "Select a target", exact: true }).click();
    for (const announced of [
      "Target 1 of 5, Monthly revenue.",
      "Target 2 of 5, Gross margin.",
      "Target 3 of 5, North region.",
      "Target 4 of 5, South region.",
      "Target 5 of 5, Region share.",
    ]) {
      await page.keyboard.press("ArrowDown");
      await expect(page.getByText(/^Target \d+ of \d+/)).toHaveText(announced);
    }

    // A figure in the page header, a paragraph the view does not pick, a churn
    // chart inside the report, a figure mixing sales and churn inputs, and the
    // churn preview are all refused.
    for (const refused of [
      "#headline",
      "#method",
      "#churn-rate",
      "#revenue-against-churn",
      "#cohort-chart",
    ]) {
      await pressMiddle(page, page.locator(refused));
    }
    // A host control outside the content keeps working while Lens selects.
    const rendered = await page.locator("#sales-report").elementHandle();
    await page.getByRole("button", { name: "Refresh report" }).click();
    expect(await rendered.evaluate((element) => element.isConnected)).toBe(false);
    await expect(page.getByRole("button", { name: "Cancel selection mode" })).toBeVisible();
    await expect(page.locator("[data-marimo-lens-selection-id]")).toHaveCount(0);

    await pressMiddle(page, page.locator("#margin"));
    await expect(
      page.getByRole("dialog", { name: /^Add note for S1, Gross margin/ }),
    ).toBeVisible();
  },
);

test(
  "keeps report selections on targets the host renders again",
  { tag: "@studio-page" },
  async ({ page }) => {
    await page.goto("/report.html");
    await openLens(page);
    await selectOutput(page, "region", "S1", "Explain the March dip", page.locator("#margin"));
    await selectOutput(page, "point", "S2", "Check the North total", page.locator("#region-north"));

    const selected = [
      { label: "S1", element: page.locator("#margin") },
      { label: "S2", element: page.locator("#region-north") },
    ].map(({ label, element }) => ({
      element,
      marker: page.getByRole("button", {
        name: new RegExp(`^(Current|Activate) selection ${label}\\. `),
      }),
    }));
    const before = await Promise.all(
      selected.map(async ({ element, marker }) => ({
        element: (await element.boundingBox())!,
        marker: (await marker.boundingBox())!,
      })),
    );

    // The refreshed report adds a status line, so every target moves down.
    const rendered = await page.locator("#sales-report").elementHandle();
    await page.getByRole("button", { name: "Refresh report" }).click();
    expect(await rendered.evaluate((element) => element.isConnected)).toBe(false);

    for (const [index, { element, marker }] of selected.entries()) {
      const moved = (await element.boundingBox())!.y - before[index].element.y;
      expect(moved).toBeGreaterThan(10);
      await expect(marker).toBeVisible();
      await expect
        .poll(async () => (await marker.boundingBox())!.y - before[index].marker.y)
        .toBeCloseTo(moved, 0);
    }
    await expect(page.getByRole("button", { name: "Requests, 2 replied, 2 open" })).toBeVisible();
  },
);

test(
  "places a report target's receipt in the view it was made in",
  { tag: "@studio-page" },
  async ({ page }, testInfo) => {
    await page.goto("/report.html");
    const report = page.locator("#sales-report");
    // S7 was resolved in an earlier load of this view and S9 in the churn review.
    await expect(report.getByRole("article", { name: "Reply to S7" })).toBeVisible();
    await expect(page.getByRole("article", { name: "Reply to S9" })).toHaveCount(0);

    await openLens(page);
    await selectOutput(page, "point", "S1", "Check the North total", page.locator("#region-north"));
    await page.getByRole("button", { name: "Next: Resolve result" }).click();
    const resolved = report.getByRole("article", { name: "Reply to S1" });
    await expect(resolved).toBeVisible();

    // Both receipts follow their rows into the report the host renders again.
    const rendered = await report.elementHandle();
    await page.getByRole("button", { name: "Refresh report" }).click();
    expect(await rendered.evaluate((element) => element.isConnected)).toBe(false);
    await expect(report.getByRole("article", { name: /^Reply to / })).toHaveCount(2);
    await resolved.getByRole("button", { name: /^S1,/ }).click();
    await expect(resolved).toContainText("Checked the result");

    await page.getByRole("button", { name: /^Requests,/ }).click();
    await expect(page.getByRole("region", { name: "Requests", exact: true })).toContainText(
      "Compare the North row with churn",
    );
    await screenshot(page, testInfo, "report-receipts");
  },
);

test(
  "keeps a row's receipt in the requests sheet when the view's content is the table",
  { tag: "@studio-page" },
  async ({ page }) => {
    // The same report with its view bounded to the region table, as a host
    // that lets the analyst select rows alone would declare it.
    await page.route("**/report.html", async (route) => {
      const response = await route.fetch();
      const body = (await response.text()).replace(
        'data-marimo-lens-content="#sales-report"',
        'data-marimo-lens-content="#regions"',
      );
      await route.fulfill({ response, body });
    });
    await page.goto("/report.html");
    await openLens(page);
    await page.getByRole("button", { name: "Select a target", exact: true }).click();
    for (const announced of ["Target 1 of 2, North region.", "Target 2 of 2, South region."]) {
      await page.keyboard.press("ArrowDown");
      await expect(page.getByText(/^Target \d+ of \d+/)).toHaveText(announced);
    }
    await page.getByRole("button", { name: "Cancel selection mode" }).click();

    // S7 answers a request on the South row. A receipt cannot sit inside the
    // table, and after the table it would leave the view's content.
    await page.getByRole("button", { name: /^Requests,/ }).click();
    const row = page
      .getByRole("region", { name: "Requests", exact: true })
      .getByRole("listitem")
      .filter({ hasText: "Split refunds out of the South total" });
    await row.getByRole("button", { name: /^S7, Split refunds/ }).click();
    await expect(row).toContainText("Moved refunds");
    await expect(page.getByRole("article", { name: /^Reply to / })).toHaveCount(0);
  },
);

test(
  "places a receipt beside a figure drawn from a notebook cell's values",
  { tag: "@studio-page" },
  async ({ page }) => {
    await page.goto("/report.html");
    await openLens(page);
    await selectOutput(
      page,
      "point",
      "S1",
      "Weight the shares by revenue",
      page.locator("#region-share"),
    );

    // Region share draws the totals cell Rg1n computes, so the earlier request
    // on that cell is related. The page shows no output of Rg1n.
    await page.getByRole("button", { name: /^Requests,/ }).click();
    const related = page
      .getByRole("region", { name: "Requests", exact: true })
      .getByRole("group")
      .filter({ hasText: "Related requests" });
    await related.getByText("Related requests").click();
    await expect(related).toContainText("Round the region totals to millions");
    await page.getByRole("button", { name: /^Requests,/ }).click();

    await page.getByRole("button", { name: "Next: Resolve result" }).click();
    const receipt = page.locator("#region-share + *").getByRole("article", { name: "Reply to S1" });
    await expect(receipt).toBeVisible();
    await receipt.getByRole("button", { name: /^S1,/ }).click();
    await expect(receipt).toContainText("Checked the result");
  },
);

test(
  "follows the color scheme of a page that names no theme",
  { tag: "@studio-page" },
  async ({ page }) => {
    await page.goto("/studio.html");
    const lens = page.locator("[data-marimo-lens-root]");
    const text = () => lens.evaluate((root) => getComputedStyle(root).color);
    const name = (theme: string) =>
      page.evaluate((className) => {
        document.body.className = className;
      }, theme);
    await name("light");
    const light = await text();
    await name("dark");
    await expect.poll(text).not.toBe(light);
    const dark = await text();

    // A page like Studio's starters supports both schemes and names neither.
    await page.emulateMedia({ colorScheme: "dark" });
    await name("");
    await expect.poll(text).toBe(light);
    await page.evaluate(() => {
      document.documentElement.style.colorScheme = "light dark";
    });
    await expect.poll(text).toBe(dark);
    await page.emulateMedia({ colorScheme: "light" });
    await expect.poll(text).toBe(light);
    await page.emulateMedia({ colorScheme: "dark" });
    await expect.poll(text).toBe(dark);
    await name("light");
    await expect.poll(text).toBe(light);
  },
);
