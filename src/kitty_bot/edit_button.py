"""The Edit button of a receipt. It sends the command again, for someone to change and send back.

Anyone in the chat can press it. `edit_reply.py` answers the reply.
"""

from aiogram import F, Router
from aiogram.types import CallbackQuery

from kitty_bot.button_presses import REFUSALS, Press, read_press
from kitty_bot.edit_message import EditReference, fits, send_command_to_copy
from kitty_bot.transaction_buttons import ButtonAction, TransactionButton
from kitty_bot.written_commands import write_command

CANT_EDIT_HERE = "This Transaction can't be edited here, because one command can't hold all of it."


def edit_button_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    router.callback_query.register(
        send_command, TransactionButton.filter(F.action == ButtonAction.EDIT), read_press
    )
    return router


async def send_command(_: CallbackQuery, press: Press) -> None:
    """Send the Transaction as a command to copy. The receipt stays as it is."""
    transaction = await press.read_to_change()
    if transaction is None:
        return
    try:
        directory = await press.backend.get_directory(press.actor)
    except REFUSALS as refusal:
        await press.refuse(refusal)
        return
    receipt, person = press.message, press.query.from_user
    reference = EditReference(
        press.button.transaction_id, press.button.revision, receipt.chat_id, receipt.message_id
    )
    command = write_command(transaction, directory)
    if command is None or not fits(person, command, reference):
        await press.answer(CANT_EDIT_HERE)
        return
    await press.answer()
    await send_command_to_copy(receipt.bot, receipt.chat_id, person, command, reference)
