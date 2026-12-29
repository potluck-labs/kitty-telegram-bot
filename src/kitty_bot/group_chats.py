"""The rules for every command in a group chat. A command needs no code for them.

- A sender who must sign up, or accept a new notice, gets a button to the private chat, where
  `/start` shows the notice. The bot never posts the notice or an "I agree" button in a group chat.
  The error handlers here come before the ones for the private chat (see sign_up.py and
  privacy_notice.py).
- The first handler drops a command that no person sent, such as one from an anonymous admin.
"""

from aiogram import Bot, Router
from aiogram.enums import ChatType
from aiogram.filters import ExceptionTypeFilter
from aiogram.types import Chat, ErrorEvent, InlineKeyboardButton, InlineKeyboardMarkup, Message

from kitty_bot.backend import ActorNotRegistered, NoticeNotAccepted

SIGN_UP_FIRST = (
    "You need to sign up before you can use Kitty here. Open our private chat and send /start."
    " Then send your command here again."
)
NEW_NOTICE = (
    "Kitty has a new privacy notice. Open our private chat and send /start to read it."
    " When you have agreed to it, send your command here again."
)


def is_group_chat(chat: Chat) -> bool:
    """Say if Telegram calls the chat a group or a supergroup."""
    return chat.type in {ChatType.GROUP, ChatType.SUPERGROUP}


def is_in_group_chat(message: Message) -> bool:
    """Say if the message is in a group chat."""
    return is_group_chat(message.chat)


def is_in_the_name_of_a_chat(message: Message) -> bool:
    """Say if no person is the sender, but the group itself or a channel.

    Kitty can't know who an anonymous admin is. Telegram puts the id of a bot of its own in `from`.
    """
    return message.sender_chat is not None


async def private_chat_link(bot: Bot, start_parameter: str = "") -> str:
    """Build a link that opens the private chat. A tap on "Start" there sends the parameter."""
    link = f"https://t.me/{(await bot.me()).username}"
    return f"{link}?start={start_parameter}" if start_parameter else link


async def private_chat_button(bot: Bot, label: str) -> InlineKeyboardMarkup:
    """Build a button that opens the private chat with the bot."""
    button = InlineKeyboardButton(text=label, url=await private_chat_link(bot))
    return InlineKeyboardMarkup(inline_keyboard=[[button]])


def group_chats_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    router.error.register(
        ask_to_sign_up, ExceptionTypeFilter(ActorNotRegistered), read_refused_command
    )
    router.error.register(
        point_to_new_notice, ExceptionTypeFilter(NoticeNotAccepted), read_refused_command
    )
    return router


def read_refused_command(event: ErrorEvent) -> dict[str, Message]:
    """Read the command in a group chat that the backend refused into the argument `refused`.

    Any other update gives an empty dict, which aiogram takes as "not for this handler".
    """
    message = event.update.message
    return {"refused": message} if message is not None and is_in_group_chat(message) else {}


async def ask_to_sign_up(_: ErrorEvent, refused: Message, bot: Bot) -> None:
    """Point a sender who isn't a User to the private chat."""
    await refused.reply(SIGN_UP_FIRST, reply_markup=await private_chat_button(bot, "Sign up first"))


async def point_to_new_notice(_: ErrorEvent, refused: Message, bot: Bot) -> None:
    """Point a User who must accept the current notice to the private chat."""
    await refused.reply(
        NEW_NOTICE, reply_markup=await private_chat_button(bot, "Open private chat")
    )
