// Release control runs this command in a fresh checkout before installing dependencies.
import { execFileSync } from "node:child_process";

function read(command: string, ...args: Array<string>) {
  return execFileSync(command, args, { encoding: "utf8" }).trim();
}

// The marks changelogithub lists under Breaking Changes in the release notes.
const breakingMarks = [String.raw`--grep=^[a-z]+(\([^)]*\))?!:`, "--grep=^BREAKING CHANGE:"];

function nextVersion(tag: string, breaking: boolean) {
  const [major, minor, patch] = tag.slice(1).split(".").map(BigInt);
  if (!breaking) {
    return `${major}.${minor}.${patch + 1n}`;
  }
  return major === 0n ? `0.${minor + 1n}.0` : `${major + 1n}.0.0`;
}

function version(args: Array<string>) {
  if (args.length === 0) {
    return JSON.stringify({
      version: read(
        "uv",
        "version",
        "--package",
        "marimo-lens",
        "--frozen",
        "--short",
        "--color",
        "never",
      ),
    });
  }
  const [action, value, ...build] = args;
  if (
    action === "set" &&
    args.length === 2 &&
    /^\d+\.\d+\.\d+(?:(?:a\d+)?\.dev\d+)?$/.test(value)
  ) {
    read("uv", "version", "--package", "marimo-lens", "--no-sync", value);
    read("uv", "lock");
    return;
  }
  if (
    action === "preview" &&
    /^[0-9a-f]{40}$/.test(value) &&
    (build.length === 0 || (build.length === 2 && build.every((part) => /^[1-9]\d*$/.test(part))))
  ) {
    // A later tag on the build commit must preserve its preview version.
    const tags = read("git", "tag", "--merged", `${value}^`, "--list", "v*", "--sort=-v:refname");
    const base = tags.split("\n").find((tag) => /^v\d+\.\d+\.\d+$/.test(tag));
    if (!base) {
      throw new Error(`No final release precedes ${value}. Fetch tags and full history.`);
    }
    const range = `${base}..${value}`;
    const breaking = read("git", "log", "-1", "--format=%H", "-E", ...breakingMarks, range) !== "";
    const next = nextVersion(base, breaking);
    if (build.length > 0) {
      const [pull, run] = build;
      return `${next}a${pull}.dev${run}`;
    }
    return `${next}.dev${read("git", "rev-list", "--count", range)}`;
  }
  throw new Error(
    "Usage: node scripts/version.ts [set VERSION | preview COMMIT [PULL_REQUEST RUN]]",
  );
}

if (import.meta.main) {
  const result = version(process.argv.slice(2));
  if (result !== undefined) {
    process.stdout.write(`${result}\n`);
  }
}
