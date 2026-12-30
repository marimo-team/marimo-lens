import { defineConfig } from "vite-plus";

export default defineConfig({
  // A complete search of the largest model takes seconds, and longer on a busy machine.
  test: { include: ["**/*.test.ts"], testTimeout: 30_000 },
});
