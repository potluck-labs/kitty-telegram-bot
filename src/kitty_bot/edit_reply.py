"""The reply to the message of the Edit button. It replaces the whole Transaction.

A reply is an edit only if the message that it replies to has a reference (see edit_message.py). The
same command without a reply records a new Transaction. Anyone may reply, and the backend checks
their rights. The Group comes from the Transaction and never from the chat.

The receipt changes in place, by the chat id of the reference. The chat of the reply can have a new
id, and there the same message id could be another message.
"""

import logging
from collections.abc import Awaitable, Callable, Iterable, Sequence
from datetime import datetime
from functools import partial
from typing import Any, NamedTuple

from aiogram import Bot, Router
from aiogram.enums import ChatType
from aiogram.types import Message, User
from aiogram.utils.formatting import sizeof

from kitty_bot.backend import BackendClient, BackendError
from kitty_bot.channel_api.models import Transaction
from kitty_bot.command_answers import (
    build_call,
    run_handler,
    send_privately,
    send_reply,
    usage_of,
)
from kitty_bot.command_call import CommandCall, Reply
from kitty_bot.command_list import Chats, Command, read_command
from kitty_bot.drafts import (
    CommandDraft,
    CommandProblemKind,
    DraftProblem,
)
from kitty_bot.edit_button import CANT_EDIT_HERE
from kitty_bot.edit_message import EditReference, read_reference
from kitty_bot.expense import read_expense_edit
from kitty_bot.group_chats import is_in_group_chat
from kitty_bot.private_line import write_private_line
from kitty_bot.receipt_messages import ReceiptMessage, topic_of
from kitty_bot.receipts import write_receipt
from kitty_bot.recording import ReadyRequest, explain_refusal, say_where_to_check
from kitty_bot.transaction_buttons import receipt_buttons
from kitty_bot.transaction_taps import REPLIES_BY_CODE
from kitty_bot.transactions import is_deleted, own_account
from kitty_bot.utf16 import MOST_MESSAGE_UNITS

logger = logging.getLogger(__name__)

# Sent on its own, or as a reply to an answer of the bot, the command records another Transaction.
REPLY_AGAIN = (
    "To edit the Transaction, reply to the message with the command again, not to this one."
)
HINT = f"Nothing was changed. Copy the whole command, change it, and send it.\n\n{REPLY_AGAIN}"
NOT_CONFIRMED = "I couldn't confirm that this edit was saved."
SAVED_BUT_NOT_SHOWN = (
    "Your edit was saved, but Telegram didn't let me change the receipt."
    " Tap a button on the receipt to see the Transaction as it is now."
)
CHANGED_SINCE = (
    "This Transaction has changed since you tapped Edit, so your edit wasn't saved."
    " Tap Edit again to change it. This is how it is now:"
)
DELETED_SINCE = "This Transaction was deleted, so your edit wasn't saved."
FORMER_MEMBER = (
    "A Former Member has a part in this Transaction, so an edit can't change their part."
    " Nothing was changed."
)


def edit_reply_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    router.message.register(answer_edit, read_edit)
    router.message.register(give_hint, needs_hint)
    return router


def read_edit(message: Message, commands: Iterable[Command]) -> dict[str, Any]:
    """Read a command that edits into arguments for `answer_edit`.

    Any other message gives an empty dict, which aiogram takes as "not for this handler".
    """
    reference = read_reference(message)
    command = read_command(message, commands) if reference else {}
    return command | {"reference": reference} if command else {}


def needs_hint(message: Message, commands: Iterable[Command]) -> bool:
    """Say if this replies to a command to copy, but with something else than a command.

    In a group chat, the bot drops such a message (ADR 0008).
    """
    return (
        message.chat.type == ChatType.PRIVATE
        and read_reference(message) is not None
        and not read_command(message, commands)
    )


async def give_hint(message: Message) -> None:
    """Say how to edit, without a request to the backend."""
    await message.answer(HINT)


async def answer_edit(
    message: Message,
    draft: CommandDraft,
    command: Command,
    chat: Chats,
    reference: EditReference,
    commands: Sequence[Command],
    bot: Bot,
    event_from_user: User,
    backend: BackendClient,
    clock: Callable[[], datetime],
    wait: Callable[[float], Awaitable[None]],
) -> None:
    """Change the receipt to the new revision, or say why nothing changed."""
    call = await build_call(message, draft, command, chat, bot, event_from_user, backend, clock)
    receipt = ReceiptMessage(
        bot,
        reference.chat_id,
        reference.message_id,
        in_group_chat=is_in_group_chat(message),
        topic=topic_of(message),
        wait=wait,
    )
    save = partial(
        _save, sent=command, chat=chat, commands=commands, reference=reference, receipt=receipt
    )
    reply = await run_handler(save, call)
    if isinstance(reply, str):
        reply = f"{reply}\n\n{REPLY_AGAIN}"
    await send_reply(call, reply)


class _Kind(NamedTuple):
    """How to edit one kind of Transaction."""

    # The name of the command that records this kind.
    command: str
    # Turns the command into the request, or gives the reply that says why not. The number is that
    # of the Members when the sender got the command.
    read: Callable[[CommandCall[Any], Any, int], Awaitable[ReadyRequest | str | Reply]]


# A kind that isn't here can't be edited, and its receipt has no Edit button.
_KINDS = {"expense": _Kind("expense", read_expense_edit)}


async def _save(
    call: CommandCall[Any],
    *,
    sent: Command,
    chat: Chats,
    commands: Iterable[Command],
    reference: EditReference,
    receipt: ReceiptMessage,
) -> str | Reply | None:
    """Save the edit and change the receipt. Give a reply only if something is in the way.

    A `str` is a problem that another try can fix, so `answer_edit` adds how to try again. A `Reply`
    says everything itself.
    """
    before = await _read_transaction(call, reference)
    if isinstance(before, Reply):
        return before
    kind = _KINDS.get(before.root.kind)
    if kind is None:
        return Reply(CANT_EDIT_HERE)
    if sent.name != kind.command:
        right = next(command for command in commands if command.name == kind.command)
        return await _explain_other_command(call, sent, right, chat)
    if call.draft.problems:
        return call.usage_reply()
    ready = await kind.read(call, before.root, reference.member_count)
    if not isinstance(ready, ReadyRequest):
        return ready
    try:
        # The backend checks the revision, so a retry of this update gets the same answer again.
        after = await call.backend.replace_transaction(
            call.actor,
            reference.transaction_id,
            ready.request,
            revision=reference.revision,
            idempotency_key=call.idempotency_key,
        )
    except BackendError as error:
        if error.code in ("revision_conflict", "transaction_deleted"):
            return await _show_current(call, reference, receipt)
        if reply := error.pick_reply(REPLIES_BY_CODE):
            return Reply(reply)
        return await _explain_failure(call, error, ready)
    if not await receipt.show_receipt(after):
        # The limits of a group chat don't count for the private chat.
        await send_privately(call, SAVED_BUT_NOT_SHOWN)
    if receipt.in_group_chat and _has_other_account(before, after):
        private_line = write_private_line(after, ready.directory)
        if private_line is not None:
            await send_privately(call, private_line)
    return None


async def _read_transaction(
    call: CommandCall[Any], reference: EditReference
) -> Transaction | Reply:
    """Read what the reply edits, or give the reply that says why the sender can't."""
    try:
        return await call.backend.get_transaction(call.actor, reference.transaction_id)
    except BackendError as error:
        if reply := error.pick_reply(REPLIES_BY_CODE):
            return Reply(reply)
        raise


async def _explain_other_command(
    call: CommandCall[Any], sent: Command, right: Command, chat: Chats
) -> str:
    """Say which command edits this kind. The problems of the one that was sent don't matter."""
    usage = await usage_of(right, chat, call.bot)
    problem = DraftProblem(
        kind=CommandProblemKind.OTHER_COMMAND, input=f"/{sent.name}", candidates=(usage.command,)
    )
    return usage.reply(CommandDraft(), problem)


async def _explain_failure(call: CommandCall[Any], error: BackendError, ready: ReadyRequest) -> str:
    """Give the reply to an edit that failed, or raise the error if nothing explains it."""
    if error.is_unconfirmed:
        logger.warning("An edit failed", exc_info=error, extra={"backend_code": error.code})
        return f"{NOT_CONFIRMED} {await say_where_to_check(call)}"
    replies = {**ready.replies_by_code, "former_member_affected": FORMER_MEMBER}
    if reply := explain_refusal(call, error, replies):
        return reply
    raise error


async def _show_current(
    call: CommandCall[Any], reference: EditReference, receipt: ReceiptMessage
) -> Reply:
    """Show what the Transaction is now, after the backend refused an edit of an old revision."""
    current = await _read_transaction(call, reference)
    if isinstance(current, Reply):
        return current
    if is_deleted(current):
        await receipt.show_deleted(current)
        # The receipt can say so already, and then the sender would see no answer.
        return Reply(DELETED_SINCE)
    start = f"{CHANGED_SINCE}\n\n"
    text = write_receipt(
        current,
        for_group_chat=receipt.in_group_chat,
        most_units=MOST_MESSAGE_UNITS - sizeof(start),
    )
    return Reply(start + text, receipt_buttons(current))


def _has_other_account(before: Transaction, after: Transaction) -> bool:
    """Say if the edit changed the sender's own Account."""
    old, new = own_account(before), own_account(after)
    return (old and old.id) != (new and new.id)
