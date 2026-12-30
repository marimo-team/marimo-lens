import { createHash } from "node:crypto";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import { expect, it, onTestFinished } from "vite-plus/test";

import { publish } from "./preview.ts";

const commit = "a".repeat(40);
const repo = "marimo-team/marimo-lens";
const server = "https://github.com";

function build(version: string) {
  const wheel = `marimo_lens-${version}-py3-none-any.whl`;
  const sdist = `marimo_lens-${version}.tar.gz`;
  const manifest = `marimo-lens-${version}-SHA256SUMS`;
  const data = (name: string) => `build ${version}: ${name}`;
  const sum = (name: string) =>
    `${createHash("sha256").update(data(name)).digest("hex")}  ${name}\n`;
  return { [wheel]: data(wheel), [sdist]: data(sdist), [manifest]: sum(wheel) + sum(sdist) };
}

function release() {
  const root = mkdtempSync(join(tmpdir(), "marimo-lens-preview-test-"));
  onTestFinished(() => rmSync(root, { force: true, recursive: true }));
  const assets = new Map<string, string>();
  const comments: Array<string> = [];
  const state = { exists: false, target: "", notes: "", fail: "", calls: 0 };
  const github = (...args: Array<string>) => {
    state.calls++;
    const [noun, verb] = args;
    const operation = `${noun} ${verb}`;
    if (operation === state.fail) {
      throw new Error(operation);
    }
    switch (operation) {
      case "release view":
        if (!state.exists) {
          throw new Error("Command failed: gh release view\nrelease not found\n");
        }
        return [...assets]
          .map(([name, bytes]) => [name, bytes ? "uploaded" : "starter", bytes.length].join("\t"))
          .join("\n");
      case "release create":
        state.target = args[args.indexOf("--target") + 1];
        state.exists = true;
        break;
      case "release download":
        writeFileSync(join(args[6], args[4]), assets.get(args[4]) ?? "");
        break;
      case "release upload": {
        const name = basename(args[3]);
        if (assets.has(name)) {
          throw new Error(`Asset already exists: ${name}`);
        }
        assets.set(name, readFileSync(args[3], "utf8"));
        break;
      }
      case "release delete-asset":
        assets.delete(args[3]);
        break;
      case "release edit":
        state.notes = readFileSync(args[4], "utf8");
        break;
      case "api --paginate":
        return comments.join("\n");
      case `api repos/${repo}/commits/${commit}/pulls`:
        return "12";
      case "pr comment":
        comments.push(readFileSync(args[4], "utf8"));
        break;
      default:
        throw new Error(`Unexpected gh command: ${args.join(" ")}`);
    }
    return "";
  };
  const seed = (version: string) => {
    state.exists = true;
    for (const [name, bytes] of Object.entries(build(version))) {
      assets.set(name, bytes);
    }
  };
  const upload = (version: string, damaged = false) => {
    const dist = join(root, version);
    mkdirSync(dist, { recursive: true });
    for (const [name, bytes] of Object.entries(build(version))) {
      writeFileSync(join(dist, name), damaged && name.endsWith(".whl") ? "truncated" : bytes);
    }
    return publish(dist, commit, repo, server, github);
  };
  return { assets, comments, state, upload, seed };
}

it("publishes versioned install links and the CI attestation command", () => {
  const { upload, assets, comments, state } = release();
  upload("0.2.4.dev9");
  const wheel = "marimo_lens-0.2.4.dev9-py3-none-any.whl";
  const url = `${server}/${repo}/releases/download/preview/${wheel}`;
  expect(Object.fromEntries(assets)).toEqual(build("0.2.4.dev9"));
  expect(state.target).toBe(commit);
  expect(state.notes).toContain(`/commit/${commit}`);
  expect(state.notes).toContain(`# dependencies = ["marimo-lens @ ${url}"]`);
  expect(state.notes).toContain(
    `gh attestation verify ${wheel} -R ${repo} --signer-workflow ${repo}/.github/workflows/ci.yml`,
  );
  expect(comments[0]).toContain(`uv add "marimo-lens @ ${url}"`);
  upload("0.2.4.dev9");
  expect(comments).toHaveLength(1);
});

it.each(["release edit", "pr comment"])(
  "finishes an interrupted %s and prunes after the announcement",
  (failure) => {
    const { upload, assets, comments, state, seed } = release();
    for (let i = 1; i <= 30; i++) {
      seed(`0.2.4.dev${i}`);
    }
    state.fail = failure;
    expect(() => upload("0.2.4.dev31")).toThrow(failure);
    expect(assets.has("marimo-lens-0.2.4.dev31-SHA256SUMS")).toBe(false);
    for (const file of Object.keys(build("0.2.4.dev1"))) {
      expect(assets.has(file)).toBe(true);
    }
    state.fail = "";
    upload("0.2.4.dev31");
    expect(assets.size).toBe(90);
    for (const file of Object.keys(build("0.2.4.dev1"))) {
      expect(assets.has(file)).toBe(false);
    }
    expect(comments).toHaveLength(1);
  },
);

it("keeps install links to the newest available archives after an announcement failure", () => {
  const { state, upload } = release();
  state.fail = "pr comment";
  expect(() => upload("0.2.4.dev15")).toThrow("pr comment");
  const newest = state.notes;
  state.fail = "";
  upload("0.2.4.dev9");
  expect(state.notes).toBe(newest);
});

it("replaces starter assets and rejects a retry with different bytes", () => {
  const { assets, seed, upload } = release();
  seed("0.2.4.dev1");
  const wheel = "marimo_lens-0.2.4.dev1-py3-none-any.whl";
  assets.set(wheel, "");
  assets.set("marimo-lens-0.2.4.dev1-SHA256SUMS", "");
  upload("0.2.4.dev1");
  expect(Object.fromEntries(assets)).toEqual(build("0.2.4.dev1"));
  assets.set(wheel, "different");
  expect(() => upload("0.2.4.dev1")).toThrow("Published preview bytes differ");
  expect(assets.get(wheel)).toBe("different");
});

it("prunes old interrupted builds and skips announcements outside the window", () => {
  const { assets, comments, seed, upload } = release();
  for (let i = 2; i < 32; i++) {
    seed(`0.2.4.dev${i}`);
  }
  assets.set("marimo_lens-0.2.3.dev99.tar.gz", "orphan");
  assets.set("marimo_lens-0.2.3.dev99-py3-none-any.whl", "");
  upload("0.2.4.dev1");
  expect(assets.size).toBe(90);
  expect(assets.has("marimo_lens-0.2.3.dev99.tar.gz")).toBe(false);
  expect(comments).toHaveLength(0);
});

it("rejects transfer damage and final releases before contacting GitHub", () => {
  const { upload, state } = release();
  expect(() => upload("0.2.4.dev1", true)).toThrow("Archive checksums differ");
  expect(() => upload("0.2.4")).toThrow("Expected one marimo-lens preview wheel");
  expect(state.calls).toBe(0);
});
