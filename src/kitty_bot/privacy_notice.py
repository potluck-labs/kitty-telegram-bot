"""The privacy notice: how the bot shows it, and how a User accepts a new version.

A command needs no code for this. When the backend refuses any call with `notice_not_accepted`,
the client raises NoticeNotAccepted, and the error handler here shows the notice. In a group chat,
group_chats.py answers instead. Only a Join link has its own button, because there the User taps
the link again.
"""

import logging
from collections.abc import Callable
from typing import ClassVar

from aiogram import Bot, Router
from aiogram.filters import ExceptionTypeFilter
from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    CallbackQuery,
    ErrorEvent,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    User,
)

from kitty_bot.actors import actor_of
from kitty_bot.backend import BackendClient, BackendError, NoticeNotAccepted
from kitty_bot.joining import JOIN_FAILED
from kitty_bot.markdown import to_telegram
from kitty_bot.taps import answer_tap, idempotency_key_of

logger = logging.getLogger(__name__)

BACKEND_FAILED = "Something went wrong on our side. Please send your command again shortly."
ACCEPTED = "Thanks! Please send your command again."
ACCEPTED_FOR_LINK = "Thanks! Please tap the link again."


class AgreeToNewNotice(CallbackData, prefix="accept_notice"):
    """The data of a User's "I agree" button. It holds the notice version that they were shown."""

    on_success: ClassVar[str] = ACCEPTED
    on_failure: ClassVar[str] = BACKEND_FAILED

    notice_version: int


class AgreeToNewNoticeForLink(AgreeToNewNotice, prefix="accept_notice_link"):
    """The data of the same button when a Join link, and not a command, showed the notice."""

    on_success: ClassVar[str] = ACCEPTED_FOR_LINK
    on_failure: ClassVar[str] = JOIN_FAILED


def privacy_notice_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    router.error.register(show_new_notice, ExceptionTypeFilter(NoticeNotAccepted))
    for button in (AgreeToNewNotice, AgreeToNewNoticeForLink):
        router.callback_query.register(accept_notice, button.filter())
    return router


async def send_notice(
    bot: Bot,
    chat_id: int,
    backend: BackendClient,
    *,
    agree_to: Callable[[int], CallbackData],
    on_failure: str,
) -> None:
    """Send the current notice with an "I agree" button, or `on_failure` if there is none to show.

    `agree_to` makes the data of the button from the version that the bot shows.
    """
    try:
        notice = await backend.get_privacy_notice()
        parts = to_telegram(notice.markdown)
        if not parts:
            raise BackendError("the privacy notice has no text")
    except BackendError:
        logger.warning("The bot got no privacy notice to show", exc_info=True)
        await bot.send_message(chat_id, on_failure)
        return
    agree = InlineKeyboardButton(text="I agree", callback_data=agree_to(notice.version.root).pack())
    *before, last = parts
    for part in before:
        await bot.send_message(chat_id, part.text, entities=part.entities, parse_mode=None)
    await bot.send_message(
        chat_id,
        last.text,
        entities=last.entities,
        parse_mode=None,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[agree]]),
    )


async def show_new_notice(
    _: ErrorEvent, event_from_user: User, bot: Bot, backend: BackendClient
) -> None:
    """Show the notice to the sender of the update that the backend refused."""
    await send_new_notice(bot, event_from_user, backend, AgreeToNewNotice)


async def send_new_notice(
    bot: Bot, sender: User, backend: BackendClient, button: type[AgreeToNewNotice]
) -> None:
    """Show the notice to a User who must accept it before the backend answers them."""
    # A private chat has the same id as the person. The button is for the sender alone.
    await send_notice(
        bot,
        sender.id,
        backend,
        agree_to=lambda version: button(notice_version=version),
        on_failure=button.on_failure,
    )


async def accept_notice(
    query: CallbackQuery, callback_data: AgreeToNewNotice, bot: Bot, backend: BackendClient
) -> None:
    """Accept the notice version that the User was shown."""
    await answer_tap(query)
    sender = query.from_user
    try:
        await backend.accept_notice(
            actor_of(sender),
            notice_version=callback_data.notice_version,
            idempotency_key=idempotency_key_of(query),
        )
    except BackendError as error:
        if "notice_version_outdated" in error.field_codes:
            await send_new_notice(bot, sender, backend, type(callback_data))
            return
        logger.warning(
            "A notice acceptance failed", exc_info=True, extra={"backend_code": error.code}
        )
        reply = callback_data.on_failure
    else:
        reply = callback_data.on_success
    await bot.send_message(sender.id, reply)
