"""An in-memory backend client. Its canned answers are checked against the YAML."""

import httpx

from kitty_bot.backend import ApiVersion, BackendError, Health
from tests.harness.contract import check_response, document


class FakeBackend:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.answer_health(document()["info"]["version"])

    def answer_health(self, api_version: str, *, ok: bool = True) -> None:
        check_response(
            "getHealth",
            httpx.Response(200 if ok else 503, headers={"Kitty-API-Version": api_version}),
        )
        self._health: Health | BackendError = Health(ok, ApiVersion.parse(api_version))

    def stop_answering(self) -> None:
        self._health = BackendError("the backend didn't answer")

    async def get_health(self) -> Health:
        self.calls.append("getHealth")
        if isinstance(self._health, BackendError):
            raise self._health
        return self._health
