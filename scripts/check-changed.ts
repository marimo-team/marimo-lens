import { NodeRuntime, NodeServices } from "@effect/platform-node";
import { Console, Effect, Runtime, Schema } from "effect";
import { Command, Flag } from "effect/cli";
import { fileURLToPath } from "node:url";

import { run } from "./process.ts";

class ChecksFailed extends Schema.TaggedError<ChecksFailed>()("ChecksFailed", {}) {
  // The summary already names each failed check, so the runtime only sets the exit code.
  readonly [Runtime.errorReported] = false;
}

const root = fileURLToPath(new URL("..", import.meta.url));
const git = (args: Array<string>) => run("git", args, root);
// Each package follows the ones it `uses`. Its checks run when a changed path
// matches its `paths` or a package it uses changes. The models in
// tests/model-check describe source in the Python, widget, and protocol
// packages, so a change to that source checks them again.
const checks = [
  { package: "brand", paths: /^packages\/brand\//, uses: [], tasks: ["check", "test"] },
  { package: "protocol", paths: /^packages\/protocol\//, uses: [], tasks: ["check", "test"] },
  {
    package: "image-capture",
    paths: /^(packages\/image-capture|patches)\//,
    uses: ["protocol"],
    tasks: ["check", "test"],
  },
  {
    package: "widget",
    paths: /^packages\/widget\//,
    uses: ["brand", "protocol", "image-capture"],
    tasks: ["check", "test"],
  },
  {
    package: "e2e",
    paths: /^(apps\/e2e|tests\/host-protocol)\//,
    uses: ["protocol", "image-capture"],
    tasks: ["typecheck", "test"],
  },
  {
    package: "docs",
    paths: /^(apps\/docs|docs|development_docs)\//,
    uses: ["brand"],
    tasks: ["typecheck"],
  },
  { package: "scripts", paths: /^scripts\//, uses: [], tasks: ["typecheck", "test"] },
  {
    package: "model-check",
    paths: /^(tests\/model-check|packages\/(marimo-lens|widget|protocol)\/src)\//,
    uses: [],
    tasks: ["check", "test"],
  },
  { package: "trial-agent", paths: /^tests\/trial-agent\//, uses: [], tasks: ["typecheck"] },
];
// Python tests read the protocol's schemas and fixtures, the target cases they
// share with the widget, every page that can quote the rule, the API reference
// its generator writes, and the traces of the kernel models.
const python =
  /^(packages\/(marimo-lens|protocol)|development_docs|docs|examples|skills|tests\/host-protocol|tests\/model-check\/kernel)\//;
const pythonFiles = new Set([
  ".python-version",
  "README.md",
  "apps/docs/api.py",
  "packages/widget/src/notebook/document-identity.cases.json",
  "pyproject.toml",
  "uv.lock",
]);
const shared = new Set([
  "package.json",
  "pnpm-lock.yaml",
  "pnpm-workspace.yaml",
  "tsconfig.json",
  "tsconfig.effect.json",
  "vite.config.ts",
  "knip.jsonc",
]);

const command = Command.make(
  "check:changed",
  {
    base: Flag.String("base").pipe(
      Flag.withDescription(
        "Git ref to compare with the working tree. Defaults to the merge base with origin/main.",
      ),
      Flag.optional,
    ),
    json: Flag.Boolean("json").pipe(Flag.withDescription("Print a JSON summary.")),
  },
  Effect.fn("checkChanged")(function* ({ base, json }) {
    const revision = yield* base._tag === "Some"
      ? git(["rev-parse", "--verify", "--end-of-options", `${base.value}^{commit}`])
      : git(["merge-base", "HEAD", "origin/main"]);
    const [tracked, untracked] = yield* Effect.all(
      [
        git(["diff", "--name-only", "--no-renames", "-z", revision, "--"]),
        git(["ls-files", "--others", "--exclude-standard", "-z"]),
      ],
      { concurrency: "unbounded" },
    );
    const files = [
      ...new Set([tracked, untracked].flatMap((chunk) => chunk.split("\0")).filter(Boolean)),
    ].sort();
    const workspaceChanged = files.some((file) => shared.has(file));
    const changed = new Set<string>();
    for (const { package: name, paths, uses } of checks) {
      if (
        workspaceChanged ||
        files.some((file) => paths.test(file)) ||
        uses.some((used) => changed.has(used))
      ) {
        changed.add(name);
      }
    }
    const tasks = checks
      .filter((owner) => changed.has(owner.package))
      .flatMap((owner) =>
        owner.tasks.map((task) => ({
          package: `@marimo-lens/${owner.package}`,
          task,
          target: `@marimo-lens/${owner.package}#${task}`,
        })),
      );
    // The root project holds the workspace config and the Python package's build.
    if (workspaceChanged || files.includes("packages/marimo-lens/build.ts")) {
      tasks.push({ package: "marimo-lens-workspace", task: "typecheck", target: "typecheck" });
    }
    if (files.some((file) => python.test(file) || pythonFiles.has(file))) {
      tasks.push(
        { package: "@marimo-lens/python", task: "check", target: "ruff:check" },
        { package: "@marimo-lens/python", task: "test", target: "pytest" },
      );
    }
    const results = yield* Effect.forEach(tasks, ({ package: name, task, target }) =>
      run("pnpm", ["exec", "vp", "run", target], root).pipe(
        Effect.match({
          onSuccess: (output) => ({ package: name, task, status: "passed", output }),
          onFailure: (error) => ({ package: name, task, status: "failed", output: error.message }),
        }),
      ),
    );
    const ok = results.every(({ status }) => status === "passed");
    if (json) {
      yield* Console.log(JSON.stringify({ base: revision, files, ok, results }));
    } else {
      for (const result of results) {
        yield* Console.log(`${result.package}#${result.task} ${result.status}`);
        if (result.output) {
          yield* Console.log(result.output);
        }
      }
      if (!results.length) {
        yield* Console.log("No package checks match the changed files.");
      }
    }
    if (!ok) {
      return yield* new ChecksFailed();
    }
  }),
);

Command.run(command, { version: "1" }).pipe(
  Effect.provide(NodeServices.layer),
  NodeRuntime.runMain,
);
