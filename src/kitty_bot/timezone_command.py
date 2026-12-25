"""The handler of `/timezone`."""

from zoneinfo import ZoneInfo

from kitty_bot.backend import BackendError
from kitty_bot.command_call import CommandCall
from kitty_bot.drafts import DraftProblem, TimezoneDraft
from kitty_bot.time_zones import find_time_zone
from kitty_bot.usage import usage_reply


async def show_or_set_time_zone(call: CommandCall[TimezoneDraft]) -> str:
    """Show the sender's time zone, or change it when the command names one."""
    if call.draft.zone is None:
        return await _show(call)
    found = find_time_zone(call.draft.zone)
    if isinstance(found, DraftProblem):
        return usage_reply(TimezoneDraft(problems=(found,)))
    return await _set(call, found)


async def _show(call: CommandCall[TimezoneDraft]) -> str:
    time_zone = (await call.backend.get_directory(call.actor)).time_zone
    local_time = call.clock().astimezone(ZoneInfo(time_zone))
    return f"Your time zone is {time_zone}. The time there is now {local_time:%H:%M}."


async def _set(call: CommandCall[TimezoneDraft], time_zone: str) -> str:
    try:
        await call.backend.set_time_zone(
            call.actor, time_zone=time_zone, idempotency_key=call.idempotency_key
        )
    except BackendError as error:
        if "time_zone_unknown" not in error.field_codes:
            raise
        return (
            f"Kitty can't use the time zone {time_zone}."
            " Send another city, such as /timezone lisbon."
        )
    return (
        f"Your time zone is now {time_zone}. Only Transactions recorded from now on use it."
        " Earlier Transaction dates don't change."
    )
