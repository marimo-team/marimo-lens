// The preview job runs this command with write access in a fresh checkout, so it
// and its imports use only Node built-ins.
import { execFileSync } from "node:child_process";
import { mkdtempDisposableSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { artifacts, checksums } from "./artifacts.ts";

function gh(...args: Array<string>) {
  return execFileSync("gh", args, {
    encoding: "utf8",
    maxBuffer: Number.POSITIVE_INFINITY,
    stdio: ["ignore", "pipe", "pipe"],
  }).trim();
}

const assetLines = ".assets[] | [.name, .state, .size] | @tsv";
const previewAsset =
  /^(?:marimo_lens-(\d+\.\d+\.\d+\.dev\d+)(?:-py3-none-any\.whl|\.tar\.gz)|marimo-lens-(\d+\.\d+\.\d+\.dev\d+)-SHA256SUMS)$/;
const newestFirst = new Intl.Collator("en", { numeric: true });

function releaseNotes(
  repo: string,
  commit: string,
  version: string,
  wheelUrl: string,
  server: string,
) {
  return [
    `The newest preview is marimo-lens \`${version}\` from [\`${commit.slice(0, 7)}\`](${server}/${repo}/commit/${commit}).`,
    "Declare the wheel in a notebook and open it with `marimo edit --sandbox`.",
    [
      "```python",
      "# /// script",
      `# dependencies = ["marimo-lens @ ${wheelUrl}"]`,
      "# ///",
      "```",
    ].join("\n"),
    "To install in a uv project, run",
    `\`\`\`console\nuv add "marimo-lens @ ${wheelUrl}"\n\`\`\``,
    "This release keeps the newest 30 builds. Install stable releases with `uv add marimo-lens`. The preview tag stays on its original commit. Verify the source commit for a downloaded wheel with",
    `\`\`\`console\ngh attestation verify ${artifacts(version).wheel} -R ${repo} --signer-workflow ${repo}/.github/workflows/ci.yml\n\`\`\``,
  ].join("\n\n");
}

export function publish(
  directory: string,
  commit: string,
  repo: string,
  server: string,
  github: typeof gh = gh,
) {
  if (!/^[0-9a-f]{40}$/.test(commit) || !repo) {
    throw new Error("Set GH_REPO and supply the 40-character build commit.");
  }
  const wheels = readdirSync(directory).filter((name) => name.endsWith(".whl"));
  const version = /^marimo_lens-(\d+\.\d+\.\d+\.dev\d+)-py3-none-any\.whl$/.exec(
    wheels[0] ?? "",
  )?.[1];
  if (!version || wheels.length !== 1) {
    throw new Error("Expected one marimo-lens preview wheel");
  }
  const { wheel, sdist, manifest } = artifacts(version);
  if (readFileSync(join(directory, manifest), "utf8") !== checksums(directory, version)) {
    throw new Error(`Archive checksums differ from ${manifest}`);
  }

  const list = () =>
    new Map(
      github("release", "view", "preview", "--json", "assets", "--jq", assetLines)
        .split("\n")
        .filter(Boolean)
        .map((line) => {
          const [name, state, size] = line.split("\t");
          return [name, { name, state, size: Number(size) }];
        }),
    );
  const listOrCreate = () => {
    try {
      return list();
    } catch (error) {
      if (!String(error).trimEnd().endsWith("\nrelease not found")) {
        throw error;
      }
      github(
        "release",
        "create",
        "preview",
        "--prerelease",
        "--latest=false",
        "--target",
        commit,
        "--title",
        "Preview builds",
        "--notes",
        "Packages built from main.",
      );
      return list();
    }
  };
  const assets = listOrCreate();
  using temporary = mkdtempDisposableSync(join(tmpdir(), "marimo-lens-preview-"));
  const names = [wheel, sdist, manifest];
  const uploaded = new Set(
    assets
      .values()
      .filter((asset) => asset.state === "uploaded" && asset.size > 0)
      .map((asset) => asset.name),
  );
  for (const name of names.filter((file) => uploaded.has(file))) {
    github("release", "download", "preview", "--pattern", name, "--dir", temporary.path);
    const remote = readFileSync(join(temporary.path, name));
    if (!readFileSync(join(directory, name)).equals(remote)) {
      throw new Error(`Published preview bytes differ: ${name}`);
    }
  }
  if (names.every((name) => uploaded.has(name))) {
    return `Preview ${version} is already published.`;
  }
  const upload = (name: string) => {
    if (uploaded.has(name)) {
      return;
    }
    if (assets.get(name)?.state === "starter") {
      github("release", "delete-asset", "preview", name, "--yes");
    }
    github("release", "upload", "preview", join(directory, name));
    uploaded.add(name);
  };
  upload(wheel);
  upload(sdist);

  const listing = new Set([...assets.keys(), wheel, sdist]);
  const versions = new Set<string>();
  for (const name of listing) {
    const match = previewAsset.exec(name);
    if (match) {
      versions.add(match[1] ?? match[2]);
    }
  }
  const sorted = [...versions].sort((a, b) => newestFirst.compare(b, a));
  // Both archives make a build available even when its announcement needs a retry.
  const available = sorted.filter((candidate) => {
    const files = artifacts(candidate);
    return uploaded.has(files.wheel) && uploaded.has(files.sdist);
  });
  const cutoff = available[29];
  const stale = cutoff ? sorted.slice(sorted.indexOf(cutoff) + 1) : [];
  const wheelUrl = `${server}/${repo}/releases/download/preview/${wheel}`;
  if (available[0] === version) {
    const notes = join(temporary.path, "notes.md");
    writeFileSync(notes, releaseNotes(repo, commit, version, wheelUrl, server));
    github("release", "edit", "preview", "--notes-file", notes);
  }
  if (!stale.includes(version)) {
    const pull = github(
      "api",
      `repos/${repo}/commits/${commit}/pulls`,
      "--jq",
      '[.[] | select(.merged_at != null and .base.ref == "main")][0].number // empty',
    );
    if (pull) {
      const comments = github(
        "api",
        "--paginate",
        `repos/${repo}/issues/${pull}/comments`,
        "--jq",
        ".[].body",
      );
      if (!comments.includes(wheelUrl)) {
        const comment = join(temporary.path, "comment.md");
        writeFileSync(
          comment,
          `marimo-lens \`${version}\` from this pull request is available as a [preview build](${server}/${repo}/releases/tag/preview).\n\n\`\`\`console\nuv add "marimo-lens @ ${wheelUrl}"\n\`\`\`\n`,
        );
        github("pr", "comment", pull, "--body-file", comment);
      }
    }
  }

  // Keep the previous window intact until the announcement succeeds.
  for (const old of stale) {
    for (const name of Object.values(artifacts(old))) {
      if (listing.has(name)) {
        github("release", "delete-asset", "preview", name, "--yes");
      }
    }
  }
  // The manifest is the completion marker for retries.
  if (stale.includes(version)) {
    return `Preview ${version} is outside the newest 30 builds. Its assets were removed.`;
  }
  upload(manifest);
  return `Published ${wheelUrl}`;
}

if (import.meta.main) {
  const [directory, commit, ...rest] = process.argv.slice(2);
  if (!commit || rest.length > 0) {
    throw new Error("Usage: node scripts/preview.ts DIRECTORY COMMIT");
  }
  const server = process.env.GITHUB_SERVER_URL ?? "https://github.com";
  const result = publish(directory, commit, process.env.GH_REPO ?? "", server);
  process.stdout.write(`${result}\n`);
}
