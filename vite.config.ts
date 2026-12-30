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
  "ui",
  "selection",
  "context",
  "history",
  "transient",
  "dock",
  "app",
];

const widgetLayerRules: Array<OxlintOverride> = widgetLayers.slice(0, -1).map((layer, index) => ({
  files: [`packages/widget/src/${layer}/**`],
  rules: {
    "no-restricted-imports": [
      "error",
      {
        patterns: widgetLayers.slice(index + 1).map((higher) => ({
          group: [`@/${higher}/*`, `../${higher}/*`, `../../${higher}/*`, `../../../${higher}/*`],
          message: `${layer}/ sits below ${higher}/ in the widget layers.`,
        })),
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
    },
    overrides: [
      ...widgetLayerRules,
      {
        // These sources predate the preset.
        files: ["packages/{widget,protocol,image-capture}/**", "apps/{docs,e2e}/**"],
        rules: {
          "@nkzw/no-instanceof": "off",
          "@nkzw/require-use-effect-arguments": "off",
          curly: "off",
          eqeqeq: "off",
          "import/consistent-type-specifier-style": "off",
          "import/no-namespace": "off",
          "no-console": "off",
          "no-promise-executor-return": "off",
          "prefer-const": "off",
          "preserve-caught-error": "off",
          "quality/no-array-filter-map": "off",
          "react/button-has-type": "off",
          "typescript/array-type": "off",
          "typescript/consistent-type-imports": "off",
          "typescript/no-non-null-assertion": "off",
          "typescript/no-unnecessary-type-assertion": "off",
          "typescript/no-unsafe-argument": "off",
          "typescript/no-unsafe-assignment": "off",
          "typescript/no-unsafe-return": "off",
          "typescript/no-unsafe-type-assertion": "off",
          "typescript/switch-exhaustiveness-check": "off",
          "typescript/use-unknown-in-catch-callback-variable": "off",
          "unicorn/catch-error-name": "off",
          "unicorn/consistent-function-scoping": "off",
          "unicorn/no-array-fill-with-reference-type": "off",
          "unicorn/numeric-separators-style": "off",
          "unicorn/prefer-dom-node-append": "off",
          "unicorn/prefer-set-has": "off",
          "unicorn/prefer-string-raw": "off",
          "unicorn/prefer-string-replace-all": "off",
          "vitest/no-conditional-expect": "off",
          "vitest/require-mock-type-parameters": "off",
          "vitest/require-to-throw-message": "off",
          "vitest/valid-expect": "off",
        },
      },
      {
        files: ["scripts/*.test.ts"],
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
        dependsOn: ["@marimo-lens/python#build"],
        cache: {
          // On macOS, automatic tracking misses the files Python reads under
          // uv, so the inputs name what the tests read.
          input: [
            { auto: true },
            "uv.lock",
            "pyproject.toml",
            ".python-version",
            "packages/marimo-lens/**",
            "packages/protocol/tests/**",
            "skills/**",
            "docs/**",
            "examples/**",
            "!packages/marimo-lens/dist/**",
            "!packages/marimo-lens/node_modules/**",
            "!**/__pycache__/**",
            "!**/.pytest_cache/**",
          ],
          env: ["UV_PYTHON"],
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
