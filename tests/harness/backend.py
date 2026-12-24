"""An in-memory backend client. Its canned answers are checked against the YAML."""

import httpx

from kitty_bot.backend import (
    Actor,
    ApiVersion,
    BackendError,
    Health,
    NoticeNotAccepted,
    failure,
)
from kitty_bot.channel_api.models import PrivacyNotice
from tests.harness.contract import check_response, document

BACKEND_URL = "http://backend:3000"
CREATED_USER = httpx.Response(
    201,
    headers={"Kitty-API-Version": "1.1.0"},
    json={
        "user_id": "01890a5d-ac96-774b-bcce-b302099a8057",
        "personal_group": {"id": "01890a5d-ac96-774b-bcce-b302099a8058", "name": "Ana"},
    },
)

ACCEPTED_NOTICE = httpx.Response(204, headers={"Kitty-API-Version": "1.1.0"})


def problem(
    status: int,
    code: str,
    field_codes: dict[str, str] | None = None,
    *,
    current_version: int | None = None,
) -> httpx.Response:
    """Build a Problem Details response. `field_codes` has the code of each field that failed."""
    body: dict[str, object] = {"status": status, "code": code}
    if current_version is not None:
        body["current_version"] = current_version
    if field_codes:
        body["errors"] = [{"field": name, "code": why} for name, why in field_codes.items()]
    return httpx.Response(
        status,
        headers={"Kitty-API-Version": "1.1.0", "Content-Type": "application/problem+json"},
        json=body,
    )


class FakeBackend:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self._sign_up_error: BackendError | NoticeNotAccepted | None = None
        self._acceptance_error: BackendError | NoticeNotAccepted | None = None
        self._directory_error: BackendError | NoticeNotAccepted | None = None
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
        self._sign_up_error = failure(response)

    def refuse_notice_acceptance(self, response: httpx.Response) -> None:
        check_response("acceptNotice", response)
        self._acceptance_error = failure(response)

    def refuse_directory(self, response: httpx.Response) -> None:
        check_response("getDirectory", response)
        self._directory_error = failure(response)

    def stop_answering(self) -> None:
        no_answer = BackendError("the backend didn't answer")
        self._health = self._privacy_notice = no_answer
        self._sign_up_error = self._acceptance_error = no_answer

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

    async def accept_notice(
        self, actor: Actor, *, notice_version: int, idempotency_key: str
    ) -> None:
        self.calls.append("acceptNotice")
        if self._acceptance_error is not None:
            raise self._acceptance_error

    async def get_directory(self) -> None:
        """Stand in for the calls of later commands. The real client doesn't have it yet."""
        self.calls.append("getDirectory")
        if self._directory_error is not None:
            raise self._directory_error
