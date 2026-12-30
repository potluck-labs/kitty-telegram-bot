"""Pulls Notifications from the backend, sends them, and acks them (ADR 0005).

One loop renews leases, acks, pulls, and waits. Each recipient has a sender of their own, so one
whom Telegram keeps failing for, or asks the bot to wait for, holds up nobody else.

The loop holds every Notification that isn't delivered yet, in the order the backend gave them. It
renews their leases, except those of a chat after a failure that a wait doesn't cure. A sender only
ever sends the oldest one that names its chat. If the bot loses the lease of that one, the sender
waits until a later pull brings it back, or until the loop gives up on it. A lease is lost when the
backend says so or when it runs out by the bot's own clock, and only a pull brings it back. The loop
also holds every ack until the backend takes it, so a Notification that was sent and comes back is
acked again, and not sent again.

A group chat that becomes a supergroup gets a new chat id, and a send to the old one then fails and
names the new one. From then on, the sender of the old chat only moves the link (see
supergroup_migration.py). What it holds then names the new chat, and the sender of the new chat
sends it. So no chat ever has two senders.

So a newer Notification for one chat id doesn't overtake an older one that the loop still holds. For
a chat that got a new id, a newer one that names the new id can overtake an older one that names the
old id, in two cases:

- The loop doesn't know the new id yet. The update handler can move the link while the older one
  still waits to be sent to the old chat, such as for as long as Telegram asked.
- The link hasn't moved within about one lease. The older one then waits for the move alone, because
  a move that never works would silence the new chat for good.

Delivery is still at least once, because a crash between a message and its ack repeats the
message.

`data` and the chat are personal, so a log line here says only the type of a Notification.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from functools import partial
from itertools import islice
from uuid import UUID

from aiogram import Bot
from aiogram.exceptions import (
    AiogramError,
    ClientDecodeError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramMigrateToChat,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
)

from kitty_bot.backend import BackendClient, BackendError, LeasedNotification
from kitty_bot.channel_api.models import Ack, Id, Result
from kitty_bot.notification_messages import GENERIC_MESSAGE, NotificationMessage, write_message
from kitty_bot.supergroup_migration import MigratedChats
from kitty_bot.telegram import was_accepted

logger = logging.getLogger(__name__)

# The most that the contract allows for a pull.
_PULL_LIMIT = 50
_MOST_ACKS_PER_CALL = 50
_PULL_PAUSE_SECONDS = 2.0
# From the contract.
_LEASE_SECONDS = 300.0
# While the backend doesn't answer, one turn of the loop takes about 90 seconds. So a renewal that
# fails gets at least one more try.
_RENEWED_BEFORE_SECONDS = 150.0

# These two keep the memory of the bot small. At the first one, the bot pulls nothing new. So one
# renewal, with about 40 KB of ids, covers everything that the bot holds a lease for. It counts all
# chats together, and the contract sets no such limit. So when 1000 wait for one chat that Telegram
# slows down, the others get nothing new until that chat has got some of its own.
_MOST_LEASED = 1000
# Past this one, it forgets an ack, and may send that Notification again. It takes days of refused
# acks to get there.
_MOST_ACKS = 10_000

# aiogram waits 60 seconds by default, and a stop waits for the current message. The bot's
# `stop_grace_period` in deploy/compose.yaml covers this and the last ack.
SEND_SECONDS = 10
_FIRST_PAUSE_SECONDS = 1.0
_LONGEST_PAUSE_SECONDS = 30.0

# Telegram won't take the message later either: the User blocked the bot or never opened the
# private chat, or the chat is gone.
_REFUSED = (TelegramForbiddenError, TelegramBadRequest)
# Telegram can take the same message later. An answer that aiogram can't read is often an
# error page from something in between.
_CAN_SUCCEED_LATER = (
    TelegramNetworkError,
    TelegramServerError,
    TelegramRetryAfter,
    ClientDecodeError,
)


@dataclass
class _Held:
    """A Notification that isn't delivered yet."""

    notification: LeasedNotification
    # By the bot's own clock, from before the pull. So it is never later than the backend's.
    leased_until: float
    # The bot doesn't try it again under this lease.
    has_failed: bool = False


@dataclass(frozen=True)
class _Renewal:
    """A renewal that the backend hasn't answered yet. Each try sends the same key and ids."""

    idempotency_key: str
    ids: tuple[UUID, ...]
    # From before the first try. The backend can have renewed the leases then already, and a later
    # try gets the same answer again. So the new leases count from here.
    started_at: float


class NotificationLoop:
    """Delivers Notifications from `run` until `stop`."""

    def __init__(
        self,
        bot: Bot,
        backend: BackendClient,
        *,
        clock: Callable[[], float],
        wait: Callable[[float], Awaitable[None]],
        new_uuid: Callable[[], UUID],
    ) -> None:
        self._bot = bot
        self._backend = backend
        self._clock = clock
        self._wait = wait
        self._new_uuid = new_uuid
        self._stopping = asyncio.Event()
        # By id, the oldest first. One that comes back keeps its place.
        self._held: dict[UUID, _Held] = {}
        # What the backend doesn't know yet. An id is never in both.
        self._acks: dict[UUID, Ack] = {}
        self._acks_per_call = _MOST_ACKS_PER_CALL
        self._renewal: _Renewal | None = None
        # The chats that have a sender now.
        self._sending_to: set[str] = set()
        self._migrated = MigratedChats(backend, clock=clock, new_uuid=new_uuid)

    def stop(self) -> None:
        """Let `run` finish the messages that are on their way, ack them, and return."""
        self._stopping.set()

    async def run(self) -> None:
        """Deliver until `stop`. An error is logged, and the loop goes on."""
        # The end of the group waits for the senders, and each finishes its current message.
        async with asyncio.TaskGroup() as senders:
            while not self._stopping.is_set():
                try:
                    await self._renew_leases()
                except Exception as error:
                    _log_failure("The bot couldn't renew leases", error)
                try:
                    await self._until_stopped(self._send_acks())
                    may_have_more = await self._pull()
                except Exception as error:
                    _log_failure("The bot couldn't pull Notifications", error)
                    may_have_more = False
                for chat_id in {held.notification.chat_id: None for held in self._held.values()}:
                    self._start_sender(chat_id, senders)
                if not may_have_more:
                    await self._pause(_PULL_PAUSE_SECONDS)
        await self._send_acks()

    async def _renew_leases(self) -> None:
        """Renew every lease in one call when the first of them ends soon.

        The next turn of the loop tries a failed call again. A new call for all of them replaces it
        if a lease ends soon that isn't in that call, or if one that is in it has run out. Someone
        else can have that one by now, and the backend would renew it for them. For the same
        reason, an answer never brings back a lease that ran out while the bot waited for it.

        The bot lets those of a chat run out after a failure that a wait doesn't cure. They then
        come back with what the backend knows by then, such as a new chat, and get another try.
        """
        now = self._clock()
        failed_chats = {
            held.notification.chat_id for held in self._held.values() if held.has_failed
        }
        leased = {
            id_: held
            for id_, held in self._held.items()
            if now < held.leased_until and held.notification.chat_id not in failed_chats
        }
        end_soon = {
            id_
            for id_, held in leased.items()
            if held.leased_until - now <= _RENEWED_BEFORE_SECONDS
        }
        if not end_soon:
            self._renewal = None
            return
        run_out = {id_ for id_, held in self._held.items() if held.leased_until <= now}
        if (
            self._renewal is None
            or not end_soon.issubset(self._renewal.ids)
            or not run_out.isdisjoint(self._renewal.ids)
        ):
            self._renewal = _Renewal(str(self._new_uuid()), tuple(leased), now)
        renewal = self._renewal
        answer = await self._until_stopped(
            self._backend.renew_leases(
                [Id(id_) for id_ in renewal.ids], idempotency_key=renewal.idempotency_key
            )
        )
        if answer is None:
            return
        self._renewal = None
        now = self._clock()
        leased_until = renewal.started_at + _LEASE_SECONDS
        for id_ in answer.renewed:
            if held := self._held.get(id_.root):
                # One that has run out stays lost, because the renewed lease can be someone else's.
                # It ends within one lease from now, so `_forget_lost` counts from now too.
                held.leased_until = leased_until if now < held.leased_until else now
        for id_ in answer.lost:
            # A pull after the first try can have brought it back, and that lease is good.
            if (held := self._held.get(id_.root)) and held.leased_until <= leased_until:
                held.leased_until = min(held.leased_until, now)

    async def _send_acks(self) -> None:
        """Ack until the backend knows everything, or until one call fails.

        After a failure, each ack goes out alone, so one that the backend always refuses can't hold
        up the others. No pull runs next to this, so none can bring back what was just acked.
        """
        while self._acks:
            batch = dict(islice(self._acks.items(), self._acks_per_call))
            try:
                await self._backend.ack_notifications(list(batch.values()))
            except Exception as error:
                _log_failure("The bot couldn't ack Notifications", error)
                self._acks_per_call = 1
                for id_ in batch:
                    self._acks[id_] = self._acks.pop(id_)  # Now they are the last ones.
                while len(self._acks) > _MOST_ACKS:
                    del self._acks[next(iter(self._acks))]
                return
            for id_ in batch:
                del self._acks[id_]
        self._acks_per_call = _MOST_ACKS_PER_CALL

    async def _pull(self) -> bool:
        """Pull once, and say if the backend may have more right now."""
        now = self._clock()
        leased = sum(held.leased_until > now for held in self._held.values())
        # What the bot holds without a lease comes back first, because the backend gives the oldest.
        limit = min(_PULL_LIMIT, _MOST_LEASED - leased)
        if limit <= 0:
            self._forget_lost(now)
            return False
        pulled = await self._until_stopped(self._backend.lease_notifications(limit=limit))
        if pulled is None:
            return False
        new = 0
        for notification in pulled:
            id_ = notification.id.root
            if held := self._held.get(id_):
                held.notification = notification
                held.leased_until = now + _LEASE_SECONDS
                held.has_failed = False
            elif id_ not in self._acks:
                self._held[id_] = _Held(notification, now + _LEASE_SECONDS)
                new += 1
        if new or len(pulled) < limit:
            self._forget_lost(now)
        return len(pulled) == limit

    def _forget_lost(self, now: float) -> None:
        """Forget what the backend no longer has, such as one for a User who was erased.

        A pull gives the oldest first. So one that is due isn't there if a pull brings a new one,
        or has room left, and doesn't bring it back. The answer to an earlier pull can have got
        lost on its way, or someone else can have it, so the bot waits for one more lease before it
        gives up on it. With no room for a pull at all, it can't know, and gives up too. Otherwise
        those that wait behind it would keep that room forever.
        """
        for id_, held in list(self._held.items()):
            if now >= held.leased_until + _LEASE_SECONDS:
                logger.warning(
                    "A Notification never came back, so the bot goes on without it",
                    extra={"notification_type": held.notification.type},
                )
                del self._held[id_]

    def _start_sender(self, chat_id: str, senders: asyncio.TaskGroup) -> None:
        """Start the sender of a chat, unless the chat has one now."""
        if chat_id not in self._sending_to:
            self._sending_to.add(chat_id)
            senders.create_task(self._send_in_order(chat_id, senders))

    async def _send_in_order(self, chat_id: str, senders: asyncio.TaskGroup) -> None:
        """Send what is held for one chat, up to the first that can't be sent now.

        If the chat has a new id, move its link instead, and leave the rest to the new chat.
        """
        try:
            while (held := self._next_for(chat_id)) and not self._stopping.is_set():
                try:
                    if chat_id in self._migrated:
                        await self._keep_trying(held, partial(self._move_link, chat_id, senders))
                        continue
                    send = partial(self._send, held.notification, _message_of(held.notification))
                    result = await self._keep_trying(held, send)
                except TelegramMigrateToChat as error:
                    # The next turn of the loop starts this sender again, and it moves the link.
                    self._migrated.add(chat_id, str(error.migrate_to_chat_id))
                    return
                except Exception as error:
                    _log_failure("A Notification wasn't sent", error, held.notification)
                    # Without the lease, it gets another try as soon as the bot has one again.
                    held.has_failed = self._may_send(held, chat_id)
                    return
                id_ = held.notification.id
                self._held.pop(id_.root, None)
                self._acks[id_.root] = Ack(id=id_, result=result)
        finally:
            self._sending_to.remove(chat_id)

    def _next_for(self, chat_id: str) -> _Held | None:
        """Give the oldest Notification for a chat, or `None` if it has to wait.

        It waits for its lease, and for an older one that the move of a link brings to this chat.
        """
        for held in self._held.values():
            if held.notification.chat_id == chat_id:
                can_go = not held.has_failed and self._may_send(held, chat_id)
                return held if can_go else None
            if self._migrated.holds_up(held.notification.chat_id, chat_id):
                return None
        return None

    def _may_send(self, held: _Held, chat_id: str) -> bool:
        """Say if the bot has the lease, and the Notification still goes to this chat.

        One that comes back can name another chat. That chat's own sender then sends it.
        """
        return held.notification.chat_id == chat_id and self._clock() < held.leased_until

    async def _keep_trying[T](self, held: _Held, attempt: Callable[[], Awaitable[T]]) -> T:
        """Send a Notification or move its link, again and again while that can succeed later.

        Raise the last error when the bot may not send the Notification any more or the loop stops.
        """
        chat_id = held.notification.chat_id
        pause = _FIRST_PAUSE_SECONDS
        next_log = self._clock() + _LEASE_SECONDS
        while True:
            try:
                return await attempt()
            except (*_CAN_SUCCEED_LATER, BackendError) as error:
                if isinstance(error, BackendError) and not error.is_unconfirmed:
                    raise
                if isinstance(error, TelegramRetryAfter):
                    wait: float = error.retry_after
                else:
                    wait, pause = pause, min(pause * 2, _LONGEST_PAUSE_SECONDS)
                # The loop can renew the lease during the wait, or lose it.
                if not await self._pause(wait) or not self._may_send(held, chat_id):
                    raise
                if self._clock() >= next_log:
                    _log_failure("A Notification still isn't sent", error, held.notification)
                    next_log = self._clock() + _LEASE_SECONDS

    async def _send(self, notification: LeasedNotification, message: NotificationMessage) -> Result:
        """Send one Notification once, and say how that ended. Raise if Telegram didn't take it."""
        try:
            await self._bot.send_message(
                notification.chat_id,
                message.text,
                reply_markup=message.buttons,
                request_timeout=SEND_SECONDS,
            )
        except _REFUSED:
            logger.warning(
                "Telegram refuses a Notification for good",
                exc_info=True,
                extra={"notification_type": notification.type},
            )
            return Result.unreachable
        except ClientDecodeError as error:
            if not was_accepted(error):
                raise
            logger.warning(
                "Telegram took a Notification, but the bot can't read its answer",
                exc_info=True,
                extra={"notification_type": notification.type},
            )
        return Result.delivered

    async def _move_link(self, old_chat_id: str, senders: asyncio.TaskGroup) -> None:
        """Move the link of a chat, and all that the bot holds for it. A stop ends the call."""
        new_chat_id = await self._until_stopped(self._migrated.move_link(old_chat_id))
        if new_chat_id is None:
            return
        # The backend did the same to its own.
        for held in self._held.values():
            if held.notification.chat_id == old_chat_id:
                held.notification = replace(held.notification, chat_id=new_chat_id)
        self._start_sender(new_chat_id, senders)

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


def _message_of(notification: LeasedNotification) -> NotificationMessage:
    message = write_message(notification.content) if notification.content else None
    if message is None:
        logger.warning(
            "The bot has no message for a Notification, so it sends a generic one",
            extra={"notification_type": notification.type},
        )
        return NotificationMessage(GENERIC_MESSAGE)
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
