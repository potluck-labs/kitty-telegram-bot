"""The Pick an Account button. It moves the User's side of a Transaction off Untracked money.

The first tap shows the open Accounts as buttons, and a tap on one of those saves the edit. An
Account can close between the two taps, and then the message shows the list again.
"""

from collections.abc import Sequence

from aiogram import F, Router
from aiogram.types import CallbackQuery

from kitty_bot.backend import BackendError
from kitty_bot.channel_api.models import DirectoryAccount, Transaction
from kitty_bot.request_builder import move_to_account
from kitty_bot.transaction_buttons import (
    AccountButton,
    ButtonAction,
    TransactionButton,
    account_buttons,
)
from kitty_bot.transaction_taps import NOT_FOUND, REFUSALS, Refusal, Tap, read_tap
from kitty_bot.transactions import is_on_untracked_money

QUESTION = "Pick an Account:"
ACCOUNT_GONE = "This Account was closed or deleted, so nothing has changed."
NO_OPEN_ACCOUNT = (
    "You have no open Account to pick. Add one with /account new <name> [opening balance]."
    " Then tap the button again."
)
FORMER_MEMBER = "A Former Member has a part in this Transaction, so its Account can't be changed."
_POPUPS_BY_CODE = {"former_member_affected": FORMER_MEMBER}

# The edit gets `not_found` for a deleted Account, but also for a Transaction out of sight.
_ACCOUNT_GONE_CODES = ("account_closed", "not_found")
# `not_permitted` too, because an edit can take the User off their side.
_TRANSACTION_CHANGED_CODES = ("revision_conflict", "transaction_deleted", "not_permitted")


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
    transaction = await _read_to_move(tap)
    if transaction is None:
        return
    accounts = await _read_open_accounts(tap)
    if accounts:
        await _show_accounts(tap, transaction, accounts, QUESTION)


async def pick_account(_: CallbackQuery, tap: Tap, callback_data: AccountButton) -> None:
    """Save the Account that the User picked, and show the receipt."""
    transaction = await _read_to_move(tap)
    if transaction is None:
        return
    try:
        after = await tap.backend.replace_transaction(
            tap.actor,
            callback_data.transaction_id,
            move_to_account(transaction, callback_data.account_id),
            revision=callback_data.revision,
            idempotency_key=tap.idempotency_key,
        )
    except REFUSALS as refusal:
        await _explain(tap, refusal)
        return
    await tap.answer()
    await tap.message.show_receipt(after)


async def _read_to_move(tap: Tap) -> Transaction | None:
    """Read the Transaction, if this person is still on Untracked money in it.

    Without one, this has answered the tap already, as `Tap.read_to_change` does.
    """
    if tap.message.in_group_chat:
        # No message there has these buttons, so someone made up the data. Everyone in the chat
        # would read the names of the Accounts.
        await tap.answer(NOT_FOUND)
        return None
    # An edit can take the User off a Loan or a Settlement, and with it their right to change it.
    # The message is about their own money, so it still has to say what is true now.
    transaction = await tap.read_to_change(even_without_rights=True)
    if transaction is not None and not is_on_untracked_money(transaction):
        await tap.answer()
        await tap.message.show_changed(transaction)
        return None
    return transaction


async def _explain(tap: Tap, refusal: Refusal) -> None:
    """Show what is true now, after the backend refused the edit, or say why in a popup."""
    code = refusal.code if isinstance(refusal, BackendError) else None
    if code in (*_ACCOUNT_GONE_CODES, *_TRANSACTION_CHANGED_CODES):
        # If the Transaction is what stood in the way, the second read answers the tap.
        transaction = await _read_to_move(tap)
        if transaction is None:
            return
        if code in _ACCOUNT_GONE_CODES:
            await _ask_again(tap, transaction)
            return
    await tap.refuse(refusal, _POPUPS_BY_CODE)


async def _ask_again(tap: Tap, transaction: Transaction) -> None:
    """Show the list without the Account that is gone, or the first buttons if none is left."""
    accounts = await _read_open_accounts(tap)
    if accounts:
        await _show_accounts(tap, transaction, accounts, f"{ACCOUNT_GONE} {QUESTION}")
    elif accounts is not None:
        await tap.message.show_receipt(transaction)


async def _read_open_accounts(tap: Tap) -> Sequence[DirectoryAccount] | None:
    """Read the Accounts that the User can pick, or give `None` if the backend refuses.

    If there are none to pick, or the backend refuses, a popup has answered the tap already.
    """
    try:
        directory = await tap.backend.get_directory(tap.actor)
    except REFUSALS as refusal:
        await tap.refuse(refusal)
        return None
    accounts = [
        account
        for account in directory.accounts
        if not account.is_closed and not account.is_untracked
    ]
    if not accounts:
        await tap.answer(NO_OPEN_ACCOUNT)
    return accounts


async def _show_accounts(
    tap: Tap, transaction: Transaction, accounts: Sequence[DirectoryAccount], question: str
) -> None:
    await tap.answer()
    await tap.message.show(
        transaction, account_buttons(transaction, accounts), before=f"{question}\n\n"
    )
