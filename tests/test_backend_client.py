"""The client adapter, with each operation's request and response checked against the YAML."""

import asyncio
import json
from typing import Any
from uuid import UUID

import httpx
import pytest
import respx

from kitty_bot.backend import (
    Actor,
    ActorNotRegistered,
    ApiVersion,
    BackendError,
    Health,
    HttpBackendClient,
    NoticeNotAccepted,
)
from kitty_bot.channel_api.models import (
    Account,
    Id,
    NoticeVersion,
    PrivacyNotice,
    Transaction,
    TransactionRequest,
)
from tests.harness.backend import (
    ACCEPTED_NOTICE,
    BACKEND_URL,
    CHANGED_TIME_ZONE,
    CREATED_USER,
    DELETED_ACCOUNT,
    DIRECTORY,
    account,
    accounts,
    created_account,
    created_transaction,
    expense,
    income,
    problem,
    transfer,
    untracked_money,
    updated_account,
)
from tests.harness.contract import check_request, check_response
from tests.harness.time import FakeTime

VERSION = {"Kitty-API-Version": "1.2.0"}
INVALID_API_KEY = problem(401, "invalid_api_key")


@pytest.mark.parametrize(("status", "ok"), [(200, True), (503, False)])
async def test_health_says_if_the_backend_is_ok_and_its_contract_version(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient, status: int, ok: bool
) -> None:
    response = httpx.Response(status, headers={"Kitty-API-Version": "1.2.3"})
    check_response("getHealth", response)
    route = respx_mock.get(f"{BACKEND_URL}/health").mock(return_value=response)

    health = await http_backend.get_health()

    assert health == Health(ok=ok, api_version=ApiVersion(1, 2, 3))
    check_request("getHealth", route.calls.last.request)


async def test_the_privacy_notice_is_read_with_the_api_key_and_no_actor(
    respx_mock: respx.MockRouter,
    http_backend: HttpBackendClient,
) -> None:
    response = httpx.Response(200, headers=VERSION, json={"version": 3, "markdown": "# Privacy"})
    check_response("getPrivacyNotice", response)
    route = respx_mock.get(f"{BACKEND_URL}/v1/privacy-notice").mock(return_value=response)

    notice = await http_backend.get_privacy_notice()

    assert notice == PrivacyNotice(version=NoticeVersion(3), markdown="# Privacy")
    request = route.calls.last.request
    check_request("getPrivacyNotice", request)
    assert request.headers["Authorization"] == "Bearer channel-key"
    assert "Kitty-Actor" not in request.headers


@pytest.mark.parametrize("failure", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow")])
async def test_a_backend_that_does_not_answer_is_a_backend_error(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient, failure: httpx.TransportError
) -> None:
    respx_mock.get(f"{BACKEND_URL}/health").mock(side_effect=failure)

    with pytest.raises(BackendError):
        await http_backend.get_health()


@pytest.mark.parametrize(
    "response",
    [
        pytest.param(httpx.Response(200), id="no version"),
        pytest.param(httpx.Response(200, headers={"Kitty-API-Version": "v1"}), id="bad version"),
        pytest.param(
            httpx.Response(404, headers={"Kitty-API-Version": "1.2.0"}), id="undeclared status"
        ),
    ],
)
async def test_an_answer_outside_the_contract_is_a_backend_error(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient, response: httpx.Response
) -> None:
    respx_mock.get(f"{BACKEND_URL}/health").mock(return_value=response)

    with pytest.raises(BackendError):
        await http_backend.get_health()


def test_the_refusal_is_one_the_contract_allows() -> None:
    check_response("getPrivacyNotice", INVALID_API_KEY)


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param({"side_effect": httpx.ConnectError("refused")}, id="no answer"),
        pytest.param({"return_value": INVALID_API_KEY}, id="refused"),
        pytest.param({"return_value": httpx.Response(502, text="<html>")}, id="undeclared status"),
        pytest.param({"return_value": httpx.Response(200, text="<html>")}, id="not JSON"),
        pytest.param({"side_effect": httpx.DecodingError("not gzip")}, id="not decodable"),
        pytest.param({"return_value": httpx.Response(200, json={"version": 3})}, id="no text"),
    ],
)
async def test_a_privacy_notice_the_bot_cannot_read_is_a_backend_error(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient, answer: dict[str, Any]
) -> None:
    respx_mock.get(f"{BACKEND_URL}/v1/privacy-notice").mock(**answer)

    with pytest.raises(BackendError):
        await http_backend.get_privacy_notice()


ANA = Actor(channel_user_id="5550001", username="ana_berlin")


async def sign_up(backend: HttpBackendClient, actor: Actor = ANA) -> None:
    await backend.create_user(actor, notice_version=3, first_name="Ana", idempotency_key="tg:cb:99")


async def test_a_sign_up_sends_the_actor_the_key_and_the_agreed_notice(
    respx_mock: respx.MockRouter,
    http_backend: HttpBackendClient,
) -> None:
    check_response("createUser", CREATED_USER)
    route = respx_mock.post(f"{BACKEND_URL}/v1/users").mock(return_value=CREATED_USER)

    await sign_up(http_backend)

    request = route.calls.last.request
    check_request("createUser", request)
    assert request.headers["Authorization"] == "Bearer channel-key"
    assert request.headers["Kitty-Actor"] == "5550001"
    assert request.headers["Kitty-Actor-Username"] == "ana_berlin"
    assert request.headers["Idempotency-Key"] == "tg:cb:99"
    assert json.loads(request.content) == {"notice_version": 3, "first_name": "Ana"}


async def test_an_actor_with_no_username_sends_no_username_header(
    respx_mock: respx.MockRouter,
    http_backend: HttpBackendClient,
) -> None:
    route = respx_mock.post(f"{BACKEND_URL}/v1/users").mock(return_value=CREATED_USER)

    await sign_up(http_backend, Actor(channel_user_id="5550001", username=None))

    request = route.calls.last.request
    check_request("createUser", request)
    assert "Kitty-Actor-Username" not in request.headers


@pytest.mark.parametrize(
    ("response", "code", "field_codes"),
    [
        pytest.param(
            problem(409, "already_registered"), "already_registered", set(), id="registered"
        ),
        pytest.param(
            problem(422, "validation_failed", {"notice_version": "notice_version_outdated"}),
            "validation_failed",
            {"notice_version_outdated"},
            id="outdated notice",
        ),
    ],
)
async def test_a_refused_sign_up_says_why(
    respx_mock: respx.MockRouter,
    http_backend: HttpBackendClient,
    response: httpx.Response,
    code: str,
    field_codes: set[str],
) -> None:
    check_response("createUser", response)
    respx_mock.post(f"{BACKEND_URL}/v1/users").mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await sign_up(http_backend)

    assert refusal.value.code == code
    assert refusal.value.field_codes == field_codes


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param({"side_effect": httpx.ReadTimeout("slow")}, id="no answer"),
        pytest.param({"return_value": httpx.Response(502, text="<html>")}, id="undeclared status"),
    ],
)
async def test_a_sign_up_with_no_usable_answer_is_a_backend_error(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient, answer: dict[str, Any]
) -> None:
    respx_mock.post(f"{BACKEND_URL}/v1/users").mock(**answer)

    with pytest.raises(BackendError) as failure:
        await sign_up(http_backend)

    assert failure.value.code is None


async def test_a_notice_acceptance_sends_the_actor_the_key_and_the_agreed_version(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    check_response("acceptNotice", ACCEPTED_NOTICE)
    route = respx_mock.post(f"{BACKEND_URL}/v1/me/notice-acceptances").mock(
        return_value=ACCEPTED_NOTICE
    )

    await http_backend.accept_notice(ANA, notice_version=4, idempotency_key="tg:cb:99")

    request = route.calls.last.request
    check_request("acceptNotice", request)
    assert request.headers["Authorization"] == "Bearer channel-key"
    assert request.headers["Kitty-Actor"] == "5550001"
    assert request.headers["Kitty-Actor-Username"] == "ana_berlin"
    assert request.headers["Idempotency-Key"] == "tg:cb:99"
    assert json.loads(request.content) == {"version": 4}


async def test_a_refused_notice_acceptance_says_why(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    outdated = problem(422, "validation_failed", {"version": "notice_version_outdated"})
    check_response("acceptNotice", outdated)
    respx_mock.post(f"{BACKEND_URL}/v1/me/notice-acceptances").mock(return_value=outdated)

    with pytest.raises(BackendError) as refusal:
        await http_backend.accept_notice(ANA, notice_version=4, idempotency_key="tg:cb:99")

    assert refusal.value.field_codes == {"notice_version_outdated"}


async def test_a_time_zone_change_sends_the_actor_the_key_and_the_zone(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    check_response("setTimeZone", CHANGED_TIME_ZONE)
    route = respx_mock.put(f"{BACKEND_URL}/v1/me/time-zone").mock(return_value=CHANGED_TIME_ZONE)

    await http_backend.set_time_zone(ANA, time_zone="Europe/Lisbon", idempotency_key="tg:5550001:7")

    request = route.calls.last.request
    check_request("setTimeZone", request)
    assert request.headers["Authorization"] == "Bearer channel-key"
    assert request.headers["Kitty-Actor"] == "5550001"
    assert request.headers["Kitty-Actor-Username"] == "ana_berlin"
    assert request.headers["Idempotency-Key"] == "tg:5550001:7"
    assert json.loads(request.content) == {"time_zone": "Europe/Lisbon"}


async def test_a_refused_time_zone_change_says_why(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    unknown = problem(422, "validation_failed", {"time_zone": "time_zone_unknown"})
    check_response("setTimeZone", unknown)
    respx_mock.put(f"{BACKEND_URL}/v1/me/time-zone").mock(return_value=unknown)

    with pytest.raises(BackendError) as refusal:
        await http_backend.set_time_zone(
            ANA, time_zone="Europe/Lisbon", idempotency_key="tg:5550001:7"
        )

    assert refusal.value.field_codes == {"time_zone_unknown"}


async def test_the_directory_is_read_for_the_actor(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    check_response("getDirectory", DIRECTORY)
    route = respx_mock.get(f"{BACKEND_URL}/v1/me/directory").mock(return_value=DIRECTORY)

    directory = await http_backend.get_directory(ANA)

    request = route.calls.last.request
    check_request("getDirectory", request)
    assert request.headers["Authorization"] == "Bearer channel-key"
    assert request.headers["Kitty-Actor"] == "5550001"
    assert request.headers["Kitty-Actor-Username"] == "ana_berlin"
    assert directory.model_dump(mode="json") == DIRECTORY.json()


async def test_the_accounts_are_read_for_the_actor_with_the_closed_ones(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = accounts(
        account("Bank", 15000, is_default=True),
        account("Revolut", 0, is_closed=True),
        untracked_money(-450),
    )
    check_response("listAccounts", response)
    route = respx_mock.get(f"{BACKEND_URL}/v1/me/accounts").mock(return_value=response)

    listed = await http_backend.list_accounts(ANA)

    request = route.calls.last.request
    check_request("listAccounts", request)
    assert request.url.params["include_closed"] == "true"
    assert request.headers["Authorization"] == "Bearer channel-key"
    assert request.headers["Kitty-Actor"] == "5550001"
    assert request.headers["Kitty-Actor-Username"] == "ana_berlin"
    assert [item.model_dump(mode="json") for item in listed] == response.json()


@pytest.mark.parametrize("body", [{"accounts": []}, [{"name": "Bank"}]])
async def test_accounts_the_bot_cannot_read_are_a_backend_error(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient, body: object
) -> None:
    respx_mock.get(f"{BACKEND_URL}/v1/me/accounts").mock(
        return_value=httpx.Response(200, json=body)
    )

    with pytest.raises(BackendError):
        await http_backend.list_accounts(ANA)


async def add_visa(backend: HttpBackendClient) -> Account:
    return await backend.create_account(
        ANA, name="visa", opening_balance=-32000, idempotency_key="tg:5550001:7"
    )


async def test_a_new_account_sends_the_actor_the_key_the_name_and_the_cents(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = created_account(account("visa", -32000))
    check_response("createAccount", response)
    route = respx_mock.post(f"{BACKEND_URL}/v1/me/accounts").mock(return_value=response)

    created = await add_visa(http_backend)

    request = route.calls.last.request
    check_request("createAccount", request)
    assert request.headers["Authorization"] == "Bearer channel-key"
    assert request.headers["Kitty-Actor"] == "5550001"
    assert request.headers["Kitty-Actor-Username"] == "ana_berlin"
    assert request.headers["Idempotency-Key"] == "tg:5550001:7"
    assert json.loads(request.content) == {"name": "visa", "opening_balance": -32000}
    assert created.model_dump(mode="json") == response.json()


@pytest.mark.parametrize(
    ("response", "code", "field_codes"),
    [
        pytest.param(problem(409, "name_taken"), "name_taken", set(), id="taken"),
        pytest.param(
            problem(422, "validation_failed", {"name": "name_invalid"}),
            "validation_failed",
            {"name_invalid"},
            id="invalid",
        ),
    ],
)
async def test_a_refused_new_account_says_why(
    respx_mock: respx.MockRouter,
    http_backend: HttpBackendClient,
    response: httpx.Response,
    code: str,
    field_codes: set[str],
) -> None:
    check_response("createAccount", response)
    respx_mock.post(f"{BACKEND_URL}/v1/me/accounts").mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await add_visa(http_backend)

    assert refusal.value.code == code
    assert refusal.value.field_codes == field_codes


async def test_a_new_account_the_bot_cannot_read_is_a_backend_error(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    respx_mock.post(f"{BACKEND_URL}/v1/me/accounts").mock(
        return_value=httpx.Response(201, json={"name": "visa"})
    )

    with pytest.raises(BackendError):
        await add_visa(http_backend)


VISA_ID = "01890a5d-ac96-774b-bcce-b302099a805c"
VISA_URL = f"{BACKEND_URL}/v1/me/accounts/{VISA_ID}"


async def test_a_renamed_account_sends_the_actor_the_key_and_only_the_name(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = updated_account(account("Credit card", -32000) | {"id": VISA_ID})
    check_response("updateAccount", response)
    route = respx_mock.patch(VISA_URL).mock(return_value=response)

    updated = await http_backend.update_account(
        ANA, Id(UUID(VISA_ID)), name="Credit card", idempotency_key="tg:5550001:7"
    )

    request = route.calls.last.request
    check_request("updateAccount", request)
    assert request.headers["Authorization"] == "Bearer channel-key"
    assert request.headers["Kitty-Actor"] == "5550001"
    assert request.headers["Kitty-Actor-Username"] == "ana_berlin"
    assert request.headers["Idempotency-Key"] == "tg:5550001:7"
    assert json.loads(request.content) == {"name": "Credit card"}
    assert updated.model_dump(mode="json") == response.json()


@pytest.mark.parametrize("cents", [4000, 0, -32000])
async def test_a_changed_opening_balance_sends_only_the_cents(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient, cents: int
) -> None:
    response = updated_account(account("Visa", cents) | {"id": VISA_ID, "opening_balance": cents})
    check_response("updateAccount", response)
    route = respx_mock.patch(VISA_URL).mock(return_value=response)

    updated = await http_backend.update_account(
        ANA, Id(UUID(VISA_ID)), opening_balance=cents, idempotency_key="tg:5550001:7"
    )

    request = route.calls.last.request
    check_request("updateAccount", request)
    assert json.loads(request.content) == {"opening_balance": cents}
    assert updated.opening_balance == cents


async def test_a_refused_account_update_says_why(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = problem(409, "untracked_money_restricted")
    check_response("updateAccount", response)
    respx_mock.patch(VISA_URL).mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await http_backend.update_account(
            ANA, Id(UUID(VISA_ID)), opening_balance=0, idempotency_key="tg:5550001:7"
        )

    assert refusal.value.code == "untracked_money_restricted"


async def test_closing_an_account_sends_the_actor_and_the_key_without_a_body(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = updated_account(account("Visa", 0, is_closed=True) | {"id": VISA_ID})
    check_response("closeAccount", response)
    route = respx_mock.post(f"{VISA_URL}/close").mock(return_value=response)

    closed = await http_backend.close_account(
        ANA, Id(UUID(VISA_ID)), idempotency_key="tg:5550001:7"
    )

    request = route.calls.last.request
    check_request("closeAccount", request)
    assert request.headers["Authorization"] == "Bearer channel-key"
    assert request.headers["Kitty-Actor"] == "5550001"
    assert request.headers["Kitty-Actor-Username"] == "ana_berlin"
    assert request.headers["Idempotency-Key"] == "tg:5550001:7"
    assert request.content == b""
    assert closed.model_dump(mode="json") == response.json()


async def test_reopening_an_account_sends_the_actor_and_the_key_without_a_body(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = updated_account(account("Visa", 0) | {"id": VISA_ID})
    check_response("reopenAccount", response)
    route = respx_mock.post(f"{VISA_URL}/reopen").mock(return_value=response)

    reopened = await http_backend.reopen_account(
        ANA, Id(UUID(VISA_ID)), idempotency_key="tg:5550001:7"
    )

    request = route.calls.last.request
    check_request("reopenAccount", request)
    assert request.headers["Authorization"] == "Bearer channel-key"
    assert request.headers["Kitty-Actor"] == "5550001"
    assert request.headers["Kitty-Actor-Username"] == "ana_berlin"
    assert request.headers["Idempotency-Key"] == "tg:5550001:7"
    assert request.content == b""
    assert reopened.model_dump(mode="json") == response.json()


async def test_a_refused_close_says_why(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = problem(409, "account_not_empty")
    check_response("closeAccount", response)
    respx_mock.post(f"{VISA_URL}/close").mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await http_backend.close_account(ANA, Id(UUID(VISA_ID)), idempotency_key="tg:5550001:7")

    assert refusal.value.code == "account_not_empty"


async def test_deleting_an_account_sends_the_actor_and_the_key_without_a_body(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    check_response("deleteAccount", DELETED_ACCOUNT)
    route = respx_mock.delete(VISA_URL).mock(return_value=DELETED_ACCOUNT)

    await http_backend.delete_account(ANA, Id(UUID(VISA_ID)), idempotency_key="tg:5550001:7")

    request = route.calls.last.request
    check_request("deleteAccount", request)
    assert request.headers["Authorization"] == "Bearer channel-key"
    assert request.headers["Kitty-Actor"] == "5550001"
    assert request.headers["Kitty-Actor-Username"] == "ana_berlin"
    assert request.headers["Idempotency-Key"] == "tg:5550001:7"
    assert request.content == b""


async def test_a_refused_deletion_says_why(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = problem(409, "account_has_postings")
    check_response("deleteAccount", response)
    respx_mock.delete(VISA_URL).mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await http_backend.delete_account(ANA, Id(UUID(VISA_ID)), idempotency_key="tg:5550001:7")

    assert refusal.value.code == "account_has_postings"


async def test_choosing_the_default_account_sends_the_actor_the_key_and_the_account(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = updated_account(account("Visa", 0, is_default=True) | {"id": VISA_ID})
    check_response("setDefaultAccount", response)
    route = respx_mock.put(f"{BACKEND_URL}/v1/me/default-account").mock(return_value=response)

    chosen = await http_backend.set_default_account(
        ANA, Id(UUID(VISA_ID)), idempotency_key="tg:5550001:7"
    )

    request = route.calls.last.request
    check_request("setDefaultAccount", request)
    assert request.headers["Authorization"] == "Bearer channel-key"
    assert request.headers["Kitty-Actor"] == "5550001"
    assert request.headers["Kitty-Actor-Username"] == "ana_berlin"
    assert request.headers["Idempotency-Key"] == "tg:5550001:7"
    assert json.loads(request.content) == {"account_id": VISA_ID}
    assert chosen.model_dump(mode="json") == response.json()


async def test_a_refused_default_account_says_why(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = problem(409, "account_closed")
    check_response("setDefaultAccount", response)
    respx_mock.put(f"{BACKEND_URL}/v1/me/default-account").mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await http_backend.set_default_account(
            ANA, Id(UUID(VISA_ID)), idempotency_key="tg:5550001:7"
        )

    assert refusal.value.code == "account_closed"


@pytest.mark.parametrize(
    ("refusal", "exception"),
    [
        pytest.param(
            problem(403, "notice_not_accepted", current_version=4), NoticeNotAccepted, id="notice"
        ),
        pytest.param(problem(403, "actor_not_registered"), ActorNotRegistered, id="sign-up"),
    ],
)
async def test_a_refusal_that_the_dispatcher_answers_is_not_a_backend_error(
    respx_mock: respx.MockRouter,
    http_backend: HttpBackendClient,
    refusal: httpx.Response,
    exception: type[Exception],
) -> None:
    check_response("getDirectory", refusal)
    respx_mock.get(f"{BACKEND_URL}/v1/me/directory").mock(return_value=refusal)

    with pytest.raises(exception) as raised:
        await http_backend.get_directory(ANA)

    # A handler that catches BackendError must let this one through to the dispatcher.
    assert not isinstance(raised.value, BackendError)


NO_ANSWER = httpx.ConnectError("refused")


async def test_a_call_that_succeeds_on_its_third_attempt_returns_normally(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    route = respx_mock.post(f"{BACKEND_URL}/v1/users").mock(
        side_effect=[NO_ANSWER, httpx.Response(502), CREATED_USER]
    )

    await sign_up(http_backend)

    assert route.call_count == 3


async def test_every_attempt_of_one_call_sends_the_same_request_with_the_same_key(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    in_progress = problem(409, "request_in_progress")
    check_response("createUser", in_progress)
    route = respx_mock.post(f"{BACKEND_URL}/v1/users").mock(
        side_effect=[
            httpx.ReadTimeout("slow"),
            httpx.RemoteProtocolError("closed without an answer"),
            in_progress,
            httpx.Response(503),
            CREATED_USER,
        ]
    )

    await sign_up(http_backend)

    requests = [call.request for call in route.calls]
    assert [request.headers["Idempotency-Key"] for request in requests] == ["tg:cb:99"] * 5
    for request in requests:
        check_request("createUser", request)
        assert request.content == requests[0].content


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param(problem(400, "invalid_request"), id="400"),
        pytest.param(INVALID_API_KEY, id="401"),
        pytest.param(problem(409, "already_registered"), id="409 with another code"),
        pytest.param(httpx.Response(409, text="<html>"), id="409 with no code"),
        pytest.param(problem(422, "idempotency_key_reused"), id="422"),
        pytest.param(httpx.Response(429), id="429"),
    ],
)
async def test_any_other_4xx_is_an_answer_and_is_not_retried(
    respx_mock: respx.MockRouter,
    http_backend: HttpBackendClient,
    time: FakeTime,
    answer: httpx.Response,
) -> None:
    route = respx_mock.post(f"{BACKEND_URL}/v1/users").mock(return_value=answer)

    with pytest.raises(BackendError):
        await sign_up(http_backend)

    assert route.call_count == 1
    assert time.now == 0


async def test_a_health_check_is_not_retried(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient, time: FakeTime
) -> None:
    route = respx_mock.get(f"{BACKEND_URL}/health").mock(side_effect=NO_ANSWER)

    with pytest.raises(BackendError):
        await http_backend.get_health()

    assert route.call_count == 1
    assert time.now == 0


async def test_an_attempt_that_never_ends_is_cut_off_after_30_seconds(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient, time: FakeTime
) -> None:
    attempts: list[float] = []

    async def hang_near_the_end(request: httpx.Request) -> httpx.Response:
        attempts.append(time.now)
        if len(attempts) == 1:
            time.now = 29.49
            raise httpx.ReadTimeout("slow", request=request)
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    respx_mock.post(f"{BACKEND_URL}/v1/users").mock(side_effect=hang_near_the_end)

    # The second attempt starts at 29.99, so the client cuts it off after 10 real milliseconds.
    async with asyncio.timeout(2):
        with pytest.raises(BackendError):
            await sign_up(http_backend)

    assert attempts == [0, 29.99]


async def test_the_pause_between_attempts_grows_to_two_seconds(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient, time: FakeTime
) -> None:
    attempts: list[float] = []

    def refuse(request: httpx.Request) -> httpx.Response:
        attempts.append(time.now)
        raise httpx.ConnectError("refused", request=request)

    respx_mock.post(f"{BACKEND_URL}/v1/users").mock(side_effect=refuse)

    with pytest.raises(BackendError):
        await sign_up(http_backend)

    assert attempts[:5] == [0, 0.5, 1.5, 3.5, 5.5]
    assert attempts[-1] == 29.5


async def test_an_answer_that_cannot_be_decoded_is_not_retried(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    route = respx_mock.get(f"{BACKEND_URL}/v1/privacy-notice").mock(
        side_effect=httpx.DecodingError("not gzip")
    )

    with pytest.raises(BackendError):
        await http_backend.get_privacy_notice()

    assert route.call_count == 1


INCOME_BODY = {
    "kind": "income",
    "amount": 240_000,
    "note": "salary november",
    "happened_at": "2026-11-20T17:30:00Z",
    "account_id": VISA_ID,
}
VISA = account("Visa", 0) | {"id": VISA_ID}
CASH = account("Cash", 0)


async def record_transaction(backend: HttpBackendClient, body: dict[str, object]) -> Transaction:
    request = TransactionRequest.model_validate(body)
    return await backend.create_transaction(ANA, request, idempotency_key="tg:5550001:7")


@pytest.mark.parametrize(
    ("body", "item"),
    [
        pytest.param(INCOME_BODY, income(VISA, note="salary"), id="income with every field"),
        pytest.param(
            {"kind": "income", "amount": 5000, "happened_at": "2026-11-20T17:30:00Z"},
            income(VISA),
            id="income without an account and a note",
        ),
        pytest.param(
            {
                "kind": "transfer",
                "amount": 20_000,
                "note": "for the market",
                "happened_at": "2026-11-20T17:30:00Z",
                "from_account_id": VISA_ID,
                "to_account_id": CASH["id"],
            },
            transfer(VISA, CASH, note="for the market"),
            id="transfer",
        ),
    ],
)
async def test_a_transaction_sends_the_actor_the_key_and_only_the_fields_it_has(
    respx_mock: respx.MockRouter,
    http_backend: HttpBackendClient,
    body: dict[str, object],
    item: dict[str, object],
) -> None:
    response = created_transaction(item)
    check_response("createTransaction", response)
    route = respx_mock.post(f"{BACKEND_URL}/v1/transactions").mock(return_value=response)

    recorded = await record_transaction(http_backend, body)

    request = route.calls.last.request
    check_request("createTransaction", request)
    assert request.headers["Authorization"] == "Bearer channel-key"
    assert request.headers["Kitty-Actor"] == "5550001"
    assert request.headers["Kitty-Actor-Username"] == "ana_berlin"
    assert request.headers["Idempotency-Key"] == "tg:5550001:7"
    assert json.loads(request.content) == body
    assert recorded.model_dump(mode="json") == response.json()


MEMBER_ID = "01890a5d-ac96-774b-bcce-b302099a8059"
EXPENSE_BODY = {
    "kind": "expense",
    "amount": 3690,
    "group_id": "01890a5d-ac96-774b-bcce-b302099a8058",
    "category_id": "01890a5d-ac96-774b-bcce-b302099a805a",
    "payer_member_id": MEMBER_ID,
    "split": {"kind": "equal", "member_ids": [MEMBER_ID]},
    "happened_at": "2026-11-20T17:30:00Z",
    "origin_chat_id": "5550001",
}


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(
            EXPENSE_BODY | {"account_id": VISA_ID, "merchant": "Lidl", "note": "milk"},
            id="every field",
        ),
        pytest.param(EXPENSE_BODY, id="no account, no merchant, and no note"),
    ],
)
async def test_an_expense_matches_the_contract_and_has_only_the_fields_it_was_given(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient, body: dict[str, object]
) -> None:
    response = created_transaction(expense("Groceries", account("Visa", 0) | {"id": VISA_ID}))
    check_response("createTransaction", response)
    route = respx_mock.post(f"{BACKEND_URL}/v1/transactions").mock(return_value=response)

    recorded = await record_transaction(http_backend, body)

    request = route.calls.last.request
    check_request("createTransaction", request)
    assert json.loads(request.content) == body
    assert recorded.model_dump(mode="json") == response.json()


@pytest.mark.parametrize(
    ("response", "code", "field_codes"),
    [
        pytest.param(problem(409, "account_closed"), "account_closed", set(), id="closed"),
        pytest.param(
            problem(422, "validation_failed", {"account_id": "no_account"}),
            "validation_failed",
            {"no_account"},
            id="no account",
        ),
    ],
)
async def test_a_refused_transaction_says_why(
    respx_mock: respx.MockRouter,
    http_backend: HttpBackendClient,
    response: httpx.Response,
    code: str,
    field_codes: set[str],
) -> None:
    check_response("createTransaction", response)
    respx_mock.post(f"{BACKEND_URL}/v1/transactions").mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await record_transaction(http_backend, INCOME_BODY)

    assert refusal.value.code == code
    assert refusal.value.field_codes == field_codes
