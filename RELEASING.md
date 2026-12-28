# Releases

Request the next patch release with the shared [GitHub CLI command](https://github.com/marimo-team/internal-gh-actions#release-command).

```sh
gh release-control request patch
```

Install the command and its Docker runtime, then authenticate with `gh auth login`.
Use `minor`, `major`, or an explicit stable `X.Y.Z` in place of `patch`.
Review and merge the version and lockfile changes in the release PR.

Tagging requires successful CI for the merge commit and approval from another
release-team member in the protected `release` environment. The annotated
`vX.Y.Z` tag starts publication. Use `gh release-control status` to follow it.

See the [organization release runbook](https://github.com/marimo-team/github-maintenance/blob/main/docs/releases.md)
and [package verification and recovery](development_docs/release.md).
