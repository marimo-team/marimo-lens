import type { Locator, Page, TestInfo } from "@playwright/test";

import { expect, test as base } from "@playwright/test";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import type { Kernel } from "../host/kernel";

import { openKernel } from "../host/kernel";

export async function openNotebook(page: Page, file: string, settings = "") {
  const source = await readFile(new URL("../fixtures/notebook.py", import.meta.url), "utf8");
  await mkdir(dirname(file), { recursive: true });
  await writeSettings(file, settings);
  await writeFile(file, source);
  await page.goto(`/?theme=system&file=${encodeURIComponent(file)}`);
  await expect(page.getByRole("region", { name: "Revenue by month" })).toBeVisible({
    timeout: 30_000,
  });
  await openLens(page);
}

/** Write `[tool.marimo-lens]` keys to the `pyproject.toml` beside a notebook. */
function writeSettings(file: string, settings: string) {
  return writeFile(join(dirname(file), "pyproject.toml"), `[tool.marimo-lens]\n${settings}\n`);
}

/** Change the settings of an open notebook, and mount its Lens again so they apply. */
export async function applySettings(kernel: Kernel, file: string, settings: string) {
  await writeSettings(file, settings);
  await kernel.execute("import marimo_lens as _lens_api\n_lens = _lens_api.mount()");
}

/**
 * Open Lens from its tab, as an analyst does on a first visit. The browser
 * keeps Lens open for later page loads.
 */
export async function openLens(page: Page) {
  await page.getByRole("button", { name: /^Expand Lens/ }).click();
  await expect(dockSelect(page)).toBeVisible();
}

function dockSelect(page: Page) {
  return page.getByRole("button", { name: "Select a target", exact: true });
}

export const test = base.extend<{
  settings: string;
  browserErrors: Array<string>;
  notebook: string;
  kernel: Kernel;
}>({
  // The `[tool.marimo-lens]` keys an editor test's notebook starts with.
  settings: ["", { option: true }],
  notebook: [
    async ({ page, colorScheme, browserErrors, settings }, use, testInfo) => {
      let notebook: string;
      if (testInfo.project.name.startsWith("app-view")) {
        notebook = fileURLToPath(new URL("../fixtures/notebook.py", import.meta.url));
        await page.goto("/?theme=system");
        await expect(page.getByRole("region", { name: "Revenue by month" })).toBeVisible({
          timeout: 30_000,
        });
        await openLens(page);
      } else {
        // The editor shares a kernel per file.
        notebook = testInfo.outputPath("notebook.py");
        await openNotebook(page, notebook, settings);
        if (testInfo.project.name !== "editor") {
          await page.getByTestId("hide-code-button").click();
        }
      }
      await expect(page.locator("body")).toHaveAttribute("data-theme", colorScheme ?? "light");
      await expect(page.getByRole("region", { name: "Revenue by month" })).toBeVisible({
        timeout: 30_000,
      });
      await expect(dockSelect(page)).toBeVisible();
      expect(browserErrors).toEqual([]);
      await use(notebook);
    },
    { auto: true },
  ],
  kernel: async ({ notebook, page }, provide) => {
    const kernel = await openKernel(new URL(page.url()).origin, notebook);
    try {
      await provide(kernel);
    } finally {
      await kernel.close();
    }
  },
  browserErrors: [
    async ({ page }, use, testInfo) => {
      const errors: Array<string> = [];
      const copilotStartup: Array<string> = [];
      const backgroundImageFailures: Array<string> = [];
      page.on("pageerror", (error) => errors.push(error.message));
      page.on("console", (message) => {
        if (message.type() !== "error") {
          return;
        }
        const text = message.text();
        const url = message.location().url;
        // Windows can exhaust a socket buffer loading marimo's decorative texture.
        // Keep the diagnostic without failing Lens coverage on this optional image.
        if (
          text === "Failed to load resource: net::ERR_NO_BUFFER_SPACE" &&
          url.startsWith(`${new URL(page.url()).origin}/assets/`) &&
          /\/assets\/noise-[\w-]+\.png$/.test(url)
        ) {
          backgroundImageFailures.push(`${url}: ${text}`);
          return;
        }
        // Editor startup can report a timeout from its disabled Copilot client.
        if (
          !testInfo.project.name.startsWith("app-view") &&
          text.split(/\r?\n/, 1)[0] ===
            'Language server initialization failed RPCError: Request "initialize" timed out after 30000ms' &&
          /\/assets\/cells-[\w-]+\.js$/.test(message.location().url)
        ) {
          copilotStartup.push(text);
          return;
        }
        errors.push(text);
      });
      await use(errors);
      if (backgroundImageFailures.length > 0) {
        await testInfo.attach("marimo-background-image-failures", {
          body: JSON.stringify(backgroundImageFailures, null, 2),
          contentType: "application/json",
        });
      }
      if (copilotStartup.length > 0) {
        await testInfo.attach("marimo-disabled-copilot-startup", {
          body: JSON.stringify(copilotStartup, null, 2),
          contentType: "application/json",
        });
      }
      expect(errors, "browser errors").toEqual([]);
    },
    { auto: true },
  ],
});

export async function screenshot(page: Page, testInfo: TestInfo, name: string) {
  const path = testInfo.outputPath(`${name}.png`);
  await page.screenshot({ path });
  await testInfo.attach(name, { path, contentType: "image/png" });
}

export function seedSelections(kernel: Kernel) {
  return kernel.inspect(`
from marimo_lens._adapters.anywidget.protocol.messages import PROTOCOL_VERSION as _PROTOCOL_VERSION

_state = _current.get_state("_state")["_state"]
assert len(_state["selections"]) == 1
assert _current.comm is not None
_template = _state["selections"][0]
with _current.hold_sync():
    for _index in range(2, 64):
        _command = {
            "protocol": "marimo-lens.command",
            "version": _PROTOCOL_VERSION,
            "requestId": f"seed-{_index}",
            "type": "selection.put",
            "payload": {
                "selection": {
                    **_template,
                    "id": f"seed-{_index}",
                    "label": f"S{_index}",
                    "snapshot": {
                        "status": "failed",
                        "capturedAt": _template["createdAt"],
                    },
                },
                "imageAction": "clear",
                "commit": False,
                "expectedRevision": _current.get_state("_state")["_state"][
                    "revision"
                ],
            },
        }
        _current.comm.handle_msg(
            {
                "content": {"data": {"method": "custom", "content": _command}},
                "buffers": [],
            }
        )
`);
}

export async function selectOutput(
  page: Page,
  kind: "point" | "region",
  label: string,
  note: string,
  target = page.getByRole("region", { name: "Revenue by month" }),
) {
  await target.scrollIntoViewIfNeeded();
  await page
    .getByRole("button", { name: "Select a target", exact: true })
    .click({ noWaitAfter: true });
  await expect(
    page.getByRole("button", { name: "Cancel selection mode", exact: true }),
  ).toBeVisible();
  const bounds = await target.boundingBox();
  if (!bounds) {
    throw new Error("Selection target is not rendered");
  }
  const x = bounds.x + bounds.width * 0.3;
  const y = bounds.y + bounds.height * 0.35;
  if (kind === "point") {
    await page.mouse.click(x, y);
  } else {
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + bounds.width * 0.35, y + bounds.height * 0.45, { steps: 8 });
    await page.mouse.up();
  }
  const editor = page.getByRole("dialog", { name: new RegExp(`Add note for ${label}`) });
  await expect(editor).toBeVisible();
  await expect(page.getByRole("textbox", { name: `Note for selection ${label}` })).toBeFocused();
  await page.getByRole("textbox", { name: `Note for selection ${label}` }).fill(note);
  // This button saves through the widget transport. The dialog and enabled dock
  // below acknowledge completion without Playwright's unrelated navigation barrier.
  await editor.getByRole("button", { name: "Done", exact: true }).click({ noWaitAfter: true });
  await expect(editor).toBeHidden();
  await expect(page.getByRole("button", { name: "Select a target", exact: true })).toBeEnabled();
}

type Box = { x: number; y: number; width: number; height: number };

/** Press the middle of `from`, move to `to` in `steps` mouse events, and release. */
export async function drag(page: Page, from: Box, to: { x: number; y: number }, steps?: number) {
  await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
  await page.mouse.down();
  await page.mouse.move(to.x, to.y, { steps });
  await page.mouse.up();
}

/** Open the note editor of an open selection from its marker on the output. */
export async function editNote(page: Page, label: string): Promise<Locator> {
  // A marker can sit over an output scrolled out of view, so it is clicked in place.
  await page
    .getByRole("button", { name: new RegExp(`^(Current|Activate) selection ${label}\\. `) })
    .dispatchEvent("click");
  return page.getByRole("dialog", { name: new RegExp(`(Edit|Add) note for ${label},`) });
}

export async function expectInsideViewport(page: Page, surface: Locator) {
  await expect(surface).toBeVisible();
  await expect(async () => {
    const bounds = await surface.boundingBox();
    const viewport = page.viewportSize();
    if (!bounds || !viewport) {
      throw new Error("Surface or viewport is unavailable");
    }
    expect(bounds.x).toBeGreaterThanOrEqual(0);
    expect(bounds.y).toBeGreaterThanOrEqual(0);
    expect(bounds.x + bounds.width).toBeLessThanOrEqual(viewport.width);
    expect(bounds.y + bounds.height).toBeLessThanOrEqual(viewport.height);
  }).toPass({ timeout: 10_000 });
}

/**
 * The `name` control on the requests sheet row whose chip reads `label`. Every
 * Mark read and Reopen shares its name, so a test finds one by its row.
 */
export function rowAction(page: Page, label: string, name: "Mark read" | "Reopen"): Locator {
  return page
    .getByRole("region", { name: "Requests", exact: true })
    .locator("[data-marimo-lens-request-row]")
    .filter({
      has: page.locator("[data-marimo-lens-chip]").and(page.getByText(label, { exact: true })),
    })
    .getByRole("button", { name, exact: true });
}
