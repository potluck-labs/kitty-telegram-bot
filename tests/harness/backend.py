"""An in-memory backend client. Its canned answers are checked against the YAML."""

import httpx

from kitty_bot.backend import (
    Actor,
    ActorNotRegistered,
    ApiVersion,
    BackendError,
    Health,
    NoticeNotAccepted,
    failure,
)
from kitty_bot.channel_api.models import Directory, PrivacyNotice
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

DIRECTORY = httpx.Response(
    200,
    headers={"Kitty-API-Version": "1.1.0"},
    json={
        "user_id": "01890a5d-ac96-774b-bcce-b302099a8057",
        "time_zone": "Europe/Berlin",
        "groups": [
            {
                "id": "01890a5d-ac96-774b-bcce-b302099a8058",
                "name": "Ana",
                "is_personal": True,
                "has_chat": False,
                "members": [
                    {
                        "id": "01890a5d-ac96-774b-bcce-b302099a8059",
                        "name": "Ana",
                        "username": "ana_berlin",
                        "is_me": True,
                        "is_placeholder": False,
                    }
                ],
                "categories": [{"id": "01890a5d-ac96-774b-bcce-b302099a805a", "name": "Groceries"}],
            }
        ],
        "accounts": [
            {
                "id": "01890a5d-ac96-774b-bcce-b302099a805b",
                "name": "Bank",
                "is_default": True,
                "is_untracked": False,
                "is_closed": False,
            }
        ],
    },
)

ACCEPTED_NOTICE = httpx.Response(204, headers={"Kitty-API-Version": "1.1.0"})
CHANGED_TIME_ZONE = httpx.Response(
    204, headers={"Kitty-API-Version": document()["info"]["version"]}
)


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


type Refusal = BackendError | NoticeNotAccepted | ActorNotRegistered


class FakeBackend:
    """A backend where the sender is a User, until the test says otherwise."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self._sign_up_error: Refusal | None = None
        self._acceptance_error: Refusal | None = None
        self._time_zone_error: Refusal | None = None
        self._directory: Directory | Refusal = Directory.model_validate_json(DIRECTORY.content)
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
        self._directory = failure(response)

    def refuse_time_zone(self, response: httpx.Response) -> None:
        check_response("setTimeZone", response)
        self._time_zone_error = failure(response)

    def stop_answering(self) -> None:
        no_answer = BackendError("the backend didn't answer")
        self._health = self._privacy_notice = self._directory = no_answer
        self._sign_up_error = self._acceptance_error = self._time_zone_error = no_answer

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

    async def get_directory(self, actor: Actor) -> Directory:
        self.calls.append("getDirectory")
        if isinstance(self._directory, Exception):
            raise self._directory
        return self._directory

    async def set_time_zone(self, actor: Actor, *, time_zone: str, idempotency_key: str) -> None:
        self.calls.append("setTimeZone")
        if self._time_zone_error is not None:
            raise self._time_zone_error
