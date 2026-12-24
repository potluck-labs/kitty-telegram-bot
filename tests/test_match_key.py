"""What key a name matches by. The cases are the table in contracts/channel-api.yaml."""

import unicodedata

import pytest

from kitty_bot.match_key import match_key
from tests.harness.contract import document
from tests.harness.tables import read_table

NAME_MATCHING = [
    (row["Input"], "" if row["Key"] == "(empty)" else row["Key"])
    for row in read_table(document()["info"]["description"], "Name matching")
]


@pytest.mark.parametrize(("name", "key"), NAME_MATCHING)
def test_a_name_gets_the_key_in_the_contract(name: str, key: str) -> None:
    assert match_key(name) == key


def test_unicode_is_the_version_the_backend_uses() -> None:
    assert unicodedata.unidata_version == "17.0.0"
