"""Each `Ids` adapter returns new hexadecimal digits of the length asked for."""

from __future__ import annotations

import re

import pytest
from marimo_lens._adapters.ids import SequentialIds, random_ids
from marimo_lens._core.ports import Ids


@pytest.mark.parametrize(
    "ids", [random_ids, SequentialIds()], ids=["random", "sequential"]
)
@pytest.mark.parametrize("length", [12, 16])
def test_ids_never_repeat_digits_of_the_asked_length(ids: Ids, length: int) -> None:
    drawn = [ids(length) for _ in range(500)]

    assert all(re.fullmatch(rf"[0-9a-f]{{{length}}}", digits) for digits in drawn)
    assert len(set(drawn)) == len(drawn)


def test_a_headless_lens_names_its_requests_the_same_way_each_run() -> None:
    from marimo_lens._compose.headless import headless

    def chat_ids() -> list[str]:
        lens = headless((("load", "sales = [1]", "load_sales"),))
        return [lens.open_request("Why one sale?").id for _ in range(2)]

    assert chat_ids() == chat_ids()
