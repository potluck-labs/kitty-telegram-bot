"""Sign-up. A new person sees the privacy notice, and a tap on "I agree" signs them up.

`/start` shows the notice, and so does any command. A command needs no code for this. When the
backend refuses any call with `actor_not_registered`, the client raises ActorNotRegistered, and
the error handler here shows the notice. In a group chat, group_chats.py answers instead.

A Join link opens the private chat with `/start <code>`, and a User who taps it joins the Group.
Anyone else sees the notice there, and one tap on "I agree" signs them up and joins the Group. The
button carries the Invite code, so the bot stores nothing.
"""

import logging
from collections.abc import Iterable
from typing import ClassVar

from aiogram import Bot, Router
from aiogram.enums import ChatType
from aiogram.filters import ExceptionTypeFilter
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery, ErrorEvent, Message, User
from pydantic import SecretStr, field_serializer

from kitty_bot.actors import actor_of
from kitty_bot.backend import ActorNotRegistered, BackendClient, BackendError, NoticeNotAccepted
from kitty_bot.command_list import Command, list_commands
from kitty_bot.commands import command_key_of, command_name
from kitty_bot.joining import JOIN_FAILED, AgreeToNewNoticeForLink, join_group
from kitty_bot.privacy_notice import BACKEND_FAILED as COMMAND_FAILED
from kitty_bot.privacy_notice import accept_notice, send_new_notice, send_notice
from kitty_bot.start_codes import read_start_code
from kitty_bot.taps import answer_tap, idempotency_key_of

logger = logging.getLogger(__name__)

BACKEND_FAILED = "Something went wrong on our side. Please send /start again shortly."
WELCOME = "You're signed up. Welcome to Kitty!"
SEND_COMMAND_AGAIN = "Your command wasn't recorded, so please send it again."
ALREADY_SIGNED_UP = "You're already signed up."


class AgreeToSignUp(CallbackData, prefix="sign_up"):
    """The data of the "I agree" button. It holds the notice version that the person was shown."""

    on_success: ClassVar[str] = WELCOME
    on_failure: ClassVar[str] = BACKEND_FAILED

    notice_version: int


class AgreeToSignUpForCommand(AgreeToSignUp, prefix="sign_up_command"):
    """The data of the same button when a command, and not `/start`, showed the notice.

    It has its own prefix, because a new field would break the buttons that people already have.
    """

    on_success: ClassVar[str] = f"{WELCOME} {SEND_COMMAND_AGAIN}"
    on_failure: ClassVar[str] = COMMAND_FAILED


class AgreeToSignUpForLink(AgreeToSignUp, prefix="agree_join"):
    """The data of the same button when a Join link showed the notice. The tap also joins the Group.

    Telegram allows 64 bytes. The prefix is short, so that a code of 32 characters leaves 20 for
    the version.
    """

    on_failure: ClassVar[str] = JOIN_FAILED

    invite_code: SecretStr

    @field_serializer("invite_code")
    def _pack_invite_code(self, invite_code: SecretStr) -> str:
        """Put the code itself, and not asterisks, in the button."""
        return invite_code.get_secret_value()


def is_private_start(message: Message) -> bool:
    """Say if this is `/start` in a private chat. See start_in_group_chat.py for the other one."""
    return message.chat.type == ChatType.PRIVATE and command_name(message) == "start"


def sign_up_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    # This one comes first, because `start` takes every `/start`.
    router.message.register(start_from_join_link, is_private_start, read_start_code)
    router.message.register(start, is_private_start)
    router.error.register(show_notice_for_command, ExceptionTypeFilter(ActorNotRegistered))
    for button in (AgreeToSignUp, AgreeToSignUpForCommand, AgreeToSignUpForLink):
        router.callback_query.register(sign_up, button.filter())
    router.callback_query.register(accept_notice, AgreeToNewNoticeForLink.filter())
    return router


async def start(
    message: Message,
    event_from_user: User,
    bot: Bot,
    backend: BackendClient,
    commands: Iterable[Command],
) -> None:
    """List the commands for a User, and show anyone else the current privacy notice.

    Nothing is stored about a new person until they tap the button.
    """
    try:
        await backend.get_directory(actor_of(event_from_user))
    except ActorNotRegistered:
        await _send_notice(bot, message.chat.id, backend, AgreeToSignUp)
        return
    except BackendError as error:
        logger.warning("A /start failed", exc_info=True, extra={"backend_code": error.code})
        reply = BACKEND_FAILED
    else:
        reply = f"{ALREADY_SIGNED_UP} {list_commands(commands)}"
    await bot.send_message(message.chat.id, reply)


async def start_from_join_link(
    message: Message,
    start_code: SecretStr,
    event_from_user: User,
    bot: Bot,
    backend: BackendClient,
) -> None:
    """Make a User a Member of the Group, and show anyone else the current privacy notice."""
    try:
        reply = await join_group(
            backend, event_from_user, start_code, idempotency_key=command_key_of(message)
        )
    except ActorNotRegistered:
        await send_notice(
            bot,
            message.chat.id,
            backend,
            agree_to=lambda version: AgreeToSignUpForLink(
                notice_version=version, invite_code=start_code
            ),
            on_failure=JOIN_FAILED,
        )
        return
    except NoticeNotAccepted:
        await send_new_notice(bot, event_from_user, backend, AgreeToNewNoticeForLink)
        return
    await bot.send_message(message.chat.id, reply)


async def show_notice_for_command(
    _: ErrorEvent, event_from_user: User, bot: Bot, backend: BackendClient
) -> None:
    """Show the notice to the sender of the command that the backend refused."""
    # A private chat has the same id as the person, and the button is for the sender alone.
    await _send_notice(bot, event_from_user.id, backend, AgreeToSignUpForCommand)


async def _send_notice(
    bot: Bot, chat_id: int, backend: BackendClient, button: type[AgreeToSignUp]
) -> None:
    await send_notice(
        bot,
        chat_id,
        backend,
        agree_to=lambda version: button(notice_version=version),
        on_failure=button.on_failure,
    )


async def sign_up(
    query: CallbackQuery, callback_data: AgreeToSignUp, bot: Bot, backend: BackendClient
) -> None:
    """Sign the sender up with the notice version that they agreed to.

    After a Join link, this also makes them a Member of the Group.
    """
    await answer_tap(query)
    sender = query.from_user
    try:
        await backend.create_user(
            actor_of(sender),
            notice_version=callback_data.notice_version,
            first_name=sender.first_name,
            idempotency_key=idempotency_key_of(query),
        )
    except BackendError as error:
        if "notice_version_outdated" in error.field_codes:
            await send_notice(
                bot,
                sender.id,
                backend,
                # The copy keeps the Invite code, if the button has one.
                agree_to=lambda version: callback_data.model_copy(
                    update={"notice_version": version}
                ),
                on_failure=callback_data.on_failure,
            )
            return
        if error.code != "already_registered":
            logger.warning("A sign-up failed", exc_info=True, extra={"backend_code": error.code})
            await bot.send_message(sender.id, callback_data.on_failure)
            return
        is_new = False
    else:
        is_new = True
    if isinstance(callback_data, AgreeToSignUpForLink):
        await _join_after_sign_up(query, callback_data, bot, backend, is_new=is_new)
        return
    # A private chat has the same id as the person.
    await bot.send_message(sender.id, callback_data.on_success if is_new else ALREADY_SIGNED_UP)


async def _join_after_sign_up(
    query: CallbackQuery,
    callback_data: AgreeToSignUpForLink,
    bot: Bot,
    backend: BackendClient,
    *,
    is_new: bool,
) -> None:
    """Make the sender a Member of the Group. Only a new User is told that they are signed up."""
    sender = query.from_user
    try:
        reply = await join_group(
            backend,
            sender,
            callback_data.invite_code,
            # The backend refuses one key for two different requests.
            idempotency_key=f"{idempotency_key_of(query)}:join",
        )
    except NoticeNotAccepted:
        if is_new:
            await bot.send_message(sender.id, callback_data.on_success)
        await send_new_notice(bot, sender, backend, AgreeToNewNoticeForLink)
        return
    await bot.send_message(sender.id, f"{callback_data.on_success} {reply}" if is_new else reply)
