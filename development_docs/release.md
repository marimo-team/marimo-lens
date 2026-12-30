# Release

Work through the [release checklist](#release-checklist), then
[request a release](../RELEASING.md) to publish a stable version. The
`release.yml` workflow validates that the annotated tag matches the package
version and points to a commit on `main`. It runs `vp run package`, uploads
the wheel and source distribution, and signs their [GitHub build provenance](https://docs.github.com/en/actions/security-for-github-actions/using-artifact-attestations).

The `publish` job uses [PyPI Trusted Publishing](https://docs.pypi.org/trusted-publishers/)
in the `pypi` environment. The `verify` job waits up to three minutes for both
files on the public index, installs the exact version in an isolated environment,
and runs the installed-package smoke check. The `changelog` job writes the
release notes with a read-only token, and `release-notes` publishes that file.

Jobs that can sign, publish, tag, or write to the repository install no
packages. They take built files from the artifacts of earlier jobs, and the
scripts they run import only Node built-ins.

To finish a partial publication, rerun the failed jobs of the tag's release run.
The publisher checks existing files against PyPI before uploading the remaining archive.

```sh
gh run list --workflow release.yml --limit 5
gh run rerun RUN_ID --failed
```

## Release checklist

1. Before the first tag that `release.yml` publishes, a PyPI owner of
   `marimo-lens` adds a GitHub publisher in the project's
   [publishing settings](https://pypi.org/manage/project/marimo-lens/settings/publishing/).
   PyPI matches the workflow by file name, and releases through 0.2.6 came from
   `publish.yml`. Without this publisher the `publish` job fails after the tag
   exists.

   | Field            | Value         |
   | ---------------- | ------------- |
   | Owner            | `marimo-team` |
   | Repository name  | `marimo-lens` |
   | Workflow name    | `release.yml` |
   | Environment name | `pypi`        |

   Keep the `publish.yml` publisher until `release.yml` has published a version,
   then remove it.

2. Request the version that the newest preview counts toward. Previews sort by
   version. If a breaking change ships as a patch, later previews sort below the
   earlier ones, and the preview release keeps linking to an old build.

## Rolling previews

CI builds a preview on each push to `main`. Its version is `X.Y.(Z+1).devN`
for the highest final `vX.Y.Z` tag reachable from the commit's parent. `N` is
the commit count since that tag. Once a commit since the tag is marked breaking,
with `!` before the colon or a `BREAKING CHANGE:` line, previews count toward the
next minor version, or the next major version from 1.0 on.

After `required` passes, the `attest-preview` job signs the wheel, source
distribution, and checksum manifest that the `package` job built. The `preview`
job then runs `scripts/preview.ts`, which uploads the versioned assets to the
[rolling preview release](https://github.com/marimo-team/marimo-lens/releases/tag/preview)
and posts the install command on the merged PR. That job can write to the
repository, so the script imports only Node built-ins and the job installs no
packages. The release notes link to the newest available build. Use that wheel
URL in notebook script metadata or run `uv add "marimo-lens @ WHEEL_URL"`.

Verify a downloaded wheel with the [GitHub CLI](https://cli.github.com/manual/gh_attestation_verify).
The certificate's source digest identifies the packaged commit.

```sh
gh attestation verify WHEEL_FILE -R marimo-team/marimo-lens \
  --signer-workflow marimo-team/marimo-lens/.github/workflows/ci.yml
```

The prerelease keeps the newest 30 builds. A retry verifies existing bytes,
replaces empty starter assets, and finishes the announcement before pruning.
The checksum manifest uploads last and marks a completed publication.
