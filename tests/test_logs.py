"""The Log rule. Every log line is JSON, and none of them holds personal data.

The first tests check single lines. The others send Zelda's commands as whole updates, through the
real backend client, and look for her values in everything that the bot logs. The last ones do the
same for Groups and shared money, with the crash reports too: a flow in a group chat, a tap on a
button, a pull of Notifications, or a failed call belongs there.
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
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramMigrateToChat,
    TelegramRetryAfter,
)
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage
from aiogram.types import Message, Update
from respx.models import Call

from kitty_bot.backend import HttpBackendClient
from kitty_bot.dispatcher import build_dispatcher
from kitty_bot.error_tracker import start_error_tracker
from tests.harness.backend import (
    ACKED,
    ANAS_FLAT_MEMBER_ID,
    BACKEND_URL,
    BENS_FLAT_MEMBER_ID,
    CHANGED_TIME_ZONE,
    CREATED_USER,
    DELETED_TRANSACTION,
    FLAT_GROUP,
    FLAT_GROUP_ID,
    UNLINKED_CHAT,
    account,
    accounts,
    answer,
    balance_line,
    balances,
    category,
    chat_link,
    chat_linked,
    chat_unlinked,
    created_account,
    created_group,
    created_transaction,
    directory,
    expense,
    group,
    group_member,
    income,
    invite_code,
    joined,
    leased,
    link_code,
    linked_chat,
    loan,
    member_joined,
    new_group,
    placeholder_id,
    problem,
    read_transaction,
    settlement,
    shared_expense,
    transaction_deleted,
    transaction_edited,
    transaction_recorded,
    transfer,
    untracked_money,
    untracked_money_added,
)
from tests.harness.contract import check_request, check_response
from tests.harness.edits import CHANGED_SINCE, COPY_THIS
from tests.harness.error_tracker import EU_DSN, FakeSentry, run_until_crash
from tests.harness.logs import LogOutput
from tests.harness.private_values import (
    ZELDAS_VALUES,
    assert_holds_no_backend_call,
    assert_holds_no_private_value,
    assert_refused_message_leaks_nothing,
    fail_to_connect,
    private_values_in,
)
from tests.harness.receipts import short_id_of
from tests.harness.running import running_bot
from tests.harness.telegram import FakeTelegram
from tests.harness.time import TimeByHand, let_the_bot_act
from tests.harness.updates import (
    GROUP_ANONYMOUS_BOT,
    KITTY,
    MENTIONED_ID,
    ZELDA,
    ZELDA_ID,
    ZELDAS_CHAT,
    bot_added,
    bot_removed,
    message,
    service_message,
    tap,
)


def test_a_line_from_the_bot_is_json_with_its_fields(logs: LogOutput) -> None:
    logging.getLogger("kitty_bot.x").info("checked %d", 3, extra={"backend_version": "1.3.0"})

    [line] = logs.lines()
    assert line["level"] == "INFO"
    assert line["logger"] == "kitty_bot.x"
    assert line["message"] == "checked 3"
    assert line["backend_version"] == "1.3.0"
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
PLACEHOLDER_ID = placeholder_id("Waldemarius")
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
        {
            "id": PLACEHOLDER_ID,
            "name": "Waldemarius",
            "username": None,
            "is_me": False,
            "is_placeholder": True,
        },
    ],
    "categories": [category("Knoblauch")],
}


INVITE_CODE_PATH = f"/v1/groups/{FLAT_GROUP_ID}/invite-code"
INVITE_CODE = "Qz4_geheim-Einladung"
LINK_CODE_PATH = f"/v1/groups/{FLAT_GROUP_ID}/chat-link-codes"
LINK_CODE = "Rv8_geheim-Kupplung"
GROUP_PATH = f"/v1/groups/{FLAT_GROUP_ID}"
ZELDAS_GROUP_CHAT = {"id": -1007346660288, "type": "supergroup", "title": "Tulpenplatz"}
WITH_CHAT_ID = f"/v1/chats/{ZELDAS_GROUP_CHAT['id']}"

# The methods of the operations that change something.
CHANGES = ["POST", "PUT", "PATCH", "DELETE"]


class Command(NamedTuple):
    text: str
    # The operation that makes the change, and its answer when it works.
    operation: str
    done: httpx.Response
    # The names in the text that are a tap-to-mention.
    mentions: tuple[str, ...] = ()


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
    "/group unlink": Command("/group unlink in:windmuehle", "unlinkChat", UNLINKED_CHAT),
    "/member add": Command(
        "/member add Ottokarinus in:windmuehle",
        "addPlaceholderMember",
        answer(201, group_member(PLACEHOLDER_ID, "Ottokarinus", is_placeholder=True)),
    ),
    "/member rename": Command(
        "/member rename waldemarius Kunigundula in:windmuehle",
        "renameMember",
        answer(200, group_member(PLACEHOLDER_ID, "Kunigundula", is_placeholder=True)),
    ),
    "/member rename with a tap-to-mention": Command(
        "/member rename Waldemarius Kunigundula in:windmuehle",
        "renameMember",
        answer(200, group_member(PLACEHOLDER_ID, "Kunigundula", is_placeholder=True)),
        mentions=("Waldemarius",),
    ),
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
    "/expense with exact amounts": Command(
        "/expense 83914.27 knoblauch split:@zelda_porto=50000.11,@bram_utrecht=33914.16",
        "createTransaction",
        created_transaction(
            shared_expense(
                "Knoblauch",
                {"Zeldamina": 5000011, "Bramantius": 3391416},
                payer="Zeldamina",
                paid_from=SOCK,
                group_name="Windmuehle",
            )
        ),
    ),
    "/expense with percentages": Command(
        "/expense 83914.27 knoblauch by:waldemarius split:zeldamina=61%,bramantius=39%",
        "createTransaction",
        created_transaction(
            shared_expense(
                "Knoblauch",
                {"Zeldamina": 5118770, "Bramantius": 3272657},
                payer="Waldemarius",
                group_name="Windmuehle",
            )
        ),
    ),
    "/loan": Command(
        "/loan 27381.64 waldemarius from:keksdose in:windmuehle note:kaution",
        "createTransaction",
        created_transaction(
            loan(
                "Zeldamina",
                "Waldemarius",
                amount=2738164,
                own_account=TIN,
                group_name="Windmuehle",
                note="kaution",
            )
        ),
    ),
    "/settle": Command(
        "/settle 45192.73 waldemarius shared from:keksdose in:windmuehle note:schulden",
        "createTransaction",
        created_transaction(
            settlement(
                "Zeldamina",
                "Waldemarius",
                amount=4519273,
                own_account=TIN,
                group_name="Windmuehle",
                note="schulden",
            )
        ),
    ),
}

# What `getGroup` answers about `MILL`.
MILL_WITH_CHAT = group(
    "Windmuehle",
    placeholders=["Waldemarius"],
    chat_title="Tulpenplatz",
    chat_id=str(ZELDAS_GROUP_CHAT["id"]),
)

# What no log line may hold. An amount in cents has 7 digits, so the 6 digits of the microseconds
# in the time of a line can't look like one.
PRIVATE_VALUES = {
    **ZELDAS_VALUES,
    "Username of the other Member": "bram_utrecht",
    "first name of the other Member": "Bramantius",
    "Placeholder Member": "Waldemarius",
    "Telegram id in the tap-to-mention": str(MENTIONED_ID),
    "new Placeholder Member": "Ottokarinus",
    "new name of the Placeholder Member": "Kunigundula",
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
    "Note of the Loan": "kaution",
    "Note of the Settlement": "schulden",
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
    "Loan as typed": "27381.64",
    "Loan in cents": "2738164",
    "Settlement as typed": "45192.73",
    "Settlement in cents": "4519273",
} | {f"text of {name}": command.text for name, command in COMMANDS.items()}


@pytest.fixture
def backend_api() -> Iterator[respx.MockRouter]:
    """The HTTP API of a backend that knows Zelda. The test sets the answers to its changes."""
    known = directory(SOCK, TIN, untracked_money(0), more_groups=[MILL])
    check_response("getDirectory", known)
    with respx.mock(base_url=BACKEND_URL, assert_all_called=False) as router:
        router.get("/health").mock(return_value=answer(200))
        router.get("/v1/me/directory").mock(return_value=known)
        router.get(INVITE_CODE_PATH).mock(return_value=invite_code(INVITE_CODE))
        router.get(GROUP_PATH).mock(return_value=answer(200, MILL_WITH_CHAT))
        # Only the second write of `/group new` has this key.
        router.post(LINK_CODE_PATH, headers={"Idempotency-Key": f"tg:{ZELDA_ID}:7:link"}).mock(
            return_value=link_code(LINK_CODE)
        )
        yield router


def update_of(command: Command) -> dict[str, object]:
    return {"update_id": 1, "message": message(ZELDA, ZELDAS_CHAT, command.text, command.mentions)}


def refuse(command: Command) -> httpx.Response:
    # Every change can get this code, and every command logs a warning about it.
    refusal = problem(422, "idempotency_key_reused", detail=f"no: {command.text}")
    check_response(command.operation, refusal)
    return refusal


def lose_connection(command: Command) -> httpx.Response:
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
        pytest.param(lose_connection, ["A command failed"], id="failed call"),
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
        change = backend_api.route(method__in=CHANGES).mock(
            side_effect=lambda _, command=command: answer_to(command)
        )
        update = update_of(command)
        await dispatcher.feed_update(bot, Update.model_validate(update))
        request = change.calls.last.request
        check_request(command.operation, request)
        handled += [json.dumps(update), request.content.decode()]

    # The bot had every value in its hands, and it reached the code that logs. The two codes come
    # only in an answer of the backend.
    assert private_values_in("\n".join(handled), PRIVATE_VALUES) == (
        set(PRIVATE_VALUES) - {"Invite code", "Link code"}
    )
    assert logs.messages("WARNING") == warnings_of_each * len(COMMANDS)
    # The answers also name the chat of the Group.
    assert_holds_no_private_value(logs.getvalue(), ALL_PRIVATE_VALUES)
    assert_holds_no_backend_call(logs.getvalue(), backend_api.calls)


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


@pytest.mark.parametrize("command", COMMANDS.values(), ids=COMMANDS)
async def test_a_crash_after_a_command_leaves_private_values_out_of_the_logs_and_the_report(
    command: Command,
    backend_api: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    sentry: FakeSentry,
    logs: LogOutput,
) -> None:
    backend_api.route(method__in=CHANGES).mock(return_value=command.done)
    # The exception holds the call that failed, and the text of that call is the receipt.
    telegram.refuse(SendMessage, f"Bad Request: can't answer {command.text}")
    telegram.deliver(Update.model_validate(update_of(command)))
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)

    await run_until_crash(bot, dispatcher, http_backend, sentry)

    assert_refused_message_leaks_nothing(logs, sentry, ALL_PRIVATE_VALUES)
    for output in (logs.getvalue(), sentry.sent()):
        assert_holds_no_backend_call(output, backend_api.calls)


# A new person whose Telegram account has a last name, and the name that they get in the Group. The
# Group, its chat, and the codes are the ones above.
ZELDA_QUILL = ZELDA | {"last_name": "Quillfeather"}
MEMBER_NAME = "Rosalinde"
AGREE_AND_JOIN = f"agree_join:3:{INVITE_CODE}"

START_IN_CHAT = "/start@kitty_test_bot"
JOIN = f"/start {INVITE_CODE}"
LINK_TAP = f"/start@kitty_test_bot {LINK_CODE}"
MEMBER_IN_CHAT = "/member@kitty_test_bot"
UNLINK_IN_CHAT = "/group@kitty_test_bot unlink"
BALANCE_IN_CHAT = "/balance@kitty_test_bot"
# Bramantius is a tap-to-mention here.
EXPENSE_IN_CHAT = (
    "/expense@kitty_test_bot 83914.27 knoblauch at:Quarkhaus"
    " split:me=50000.11,Bramantius=33914.16 from:sparstrumpf note:geheimer dip"
)
LOAN_IN_CHAT = (
    "/loan@kitty_test_bot 83914.27 me by:@bram_utrecht into:sparstrumpf note:geheimer dip"
)
# Waldemarius owes Zelda on one balance, and nobody owes Bramantius.
SETTLE_IN_CHAT = "/settle@kitty_test_bot 83914.27 me by:waldemarius note:geheimer dip"
SETTLE_IN_PRIVATE = "/settle 83914.27 me by:waldemarius in:windmuehle note:geheimer dip"
SETTLE_WITHOUT_DEBT = "/settle@kitty_test_bot 83914.27 @bram_utrecht from:sparstrumpf"

EXPENSE_OF_ZELDA = shared_expense(
    "Knoblauch",
    {"Zeldamina": 5000011, "Bramantius": 3391416},
    payer="Zeldamina",
    paid_from=SOCK,
    group_name="Windmuehle",
    merchant="Quarkhaus",
    note="geheimer dip",
) | {
    # The ids of the Members in the directory, so that the Edit button can name them.
    "payer": {"id": ANAS_FLAT_MEMBER_ID, "name": "Zeldamina"},
    "split": {
        "kind": "exact",
        "shares": [
            {"member_id": ANAS_FLAT_MEMBER_ID, "amount": 5000011},
            {"member_id": BENS_FLAT_MEMBER_ID, "amount": 3391416},
        ],
    },
}
# The same one after an edit, from her other Account.
EDITED_EXPENSE = EXPENSE_OF_ZELDA | {
    "revision": 2,
    "my_account": transfer(TIN, SOCK)["my_account"],
}
COMMAND_TO_COPY = (
    "/expense 83914.27 knoblauch at:Quarkhaus by:@zelda_porto"
    " split:@zelda_porto=50000.11,@bram_utrecht=33914.16 in:windmuehle note:geheimer dip"
)
EDIT_IN_CHAT = "/expense 83914.27 knoblauch at:Quarkhaus from:keksdose note:geheimer dip"
TRANSACTION_PATH = f"/v1/transactions/{EXPENSE_OF_ZELDA['id']}"
# The data of the buttons, which holds the id of that Expense.
DELETE_DATA = "tx:delete:AYkKXayWd0u8zrMCCZqAXQ:1"
YES_DATA = "tx:yes:AYkKXayWd0u8zrMCCZqAXQ:1"
NO_DATA = "tx:no:AYkKXayWd0u8zrMCCZqAXQ:1"
EDIT_DATA = "tx:edit:AYkKXayWd0u8zrMCCZqAXQ:1"
PICK_DATA = "tx:pick:AYkKXayWd0u8zrMCCZqAXQ:1"
# The same Expense while its money is still Untracked money, and the button of her other Account.
UNTRACKED_EXPENSE = EXPENSE_OF_ZELDA | {
    "my_account": transfer(untracked_money(0), SOCK)["my_account"]
}
TIN_DATA = f"a:AYkKXayWd0u8zrMCCZqAXQ:{short_id_of(TIN)}:1"
LOAN_TO_ZELDA = loan(
    "Bramantius",
    "Zeldamina",
    amount=8391427,
    recorded_by="Zeldamina",
    own_account=SOCK,
    group_name="Windmuehle",
    note="geheimer dip",
) | {"borrower": {"id": ANAS_FLAT_MEMBER_ID, "name": "Zeldamina"}}
PAID_BACK_TO_ZELDA = settlement(
    "Waldemarius",
    "Zeldamina",
    amount=8391427,
    recorded_by="Zeldamina",
    own_account=SOCK,
    group_name="Windmuehle",
    note="geheimer dip",
) | {"payee": {"id": ANAS_FLAT_MEMBER_ID, "name": "Zeldamina"}}

GROUP_VALUES = ZELDAS_VALUES | {
    "last name": "Quillfeather",
    "Member": MEMBER_NAME,
    "Placeholder Member": "Waldemarius",
    "new Placeholder Member": "Ottokarinus",
    "new name of the Placeholder Member": "Kunigundula",
    "Group": "Windmuehle",
    "new Group": "Bootstour",
    "chat title": "Tulpenplatz",
    "chat id": "1007346660288",
    "old chat id": "734519977",
    "Invite code": INVITE_CODE,
    "Link code": LINK_CODE,
    "text of /start in a chat": START_IN_CHAT,
    "text of the Join link": JOIN,
    "text of the tap that links a chat": LINK_TAP,
    "text of /group new": COMMANDS["/group new"].text,
    "text of /group link": COMMANDS["/group link"].text,
    "text of /group unlink": COMMANDS["/group unlink"].text,
    "text of /group unlink in a chat": UNLINK_IN_CHAT,
    "text of /member in a chat": MEMBER_IN_CHAT,
    "text of /balance in a chat": BALANCE_IN_CHAT,
    "text of /expense in a chat": EXPENSE_IN_CHAT,
    "text of /loan in a chat": LOAN_IN_CHAT,
    "text of /settle in a chat": SETTLE_IN_CHAT,
    "text of /settle without a debt": SETTLE_WITHOUT_DEBT,
    "text of /settle in private": SETTLE_IN_PRIVATE,
    "command to copy": COMMAND_TO_COPY,
    "text of the edit": EDIT_IN_CHAT,
    "balance in cents": "7391846",
    "balance as shown": "73,918.46",
    "Expense as shown": "83,914.27",
    "Share as shown": "50,000.11",
    "other Share as shown": "33,914.16",
    "text of /member add": COMMANDS["/member add"].text,
    "text of /member rename": COMMANDS["/member rename"].text,
    "Telegram id in the tap-to-mention": str(MENTIONED_ID),
    # Without the revision, so a button of any revision counts.
    "data of Delete": DELETE_DATA.removesuffix(":1"),
    "data of Yes": YES_DATA.removesuffix(":1"),
    "data of No": NO_DATA.removesuffix(":1"),
    "data of Edit": EDIT_DATA.removesuffix(":1"),
    "data of Pick an Account": PICK_DATA.removesuffix(":1"),
    "data of an Account": TIN_DATA.removesuffix(":1"),
}
ALL_PRIVATE_VALUES = PRIVATE_VALUES | GROUP_VALUES
# Zelda's chat before it became a supergroup.
OLD_CHAT = {"id": -734519977, "type": "group", "title": "Tulpenplatz"}
WITH_OLD_CHAT_ID = f"/v1/chats/{OLD_CHAT['id']}"
OF_ZELDA = {*ZELDAS_VALUES, "last name"}
LINKED_TO_MILL = chat_link("Windmuehle", chat_id=str(ZELDAS_GROUP_CHAT["id"]))


def in_private(text: str) -> Update:
    raw = message(ZELDA_QUILL, ZELDAS_CHAT | {"last_name": "Quillfeather"}, text)
    return Update.model_validate({"update_id": 1, "message": raw})


def in_group_chat(text: str, mentions: tuple[str, ...] = ()) -> Update:
    raw = message(ZELDA_QUILL, ZELDAS_GROUP_CHAT, text, mentions)
    return Update.model_validate({"update_id": 1, "message": raw})


def edit_in_group_chat() -> Update:
    """Reply to the message that the Edit button sends."""
    question = (
        f"@zelda_porto, {COPY_THIS}\n\n{COMMAND_TO_COPY}\n\n"
        f"Reference: AYkKXayWd0u8zrMCCZqAXQ:1:3:{ZELDAS_GROUP_CHAT['id']}:7"
    )
    code = {
        "type": "code",
        "offset": question.index(COMMAND_TO_COPY),
        "length": len(COMMAND_TO_COPY),
    }
    replied_to = message(KITTY, ZELDAS_GROUP_CHAT, question) | {"entities": [code]}
    raw = message(ZELDA_QUILL, ZELDAS_GROUP_CHAT, EDIT_IN_CHAT) | {"reply_to_message": replied_to}
    return Update.model_validate({"update_id": 1, "message": raw})


BOT_REMOVED = bot_removed(ZELDA_QUILL, ZELDAS_GROUP_CHAT)
# The two messages about a migration, in the order that Telegram sends them.
MIGRATION = [
    service_message(
        {"sender_chat": ZELDAS_GROUP_CHAT, "migrate_from_chat_id": OLD_CHAT["id"]},
        GROUP_ANONYMOUS_BOT,
        ZELDAS_GROUP_CHAT,
    ),
    service_message({"migrate_to_chat_id": ZELDAS_GROUP_CHAT["id"]}, ZELDA_QUILL, OLD_CHAT),
]


class Flow(NamedTuple):
    updates: list[Update]
    # What the bot asks the backend for when everything works, in order.
    operations: list[str]
    # How each message of the bot starts then, and each text that a message changes to.
    replies: list[str]
    # The names of the private values that go through the bot.
    handled: set[str]
    # How many of the updates crash when Telegram refuses every message, and the last button is used
    # up. Then each of them has something to say, except a removal of the bot.
    crashes: int
    # What the backend says about the chat.
    chat: httpx.Response = problem(404, "chat_not_linked")
    # The Transaction that the backend gives.
    read: dict[str, object] = EXPENSE_OF_ZELDA
    # What it answers to an edit of that Transaction.
    replaced: httpx.Response = read_transaction(EDITED_EXPENSE)


FLOWS = {
    "/start in a group chat": Flow(
        [in_group_chat(START_IN_CHAT)],
        ["getChat", "createGroup", "getInviteCode"],
        ["Windmuehle is ready."],
        OF_ZELDA | {"Group", "chat title", "chat id", "Invite code", "text of /start in a chat"},
        crashes=1,
    ),
    "a new person joins": Flow(
        [in_private(JOIN), tap(AGREE_AND_JOIN, ZELDA_QUILL)],
        ["joinGroup", "getPrivacyNotice", "createUser", "joinGroup", "getDirectory"],
        [
            "Kitty keeps",
            f"You're signed up. Welcome to Kitty! You joined Windmuehle as {MEMBER_NAME}",
        ],
        OF_ZELDA
        | {"Group", "Member", "Placeholder Member", "Invite code", "text of the Join link"},
        crashes=2,
    ),
    "a Group gets its chat": Flow(
        [
            in_private(COMMANDS["/group new"].text),
            in_private(COMMANDS["/group link"].text),
            in_group_chat(LINK_TAP),
        ],
        [
            *("createGroup", "getInviteCode", "createChatLinkCode"),
            *("getDirectory", "createChatLinkCode"),
            "linkChat",
        ],
        # The `chat_linked` Notification is the answer to the tap.
        ["Bootstour is ready.", "To record for Windmuehle in a group chat, tap the button"],
        OF_ZELDA
        | {"Group", "new Group", "Placeholder Member", "chat title", "chat id", "Invite code"}
        | {"Link code", "text of /start in a chat", "text of the tap that links a chat"}
        | {"text of /group new", "text of /group link"},
        crashes=3,
    ),
    "the Members of a Group": Flow(
        [
            in_group_chat(MEMBER_IN_CHAT),
            in_group_chat(COMMANDS["/member add"].text),
            in_group_chat(COMMANDS["/member rename"].text),
        ],
        [
            *("getChat", "getDirectory"),
            *("getChat", "getDirectory", "addPlaceholderMember"),
            *("getChat", "getDirectory", "renameMember"),
        ],
        [
            "Windmuehle\n\nZeldamina\nBramantius\nWaldemarius (Placeholder Member)",
            "Ottokarinus is now a Placeholder Member of Windmuehle.",
            "Waldemarius is now Kunigundula in Windmuehle.",
        ],
        OF_ZELDA
        | {"Group", "chat title", "chat id", "Placeholder Member", "new Placeholder Member"}
        | {"new name of the Placeholder Member", "text of /member in a chat"}
        | {"text of /member add", "text of /member rename"},
        crashes=3,
        chat=LINKED_TO_MILL,
    ),
    "who owes whom": Flow(
        [in_group_chat(BALANCE_IN_CHAT), in_private("/balance")],
        [
            *("getChat", "getDirectory", "getGroupBalances"),
            *("getDirectory", "getMyBalances", "listAccounts"),
        ],
        [
            "Waldemarius owes Zeldamina €73,918.46",
            "Windmuehle: Waldemarius owes you €73,918.46\n\nSparstrumpf",
        ],
        OF_ZELDA
        | {"Group", "chat title", "chat id", "Placeholder Member", "balance in cents"}
        | {"text of /balance in a chat"},
        crashes=2,
        chat=LINKED_TO_MILL,
    ),
    "an Expense in a group chat": Flow(
        [in_group_chat(EXPENSE_IN_CHAT, mentions=("Bramantius",))],
        ["getChat", "getDirectory", "createTransaction"],
        # The second one goes to Zelda alone.
        ["Expense €83,914.27 for Knoblauch at Quarkhaus\nPaid by Zeldamina", "Paid from your Spar"],
        OF_ZELDA
        | {"Group", "chat title", "chat id", "Placeholder Member", "text of /expense in a chat"}
        | {"Telegram id in the tap-to-mention"},
        crashes=1,
        chat=LINKED_TO_MILL,
    ),
    "a Loan in a group chat": Flow(
        [in_group_chat(LOAN_IN_CHAT)],
        ["getChat", "getDirectory", "createTransaction"],
        # The second one goes to Zelda alone.
        ["Loan €83,914.27\nLent by Bramantius to Zeldamina", "Received into your Spar"],
        OF_ZELDA
        | {"Group", "chat title", "chat id", "Placeholder Member", "text of /loan in a chat"},
        crashes=1,
        chat=LINKED_TO_MILL,
    ),
    "Settlements in a group chat": Flow(
        [in_group_chat(SETTLE_IN_CHAT), in_group_chat(SETTLE_WITHOUT_DEBT)],
        [
            *("getChat", "getDirectory", "getGroupBalances", "createTransaction"),
            *("getChat", "getDirectory", "getGroupBalances"),
        ],
        [
            "Settlement €83,914.27\nPaid by Waldemarius to Zeldamina\nAgainst the Shared balance",
            # This one goes to Zelda alone.
            "Received into your Spar",
            "You and Bramantius owe each other nothing in Windmuehle",
        ],
        OF_ZELDA
        | {"Group", "chat title", "chat id", "Placeholder Member", "balance in cents"}
        | {"text of /settle in a chat", "text of /settle without a debt"},
        crashes=2,
        chat=LINKED_TO_MILL,
    ),
    "a Settlement in the private chat": Flow(
        [in_private(SETTLE_IN_PRIVATE)],
        ["getDirectory", "getGroupBalances", "createTransaction"],
        ["Settlement €83,914.27\nGroup: Windmuehle\nPaid by Waldemarius to Zeldamina"],
        OF_ZELDA
        | {"Group", "Placeholder Member", "balance in cents", "text of /settle in private"},
        crashes=1,
    ),
    "an Expense is deleted with its button": Flow(
        [tap(data, ZELDA_QUILL, ZELDAS_GROUP_CHAT) for data in (DELETE_DATA, YES_DATA)],
        ["getTransaction", "getTransaction", "deleteTransaction"],
        [
            "Delete this?\n\nExpense €83,914.27 for Knoblauch at Quarkhaus\nPaid by Zeldamina",
            "Deleted: Expense €83,914.27 for Knoblauch at Quarkhaus\nPaid by Zeldamina",
        ],
        OF_ZELDA | {"Group", "chat title", "chat id", "data of Delete", "data of Yes"},
        crashes=2,
        chat=LINKED_TO_MILL,
    ),
    "an Expense stays after No": Flow(
        [tap(data, ZELDA_QUILL, ZELDAS_GROUP_CHAT) for data in (DELETE_DATA, NO_DATA)],
        ["getTransaction", "getTransaction"],
        [
            "Delete this?\n\nExpense €83,914.27 for Knoblauch at Quarkhaus\nPaid by Zeldamina",
            "Expense €83,914.27 for Knoblauch at Quarkhaus\nPaid by Zeldamina",
        ],
        OF_ZELDA | {"Group", "chat title", "chat id", "data of Delete", "data of No"},
        crashes=2,
        chat=LINKED_TO_MILL,
    ),
    "an Expense is edited with its button": Flow(
        [tap(EDIT_DATA, ZELDA_QUILL, ZELDAS_GROUP_CHAT), edit_in_group_chat()],
        [
            *("getTransaction", "getDirectory"),
            *("getTransaction", "getDirectory", "replaceTransaction"),
        ],
        [
            f"@zelda_porto, {COPY_THIS}\n\n{COMMAND_TO_COPY}\n\nReference: ",
            "Expense €83,914.27 for Knoblauch at Quarkhaus\nPaid by Zeldamina",
            # This one goes to Zelda alone.
            "Paid from your Keks",
        ],
        OF_ZELDA
        | {"Group", "chat title", "chat id", "Placeholder Member"}
        | {"command to copy", "text of the edit", "data of Edit"},
        crashes=2,
        chat=LINKED_TO_MILL,
    ),
    "an edit of an Expense that changed since": Flow(
        [tap(EDIT_DATA, ZELDA_QUILL, ZELDAS_GROUP_CHAT), edit_in_group_chat()],
        [
            *("getTransaction", "getDirectory"),
            *("getTransaction", "getDirectory", "replaceTransaction", "getTransaction"),
        ],
        [
            f"@zelda_porto, {COPY_THIS}\n\n{COMMAND_TO_COPY}\n\nReference: ",
            f"{CHANGED_SINCE}\n\nExpense €83,914.27 for Knoblauch at Quarkhaus\n",
        ],
        OF_ZELDA
        | {"Group", "chat title", "chat id", "Placeholder Member"}
        | {"command to copy", "text of the edit", "data of Edit"},
        crashes=2,
        chat=LINKED_TO_MILL,
        replaced=problem(
            412, "revision_conflict", current_revision=2, detail=f"no: {EDIT_IN_CHAT}"
        ),
    ),
    "an Account is picked": Flow(
        [tap(data, ZELDA_QUILL) for data in (PICK_DATA, TIN_DATA)],
        ["getTransaction", "getDirectory", "getTransaction", "replaceTransaction"],
        [
            "Pick an Account:\n\nExpense €83,914.27 for Knoblauch at Quarkhaus from Untracked",
            "Expense €83,914.27 for Knoblauch at Quarkhaus from Keksdose",
        ],
        OF_ZELDA | {"Group", "Placeholder Member", "data of Pick an Account", "data of an Account"},
        crashes=2,
        read=UNTRACKED_EXPENSE,
    ),
    "a Group loses its chat": Flow(
        [in_group_chat(UNLINK_IN_CHAT), in_private(COMMANDS["/group unlink"].text)],
        [
            *("getChat", "getDirectory", "unlinkChat"),
            *("getDirectory", "getGroup", "unlinkChat"),
        ],
        # The `chat_unlinked` Notification is the answer in the chat.
        ["The chat Tulpenplatz is no longer linked to Windmuehle."],
        OF_ZELDA
        | {"Group", "Placeholder Member", "chat title", "chat id"}
        | {"text of /group unlink", "text of /group unlink in a chat"},
        crashes=2,
        chat=LINKED_TO_MILL,
    ),
    "a group chat becomes a supergroup": Flow(
        MIGRATION,
        ["migrateChat", "migrateChat"],
        [],
        OF_ZELDA | {"Group", "chat title", "chat id", "old chat id"},
        # The bot has nothing to say about it.
        crashes=0,
    ),
    "the bot is removed and added again": Flow(
        [BOT_REMOVED, bot_added(ZELDA_QUILL, ZELDAS_GROUP_CHAT)],
        ["unlinkChat"],
        ["Hi, I'm Kitty. To make a Group for this chat, send /start@kitty_test_bot here."],
        OF_ZELDA | {"chat title", "chat id"},
        # The bot has nothing to say after a removal.
        crashes=1,
        chat=LINKED_TO_MILL,
    ),
}


@pytest.fixture
def groups_api(backend_api: respx.MockRouter) -> respx.MockRouter:
    """The same backend for the flows about Groups, where every call works.

    Zelda isn't a User until she signs up, but only `joinGroup` says so.
    """

    def create_group(request: httpx.Request) -> httpx.Response:
        is_for_chat = "chat" in json.loads(request.content)
        return created_group(new_group("Windmuehle" if is_for_chat else "Bootstour"))

    def record(request: httpx.Request) -> httpx.Response:
        recorded = {
            "expense": EXPENSE_OF_ZELDA,
            "loan": LOAN_TO_ZELDA,
            "settlement": PAID_BACK_TO_ZELDA,
        }
        return created_transaction(recorded[json.loads(request.content)["kind"]])

    backend_api.get("/v1/notifications").mock(return_value=leased())
    backend_api.get(WITH_CHAT_ID).mock(return_value=problem(404, "chat_not_linked"))
    backend_api.delete(WITH_CHAT_ID).mock(return_value=UNLINKED_CHAT)
    backend_api.put(WITH_OLD_CHAT_ID).mock(
        side_effect=[LINKED_TO_MILL, problem(404, "chat_not_linked", detail="no: Tulpenplatz")]
    )
    backend_api.post(f"{GROUP_PATH}/members").mock(return_value=COMMANDS["/member add"].done)
    backend_api.patch(f"{GROUP_PATH}/members/{PLACEHOLDER_ID}").mock(
        return_value=COMMANDS["/member rename"].done
    )
    own_line = balance_line("Waldemarius", "Zeldamina", 7391846) | {
        "creditor": {"id": ANAS_FLAT_MEMBER_ID, "name": "Zeldamina"}
    }
    backend_api.get(f"{GROUP_PATH}/balances").mock(return_value=balances(own_line))
    backend_api.get("/v1/me/balances").mock(
        return_value=balances(own_line | {"group": {"id": FLAT_GROUP_ID, "name": "Windmuehle"}})
    )
    backend_api.get("/v1/me/accounts").mock(return_value=accounts(SOCK, untracked_money(0)))
    backend_api.post("/v1/transactions").mock(side_effect=record)
    backend_api.get(TRANSACTION_PATH).mock(return_value=read_transaction(EXPENSE_OF_ZELDA))
    backend_api.delete(TRANSACTION_PATH).mock(return_value=DELETED_TRANSACTION)
    backend_api.put(TRANSACTION_PATH).mock(return_value=read_transaction(EDITED_EXPENSE))
    backend_api.post("/v1/groups").mock(side_effect=create_group)
    backend_api.post(LINK_CODE_PATH).mock(return_value=link_code(LINK_CODE))
    backend_api.post("/v1/chats").mock(return_value=linked_chat("Windmuehle"))
    backend_api.get("/v1/privacy-notice").mock(
        return_value=answer(200, {"version": 3, "markdown": "Kitty keeps your name."})
    )
    backend_api.post("/v1/users").mock(return_value=CREATED_USER)
    backend_api.post("/v1/memberships").mock(
        side_effect=[problem(403, "actor_not_registered"), joined("Windmuehle", MEMBER_NAME)]
    )
    return backend_api


def calls_for_updates(router: respx.MockRouter) -> list[Call]:
    """The backend calls, without those that the bot makes by itself."""
    own = ("/health", "/v1/notifications")
    return [call for call in router.calls if call.request.url.path not in own]


def content_of(calls: list[Call]) -> str:
    """Everything that went over the network to the backend and back."""
    parts = [
        f"{call.request.url} {call.request.headers.multi_items()}"
        f" {call.request.content.decode()} {call.response.text}"
        for call in calls
    ]
    return "\n".join(parts)


@pytest.mark.usefixtures("started_bot")
@pytest.mark.parametrize("flow", FLOWS.values(), ids=FLOWS)
async def test_no_log_line_about_a_group_holds_a_private_value(
    flow: Flow,
    groups_api: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    hand_time: TimeByHand,
    sentry: FakeSentry,
    logs: LogOutput,
) -> None:
    start_error_tracker(EU_DSN, sentry)
    groups_api.get(WITH_CHAT_ID).mock(return_value=flow.chat)
    groups_api.get(TRANSACTION_PATH).mock(return_value=read_transaction(flow.read))
    groups_api.put(TRANSACTION_PATH).mock(return_value=flow.replaced)
    telegram.answer(AnswerCallbackQuery, True)
    telegram.answer(EditMessageText, True)

    async with running_bot(bot, http_backend, hand_time, ZELDA_ID):
        for update in flow.updates:
            telegram.deliver(update)
            await let_the_bot_act()

    calls = calls_for_updates(groups_api)
    for operation, call in zip(flow.operations, calls, strict=True):
        check_request(operation, call.request)
        check_response(operation, call.response)
    texts = [
        call.text for call in telegram.calls if isinstance(call, (SendMessage, EditMessageText))
    ]
    for text, start in zip(texts, flow.replies, strict=True):
        assert (text or "").startswith(start)
    updates = [update.model_dump_json(exclude_none=True) for update in flow.updates]
    handled = "\n".join([*updates, content_of(calls)])
    assert private_values_in(handled, GROUP_VALUES) == flow.handled
    # A bot where all goes well has nothing else to say.
    assert [line["message"] for line in logs.lines()] == ["The bot starts polling"]
    assert_holds_no_private_value(logs.getvalue(), ALL_PRIVATE_VALUES)
    assert_holds_no_backend_call(logs.getvalue(), groups_api.calls)
    assert sentry.envelopes() == []


@pytest.mark.usefixtures("started_bot")
@pytest.mark.parametrize("flow", FLOWS.values(), ids=FLOWS)
async def test_a_crash_about_a_group_leaves_private_values_out_of_the_logs_and_the_report(
    flow: Flow,
    groups_api: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    hand_time: TimeByHand,
    sentry: FakeSentry,
    logs: LogOutput,
) -> None:
    start_error_tracker(EU_DSN, sentry)
    groups_api.get(WITH_CHAT_ID).mock(return_value=flow.chat)
    groups_api.get(TRANSACTION_PATH).mock(return_value=read_transaction(flow.read))
    groups_api.put(TRANSACTION_PATH).mock(return_value=flow.replaced)
    # In the chat itself, only a `/group unlink` that fails gets a reply.
    groups_api.delete(WITH_CHAT_ID).mock(
        side_effect=[problem(404, "chat_not_linked", detail="no: Tulpenplatz"), UNLINKED_CHAT]
    )
    groups_api.post("/v1/chats").mock(
        return_value=problem(409, "link_code_used", detail=f"no: {LINK_CODE}")
    )
    telegram.answer(AnswerCallbackQuery, True)
    # The exception holds the call that failed, with its text, its buttons, and its chat.
    for method in (SendMessage, EditMessageText):
        telegram.refuse(method, f"Bad Request: no {' '.join(GROUP_VALUES.values())}")

    async with running_bot(bot, http_backend, hand_time, ZELDA_ID):
        for update in flow.updates:
            telegram.deliver(update)
            await let_the_bot_act()

    crashes = [line for line in logs.lines() if line["level"] == "ERROR"]
    assert [crash["exception"][0]["type"] for crash in crashes] == (
        ["TelegramBadRequest"] * flow.crashes
    )
    reported = [event["exception"]["values"][-1]["type"] for event in sentry.events()]
    assert reported == ["TelegramBadRequest"] * flow.crashes
    for output in (logs.getvalue(), sentry.sent()):
        assert_holds_no_private_value(output, ALL_PRIVATE_VALUES)
        assert_holds_no_backend_call(output, groups_api.calls)


TO_ZELDA = str(ZELDA_ID)
TO_CHAT = str(ZELDAS_GROUP_CHAT["id"])
DIP_OF_THE_MILL = {"Zeldamina": 5000011, "Bramantius": 3391416}
# Each Notification, with its recipient and its message.
NOTIFICATIONS = {
    "member_joined": (
        member_joined(MEMBER_NAME, "Windmuehle", user=TO_ZELDA),
        TO_ZELDA,
        f"{MEMBER_NAME} joined Windmuehle",
    ),
    "chat_linked": (
        chat_linked(MEMBER_NAME, "Windmuehle", chat_title="Tulpenplatz", chat=TO_CHAT),
        TO_CHAT,
        f"{MEMBER_NAME} linked this chat to Windmuehle.",
    ),
    "chat_unlinked by a Member": (
        chat_unlinked(
            "Windmuehle", chat_title="Tulpenplatz", unlinked_by=MEMBER_NAME, chat=TO_CHAT
        ),
        TO_CHAT,
        f"{MEMBER_NAME} unlinked this chat from Windmuehle. The Group and its Transactions stay.",
    ),
    "chat_unlinked by a removal of the bot": (
        chat_unlinked("Windmuehle", chat_title="Tulpenplatz", unlinked_by=None, user=TO_ZELDA),
        TO_ZELDA,
        "Kitty was removed from the chat Tulpenplatz, so it no longer records for Windmuehle."
        " The Group stays. To link it to a chat again, send /group link.",
    ),
    "chat_unlinked by the end of the Group": (
        chat_unlinked(
            "Windmuehle",
            chat_title="Tulpenplatz",
            unlinked_by=MEMBER_NAME,
            reason="last_member_left",
            chat=TO_CHAT,
        ),
        TO_CHAT,
        "The last User left Windmuehle, so the Group has ended."
        " This chat is no longer linked to it.",
    ),
    "transaction_recorded": (
        transaction_recorded(
            shared_expense(
                "Knoblauch",
                DIP_OF_THE_MILL,
                payer="Bramantius",
                group_name="Windmuehle",
                merchant="Quarkhaus",
                note="geheimer dip",
            )
            | {"recorded_by": {"id": BENS_FLAT_MEMBER_ID, "name": "Bramantius"}},
            my_share=5000011,
            user=TO_ZELDA,
        ),
        TO_ZELDA,
        "Bramantius recorded this Transaction. Your Share is €50,000.11.\n\n"
        "Expense €83,914.27 for Knoblauch at Quarkhaus\nGroup: Windmuehle\n"
        "Paid by Bramantius\n€50,000.11: Zeldamina\n€33,914.16: Bramantius\n24 Nov 2025\n"
        "Note: geheimer dip",
    ),
    "untracked_money_added from a Loan": (
        untracked_money_added(
            loan("Bramantius", "Zeldamina", amount=8391427, group_name="Windmuehle"),
            direction="received",
            my_share=None,
            user=TO_ZELDA,
        ),
        TO_ZELDA,
        "Bramantius recorded a Loan in Windmuehle. Bramantius lent you €83,914.27."
        " The money went to your Untracked money.",
    ),
    "untracked_money_added from a Settlement": (
        untracked_money_added(
            settlement("Bramantius", "Zeldamina", amount=8391427, group_name="Windmuehle"),
            direction="received",
            my_share=None,
            user=TO_ZELDA,
        ),
        TO_ZELDA,
        "Bramantius recorded a Settlement in Windmuehle. Bramantius paid you €83,914.27"
        " against the Shared balance. The money went to your Untracked money.",
    ),
    "untracked_money_added": (
        untracked_money_added(
            shared_expense(
                "Knoblauch",
                DIP_OF_THE_MILL,
                payer="Zeldamina",
                paid_from=untracked_money(0),
                group_name="Windmuehle",
                merchant="Quarkhaus",
                note="geheimer dip",
            )
            | {"recorded_by": {"id": BENS_FLAT_MEMBER_ID, "name": "Bramantius"}},
            my_share=5000011,
            user=TO_ZELDA,
        ),
        TO_ZELDA,
        "Bramantius recorded that you paid €83,914.27 for Knoblauch at Quarkhaus in Windmuehle."
        " The money came from your Untracked money. Your Share is €50,000.11.",
    ),
    "transaction_edited": (
        transaction_edited(EXPENSE_OF_ZELDA, EDITED_EXPENSE, edited_by="Bramantius", user=TO_ZELDA),
        TO_ZELDA,
        "Bramantius edited this Transaction.\n\n"
        f"Your Account: was {SOCK['name']}, now {TIN['name']}\n\n"
        "This is how it is now:\n"
        f"Expense €83,914.27 for Knoblauch at Quarkhaus from {TIN['name']}\nGroup: Windmuehle\n"
        "Paid by Zeldamina\n€50,000.11: Zeldamina\n€33,914.16: Bramantius\n24 Nov 2025\n"
        "Note: geheimer dip",
    ),
    "transaction_deleted": (
        transaction_deleted(LOAN_TO_ZELDA, deleted_by="Bramantius", user=TO_ZELDA),
        TO_ZELDA,
        "Bramantius deleted this Transaction.\n\nLoan €83,914.27\nGroup: Windmuehle\n"
        f"Lent by Bramantius to Zeldamina\nYour Account: {SOCK['name']}\n24 Nov 2025\n"
        "Note: geheimer dip",
    ),
}


@pytest.mark.usefixtures("started_bot")
@pytest.mark.parametrize("refused", NOTIFICATIONS)
async def test_no_log_line_about_a_pull_holds_a_private_value(
    refused: str,
    groups_api: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    hand_time: TimeByHand,
    sentry: FakeSentry,
    logs: LogOutput,
) -> None:
    start_error_tracker(EU_DSN, sentry)
    refused_item, recipient, text = NOTIFICATIONS[refused]
    # Telegram refuses the first message to the recipient, and takes the later ones.
    others = [item for item, _, _ in NOTIFICATIONS.values() if item is not refused_item]
    first_pull = leased(refused_item, *others)
    check_response("leaseNotifications", first_pull)
    pulls = iter([first_pull])
    groups_api.get("/v1/notifications").mock(side_effect=lambda _: next(pulls, leased()))
    ack = groups_api.post("/v1/notifications/acks").mock(return_value=ACKED)
    telegram.fail_sends(
        recipient,
        TelegramForbiddenError(
            SendMessage(chat_id=recipient, text=text),
            f"Forbidden: bot was kicked from Tulpenplatz, no {text} {EDIT_DATA} {PICK_DATA}",
        ),
    )

    async with running_bot(bot, http_backend, hand_time, ZELDA_ID):
        for _ in NOTIFICATIONS:
            await hand_time.move(2)

    messages = [call for call in telegram.calls if isinstance(call, SendMessage)]
    assert sorted((call.chat_id, call.text) for call in messages) == sorted(
        (chat, text) for _, chat, text in NOTIFICATIONS.values()
    )
    acks = [item for call in ack.calls for item in json.loads(call.request.content)["acks"]]
    assert {item["id"]: item["result"] for item in acks} == {
        item["id"]: "unreachable" if item is refused_item else "delivered"
        for item, _, _ in NOTIFICATIONS.values()
    }
    [line] = [line for line in logs.lines() if line["level"] == "WARNING"]
    assert line["message"] == "Telegram refuses a Notification for good"
    assert line["notification_type"] == refused_item["type"]
    assert line["exception"][0]["type"] == "TelegramForbiddenError"
    assert_holds_no_private_value(logs.getvalue(), ALL_PRIVATE_VALUES)
    assert_holds_no_backend_call(logs.getvalue(), groups_api.calls)
    assert sentry.envelopes() == []


# How a call fails, with what it holds in the failure, and the cause that a log line names.
FAILED_CALLS = [
    pytest.param(fail_to_connect, "ConnectError", id="failed call"),
    pytest.param(lambda request: answer(500, {"path": request.url.path}), None, id="server error"),
    pytest.param(
        lambda request: problem(422, "validation_failed", detail=f"no: {request.url}"),
        None,
        id="refusal",
    ),
]
# Each update, the operation that fails, and the warning about it.
CALLS_WITH_CHAT_ID = {
    "/start": (in_group_chat(START_IN_CHAT), "getChat", "A /start in a group chat failed"),
    "/group": (in_group_chat("/group@kitty_test_bot"), "getChat", "A command failed"),
    "tap that links": (in_group_chat(LINK_TAP), "getChat", "A link of a chat failed"),
    "/member": (in_group_chat(MEMBER_IN_CHAT), "getChat", "A command failed"),
    "/group unlink": (in_group_chat(UNLINK_IN_CHAT), "unlinkChat", "A command failed"),
    "removal of the bot": (BOT_REMOVED, "unlinkChat", "An unlink after a removal failed"),
}


@pytest.mark.usefixtures("started_bot")
@pytest.mark.parametrize(
    ("update", "operation", "warning"), CALLS_WITH_CHAT_ID.values(), ids=CALLS_WITH_CHAT_ID
)
@pytest.mark.parametrize(
    ("answer_to", "cause"),
    [
        *FAILED_CALLS,
        pytest.param(
            lambda request: answer(200, {"chat_id": str(ZELDAS_GROUP_CHAT["id"])}),
            "ValidationError",
            id="unreadable answer",
        ),
    ],
)
async def test_no_log_line_about_a_failed_call_holds_the_chat_id_of_its_path(
    answer_to: Callable[[httpx.Request], httpx.Response],
    cause: str | None,
    update: Update,
    operation: str,
    warning: str,
    groups_api: respx.MockRouter,
    bot: Bot,
    http_backend: HttpBackendClient,
    sentry: FakeSentry,
    logs: LogOutput,
) -> None:
    start_error_tracker(EU_DSN, sentry)
    # After this refusal, the bot reads which Group the chat has.
    groups_api.post("/v1/chats").mock(return_value=problem(409, "chat_already_linked"))
    groups_api.get(WITH_CHAT_ID).mock(return_value=LINKED_TO_MILL)
    method = "DELETE" if operation == "unlinkChat" else "GET"
    failing = groups_api.request(method, WITH_CHAT_ID).mock(side_effect=answer_to)
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)

    await dispatcher.feed_update(bot, update)

    check_request(operation, failing.calls.last.request)
    [line] = logs.lines()
    assert (line["level"], line["message"]) == ("WARNING", warning)
    error, *causes = [error["type"] for error in line["exception"]]
    assert error == "BackendError"
    # The answer to `unlinkChat` has no body to read, so there only the status is wrong.
    if cause is not None and (operation, cause) != ("unlinkChat", "ValidationError"):
        assert causes[0] == cause
    assert_holds_no_private_value(logs.getvalue(), ALL_PRIVATE_VALUES)
    assert_holds_no_backend_call(logs.getvalue(), groups_api.calls)
    assert sentry.envelopes() == []


COMMAND_FAILED = "A command failed"
TAP_FAILED = "A tap on a button failed"
EXPENSE_UPDATE = in_group_chat(EXPENSE_IN_CHAT, mentions=("Bramantius",))
# Each call of the flows about shared money: the update that makes it, and the warning when it
# fails. `CALLS_WITH_CHAT_ID` has `getChat`, which fails in the same way for each command.
CALLS_ABOUT_MONEY = [
    ("/expense", EXPENSE_UPDATE, "getDirectory", COMMAND_FAILED),
    ("/expense", EXPENSE_UPDATE, "createTransaction", COMMAND_FAILED),
    ("/loan", in_group_chat(LOAN_IN_CHAT), "createTransaction", COMMAND_FAILED),
    ("/settle", in_group_chat(SETTLE_IN_CHAT), "getGroupBalances", COMMAND_FAILED),
    ("/settle", in_group_chat(SETTLE_IN_CHAT), "createTransaction", COMMAND_FAILED),
    ("/settle in private", in_private(SETTLE_IN_PRIVATE), "getGroupBalances", COMMAND_FAILED),
    ("/settle in private", in_private(SETTLE_IN_PRIVATE), "createTransaction", COMMAND_FAILED),
    ("/balance", in_group_chat(BALANCE_IN_CHAT), "getGroupBalances", COMMAND_FAILED),
    ("/balance in private", in_private("/balance"), "getMyBalances", COMMAND_FAILED),
    ("/balance in private", in_private("/balance"), "listAccounts", COMMAND_FAILED),
    ("Delete", tap(DELETE_DATA, ZELDA_QUILL, ZELDAS_GROUP_CHAT), "getTransaction", TAP_FAILED),
    ("Yes", tap(YES_DATA, ZELDA_QUILL, ZELDAS_GROUP_CHAT), "getTransaction", TAP_FAILED),
    ("Yes", tap(YES_DATA, ZELDA_QUILL, ZELDAS_GROUP_CHAT), "deleteTransaction", TAP_FAILED),
    ("No", tap(NO_DATA, ZELDA_QUILL, ZELDAS_GROUP_CHAT), "getTransaction", TAP_FAILED),
    ("Edit", tap(EDIT_DATA, ZELDA_QUILL, ZELDAS_GROUP_CHAT), "getTransaction", TAP_FAILED),
    ("Edit", tap(EDIT_DATA, ZELDA_QUILL, ZELDAS_GROUP_CHAT), "getDirectory", TAP_FAILED),
    ("a reply that edits", edit_in_group_chat(), "getTransaction", COMMAND_FAILED),
    ("a reply that edits", edit_in_group_chat(), "getDirectory", COMMAND_FAILED),
    ("a reply that edits", edit_in_group_chat(), "replaceTransaction", "An edit failed"),
    ("Pick an Account", tap(PICK_DATA, ZELDA_QUILL), "getTransaction", TAP_FAILED),
    ("Pick an Account", tap(PICK_DATA, ZELDA_QUILL), "getDirectory", TAP_FAILED),
    ("an Account", tap(TIN_DATA, ZELDA_QUILL), "getTransaction", TAP_FAILED),
    ("an Account", tap(TIN_DATA, ZELDA_QUILL), "replaceTransaction", TAP_FAILED),
]
# Where the call of each operation goes.
ROUTES = {
    "getDirectory": ("GET", "/v1/me/directory"),
    "getGroupBalances": ("GET", f"{GROUP_PATH}/balances"),
    "getMyBalances": ("GET", "/v1/me/balances"),
    "listAccounts": ("GET", "/v1/me/accounts"),
    "createTransaction": ("POST", "/v1/transactions"),
    "getTransaction": ("GET", TRANSACTION_PATH),
    "replaceTransaction": ("PUT", TRANSACTION_PATH),
    "deleteTransaction": ("DELETE", TRANSACTION_PATH),
}


def answer_unreadably(request: httpx.Request) -> httpx.Response:
    """Answer with the status of an answer that works, and a body outside the contract."""
    body = {"lost": EXPENSE_OF_ZELDA, "sent": f"{request.url} {request.content.decode()}"}
    return answer(201 if request.method == "POST" else 200, body)


@pytest.mark.usefixtures("started_bot")
@pytest.mark.parametrize(
    ("update", "operation", "warning"),
    [
        pytest.param(update, operation, warning, id=f"{name}, {operation}")
        for name, update, operation, warning in CALLS_ABOUT_MONEY
    ],
)
@pytest.mark.parametrize(
    ("answer_to", "cause"),
    [
        *FAILED_CALLS,
        pytest.param(answer_unreadably, "ValidationError", id="unreadable answer"),
    ],
)
async def test_no_log_line_about_money_that_fails_holds_a_private_value(
    answer_to: Callable[[httpx.Request], httpx.Response],
    cause: str | None,
    update: Update,
    operation: str,
    warning: str,
    groups_api: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    sentry: FakeSentry,
    logs: LogOutput,
) -> None:
    start_error_tracker(EU_DSN, sentry)
    telegram.answer(AnswerCallbackQuery, True)
    groups_api.get(WITH_CHAT_ID).mock(return_value=LINKED_TO_MILL)
    # Pick an Account needs Untracked money, and the other buttons take it too.
    groups_api.get(TRANSACTION_PATH).mock(return_value=read_transaction(UNTRACKED_EXPENSE))
    method, path = ROUTES[operation]
    failing = groups_api.request(method, path).mock(side_effect=answer_to)
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)

    await dispatcher.feed_update(bot, update)

    check_request(operation, failing.calls.last.request)
    [line] = logs.lines()
    # A refusal of an edit goes through the same handler as one of a command.
    is_refused_edit = warning == "An edit failed" and line["backend_code"] is not None
    assert (line["level"], line["message"]) == (
        "WARNING",
        COMMAND_FAILED if is_refused_edit else warning,
    )
    error, *causes = [error["type"] for error in line["exception"]]
    assert error == "BackendError"
    # The answer to `deleteTransaction` has no body to read, so there only the status is wrong.
    if cause is not None and (operation, cause) != ("deleteTransaction", "ValidationError"):
        assert causes[0] == cause
    assert_holds_no_private_value(logs.getvalue(), ALL_PRIVATE_VALUES)
    assert_holds_no_backend_call(logs.getvalue(), groups_api.calls)
    assert sentry.envelopes() == []


CHANGES_OF_A_MESSAGE = {
    "Delete": tap(DELETE_DATA, ZELDA_QUILL, ZELDAS_GROUP_CHAT),
    "Yes": tap(YES_DATA, ZELDA_QUILL, ZELDAS_GROUP_CHAT),
    "No": tap(NO_DATA, ZELDA_QUILL, ZELDAS_GROUP_CHAT),
    "a reply that edits": edit_in_group_chat(),
    "Pick an Account": tap(PICK_DATA, ZELDA_QUILL),
    "an Account": tap(TIN_DATA, ZELDA_QUILL),
}
REFUSED_CHANGE = EditMessageText(text=" ".join(GROUP_VALUES.values()), chat_id=1, message_id=7)


@pytest.mark.usefixtures("started_bot")
@pytest.mark.parametrize("update", CHANGES_OF_A_MESSAGE.values(), ids=CHANGES_OF_A_MESSAGE)
@pytest.mark.parametrize(
    ("refusal", "warnings_of_it"),
    [
        # The bot sends a new message then, and has nothing to log.
        pytest.param(
            TelegramBadRequest(REFUSED_CHANGE, f"Bad Request: no {REFUSED_CHANGE.text}"),
            [],
            id="can't change it",
        ),
        pytest.param(
            TelegramRetryAfter(REFUSED_CHANGE, f"Too Many: {REFUSED_CHANGE.text}", retry_after=61),
            ["Telegram made the bot wait too long to send a message"],
            id="too many messages",
        ),
    ],
)
async def test_no_log_line_about_a_change_that_telegram_refuses_holds_a_private_value(
    refusal: TelegramAPIError,
    warnings_of_it: list[str],
    update: Update,
    groups_api: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    sentry: FakeSentry,
    logs: LogOutput,
) -> None:
    start_error_tracker(EU_DSN, sentry)
    telegram.answer(AnswerCallbackQuery, True)
    telegram.fail(EditMessageText, refusal)
    groups_api.get(TRANSACTION_PATH).mock(return_value=read_transaction(UNTRACKED_EXPENSE))
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)

    await dispatcher.feed_update(bot, update)

    [change] = [call for call in telegram.calls if isinstance(call, EditMessageText)]
    sent_again = [
        call
        for call in telegram.calls
        if isinstance(call, SendMessage) and call.text == change.text
    ]
    assert len(sent_again) == (0 if warnings_of_it else 1)
    assert [line["message"] for line in logs.lines()] == warnings_of_it
    assert_holds_no_private_value(logs.getvalue(), ALL_PRIVATE_VALUES)
    assert_holds_no_backend_call(logs.getvalue(), groups_api.calls)
    assert sentry.envelopes() == []


@pytest.mark.usefixtures("started_bot")
async def test_no_log_line_about_a_private_line_that_telegram_refuses_holds_a_private_value(
    groups_api: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    sentry: FakeSentry,
    logs: LogOutput,
) -> None:
    start_error_tracker(EU_DSN, sentry)
    groups_api.get(WITH_CHAT_ID).mock(return_value=LINKED_TO_MILL)
    private_line = "Paid from your Sparstrumpf (default)"
    telegram.fail_sends(
        TO_ZELDA,
        TelegramForbiddenError(
            SendMessage(chat_id=TO_ZELDA, text=private_line), f"Forbidden: no {private_line}"
        ),
    )
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)

    await dispatcher.feed_update(bot, EXPENSE_UPDATE)

    refused = telegram.calls[-1]
    assert isinstance(refused, SendMessage)
    assert (refused.chat_id, refused.text) == (ZELDA_ID, private_line)
    [line] = logs.lines()
    assert line["message"] == "The bot couldn't send the private part of a reply"
    assert line["exception"][0]["type"] == "TelegramForbiddenError"
    assert_holds_no_private_value(logs.getvalue(), ALL_PRIVATE_VALUES)
    assert_holds_no_backend_call(logs.getvalue(), groups_api.calls)
    assert sentry.envelopes() == []


@pytest.mark.usefixtures("started_bot")
async def test_no_log_line_about_a_tap_that_telegram_takes_no_answer_to_holds_a_private_value(
    groups_api: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    sentry: FakeSentry,
    logs: LogOutput,
) -> None:
    start_error_tracker(EU_DSN, sentry)
    telegram.answer(EditMessageText, True)
    telegram.refuse(
        AnswerCallbackQuery, f"Bad Request: query is too old, {' '.join(GROUP_VALUES.values())}"
    )
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)

    await dispatcher.feed_update(bot, tap(DELETE_DATA, ZELDA_QUILL, ZELDAS_GROUP_CHAT))

    [line] = logs.lines()
    assert line["message"] == "The bot couldn't answer a tap"
    assert line["exception"][0]["type"] == "TelegramBadRequest"
    assert_holds_no_private_value(logs.getvalue(), ALL_PRIVATE_VALUES)
    assert_holds_no_backend_call(logs.getvalue(), groups_api.calls)
    assert sentry.envelopes() == []


ABOUT_TRANSACTIONS = [
    item for name, (item, _, _) in NOTIFICATIONS.items() if name.startswith(("trans", "untracked"))
]


@pytest.mark.usefixtures("started_bot")
@pytest.mark.parametrize(
    ("operation", "path", "warning"),
    [
        pytest.param(
            "leaseNotifications",
            "/v1/notifications",
            "The bot couldn't pull Notifications",
            id="pull",
        ),
        pytest.param(
            "ackNotifications",
            "/v1/notifications/acks",
            "The bot couldn't ack Notifications",
            id="ack",
        ),
    ],
)
@pytest.mark.parametrize(
    ("answer_to", "cause"),
    [
        *FAILED_CALLS,
        pytest.param(answer_unreadably, "ValidationError", id="unreadable answer"),
    ],
)
async def test_no_log_line_about_a_pull_or_an_ack_that_fails_holds_a_private_value(
    answer_to: Callable[[httpx.Request], httpx.Response],
    cause: str | None,
    operation: str,
    path: str,
    warning: str,
    groups_api: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    hand_time: TimeByHand,
    sentry: FakeSentry,
    logs: LogOutput,
) -> None:
    start_error_tracker(EU_DSN, sentry)
    # The first pull works, so the bot has every Notification in its hands when a call fails.
    first_pull = iter([leased(*ABOUT_TRANSACTIONS)])
    if operation == "leaseNotifications":
        groups_api.post("/v1/notifications/acks").mock(return_value=ACKED)
        failing = groups_api.get(path).mock(
            side_effect=lambda request: next(first_pull, None) or answer_to(request)
        )
    else:
        groups_api.get("/v1/notifications").mock(side_effect=lambda _: next(first_pull, leased()))
        failing = groups_api.post(path).mock(side_effect=answer_to)

    async with running_bot(bot, http_backend, hand_time, ZELDA_ID):
        await hand_time.move(2)

    assert len([call for call in telegram.calls if isinstance(call, SendMessage)]) == len(
        ABOUT_TRANSACTIONS
    )
    check_request(operation, failing.calls.last.request)
    warnings_of_it = [line for line in logs.lines() if line["level"] == "WARNING"]
    assert {line["message"] for line in warnings_of_it} == {warning}
    error, *causes = [error["type"] for error in warnings_of_it[0]["exception"]]
    assert error == "BackendError"
    # The answer to an ack has no body to read, so there only the status is wrong.
    if cause is not None and (operation, cause) != ("ackNotifications", "ValidationError"):
        assert causes[0] == cause
    assert_holds_no_private_value(logs.getvalue(), ALL_PRIVATE_VALUES)
    assert_holds_no_backend_call(logs.getvalue(), groups_api.calls)
    assert sentry.envelopes() == []


@pytest.mark.usefixtures("started_bot")
@pytest.mark.parametrize("update", MIGRATION, ids=["in the new chat", "in the old chat"])
@pytest.mark.parametrize(("answer_to", "cause"), FAILED_CALLS)
async def test_no_log_line_about_a_migration_that_fails_holds_a_private_value(
    answer_to: Callable[[httpx.Request], httpx.Response],
    cause: str | None,
    update: Update,
    groups_api: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    sentry: FakeSentry,
    logs: LogOutput,
) -> None:
    start_error_tracker(EU_DSN, sentry)
    failing = groups_api.put(WITH_OLD_CHAT_ID).mock(side_effect=answer_to)

    # Nobody is on the allowlist.
    await build_dispatcher(frozenset(), http_backend).feed_update(bot, update)

    check_request("migrateChat", failing.calls.last.request)
    assert telegram.calls == []
    [line] = logs.lines()
    assert (line["level"], line["message"]) == ("WARNING", "A move of a chat link failed")
    assert [error["type"] for error in line["exception"]][:2] == (
        ["BackendError", cause] if cause else ["BackendError"]
    )
    assert_holds_no_private_value(logs.getvalue(), ALL_PRIVATE_VALUES)
    assert_holds_no_backend_call(logs.getvalue(), groups_api.calls)
    assert sentry.envelopes() == []


@pytest.mark.usefixtures("started_bot")
async def test_no_log_line_about_a_notification_to_a_chat_with_a_new_id_holds_a_private_value(
    groups_api: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    hand_time: TimeByHand,
    sentry: FakeSentry,
    logs: LogOutput,
) -> None:
    start_error_tracker(EU_DSN, sentry)
    old_chat_id = str(OLD_CHAT["id"])
    text = f"{MEMBER_NAME} joined Windmuehle"
    pulled = member_joined(MEMBER_NAME, "Windmuehle", chat=old_chat_id)
    # After a refused move, the bot tries again only when the Notification comes back.
    pulls = {0: leased(pulled), 300: leased(pulled)}
    groups_api.get("/v1/notifications").mock(
        side_effect=lambda _: pulls.pop(int(hand_time.now), leased())
    )
    move = groups_api.put(WITH_OLD_CHAT_ID).mock(
        side_effect=[
            answer(400, {"path": WITH_OLD_CHAT_ID}),
            problem(401, "invalid_api_key", detail=f"no: {old_chat_id} Tulpenplatz"),
            LINKED_TO_MILL,
        ]
    )
    ack = groups_api.post("/v1/notifications/acks").mock(return_value=ACKED)
    telegram.fail_sends(
        old_chat_id,
        TelegramMigrateToChat(
            SendMessage(chat_id=old_chat_id, text=text),
            f"Bad Request: Tulpenplatz was upgraded, no {text}",
            migrate_to_chat_id=int(TO_CHAT),
        ),
    )

    async with running_bot(bot, http_backend, hand_time, ZELDA_ID):
        for _ in range(152):
            await hand_time.move(2)

    messages = [call for call in telegram.calls if isinstance(call, SendMessage)]
    assert [(call.chat_id, call.text) for call in messages] == [
        (old_chat_id, text),
        (TO_CHAT, text),
    ]
    assert len(move.calls) == 3
    check_request("migrateChat", move.calls.last.request)
    assert json.loads(ack.calls.last.request.content) == {
        "acks": [{"id": pulled["id"], "result": "delivered"}]
    }
    assert logs.messages("WARNING") == ["A Notification wasn't sent"]
    assert_holds_no_private_value(logs.getvalue(), ALL_PRIVATE_VALUES)
    assert_holds_no_backend_call(logs.getvalue(), groups_api.calls)
    assert sentry.envelopes() == []


@pytest.mark.usefixtures("started_bot")
async def test_the_lines_of_the_http_client_hold_no_url_even_when_they_are_on(
    groups_api: respx.MockRouter,
    bot: Bot,
    http_backend: HttpBackendClient,
    logs: LogOutput,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # httpx writes the URL of each request in an INFO line, which production turns off.
    caplog.set_level(logging.INFO, logger="httpx")
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)

    await dispatcher.feed_update(bot, in_group_chat(START_IN_CHAT))

    assert f"{BACKEND_URL}{WITH_CHAT_ID}" in caplog.text
    assert [line["logger"] for line in logs.lines()] == ["httpx"] * len(groups_api.calls)
    assert_holds_no_private_value(logs.getvalue(), ALL_PRIVATE_VALUES)
    assert_holds_no_backend_call(logs.getvalue(), groups_api.calls)


@pytest.mark.parametrize("name", ALL_PRIVATE_VALUES)
def test_the_check_fails_when_a_log_line_holds_a_private_value(name: str, logs: LogOutput) -> None:
    logging.getLogger("kitty_bot.x").info("recorded %s", ALL_PRIVATE_VALUES[name])

    with pytest.raises(AssertionError, match=re.escape(repr(name))):
        assert_holds_no_private_value(logs.getvalue(), ALL_PRIVATE_VALUES)


# The ids are internal, so no other check finds these bodies.
A_CALL = Call(
    httpx.Request("POST", f"{BACKEND_URL}/v1/x", json={"ids": [FLAT_GROUP_ID, None]}),
    httpx.Response(200, json={"lost": [FLAT_GROUP_ID]}),
)


@pytest.mark.parametrize(
    ("logged", "found"),
    [
        pytest.param(A_CALL.request.url, "URL", id="URL"),
        pytest.param(A_CALL.request.url.path, "URL", id="path"),
        pytest.param(A_CALL.request.content, "request body", id="request"),
        pytest.param(A_CALL.response.text, "response body", id="response"),
        pytest.param(A_CALL.response.json(), "response body", id="response as a dict"),
    ],
)
def test_the_check_fails_when_a_log_line_holds_a_backend_call(
    logged: object, found: str, logs: LogOutput
) -> None:
    logging.getLogger("kitty_bot.x").info("called %s", logged)

    with pytest.raises(AssertionError, match=f"The output holds a {found}"):
        assert_holds_no_backend_call(logs.getvalue(), [A_CALL])
