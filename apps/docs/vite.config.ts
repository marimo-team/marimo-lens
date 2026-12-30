import { defineConfig } from "vite-plus";

export default defineConfig({
  run: {
    tasks: {
      dev: {
        command: "portless",
        dependsOn: ["@marimo-lens/brand#build", "@marimo-lens/python#wheel"],
        cache: false,
      },
      build: {
        command: "vitepress build",
        dependsOn: ["@marimo-lens/brand#build", "@marimo-lens/python#wheel"],
        cache: {
          env: ["BASE_PATH"],
          input: [
            { auto: true },
            "api.py",
            { base: "workspace", pattern: "packages/marimo-lens/src/**/*.py" },
            { base: "workspace", pattern: "packages/marimo-lens/dist/*.whl" },
          ],
        },
      },
    },
  },
});
