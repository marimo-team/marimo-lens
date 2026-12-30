import { defineConfig } from "vite-plus";

export default defineConfig({
  run: {
    tasks: {
      dev: {
        command: "portless",
        dependsOn: ["@marimo-lens/brand#build", "@marimo-lens/python#build"],
        cache: false,
      },
      build: {
        command: "vitepress build",
        dependsOn: ["@marimo-lens/brand#build", "@marimo-lens/python#build"],
        cache: {
          env: ["BASE_PATH"],
        },
      },
    },
  },
});
