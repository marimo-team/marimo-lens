import { NodeServices } from "@effect/platform-node";
import { expect, it } from "@effect/vitest";
import { Effect, FileSystem, Path } from "effect";
import { fileURLToPath } from "node:url";

import { run } from "./process.ts";

const script = fileURLToPath(new URL("./version.ts", import.meta.url));

const repository = Effect.fn(function* () {
  const fs = yield* FileSystem.FileSystem;
  const root = yield* fs.makeTempDirectoryScoped();
  const git = (...args: Array<string>) => run("git", args, root);
  yield* git("init", "--initial-branch=main");
  yield* git("config", "user.email", "test@example.invalid");
  yield* git("config", "user.name", "Test");
  const commit = Effect.fn(function* (message?: string) {
    yield* git(
      "-c",
      "commit.gpgsign=false",
      "commit",
      "--allow-empty",
      "-m",
      message ?? (yield* git("branch", "--show-current")),
    );
    return yield* git("rev-parse", "HEAD");
  });
  return {
    root,
    git,
    commit,
    version: (...args: Array<string>) => run(process.execPath, [script, ...args], root),
  };
});

it.layer(NodeServices.layer)("release version", (it) => {
  it.effect(
    "reads the package version and updates its lock entry",
    Effect.fn(function* () {
      const { root, version } = yield* repository();
      const fs = yield* FileSystem.FileSystem;
      const path = yield* Path.Path;
      yield* fs.writeFileString(
        path.join(root, "pyproject.toml"),
        '[project]\nname = "marimo-lens"\nversion = "1.2.3"\nrequires-python = ">=3.11"\n',
      );
      yield* run("uv", ["lock"], root);
      expect(yield* version()).toBe('{"version":"1.2.3"}');
      yield* version("set", "1.3.0");
      expect(yield* version()).toBe('{"version":"1.3.0"}');
      yield* version("set", "1.3.0a12.dev71");
      expect(yield* version()).toBe('{"version":"1.3.0a12.dev71"}');
      yield* run("uv", ["lock", "--check"], root);
      expect(yield* fs.readFileString(path.join(root, "uv.lock"))).toContain(
        'version = "1.3.0a12.dev71"',
      );
    }),
  );

  it.effect(
    "numbers successive previews above the reachable final release and below the next patch",
    Effect.fn(function* () {
      const { git, version, commit } = yield* repository();
      yield* commit();
      yield* git("tag", "v2.1.009");
      yield* git("switch", "-c", "other");
      yield* commit();
      yield* git("tag", "v9.0.0");
      yield* git("switch", "main");
      const first = yield* commit();
      yield* git("tag", "v5.0.0-rc1");
      const next = yield* commit();
      expect(yield* version("preview", first)).toBe("2.1.10.dev1");
      expect(yield* version("preview", next)).toBe("2.1.10.dev2");
      expect(yield* version("preview", next, "12", "71")).toBe("2.1.10a12.dev71");
      yield* git("tag", "v2.1.10");
      expect(yield* version("preview", next)).toBe("2.1.10.dev2");
      expect(yield* version("preview", yield* commit())).toBe("2.1.11.dev1");
    }),
  );

  for (const [marker, message] of [
    ["an exclamation mark", "feat(widget)!: replace the dock"],
    ["a footer", "fix: rename a trait\n\nBREAKING CHANGE: _cells is now _cell_names."],
  ]) {
    it.effect(
      `numbers previews as the next breaking version after a commit marked with ${marker}`,
      Effect.fn(function* () {
        const { git, version, commit } = yield* repository();
        yield* commit("feat!: ship before the release");
        yield* git("tag", "v0.2.6");
        expect(yield* version("preview", yield* commit())).toBe("0.2.7.dev1");
        expect(yield* version("preview", yield* commit(message))).toBe("0.3.0.dev2");
        expect(yield* version("preview", yield* commit())).toBe("0.3.0.dev3");
        yield* git("tag", "v1.4.2");
        expect(yield* version("preview", yield* commit())).toBe("1.4.3.dev1");
        expect(yield* version("preview", yield* commit(message))).toBe("2.0.0.dev2");
      }),
    );
  }

  it.effect(
    "requires a reachable final release before the build commit",
    Effect.fn(function* () {
      const { commit, version } = yield* repository();
      yield* commit();
      const failure = yield* Effect.flip(version("preview", yield* commit()));
      expect(failure.message).toContain("No final release precedes");
    }),
  );
});
