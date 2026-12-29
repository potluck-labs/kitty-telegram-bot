"""The Delete button of a receipt. It asks first, and only Yes deletes the Transaction.

Anyone in the chat can tap each button, and the backend checks their own rights every time.
"""

from aiogram import F, Router
from aiogram.types import CallbackQuery

from kitty_bot.backend import BackendError
from kitty_bot.transaction_buttons import ButtonAction, TransactionButton, button_row
from kitty_bot.transaction_taps import REFUSALS, Tap, read_tap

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
            handler, TransactionButton.filter(F.action == action), read_tap
        )
    return router


async def ask_to_delete(_: CallbackQuery, tap: Tap) -> None:
    """Turn the receipt into the question, and still show what it is about."""
    transaction = await tap.read_to_change()
    if transaction is None:
        return
    await tap.answer()
    yes_and_no = button_row(
        transaction, ("Yes", ButtonAction.CONFIRM_DELETE), ("No", ButtonAction.KEEP)
    )
    await tap.message.show(transaction, yes_and_no, before=f"{QUESTION}\n\n")


async def delete(_: CallbackQuery, tap: Tap) -> None:
    """Delete the Transaction, and say what it was."""
    transaction = await tap.read_to_change()
    if transaction is None:
        return
    try:
        await tap.backend.delete_transaction(
            tap.actor,
            tap.button.transaction_id,
            revision=tap.button.revision,
            idempotency_key=tap.idempotency_key,
        )
    except REFUSALS as refusal:
        code = refusal.code if isinstance(refusal, BackendError) else None
        # Someone edited it after the read. The second read answers the tap with the new revision.
        if code == "revision_conflict" and await tap.read_to_change() is None:
            return
        if code != "transaction_deleted":
            await tap.refuse(refusal, _POPUPS_BY_CODE)
            return
    await tap.answer()
    await tap.message.show_deleted(transaction)


async def keep(_: CallbackQuery, tap: Tap) -> None:
    """Bring the receipt back."""
    transaction = await tap.read_to_change()
    if transaction is None:
        return
    await tap.answer()
    await tap.message.show_receipt(transaction)
