"""Reads the Markdown tables that contracts/channel-api.yaml keeps as test cases."""

import re


def read_table(markdown: str, heading: str) -> list[dict[str, str]]:
    """Read the first table under `## heading`, or fail. Each row maps a column to its cell.

    A cell that is only code comes without its backticks. No cell can hold a `|`.
    """
    lines = iter(markdown.splitlines())
    if f"## {heading}" not in lines:
        raise AssertionError(f"There is no section {heading}")
    table: list[list[str]] = []
    for line in lines:
        if line.startswith("|"):
            table.append([_text(cell) for cell in line.strip()[1:-1].split("|")])
        elif table or line.startswith("## "):
            break
    # The header and the line below it come first.
    if len(table) < 3:
        raise AssertionError(f"The section {heading} has no table with rows")
    columns, _, *rows = table
    return [dict(zip(columns, row, strict=True)) for row in rows]


def _text(cell: str) -> str:
    return re.sub(r"\A`([^`]*)`\Z", r"\1", cell.strip())
