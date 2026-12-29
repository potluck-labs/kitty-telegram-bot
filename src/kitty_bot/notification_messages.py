"""Writes the message of a Notification from its `data` alone (ADR 0005)."""

from dataclasses import dataclass

from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.formatting import sizeof

from kitty_bot.amounts import format_cents
from kitty_bot.channel_api.models import (
    Direction,
    ExpenseTransaction,
    LoanTransaction,
    MyShare,
    Notification,
    NotificationChatLinked,
    NotificationChatUnlinked,
    NotificationGroupRenamed,
    NotificationMemberJoined,
    NotificationTransactionDeleted,
    NotificationTransactionEdited,
    NotificationTransactionRecorded,
    NotificationUntrackedMoneyAdded,
    Reason,
    SettlementTransaction,
    Transaction,
)
from kitty_bot.receipts import name_balance, spent_on, write_receipt
from kitty_bot.transaction_buttons import receipt_buttons, untracked_money_buttons
from kitty_bot.transaction_changes import write_changes
from kitty_bot.transactions import own_account
from kitty_bot.utf16 import MOST_MESSAGE_UNITS

GENERIC_MESSAGE = "Something happened in Kitty that I can't show you yet."

# The rest of the longest message about an edit takes at most about 1640 units: the start, a
# receipt with no room for its Shares, and two Closed Accounts. Without the Shares, all changes
# together take at most about 2040.
_MOST_CHANGES_UNITS = 2400


@dataclass(frozen=True, repr=False)
class NotificationMessage:
    """What the bot sends for a Notification. It holds personal data, so `repr` shows none."""

    text: str
    buttons: InlineKeyboardMarkup | None = None


def write_message(content: Notification) -> NotificationMessage | None:
    """Give the message, or `None` for a type that has no words here yet."""
    match content.root:
        case NotificationTransactionRecorded() as recorded:
            return _transaction_recorded(recorded)
        case NotificationUntrackedMoneyAdded() as added:
            return _untracked_money_added(added)
        case NotificationTransactionEdited() as edited:
            return _transaction_edited(edited)
        case NotificationTransactionDeleted() as deleted:
            return _transaction_deleted(deleted)
        case _:
            text = _write_about_group(content)
            return NotificationMessage(text) if text is not None else None


def _write_about_group(content: Notification) -> str | None:
    """Write what happened to a Group or its chat, or give `None` for any other type."""
    match content.root:
        case NotificationMemberJoined(data=data):
            return f"{data.member.name} joined {data.group.name}"
        case NotificationGroupRenamed(data=data):
            return f"{data.renamed_by.name} renamed {data.old_name} to {data.new_name}."
        case NotificationChatLinked(data=data):
            return f"{data.linked_by.name} linked this chat to {data.group.name}."
        case NotificationChatUnlinked(data=data) if data.reason is Reason.last_member_left:
            return (
                f"The last User left {data.group.name}, so the Group has ended."
                " This chat is no longer linked to it."
            )
        case NotificationChatUnlinked(data=data) if data.unlinked_by is not None:
            return (
                f"{data.unlinked_by.name} unlinked this chat from {data.group.name}."
                " The Group and its Transactions stay."
            )
        case NotificationChatUnlinked(data=data):
            # Someone removed the bot from the chat. `/start` there would make a second Group, so
            # the message names `/group link`.
            return (
                f"Kitty was removed from the chat {data.chat_title}, so it no longer records for"
                f" {data.group.name}. The Group stays."
                " To link it to a chat again, send /group link."
            )
        case _:
            return None


def _transaction_recorded(
    notification: NotificationTransactionRecorded,
) -> NotificationMessage | None:
    """Write who recorded a Transaction and the recipient's Share, and then the receipt."""
    data = notification.data
    recorder = data.transaction.root.recorded_by
    if recorder is None:
        return None  # An Income or a Transfer. Only its owner may record one.
    start = f"{recorder.name} recorded this Transaction.{_my_share(data.my_share)}\n\n"
    return NotificationMessage(_around_receipt(start, data.transaction), _buttons(data.transaction))


def _untracked_money_added(
    notification: NotificationUntrackedMoneyAdded,
) -> NotificationMessage | None:
    """Write what someone recorded about money that the recipient paid or received."""
    data = notification.data
    transaction = data.transaction.root
    amount = format_cents(data.amount.root)
    is_paid = data.direction is Direction.paid
    match transaction:
        case ExpenseTransaction(group=group):
            verb = "paid" if is_paid else "received"
            what = f"that you {verb} {amount} for {spent_on(transaction)} in {group.name}."
        case LoanTransaction(group=group, borrower=borrower) if is_paid:
            what = f"a Loan in {group.name}. You lent {borrower.name} {amount}."
        case LoanTransaction(group=group, lender=lender):
            what = f"a Loan in {group.name}. {lender.name} lent you {amount}."
        case SettlementTransaction(group=group, payee=payee, balance=balance) if is_paid:
            what = (
                f"a Settlement in {group.name}."
                f" You paid {payee.name} {amount} against {name_balance(balance)}."
            )
        case SettlementTransaction(group=group, payer=payer, balance=balance):
            what = (
                f"a Settlement in {group.name}."
                f" {payer.name} paid you {amount} against {name_balance(balance)}."
            )
        case _:
            return None  # An Income or a Transfer. Only its owner may record one.
    where = "came from" if is_paid else "went to"
    text = (
        f"{transaction.recorded_by.name} recorded {what}"
        f" The money {where} your Untracked money.{_my_share(data.my_share)}"
    )
    can_change = transaction.can_change.root
    return NotificationMessage(
        text, untracked_money_buttons(data.transaction) if can_change else None
    )


def _transaction_edited(notification: NotificationTransactionEdited) -> NotificationMessage:
    """Write who edited a Transaction and what changed, and then the receipt as it is now."""
    data = notification.data
    start = f"{data.edited_by.name} edited this Transaction."
    changes = write_changes(data.previous, data.current, most_units=_MOST_CHANGES_UNITS)
    if changes:
        start += f"\n\n{changes}\n\nThis is how it is now:\n"
    else:
        # Such as another Account of someone else, which the recipient must not read about.
        start += " Nothing that you can see has changed.\n\n"
    return NotificationMessage(
        _around_receipt(start, data.current, _closed_accounts(data.current, data.previous)),
        _buttons(data.current),
    )


def _transaction_deleted(notification: NotificationTransactionDeleted) -> NotificationMessage:
    """Write who deleted a Transaction, and what it was. Nothing is left to change."""
    data = notification.data
    start = f"{data.deleted_by.name} deleted this Transaction.\n\n"
    return NotificationMessage(
        _around_receipt(start, data.transaction, _closed_accounts(data.transaction))
    )


def _around_receipt(start: str, transaction: Transaction, end: str = "") -> str:
    """Write a message with a receipt, which gets the room that the rest leaves."""
    room = MOST_MESSAGE_UNITS - sizeof(start) - sizeof(end)
    return start + write_receipt(transaction, most_units=room) + end


def _closed_accounts(*revisions: Transaction) -> str:
    """Name each Account of the recipient that is closed, below a blank line.

    The change can move the balance of a Closed Account away from zero. It then shows again in
    `/account`.
    """
    accounts = [account for revision in revisions if (account := own_account(revision))]
    # Two revisions can have the same Account.
    names = {account.id.root: account.name for account in accounts if account.is_closed}
    return "".join(f"\n\nYour Account {name} is closed." for name in names.values())


def _buttons(transaction: Transaction) -> InlineKeyboardMarkup | None:
    """Build the buttons of a receipt, if the recipient may change the Transaction."""
    return receipt_buttons(transaction) if transaction.root.can_change.root else None


def _my_share(my_share: MyShare | None) -> str:
    """Write the sentence about the recipient's Share, or nothing if they have none."""
    if my_share is None or my_share.root is None:
        return ""
    return f" Your Share is {format_cents(my_share.root)}."
