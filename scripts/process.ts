import { Effect, Schema, Stream } from "effect";
import { ChildProcess } from "effect/process";

class CommandError extends Schema.TaggedError<CommandError>()("CommandError", {
  message: Schema.String,
}) {}

export const run = Effect.fn(function* (program: string, args: Array<string>, cwd?: string) {
  return yield* Effect.scoped(
    Effect.gen(function* () {
      const options = { cwd, stdin: "ignore" } as const;
      // On Windows, pnpm is a .cmd file, which only a shell can run.
      const child = yield* process.platform === "win32" && program === "pnpm"
        ? ChildProcess.make([program, ...args].join(" "), { ...options, shell: true })
        : ChildProcess.make(program, args, options);
      const [stdout, stderr, status] = yield* Effect.all(
        [
          Stream.mkString(Stream.decodeText(child.stdout)),
          Stream.mkString(Stream.decodeText(child.stderr)),
          child.exitCode,
        ],
        { concurrency: "unbounded" },
      );
      if (status !== 0) {
        return yield* new CommandError({
          message: `${program} ${args.join(" ")} exited ${status}\n${[stdout, stderr].filter(Boolean).join("\n").trim()}`,
        });
      }
      return stdout.trim();
    }),
  );
});
