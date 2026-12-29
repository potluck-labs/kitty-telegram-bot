"""What every command that records a Transaction does the same way.

A handler reads the directory once, finds its names, and calls `read_moment`. With no problems, it
builds the request and hands it to `record`, with the replies to the refusals that it knows.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from kitty_bot.backend import BackendError
from kitty_bot.channel_api.models import Directory, DirectoryAccount, TransactionRequest
from kitty_bot.command_call import CommandCall, Reply
from kitty_bot.drafts import (
    CommandProblemKind,
    DraftProblem,
    ExpenseDraft,
    IncomeDraft,
    TransferDraft,
    TwoMemberDraft,
)
from kitty_bot.group_chats import is_in_group_chat
from kitty_bot.happened_at import DateProblem, DateProblemKind, read_happened_at
from kitty_bot.private_line import write_private_line
from kitty_bot.receipts import write_receipt
from kitty_bot.resolver import (
    closed_account_problem,
    default_account,
    untracked_money_problem,
)
from kitty_bot.transaction_buttons import receipt_buttons

logger = logging.getLogger(__name__)

NOT_CONFIRMED = "I couldn't confirm that this was recorded."

type RecordingDraft = ExpenseDraft | TransferDraft | IncomeDraft | TwoMemberDraft


@dataclass(frozen=True, repr=False)
class ReadyRequest:
    """What a command asks the backend for, and what a refusal of it means.

    It holds personal data, so `repr` shows none of it.
    """

    # The sender's.
    directory: Directory
    request: TransactionRequest
    # The reply to each code, of the answer or of a field, that the command explains.
    replies_by_code: Mapping[str, str]


def read_moment(call: CommandCall[RecordingDraft], directory: Directory) -> datetime | DraftProblem:
    """Give the moment that `on:` means in the sender's time zone, or the message's send time."""
    if call.draft.on is None:
        return call.message.date
    moment = read_happened_at(call.draft.on, call.message.date, directory.time_zone)
    return DraftProblem.of(moment) if isinstance(moment, DateProblem) else moment


def read_new_moment(
    call: CommandCall[RecordingDraft], directory: Directory
) -> datetime | DraftProblem | None:
    """Give the moment that `on:` means in an edit, or `None` to keep the date."""
    return None if call.draft.on is None else read_moment(call, directory)


def problems_in(*found: object) -> list[DraftProblem]:
    """List the problems among what a handler looked up, in the same order."""
    return [each for each in found if isinstance(each, DraftProblem)]


def replies_about_account(
    call: CommandCall[RecordingDraft],
    directory: Directory,
    account: DirectoryAccount | None,
    typed: str | None,
) -> dict[str, str]:
    """Give the replies when the backend refuses the sender's Account, for `record`.

    `typed` is what named the Account. Without a name, the backend uses the Default Account, and a
    new User has none.
    """
    used = account or default_account(directory)
    if used is None:
        return {}
    name = typed or ""
    return {
        "account_closed": call.usage_reply(closed_account_problem(used, name)),
        "account_is_untracked": call.usage_reply(untracked_money_problem(directory, name)),
    }


async def record(
    call: CommandCall[RecordingDraft],
    directory: Directory,
    request: TransactionRequest,
    replies_by_code: Mapping[str, str],
) -> str | Reply:
    """Record the Transaction, and reply with its receipt and the buttons that change it.

    In a group chat, the receipt shows no Account, and only the sender gets a line about their own.

    `replies_by_code` has the reply to each code, of the answer or of a field, that the command
    explains. `explain_refusal` adds two. Any other code raises the BackendError again.

    After an unconfirmed error, the backend may have recorded the Transaction. A command that the
    sender sends again has a new key, so the reply asks them to check first.
    """
    try:
        transaction = await call.backend.create_transaction(
            call.actor, request, idempotency_key=call.idempotency_key
        )
    except BackendError as error:
        if error.is_unconfirmed:
            logger.warning("A command failed", exc_info=True, extra={"backend_code": error.code})
            return f"{NOT_CONFIRMED} {await say_where_to_check(call)}"
        if reply := explain_refusal(call, error, replies_by_code):
            return reply
        raise
    if not is_in_group_chat(call.message):
        return Reply(write_receipt(transaction), receipt_buttons(transaction))
    return Reply(
        write_receipt(transaction, for_group_chat=True),
        receipt_buttons(transaction),
        private_text=write_private_line(transaction, directory),
    )


async def say_where_to_check(call: CommandCall[Any]) -> str:
    """Name the commands that show if the backend saved something.

    `/account` alone isn't enough, because a shared Expense often changes no Account of the sender.
    In a group chat, a command names the bot (ADR 0008), and `/account` doesn't work.
    """
    if not is_in_group_chat(call.message):
        return "Check /balance or /account before you send it again."
    return (
        f"Check /balance@{(await call.bot.me()).username} here, or /account in our private chat,"
        " before you send it again."
    )


def explain_refusal(
    call: CommandCall[RecordingDraft], error: BackendError, replies_by_code: Mapping[str, str]
) -> str | None:
    """Give the reply to a refusal, or `None` for a code that the command doesn't explain.

    This adds the replies to `happened_at_in_future` and `note_too_long` to `replies_by_code`.
    """
    # Without `on:`, the send time is in the future only if a clock is wrong, so the sender can't
    # fix it.
    if call.draft.on is not None and "happened_at_in_future" in error.field_codes:
        in_future = DraftProblem(kind=DateProblemKind.IN_FUTURE, input=call.draft.on)
        return call.usage_reply(in_future)
    if "note_too_long" in error.field_codes:
        too_long = DraftProblem(kind=CommandProblemKind.NOTE_TOO_LONG, input="note:")
        return call.usage_reply(too_long)
    return error.pick_reply(replies_by_code)
