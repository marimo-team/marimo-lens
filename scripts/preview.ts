// The preview jobs run this command with write access in a fresh checkout, so it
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
// Main builds are X.Y.Z.devN, and pull request P builds are X.Y.ZaP.devRUN.
const previewAsset =
  /^marimo[_-]lens-(\d+\.\d+\.\d+(?:a\d+)?\.dev\d+)(?:-py3-none-any\.whl|\.tar\.gz|-SHA256SUMS)$/;
const newestFirst = new Intl.Collator("en", { numeric: true });
const commentMarker = "<!-- marimo-lens-preview -->";

interface Host {
  repo: string;
  server: string;
  github?: typeof gh;
}

function pullRequest(version: string) {
  return /a(\d+)\.dev/.exec(version)?.[1];
}

function listAssets(github: typeof gh) {
  return new Map(
    github("release", "view", "preview", "--json", "assets", "--jq", assetLines)
      .split("\n")
      .filter(Boolean)
      .map((line) => {
        const [name, state, size] = line.split("\t");
        return [name, { name, state, size: Number(size) }];
      }),
  );
}

/** Versions with an asset in `names` that were built from `pull`, or from main without one. */
function builds(names: Iterable<string>, pull: string | undefined) {
  const versions = Array.from(names, (name) => previewAsset.exec(name)?.[1] ?? "");
  return [...new Set(versions)].filter((version) => version && pullRequest(version) === pull);
}

function remove(versions: Array<string>, names: { has(name: string): boolean }, github: typeof gh) {
  for (const name of versions.flatMap((version) => Object.values(artifacts(version)))) {
    if (names.has(name)) {
      github("release", "delete-asset", "preview", name, "--yes");
    }
  }
}

/** The ID of the preview comment on `pull` whose body contains `text`. */
function previewComment(pull: string, text: string, repo: string, github: typeof gh) {
  const select = `.[] | select(.user.login == "github-actions[bot]" and (.body | startswith("${commentMarker}") and contains("${text}"))) | .id`;
  const comments = `repos/${repo}/issues/${pull}/comments`;
  const [id] = github("api", "--paginate", comments, "--jq", select).split("\n");
  return id;
}

function editComment(id: string, body: string, repo: string, github: typeof gh) {
  const comment = `repos/${repo}/issues/comments/${id}`;
  github("api", "--method", "PATCH", comment, "--raw-field", `body=${body}`, "--silent");
}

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

function findAssets(github: typeof gh) {
  try {
    return listAssets(github);
  } catch (error) {
    if (String(error).trimEnd().endsWith("\nrelease not found")) {
      return undefined;
    }
    throw error;
  }
}

export function publish(directory: string, commit: string, { repo, server, github = gh }: Host) {
  if (!/^[0-9a-f]{40}$/.test(commit) || !repo) {
    throw new Error("Set GH_REPO and supply the 40-character build commit.");
  }
  const wheels = readdirSync(directory).filter((name) => name.endsWith(".whl"));
  const version = previewAsset.exec(wheels[0] ?? "")?.[1];
  if (!version || wheels.length !== 1) {
    throw new Error("Expected one marimo-lens preview wheel");
  }
  const { wheel, sdist, manifest } = artifacts(version);
  if (readFileSync(join(directory, manifest), "utf8") !== checksums(directory, version)) {
    throw new Error(`Archive checksums differ from ${manifest}`);
  }

  const pull = pullRequest(version);
  if (pull) {
    // The pull request can move or close while this job waits for its turn.
    const head = 'select(.state == "open") | .head.sha';
    if (github("api", `repos/${repo}/pulls/${pull}`, "--jq", head) !== commit) {
      return `Pull request ${pull} is closed or has a newer head than ${commit}.`;
    }
  }
  const release = findAssets(github);
  if (!release) {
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
  }
  const assets = release ?? listAssets(github);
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
  // A force push can lower the version a pull request counts toward, so its
  // builds sort by CI run.
  const order = (build: string) => (pull ? build.slice(build.indexOf(".dev")) : build);
  const sorted = builds(listing, pull).sort((a, b) => newestFirst.compare(order(b), order(a)));
  // Both archives make a build available even when its announcement needs a retry.
  const available = sorted.filter((candidate) => {
    const files = artifacts(candidate);
    return uploaded.has(files.wheel) && uploaded.has(files.sdist);
  });
  const cutoff = available[pull ? 0 : 29];
  const stale = cutoff ? sorted.slice(sorted.indexOf(cutoff) + 1) : [];
  const wheelUrl = `${server}/${repo}/releases/download/preview/${wheel}`;
  if (!pull && available[0] === version) {
    const notes = join(temporary.path, "notes.md");
    writeFileSync(notes, releaseNotes(repo, commit, version, wheelUrl, server));
    github("release", "edit", "preview", "--notes-file", notes);
  }
  if (!stale.includes(version)) {
    const merged = '[.[] | select(.merged_at != null and .base.ref == "main")][0].number // empty';
    const target = pull ?? github("api", `repos/${repo}/commits/${commit}/pulls`, "--jq", merged);
    if (target) {
      const body = [
        commentMarker,
        `marimo-lens \`${version}\` from [\`${commit.slice(0, 7)}\`](${server}/${repo}/commit/${commit}) is available as a [preview build](${server}/${repo}/releases/tag/preview).`,
        `\`\`\`console\nuv add "marimo-lens @ ${wheelUrl}"\n\`\`\``,
        ...(pull
          ? ["Each push replaces this preview. It expires after the pull request closes."]
          : []),
      ].join("\n\n");
      const id = previewComment(target, "", repo, github);
      if (id) {
        editComment(id, body, repo, github);
      } else {
        github("pr", "comment", target, "--body", body);
      }
    }
  }

  // Keep the previous window intact until the announcement succeeds.
  remove(stale, listing, github);
  // The manifest is the completion marker for retries.
  if (stale.includes(version)) {
    return `Newer builds replaced preview ${version}. Its assets were removed.`;
  }
  upload(manifest);
  return `Published ${wheelUrl}`;
}

/** Removes the builds of closed pull requests. */
export function expire({ repo, github = gh }: Host) {
  const assets = findAssets(github) ?? new Map<string, unknown>();
  const versions = Array.from(assets.keys(), (name) => previewAsset.exec(name)?.[1] ?? "");
  const pulls = new Set(versions.map(pullRequest).filter((pull) => pull !== undefined));
  const closed = [...pulls].filter(
    (pull) => github("api", `repos/${repo}/pulls/${pull}`, "--jq", ".state") === "closed",
  );
  for (const pull of closed) {
    // The build of the merged commit can take over the comment first.
    const id = previewComment(pull, `a${pull}.dev`, repo, github);
    if (id) {
      const body = `${commentMarker}\n\nThe preview for this pull request has expired.`;
      editComment(id, body, repo, github);
    }
    remove(builds(assets.keys(), pull), assets, github);
  }
  return `Expired the previews of ${closed.length} closed pull requests.`;
}

function command([action, ...args]: Array<string>, host: Host) {
  if (action === "publish" && args.length === 2) {
    return publish(args[0], args[1], host);
  }
  if (action === "expire" && args.length === 0) {
    return expire(host);
  }
  throw new Error("Usage: node scripts/preview.ts publish DIRECTORY COMMIT | expire");
}

if (import.meta.main) {
  const result = command(process.argv.slice(2), {
    repo: process.env.GH_REPO ?? "",
    server: process.env.GITHUB_SERVER_URL ?? "https://github.com",
  });
  process.stdout.write(`${result}\n`);
}
