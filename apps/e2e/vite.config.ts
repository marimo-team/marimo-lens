import { defineConfig } from "vite-plus";

export default defineConfig({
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
            "fixtures/*.py",
            "package.json",
            { base: "workspace", pattern: "packages/{protocol,image-capture,widget}/src/**" },
            { base: "workspace", pattern: "packages/marimo-lens/src/marimo_lens/**/*.{py,js,css}" },
            { base: "workspace", pattern: "packages/marimo-lens/pyproject.toml" },
            {
              base: "workspace",
              pattern: "{pyproject.toml,uv.lock,pnpm-lock.yaml,.python-version}",
            },
          ],
          env: ["CI", "UV_PYTHON", "PLAYWRIGHT_BROWSERS_PATH"],
          output: ["playwright-report/**", "test-results/**"],
        },
      },
    },
  },
});
