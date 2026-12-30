"""Compare the shared host examples with a marimo checkout."""

import argparse
import json
from pathlib import Path


def contents(path: Path) -> object:
    text = path.read_text(encoding="utf-8")
    return json.loads(text) if path.suffix == ".json" else text


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("marimo", type=Path)
    upstream = parser.parse_args().marimo / "protocols/host/fixtures"
    fixtures = Path(__file__).parent / "fixtures"
    for path in sorted(fixtures.rglob("*")):
        if path.is_file():
            other = upstream / path.relative_to(fixtures)
            if contents(path) != contents(other):
                raise SystemExit(f"{path} differs from {other}")
