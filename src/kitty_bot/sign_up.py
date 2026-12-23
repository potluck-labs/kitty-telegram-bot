"""Sign-up. `/start` shows the privacy notice, and a tap on "I agree" signs the sender up."""

import logging
import re

from aiogram import Bot, Router
from aiogram.enums import ChatType
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery, Message

from kitty_bot.backend import Actor, BackendClient, BackendError
from kitty_bot.privacy_notice import send_notice
from kitty_bot.taps import answer_tap

logger = logging.getLogger(__name__)

BACKEND_FAILED = "Something went wrong on our side. Please send /start again shortly."
WELCOME = "You're signed up. Welcome to Kitty!"
ALREADY_SIGNED_UP = "You're already signed up."


class AgreeToSignUp(CallbackData, prefix="sign_up"):
    """The data of the "I agree" button. It holds the notice version that the person was shown."""

    notice_version: int


def is_private_start(message: Message) -> bool:
    """Say if this is `/start` in a private chat. Sign-up in a group comes later."""
    is_start = re.match(r"/start(@\w+)?(\s|$)", message.text or "")
    return message.chat.type == ChatType.PRIVATE and is_start is not None


def sign_up_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    router.message.register(show_notice, is_private_start)
    router.callback_query.register(sign_up, AgreeToSignUp.filter())
    return router


async def show_notice(message: Message, bot: Bot, backend: BackendClient) -> None:
    """Show the current privacy notice. Nothing is stored until the person taps the button."""
    await _send_notice(bot, message.chat.id, backend)


async def _send_notice(bot: Bot, chat_id: int, backend: BackendClient) -> None:
    await send_notice(
        bot,
        chat_id,
        backend,
        agree_to=lambda version: AgreeToSignUp(notice_version=version),
        on_failure=BACKEND_FAILED,
    )


async def sign_up(
    query: CallbackQuery, callback_data: AgreeToSignUp, bot: Bot, backend: BackendClient
) -> None:
    """Sign the sender up with the notice version that they agreed to."""
    await answer_tap(query)
    sender = query.from_user
    try:
        await backend.create_user(
            Actor(channel_user_id=str(sender.id), username=sender.username),
            notice_version=callback_data.notice_version,
            first_name=sender.first_name,
            idempotency_key=f"tg:cb:{query.id}",
        )
    except BackendError as error:
        if "notice_version_outdated" in error.field_codes:
            await _send_notice(bot, sender.id, backend)
            return
        if error.code == "already_registered":
            reply = ALREADY_SIGNED_UP
        else:
            logger.warning("A sign-up failed", exc_info=True, extra={"backend_code": error.code})
            reply = BACKEND_FAILED
    else:
        reply = WELCOME
    # A private chat has the same id as the person.
    await bot.send_message(sender.id, reply)
