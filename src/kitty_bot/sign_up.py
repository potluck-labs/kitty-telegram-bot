"""Sign-up. `/start` shows the privacy notice, and a tap on "I agree" signs the sender up."""

import logging
import re

from aiogram import Bot, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from kitty_bot.backend import Actor, BackendClient, BackendError
from kitty_bot.markdown import to_telegram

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


def is_agree_tap(query: CallbackQuery) -> bool:
    """Say if this is a tap on the "I agree" button."""
    try:
        AgreeToSignUp.unpack(query.data or "")
    except TypeError, ValueError:
        return False
    return True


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
    try:
        notice = await backend.get_privacy_notice()
        parts = to_telegram(notice.markdown)
        if not parts:
            raise BackendError("the privacy notice has no text")
    except BackendError:
        logger.warning("The bot got no privacy notice to show", exc_info=True)
        await bot.send_message(chat_id, BACKEND_FAILED)
        return
    agree = InlineKeyboardButton(
        text="I agree", callback_data=AgreeToSignUp(notice_version=notice.version.root).pack()
    )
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


async def sign_up(
    query: CallbackQuery, callback_data: AgreeToSignUp, bot: Bot, backend: BackendClient
) -> None:
    """Sign the sender up with the notice version that they agreed to."""
    try:
        await query.answer()
    except TelegramAPIError:
        # Telegram refuses an answer to an old tap, such as one from before a restart.
        logger.warning("The bot couldn't answer a tap", exc_info=True)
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
