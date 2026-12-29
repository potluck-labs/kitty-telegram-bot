"""The handler of `/loan`."""

from kitty_bot.command_call import CommandCall, Reply
from kitty_bot.drafts import LoanDraft
from kitty_bot.recording import record
from kitty_bot.request_builder import build_loan
from kitty_bot.two_members import find_two_members, replies_to_refusals


async def record_loan(call: CommandCall[LoanDraft]) -> str | Reply:
    """Record money that one Member lends another. The sender is one of the two."""
    found = await find_two_members(call)
    if isinstance(found, str):
        return found
    request = build_loan(call.draft, found.parts, call.message.chat.id)
    return await record(call, found.directory, request, replies_to_refusals(call, found))
