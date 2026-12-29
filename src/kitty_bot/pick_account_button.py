"""The Pick an Account button. It moves the User's side of a Transaction off Untracked money.

The first tap shows the open Accounts as buttons, and a tap on one of those saves the edit.
"""

from aiogram import F, Router
from aiogram.types import CallbackQuery

from kitty_bot.channel_api.models import DirectoryAccount, Transaction
from kitty_bot.request_builder import move_to_account
from kitty_bot.transaction_buttons import (
    AccountButton,
    ButtonAction,
    TransactionButton,
    account_buttons,
)
from kitty_bot.transaction_taps import Tap, read_tap

QUESTION = "Pick an Account:"


def pick_account_button_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    router.callback_query.register(
        ask_for_account, TransactionButton.filter(F.action == ButtonAction.PICK_ACCOUNT), read_tap
    )
    router.callback_query.register(pick_account, AccountButton.filter(), read_tap)
    return router


async def ask_for_account(_: CallbackQuery, tap: Tap) -> None:
    """Show the open Accounts of the User as buttons, below what they are for."""
    transaction = await tap.read_to_change()
    if transaction is None:
        return
    directory = await tap.backend.get_directory(tap.actor)
    accounts = [
        account
        for account in directory.accounts
        if not account.is_closed and not account.is_untracked
    ]
    await tap.answer()
    await _show_accounts(tap, transaction, accounts)


async def pick_account(_: CallbackQuery, tap: Tap, callback_data: AccountButton) -> None:
    """Save the Account that the User picked, and show the receipt."""
    transaction = await tap.read_to_change()
    if transaction is None:
        return
    after = await tap.backend.replace_transaction(
        tap.actor,
        callback_data.transaction_id,
        move_to_account(transaction, callback_data.account_id),
        revision=callback_data.revision,
        idempotency_key=tap.idempotency_key,
    )
    await tap.answer()
    await tap.message.show_receipt(after)


async def _show_accounts(
    tap: Tap, transaction: Transaction, accounts: list[DirectoryAccount], *, why: str = ""
) -> None:
    await tap.message.show(
        transaction, account_buttons(transaction, accounts), before=f"{why}{QUESTION}\n\n"
    )
