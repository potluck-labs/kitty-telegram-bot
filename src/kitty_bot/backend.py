"""The client adapter for the Kitty backend, as contracts/channel-api.yaml describes it."""

import re
from collections.abc import Awaitable, Generator
from dataclasses import dataclass, field
from typing import NamedTuple, Protocol, Self

import httpx
from pydantic import ValidationError

from kitty_bot.channel_api.models import CreateUserRequest, NoticeVersion, PrivacyNotice, Problem

TIMEOUT_SECONDS = 10.0


class BackendError(Exception):
    """The backend didn't answer, refused, or answered something the contract doesn't allow.

    A refusal has the `code` of its Problem Details, and the codes of the fields that failed.
    """

    def __init__(self, message: str, problem: Problem | None = None) -> None:
        super().__init__(message)
        self.code = problem.code if problem else None
        self.field_codes = {error.code for error in (problem and problem.errors) or []}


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


class BackendClient(Protocol):
    """Every call the bot makes to the backend."""

    async def get_health(self) -> Health: ...

    async def get_privacy_notice(self) -> PrivacyNotice: ...

    async def create_user(
        self, actor: Actor, *, notice_version: int, first_name: str, idempotency_key: str
    ) -> None: ...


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

    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    async def get_health(self) -> Health:
        # The contract sends no API key to /health.
        response = await self._send(self._http.get("/health", auth=None))
        if response.status_code not in (200, 503):
            raise BackendError(f"the contract has no status {response.status_code} here")
        return Health(ok=response.status_code == 200, api_version=_api_version(response))

    async def get_privacy_notice(self) -> PrivacyNotice:
        response = await self._send(self._http.get("/v1/privacy-notice"))
        if response.status_code != 200:
            raise _failure(response)
        try:
            return PrivacyNotice.model_validate_json(response.content)
        except ValidationError as error:
            raise BackendError("the body isn't a privacy notice") from error

    async def create_user(
        self, actor: Actor, *, notice_version: int, first_name: str, idempotency_key: str
    ) -> None:
        body = CreateUserRequest(
            notice_version=NoticeVersion(notice_version), first_name=first_name
        )
        response = await self._send(
            self._http.post(
                "/v1/users",
                headers=_actor_headers(actor) | {"Idempotency-Key": idempotency_key},
                json=body.model_dump(mode="json"),
            )
        )
        if response.status_code != 201:
            raise _failure(response)

    @staticmethod
    async def _send(request: Awaitable[httpx.Response]) -> httpx.Response:
        try:
            return await request
        except httpx.RequestError as error:
            raise BackendError("the backend gave no readable answer") from error


def _actor_headers(actor: Actor) -> dict[str, str]:
    """Name the acting Channel identity. Every request for a User sends these headers."""
    headers = {"Kitty-Actor": actor.channel_user_id}
    if actor.username:
        headers["Kitty-Actor-Username"] = actor.username
    return headers


def _failure(response: httpx.Response) -> BackendError:
    message = f"the backend answered {response.status_code}"
    try:
        return BackendError(message, Problem.model_validate_json(response.content))
    except ValidationError:
        return BackendError(message)


def _api_version(response: httpx.Response) -> ApiVersion:
    try:
        return ApiVersion.parse(response.headers["Kitty-API-Version"])
    except (KeyError, ValueError) as error:
        raise BackendError("the Kitty-API-Version header is missing or malformed") from error
