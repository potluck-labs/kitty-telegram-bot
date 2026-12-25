"""The actions of `/account`."""

from kitty_bot.amounts import format_cents
from kitty_bot.channel_api.models import Account
from kitty_bot.command_call import CommandCall
from kitty_bot.drafts import AccountDraft

NO_ACCOUNTS = "You have no Accounts yet. Add one with /account new <name> [opening balance]."


async def show_accounts(call: CommandCall[AccountDraft]) -> str:
    """List the sender's Accounts with their balances. One line names the Closed ones at zero."""
    listed = await call.backend.list_accounts(call.actor)
    accounts = [account for account in listed if not account.is_untracked]
    untracked = [account for account in listed if account.is_untracked]
    still_open = [account for account in accounts if account.closed_at is None]
    closed = [account for account in accounts if account.closed_at is not None]
    closed_at_zero = [account.name for account in closed if not account.balance.root]

    lines = [] if accounts else [NO_ACCOUNTS]
    lines += [_line(account) for account in still_open]
    lines += [_line(account) for account in closed + untracked if account.balance.root]
    if closed_at_zero:
        lines.append(f"Closed: {', '.join(closed_at_zero)}")
    return "\n".join(lines)


def _line(account: Account) -> str:
    mark = " (default)" if account.is_default else " (closed)" if account.closed_at else ""
    return f"{account.name} {format_cents(account.balance.root)}{mark}"
