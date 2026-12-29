"""Whole updates with `/settle`, in a group chat and in the private chat.

Ana shares Flat 3B with Ben and Cara, and Lisbon trip with Ben. The Default Account of the sender
is Cash.
"""

import pytest
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.utils.formatting import sizeof

from tests.harness.backend import (
    BANK,
    CASH,
    FLAT_GROUP_ID,
    LISBON_GROUP,
    REVOLUT,
    SENT_AT,
    FakeBackend,
    Write,
    balance_line,
    chat_link,
    flat_group,
    flat_member_id,
    problem,
    settlement,
    untracked_money,
)
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import (
    ANA,
    BEN,
    PRIVATE,
    TELEGRAM_GROUP,
    send,
    sent,
    sent_to_group,
    sent_to_group_and_sender,
)

pytestmark = pytest.mark.usefixtures("started_bot", "groups")

UNTRACKED = untracked_money(0)
PEOPLE = {"Ana": ANA, "Ben": BEN}
EVERYONE = frozenset({5550001, 5550002})
GROUP_KEY = "tg:-1001234567890:7"


@pytest.fixture
def groups(backend: FakeBackend) -> None:
    """Link the chat to Flat 3B. The sender is Ana."""
    backend.answer_chat(chat_link("Flat 3B"))
    backend.answer_directory(
        CASH, BANK, REVOLUT, UNTRACKED, more_groups=[flat_group(), LISBON_GROUP]
    )


def request_body(
    payer: str, payee: str, amount: int, balance: str, **others: object
) -> dict[str, object]:
    """Build the request of a Settlement in Flat 3B that someone sent in its chat."""
    return {
        "kind": "settlement",
        "amount": amount,
        "group_id": FLAT_GROUP_ID,
        "payer_member_id": flat_member_id(payer),
        "payee_member_id": flat_member_id(payee),
        "balance": balance,
        "happened_at": SENT_AT,
        "origin_chat_id": "-1001234567890",
    } | others


@pytest.mark.parametrize(
    ("sender", "text", "body", "account", "receipt", "private_line"),
    [
        pytest.param(
            "Ben",
            "/settle 23.40 @ana shared",
            request_body("Ben", "Ana", 2340, "shared"),
            CASH,
            "Settlement €23.40\nPaid by Ben to Ana\nAgainst the Shared balance\n24 Nov 2025",
            "Paid from your Cash (default)",
            id="the sender pays",
        ),
        pytest.param(
            "Ben",
            "/settle 50 @ana loan from:bank",
            request_body("Ben", "Ana", 5000, "loan", account_id=BANK["id"]),
            BANK,
            "Settlement €50.00\nPaid by Ben to Ana\nAgainst the Loan balance\n24 Nov 2025",
            "Paid from your Bank",
            id="the sender pays from an account",
        ),
        pytest.param(
            "Ana",
            "/settle 23.40 me shared by:@ben",
            request_body("Ben", "Ana", 2340, "shared"),
            CASH,
            "Settlement €23.40\nPaid by Ben to Ana\nAgainst the Shared balance\n24 Nov 2025",
            "Received into your Cash (default)",
            id="the sender receives",
        ),
        pytest.param(
            "Ana",
            "/settle 23.40 me shared by:@ben into:bank",
            request_body("Ben", "Ana", 2340, "shared", account_id=BANK["id"]),
            BANK,
            "Settlement €23.40\nPaid by Ben to Ana\nAgainst the Shared balance\n24 Nov 2025",
            "Received into your Bank",
            id="the sender receives into an account",
        ),
    ],
)
async def test_a_settlement_with_a_typed_balance_in_a_group_chat_reads_no_balances(
    sender: str,
    text: str,
    body: dict[str, object],
    account: dict[str, object],
    receipt: str,
    private_line: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_directory(CASH, BANK, UNTRACKED, more_groups=[flat_group(me=sender)])
    amount, balance = int(str(body["amount"])), str(body["balance"])
    backend.answer_transaction(
        settlement(
            "Ben", "Ana", amount=amount, balance=balance, recorded_by=sender, own_account=account
        )
    )

    await send(text, bot, backend, TELEGRAM_GROUP, sender=PEOPLE[sender], allowed_users=EVERYONE)

    assert backend.calls == ["getChat", "getDirectory", "createTransaction"]
    assert backend.writes == [Write(body, GROUP_KEY)]
    in_chat, private = sent_to_group_and_sender(telegram, PEOPLE[sender])
    assert in_chat.text == receipt
    assert private.text == private_line
    assert logs.getvalue() == ""


@pytest.mark.parametrize(
    ("text", "body", "recorded", "receipt"),
    [
        pytest.param(
            "/settle 15 @cara shared in:flat3b",
            request_body("Ana", "Cara", 1500, "shared"),
            settlement("Ana", "Cara", amount=1500, own_account=CASH),
            "Settlement €15.00\nGroup: Flat 3B\nPaid by Ana to Cara\nAgainst the Shared balance\n"
            "Your Account: Cash\n24 Nov 2025",
            id="the command names the group",
        ),
        pytest.param(
            "/settle 50 me LOAN by:dad into:bank on:23.11 note:for the deposit",
            request_body(
                "Dad",
                "Ana",
                5000,
                "loan",
                account_id=BANK["id"],
                note="for the deposit",
                happened_at="2025-11-23T11:00:00Z",
            ),
            settlement(
                "Dad",
                "Ana",
                balance="loan",
                recorded_by="Ana",
                own_account=BANK,
                note="for the deposit",
            )
            | {"happened_at": "2025-11-23T11:00:00Z", "happened_on": "2025-11-23"},
            "Settlement €50.00\nGroup: Flat 3B\nPaid by Dad to Ana\nAgainst the Loan balance\n"
            "Your Account: Bank\n23 Nov 2025\nNote: for the deposit",
            id="a placeholder member pays, with every option",
        ),
    ],
)
async def test_a_settlement_with_a_typed_balance_in_the_private_chat_reads_no_balances(
    text: str,
    body: dict[str, object],
    recorded: dict[str, object],
    receipt: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    groups = [flat_group(placeholders=["Dad"]), LISBON_GROUP]
    backend.answer_directory(CASH, BANK, UNTRACKED, more_groups=groups)
    backend.answer_transaction(recorded)

    await send(text, bot, backend)

    assert backend.calls == ["getDirectory", "createTransaction"]
    assert backend.writes == [Write(body | {"origin_chat_id": "5550001"}, "tg:5550001:7")]
    [reply] = sent(telegram)
    assert reply.text == receipt


# What each case adds to the balance that the bot must use. A debt the other way, or one between
# other Members, changes nothing.
@pytest.mark.parametrize(
    "others",
    [
        pytest.param([], id="no other debt"),
        pytest.param([("Ana", "Ben")], id="the payee owes on the other balance"),
        pytest.param([("Ben", "Cara"), ("Cara", "Ana")], id="other debts of the two"),
    ],
)
@pytest.mark.parametrize(
    ("sender", "text"), [("Ben", "/settle 23.40 @ana"), ("Ana", "/settle 23.40 me by:@ben")]
)
@pytest.mark.parametrize(("balance", "other"), [("shared", "loan"), ("loan", "shared")])
async def test_a_settlement_uses_the_one_balance_where_the_payer_owes_the_payee(
    balance: str,
    other: str,
    sender: str,
    text: str,
    others: list[tuple[str, str]],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_directory(CASH, BANK, UNTRACKED, more_groups=[flat_group(me=sender)])
    backend.answer_group_balances(
        *(balance_line(debtor, creditor, 900, kind=other) for debtor, creditor in others),
        # Less than what Ben pays, so the balance flips.
        balance_line("Ben", "Ana", 1200, kind=balance),
    )
    backend.answer_transaction(
        settlement("Ben", "Ana", amount=2340, balance=balance, recorded_by=sender, own_account=CASH)
    )

    await send(text, bot, backend, TELEGRAM_GROUP, sender=PEOPLE[sender], allowed_users=EVERYONE)

    assert backend.calls == ["getChat", "getDirectory", "getGroupBalances", "createTransaction"]
    assert backend.writes == [Write(request_body("Ben", "Ana", 2340, balance), GROUP_KEY)]
    receipt, _ = sent_to_group_and_sender(telegram, PEOPLE[sender])
    assert receipt.text == (
        "Settlement €23.40\nPaid by Ben to Ana\n"
        f"Against the {balance.capitalize()} balance\n24 Nov 2025"
    )


BEN_OWES_ON_BOTH = [
    balance_line("Ben", "Ana", 1234),
    balance_line("Ben", "Ana", 5000, kind="loan"),
]
BEN_OWES_SHARED = [balance_line("Ben", "Ana", 2000)]
BEN_OWES_CARA = [balance_line("Ben", "Cara", 2000)]
SETTLE = "/settle@kitty_test_bot"


# Ana is the payee in every reply, and Ben is the payer. So a debt of Ana is the wrong way around.
@pytest.mark.parametrize(
    ("sender", "text", "lines", "reply"),
    [
        pytest.param(
            "Ben",
            "/settle 20 @ana",
            BEN_OWES_ON_BOTH,
            "This can pay back either balance, so nothing was recorded.\n"
            "You owe Ana €12.34\nYou owe Ana €50.00 in Loans\n\n"
            "Send the one that you mean:\n"
            f"{SETTLE} 20 @ana shared\n{SETTLE} 20 @ana loan",
            id="on both",
        ),
        pytest.param(
            "Ana",
            "/settle 20.50 me by:@ben into:bank on:yesterday note:thanks: a lot",
            BEN_OWES_ON_BOTH,
            "This can pay back either balance, so nothing was recorded.\n"
            "Ben owes you €12.34\nBen owes you €50.00 in Loans\n\n"
            "Send the one that you mean:\n"
            f"{SETTLE} 20.50 me shared by:@ben into:bank on:yesterday note:thanks: a lot\n"
            f"{SETTLE} 20.50 me loan by:@ben into:bank on:yesterday note:thanks: a lot",
            id="on both, with by and every option",
        ),
        pytest.param(
            "Ana",
            "/settle 20 @ben",
            BEN_OWES_SHARED,
            "You owe Ben nothing in Flat 3B, so this would open a new balance."
            " Nothing was recorded.\nBen owes you €20.00\n\n"
            f"If Ben paid you, send:\n{SETTLE} 20 me by:@ben",
            id="the payee owes",
        ),
        pytest.param(
            "Ben",
            "/settle 20 me by:@ana",
            BEN_OWES_SHARED,
            "Ana owes you nothing in Flat 3B, so this would open a new balance."
            " Nothing was recorded.\nYou owe Ana €20.00\n\n"
            f"If you paid Ana, send:\n{SETTLE} 20 @ana",
            id="the payee owes, with by",
        ),
        pytest.param(
            "Ana",
            "/settle 20 @ben from:my bank in:Flat 3B on:23.11 note:thanks",
            BEN_OWES_SHARED,
            "You owe Ben nothing in Flat 3B, so this would open a new balance."
            " Nothing was recorded.\nBen owes you €20.00\n\n"
            "If Ben paid you, send:\n"
            f"{SETTLE} 20 me by:@ben into:my-bank in:flat-3b on:23.11 note:thanks",
            id="the payee owes, and the account changes its side",
        ),
        # Without the balance in the command, the bot would ask for it next.
        pytest.param(
            "Ana",
            "/settle 20 @ben",
            BEN_OWES_ON_BOTH,
            "You owe Ben nothing in Flat 3B, so this would open a new balance."
            " Nothing was recorded.\nBen owes you €12.34\nBen owes you €50.00 in Loans\n\n"
            "If Ben paid you, send the one that you mean:\n"
            f"{SETTLE} 20 me shared by:@ben\n{SETTLE} 20 me loan by:@ben",
            id="the payee owes on both",
        ),
        pytest.param(
            "Ben",
            "/settle 20 @ana",
            BEN_OWES_CARA,
            "You and Ana owe each other nothing in Flat 3B, so this would open a new balance."
            " Nothing was recorded.\n\nTo record it anyway, name the balance:\n"
            f"{SETTLE} 20 @ana shared\n{SETTLE} 20 @ana loan",
            id="nobody owes",
        ),
        pytest.param(
            "Ana",
            "/settle 20 me by:@ben",
            [],
            "You and Ben owe each other nothing in Flat 3B, so this would open a new balance."
            " Nothing was recorded.\n\nTo record it anyway, name the balance:\n"
            f"{SETTLE} 20 me shared by:@ben\n{SETTLE} 20 me loan by:@ben",
            id="nobody owes, with by",
        ),
    ],
)
async def test_a_settlement_without_one_open_balance_is_not_recorded(
    sender: str,
    text: str,
    lines: list[dict[str, object]],
    reply: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    my_bank = BANK | {"name": "My bank"}
    backend.answer_directory(CASH, BANK, my_bank, UNTRACKED, more_groups=[flat_group(me=sender)])
    backend.answer_group_balances(*lines)

    await send(text, bot, backend, TELEGRAM_GROUP, sender=PEOPLE[sender], allowed_users=EVERYONE)

    assert backend.calls == ["getChat", "getDirectory", "getGroupBalances"]
    assert backend.writes == []
    assert sent_to_group(telegram).text == reply
    assert logs.getvalue() == ""


# Telegram names someone without a username by a tap-to-mention, which copied text loses.
@pytest.mark.parametrize("chat", [TELEGRAM_GROUP, PRIVATE], ids=["group chat", "private chat"])
@pytest.mark.parametrize(
    ("text", "name", "is_open", "command", "payer", "payee", "balance"),
    [
        pytest.param(
            "/settle 1234.50 {} in:Flat 3B",
            "Eva Novak",
            True,
            "/settle 1234.50 me by:Eva-Novak in:flat-3b",
            "Eva Novak",
            "Ana",
            "shared",
            id="the other way around",
        ),
        pytest.param(
            "/settle 1234.50 me by:{} in:Flat 3B",
            "Eva by: Novak",
            True,
            "/settle 1234.50 Eva-by-Novak in:flat-3b",
            "Ana",
            "Eva by: Novak",
            "shared",
            id="the other way around with by, and a name that looks like an option",
        ),
        pytest.param(
            "/settle 1234.50 {}",
            "Eva Novak",
            False,
            "/settle 1234.50 Eva-Novak loan",
            "Ana",
            "Eva Novak",
            "loan",
            id="nobody owes",
        ),
        pytest.param(
            "/settle 1234.50 me by:{}",
            "Eva Novak",
            False,
            "/settle 1234.50 me loan by:Eva-Novak",
            "Eva Novak",
            "Ana",
            "loan",
            id="nobody owes, with by",
        ),
    ],
)
async def test_a_copied_command_from_the_reply_works_for_a_member_without_a_username(
    text: str,
    name: str,
    is_open: bool,
    command: str,
    payer: str,
    payee: str,
    balance: str,
    chat: dict[str, object],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    groups = [flat_group(placeholders=[name]), LISBON_GROUP]
    backend.answer_directory(CASH, BANK, UNTRACKED, more_groups=groups)
    if is_open:
        backend.answer_group_balances(balance_line(payer, payee, 2000))
    backend.answer_transaction(settlement(payer, payee, recorded_by="Ana", own_account=CASH))

    await send(text.format(name), bot, backend, chat, mentions=[name])

    assert backend.writes == []
    [reply] = telegram.calls
    assert isinstance(reply, SendMessage)
    copied = reply.text.splitlines()[-1]
    assert copied.replace("@kitty_test_bot", "") == command

    await send(copied, bot, backend, chat)

    body = request_body(payer, payee, 123450, balance, origin_chat_id=str(chat["id"]))
    assert [write.body for write in backend.writes] == [body]


# Each name still finds the same thing, because the match key ignores what makes it long.
@pytest.mark.parametrize(
    ("text", "command"),
    [
        pytest.param(f"by:b{'-' * 3700}en", "me by:ben", id="hyphens in a Member"),
        pytest.param(f"by:b{chr(0x301) * 3700}en", "me by:ben", id="accents in a Member"),
        pytest.param(
            f"by:@ben into:ba{chr(0x301) * 3700}nk", "me by:@ben into:bank", id="an Account"
        ),
        # Everyone in a group chat reads the reply, so it never completes the name of an Account.
        pytest.param(
            f"by:@ben into:c{chr(0x301) * 3700}a", "me by:@ben into:ca", id="a part of an Account"
        ),
        pytest.param(f"by:@ben in:flat{chr(0x301) * 3700}3b", "me by:@ben in:flat3b", id="a Group"),
        pytest.param(
            f"by:@ben on:23.11{' ' * 3700}18:30", "me by:@ben on:23.11 18:30", id="a date"
        ),
    ],
)
async def test_the_commands_in_the_reply_fit_in_one_message_with_a_very_long_input(
    text: str, command: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(f"/settle 20 me {text}", bot, backend, TELEGRAM_GROUP)

    reply = sent_to_group(telegram).text
    assert sizeof(reply) <= 4096
    start, _, options = command.partition(" ")
    assert reply.splitlines()[-2:] == [
        f"{SETTLE} 20 {start} {balance} {options}" for balance in ("shared", "loan")
    ]


async def test_a_settlement_is_not_recorded_when_the_balances_do_not_load(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.refuse_group_balances(problem(404, "not_found"))

    await send("/settle 23.40 @ben", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory", "getGroupBalances"]
    assert backend.writes == []
    assert sent_to_group(telegram).text == (
        "Something went wrong on our side. Please send your command again shortly."
    )
    assert logs.messages("WARNING") == ["A command failed"]


USAGE = (
    "\n\nUsage: /settle@kitty_test_bot <amount> <payee> [shared|loan]"
    " [by:] [from:] [into:] [in:] [on:] [note:]\n"
    "Example: /settle@kitty_test_bot 23.40 @ana"
)
PRIVATE_USAGE = USAGE.replace("@kitty_test_bot", "")
SAME_MEMBER = "The same Member is on both sides. Without by:, the money comes from you."
NOT_A_SIDE = "You are on neither side. Only one of the two Members can record this."
NOT_THE_GIVER = "from: works only when the money comes from you. If you received it, use into:."
NOT_THE_RECEIVER = "into: works only when you received the money. If it comes from you, use from:."


# Every command is from Ana. These problems come before a look at the balances.
@pytest.mark.parametrize("chat", [TELEGRAM_GROUP, PRIVATE], ids=["group chat", "private chat"])
@pytest.mark.parametrize(
    ("text", "explanation"),
    [
        pytest.param("/settle 20 me", SAME_MEMBER, id="the sender on both sides"),
        pytest.param("/settle 20 @ben by:ben in:flat3b", SAME_MEMBER, id="another on both sides"),
        pytest.param("/settle 20 @ben shared by:@cara", NOT_A_SIDE, id="two other members"),
        pytest.param("/settle 20 @cara into:bank", NOT_THE_RECEIVER, id="a payer uses into"),
        pytest.param("/settle 20 me by:@cara from:bank", NOT_THE_GIVER, id="a payee uses from"),
        pytest.param(
            "/settle 20 @cara lent",
            'The command has no place for "lent".'
            " Type a name with hyphens instead of spaces, such as eating-out.",
            id="no such balance",
        ),
    ],
)
async def test_a_settlement_with_a_problem_is_not_recorded(
    text: str,
    explanation: str,
    chat: dict[str, object],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    await send(text, bot, backend, chat)

    assert {"getGroupBalances", "createTransaction"}.isdisjoint(backend.calls)
    [reply] = telegram.calls
    assert isinstance(reply, SendMessage)
    usage = USAGE if chat is TELEGRAM_GROUP else PRIVATE_USAGE
    assert reply.text == f"{explanation}{usage}"
    assert logs.getvalue() == ""


async def test_a_settlement_that_the_backend_refuses_gets_its_own_reply(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_transaction(
        problem(422, "validation_failed", {"payee_member_id": "member_not_in_group"})
    )

    await send("/settle 20 @ben shared", bot, backend, TELEGRAM_GROUP)

    assert sent_to_group(telegram).text == (
        "Someone in this command is no longer a Member of Flat 3B. Send the command again."
    )
