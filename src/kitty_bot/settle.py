"""The handler of `/settle`, and what the same command means as an edit of a Settlement.

A Settlement reduces one of two balances. If the command doesn't say which one, the bot reads the
balances of the Group. It picks one only if the payer owes the payee on that one alone, because
another choice could open a new balance. An edit that doesn't say which one keeps the balance of the
Settlement.
"""

import re
from collections.abc import Sequence

from kitty_bot.amounts import type_cents
from kitty_bot.balances import write_balance_line
from kitty_bot.channel_api.models import (
    BalanceKind,
    BalanceLine,
    DirectoryMember,
    SettlementTransaction,
)
from kitty_bot.command_call import CommandCall, Reply
from kitty_bot.drafts import SettleDraft, required
from kitty_bot.match_key import as_one_word, match_key
from kitty_bot.recording import ReadyRequest, record
from kitty_bot.request_builder import TwoMemberParts, build_settlement
from kitty_bot.resolver import is_me
from kitty_bot.two_members import (
    find_two_members,
    find_two_members_of_edit,
    replies_to_refusals,
    replies_to_refused_edit,
)

# From the contract, for a Member, an Account, and a Group.
_MOST_NAME_CHARACTERS = 64


async def record_settlement(call: CommandCall[SettleDraft]) -> str | Reply:
    """Record money that one Member paid back to another. The sender is one of the two."""
    found = await find_two_members(call)
    if isinstance(found, str):
        return found
    balance = call.draft.balance or await _find_balance(call, found.parts)
    if not isinstance(balance, BalanceKind):
        return balance
    request = build_settlement(call.draft, found.parts, balance, call.message.chat.id)
    return await record(call, found.directory, request, replies_to_refusals(call, found))


async def read_settlement_edit(
    call: CommandCall[SettleDraft], settlement: SettlementTransaction, _member_count: int
) -> ReadyRequest | str:
    """Read the command as an edit of this Settlement, or give the reply that says why not.

    Without `shared` or `loan`, the balance stays. The open balances can't choose one, because they
    count this Settlement already. A Settlement that paid a whole balance would find nothing to pay.
    """
    found = await find_two_members_of_edit(call, settlement.group)
    if isinstance(found, str):
        return found
    balance = call.draft.balance or settlement.balance
    request = build_settlement(call.draft, found.parts, balance, call.message.chat.id)
    replies = replies_to_refused_edit(call, found, settlement.group)
    return ReadyRequest(found.directory, request, replies)


async def _find_balance(call: CommandCall[SettleDraft], parts: TwoMemberParts) -> BalanceKind | str:
    """Find the one balance where the payer owes the payee, or give the reply that says why not."""
    payer, payee = parts.giver, parts.receiver
    lines = await call.backend.get_group_balances(call.actor, parts.group.id)
    owed = _owed_by(lines, payer, payee)
    if len(owed) == 1:
        return owed[0].kind
    commands = _write_commands(call)
    if owed:
        shown = _write_balances(owed, parts)
        return (
            f"This can pay back either balance, so nothing was recorded.\n{shown}\n\n"
            f"Send the one that you mean:\n{commands}"
        )
    nothing = (
        f"nothing in {parts.group.name}, so this would open a new balance. Nothing was recorded."
    )
    if owed_back := _owed_by(lines, payee, payer):
        no_balance = f"You owe {payee.name}" if payer.is_me else f"{payer.name} owes you"
        other_way = f"{payee.name} paid you" if payer.is_me else f"you paid {payer.name}"
        the_one = "" if len(owed_back) == 1 else " the one that you mean"
        kinds = [None] if len(owed_back) == 1 else [*BalanceKind]
        return (
            f"{no_balance} {nothing}\n{_write_balances(owed_back, parts)}\n\n"
            f"If {other_way}, send{the_one}:\n{_write_commands(call, kinds, other_way_around=True)}"
        )
    other = payee if payer.is_me else payer
    return (
        f"You and {other.name} owe each other {nothing}\n\n"
        f"To record it anyway, name the balance:\n{commands}"
    )


def _owed_by(
    lines: Sequence[BalanceLine], debtor: DirectoryMember, creditor: DirectoryMember
) -> list[BalanceLine]:
    """List what one Member owes the other, with at most one line for each balance."""
    return [
        line for line in lines if (line.debtor.id, line.creditor.id) == (debtor.id, creditor.id)
    ]


def _write_balances(owed: Sequence[BalanceLine], parts: TwoMemberParts) -> str:
    own_ids = [member.id for member in (parts.giver, parts.receiver) if member.is_me]
    return "\n".join(write_balance_line(line, own_ids) for line in owed)


def _write_commands(
    call: CommandCall[SettleDraft],
    balances: Sequence[BalanceKind | None] = tuple(BalanceKind),
    *,
    other_way_around: bool = False,
) -> str:
    """Write the sender's command again for each balance, so that they can copy one and send it.

    The other way around, the payer and the payee change places. The sender changes sides too, so
    the Account of `from:` is then in `into:`. Everything else stays, because the sender would lose
    a Group, a date, or a Note without a word about it.
    """
    draft = call.draft
    payer, payee = draft.giver or "me", required(draft.receiver)
    from_account, into_account = draft.from_account, draft.into_account
    if other_way_around:
        payer, payee = payee, payer
        from_account, into_account = into_account, from_account
    options = {
        # The payer is the sender without it.
        "by": None if is_me(payer) else _one_word(payer),
        "from": from_account and _shorten(as_one_word(from_account)),
        "into": into_account and _shorten(as_one_word(into_account)),
        "in": draft.group and _shorten(as_one_word(draft.group)),
        # Someone can type any number of spaces before the time.
        "on": draft.on and " ".join(draft.on.split()),
        # A Note runs to the end of the line, so it comes last.
        "note": draft.note,
    }
    start = [call.usage.command, type_cents(required(draft.amount)), _one_word(payee)]
    end = [f"{key}:{value}" for key, value in options.items() if value]
    return "\n".join(
        " ".join([*start, *([balance] if balance else []), *end]) for balance in balances
    )


def _one_word(member: str) -> str:
    """Write the typed name of a Member as one word that finds the same Member.

    A tap-to-mention can have a space or a colon in it, and in the copied text it is no longer one
    name. The match key ignores the hyphens. A Username has none of these characters, so it stays.
    """
    return _shorten(re.sub(r"[\s:]+", "-", member))


def _shorten(typed: str) -> str:
    """Leave out what the match key ignores if the typed name is longer than any name.

    A name can have thousands of hyphens or accents in it and still match. The reply has the command
    twice, so it would be too long for Telegram. The key finds the same thing, and it completes no
    part of a name, so a group chat never reads more of an Account than the sender typed.
    """
    return typed if len(typed) <= _MOST_NAME_CHARACTERS else match_key(typed)
