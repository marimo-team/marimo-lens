import { defineConfig, devices } from "@playwright/test";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const state = process.env.MARIMO_LENS_E2E_STATE ?? mkdtempSync(join(tmpdir(), "marimo-lens-e2e-"));
if (!process.env.MARIMO_LENS_E2E_STATE) {
  process.env.MARIMO_LENS_E2E_STATE = state;
  process.once("exit", () => rmSync(state, { force: true, recursive: true }));
}

// The suite takes three consecutive ports. Checkouts that run it at the same
// time each need their own first port.
const port = Number(process.env.MARIMO_LENS_E2E_PORT ?? 4817);
const ports = { app: port, playground: port + 1, editor: port + 2 };
const app = `http://127.0.0.1:${ports.app}`;
const playground = `http://127.0.0.1:${ports.playground}`;
const editor = `http://127.0.0.1:${ports.editor}`;

export default defineConfig({
  testDir: "./tests",
  // CI shards split by test instead of by file. One worker runs each shard in order.
  fullyParallel: true,
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [
    ["list"],
    ["html", { open: "never" }],
    ["json", { outputFile: "test-results/results.json" }],
  ],
  use: {
    baseURL: editor,
    actionTimeout: 10_000,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    {
      name: "light",
      testMatch: [
        "lens.spec.ts",
        "capture.spec.ts",
        "robustness.spec.ts",
        "performance.spec.ts",
        "sessions.spec.ts",
        "style.spec.ts",
      ],
      grepInvert: /@app-view/,
      use: { ...devices["Desktop Chrome"], colorScheme: "light" },
    },
    {
      name: "narrow-dark",
      testMatch: "lens.spec.ts",
      // Tests tagged @single-project set their own viewport or do not depend on layout or
      // theme, so the light project covers them.
      grepInvert: /@single-project|@app-view/,
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 390, height: 844 },
        colorScheme: "dark",
      },
    },
    {
      name: "app-view",
      testMatch: ["embedded.spec.ts", "lens.spec.ts", "sessions.spec.ts"],
      grep: /@app-view/,
      use: { ...devices["Desktop Chrome"], colorScheme: "light", baseURL: app },
    },
    {
      name: "app-view-narrow",
      testMatch: "lens.spec.ts",
      grep: /@app-view-narrow/,
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 390, height: 844 },
        colorScheme: "dark",
        baseURL: app,
      },
    },
    {
      name: "page",
      testMatch: "embedded.spec.ts",
      grep: /@studio-page/,
      use: { ...devices["Desktop Chrome"], baseURL: playground },
    },
    {
      name: "editor",
      testMatch: ["editor.spec.ts", "interaction.spec.ts", "mount.spec.ts", "robustness.spec.ts"],
      grepInvert: /@single-project/,
      use: { ...devices["Desktop Chrome"], colorScheme: "light", baseURL: editor },
    },
  ],
  webServer: [
    {
      command: `pnpm --filter @marimo-lens/widget run playground --host 127.0.0.1 --port ${ports.playground}`,
      cwd: "../..",
      url: `${playground}/studio.html`,
      reuseExistingServer: false,
      timeout: 60_000,
      gracefulShutdown: { signal: "SIGINT", timeout: 5000 },
    },
    {
      command: `uv run --locked marimo run apps/e2e/fixtures/notebook.py --host 127.0.0.1 --port ${ports.app} --headless --no-token --session-ttl 1`,
      cwd: "../..",
      url: app,
      reuseExistingServer: false,
      timeout: 60_000,
      gracefulShutdown: { signal: "SIGINT", timeout: 5000 },
    },
    {
      command: `uv run --locked marimo edit . --host 127.0.0.1 --port ${ports.editor} --headless --no-token --session-ttl 30`,
      env: { MARIMO_RUNTIME_AUTO_INSTANTIATE: "true", XDG_STATE_HOME: state },
      cwd: ".",
      url: editor,
      reuseExistingServer: false,
      timeout: 60_000,
      gracefulShutdown: { signal: "SIGINT", timeout: 5000 },
    },
  ],
});
