import type { ConfigEnv, UserConfig } from "vite-plus";

import stylexRollup from "@stylexjs/unplugin/rollup";
import stylex from "@stylexjs/unplugin/vite";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite-plus";

/** The widget's build, test, and dev configuration, which the playground extends. */
export function widgetConfig({ mode }: ConfigEnv): UserConfig {
  return {
    // Vitest has no HTTP server to release the Vite adapter's HMR poller.
    plugins: [
      (mode === "test" ? stylexRollup : stylex)({ devMode: "css-only", useCSSLayers: true }),
    ],
    resolve: {
      alias: {
        "@": fileURLToPath(new URL("./src", import.meta.url)),
      },
    },
    pack: {
      css: {
        fileName: "widget.css",
      },
      entry: ["src/widget.tsx"],
      plugins: [stylexRollup({ useCSSLayers: true })],
    },
    test: {
      environment: "jsdom",
      include: ["src/**/*.test.{ts,tsx}"],
      setupFiles: ["src/testing/setup.ts"],
    },
  };
}

export default defineConfig(widgetConfig);
