"""The Log rule. Every log line is JSON, and none of them holds personal data.

The first tests check single lines. The others send Zelda's commands as whole updates, through the
real backend client, and look for her values in everything that the bot logs.
"""

import json
import logging
import re
import warnings
from collections.abc import Callable, Iterator
from typing import NamedTuple

import httpx
import pytest
import respx
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import Message, Update

from kitty_bot.backend import HttpBackendClient
from kitty_bot.dispatcher import build_dispatcher
from tests.harness.backend import (
    ANAS_FLAT_MEMBER_ID,
    BACKEND_URL,
    BENS_FLAT_MEMBER_ID,
    CHANGED_TIME_ZONE,
    FLAT_GROUP,
    FLAT_GROUP_ID,
    account,
    answer,
    category,
    created_account,
    created_group,
    created_transaction,
    directory,
    expense,
    income,
    invite_code,
    link_code,
    new_group,
    problem,
    transfer,
    untracked_money,
)
from tests.harness.commands import parse_command
from tests.harness.contract import check_request, check_response
from tests.harness.error_tracker import FakeSentry, run_until_crash
from tests.harness.logs import LogOutput
from tests.harness.private_values import (
    ZELDAS_VALUES,
    assert_holds_no_private_value,
    assert_refused_message_leaks_nothing,
    private_values_in,
)
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import ZELDA, ZELDA_ID, ZELDAS_CHAT, message


def test_a_line_from_the_bot_is_json_with_its_fields(logs: LogOutput) -> None:
    logging.getLogger("kitty_bot.x").info("checked %d", 3, extra={"backend_version": "1.2.0"})

    [line] = logs.lines()
    assert line["level"] == "INFO"
    assert line["logger"] == "kitty_bot.x"
    assert line["message"] == "checked 3"
    assert line["backend_version"] == "1.2.0"
    assert line["time"].endswith("+00:00")


def test_an_exception_is_logged_without_its_message(logs: LogOutput) -> None:
    try:
        try:
            raise KeyError("ana_berlin")
        except KeyError as cause:
            raise RuntimeError("flood control in chat 5550001") from cause
    except RuntimeError:
        logging.getLogger("kitty_bot.x").exception("the send failed")

    [line] = logs.lines()
    assert [error["type"] for error in line["exception"]] == ["RuntimeError", "KeyError"]
    assert "test_logs.py" in line["exception"][0]["frames"][-1]
    assert "5550001" not in logs.getvalue()
    assert "ana_berlin" not in logs.getvalue()


def test_a_library_line_keeps_its_template_and_loses_its_values(logs: LogOutput) -> None:
    logging.getLogger("aiogram.dispatcher").error("Failed to fetch updates - %s", "chat 5550001")

    [line] = logs.lines()
    assert line["message"] == "Failed to fetch updates - %s"


def test_a_library_line_with_no_template_is_withheld(logs: LogOutput) -> None:
    logging.getLogger("asyncio").error("Task failed: chat 5550001")

    [line] = logs.lines()
    assert line["logger"] == "asyncio"
    assert "5550001" not in logs.getvalue()


def test_library_info_lines_are_off(logs: LogOutput) -> None:
    logging.getLogger("aiogram.event").info("Update id=%s is handled", 1)

    assert logs.getvalue() == ""


def test_a_python_warning_is_one_json_line(logs: LogOutput) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("always")
        logging.captureWarnings(True)
        warnings.warn("about chat 5550001", stacklevel=1)

    [line] = logs.lines()
    assert line["level"] == "WARNING"
    assert "5550001" not in logs.getvalue()


SOCK = account("Sparstrumpf", 0, is_default=True)
TIN = account("Keksdose", 0)
MILL = FLAT_GROUP | {
    "name": "Windmuehle",
    "members": [
        {
            "id": ANAS_FLAT_MEMBER_ID,
            "name": "Zeldamina",
            "username": "zelda_porto",
            "is_me": True,
            "is_placeholder": False,
        },
        {
            "id": BENS_FLAT_MEMBER_ID,
            "name": "Bramantius",
            "username": "bram_utrecht",
            "is_me": False,
            "is_placeholder": False,
        },
    ],
    "categories": [category("Knoblauch")],
}


INVITE_CODE_PATH = f"/v1/groups/{FLAT_GROUP_ID}/invite-code"
INVITE_CODE = "Qz4_geheim-Einladung"
LINK_CODE_PATH = f"/v1/groups/{FLAT_GROUP_ID}/chat-link-codes"
LINK_CODE = "Rv8_geheim-Kupplung"


class Command(NamedTuple):
    text: str
    # The operation that makes the change, and its answer when it works.
    operation: str
    done: httpx.Response


COMMANDS = {
    "/account new": Command(
        "/account new Honigtopf -72640.58",
        "createAccount",
        created_account(account("Honigtopf", -7264058)),
    ),
    "/group new": Command(
        "/group new Bootstour", "createGroup", created_group(new_group("Bootstour"))
    ),
    "/group link": Command("/group link in:windmuehle", "createChatLinkCode", link_code(LINK_CODE)),
    "/timezone": Command("/timezone reykjavik", "setTimeZone", CHANGED_TIME_ZONE),
    "/expense": Command(
        "/expense 83914.27 knoblauch in:windmuehle split:me at:Quarkhaus from:sparstrumpf"
        " note:geheimer dip",
        "createTransaction",
        created_transaction(
            expense("Knoblauch", SOCK, amount=8391427, merchant="Quarkhaus", note="geheimer dip")
        ),
    ),
    "/income": Command(
        "/income 61358.92 sparstrumpf note:flohmarkt",
        "createTransaction",
        created_transaction(income(SOCK, amount=6135892, note="flohmarkt")),
    ),
    "/transfer": Command(
        "/transfer 94827.35 sparstrumpf keksdose note:notgroschen",
        "createTransaction",
        created_transaction(transfer(SOCK, TIN, amount=9482735, note="notgroschen")),
    ),
}

# The bot sends no request for these until milestone 4. Then they belong in `COMMANDS` again.
SHARED_EXPENSES = {
    "/expense with exact amounts": Command(
        "/expense 83914.27 knoblauch split:@zelda_porto=50000.11,@bram_utrecht=33914.16",
        "createTransaction",
        created_transaction(expense("Knoblauch", SOCK, amount=8391427)),
    ),
    "/expense with percentages": Command(
        "/expense 83914.27 knoblauch by:me split:zeldamina=61%,bramantius=39%",
        "createTransaction",
        created_transaction(expense("Knoblauch", SOCK, amount=8391427)),
    ),
}
ALL_COMMANDS = COMMANDS | SHARED_EXPENSES

# What no log line may hold. An amount in cents has 7 digits, so the 6 digits of the microseconds
# in the time of a line can't look like one.
PRIVATE_VALUES = {
    **ZELDAS_VALUES,
    "Username of the other Member": "bram_utrecht",
    "first name of the other Member": "Bramantius",
    "Group": "Windmuehle",
    "Category": "Knoblauch",
    "new Account": "Honigtopf",
    "new Group": "Bootstour",
    "Invite code": INVITE_CODE,
    "Link code": LINK_CODE,
    "Account": "Sparstrumpf",
    "other Account": "Keksdose",
    "Merchant": "Quarkhaus",
    "Note of the Expense": "geheimer dip",
    "Note of the Income": "flohmarkt",
    "Note of the Transfer": "notgroschen",
    "zone": "Reykjavik",
    "opening balance as typed": "72640.58",
    "opening balance in cents": "7264058",
    "Expense as typed": "83914.27",
    "Expense in cents": "8391427",
    "exact amount as typed": "50000.11",
    "exact amount in cents": "5000011",
    "other exact amount as typed": "33914.16",
    "other exact amount in cents": "3391416",
    "percentage": "61%",
    "other percentage": "39%",
    "Income as typed": "61358.92",
    "Income in cents": "6135892",
    "Transfer as typed": "94827.35",
    "Transfer in cents": "9482735",
} | {f"text of {name}": command.text for name, command in ALL_COMMANDS.items()}


@pytest.fixture
def backend_api() -> Iterator[respx.MockRouter]:
    """The HTTP API of a backend that knows Zelda. The test sets the answers to its changes."""
    known = directory(SOCK, TIN, untracked_money(0), more_groups=[MILL])
    check_response("getDirectory", known)
    with respx.mock(base_url=BACKEND_URL, assert_all_called=False) as router:
        router.get("/health").mock(return_value=answer(200))
        router.get("/v1/me/directory").mock(return_value=known)
        router.get(INVITE_CODE_PATH).mock(return_value=invite_code(INVITE_CODE))
        # Only the second write of `/group new` has this key.
        router.post(LINK_CODE_PATH, headers={"Idempotency-Key": f"tg:{ZELDA_ID}:7:link"}).mock(
            return_value=link_code(LINK_CODE)
        )
        yield router


def update_of(command: Command) -> dict[str, object]:
    return {"update_id": 1, "message": message(ZELDA, ZELDAS_CHAT, command.text)}


def refuse(command: Command) -> httpx.Response:
    # Every change can get this code, and every command logs a warning about it.
    refusal = problem(422, "idempotency_key_reused", detail=f"no: {command.text}")
    check_response(command.operation, refusal)
    return refusal


def fail_to_connect(command: Command) -> httpx.Response:
    raise httpx.ConnectError(f"no connection for {command.text}")


def answer_outside_the_contract(command: Command) -> httpx.Response:
    # The answer to `setTimeZone` has no body, so there only another status is wrong.
    status = command.done.status_code if command.done.content else 200
    return httpx.Response(status, json={"you_sent": command.text})


@pytest.mark.parametrize(
    ("answer_to", "warnings_of_each"),
    [
        pytest.param(lambda command: command.done, [], id="recorded"),
        pytest.param(refuse, ["A command failed"], id="refusal without its own reply"),
        pytest.param(fail_to_connect, ["A command failed"], id="failed call"),
        pytest.param(answer_outside_the_contract, ["A command failed"], id="unreadable answer"),
    ],
)
async def test_no_log_line_about_recording_holds_a_private_value(
    answer_to: Callable[[Command], httpx.Response],
    warnings_of_each: list[str],
    backend_api: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    logs: LogOutput,
) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)
    handled: list[str] = []

    for command in COMMANDS.values():
        change = backend_api.route(method__in=["POST", "PUT"]).mock(
            side_effect=lambda _, command=command: answer_to(command)
        )
        update = update_of(command)
        await dispatcher.feed_update(bot, Update.model_validate(update))
        request = change.calls.last.request
        check_request(command.operation, request)
        handled += [json.dumps(update), request.content.decode()]
    for command in SHARED_EXPENSES.values():
        update = update_of(command)
        await dispatcher.feed_update(bot, Update.model_validate(update))
        # There is no request, so the draft shows the amounts in cents.
        draft = parse_command(command.text)
        assert draft is not None
        handled += [json.dumps(update), draft.model_dump_json()]

    # The bot had every value in its hands, and it reached the code that logs. The two codes come
    # only in an answer of the backend.
    assert private_values_in("\n".join(handled), PRIVATE_VALUES) == (
        set(PRIVATE_VALUES) - {"Invite code", "Link code"}
    )
    assert logs.messages("WARNING") == warnings_of_each * len(COMMANDS)
    assert_holds_no_private_value(logs.getvalue(), PRIVATE_VALUES)


@pytest.mark.parametrize(
    "response",
    [
        pytest.param(answer(200, {"code": f"{INVITE_CODE}!"}), id="a code outside the contract"),
        pytest.param(answer(404, {"you_sent": INVITE_CODE}), id="an unreadable refusal"),
    ],
)
async def test_no_log_line_about_an_invite_code_that_does_not_load_holds_it(
    response: httpx.Response,
    backend_api: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    logs: LogOutput,
) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))
    command = COMMANDS["/group new"]
    backend_api.post("/v1/groups").mock(return_value=command.done)
    code = backend_api.get(INVITE_CODE_PATH).mock(return_value=response)
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)

    await dispatcher.feed_update(bot, Update.model_validate(update_of(command)))

    assert code.called
    assert logs.messages("WARNING") == ["The Invite code of a new Group didn't load"]
    assert_holds_no_private_value(logs.getvalue(), PRIVATE_VALUES)


@pytest.mark.parametrize(
    "response",
    [
        pytest.param(answer(201, {"code": f"{LINK_CODE}!"}), id="a code outside the contract"),
        pytest.param(answer(404, {"you_sent": LINK_CODE}), id="an unreadable refusal"),
    ],
)
@pytest.mark.parametrize(
    ("name", "warning"),
    [
        ("/group new", "The Link code of a new Group didn't load"),
        ("/group link", "A command failed"),
    ],
)
async def test_no_log_line_about_a_link_code_that_does_not_load_holds_it(
    name: str,
    warning: str,
    response: httpx.Response,
    backend_api: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    logs: LogOutput,
) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))
    backend_api.post("/v1/groups").mock(return_value=COMMANDS["/group new"].done)
    # `/group new` and `/group link` make the code with different keys.
    for key in (f"tg:{ZELDA_ID}:7:link", f"tg:{ZELDA_ID}:7"):
        headers = {"Idempotency-Key": key}
        backend_api.post(LINK_CODE_PATH, headers=headers).mock(return_value=response)
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)

    await dispatcher.feed_update(bot, Update.model_validate(update_of(COMMANDS[name])))

    assert logs.messages("WARNING") == [warning]
    assert_holds_no_private_value(logs.getvalue(), PRIVATE_VALUES)


@pytest.mark.parametrize("command", ALL_COMMANDS.values(), ids=ALL_COMMANDS)
async def test_a_crash_after_a_command_leaves_private_values_out_of_the_logs_and_the_report(
    command: Command,
    backend_api: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    sentry: FakeSentry,
    logs: LogOutput,
) -> None:
    backend_api.route(method__in=["POST", "PUT"]).mock(return_value=command.done)
    # The exception holds the call that failed, and the text of that call is the receipt.
    telegram.refuse(SendMessage, f"Bad Request: can't answer {command.text}")
    telegram.deliver(Update.model_validate(update_of(command)))
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)

    await run_until_crash(bot, dispatcher, http_backend, sentry)

    assert_refused_message_leaks_nothing(logs, sentry, PRIVATE_VALUES)


@pytest.mark.parametrize("name", PRIVATE_VALUES)
def test_the_check_fails_when_a_log_line_holds_a_private_value(name: str, logs: LogOutput) -> None:
    logging.getLogger("kitty_bot.x").info("recorded %s", PRIVATE_VALUES[name])

    with pytest.raises(AssertionError, match=re.escape(repr(name))):
        assert_holds_no_private_value(logs.getvalue(), PRIVATE_VALUES)
