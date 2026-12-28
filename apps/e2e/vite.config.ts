import { defineConfig } from "vite-plus";

export default defineConfig({
  // Host discovery starts Python several times, which takes over 5 s on Windows.
  test: { include: ["host/**/*.test.ts"], testTimeout: 30_000 },
  run: {
    tasks: {
      chromium: { command: "playwright install --only-shell chromium", cache: false },
      "test:e2e": {
        command: "playwright test",
        dependsOn: ["chromium"],
        cache: {
          input: [
            "playwright.config.ts",
            "tests/**",
            "host/**",
            "fixtures/*.py",
            "package.json",
            { base: "workspace", pattern: "packages/{protocol,image-capture}/src/**" },
            { base: "workspace", pattern: "packages/widget/{src,playground}/**" },
            { base: "workspace", pattern: "packages/marimo-lens/src/marimo_lens/**/*.{py,js,css}" },
            { base: "workspace", pattern: "packages/marimo-lens/pyproject.toml" },
            {
              base: "workspace",
              pattern: "{pyproject.toml,uv.lock,pnpm-lock.yaml,.python-version}",
            },
          ],
          env: ["CI", "UV_PYTHON", "PLAYWRIGHT_BROWSERS_PATH"],
          untrackedEnv: ["MARIMO_LENS_E2E_PORT"],
          output: ["playwright-report/**", "test-results/**"],
        },
      },
    },
  },
});
