"""Finds personal data and secrets in what the bot logs or reports.

Each test file lists the values that its updates and answers hold, under a name for each. None of
them is in a file name, a function name, or a fixed text, so a leaked one stands out.
"""

import re
from collections.abc import Iterable, Mapping

import httpx
from respx.models import Call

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


def assert_holds_no_backend_call(output: str, calls: Iterable[Call]) -> None:
    """Fail if the output holds a URL, or the body of one of these backend calls."""
    assert not re.search(r"://|/v1/", output), "The output holds a URL"
    bare_output = _without_quoting(output)
    for call in calls:
        for name, sent in (("request", call.request), ("response", call.optional_response)):
            body = sent.content.decode() if sent is not None else ""
            # An empty list says nothing.
            if body not in ("", "[]"):
                assert _without_quoting(body) not in bare_output, f"The output holds a {name} body"


def _without_quoting(text: str) -> str:
    """Leave out what differs between JSON, JSON inside a JSON string, and the `repr` of a dict."""
    return re.sub(r"""[\s\\"']""", "", text)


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
