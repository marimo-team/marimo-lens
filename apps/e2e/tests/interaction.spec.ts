import type { Locator, Page, TestInfo } from "@playwright/test";

import { expect, test } from "@playwright/test";
import { access, mkdir, writeFile } from "node:fs/promises";
import { dirname } from "node:path";

import type { Kernel } from "../host/kernel";

import { openKernel } from "../host/kernel";
import { openLens } from "./support";

let kernel: Kernel | undefined;

test.afterEach(async () => {
  await kernel?.close();
  kernel = undefined;
});

const CHART = `mo.Html(
        '<section aria-label="Revenue by month" style="padding:24px;border:1px solid currentColor">'
        "<strong>Revenue by month</strong><div>January 42</div><div>February 58</div>"
        "</section>"
    )`;

/** A cell that reads `mo` and `reads`, and returns `defines`. */
function cell(body: string, { reads = "", defines = "" } = {}) {
  const inputs = ["mo", reads].filter(Boolean).join(", ");
  return `@app.cell\ndef _(${inputs}):\n    ${body}\n    return ${defines ? `(${defines},)` : ""}\n`;
}

/** Open a notebook with `cells` after the one that imports marimo. */
async function openCells(
  page: Page,
  testInfo: TestInfo,
  cells: ReadonlyArray<string>,
  width: "compact" | "full" = "compact",
) {
  const file = testInfo.outputPath("notebook.py");
  await mkdir(dirname(file), { recursive: true });
  await writeFile(
    file,
    [
      `import marimo\n\napp = marimo.App(width="${width}")\n`,
      "@app.cell\ndef _():\n    import marimo as mo\n    import marimo_lens\n\n    return (mo,)\n",
      ...cells,
      'if __name__ == "__main__":\n    app.run()\n',
    ].join("\n\n"),
  );
  await page.goto(`/?file=${encodeURIComponent(file)}`);
  await expect(page.getByRole("button", { name: /^Expand Lens/ })).toBeVisible({ timeout: 30_000 });
  return file;
}

async function openChart(page: Page, testInfo: TestInfo, width?: "compact" | "full") {
  const file = await openCells(page, testInfo, [cell(CHART)], width);
  await openLens(page);
  kernel = await openKernel(new URL(page.url()).origin, file);
  return kernel;
}

const chart = (page: Page) => page.getByRole("region", { name: "Revenue by month" });
const select = (page: Page) => page.getByRole("button", { name: "Select a target", exact: true });
const editor = (page: Page) => page.getByRole("dialog", { name: /note for S\d/ });

/** Run a cell's worth of code that ends once the returned function is called. */
async function holdKernel(kernel: Kernel, testInfo: TestInfo) {
  const started = testInfo.outputPath("started");
  const release = testInfo.outputPath("release");
  const running = kernel.execute(`
import pathlib as _pathlib, time as _time
_pathlib.Path(${JSON.stringify(started)}).touch()
_until = _time.monotonic() + 40
while not _pathlib.Path(${JSON.stringify(release)}).exists() and _time.monotonic() < _until:
    _time.sleep(0.05)
`);
  await expect(() => access(started)).toPass();
  return async () => {
    await writeFile(release, "");
    await running;
  };
}

test("a note written while a cell runs waits for the kernel and goes with its selection", async ({
  page,
}, testInfo) => {
  const lens = await openChart(page, testInfo);
  await page.clock.install();
  const release = await holdKernel(lens, testInfo);

  await select(page).click();
  await chart(page).click();
  const note = editor(page).getByRole("textbox");
  await note.fill("Why is February so far ahead?");
  await page.clock.fastForward(60_000);
  await expect(note).toHaveValue("Why is February so far ahead?");

  await editor(page).getByRole("button", { name: "Done", exact: true }).click();
  await page.clock.fastForward(60_000);
  await expect(editor(page)).toContainText("Waiting for the kernel");
  await expect(note).toHaveValue("Why is February so far ahead?");

  await release();
  await expect(editor(page)).toBeHidden();
  const { selections } = await lens.inspect();
  expect(selections.map(({ label, note }) => [label, note])).toEqual([
    ["S1", "Why is February so far ahead?"],
  ]);
});

test("Escape, Cancel, and closing the dock leave no request without a note", async ({
  page,
}, testInfo) => {
  const lens = await openChart(page, testInfo);
  const leave = [
    () => page.keyboard.press("Escape"),
    () =>
      editor(page)
        .getByRole("button", { name: /^(Cancel|Discard)$/ })
        .click(),
    () => page.getByRole("button", { name: "Collapse Lens", exact: true }).click(),
  ];
  for (const text of ["", "Check the refunds"]) {
    for (const [index, act] of leave.entries()) {
      if (index === 0 && text !== "") {
        await openLens(page);
      }
      await select(page).click();
      await chart(page).click();
      await editor(page).getByRole("textbox").fill(text);
      await act();
      if (text !== "") {
        await expect(editor(page)).toContainText("This note is not sent.");
        await expect(editor(page).getByRole("textbox")).toHaveValue(text);
        await act();
      }
      await expect(editor(page)).toBeHidden();
    }
  }
  expect((await lens.inspect()).selections).toEqual([]);
});

test("Option or Alt+L starts Lens and never takes a letter the person types", async ({
  page,
}, testInfo) => {
  const session = await page.context().newCDPSession(page);
  const press = (key: string, text?: string) =>
    session.send("Input.dispatchKeyEvent", {
      type: "keyDown",
      modifiers: 1,
      code: "KeyL",
      windowsVirtualKeyCode: 76,
      key,
      text,
    });
  const armed = page.getByRole("button", { name: "Cancel selection mode", exact: true });

  // A Polish keyboard on macOS types this letter with Option+L. CodeMirror reads
  // the platform as it loads, and binds Alt+L itself on every other one.
  await session.send("Emulation.setUserAgentOverride", { userAgent: "e2e", platform: "MacIntel" });
  await openChart(page, testInfo);
  const code = page.locator(".cm-content").filter({ hasText: "Revenue by month" });
  const before = await code.textContent();
  await code.click();
  await page.keyboard.press("ControlOrMeta+End");
  await press("ł", "ł");
  await expect(code).toHaveText(`${before}ł`, { useInnerText: false });
  await expect(armed).toHaveCount(0);
  await page.keyboard.press("Backspace");

  // Alt+L types nothing on Linux, so it starts Lens from the same editor.
  await session.send("Emulation.setUserAgentOverride", {
    userAgent: "e2e",
    platform: "Linux x86_64",
  });
  await press("l");
  await expect(armed).toBeVisible();
  await expect(code).toHaveText(before!, { useInnerText: false });
  await page.keyboard.press("Escape");

  // Outside a field, Option+L starts Lens whatever it would type.
  await session.send("Emulation.setUserAgentOverride", { userAgent: "e2e", platform: "MacIntel" });
  await code.blur();
  await press("ł", "ł");
  await expect(armed).toBeVisible();
  await session.detach();
});

test("marimo's command palette keeps its keys while Select is on", async ({ page }, testInfo) => {
  const lens = await openChart(page, testInfo);
  await select(page).click();
  const palette = page.getByRole("dialog").filter({ has: page.getByRole("combobox") });
  await page.getByTestId("command-palette-button").click();
  await palette.getByRole("combobox").fill("Toggle");
  const selected = palette.locator('[role="option"][aria-selected="true"]');
  const first = await selected.textContent();
  await page.keyboard.press("ArrowDown");
  await expect(selected).not.toHaveText(first!);
  await page.keyboard.press("ArrowUp");
  await expect(selected).toHaveText(first!);
  await page.keyboard.press("Escape");
  await expect(palette).toBeHidden();
  await expect(
    page.getByRole("button", { name: "Cancel selection mode", exact: true }),
  ).toBeVisible();
  await expect(editor(page)).toHaveCount(0);
  expect((await lens.inspect()).selections).toEqual([]);

  // Back on Lens's own button, the arrows and Enter place a selection.
  await page.getByRole("button", { name: "Cancel selection mode", exact: true }).focus();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(editor(page)).toBeVisible();
});

test("the dock says where a sent request is, and what a failed action did not do", async ({
  page,
}, testInfo) => {
  await openChart(page, testInfo);
  const notice = page.locator("[data-marimo-lens-notice]");
  const spoken = page.locator("output[data-marimo-lens-status]");
  await select(page).click();
  await chart(page).click();
  await editor(page).getByRole("textbox").fill("Check February");
  await editor(page).getByRole("button", { name: "Done", exact: true }).click();
  await expect(notice).toContainText("S1 waits for an agent.");
  await expect(spoken).toHaveText("S1 waits for an agent.");
  await expect(notice.getByRole("button", { name: "Copy agent prompt" })).toBeVisible();

  // marimo's server is gone, so nothing the person does arrives.
  await page.route("**/api/kernel/set_model_value", (route) => route.abort());
  await page.getByRole("button", { name: /^Requests,/ }).click();
  await page.getByRole("button", { name: "Remove S1", exact: true }).click();
  const failed = "S1 could not be removed. Lens could not reach the kernel. Try again.";
  await expect(notice).toHaveText(failed);
  await expect(spoken).toHaveText(failed);
  await expect(page.getByRole("button", { name: "Remove S1", exact: true })).toBeVisible();

  await page.unroute("**/api/kernel/set_model_value");
  await page.getByRole("button", { name: "Remove S1", exact: true }).click();
  await expect(notice).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Remove S1", exact: true })).toHaveCount(0);
});

for (const size of [
  { width: 1280, height: 720 },
  { width: 390, height: 844 },
]) {
  test(`the note editor leaves its marker in sight at ${size.width}x${size.height}`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize(size);
    await openCells(page, testInfo, [
      cell(
        `mo.Html('<section aria-label="Board" style="height:420px;border:1px solid"></section>')`,
      ),
    ]);
    await openLens(page);
    const board = page.getByRole("region", { name: "Board" });
    await board.scrollIntoViewIfNeeded();
    const box = (await board.boundingBox())!;
    // From and to, as parts of the board. A gesture that goes nowhere is a point.
    const gestures = [
      [0.1, 0.05, 0.1, 0.05],
      [0.5, 0.5, 0.5, 0.5],
      [0.9, 0.95, 0.9, 0.95],
      [0.2, 0.1, 0.6, 0.3],
      [0.2, 0.7, 0.6, 0.95],
      [0.05, 0.05, 0.95, 0.95],
    ];
    const hidden: Array<string> = [];
    for (const [fromX, fromY, toX, toY] of gestures) {
      await select(page).click();
      await page.mouse.move(box.x + box.width * fromX, box.y + box.height * fromY);
      await page.mouse.down();
      await page.mouse.move(box.x + box.width * toX, box.y + box.height * toY, { steps: 3 });
      await page.mouse.up();
      await expect(editor(page)).toBeVisible();
      await settled(page);
      const label = (await page
        .locator("[data-marimo-lens-selection-id] > span")
        .last()
        .boundingBox())!;
      const note = (await editor(page).boundingBox())!;
      const apart =
        label.y + label.height <= note.y ||
        note.y + note.height <= label.y ||
        label.x + label.width <= note.x ||
        note.x + note.width <= label.x;
      if (!apart) {
        hidden.push(`${fromX},${fromY} to ${toX},${toY}`);
      }
      await page.keyboard.press("Escape");
      await expect(editor(page)).toBeHidden();
    }
    expect(hidden).toEqual([]);
  });
}

test("a selection records the text a person sees, without a chart's closed menu", async ({
  page,
}, testInfo) => {
  const file = await openCells(page, testInfo, [
    cell(`mo.Html(
        '<section aria-label="Revenue by month" style="padding:24px"><p>Revenue</p>'
        '<details><summary>Export</summary><div><a>Save as SVG</a><a>Save as PNG</a></div></details>'
        '<span style="visibility:hidden">Loading</span></section>'
    )`),
  ]);
  await openLens(page);
  kernel = await openKernel(new URL(page.url()).origin, file);
  await select(page).click();
  await chart(page).click({ position: { x: 4, y: 4 } });
  await editor(page).getByRole("button", { name: "Done", exact: true }).click();
  await expect(editor(page)).toBeHidden();
  const [selection] = (await kernel.inspect()).selections;
  expect(selection.domHint?.text).toBe("Revenue Export");
  expect(selection.anchor.frame?.text).toBe("Revenue Export");
});

test("the open dock leaves a receipt's state in sight", async ({ page }, testInfo) => {
  // A cell as wide as the page reaches under the dock.
  const lens = await openChart(page, testInfo, "full");
  await select(page).click();
  await chart(page).click();
  await editor(page).getByRole("textbox").fill("Use the finance palette");
  await editor(page).getByRole("button", { name: "Done", exact: true }).click();
  await expect(editor(page)).toBeHidden();
  await lens.resolve();
  const state = page.locator("[data-marimo-lens-receipt-state]");
  await expect(state).toBeVisible();
  const dock = page.getByRole("toolbar", { name: "Lens", exact: true });
  const [status, card, bar] = await Promise.all([
    state.boundingBox(),
    page.locator("[data-marimo-lens-receipt]").boundingBox(),
    dock.boundingBox(),
  ]);
  expect(card!.x + card!.width).toBeGreaterThan(bar!.x);
  expect(status!.x + status!.width).toBeLessThan(bar!.x);
});

test.describe("on a touch screen", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  test("with Select on, a swipe scrolls, a tap selects, and a hold draws a region", async ({
    page,
  }, testInfo) => {
    const file = await openCells(page, testInfo, [
      cell(`mo.Html(
        '<section aria-label="Tall report" style="height:2600px;border:1px solid"><h2>Report</h2>'
        '<a href="#left"><div style="height:1600px">Open the report</div></a></section>'
    )`),
    ]);
    kernel = await openKernel(new URL(page.url()).origin, file);
    await openLens(page);
    const report = page.getByRole("region", { name: "Tall report" });
    const top = async () => (await report.boundingBox())!.y;
    const session = await page.context().newCDPSession(page);
    const at = await report.boundingBox();
    const x = at!.x + 60;
    const touch = (type: "touchStart" | "touchMove" | "touchEnd", ...points: Array<Point>) =>
      session.send("Input.dispatchTouchEvent", { type, touchPoints: points });
    const swipe = async () => {
      const before = await top();
      // The dock's notice covers the report above this point.
      await touch("touchStart", { x, y: 720 });
      for (const y of [680, 640, 600, 560, 520]) {
        await touch("touchMove", { x, y });
      }
      // A finger that rests before it lifts scrolls no further.
      await page.waitForTimeout(200);
      await touch("touchMove", { x, y: 520 });
      await touch("touchEnd");
      return before - (await top());
    };

    expect(await swipe()).toBeGreaterThan(100);
    await select(page).tap();
    expect(await swipe()).toBeGreaterThan(100);
    await expect(editor(page)).toHaveCount(0);
    await expect(
      page.getByRole("button", { name: "Cancel selection mode", exact: true }),
    ).toBeVisible();

    // The tap selects the link, and the link hears neither press nor click.
    const heard = await report.getByRole("link").evaluateHandle((link) => {
      const events: Array<string> = [];
      for (const type of ["mousedown", "click"]) {
        link.addEventListener(type, () => events.push(type));
      }
      return events;
    });
    await page.touchscreen.tap(x, 420);
    await expect(editor(page)).toBeVisible();
    await settled(page);
    expect(await heard.jsonValue()).toEqual([]);
    await editor(page).getByRole("button", { name: "Done", exact: true }).tap();
    await expect(editor(page)).toBeHidden();

    await select(page).tap();
    const still = await top();
    await touch("touchStart", { x: x + 80, y: 370 });
    await expect(page.locator('[data-kind="point"][aria-hidden]')).toBeVisible();
    await touch("touchMove", { x: x + 110, y: 400 });
    await touch("touchMove", { x: x + 150, y: 440 });
    await expect(page.locator('[data-kind="rect"][aria-hidden]')).toBeVisible();
    await touch("touchEnd");
    await expect(editor(page)).toBeVisible();
    expect(await top()).toBeCloseTo(still, 0);
    await editor(page).getByRole("button", { name: "Done", exact: true }).tap();
    await expect(editor(page)).toBeHidden();
    const { selections } = await kernel.inspect();
    expect(selections.map(({ anchor }) => anchor.kind)).toEqual(["point", "rect"]);
    await session.detach();
  });
});

type Point = { x: number; y: number };

test("moving over an output with Select on lists no targets", async ({ page }, testInfo) => {
  await openCells(page, testInfo, [
    cell(`mo.Html("<section aria-label='Words'>" + "<span>word </span>" * 600 + "</section>")`),
  ]);
  await openLens(page);
  const words = page.getByRole("region", { name: "Words" });
  await select(page).click();
  const box = (await words.boundingBox())!;
  await page.mouse.move(box.x + 10, box.y + 10);
  await expect(words.locator("span").first()).toHaveCSS("cursor", "crosshair");
  await settled(page);
  const watched = await page.evaluateHandle(() => {
    const counts = { listings: 0, writes: 0 };
    const query = Document.prototype.querySelectorAll;
    Document.prototype.querySelectorAll = function (this: Document, selector: string) {
      // The query for authored regions runs once in each listing of the targets.
      counts.listings += Number(selector.includes(":has("));
      return query.call(this, selector);
    };
    new MutationObserver((records) => (counts.writes += records.length)).observe(
      document.querySelector('[aria-label="Words"]')!,
      { attributes: true, subtree: true },
    );
    return counts;
  });
  for (let move = 0; move < 40; move += 1) {
    await page.mouse.move(box.x + 10 + move * 8, box.y + 10 + (move % 3) * 16);
    await settled(page);
  }
  expect(await watched.jsonValue()).toEqual({ listings: 0, writes: 0 });
});

const SIZES = [
  { width: 1280, height: 720 },
  { width: 1440, height: 900 },
  { width: 1920, height: 1080 },
];

test("the Lens button takes clicks beside marimo's outline, however long it grows", async ({
  page,
}, testInfo) => {
  test.slow();
  await openCells(page, testInfo, [
    cell('count = mo.ui.number(value=10, label="Headings")\n    count', { defines: "count" }),
    cell(String.raw`mo.md("\n\n".join(f"## Section {n}" for n in range(count.value)))`, {
      reads: "count",
    }),
  ]);
  const count = page.getByRole("textbox", { name: /Headings/ });
  const outline = page.locator("[data-outline-list] + div button");
  const expand = page.getByRole("button", { name: /^Expand Lens/ });
  const collapse = page.getByRole("button", { name: "Collapse Lens", exact: true });
  const clicks: Record<string, boolean> = {};
  for (const headings of [10, 16, 22, 30, 45, 60]) {
    await count.fill(String(headings));
    await count.press("Enter");
    await expect(outline).toHaveCount(headings);
    for (const size of SIZES) {
      await page.setViewportSize(size);
      const name = `${headings} at ${size.width}x${size.height}`;
      clicks[name] = (await press(page, expand, collapse)) && (await press(page, collapse, expand));
    }
  }
  expect(Object.entries(clicks).filter(([, clicked]) => !clicked)).toEqual([]);

  // The dock left the resting place for the long outline, and returns to it.
  await count.fill("10");
  await count.press("Enter");
  await expect(outline).toHaveCount(10);
  await page.getByTestId("chrome-controls-bottom-right").hover();
  const [tab, column] = await Promise.all([
    expand.boundingBox(),
    page.getByTestId("chrome-controls-bottom-right").boundingBox(),
  ]);
  expect(tab!.x + tab!.width).toBeCloseTo(column!.x + column!.width, 0);
});

/** Click the middle of `button` where the browser draws it, and say whether `shown` follows. */
async function press(page: Page, button: Locator, shown: Locator) {
  await settled(page);
  const box = await button.boundingBox();
  if (!box) {
    return false;
  }
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  return shown.waitFor({ timeout: 1000 }).then(
    () => true,
    () => false,
  );
}

/** Let the frames that lay out the dock after a change pass. */
function settled(page: Page) {
  return page.evaluate(
    () =>
      new Promise<void>((resolve) => {
        requestAnimationFrame(() =>
          requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
        );
      }),
  );
}
