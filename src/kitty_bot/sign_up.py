"""Sign-up: `/start` shows the privacy notice with an "I agree" button."""

import logging
import re

from aiogram import Router
from aiogram.enums import ChatType
from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from kitty_bot.backend import BackendClient, BackendError
from kitty_bot.markdown import to_telegram

logger = logging.getLogger(__name__)

BACKEND_FAILED = "Something went wrong on our side. Please send /start again later."


class SignUp(CallbackData, prefix="sign_up"):
    """The data of the "I agree" button: the notice version that the person was shown."""

    notice_version: int


def is_private_start(message: Message) -> bool:
    """Say if this is `/start` in a private chat. Sign-up in a group comes later."""
    is_start = re.match(r"/start(@\w+)?(\s|$)", message.text or "")
    return message.chat.type == ChatType.PRIVATE and is_start is not None


def sign_up_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    router.message.register(show_notice, is_private_start)
    return router


async def show_notice(message: Message, backend: BackendClient) -> None:
    """Show the current privacy notice. Nothing is stored until the person taps the button."""
    try:
        notice = await backend.get_privacy_notice()
    except BackendError:
        logger.warning("The bot couldn't get the privacy notice", exc_info=True)
        await message.answer(BACKEND_FAILED)
        return
    agree = InlineKeyboardButton(
        text="I agree", callback_data=SignUp(notice_version=notice.version.root).pack()
    )
    *before, (text, entities) = to_telegram(notice.markdown)
    for earlier_text, earlier_entities in before:
        await message.answer(earlier_text, entities=earlier_entities, parse_mode=None)
    await message.answer(
        text,
        entities=entities,
        parse_mode=None,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[agree]]),
    )
