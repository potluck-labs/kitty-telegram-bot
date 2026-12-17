"""The client adapter for the Kitty backend, as contracts/channel-api.yaml describes it."""

import re
from collections.abc import Awaitable, Generator
from dataclasses import dataclass
from typing import NamedTuple, Protocol, Self

import httpx
from pydantic import ValidationError

from kitty_bot.channel_api.models import PrivacyNotice

TIMEOUT_SECONDS = 10.0


class BackendError(Exception):
    """The backend didn't answer, or answered something the contract doesn't allow."""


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


class BackendClient(Protocol):
    """Every call the bot makes to the backend."""

    async def get_health(self) -> Health: ...

    async def get_privacy_notice(self) -> PrivacyNotice: ...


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
            raise BackendError(f"the backend answered {response.status_code}")
        try:
            return PrivacyNotice.model_validate_json(response.content)
        except ValidationError as error:
            raise BackendError("the body isn't a privacy notice") from error

    @staticmethod
    async def _send(request: Awaitable[httpx.Response]) -> httpx.Response:
        try:
            return await request
        except httpx.RequestError as error:
            raise BackendError("the backend gave no readable answer") from error


def _api_version(response: httpx.Response) -> ApiVersion:
    try:
        return ApiVersion.parse(response.headers["Kitty-API-Version"])
    except (KeyError, ValueError) as error:
        raise BackendError("the Kitty-API-Version header is missing or malformed") from error
