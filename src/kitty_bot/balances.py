"""The handler of `/balance`."""

from collections.abc import Collection, Sequence

from aiogram.utils.formatting import sizeof

from kitty_bot.accounts import write_accounts
from kitty_bot.amounts import format_cents
from kitty_bot.channel_api.models import (
    Account,
    BalanceKind,
    BalanceLine,
    Id,
    MyBalanceLine,
)
from kitty_bot.command_call import CommandCall
from kitty_bot.drafts import BalanceDraft
from kitty_bot.group_chats import is_in_group_chat
from kitty_bot.group_of_command import find_group_to_manage
from kitty_bot.resolver import own_member
from kitty_bot.utf16 import MOST_MESSAGE_UNITS

SETTLED = "Everyone is settled."


async def show_balances(call: CommandCall[BalanceDraft]) -> str:
    """Show who owes whom in a Group, or everything about the sender in the private chat."""
    if call.draft.group is None and not is_in_group_chat(call.message):
        return await _show_own_balances(call)
    group = await find_group_to_manage(call, call.draft.group)
    if isinstance(group, str):
        return group
    return write_group_balances(await call.backend.get_group_balances(call.actor, group.id))


async def _show_own_balances(call: CommandCall[BalanceDraft]) -> str:
    # A line names two Members, and only the directory knows which one is the sender.
    directory = await call.backend.get_directory(call.actor)
    own_ids = [own_member(group).id for group in directory.groups]
    lines = await call.backend.get_my_balances(call.actor)
    accounts = await call.backend.list_accounts(call.actor)
    return write_own_balances(lines, own_ids, accounts)


def write_group_balances(lines: Sequence[BalanceLine]) -> str:
    """Write what every pair in a Group owes. Everyone in a group chat can read it."""
    return _fit([write_balance_line(line) for line in lines], MOST_MESSAGE_UNITS)


def write_own_balances(
    lines: Sequence[MyBalanceLine], own_ids: Collection[Id], accounts: Sequence[Account]
) -> str:
    """Write what the sender owes and is owed in every Group, and then the sender's Accounts.

    `own_ids` has the sender's Member in each Group. A list that is too long loses balances, and
    never an Account. The 20 Accounts of a User always leave room for some balances.
    """
    below = f"\n\n{write_accounts(accounts)}"
    balances = [f"{line.group.name}: {write_balance_line(line, own_ids)}" for line in lines]
    return _fit(balances, MOST_MESSAGE_UNITS - sizeof(below)) + below


def write_balance_line(line: BalanceLine, own_ids: Collection[Id] = ()) -> str:
    """Write one balance, such as `You owe Ben €12.30`. A Member in `own_ids` is "you"."""
    amount = format_cents(line.amount)
    # The Shared balance is the usual one, so only the Loan balance has its name.
    if line.kind is BalanceKind.loan:
        amount += " in Loans"
    if line.debtor.id in own_ids:
        return f"You owe {line.creditor.name} {amount}"
    creditor = "you" if line.creditor.id in own_ids else line.creditor.name
    return f"{line.debtor.name} owes {creditor} {amount}"


def _fit(balances: Sequence[str], units: int) -> str:
    """Write one balance on each line. The last line counts those that don't fit."""
    if not balances:
        return SETTLED
    text = "\n".join(balances)
    if sizeof(text) <= units:
        return text
    units -= sizeof(_and_more(len(balances)))
    shown: list[str] = []
    for balance in balances:
        units -= sizeof(f"{balance}\n")
        if units < 0:
            break
        shown.append(balance)
    return "\n".join([*shown, _and_more(len(balances) - len(shown))])


def _and_more(count: int) -> str:
    return f"and {count} more"
