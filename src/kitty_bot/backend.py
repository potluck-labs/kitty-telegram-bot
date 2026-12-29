"""The client adapter for the Kitty backend, as contracts/channel-api.yaml describes it."""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Generator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Annotated, NamedTuple, Protocol, Self

import httpx
from pydantic import BaseModel, Field, SecretStr, TypeAdapter, ValidationError

from kitty_bot.channel_api.models import (
    AcceptNoticeRequest,
    Account,
    Ack,
    AckRequest,
    BalanceLine,
    ChannelId,
    ChatLink,
    CreateAccountRequest,
    CreatedGroup,
    CreateGroupRequest,
    CreateUserRequest,
    Directory,
    ExpiringCode,
    Group,
    GroupBalances,
    GroupMember,
    GroupRecipient,
    Id,
    InviteCode,
    JoinGroupRequest,
    LeaseRenewal,
    LeaseRenewalRequest,
    LimitName,
    LinkChatRequest,
    Membership,
    MigrateChatRequest,
    MyBalanceLine,
    MyBalances,
    NameRequest,
    NoticeVersion,
    Notification,
    NotificationRecipient,
    PrivacyNotice,
    Problem,
    SetDefaultAccountRequest,
    SetTimeZoneRequest,
    Transaction,
    TransactionRequest,
    UpdateAccountRequest,
    UserRecipient,
)

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 10.0

# A backend deploy takes a few seconds (ADR 0006), so a failed call is worth trying again.
RETRY_SECONDS = 30.0
_FIRST_PAUSE_SECONDS = 0.5
_LONGEST_PAUSE_SECONDS = 2.0
_RETRIED_ERRORS = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)

# The codes of a write that the backend may still make, or may have made for the same key.
_UNCONFIRMED_CODES = ("request_in_progress", "idempotency_key_reused")


class BackendError(Exception):
    """The backend didn't answer, refused, or answered something the contract doesn't allow.

    A refusal has the `code` of its Problem Details, and the codes of the fields that failed. With
    `limit_reached`, `limit` names the limit.
    `is_unconfirmed` says that a write may have worked, or may still work.
    """

    def __init__(
        self, message: str, problem: Problem | None = None, *, is_server_error: bool = False
    ) -> None:
        super().__init__(message)
        self.code = problem.code if problem else None
        self.limit: LimitName | None = problem.limit if problem else None
        self.field_codes = {error.code for error in (problem and problem.errors) or []}
        self.is_unconfirmed = (
            is_server_error or self.code is None or self.code in _UNCONFIRMED_CODES
        )

    def pick_reply(self, replies_by_code: Mapping[str, str]) -> str | None:
        """Give the first reply whose code is that of the answer or of a field, or `None`."""
        codes = {self.code} | self.field_codes
        return next((reply for code, reply in replies_by_code.items() if code in codes), None)


class NoticeNotAccepted(Exception):
    """The User must accept the current privacy notice before the backend answers this call.

    It isn't a BackendError, so a handler that catches those lets this one through. The
    dispatcher then shows the notice, for every handler (see privacy_notice.py). In a group chat,
    it points to the private chat instead (see group_chats.py).
    """


class ActorNotRegistered(Exception):
    """The sender must sign up before the backend answers this call.

    Like NoticeNotAccepted, it isn't a BackendError. The dispatcher then shows the notice with
    the button that signs the sender up (see sign_up.py), or points to the private chat from a
    group chat (see group_chats.py).
    """


class ApiVersion(NamedTuple):
    """The `info.version` of one copy of contracts/channel-api.yaml."""

    major: int
    minor: int
    patch: int

    @classmethod
    def parse(cls, text: str) -> Self:
        match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", text, re.ASCII)
        if match is None:
            raise ValueError("not a MAJOR.MINOR.PATCH version")
        major, minor, patch = match.groups()
        return cls(int(major), int(minor), int(patch))

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"


@dataclass(frozen=True)
class Health:
    """What `GET /health` says. `ok` is false when the backend can't reach its database."""

    ok: bool
    api_version: ApiVersion


@dataclass(frozen=True)
class Actor:
    """The Channel identity that a request acts for. Personal data, so `repr` leaves it out."""

    channel_user_id: str = field(repr=False)
    username: str | None = field(repr=False)


@dataclass(frozen=True)
class LeasedNotification:
    """A Notification that the bot has to send, and the Telegram chat it goes to.

    `content` is `None` when the bot can't read it, such as one of a type that is newer than the
    bot. The chat and the content are personal data, so `repr` leaves them out.
    """

    id: Id
    type: str
    chat_id: str = field(repr=False)
    content: Notification | None = field(repr=False)


class BackendClient(Protocol):
    """Every call the bot makes to the backend."""

    async def get_health(self) -> Health: ...

    async def get_privacy_notice(self) -> PrivacyNotice: ...

    async def create_user(
        self, actor: Actor, *, notice_version: int, first_name: str, idempotency_key: str
    ) -> None: ...

    async def accept_notice(
        self, actor: Actor, *, notice_version: int, idempotency_key: str
    ) -> None: ...

    async def get_directory(self, actor: Actor) -> Directory: ...

    async def set_time_zone(
        self, actor: Actor, *, time_zone: str, idempotency_key: str
    ) -> None: ...

    async def list_accounts(self, actor: Actor) -> list[Account]: ...

    async def create_account(
        self, actor: Actor, *, name: str, opening_balance: int, idempotency_key: str
    ) -> Account: ...

    async def update_account(
        self,
        actor: Actor,
        account_id: Id,
        *,
        name: str | None = None,
        opening_balance: int | None = None,
        idempotency_key: str,
    ) -> Account: ...

    async def close_account(
        self, actor: Actor, account_id: Id, *, idempotency_key: str
    ) -> Account: ...

    async def reopen_account(
        self, actor: Actor, account_id: Id, *, idempotency_key: str
    ) -> Account: ...

    async def delete_account(
        self, actor: Actor, account_id: Id, *, idempotency_key: str
    ) -> None: ...

    async def set_default_account(
        self, actor: Actor, account_id: Id, *, idempotency_key: str
    ) -> Account: ...

    async def create_transaction(
        self, actor: Actor, request: TransactionRequest, *, idempotency_key: str
    ) -> Transaction: ...

    async def get_transaction(self, actor: Actor, transaction_id: Id) -> Transaction: ...

    async def replace_transaction(
        self,
        actor: Actor,
        transaction_id: Id,
        request: TransactionRequest,
        *,
        revision: int,
        idempotency_key: str,
    ) -> Transaction: ...

    async def delete_transaction(
        self, actor: Actor, transaction_id: Id, *, revision: int, idempotency_key: str
    ) -> None: ...

    async def get_chat(self, actor: Actor, chat_id: str) -> ChatLink: ...

    async def link_chat(
        self,
        actor: Actor,
        *,
        link_code: SecretStr,
        chat_id: str,
        title: str,
        idempotency_key: str,
    ) -> None: ...

    async def unlink_chat(
        self, actor: Actor | None, chat_id: str, *, idempotency_key: str
    ) -> None: ...

    async def migrate_chat(
        self, chat_id: str, *, new_chat_id: str, idempotency_key: str
    ) -> None: ...

    async def create_group(
        self, actor: Actor, request: CreateGroupRequest, *, idempotency_key: str
    ) -> CreatedGroup: ...

    async def get_group(self, actor: Actor, group_id: Id) -> Group: ...

    async def get_group_balances(self, actor: Actor, group_id: Id) -> list[BalanceLine]: ...

    async def get_my_balances(self, actor: Actor) -> list[MyBalanceLine]: ...

    async def rename_group(
        self, actor: Actor, group_id: Id, *, name: str, idempotency_key: str
    ) -> Group: ...

    async def add_placeholder_member(
        self, actor: Actor, group_id: Id, *, name: str, idempotency_key: str
    ) -> GroupMember: ...

    async def rename_member(
        self, actor: Actor, group_id: Id, member_id: Id, *, name: str, idempotency_key: str
    ) -> GroupMember: ...

    async def get_invite_code(self, actor: Actor, group_id: Id) -> SecretStr: ...

    async def create_chat_link_code(
        self, actor: Actor, group_id: Id, *, idempotency_key: str
    ) -> SecretStr: ...

    async def join_group(
        self,
        actor: Actor,
        *,
        invite_code: SecretStr,
        first_name: str,
        last_initial: str | None,
        idempotency_key: str,
    ) -> Membership: ...

    async def lease_notifications(self, *, limit: int) -> list[LeasedNotification]: ...

    async def renew_leases(self, ids: Sequence[Id], *, idempotency_key: str) -> LeaseRenewal: ...

    async def ack_notifications(self, acks: Sequence[Ack]) -> None: ...


class _ChannelApiKey(httpx.Auth):
    def __init__(self, key: str) -> None:
        self._key = key

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response]:
        request.headers["Authorization"] = f"Bearer {self._key}"
        yield request


def open_http(backend_url: str, channel_api_key: str) -> httpx.AsyncClient:
    """Open the HTTP client. It sends the Channel API key unless a request sets `auth=None`."""
    return httpx.AsyncClient(
        base_url=backend_url, auth=_ChannelApiKey(channel_api_key), timeout=TIMEOUT_SECONDS
    )


class HttpBackendClient:
    """Calls the backend over HTTP."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        clock: Callable[[], float],
        wait: Callable[[float], Awaitable[None]],
    ) -> None:
        self._http = http
        self._clock = clock
        self._wait = wait

    async def get_health(self) -> Health:
        # This asks how the backend is right now, so it is never retried. A 503 is an answer here.
        try:
            # The contract sends no API key to /health.
            response = await self._http.get("/health", auth=None)
        except httpx.RequestError as error:
            raise _no_readable_answer() from error
        if response.status_code not in (200, 503):
            raise BackendError(f"the contract has no status {response.status_code} here")
        return Health(ok=response.status_code == 200, api_version=_api_version(response))

    async def get_privacy_notice(self) -> PrivacyNotice:
        return await self._read(PrivacyNotice, "/v1/privacy-notice")

    async def create_user(
        self, actor: Actor, *, notice_version: int, first_name: str, idempotency_key: str
    ) -> None:
        body = CreateUserRequest(
            notice_version=NoticeVersion(notice_version), first_name=first_name
        )
        await self._write("POST", "/v1/users", body, actor, idempotency_key, expected_status=201)

    async def accept_notice(
        self, actor: Actor, *, notice_version: int, idempotency_key: str
    ) -> None:
        body = AcceptNoticeRequest(version=NoticeVersion(notice_version))
        await self._write(
            "POST", "/v1/me/notice-acceptances", body, actor, idempotency_key, expected_status=204
        )

    async def get_directory(self, actor: Actor) -> Directory:
        """Read everything that the User can name in a command."""
        return await self._read(Directory, "/v1/me/directory", headers=_actor_headers(actor))

    async def set_time_zone(self, actor: Actor, *, time_zone: str, idempotency_key: str) -> None:
        await self._write(
            "PUT",
            "/v1/me/time-zone",
            SetTimeZoneRequest(time_zone=time_zone),
            actor,
            idempotency_key,
            expected_status=204,
        )

    async def list_accounts(self, actor: Actor) -> list[Account]:
        """Read every Account of the User with its balance, Closed Accounts too."""
        return await self._read(
            list[Account],
            "/v1/me/accounts",
            headers=_actor_headers(actor),
            params={"include_closed": "true"},
        )

    async def create_account(
        self, actor: Actor, *, name: str, opening_balance: int, idempotency_key: str
    ) -> Account:
        body = CreateAccountRequest(name=name, opening_balance=opening_balance)
        response = await self._write(
            "POST", "/v1/me/accounts", body, actor, idempotency_key, expected_status=201
        )
        return _parse(Account, response)

    async def update_account(
        self,
        actor: Actor,
        account_id: Id,
        *,
        name: str | None = None,
        opening_balance: int | None = None,
        idempotency_key: str,
    ) -> Account:
        """Change the name of an Account, its opening balance, or both. `None` changes nothing."""
        body = UpdateAccountRequest(name=name, opening_balance=opening_balance)
        response = await self._write(
            "PATCH",
            f"/v1/me/accounts/{account_id.root}",
            body,
            actor,
            idempotency_key,
            expected_status=200,
        )
        return _parse(Account, response)

    async def close_account(self, actor: Actor, account_id: Id, *, idempotency_key: str) -> Account:
        """Close an Account. It changes nothing if the Account is already closed."""
        response = await self._write(
            "POST",
            f"/v1/me/accounts/{account_id.root}/close",
            None,
            actor,
            idempotency_key,
            expected_status=200,
        )
        return _parse(Account, response)

    async def reopen_account(
        self, actor: Actor, account_id: Id, *, idempotency_key: str
    ) -> Account:
        """Reopen a Closed Account. It changes nothing if the Account is already open."""
        response = await self._write(
            "POST",
            f"/v1/me/accounts/{account_id.root}/reopen",
            None,
            actor,
            idempotency_key,
            expected_status=200,
        )
        return _parse(Account, response)

    async def delete_account(self, actor: Actor, account_id: Id, *, idempotency_key: str) -> None:
        """Delete an Account that has no Transactions. Nothing brings it back."""
        await self._write(
            "DELETE",
            f"/v1/me/accounts/{account_id.root}",
            None,
            actor,
            idempotency_key,
            expected_status=204,
        )

    async def set_default_account(
        self, actor: Actor, account_id: Id, *, idempotency_key: str
    ) -> Account:
        """Choose the Default Account. The one before it stays open."""
        response = await self._write(
            "PUT",
            "/v1/me/default-account",
            SetDefaultAccountRequest(account_id=account_id),
            actor,
            idempotency_key,
            expected_status=200,
        )
        return _parse(Account, response)

    async def create_transaction(
        self, actor: Actor, request: TransactionRequest, *, idempotency_key: str
    ) -> Transaction:
        """Record a Transaction of any kind. The answer is its first revision."""
        response = await self._write(
            "POST", "/v1/transactions", request, actor, idempotency_key, expected_status=201
        )
        return _parse(Transaction, response)

    async def get_transaction(self, actor: Actor, transaction_id: Id) -> Transaction:
        """Read the current revision of a Transaction, also of one that was deleted."""
        return await self._read(
            Transaction, f"/v1/transactions/{transaction_id.root}", headers=_actor_headers(actor)
        )

    async def replace_transaction(
        self,
        actor: Actor,
        transaction_id: Id,
        request: TransactionRequest,
        *,
        revision: int,
        idempotency_key: str,
    ) -> Transaction:
        """Replace a whole Transaction, if `revision` is still its current one.

        Without `happened_at` the date stays. Without `account_id` the Account stays, if the same
        person is still on that side. The answer is the new revision.
        """
        response = await self._write(
            "PUT",
            f"/v1/transactions/{transaction_id.root}",
            request,
            actor,
            idempotency_key,
            expected_status=200,
            revision=revision,
        )
        return _parse(Transaction, response)

    async def delete_transaction(
        self, actor: Actor, transaction_id: Id, *, revision: int, idempotency_key: str
    ) -> None:
        """Delete a Transaction, if `revision` is still its current one."""
        await self._write(
            "DELETE",
            f"/v1/transactions/{transaction_id.root}",
            None,
            actor,
            idempotency_key,
            expected_status=204,
            revision=revision,
        )

    async def get_chat(self, actor: Actor, chat_id: str) -> ChatLink:
        """Read which Group a chat is linked to. The User may not be a Member of it."""
        return await self._read(ChatLink, f"/v1/chats/{chat_id}", headers=_actor_headers(actor))

    async def link_chat(
        self,
        actor: Actor,
        *,
        link_code: SecretStr,
        chat_id: str,
        title: str,
        idempotency_key: str,
    ) -> None:
        """Link a chat to the Group that the Link code belongs to."""
        body = LinkChatRequest(
            link_code=link_code.get_secret_value(), chat_id=ChannelId(chat_id), title=title
        )
        await self._write("POST", "/v1/chats", body, actor, idempotency_key, expected_status=201)

    async def unlink_chat(self, actor: Actor | None, chat_id: str, *, idempotency_key: str) -> None:
        """Remove the link between a chat and its Group. The Group and its Transactions stay.

        `None` as the actor makes it a Channel call, for a chat that the bot was removed from.
        """
        await self._write(
            "DELETE", f"/v1/chats/{chat_id}", None, actor, idempotency_key, expected_status=204
        )

    async def migrate_chat(self, chat_id: str, *, new_chat_id: str, idempotency_key: str) -> None:
        """Move the link of a chat to the id that the chat has now. The Group stays the same."""
        body = MigrateChatRequest(new_chat_id=ChannelId(new_chat_id))
        await self._write(
            "PUT", f"/v1/chats/{chat_id}", body, None, idempotency_key, expected_status=200
        )

    async def create_group(
        self, actor: Actor, request: CreateGroupRequest, *, idempotency_key: str
    ) -> CreatedGroup:
        """Make a Group with a name, or one for a chat. The sender is its only Member."""
        response = await self._write(
            "POST", "/v1/groups", request, actor, idempotency_key, expected_status=201
        )
        return _parse(CreatedGroup, response)

    async def get_group(self, actor: Actor, group_id: Id) -> Group:
        """Read a Group of the User with its current Members and its linked chat."""
        return await self._read(Group, f"/v1/groups/{group_id.root}", headers=_actor_headers(actor))

    async def get_group_balances(self, actor: Actor, group_id: Id) -> list[BalanceLine]:
        """Read who owes whom in a Group of the User. A pair that is settled has no line."""
        answer = await self._read(
            GroupBalances, f"/v1/groups/{group_id.root}/balances", headers=_actor_headers(actor)
        )
        return answer.lines

    async def get_my_balances(self, actor: Actor) -> list[MyBalanceLine]:
        """Read what the User owes and is owed in every Group."""
        answer = await self._read(MyBalances, "/v1/me/balances", headers=_actor_headers(actor))
        return answer.lines

    async def rename_group(
        self, actor: Actor, group_id: Id, *, name: str, idempotency_key: str
    ) -> Group:
        """Give a Group a new name. The same name again changes nothing and tells no one."""
        response = await self._write(
            "PATCH",
            f"/v1/groups/{group_id.root}",
            NameRequest(name=name),
            actor,
            idempotency_key,
            expected_status=200,
        )
        return _parse(Group, response)

    async def add_placeholder_member(
        self, actor: Actor, group_id: Id, *, name: str, idempotency_key: str
    ) -> GroupMember:
        """Add a Placeholder Member to a Group. It tells no one."""
        response = await self._write(
            "POST",
            f"/v1/groups/{group_id.root}/members",
            NameRequest(name=name),
            actor,
            idempotency_key,
            expected_status=201,
        )
        return _parse(GroupMember, response)

    async def rename_member(
        self, actor: Actor, group_id: Id, member_id: Id, *, name: str, idempotency_key: str
    ) -> GroupMember:
        """Give a Member a new name in this Group. It tells no one."""
        response = await self._write(
            "PATCH",
            f"/v1/groups/{group_id.root}/members/{member_id.root}",
            NameRequest(name=name),
            actor,
            idempotency_key,
            expected_status=200,
        )
        return _parse(GroupMember, response)

    async def get_invite_code(self, actor: Actor, group_id: Id) -> SecretStr:
        """Read the Invite code of a Group. It lets anyone in, so its `repr` hides it."""
        answer = await self._read(
            InviteCode, f"/v1/groups/{group_id.root}/invite-code", headers=_actor_headers(actor)
        )
        return SecretStr(answer.code.root)

    async def create_chat_link_code(
        self, actor: Actor, group_id: Id, *, idempotency_key: str
    ) -> SecretStr:
        """Make a Link code for a Group, which cancels the one before. Its `repr` hides it."""
        response = await self._write(
            "POST",
            f"/v1/groups/{group_id.root}/chat-link-codes",
            None,
            actor,
            idempotency_key,
            expected_status=201,
        )
        return SecretStr(_parse(ExpiringCode, response).code.root)

    async def join_group(
        self,
        actor: Actor,
        *,
        invite_code: SecretStr,
        first_name: str,
        last_initial: str | None,
        idempotency_key: str,
    ) -> Membership:
        """Make the User a Member of the Group that the Invite code belongs to."""
        body = JoinGroupRequest(
            invite_code=invite_code.get_secret_value(),
            first_name=first_name,
            last_initial=last_initial,
        )
        response = await self._write(
            "POST",
            "/v1/memberships",
            body,
            actor,
            idempotency_key,
            expected_status=201,
            send_nulls=True,
        )
        return _parse(Membership, response)

    async def lease_notifications(self, *, limit: int) -> list[LeasedNotification]:
        """Lease the Notifications that wait for this Channel. An empty list means there are none.

        A lease lasts 5 minutes. A Notification that isn't acked by then comes back.
        """
        response = await self._send("GET", "/v1/notifications", params={"limit": str(limit)})
        if response.status_code != 200:
            raise failure(response)
        return read_notifications(response)

    async def renew_leases(self, ids: Sequence[Id], *, idempotency_key: str) -> LeaseRenewal:
        """Lease these Notifications for another 5 minutes, except those that come back as lost."""
        response = await self._send(
            "POST",
            "/v1/notifications/lease-renewals",
            headers={"Idempotency-Key": idempotency_key},
            json=LeaseRenewalRequest(ids=list(ids)).model_dump(mode="json"),
        )
        if response.status_code != 200:
            raise failure(response)
        return _parse(LeaseRenewal, response)

    async def ack_notifications(self, acks: Sequence[Ack]) -> None:
        """Say which Notifications are done with. A second ack of one changes nothing."""
        response = await self._send(
            "POST",
            "/v1/notifications/acks",
            json=AckRequest(acks=list(acks)).model_dump(mode="json"),
        )
        if response.status_code != 204:
            raise failure(response)

    async def _read[T](
        self,
        answer_type: type[T],
        path: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
    ) -> T:
        response = await self._send("GET", path, headers=headers, params=params)
        if response.status_code != 200:
            raise failure(response)
        return _parse(answer_type, response)

    async def _write(
        self,
        method: str,
        path: str,
        body: BaseModel | None,
        actor: Actor | None,
        idempotency_key: str,
        *,
        expected_status: int,
        send_nulls: bool = False,
        revision: int | None = None,
    ) -> httpx.Response:
        """Send a change for a User, or as a Channel call if `actor` is `None`.

        A body that is `None` isn't sent. A field of it that is `None` isn't sent either, unless
        `send_nulls` is set. With `revision`, the backend refuses the change of any other revision.
        """
        headers = _actor_headers(actor) if actor else {}
        headers["Idempotency-Key"] = idempotency_key
        if revision is not None:
            headers["If-Match"] = f'"{revision}"'
        response = await self._send(
            method,
            path,
            headers=headers,
            json=None
            if body is None
            else body.model_dump(mode="json", exclude_none=not send_nulls),
        )
        if response.status_code != expected_status:
            raise failure(response)
        return response

    async def _send(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        json: object = None,
    ) -> httpx.Response:
        """Send a request, and send the same one again while the call fails, for 30 seconds."""
        deadline = self._clock() + RETRY_SECONDS
        pause = _FIRST_PAUSE_SECONDS
        while True:
            try:
                # httpx times each step of a request, so a slow answer needs a limit on the whole.
                async with asyncio.timeout(deadline - self._clock()):
                    response = await self._http.request(
                        method, path, headers=headers, params=params, json=json
                    )
            except (httpx.RequestError, TimeoutError) as error:
                if not isinstance(error, _RETRIED_ERRORS) or self._clock() + pause >= deadline:
                    raise _no_readable_answer() from error
            else:
                if not _can_succeed_later(response) or self._clock() + pause >= deadline:
                    return response
            await self._wait(pause)
            pause = min(pause * 2, _LONGEST_PAUSE_SECONDS)


def _parse[T](answer_type: type[T], response: httpx.Response) -> T:
    try:
        return TypeAdapter(answer_type).validate_json(response.content)
    except ValidationError as error:
        raise BackendError(f"the body doesn't fit {answer_type}") from error


class _UnreadableNotification(BaseModel):
    """What a Notification of every type has. `data` stays out, because the bot can't read it."""

    id: Id
    type: str
    recipient: NotificationRecipient


# Each item falls back alone, so one that the bot can't read never costs it the others.
type _PulledItem = Annotated[
    Notification | _UnreadableNotification | object, Field(union_mode="left_to_right")
]


def read_notifications(response: httpx.Response) -> list[LeasedNotification]:
    """Read the answer to a pull. An item that names no known recipient is left out."""
    leased = []
    for item in _parse(list[_PulledItem], response):
        match item:
            case Notification(root=known):
                chat_id = _chat_of(known.recipient)
                leased.append(LeasedNotification(known.id, known.type, chat_id, item))
            case _UnreadableNotification():
                chat_id = _chat_of(item.recipient)
                leased.append(LeasedNotification(item.id, item.type, chat_id, None))
            case _:
                logger.warning("The bot can't read who a Notification is for, so it skips it")
    return leased


def _chat_of(recipient: NotificationRecipient) -> str:
    """Give the chat to send to. The private chat with a User has the same id as the User."""
    match recipient.root:
        case UserRecipient(external_id=chat_id) | GroupRecipient(external_chat_id=chat_id):
            return chat_id.root


def _can_succeed_later(response: httpx.Response) -> bool:
    """Say if the same request can still succeed later. Any other response is an answer."""
    if response.status_code != 409:
        return response.status_code >= 500
    problem = _problem(response)
    return problem is not None and problem.code == "request_in_progress"


def _no_readable_answer() -> BackendError:
    return BackendError("the backend gave no readable answer")


def _actor_headers(actor: Actor) -> dict[str, str]:
    """Name the acting Channel identity. Every request for a User sends these headers."""
    headers = {"Kitty-Actor": actor.channel_user_id}
    if actor.username:
        headers["Kitty-Actor-Username"] = actor.username
    return headers


def failure(response: httpx.Response) -> BackendError | NoticeNotAccepted | ActorNotRegistered:
    """Turn a response that isn't the one the call asked for into the exception it means."""
    problem = _problem(response)
    if problem is not None and problem.code == "notice_not_accepted":
        return NoticeNotAccepted("the User hasn't accepted the current privacy notice")
    if problem is not None and problem.code == "actor_not_registered":
        return ActorNotRegistered("the sender hasn't signed up")
    return BackendError(
        f"the backend answered {response.status_code}",
        problem,
        is_server_error=response.is_server_error,
    )


def _problem(response: httpx.Response) -> Problem | None:
    try:
        return Problem.model_validate_json(response.content)
    except ValidationError:
        return None


def _api_version(response: httpx.Response) -> ApiVersion:
    try:
        return ApiVersion.parse(response.headers["Kitty-API-Version"])
    except (KeyError, ValueError) as error:
        raise BackendError("the Kitty-API-Version header is missing or malformed") from error
