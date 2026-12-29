"""The Edit button of a receipt. It sends the command again, for someone to change and send back.

Anyone in the chat can tap it. `edit_reply.py` answers the reply.
"""

from aiogram import F, Router
from aiogram.types import CallbackQuery

from kitty_bot.edit_message import EditReference, fits, send_command_to_copy
from kitty_bot.editable_kinds import editable_kind_of
from kitty_bot.transaction_buttons import ButtonAction, TransactionButton
from kitty_bot.transaction_taps import REFUSALS, Tap, read_tap

CANT_EDIT_HERE = "This Transaction can't be edited here, because one command can't hold all of it."


def edit_button_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    router.callback_query.register(
        send_command, TransactionButton.filter(F.action == ButtonAction.EDIT), read_tap
    )
    return router


async def send_command(_: CallbackQuery, tap: Tap) -> None:
    """Send the Transaction as a command to copy. The receipt stays as it is."""
    transaction = await tap.read_to_change()
    if transaction is None:
        return
    try:
        directory = await tap.backend.get_directory(tap.actor)
    except REFUSALS as refusal:
        await tap.refuse(refusal)
        return
    receipt, person = tap.message, tap.query.from_user
    kind = editable_kind_of(transaction)
    command = kind and kind.write(transaction.root, directory)
    if command is None:
        await tap.answer(CANT_EDIT_HERE)
        return
    reference = EditReference(
        tap.button.transaction_id,
        tap.button.revision,
        command.member_count,
        receipt.chat_id,
        receipt.message_id,
    )
    if not fits(person, command.text, reference):
        await tap.answer(CANT_EDIT_HERE)
        return
    await tap.answer()
    await send_command_to_copy(receipt, person, command.text, reference)
