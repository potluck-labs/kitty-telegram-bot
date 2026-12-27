"""Finds personal data and secrets in what the bot logs or reports.

Each test file lists the values that its updates and answers hold, under a name for each. None of
them is in a file name, a function name, or a fixed text, so a leaked one stands out.
"""

from collections.abc import Mapping

import httpx

from tests.harness.error_tracker import FakeSentry
from tests.harness.logs import LogOutput

# Zelda sends the updates of these tests (see updates.py).
ZELDAS_VALUES = {
    "Telegram id": "7345550199",
    "Username": "zelda_porto",
    "first name": "Zeldamina",
}


def private_values_in(text: str, private_values: Mapping[str, str]) -> set[str]:
    """Name the private values that a text holds, in capitals or not."""
    return {name for name, value in private_values.items() if value.casefold() in text.casefold()}


def assert_holds_no_private_value(output: str, private_values: Mapping[str, str]) -> None:
    found = sorted(private_values_in(output, private_values))
    # pytest shortens a long diff, so the message names every value itself.
    assert not found, f"The output holds {found}"


def assert_refused_message_leaks_nothing(
    logs: LogOutput, sentry: FakeSentry, private_values: Mapping[str, str]
) -> None:
    """Check the one crash of a bot whose message Telegram refused, in the logs and the report."""
    [crash] = [line for line in logs.lines() if line["level"] == "ERROR"]
    assert crash["exception"][0]["type"] == "TelegramBadRequest"
    assert_holds_no_private_value(logs.getvalue(), private_values)
    [event] = sentry.events()
    assert event["exception"]["values"][-1]["type"] == "TelegramBadRequest"
    assert_holds_no_private_value(sentry.sent(), private_values)


def fail_to_connect(request: httpx.Request) -> httpx.Response:
    """Fail a request with an error that holds everything in it."""
    raise httpx.ConnectError(
        f"no connection for {request.url} {request.content.decode()}", request=request
    )
