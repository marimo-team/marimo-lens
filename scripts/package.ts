import { NodeRuntime, NodeServices } from "@effect/platform-node";
import { Console, Effect, FileSystem, Path } from "effect";
import { Command } from "effect/cli";
import { fileURLToPath } from "node:url";

import { artifacts, checksums } from "./artifacts.ts";
import { run } from "./process.ts";

export const packageCommand = Command.make(
  "package",
  {},
  Effect.fn(function* () {
    const fs = yield* FileSystem.FileSystem;
    const path = yield* Path.Path;
    const root = fileURLToPath(new URL("..", import.meta.url));
    const dist = path.join(root, "dist");
    const execute = (program: string, args: Array<string>) => run(program, args, root);
    yield* run(process.execPath, ["--run", "build"], path.join(root, "packages/marimo-lens"));
    const version = yield* execute("uv", [
      "version",
      "--package",
      "marimo-lens",
      "--frozen",
      "--short",
      "--color",
      "never",
    ]);
    const { wheel, sdist, manifest } = artifacts(version);
    const archive = path.join(dist, sdist);
    const directWheel = path.join(dist, wheel);
    const rebuilt = path.join(dist, "from-sdist");
    yield* fs.remove(dist, { recursive: true, force: true });
    yield* execute("uv", ["build", "--package", "marimo-lens", "--out-dir", "dist"]);
    yield* Console.log(yield* execute("uvx", ["twine", "check", directWheel, archive]));
    yield* execute("uv", ["build", "--wheel", archive, "--out-dir", rebuilt]);
    for (const candidate of [directWheel, path.join(rebuilt, wheel)]) {
      const verified = yield* execute("uv", [
        "run",
        "--no-project",
        "--isolated",
        "--no-cache",
        "--exclude-newer",
        "3 days",
        "--exclude-newer-package",
        "agent-plugins=false",
        "--exclude-newer-package",
        "marimo=false",
        "--default-index",
        "https://pypi.org/simple",
        "--with",
        candidate,
        "python",
        "packages/marimo-lens/tests/smoke_installed.py",
        version,
      ]);
      yield* Console.log(verified);
    }
    yield* fs.writeFileString(path.join(dist, manifest), checksums(dist, version));
  }),
);

if (import.meta.main) {
  Command.run(packageCommand, { version: "1" }).pipe(
    Effect.provide(NodeServices.layer),
    NodeRuntime.runMain,
  );
}
