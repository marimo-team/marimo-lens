import { defineConfig } from "vite-plus";

export default defineConfig({
  // These tests start Git and Node processes.
  test: { testTimeout: 30_000 },
});
