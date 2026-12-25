"""The table reader must fail on a missing table, or the tests that use it would check nothing."""

import pytest

from tests.harness.tables import read_table


def test_a_table_gives_its_rows_by_column() -> None:
    markdown = """
## Names

Some text.

| Input | Key | Note |
|---|---|---|
| `Flat 3B` | `flat3b` | |
| `!!!` | (empty) | Has `no` letter. |

More text.

## Dates

| Time zone |
|---|
| `Europe/Berlin` |
"""

    assert read_table(markdown, "Names") == [
        {"Input": "Flat 3B", "Key": "flat3b", "Note": ""},
        {"Input": "!!!", "Key": "(empty)", "Note": "Has `no` letter."},
    ]


@pytest.mark.parametrize(
    "markdown",
    [
        "## Dates\n\n| Input |\n|---|\n| `a` |",
        "## Names\n\nNo table.\n\n## Dates\n\n| Input |\n|---|\n| `a` |",
        "## Names\n\n| Input |\n|---|\n\n## Dates",
    ],
    ids=["no section", "no table in the section", "no rows"],
)
def test_a_missing_or_empty_table_fails(markdown: str) -> None:
    with pytest.raises(AssertionError, match="Names"):
        read_table(markdown, "Names")
