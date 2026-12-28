# Host protocol examples

The Python follower and the TypeScript browser test client replay the
[marimo 0.26.1 examples](https://github.com/marimo-team/marimo/tree/0.26.1/protocols/host/fixtures)
in `fixtures/`. Keep the upstream paths when adding examples.

Run `uv run python tests/host-protocol/check.py ../marimo` with the path to
a marimo checkout. The command compares JSON values and event streams and
reports the first difference. Review changes against the host specification
before updating the fixtures.
