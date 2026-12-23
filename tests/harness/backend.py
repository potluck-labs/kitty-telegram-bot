"""An in-memory backend client. Its canned answers are checked against the YAML."""

import httpx

from kitty_bot.backend import Actor, ApiVersion, BackendError, Health
from kitty_bot.channel_api.models import PrivacyNotice, Problem
from tests.harness.contract import check_response, document

BACKEND_URL = "http://backend:3000"
CREATED_USER = httpx.Response(
    201,
    headers={"Kitty-API-Version": "1.0.0"},
    json={
        "user_id": "01890a5d-ac96-774b-bcce-b302099a8057",
        "personal_group": {"id": "01890a5d-ac96-774b-bcce-b302099a8058", "name": "Ana"},
    },
)


def problem(status: int, code: str, field_codes: dict[str, str] | None = None) -> httpx.Response:
    """Build a Problem Details response. `field_codes` has the code of each field that failed."""
    body: dict[str, object] = {"status": status, "code": code}
    if field_codes:
        body["errors"] = [{"field": name, "code": why} for name, why in field_codes.items()]
    return httpx.Response(
        status,
        headers={"Kitty-API-Version": "1.0.0", "Content-Type": "application/problem+json"},
        json=body,
    )


class FakeBackend:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self._sign_up_error: BackendError | None = None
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

    def refuse_sign_up(self, response: httpx.Response) -> None:
        check_response("createUser", response)
        self._sign_up_error = BackendError(
            "the backend refused", Problem.model_validate_json(response.content)
        )

    def stop_answering(self) -> None:
        self._health = self._privacy_notice = self._sign_up_error = BackendError(
            "the backend didn't answer"
        )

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

    async def create_user(
        self, actor: Actor, *, notice_version: int, first_name: str, idempotency_key: str
    ) -> None:
        self.calls.append("createUser")
        if self._sign_up_error is not None:
            raise self._sign_up_error
