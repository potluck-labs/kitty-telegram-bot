"""An in-memory backend client. Its canned answers are checked against the YAML."""

import httpx

from kitty_bot.backend import ApiVersion, BackendError, Health
from kitty_bot.channel_api.models import PrivacyNotice
from tests.harness.contract import check_response, document


class FakeBackend:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.answer_health(document()["info"]["version"])
        self.answer_privacy_notice(1, "# Privacy")

    def answer_health(self, api_version: str, *, ok: bool = True) -> None:
        check_response(
            "getHealth",
            httpx.Response(200 if ok else 503, headers={"Kitty-API-Version": api_version}),
        )
        self._health: Health | BackendError = Health(ok, ApiVersion.parse(api_version))

    def answer_privacy_notice(self, version: int, markdown: str) -> None:
        response = httpx.Response(
            200,
            headers={"Kitty-API-Version": document()["info"]["version"]},
            json={"version": version, "markdown": markdown},
        )
        check_response("getPrivacyNotice", response)
        self._privacy_notice: PrivacyNotice | BackendError = PrivacyNotice.model_validate_json(
            response.content
        )

    def stop_answering(self) -> None:
        self._health = self._privacy_notice = BackendError("the backend didn't answer")

    async def get_health(self) -> Health:
        self.calls.append("getHealth")
        if isinstance(self._health, BackendError):
            raise self._health
        return self._health

    async def get_privacy_notice(self) -> PrivacyNotice:
        self.calls.append("getPrivacyNotice")
        if isinstance(self._privacy_notice, BackendError):
            raise self._privacy_notice
        return self._privacy_notice
