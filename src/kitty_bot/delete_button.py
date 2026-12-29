"""The Delete button of a receipt. It asks first, and only Yes deletes the Transaction.

Anyone in the chat can press each button, and the backend checks their own rights every time.
"""

from aiogram import F, Router
from aiogram.types import CallbackQuery

from kitty_bot.backend import BackendError
from kitty_bot.button_presses import REFUSALS, Press, read_press
from kitty_bot.transaction_buttons import ButtonAction, TransactionButton, button_row

QUESTION = "Delete this?"
FORMER_MEMBER = "A Former Member has a part in this Transaction, so it can't be deleted."
_POPUPS_BY_CODE = {"former_member_affected": FORMER_MEMBER}


def delete_button_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    for action, handler in (
        (ButtonAction.DELETE, ask_to_delete),
        (ButtonAction.CONFIRM_DELETE, delete),
        (ButtonAction.KEEP, keep),
    ):
        router.callback_query.register(
            handler, TransactionButton.filter(F.action == action), read_press
        )
    return router


async def ask_to_delete(_: CallbackQuery, press: Press) -> None:
    """Turn the receipt into the question, and still show what it is about."""
    transaction = await press.read_to_change()
    if transaction is None:
        return
    await press.answer()
    yes_and_no = button_row(
        transaction, ("Yes", ButtonAction.CONFIRM_DELETE), ("No", ButtonAction.KEEP)
    )
    await press.message.show(transaction, yes_and_no, before=f"{QUESTION}\n\n")


async def delete(_: CallbackQuery, press: Press) -> None:
    """Delete the Transaction, and say what it was."""
    transaction = await press.read_to_change()
    if transaction is None:
        return
    try:
        await press.backend.delete_transaction(
            press.actor,
            press.button.transaction_id,
            revision=press.button.revision,
            idempotency_key=press.idempotency_key,
        )
    except REFUSALS as refusal:
        code = refusal.code if isinstance(refusal, BackendError) else None
        # Someone edited it after the read. The second read answers the press with the new revision.
        if code == "revision_conflict" and await press.read_to_change() is None:
            return
        if code != "transaction_deleted":
            await press.refuse(refusal, _POPUPS_BY_CODE)
            return
    await press.answer()
    await press.message.show_deleted(transaction)


async def keep(_: CallbackQuery, press: Press) -> None:
    """Bring the receipt back."""
    transaction = await press.read_to_change()
    if transaction is None:
        return
    await press.answer()
    await press.message.show_receipt(transaction)
