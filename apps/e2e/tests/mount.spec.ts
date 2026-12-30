import type { Page, TestInfo } from "@playwright/test";

import { expect, test } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { boolean, nullable, number, object, parse, string } from "valibot";

import type { Kernel } from "../host/kernel";

import { openKernel } from "../host/kernel";
import { openLens, selectOutput } from "./support";

// marimo shows the automatic Lens next to the output of the cell that imports
// marimo. The last cell stands in for one the analyst writes later.
const NOTEBOOK = `import marimo

app = marimo.App()


@app.cell
def _():
    import marimo as mo

    return (mo,)


@app.cell
def _(mo):
    mo.Html(
        '<section aria-label="Revenue by month" style="padding:24px;border:1px solid currentColor">'
        "<strong>Revenue by month</strong><div>January 42</div><div>February 58</div>"
        "</section>"
    )
    return


@app.cell
def _():
    later = None
    return


if __name__ == "__main__":
    app.run()
`;

const AUTOLOAD_OFF = "[tool.marimo-lens]\nautoload = false\n";

const SELECTOR = '[aria-label="Revenue by month"]';

const HIDDEN = `[tool.marimo-lens]\ndom_selector = '${SELECTOR}'\n\n[tool.marimo-lens.editor]\nvisible = false\n`;

// The mounted Lens's Python object identity, whether connect() reaches it,
// and the DOM selector it holds, or null while no Lens is mounted.
const SHARED = `
import json as _json
import marimo_lens as _lens_api
_mounted = _lens_api.mounted()
print(_json.dumps(None if _mounted is None else {
    "id": id(_mounted),
    "connected": _lens_api.connect() is _mounted,
    "domSelector": _mounted.dom_selector,
}))
`;

const SharedSchema = nullable(
  object({ id: number(), connected: boolean(), domSelector: nullable(string()) }),
);

async function shared(kernel: Kernel) {
  return parse(SharedSchema, JSON.parse(await kernel.execute(SHARED)));
}

const MOUNTED = `
import marimo_lens as _lens_api
_mounted = _lens_api.mounted()
print("none" if _mounted is None else f"{_mounted._model_id} {_mounted.comm._closed}")
`;

let kernel: Kernel | undefined;
let pageErrors: Array<string>;

test.beforeEach(({ page }) => {
  pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
});

test.afterEach(async () => {
  await kernel?.close();
  kernel = undefined;
  expect(pageErrors, "browser errors").toEqual([]);
});

async function openSource(page: Page, testInfo: TestInfo, source: string, pyproject?: string) {
  const file = testInfo.outputPath("notebook.py");
  await mkdir(dirname(file), { recursive: true });
  if (pyproject !== undefined) {
    await writeFile(join(dirname(file), "pyproject.toml"), pyproject);
  }
  await writeFile(file, source);
  await page.goto(`/?file=${encodeURIComponent(file)}`);
  await expect(page.getByRole("region", { name: "Revenue by month" })).toBeVisible({
    timeout: 30_000,
  });
  kernel = await openKernel(new URL(page.url()).origin, file);
  return kernel;
}

function dock(page: Page) {
  return page.getByRole("complementary", { name: "marimo-lens", exact: true });
}

async function cellId(page: Page, text: string) {
  const id = await page
    .locator(".cm-editor")
    .filter({ hasText: text })
    .evaluate((editor) => editor.closest("[data-cell-id]")?.getAttribute("data-cell-id"));
  expect(id).toBeTruthy();
  return id!;
}

test("a mount() cell shows the automatic Lens and applies changed settings in place", async ({
  page,
}, testInfo) => {
  const notebook = await openSource(page, testInfo, NOTEBOOK);
  await expect(dock(page)).toHaveCount(1);
  await openLens(page);
  await selectOutput(page, "point", "S1", "Check January");
  const before = await notebook.execute(MOUNTED);
  expect(before).toMatch(/^[0-9a-f]+ False\n$/);

  await writeFile(
    testInfo.outputPath("pyproject.toml"),
    `[tool.marimo-lens]\ndom_selector = '${SELECTOR}'\n`,
  );
  const later = await cellId(page, "later = None");
  await notebook.edit([{ id: later, code: "import marimo_lens\n\nmarimo_lens.mount()" }]);
  await notebook.run([later]);

  await expect
    .poll(() =>
      notebook.execute("import marimo_lens as _lens_api\nprint(_lens_api.mounted().dom_selector)"),
    )
    .toBe(`${SELECTOR}\n`);
  expect(await notebook.execute(MOUNTED)).toBe(before);
  await expect(dock(page)).toHaveCount(1);
  expect((await notebook.inspect()).selections.map(({ label }) => label)).toEqual(["S1"]);
  await selectOutput(page, "region", "S2", "Compare the bars");
  expect((await notebook.inspect()).selections).toMatchObject([
    { label: "S1" },
    { label: "S2", target: { kind: "dom" } },
  ]);
});

test("rerunning the import cell keeps the Lens and its selections", async ({ page }, testInfo) => {
  const notebook = await openSource(page, testInfo, NOTEBOOK);
  await openLens(page);
  await selectOutput(page, "point", "S1", "Keep this");
  const before = await notebook.execute(MOUNTED);

  await notebook.run([await cellId(page, "import marimo as mo")]);

  await expect(dock(page)).toHaveCount(1);
  expect(await notebook.execute(MOUNTED)).toBe(before);
  expect((await notebook.inspect()).selections.map(({ label }) => label)).toEqual(["S1"]);
  await selectOutput(page, "region", "S2", "Still listening");
  expect((await notebook.inspect()).selections.map(({ label }) => label)).toEqual(["S1", "S2"]);
});

for (const [source, notebookSource, pyproject] of [
  [
    "script metadata",
    `# /// script\n# [tool.marimo-lens]\n# autoload = false\n# ///\n\n${NOTEBOOK}`,
    undefined,
  ],
  ["pyproject.toml", NOTEBOOK, AUTOLOAD_OFF],
] as const) {
  test(`autoload = false in ${source} mounts nothing`, async ({ page }, testInfo) => {
    const notebook = await openSource(page, testInfo, notebookSource, pyproject);

    expect(await notebook.execute(MOUNTED)).toBe("none\n");
    await expect(dock(page)).toHaveCount(0);
  });
}

test("a setup cell import leaves the Lens to a cell whose output shows", async ({
  page,
}, testInfo) => {
  const source = NOTEBOOK.replace(
    "@app.cell\ndef _():\n    import marimo as mo\n\n    return (mo,)\n",
    "with app.setup:\n    import marimo as mo\n",
  ).replace("def _(mo):", "def _():");
  const notebook = await openSource(page, testInfo, source);

  const mounted = await notebook.execute(MOUNTED);
  expect(mounted).toContain("False");
  await expect(dock(page)).toHaveCount(0);

  const later = await laterCell(page, notebook);
  await later("import marimo_lens\n\nmarimo_lens.mount()");

  await expect(dock(page)).toHaveCount(1);
  expect(await notebook.execute(MOUNTED)).toBe(mounted);
  await openLens(page);
  await selectOutput(page, "point", "S1", "Check January");
  expect((await notebook.inspect()).selections.map(({ label }) => label)).toEqual(["S1"]);
});

const VIEW = "import marimo_lens\n\nmarimo_lens.mounted()";

/** Run `code` in the notebook's last cell, the cell an analyst writes later. */
async function laterCell(page: Page, notebook: Kernel) {
  const id = await cellId(page, "later = None");
  return async (code: string) => {
    await notebook.edit([{ id, code }]);
    await notebook.run([id]);
  };
}

/**
 * Display the mounted Lens from a later cell, then remove that output. Once the
 * later view has rendered, every earlier output has too, so the dock that
 * remains is one an earlier cell displays.
 */
async function showAndRemoveView(page: Page, notebook: Kernel) {
  const later = await laterCell(page, notebook);
  await later(VIEW);
  await expect(dock(page)).toHaveCount(1);
  await later("later = None");
}

test.describe("editor.visible = false", () => {
  test("mounts a shared Lens that no import cell displays", async ({ page }, testInfo) => {
    const notebook = await openSource(page, testInfo, NOTEBOOK, HIDDEN);
    await expect.poll(() => shared(notebook)).not.toBeNull();
    const lens = await shared(notebook);
    expect(lens).toMatchObject({ connected: true, domSelector: SELECTOR });

    await notebook.run([await cellId(page, "import marimo as mo")]);
    await showAndRemoveView(page, notebook);

    await expect(dock(page)).toHaveCount(0);
    expect(await shared(notebook)).toEqual(lens);
  });

  test("a mounted() cell displays a usable Lens, and removing and redisplaying it keeps the Lens", async ({
    page,
  }, testInfo) => {
    const notebook = await openSource(page, testInfo, NOTEBOOK, HIDDEN);
    await expect.poll(() => shared(notebook)).not.toBeNull();
    const lens = await shared(notebook);
    const later = await laterCell(page, notebook);

    await later(VIEW);
    await expect(dock(page)).toHaveCount(1);
    await openLens(page);
    await selectOutput(page, "point", "S1", "Check January");
    expect((await notebook.inspect()).selections).toMatchObject([
      { label: "S1", note: "Check January", target: { kind: "dom" } },
    ]);

    await later("later = None");
    await expect(dock(page)).toHaveCount(0);
    expect(await shared(notebook)).toEqual(lens);
    expect((await notebook.inspect()).selections.map(({ label }) => label)).toEqual(["S1"]);

    await later(VIEW);
    await expect(dock(page)).toHaveCount(1);
    await expect(page.getByRole("button", { name: "Requests, 1 open", exact: true })).toBeVisible();
    await selectOutput(page, "region", "S2", "Compare the bars");
    expect((await notebook.inspect()).selections.map(({ label }) => label)).toEqual(["S1", "S2"]);
    expect(await shared(notebook)).toEqual(lens);
    await expect(dock(page)).toHaveCount(1);
  });
});

for (const visible of [true, false]) {
  test(`autoload = false leaves editor.visible = ${visible} in charge of a Lens mount() creates`, async ({
    page,
  }, testInfo) => {
    const notebook = await openSource(
      page,
      testInfo,
      NOTEBOOK,
      `${AUTOLOAD_OFF}\n[tool.marimo-lens.editor]\nvisible = ${visible}\n`,
    );
    expect(await shared(notebook)).toBeNull();

    await notebook.execute("import marimo_lens as _lens_api\n_lens = _lens_api.mount()");
    const lens = await shared(notebook);
    expect(lens).not.toBeNull();
    await notebook.run([await cellId(page, "import marimo as mo")]);
    await expect(dock(page)).toHaveCount(visible ? 1 : 0);
    await showAndRemoveView(page, notebook);

    await expect(dock(page)).toHaveCount(visible ? 1 : 0);
    expect(await shared(notebook)).toEqual(lens);
  });
}
