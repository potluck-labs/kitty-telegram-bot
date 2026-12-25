"""What every command that records a Transaction does the same way.

A handler reads the directory once, finds its names, and calls `read_moment`. With no problems, it
builds the request and hands it to `record`, with the replies to the refusals that it knows.
"""

import logging
from collections.abc import Mapping
from datetime import datetime

from kitty_bot.backend import BackendError
from kitty_bot.channel_api.models import Directory, TransactionRequest
from kitty_bot.command_call import CommandCall
from kitty_bot.drafts import (
    CommandProblemKind,
    DraftProblem,
    ExpenseDraft,
    IncomeDraft,
    TransferDraft,
)
from kitty_bot.happened_at import DateProblem, DateProblemKind, read_happened_at
from kitty_bot.receipts import write_receipt
from kitty_bot.usage import usage_reply

logger = logging.getLogger(__name__)

NOT_CONFIRMED = (
    "I couldn't confirm that this was recorded. Check /account before you send it again."
)

type RecordingDraft = ExpenseDraft | TransferDraft | IncomeDraft


def read_moment(call: CommandCall[RecordingDraft], directory: Directory) -> datetime | DraftProblem:
    """Give the moment that `on:` means in the sender's time zone, or the message's send time."""
    if call.draft.on is None:
        return call.message.date
    moment = read_happened_at(call.draft.on, call.message.date, directory.time_zone)
    return DraftProblem.of(moment) if isinstance(moment, DateProblem) else moment


def problems_in(*found: object) -> list[DraftProblem]:
    """List the problems among what a handler looked up, in the same order."""
    return [each for each in found if isinstance(each, DraftProblem)]


async def record(
    call: CommandCall[RecordingDraft],
    request: TransactionRequest,
    replies_by_code: Mapping[str, str],
) -> str:
    """Record the Transaction, and reply with its receipt.

    `replies_by_code` has the reply to each code, of the answer or of a field, that the command
    explains. This adds the replies to `happened_at_in_future` and `note_too_long`. Any other code
    raises the BackendError again.

    An answer without a code doesn't say if the backend recorded the Transaction. A command that
    the sender sends again has a new key, so the reply asks them to check first.
    """
    try:
        transaction = await call.backend.create_transaction(
            call.actor, request, idempotency_key=call.idempotency_key
        )
    except BackendError as error:
        if error.code is None:
            logger.warning("A command failed", exc_info=True, extra={"backend_code": None})
            return NOT_CONFIRMED
        # Without `on:`, the send time is in the future only if a clock is wrong, so the sender
        # can't fix it.
        if call.draft.on is not None and "happened_at_in_future" in error.field_codes:
            in_future = DraftProblem(kind=DateProblemKind.IN_FUTURE, input=call.draft.on)
            return usage_reply(call.draft, in_future)
        if "note_too_long" in error.field_codes:
            too_long = DraftProblem(kind=CommandProblemKind.NOTE_TOO_LONG, input="note:")
            return usage_reply(call.draft, too_long)
        for code, reply in replies_by_code.items():
            if code == error.code or code in error.field_codes:
                return reply
        raise
    return write_receipt(transaction)
