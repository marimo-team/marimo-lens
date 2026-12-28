import { defineConfig } from "vite-plus";

import { widgetConfig } from "../vite.config";

// The playground serves this folder with the widget's own plugins and aliases.
export default defineConfig((environment) => ({
  ...widgetConfig(environment),
  root: import.meta.dirname,
  // StyleX loads its runtime while it transforms a file. By default Vite serves
  // dependencies once every file is transformed, so each would wait for the other.
  optimizeDeps: { holdUntilCrawlEnd: false },
  // ?traits= reads a file the scenario runner wrote anywhere on disk.
  server: { port: 5199, strictPort: true, fs: { strict: false } },
}));
