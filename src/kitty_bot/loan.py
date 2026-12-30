"""The handler of `/loan`, and what the same command means as an edit of a Loan."""

from kitty_bot.channel_api.models import LoanTransaction
from kitty_bot.command_call import CommandCall, Reply
from kitty_bot.drafts import LoanDraft
from kitty_bot.recording import ReadyRequest, record
from kitty_bot.request_builder import build_loan
from kitty_bot.two_members import (
    find_two_members,
    find_two_members_of_edit,
    replies_to_refusals,
    replies_to_refused_edit,
)


async def record_loan(call: CommandCall[LoanDraft]) -> str | Reply:
    """Record money that one Member lends another. The sender is one of the two."""
    found = await find_two_members(call)
    if isinstance(found, str):
        return found
    request = build_loan(call.draft, found.parts, call.message.chat.id)
    return await record(call, found.directory, request, replies_to_refusals(call, found))


async def read_loan_edit(
    call: CommandCall[LoanDraft], loan: LoanTransaction, _member_count: int
) -> ReadyRequest | str:
    """Read the command as an edit of this Loan, or give the reply that says why not."""
    found = await find_two_members_of_edit(call, loan.group)
    if isinstance(found, str):
        return found
    request = build_loan(call.draft, found.parts, call.message.chat.id)
    replies = replies_to_refused_edit(call, found, loan.group)
    return ReadyRequest(found.directory, request, replies)
