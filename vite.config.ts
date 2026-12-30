import type { OxlintOverride } from "vite-plus/lint";

import cloudflare from "@cloudflare/oxlint-config/vite-plus";
import { defineConfig } from "vite-plus";

const generated = [
  "dist/**",
  "packages/*/dist/**",
  "packages/marimo-lens/src/marimo_lens/static/**",
];

// Widget folders, lowest first. A folder imports only the folders before it.
const widgetLayers = [
  "styles",
  "anywidget",
  "notebook",
  "hooks",
  "ui",
  "selection",
  "context",
  "transient",
  "receipts",
  "resolved",
  "dock",
  "app",
];

// The playground renders the widget against scenarios, so no widget source
// may depend on it.
const playground = {
  group: ["**/playground/*"],
  message: "The widget's source never imports the playground.",
};

const widgetLayerRules: Array<OxlintOverride> = widgetLayers.map((layer, index) => ({
  files: [`packages/widget/src/${layer}/**`],
  rules: {
    "no-restricted-imports": [
      "error",
      {
        patterns: [
          ...widgetLayers.slice(index + 1).map((higher) => ({
            group: [`@/${higher}/*`, `../${higher}/*`, `../../${higher}/*`, `../../../${higher}/*`],
            message: `${layer}/ sits below ${higher}/ in the widget layers.`,
          })),
          playground,
        ],
      },
    ],
  },
}));

const sources =
  '.github apps/e2e apps/docs/.vitepress apps/docs/README.md apps/docs/package.json apps/docs/tsconfig.json apps/docs/vite.config.ts development_docs docs examples packages scripts tests "*.json" "*.jsonc" "*.md" "*.toml" "*.ts" "*.yaml"';
const pythonCheck = (command: string) => ({
  command,
  cache: {
    input: [{ auto: true }, "uv.lock", "pyproject.toml", ".python-version"],
    env: ["UV_PYTHON"],
    output: [],
  },
});

export default defineConfig({
  fmt: {
    ignorePatterns: generated,
    sortImports: {
      groups: [
        "type-import",
        ["value-builtin", "value-external"],
        "type-internal",
        "value-internal",
        ["type-parent", "type-sibling", "type-index"],
        ["value-parent", "value-sibling", "value-index"],
        "unknown",
      ],
    },
  },
  lint: {
    extends: [cloudflare],
    categories: {
      correctness: "error",
    },
    env: cloudflare.env,
    ignorePatterns: [...cloudflare.ignorePatterns, ...generated],
    jsPlugins: [{ name: "vite-plus", specifier: "vite-plus/oxlint-plugin" }],
    options: {
      denyWarnings: true,
      reportUnusedDisableDirectives: "error",
      typeAware: true,
      typeCheck: true,
    },
    plugins: [
      "import",
      "jsx-a11y",
      "oxc",
      "promise",
      "react",
      "react-perf",
      "typescript",
      "unicorn",
      "vitest",
    ],
    rules: {
      "vite-plus/prefer-vite-plus-imports": "error",
      "vitest/expect-expect": [
        "error",
        { assertFunctionNames: ["expect", "expect*", "fc.assert"] },
      ],
    },
    overrides: [
      ...widgetLayerRules,
      {
        // The widget reports invalid traits, ownership conflicts, and React render failures to the notebook console.
        files: [
          "packages/widget/src/anywidget/model.ts",
          "packages/widget/src/app/lens-view-owner.tsx",
          "packages/widget/src/app/lens-error-boundary.tsx",
        ],
        rules: { "no-console": "off" },
      },
      {
        // Playwright evaluates these shadow-host lookups inside the page that owns the nodes.
        files: ["apps/e2e/tests/editor.spec.ts", "apps/e2e/tests/lens.spec.ts"],
        rules: { "@nkzw/no-instanceof": "off" },
      },
      {
        files: ["scripts/*.test.ts", "apps/e2e/host/*.test.ts"],
        // Effect tests register assertions with it.effect.
        rules: {
          "vitest/no-standalone-expect": ["error", { additionalTestBlockFunctions: ["it.effect"] }],
        },
      },
      {
        files: ["**/*.test.ts", "**/*.test.tsx", "**/tests/**", "packages/widget/src/testing/**"],
        rules: {
          // A test drives its subject through the boundary above it.
          "no-restricted-imports": "off",
          "typescript/unbound-method": "off",
        },
      },
    ],
  },
  run: {
    cache: true,
    tasks: {
      format: {
        command: [`vp fmt --no-error-on-unmatched-pattern ${sources}`, "uv run ruff format"],
        cache: false,
      },
      "check:changed": { command: "node scripts/check-changed.ts", cache: false },
      "format:check": {
        command: `vp fmt --check --no-error-on-unmatched-pattern ${sources}`,
        dependsOn: ["ruff:format"],
      },
      "ruff:format": pythonCheck("uv run ruff format --check"),
      "ruff:check": pythonCheck("uv run ruff check"),
      "lock:check": pythonCheck("uv lock --check"),
      ty: pythonCheck("uv run ty check"),
      pyrefly: pythonCheck("uv run pyrefly check --min-severity warn"),
      basedpyright: pythonCheck("uv run basedpyright"),
      knip: "knip --treat-config-hints-as-errors",
      lint: {
        command: `vp lint --no-error-on-unmatched-pattern ${sources}`,
        dependsOn: ["knip", "ruff:check"],
      },
      typecheck: {
        command: ["tsc --noEmit", "vp run -r --ignore-depends-on typecheck"],
        dependsOn: ["ty", "pyrefly", "basedpyright", "@marimo-lens/scripts#effect:check"],
      },
      pytest: {
        command: "uv run pytest -q packages/marimo-lens/tests",
        dependsOn: ["@marimo-lens/python#build", "@marimo-lens/protocol#build"],
        cache: {
          // On macOS, automatic tracking misses the files Python reads under
          // uv, so the inputs name what the tests read, including the kernel
          // models whose traces they replay and the tla-ts version that finds
          // those traces.
          input: [
            { auto: true },
            "uv.lock",
            "pyproject.toml",
            ".python-version",
            "pnpm-lock.yaml",
            "packages/marimo-lens/**",
            "packages/protocol/{src,tests}/**",
            "skills/**",
            "apps/docs/api.py",
            "docs/**",
            "development_docs/**",
            "README.md",
            "tests/host-protocol/fixtures/**",
            "packages/widget/src/notebook/document-identity.cases.json",
            "tests/model-check/kernel/**",
            "tests/model-check/package.json",
            "!packages/marimo-lens/dist/**",
            "!packages/marimo-lens/node_modules/**",
            "!**/__pycache__/**",
            "!**/.pytest_cache/**",
            "!**/.hypothesis/**",
          ],
          env: ["UV_PYTHON"],
          // Polars reads the CPU type from this variable on Windows with Python 3.11.
          untrackedEnv: ["PROCESSOR_ARCHITECTURE"],
          output: [],
        },
      },
      test: { command: "vp run -r --ignore-depends-on test", dependsOn: ["pytest"] },
      "test:e2e": {
        command: "vp run @marimo-lens/e2e#test:e2e",
        dependsOn: ["@marimo-lens/python#build"],
      },
      build: {
        command: [],
        dependsOn: [
          "@marimo-lens/brand#build",
          "@marimo-lens/protocol#build",
          "@marimo-lens/image-capture#build",
          "@marimo-lens/widget#build",
          "docs:build",
        ],
      },
      "docs:build": { command: [], dependsOn: ["@marimo-lens/docs#build"] },
      "docs:dev": { command: "vp run @marimo-lens/docs#dev", cache: false },
      // Packaging replaces the whole dist directory. Cache restoration keeps unrelated files.
      package: { command: "node scripts/package.ts", cache: false },
      ready: {
        command: ["vp run test:e2e", "vp run package", "git diff --check"],
        dependsOn: ["lock:check", "format:check", "lint", "typecheck", "test", "build"],
        cache: false,
      },
    },
  },
});
