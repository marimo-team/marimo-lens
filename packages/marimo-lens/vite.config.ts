import { defineConfig } from "vite-plus";

export default defineConfig({
  run: {
    tasks: {
      wheel: {
        command: "uv build --wheel --clear --out-dir dist",
        dependsOn: ["build"],
        cache: {
          // On macOS, automatic tracking misses the files uv reads.
          input: [
            "pyproject.toml",
            "hatch_build.py",
            "README.md",
            "src/**",
            "!**/__pycache__/**",
            { base: "workspace", pattern: "plugin.json" },
            { base: "workspace", pattern: "skills/**" },
          ],
          output: ["dist/**"],
        },
      },
    },
  },
});
