"""What every button of the bot needs when someone taps it."""

import logging

from aiogram.exceptions import TelegramAPIError
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery

logger = logging.getLogger(__name__)


def is_tap_with(data_type: type[CallbackData], query: CallbackQuery) -> bool:
    """Say if this is a tap on a button that carries this type of data."""
    try:
        data_type.unpack(query.data or "")
    except TypeError, ValueError:
        return False
    return True


def idempotency_key_of(query: CallbackQuery) -> str:
    """Make the key that the contract asks for on a button press."""
    return f"tg:cb:{query.id}"


async def answer_tap(query: CallbackQuery) -> None:
    """Tell Telegram that the tap arrived, so the button stops loading."""
    try:
        await query.answer()
    except TelegramAPIError:
        # Telegram refuses an answer to an old tap, such as one from before a restart.
        logger.warning("The bot couldn't answer a tap", exc_info=True)
