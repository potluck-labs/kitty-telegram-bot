"""Pulls Notifications from the backend, sends them, and acks them (ADR 0005).

A Notification that gets no ack comes back in a later pull, when its lease runs out. So delivery
is at least once, and a crash between a message and its ack repeats the message.

`data` and the chat are personal, so a log line here says only the type of a Notification.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable

from aiogram import Bot
from aiogram.exceptions import (
    AiogramError,
    ClientDecodeError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
)

from kitty_bot.backend import BackendClient, BackendError, LeasedNotification
from kitty_bot.channel_api.models import Ack, Result
from kitty_bot.notification_messages import GENERIC_MESSAGE, write_message

logger = logging.getLogger(__name__)

# The most that the contract allows.
_PULL_LIMIT = 50
_PULL_PAUSE_SECONDS = 2.0

# The loop pulls again only when every recipient is done, so one of them can't take long.
_RETRY_SECONDS = 30.0
_FIRST_PAUSE_SECONDS = 1.0
_LONGEST_PAUSE_SECONDS = 8.0

# Telegram won't take the message later either: the User blocked the bot or never opened the
# private chat, or the chat is gone.
_REFUSED = (TelegramForbiddenError, TelegramBadRequest)
# Telegram can take the same message later. A server error can also be a page that isn't JSON.
_CAN_SUCCEED_LATER = (
    TelegramNetworkError,
    TelegramServerError,
    TelegramRetryAfter,
    ClientDecodeError,
)


class NotificationLoop:
    """Delivers Notifications from `run` until `stop`."""

    def __init__(
        self,
        bot: Bot,
        backend: BackendClient,
        *,
        clock: Callable[[], float],
        wait: Callable[[float], Awaitable[None]],
    ) -> None:
        self._bot = bot
        self._backend = backend
        self._clock = clock
        self._wait = wait
        self._stopping = asyncio.Event()
        # What the backend doesn't know yet.
        self._acks: list[Ack] = []

    def stop(self) -> None:
        """Let `run` finish the messages that are on their way, ack them, and return."""
        self._stopping.set()

    async def run(self) -> None:
        """Deliver until `stop`. An error is logged, and the loop goes on."""
        while not self._stopping.is_set():
            try:
                may_have_more = await self._deliver_next()
            except Exception as error:
                _log_failure("The bot couldn't pull or ack Notifications", error)
                may_have_more = False
            if not may_have_more:
                await self._pause(_PULL_PAUSE_SECONDS)
        try:
            await self._send_acks()
        except Exception as error:
            _log_failure("The bot stopped before it could ack Notifications", error)

    async def _deliver_next(self) -> bool:
        """Pull once and deliver what came. Say if the backend may have more right now."""
        # Without its ack, a Notification that was sent would come back and be sent again.
        await self._send_acks()
        pulled = await self._until_stopped(self._backend.lease_notifications(limit=_PULL_LIMIT))
        if not pulled:
            return False
        by_chat: dict[str, list[LeasedNotification]] = {}
        for notification in pulled:
            by_chat.setdefault(notification.chat_id, []).append(notification)
        # The recipients don't wait for each other.
        await asyncio.gather(*(self._send_in_order(queue) for queue in by_chat.values()))
        await self._send_acks()
        return len(pulled) == _PULL_LIMIT

    async def _send_acks(self) -> None:
        if self._acks:
            await self._backend.ack_notifications(self._acks)
            self._acks = []

    async def _send_in_order(self, queue: Iterable[LeasedNotification]) -> None:
        """Send the Notifications of one recipient, up to the first that can't be sent now.

        That one and the rest get no ack, so they come back in the same order.
        """
        for notification in queue:
            if self._stopping.is_set():
                return
            try:
                result = await self._send(notification)
            except Exception as error:
                _log_failure("A Notification wasn't sent", error, notification)
                return
            self._acks.append(Ack(id=notification.id, result=result))

    async def _send(self, notification: LeasedNotification) -> Result:
        """Send one Notification, and send it again while Telegram can't take it."""
        text = _message_of(notification)
        deadline: float | None = None
        pause = _FIRST_PAUSE_SECONDS
        while True:
            try:
                await self._bot.send_message(notification.chat_id, text)
            except _REFUSED:
                logger.warning(
                    "Telegram refuses a Notification for good",
                    exc_info=True,
                    extra={"notification_type": notification.type},
                )
                return Result.unreachable
            except _CAN_SUCCEED_LATER:
                # One request can take longer than all the retries, so they start to count here.
                deadline = deadline or self._clock() + _RETRY_SECONDS
                if self._clock() + pause >= deadline or not await self._pause(pause):
                    raise
                pause = min(pause * 2, _LONGEST_PAUSE_SECONDS)
            else:
                return Result.delivered

    async def _pause(self, seconds: float) -> bool:
        """Wait, and say if the loop still runs. A stop ends the wait."""
        await self._until_stopped(self._wait(seconds))
        return not self._stopping.is_set()

    async def _until_stopped[T](self, work: Awaitable[T]) -> T | None:
        """Give the result of the work, or cancel it and give `None` if the loop stops first."""
        working = asyncio.ensure_future(work)
        stopping = asyncio.ensure_future(self._stopping.wait())
        try:
            await asyncio.wait({working, stopping}, return_when=asyncio.FIRST_COMPLETED)
            return working.result() if working.done() else None
        finally:
            working.cancel()
            stopping.cancel()
            await asyncio.gather(working, stopping, return_exceptions=True)


def _message_of(notification: LeasedNotification) -> str:
    message = write_message(notification.content) if notification.content else None
    if message is None:
        logger.warning(
            "The bot has no message for a Notification, so it sends a generic one",
            extra={"notification_type": notification.type},
        )
        return GENERIC_MESSAGE
    return message


def _log_failure(
    message: str, error: Exception, notification: LeasedNotification | None = None
) -> None:
    """Log what went wrong. Only a bug is an ERROR, because each of those sends a crash report."""
    is_outage = isinstance(error, (BackendError, AiogramError))
    logger.log(
        logging.WARNING if is_outage else logging.ERROR,
        message,
        exc_info=error,
        extra={"notification_type": notification.type} if notification else {},
    )
