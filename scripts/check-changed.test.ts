import { NodeServices } from "@effect/platform-node";
import { expect, it } from "@effect/vitest";
import { Effect, FileSystem, Path } from "effect";
import { spawnSync } from "node:child_process";
import { delimiter } from "node:path";
import { fileURLToPath } from "node:url";

import { run } from "./process.ts";

const root = fileURLToPath(new URL("..", import.meta.url));

const commitFlags = [
  "-c",
  "user.name=Test",
  "-c",
  "user.email=test@example.invalid",
  "-c",
  "commit.gpgsign=false",
  "-c",
  "core.hooksPath=/dev/null",
];

const changedWorktree = Effect.fn(function* (...files: Array<string>) {
  const fs = yield* FileSystem.FileSystem;
  const path = yield* Path.Path;
  const worktree = yield* fs.makeTempDirectoryScoped();
  const git = (...args: Array<string>) => run("git", args, worktree);
  yield* git("init");
  yield* git(...commitFlags, "commit", "--allow-empty", "-m", "Base");
  const base = yield* git("rev-parse", "HEAD");
  for (const file of files) {
    yield* fs.makeDirectory(path.dirname(path.join(worktree, file)), { recursive: true });
    yield* fs.writeFileString(path.join(worktree, file), "A working tree change");
  }
  return { base, env: { GIT_DIR: path.join(worktree, ".git"), GIT_WORK_TREE: worktree } };
});

const checkChanged = (env: Record<string, string>) =>
  spawnSync(process.execPath, ["scripts/check-changed.ts", "--base", "HEAD", "--json"], {
    cwd: root,
    encoding: "utf8",
    env: { ...process.env, ...env },
  });

// Put a pnpm first on PATH that prints `message` and exits, in place of a check.
const stubPnpm = Effect.fn(function* (status: number, message: string) {
  const fs = yield* FileSystem.FileSystem;
  const path = yield* Path.Path;
  const bin = yield* fs.makeTempDirectoryScoped();
  yield* process.platform === "win32"
    ? fs.writeFileString(
        path.join(bin, "pnpm.cmd"),
        `@echo ${message} 1>&2\r\n@exit /b ${status}\r\n`,
      )
    : fs.writeFileString(
        path.join(bin, "pnpm"),
        `#!/bin/sh\necho '${message}' >&2\nexit ${status}\n`,
        { mode: 0o755 },
      );
  return [bin, process.env.PATH].join(delimiter);
});

// Every selected task passes, so the summary shows the routing without
// running the checks.
const selectedTasks = Effect.fn(function* (...files: Array<string>) {
  const { env } = yield* changedWorktree(...files);
  const result = checkChanged({ ...env, PATH: yield* stubPnpm(0, "passed") });
  if (result.status !== 0) {
    return yield* Effect.die(new Error(`check:changed exited ${result.status}: ${result.stderr}`));
  }
  const summary: { results: Array<{ package: string; task: string }> } = JSON.parse(result.stdout);
  return summary.results.map(({ package: name, task }) => `${name}#${task}`);
});

it.layer(NodeServices.layer)("changed package checks", (it) => {
  it.effect("writes one JSON summary to stdout", () =>
    Effect.gen(function* () {
      const { base, env } = yield* changedWorktree("notes.txt");
      const result = checkChanged(env);
      expect(result.status).toBe(0);
      expect(JSON.parse(result.stdout)).toEqual({
        base,
        files: ["notes.txt"],
        ok: true,
        results: [],
      });
    }),
  );

  it.effect("checks the models when the Python source they describe changes", () =>
    Effect.gen(function* () {
      expect(yield* selectedTasks("packages/marimo-lens/src/marimo_lens/_core/outbox.py")).toEqual([
        "@marimo-lens/model-check#check",
        "@marimo-lens/model-check#test",
        "@marimo-lens/python#check",
        "@marimo-lens/python#test",
      ]);
    }),
  );

  it.effect("checks every package that uses changed source", () =>
    Effect.gen(function* () {
      expect(yield* selectedTasks("packages/protocol/src/index.ts")).toEqual([
        "@marimo-lens/protocol#check",
        "@marimo-lens/protocol#test",
        "@marimo-lens/image-capture#check",
        "@marimo-lens/image-capture#test",
        "@marimo-lens/widget#check",
        "@marimo-lens/widget#test",
        "@marimo-lens/e2e#typecheck",
        "@marimo-lens/e2e#test",
        "@marimo-lens/model-check#check",
        "@marimo-lens/model-check#test",
        "@marimo-lens/python#check",
        "@marimo-lens/python#test",
      ]);
      expect(yield* selectedTasks("packages/image-capture/src/index.ts")).toEqual([
        "@marimo-lens/image-capture#check",
        "@marimo-lens/image-capture#test",
        "@marimo-lens/widget#check",
        "@marimo-lens/widget#test",
        "@marimo-lens/e2e#typecheck",
        "@marimo-lens/e2e#test",
      ]);
      expect(yield* selectedTasks("packages/brand/src/index.ts")).toEqual([
        "@marimo-lens/brand#check",
        "@marimo-lens/brand#test",
        "@marimo-lens/widget#check",
        "@marimo-lens/widget#test",
        "@marimo-lens/docs#typecheck",
      ]);
      expect(yield* selectedTasks("packages/widget/src/app/note-commit.ts")).toEqual([
        "@marimo-lens/widget#check",
        "@marimo-lens/widget#test",
        "@marimo-lens/model-check#check",
        "@marimo-lens/model-check#test",
      ]);
    }),
  );

  it.effect("runs the model checks once when a model and its source change together", () =>
    Effect.gen(function* () {
      expect(
        yield* selectedTasks(
          "tests/model-check/widget/NoteCommit.tla",
          "packages/widget/src/app/note-commit.ts",
        ),
      ).toEqual([
        "@marimo-lens/widget#check",
        "@marimo-lens/widget#test",
        "@marimo-lens/model-check#check",
        "@marimo-lens/model-check#test",
      ]);
    }),
  );

  it.effect("replays kernel model traces in the Python tests", () =>
    Effect.gen(function* () {
      expect(yield* selectedTasks("tests/model-check/kernel/Outbox.cfg")).toEqual([
        "@marimo-lens/model-check#check",
        "@marimo-lens/model-check#test",
        "@marimo-lens/python#check",
        "@marimo-lens/python#test",
      ]);
      expect(yield* selectedTasks("tests/model-check/widget/AttentionQueue.cfg")).toEqual([
        "@marimo-lens/model-check#check",
        "@marimo-lens/model-check#test",
      ]);
    }),
  );

  it.effect("checks the root types when the workspace config or the build script changes", () =>
    Effect.gen(function* () {
      expect(yield* selectedTasks("vite.config.ts")).toContain("marimo-lens-workspace#typecheck");
      expect(yield* selectedTasks("packages/marimo-lens/build.ts")).toEqual([
        "marimo-lens-workspace#typecheck",
        "@marimo-lens/python#check",
        "@marimo-lens/python#test",
      ]);
    }),
  );

  it.effect("runs the Python tests when a file they read changes", () =>
    Effect.gen(function* () {
      const documentation = [
        "@marimo-lens/docs#typecheck",
        "@marimo-lens/python#check",
        "@marimo-lens/python#test",
      ];
      expect(yield* selectedTasks("docs/agents.md")).toEqual(documentation);
      expect(yield* selectedTasks("development_docs/testing.md")).toEqual(documentation);
      expect(yield* selectedTasks("apps/docs/api.py")).toEqual(documentation);
      expect(yield* selectedTasks("README.md")).toEqual(documentation.slice(1));
      expect(
        yield* selectedTasks("packages/widget/src/notebook/document-identity.cases.json"),
      ).toEqual([
        "@marimo-lens/widget#check",
        "@marimo-lens/widget#test",
        "@marimo-lens/model-check#check",
        "@marimo-lens/model-check#test",
        "@marimo-lens/python#check",
        "@marimo-lens/python#test",
      ]);
      expect(yield* selectedTasks("packages/widget/README.md")).toEqual([
        "@marimo-lens/widget#check",
        "@marimo-lens/widget#test",
      ]);
    }),
  );

  it.effect("keeps stdout one JSON summary and exits nonzero when a check fails", () =>
    Effect.gen(function* () {
      const { base, env } = yield* changedWorktree("apps/docs/notes.txt");
      const result = checkChanged({
        ...env,
        PATH: yield* stubPnpm(1, "docs typecheck failed"),
      });
      expect(result.status).toBe(1);
      expect(JSON.parse(result.stdout)).toEqual({
        base,
        files: ["apps/docs/notes.txt"],
        ok: false,
        results: [
          {
            package: "@marimo-lens/docs",
            task: "typecheck",
            status: "failed",
            output: expect.stringContaining("docs typecheck failed"),
          },
        ],
      });
    }),
  );
});
