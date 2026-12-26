"""What key a name matches by. The cases are the table in contracts/channel-api.yaml."""

import unicodedata

import pytest

from kitty_bot.match_key import as_one_word, match_key
from tests.harness.contract import document
from tests.harness.tables import read_table

NAME_MATCHING = [
    (row["Input"], "" if row["Key"] == "(empty)" else row["Key"])
    for row in read_table(document()["info"]["description"], "Name matching")
]


@pytest.mark.parametrize(("name", "key"), NAME_MATCHING)
def test_a_name_gets_the_key_in_the_contract(name: str, key: str) -> None:
    assert match_key(name) == key


@pytest.mark.parametrize(
    ("name", "word"),
    [
        ("Credit card", "credit-card"),
        ("Ben N.", "ben-n"),
        ("💰 Savings", "savings"),
        # Typed as it is, `visa:` would be the key of an option.
        ("Visa: gold", "visa-gold"),
        ("Café", "café"),
    ],
)
def test_a_name_can_be_typed_as_one_word(name: str, word: str) -> None:
    assert as_one_word(name) == word


@pytest.mark.parametrize("name", [*(name for name, key in NAME_MATCHING if key), "№ 1", "½ price"])
def test_a_name_as_one_word_keeps_its_key(name: str) -> None:
    assert match_key(as_one_word(name)) == match_key(name)


def test_unicode_is_the_version_the_backend_uses() -> None:
    assert unicodedata.unidata_version == "17.0.0"
