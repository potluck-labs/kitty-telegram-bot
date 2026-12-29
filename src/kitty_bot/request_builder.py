"""Turns a complete draft into the request that records it. It has one builder for each kind."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import assert_never

from kitty_bot.channel_api.models import (
    BalanceKind,
    Category,
    Cents,
    ChannelId,
    DirectoryAccount,
    DirectoryGroup,
    DirectoryMember,
    EqualSplit,
    ExactSplit,
    ExpenseRequest,
    ExpenseTransaction,
    Id,
    IncomeRequest,
    LoanRequest,
    LoanTransaction,
    OriginChatId,
    PercentSplit,
    RequestAmount,
    RequestNote,
    SettlementRequest,
    SettlementTransaction,
    Share,
    Share1,
    Split,
    Transaction,
    TransactionRequest,
    TransferRequest,
)
from kitty_bot.drafts import (
    ExpenseDraft,
    IncomeDraft,
    LoanDraft,
    SettleDraft,
    SplitDraft,
    SplitKind,
    TransferDraft,
    required,
)


@dataclass(frozen=True, repr=False)
class ExpenseParts:
    """What the names in the draft of an Expense mean.

    It holds personal data, so `repr` shows none of it.
    """

    group: DirectoryGroup
    category: Category
    payer: DirectoryMember
    # The Members of the Split in the order typed. If the draft has no Split, these share equally.
    split_members: Sequence[DirectoryMember]
    # Without one, the backend uses the Default Account, or Untracked money if there is none.
    account: DirectoryAccount | None
    # `None` only in an edit, which then keeps the date.
    happened_at: datetime | None


@dataclass(frozen=True, repr=False)
class TwoMemberParts:
    """What the names in the draft of a Loan or a Settlement mean.

    It holds personal data, so `repr` shows none of it.
    """

    group: DirectoryGroup
    giver: DirectoryMember
    receiver: DirectoryMember
    # The sender's own, for either side. Without one, the backend picks it as for an Expense.
    account: DirectoryAccount | None
    # `None` only in an edit, which then keeps the date.
    happened_at: datetime | None


def build_expense(draft: ExpenseDraft, parts: ExpenseParts, chat_id: int) -> TransactionRequest:
    """Build the request of an Expense."""
    return TransactionRequest(
        ExpenseRequest(
            kind="expense",
            amount=required(draft.amount),
            group_id=parts.group.id,
            category_id=parts.category.id,
            payer_member_id=parts.payer.id,
            split=_build_split(draft.split, parts.split_members),
            account_id=parts.account.id if parts.account else None,
            merchant=draft.merchant,
            note=draft.note,
            happened_at=parts.happened_at,
            origin_chat_id=OriginChatId(ChannelId(str(chat_id))),
        )
    )


def build_loan(draft: LoanDraft, parts: TwoMemberParts, chat_id: int) -> TransactionRequest:
    """Build the request of a Loan."""
    return TransactionRequest(
        LoanRequest(
            kind="loan",
            amount=required(draft.amount),
            group_id=parts.group.id,
            lender_member_id=parts.giver.id,
            borrower_member_id=parts.receiver.id,
            account_id=parts.account.id if parts.account else None,
            note=draft.note,
            happened_at=parts.happened_at,
            origin_chat_id=OriginChatId(ChannelId(str(chat_id))),
        )
    )


def build_settlement(
    draft: SettleDraft, parts: TwoMemberParts, balance: BalanceKind, chat_id: int
) -> TransactionRequest:
    """Build the request of a Settlement. `balance` is the one that it reduces."""
    return TransactionRequest(
        SettlementRequest(
            kind="settlement",
            amount=required(draft.amount),
            group_id=parts.group.id,
            payer_member_id=parts.giver.id,
            payee_member_id=parts.receiver.id,
            balance=balance,
            account_id=parts.account.id if parts.account else None,
            note=draft.note,
            happened_at=parts.happened_at,
            origin_chat_id=OriginChatId(ChannelId(str(chat_id))),
        )
    )


def build_income(
    draft: IncomeDraft, account: DirectoryAccount | None, happened_at: datetime | None
) -> TransactionRequest:
    """Build the request of an Income.

    Without `account`, the backend uses the Default Account, and an edit keeps the Account that the
    Income has. Only an edit can lack `happened_at`, and it then keeps the date.
    """
    return TransactionRequest(
        IncomeRequest(
            kind="income",
            amount=required(draft.amount),
            account_id=account.id if account else None,
            note=draft.note,
            happened_at=happened_at,
        )
    )


def build_transfer(
    draft: TransferDraft,
    from_account: DirectoryAccount,
    to_account: DirectoryAccount,
    happened_at: datetime | None,
) -> TransactionRequest:
    """Build the request of a Transfer from one of the sender's Accounts to another.

    Only an edit can lack `happened_at`, and it then keeps the date.
    """
    return TransactionRequest(
        TransferRequest(
            kind="transfer",
            amount=required(draft.amount),
            from_account_id=from_account.id,
            to_account_id=to_account.id,
            note=draft.note,
            happened_at=happened_at,
        )
    )


def move_to_account(transaction: Transaction, account_id: Id) -> TransactionRequest:
    """Build the request that changes only the sender's own Account.

    It has no `happened_at`, so the date stays. Only the kinds in a Group have such a side.
    """
    current = transaction.root
    amount = RequestAmount(current.amount.root)
    note = RequestNote(current.note.root) if current.note else None
    match current:
        case ExpenseTransaction():
            return TransactionRequest(
                ExpenseRequest(
                    kind="expense",
                    amount=amount,
                    group_id=current.group.id,
                    category_id=current.category.id,
                    payer_member_id=current.payer.id,
                    split=current.split,
                    account_id=account_id,
                    merchant=current.merchant,
                    note=note,
                )
            )
        case LoanTransaction():
            return TransactionRequest(
                LoanRequest(
                    kind="loan",
                    amount=amount,
                    group_id=current.group.id,
                    lender_member_id=current.lender.id,
                    borrower_member_id=current.borrower.id,
                    account_id=account_id,
                    note=note,
                )
            )
        case SettlementTransaction():
            return TransactionRequest(
                SettlementRequest(
                    kind="settlement",
                    amount=amount,
                    group_id=current.group.id,
                    payer_member_id=current.payer.id,
                    payee_member_id=current.payee.id,
                    balance=current.balance,
                    account_id=account_id,
                    note=note,
                )
            )
        case other:
            raise NotImplementedError(f"no single Account to change for the kind {other.kind}")


def _build_split(draft: SplitDraft | None, members: Sequence[DirectoryMember]) -> Split:
    """Build the Split. Without a draft, the Members divide the Expense equally."""
    ids = [member.id for member in members]
    if draft is None or draft.kind is SplitKind.EQUAL:
        return Split(EqualSplit(kind="equal", member_ids=ids))
    numbers = zip(ids, draft.numbers, strict=True)
    match draft.kind:
        case SplitKind.EXACT:
            amounts = [Share(member_id=id_, amount=Cents(cents)) for id_, cents in numbers]
            return Split(ExactSplit(kind="exact", shares=amounts))
        case SplitKind.PERCENT:
            percentages = [Share1(member_id=id_, percent=percent) for id_, percent in numbers]
            return Split(PercentSplit(kind="percent", shares=percentages))
        case _:
            assert_never(draft.kind)
