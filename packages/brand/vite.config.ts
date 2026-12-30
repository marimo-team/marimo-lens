import { defineConfig } from "vite-plus";

export default defineConfig({
  pack: {
    entry: ["src/index.ts", "src/images.tsx"],
  },
  test: {
    include: ["tests/**/*.test.tsx"],
  },
});
