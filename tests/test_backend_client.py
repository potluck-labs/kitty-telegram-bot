"""The client adapter, with each operation's request and response checked against the YAML."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

import httpx
import pytest
import respx
from pydantic import SecretStr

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
    Ack,
    ChannelId,
    Chat,
    CreateGroupByName,
    CreateGroupForChat,
    CreateGroupRequest,
    Id,
    LeaseRenewal,
    NoticeVersion,
    PrivacyNotice,
    Result,
    Transaction,
    TransactionRequest,
)
from tests.harness.backend import (
    ACCEPTED_NOTICE,
    ACKED,
    BACKEND_URL,
    CHANGED_TIME_ZONE,
    CHAT_ID,
    CREATED_USER,
    DELETED_ACCOUNT,
    DELETED_TRANSACTION,
    DIRECTORY,
    FLAT_GROUP,
    FLAT_GROUP_ID,
    UNLINKED_CHAT,
    account,
    accounts,
    answer,
    balance_line,
    balances,
    chat_link,
    created_account,
    created_group,
    created_transaction,
    expense,
    group,
    group_member,
    income,
    invite_code,
    joined,
    lease_renewal,
    leased,
    link_code,
    linked_chat,
    member_joined,
    new_group,
    notification,
    placeholder_id,
    problem,
    read_transaction,
    transfer,
    untracked_money,
    updated_account,
)
from tests.harness.contract import check_request, check_response
from tests.harness.logs import LogOutput
from tests.harness.private_values import ZELDAS_VALUES, assert_holds_no_private_value
from tests.harness.time import FakeTime

VERSION = {"Kitty-API-Version": "1.3.0"}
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
            httpx.Response(404, headers={"Kitty-API-Version": "1.3.0"}), id="undeclared status"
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


def assert_sent_for_ana(request: httpx.Request, *, idempotency_key: str | None = None) -> None:
    """Check the headers of a request for a User. Only a change has an idempotency key."""
    assert request.headers["Authorization"] == "Bearer channel-key"
    assert request.headers["Kitty-Actor"] == "5550001"
    assert request.headers["Kitty-Actor-Username"] == "ana_berlin"
    assert request.headers.get("Idempotency-Key") == idempotency_key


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
    assert_sent_for_ana(request, idempotency_key="tg:cb:99")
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
    assert_sent_for_ana(request, idempotency_key="tg:cb:99")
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
    assert_sent_for_ana(request, idempotency_key="tg:5550001:7")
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


@pytest.mark.parametrize("last_initial", ["N", None])
async def test_joining_a_group_sends_the_actor_the_key_the_code_and_the_names(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient, last_initial: str | None
) -> None:
    response = joined("Flat 3B", "Ana N.", warnings=["same_group_name"])
    check_response("joinGroup", response)
    route = respx_mock.post(f"{BACKEND_URL}/v1/memberships").mock(return_value=response)

    membership = await http_backend.join_group(
        ANA,
        invite_code=SecretStr("Zk3_9-qWx"),
        first_name="Ana",
        last_initial=last_initial,
        idempotency_key="tg:5550001:7",
    )

    request = route.calls.last.request
    check_request("joinGroup", request)
    assert_sent_for_ana(request, idempotency_key="tg:5550001:7")
    # The contract requires `last_initial`, also when it is null.
    assert json.loads(request.content) == {
        "invite_code": "Zk3_9-qWx",
        "first_name": "Ana",
        "last_initial": last_initial,
    }
    assert membership.model_dump(mode="json") == response.json()


async def test_a_refused_join_says_which_limit_it_goes_over(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    full = problem(409, "limit_reached", limit="group_members")
    check_response("joinGroup", full)
    respx_mock.post(f"{BACKEND_URL}/v1/memberships").mock(return_value=full)

    with pytest.raises(BackendError) as refusal:
        await http_backend.join_group(
            ANA,
            invite_code=SecretStr("Zk3_9-qWx"),
            first_name="Ana",
            last_initial=None,
            idempotency_key="tg:5550001:7",
        )

    assert (refusal.value.code, refusal.value.limit) == ("limit_reached", "group_members")


async def test_the_directory_is_read_for_the_actor(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    check_response("getDirectory", DIRECTORY)
    route = respx_mock.get(f"{BACKEND_URL}/v1/me/directory").mock(return_value=DIRECTORY)

    directory = await http_backend.get_directory(ANA)

    request = route.calls.last.request
    check_request("getDirectory", request)
    assert_sent_for_ana(request)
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
    assert_sent_for_ana(request)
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
    assert_sent_for_ana(request, idempotency_key="tg:5550001:7")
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
    assert_sent_for_ana(request, idempotency_key="tg:5550001:7")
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


@pytest.mark.parametrize(
    ("change", "action", "operation", "is_closed"),
    [
        pytest.param(HttpBackendClient.close_account, "close", "closeAccount", True, id="close"),
        pytest.param(
            HttpBackendClient.reopen_account, "reopen", "reopenAccount", False, id="reopen"
        ),
    ],
)
async def test_closing_or_reopening_an_account_sends_the_actor_and_the_key_without_a_body(
    respx_mock: respx.MockRouter,
    http_backend: HttpBackendClient,
    change: Callable[..., Awaitable[Account]],
    action: str,
    operation: str,
    is_closed: bool,
) -> None:
    response = updated_account(account("Visa", 0, is_closed=is_closed) | {"id": VISA_ID})
    check_response(operation, response)
    route = respx_mock.post(f"{VISA_URL}/{action}").mock(return_value=response)

    changed = await change(http_backend, ANA, Id(UUID(VISA_ID)), idempotency_key="tg:5550001:7")

    request = route.calls.last.request
    check_request(operation, request)
    assert_sent_for_ana(request, idempotency_key="tg:5550001:7")
    assert request.content == b""
    assert changed.model_dump(mode="json") == response.json()


async def test_deleting_an_account_sends_the_actor_and_the_key_without_a_body(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    check_response("deleteAccount", DELETED_ACCOUNT)
    route = respx_mock.delete(VISA_URL).mock(return_value=DELETED_ACCOUNT)

    await http_backend.delete_account(ANA, Id(UUID(VISA_ID)), idempotency_key="tg:5550001:7")

    request = route.calls.last.request
    check_request("deleteAccount", request)
    assert_sent_for_ana(request, idempotency_key="tg:5550001:7")
    assert request.content == b""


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
    assert_sent_for_ana(request, idempotency_key="tg:5550001:7")
    assert json.loads(request.content) == {"account_id": VISA_ID}
    assert chosen.model_dump(mode="json") == response.json()


@pytest.mark.parametrize(
    ("change", "method", "url", "operation", "code"),
    [
        pytest.param(
            HttpBackendClient.close_account,
            "POST",
            f"{VISA_URL}/close",
            "closeAccount",
            "account_not_empty",
            id="close",
        ),
        pytest.param(
            HttpBackendClient.delete_account,
            "DELETE",
            VISA_URL,
            "deleteAccount",
            "account_has_postings",
            id="delete",
        ),
        pytest.param(
            HttpBackendClient.set_default_account,
            "PUT",
            f"{BACKEND_URL}/v1/me/default-account",
            "setDefaultAccount",
            "account_closed",
            id="default",
        ),
    ],
)
async def test_a_refused_change_of_an_account_says_why(
    respx_mock: respx.MockRouter,
    http_backend: HttpBackendClient,
    change: Callable[..., Awaitable[object]],
    method: str,
    url: str,
    operation: str,
    code: str,
) -> None:
    response = problem(409, code)
    check_response(operation, response)
    respx_mock.request(method, url).mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await change(http_backend, ANA, Id(UUID(VISA_ID)), idempotency_key="tg:5550001:7")

    assert refusal.value.code == code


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


HAPPENED_AT = "2026-11-20T17:30:00Z"
INCOME_BODY = {
    "kind": "income",
    "amount": 240_000,
    "note": "salary november",
    "happened_at": HAPPENED_AT,
    "account_id": VISA_ID,
}
MEMBER_ID = "01890a5d-ac96-774b-bcce-b302099a8059"
EXPENSE_BODY = {
    "kind": "expense",
    "amount": 3690,
    "group_id": "01890a5d-ac96-774b-bcce-b302099a8058",
    "category_id": "01890a5d-ac96-774b-bcce-b302099a805a",
    "payer_member_id": MEMBER_ID,
    "split": {"kind": "equal", "member_ids": [MEMBER_ID]},
    "happened_at": HAPPENED_AT,
    "origin_chat_id": "5550001",
}
VISA = account("Visa", 0) | {"id": VISA_ID}
CASH = account("Cash", 0)


async def record_transaction(backend: HttpBackendClient, body: dict[str, object]) -> Transaction:
    request = TransactionRequest.model_validate(body)
    return await backend.create_transaction(ANA, request, idempotency_key="tg:5550001:7")


@pytest.mark.parametrize(
    ("body", "item"),
    [
        pytest.param(
            INCOME_BODY,
            income(VISA, amount=240_000, happened_at=HAPPENED_AT, note="salary november"),
            id="income with every field",
        ),
        pytest.param(
            {"kind": "income", "amount": 5000, "happened_at": HAPPENED_AT},
            income(VISA, amount=5000, happened_at=HAPPENED_AT),
            id="income without an account and a note",
        ),
        pytest.param(
            {
                "kind": "transfer",
                "amount": 20_000,
                "note": "for the market",
                "happened_at": HAPPENED_AT,
                "from_account_id": VISA_ID,
                "to_account_id": CASH["id"],
            },
            transfer(VISA, CASH, amount=20_000, happened_at=HAPPENED_AT, note="for the market"),
            id="transfer",
        ),
        pytest.param(
            EXPENSE_BODY | {"account_id": VISA_ID, "merchant": "Lidl", "note": "milk"},
            expense(
                "Groceries",
                VISA,
                amount=3690,
                happened_at=HAPPENED_AT,
                merchant="Lidl",
                note="milk",
            ),
            id="expense with every field",
        ),
        pytest.param(
            EXPENSE_BODY,
            expense("Groceries", VISA, amount=3690, happened_at=HAPPENED_AT),
            id="expense without its optional fields",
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
    assert_sent_for_ana(request, idempotency_key="tg:5550001:7")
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


TRANSACTION_ID = "01890a5d-ac96-774b-bcce-b302099a805d"
TRANSACTION_URL = f"{BACKEND_URL}/v1/transactions/{TRANSACTION_ID}"


async def test_a_transaction_is_read_for_the_actor(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = read_transaction(expense("Groceries", VISA, amount=3690) | {"revision": 2})
    check_response("getTransaction", response)
    route = respx_mock.get(TRANSACTION_URL).mock(return_value=response)

    transaction = await http_backend.get_transaction(ANA, Id(UUID(TRANSACTION_ID)))

    request = route.calls.last.request
    check_request("getTransaction", request)
    assert_sent_for_ana(request)
    assert transaction.model_dump(mode="json") == response.json()


async def test_a_transaction_that_the_actor_cannot_see_is_not_found(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = problem(404, "not_found")
    check_response("getTransaction", response)
    respx_mock.get(TRANSACTION_URL).mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await http_backend.get_transaction(ANA, Id(UUID(TRANSACTION_ID)))

    assert refusal.value.code == "not_found"


async def replace_transaction(backend: HttpBackendClient, body: dict[str, object]) -> Transaction:
    return await backend.replace_transaction(
        ANA,
        Id(UUID(TRANSACTION_ID)),
        TransactionRequest.model_validate(body),
        revision=12,
        idempotency_key="tg:5550001:7",
    )


async def test_an_edit_sends_the_revision_and_leaves_out_the_date_and_the_account(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    body = {name: value for name, value in EXPENSE_BODY.items() if name != "happened_at"}
    assert "account_id" not in body
    response = read_transaction(expense("Groceries", VISA, amount=3690) | {"revision": 13})
    check_response("replaceTransaction", response)
    route = respx_mock.put(TRANSACTION_URL).mock(return_value=response)

    edited = await replace_transaction(http_backend, body)

    request = route.calls.last.request
    check_request("replaceTransaction", request)
    assert_sent_for_ana(request, idempotency_key="tg:5550001:7")
    assert request.headers["If-Match"] == '"12"'
    assert json.loads(request.content) == body
    assert edited.model_dump(mode="json") == response.json()


@pytest.mark.parametrize(
    ("response", "code", "field_codes"),
    [
        pytest.param(problem(403, "not_permitted"), "not_permitted", set(), id="no rights"),
        pytest.param(problem(409, "transaction_deleted"), "transaction_deleted", set(), id="gone"),
        pytest.param(
            problem(412, "revision_conflict", current_revision=13),
            "revision_conflict",
            set(),
            id="old revision",
        ),
        pytest.param(
            problem(422, "validation_failed", {"group_id": "group_changed"}),
            "validation_failed",
            {"group_changed"},
            id="another Group",
        ),
    ],
)
async def test_a_refused_edit_says_why(
    response: httpx.Response,
    code: str,
    field_codes: set[str],
    respx_mock: respx.MockRouter,
    http_backend: HttpBackendClient,
) -> None:
    check_response("replaceTransaction", response)
    respx_mock.put(TRANSACTION_URL).mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await replace_transaction(http_backend, EXPENSE_BODY)

    assert (refusal.value.code, refusal.value.field_codes) == (code, field_codes)


async def delete_transaction(backend: HttpBackendClient) -> None:
    await backend.delete_transaction(
        ANA, Id(UUID(TRANSACTION_ID)), revision=12, idempotency_key="tg:cb:99"
    )


async def test_deleting_a_transaction_sends_the_actor_the_key_and_the_revision(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    check_response("deleteTransaction", DELETED_TRANSACTION)
    route = respx_mock.delete(TRANSACTION_URL).mock(return_value=DELETED_TRANSACTION)

    await delete_transaction(http_backend)

    request = route.calls.last.request
    check_request("deleteTransaction", request)
    assert_sent_for_ana(request, idempotency_key="tg:cb:99")
    assert request.headers["If-Match"] == '"12"'
    assert request.content == b""


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (problem(403, "not_permitted"), "not_permitted"),
        (problem(404, "not_found"), "not_found"),
        (problem(409, "transaction_deleted"), "transaction_deleted"),
        (problem(409, "former_member_affected"), "former_member_affected"),
        (problem(412, "revision_conflict", current_revision=13), "revision_conflict"),
    ],
)
async def test_a_refused_delete_of_a_transaction_says_why(
    response: httpx.Response,
    code: str,
    respx_mock: respx.MockRouter,
    http_backend: HttpBackendClient,
) -> None:
    check_response("deleteTransaction", response)
    respx_mock.delete(TRANSACTION_URL).mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await delete_transaction(http_backend)

    assert refusal.value.code == code


LISBON_TRIP = CreateGroupRequest(CreateGroupByName(name="Lisbon trip"))
FLAT_ID = Id(UUID(FLAT_GROUP_ID))
FLAT_URL = f"{BACKEND_URL}/v1/groups/{FLAT_GROUP_ID}"


async def test_a_new_group_sends_the_actor_the_key_and_the_name(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = created_group(new_group("Lisbon trip"))
    check_response("createGroup", response)
    route = respx_mock.post(f"{BACKEND_URL}/v1/groups").mock(return_value=response)

    created = await http_backend.create_group(ANA, LISBON_TRIP, idempotency_key="tg:5550001:7")

    request = route.calls.last.request
    check_request("createGroup", request)
    assert_sent_for_ana(request, idempotency_key="tg:5550001:7")
    assert json.loads(request.content) == {"name": "Lisbon trip"}
    assert created.model_dump(mode="json") == response.json()


@pytest.mark.parametrize("name_from_fallback", [False, True])
async def test_a_new_group_for_a_chat_sends_the_id_and_the_title_of_the_chat(
    name_from_fallback: bool, respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    item = new_group("Flat 3B") | {"chat": {"chat_id": CHAT_ID, "title": "Flat 3B"}}
    response = created_group(item, name_from_fallback=name_from_fallback)
    check_response("createGroup", response)
    route = respx_mock.post(f"{BACKEND_URL}/v1/groups").mock(return_value=response)
    chat = Chat(chat_id=ChannelId("-1001234567890"), title="Flat 3B")
    for_chat = CreateGroupRequest(CreateGroupForChat(chat=chat))

    created = await http_backend.create_group(ANA, for_chat, idempotency_key="tg:-1001234567890:7")

    request = route.calls.last.request
    check_request("createGroup", request)
    assert_sent_for_ana(request, idempotency_key="tg:-1001234567890:7")
    assert json.loads(request.content) == {
        "chat": {"chat_id": "-1001234567890", "title": "Flat 3B"}
    }
    assert created.name_from_fallback is name_from_fallback


async def test_the_link_of_a_chat_is_read_for_the_actor(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = chat_link("Flat 3B")
    check_response("getChat", response)
    route = respx_mock.get(f"{BACKEND_URL}/v1/chats/-1001234567890").mock(return_value=response)

    link = await http_backend.get_chat(ANA, "-1001234567890")

    request = route.calls.last.request
    check_request("getChat", request)
    assert_sent_for_ana(request)
    assert link.model_dump(mode="json") == response.json()


async def test_a_chat_with_no_link_says_so(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = problem(404, "chat_not_linked")
    check_response("getChat", response)
    respx_mock.get(f"{BACKEND_URL}/v1/chats/-1001234567890").mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await http_backend.get_chat(ANA, "-1001234567890")

    assert refusal.value.code == "chat_not_linked"


@pytest.mark.parametrize(
    ("response", "code", "field_codes"),
    [
        pytest.param(
            problem(409, "chat_already_linked"), "chat_already_linked", set(), id="linked chat"
        ),
        pytest.param(
            problem(409, "limit_reached", limit="user_groups"), "limit_reached", set(), id="limit"
        ),
        pytest.param(
            problem(422, "validation_failed", {"name": "name_reserved"}),
            "validation_failed",
            {"name_reserved"},
            id="reserved",
        ),
    ],
)
async def test_a_refused_new_group_says_why(
    respx_mock: respx.MockRouter,
    http_backend: HttpBackendClient,
    response: httpx.Response,
    code: str,
    field_codes: set[str],
) -> None:
    check_response("createGroup", response)
    respx_mock.post(f"{BACKEND_URL}/v1/groups").mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await http_backend.create_group(ANA, LISBON_TRIP, idempotency_key="tg:5550001:7")

    assert refusal.value.code == code
    assert refusal.value.field_codes == field_codes


@pytest.mark.parametrize("chat_title", ["Flatmates", None])
async def test_a_group_is_read_for_the_actor(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient, chat_title: str | None
) -> None:
    response = answer(200, group("Flat 3B", placeholders=["Dad"], chat_title=chat_title))
    check_response("getGroup", response)
    route = respx_mock.get(FLAT_URL).mock(return_value=response)

    found = await http_backend.get_group(ANA, FLAT_ID)

    request = route.calls.last.request
    check_request("getGroup", request)
    assert_sent_for_ana(request)
    assert found.model_dump(mode="json") == response.json()


async def test_the_balances_of_a_group_are_read_for_the_actor(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = balances(
        balance_line("Ben", "Ana", 1230), balance_line("Ana", "Dad", 5000, kind="loan")
    )
    check_response("getGroupBalances", response)
    route = respx_mock.get(f"{FLAT_URL}/balances").mock(return_value=response)

    lines = await http_backend.get_group_balances(ANA, FLAT_ID)

    request = route.calls.last.request
    check_request("getGroupBalances", request)
    assert_sent_for_ana(request)
    assert [line.model_dump(mode="json") for line in lines] == response.json()["lines"]


async def test_the_senders_own_balances_are_read_for_the_actor(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = balances(
        balance_line("Ben", "Ana", 1230, in_group=FLAT_GROUP),
        balance_line("Ana", "Dad", 5000, kind="loan", in_group=FLAT_GROUP),
    )
    check_response("getMyBalances", response)
    route = respx_mock.get(f"{BACKEND_URL}/v1/me/balances").mock(return_value=response)

    lines = await http_backend.get_my_balances(ANA)

    request = route.calls.last.request
    check_request("getMyBalances", request)
    assert_sent_for_ana(request)
    assert [line.model_dump(mode="json") for line in lines] == response.json()["lines"]


async def test_a_renamed_group_sends_the_actor_the_key_and_the_name(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = answer(200, group("Flat 3C", chat_title="Flat 3B"))
    check_response("renameGroup", response)
    route = respx_mock.patch(FLAT_URL).mock(return_value=response)

    renamed = await http_backend.rename_group(
        ANA, FLAT_ID, name="Flat 3C", idempotency_key="tg:-1001234567890:7"
    )

    request = route.calls.last.request
    check_request("renameGroup", request)
    assert_sent_for_ana(request, idempotency_key="tg:-1001234567890:7")
    assert json.loads(request.content) == {"name": "Flat 3C"}
    assert renamed.model_dump(mode="json") == response.json()


@pytest.mark.parametrize(
    ("response", "code", "field_codes"),
    [
        pytest.param(
            problem(409, "personal_group_restricted"),
            "personal_group_restricted",
            set(),
            id="Personal Group",
        ),
        pytest.param(
            problem(422, "validation_failed", {"name": "name_invalid"}),
            "validation_failed",
            {"name_invalid"},
            id="invalid",
        ),
    ],
)
async def test_a_refused_group_rename_says_why(
    respx_mock: respx.MockRouter,
    http_backend: HttpBackendClient,
    response: httpx.Response,
    code: str,
    field_codes: set[str],
) -> None:
    check_response("renameGroup", response)
    respx_mock.patch(FLAT_URL).mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await http_backend.rename_group(
            ANA, FLAT_ID, name="Flat 3C", idempotency_key="tg:5550001:7"
        )

    assert refusal.value.code == code
    assert refusal.value.field_codes == field_codes


DAD = group_member(placeholder_id("Dad"), "Dad", is_placeholder=True)
DAD_ID = Id(UUID(placeholder_id("Dad")))
DAD_URL = f"{FLAT_URL}/members/{placeholder_id('Dad')}"


async def test_a_new_placeholder_member_sends_the_actor_the_key_and_the_name(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = answer(201, DAD)
    check_response("addPlaceholderMember", response)
    route = respx_mock.post(f"{FLAT_URL}/members").mock(return_value=response)

    added = await http_backend.add_placeholder_member(
        ANA, FLAT_ID, name="Dad", idempotency_key="tg:-1001234567890:7"
    )

    request = route.calls.last.request
    check_request("addPlaceholderMember", request)
    assert_sent_for_ana(request, idempotency_key="tg:-1001234567890:7")
    assert json.loads(request.content) == {"name": "Dad"}
    assert added.model_dump(mode="json") == response.json()


@pytest.mark.parametrize(
    ("response", "code", "field_codes"),
    [
        pytest.param(problem(409, "name_taken"), "name_taken", set(), id="taken"),
        pytest.param(
            problem(409, "personal_group_restricted"),
            "personal_group_restricted",
            set(),
            id="Personal Group",
        ),
        pytest.param(
            problem(409, "limit_reached", limit="group_members"), "limit_reached", set(), id="limit"
        ),
        pytest.param(
            problem(422, "validation_failed", {"name": "name_reserved"}),
            "validation_failed",
            {"name_reserved"},
            id="reserved",
        ),
    ],
)
async def test_a_refused_placeholder_member_says_why(
    respx_mock: respx.MockRouter,
    http_backend: HttpBackendClient,
    response: httpx.Response,
    code: str,
    field_codes: set[str],
) -> None:
    check_response("addPlaceholderMember", response)
    respx_mock.post(f"{FLAT_URL}/members").mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await http_backend.add_placeholder_member(
            ANA, FLAT_ID, name="Dad", idempotency_key="tg:5550001:7"
        )

    assert refusal.value.code == code
    assert refusal.value.field_codes == field_codes


async def test_a_renamed_member_sends_the_actor_the_key_and_the_name(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = answer(200, DAD | {"name": "Father"})
    check_response("renameMember", response)
    route = respx_mock.patch(DAD_URL).mock(return_value=response)

    renamed = await http_backend.rename_member(
        ANA, FLAT_ID, DAD_ID, name="Father", idempotency_key="tg:-1001234567890:7"
    )

    request = route.calls.last.request
    check_request("renameMember", request)
    assert_sent_for_ana(request, idempotency_key="tg:-1001234567890:7")
    assert json.loads(request.content) == {"name": "Father"}
    assert renamed.model_dump(mode="json") == response.json()


@pytest.mark.parametrize(
    ("response", "code", "field_codes"),
    [
        pytest.param(problem(403, "not_permitted"), "not_permitted", set(), id="another User"),
        pytest.param(problem(409, "name_taken"), "name_taken", set(), id="taken"),
        pytest.param(
            problem(422, "validation_failed", {"name": "name_invalid"}),
            "validation_failed",
            {"name_invalid"},
            id="invalid",
        ),
    ],
)
async def test_a_refused_member_rename_says_why(
    respx_mock: respx.MockRouter,
    http_backend: HttpBackendClient,
    response: httpx.Response,
    code: str,
    field_codes: set[str],
) -> None:
    check_response("renameMember", response)
    respx_mock.patch(DAD_URL).mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await http_backend.rename_member(
            ANA, FLAT_ID, DAD_ID, name="Father", idempotency_key="tg:5550001:7"
        )

    assert refusal.value.code == code
    assert refusal.value.field_codes == field_codes


async def test_an_invite_code_is_read_for_the_actor_and_its_repr_hides_it(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = invite_code("x7Kq_2-mPz")
    check_response("getInviteCode", response)
    route = respx_mock.get(f"{FLAT_URL}/invite-code").mock(return_value=response)

    code = await http_backend.get_invite_code(ANA, FLAT_ID)

    request = route.calls.last.request
    check_request("getInviteCode", request)
    assert_sent_for_ana(request)
    assert code.get_secret_value() == "x7Kq_2-mPz"
    assert "x7Kq" not in f"{code!r} {code}"


@pytest.mark.parametrize(
    ("operation", "path", "response"),
    [
        ("getGroup", "", problem(404, "not_found")),
        ("getGroupBalances", "/balances", problem(404, "not_found")),
        ("getInviteCode", "/invite-code", problem(404, "not_found")),
        ("getInviteCode", "/invite-code", problem(409, "personal_group_restricted")),
    ],
)
async def test_a_refused_read_of_a_group_says_why(
    operation: str,
    path: str,
    response: httpx.Response,
    respx_mock: respx.MockRouter,
    http_backend: HttpBackendClient,
) -> None:
    check_response(operation, response)
    respx_mock.get(f"{FLAT_URL}{path}").mock(return_value=response)
    reads: dict[str, Callable[[Actor, Id], Awaitable[object]]] = {
        "getGroup": http_backend.get_group,
        "getGroupBalances": http_backend.get_group_balances,
        "getInviteCode": http_backend.get_invite_code,
    }

    with pytest.raises(BackendError) as refusal:
        await reads[operation](ANA, FLAT_ID)

    assert refusal.value.code == response.json()["code"]


async def test_a_link_code_is_made_for_the_actor_and_its_repr_hides_it(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = link_code("Lk7_t-9Zp")
    check_response("createChatLinkCode", response)
    route = respx_mock.post(f"{FLAT_URL}/chat-link-codes").mock(return_value=response)

    code = await http_backend.create_chat_link_code(ANA, FLAT_ID, idempotency_key="tg:5550001:7")

    request = route.calls.last.request
    check_request("createChatLinkCode", request)
    assert_sent_for_ana(request, idempotency_key="tg:5550001:7")
    assert request.content == b""
    assert code.get_secret_value() == "Lk7_t-9Zp"
    assert "Lk7" not in f"{code!r} {code}"


@pytest.mark.parametrize("code", ["personal_group_restricted", "group_already_linked"])
async def test_a_refused_link_code_says_why(
    code: str, respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = problem(409, code)
    check_response("createChatLinkCode", response)
    respx_mock.post(f"{FLAT_URL}/chat-link-codes").mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await http_backend.create_chat_link_code(ANA, FLAT_ID, idempotency_key="tg:5550001:7")

    assert refusal.value.code == code


async def link_the_flat_chat(http_backend: HttpBackendClient) -> None:
    await http_backend.link_chat(
        ANA,
        link_code=SecretStr("Lk7_t-9Zp"),
        chat_id=CHAT_ID,
        title="Portugal 🇵🇹",
        idempotency_key="tg:-1001234567890:7",
    )


async def test_linking_a_chat_sends_the_actor_the_key_the_code_and_the_chat(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = linked_chat("Lisbon trip")
    check_response("linkChat", response)
    route = respx_mock.post(f"{BACKEND_URL}/v1/chats").mock(return_value=response)

    await link_the_flat_chat(http_backend)

    request = route.calls.last.request
    check_request("linkChat", request)
    assert_sent_for_ana(request, idempotency_key="tg:-1001234567890:7")
    assert json.loads(request.content) == {
        "link_code": "Lk7_t-9Zp",
        "chat_id": "-1001234567890",
        "title": "Portugal 🇵🇹",
    }


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (403, "not_permitted"),
        (404, "link_code_unknown"),
        (409, "link_code_used"),
        (409, "link_code_expired"),
        (409, "chat_already_linked"),
        (409, "group_already_linked"),
    ],
)
async def test_a_refused_link_says_why(
    status: int, code: str, respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = problem(status, code)
    check_response("linkChat", response)
    respx_mock.post(f"{BACKEND_URL}/v1/chats").mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await link_the_flat_chat(http_backend)

    assert refusal.value.code == code


CHAT_URL = f"{BACKEND_URL}/v1/chats/{CHAT_ID}"


async def test_unlinking_a_chat_sends_the_actor_and_the_key(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    check_response("unlinkChat", UNLINKED_CHAT)
    route = respx_mock.delete(CHAT_URL).mock(return_value=UNLINKED_CHAT)

    await http_backend.unlink_chat(ANA, CHAT_ID, idempotency_key="tg:-1001234567890:7")

    request = route.calls.last.request
    check_request("unlinkChat", request)
    assert_sent_for_ana(request, idempotency_key="tg:-1001234567890:7")
    assert request.content == b""


@pytest.mark.parametrize(("status", "code"), [(403, "not_permitted"), (404, "chat_not_linked")])
async def test_a_refused_unlink_says_why(
    status: int, code: str, respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = problem(status, code)
    check_response("unlinkChat", response)
    respx_mock.delete(CHAT_URL).mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await http_backend.unlink_chat(ANA, CHAT_ID, idempotency_key="tg:5550001:7")

    assert refusal.value.code == code


async def test_unlinking_a_chat_as_a_channel_call_names_no_actor(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    route = respx_mock.delete(CHAT_URL).mock(return_value=UNLINKED_CHAT)

    await http_backend.unlink_chat(None, CHAT_ID, idempotency_key="tg:upd:884213")

    request = route.calls.last.request
    check_request("unlinkChat", request)
    assert_channel_call(request, idempotency_key="tg:upd:884213")
    assert request.content == b""


def pull_route(respx_mock: respx.MockRouter) -> respx.Route:
    return respx_mock.get(f"{BACKEND_URL}/v1/notifications")


def assert_channel_call(request: httpx.Request, *, idempotency_key: str | None = None) -> None:
    """Check that the bot makes this request for itself, and not for a User."""
    assert request.headers["Authorization"] == "Bearer channel-key"
    for header in ("Kitty-Actor", "Kitty-Actor-Username"):
        assert header not in request.headers
    assert request.headers.get("Idempotency-Key") == idempotency_key


NEW_CHAT_ID = "-1009876501234"


async def migrate_the_flat_chat(backend: HttpBackendClient) -> None:
    await backend.migrate_chat(CHAT_ID, new_chat_id=NEW_CHAT_ID, idempotency_key="tg:upd:42")


async def test_moving_a_link_sends_the_new_chat_id_and_the_key_and_names_no_actor(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = chat_link("Flat 3B", chat_id=NEW_CHAT_ID)
    check_response("migrateChat", response)
    route = respx_mock.put(CHAT_URL).mock(return_value=response)

    await migrate_the_flat_chat(http_backend)

    request = route.calls.last.request
    check_request("migrateChat", request)
    assert_channel_call(request, idempotency_key="tg:upd:42")
    assert json.loads(request.content) == {"new_chat_id": NEW_CHAT_ID}


async def test_a_move_of_a_chat_with_no_link_says_so(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = problem(404, "chat_not_linked")
    check_response("migrateChat", response)
    respx_mock.put(CHAT_URL).mock(return_value=response)

    with pytest.raises(BackendError) as refusal:
        await migrate_the_flat_chat(http_backend)

    assert refusal.value.code == "chat_not_linked"


async def test_a_pull_leases_up_to_the_limit_and_names_no_actor(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    response = leased(member_joined(user="5550001"), member_joined(chat=CHAT_ID))
    check_response("leaseNotifications", response)
    route = pull_route(respx_mock).mock(return_value=response)

    pulled = await http_backend.lease_notifications(limit=50)

    request = route.calls.last.request
    check_request("leaseNotifications", request)
    assert_channel_call(request)
    assert dict(request.url.params) == {"limit": "50"}
    assert [str(item.id.root) for item in pulled] == [item["id"] for item in response.json()]
    assert [item.chat_id for item in pulled] == ["5550001", CHAT_ID]
    contents = [item.content and item.content.model_dump(mode="json") for item in pulled]
    assert contents == response.json()


async def test_a_pull_reads_the_others_when_it_does_not_know_one_type(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    unknown = notification("moon_landed", {"moon": "Europa"}, user="5550001")
    # A type that the bot knows, with something in `data` that a newer contract changed.
    changed = member_joined(user="5550001") | {"data": {"joined": "Ben"}}
    pull_route(respx_mock).mock(
        return_value=leased(unknown, changed, member_joined(user="5550001"))
    )

    pulled = await http_backend.lease_notifications(limit=50)

    assert [item.content is None for item in pulled] == [True, True, False]
    assert [item.type for item in pulled] == ["moon_landed", "member_joined", "member_joined"]


async def test_a_pull_leaves_out_an_item_that_goes_to_no_one_the_bot_knows(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient, logs: LogOutput
) -> None:
    to_no_one = member_joined("Zeldamina", user="7345550199") | {
        "recipient": {"kind": "pigeon", "external_id": "7345550199"}
    }
    to_ana = member_joined(user="5550001")
    pull_route(respx_mock).mock(return_value=leased(to_no_one, to_ana))

    [pulled] = await http_backend.lease_notifications(limit=50)

    assert str(pulled.id.root) == to_ana["id"]
    assert len(logs.messages("WARNING")) == 1
    assert_holds_no_private_value(logs.getvalue(), ZELDAS_VALUES)


async def test_a_refused_pull_is_a_backend_error(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    check_response("leaseNotifications", INVALID_API_KEY)
    pull_route(respx_mock).mock(return_value=INVALID_API_KEY)

    with pytest.raises(BackendError):
        await http_backend.lease_notifications(limit=50)


NOTIFICATION_IDS = [
    "01890a5d-ac96-774b-bcce-b302099a8071",
    "01890a5d-ac96-774b-bcce-b302099a8072",
]
ACKS = [
    Ack(id=Id(UUID(NOTIFICATION_IDS[0])), result=Result.delivered),
    Ack(id=Id(UUID(NOTIFICATION_IDS[1])), result=Result.unreachable),
]


async def test_acks_go_out_with_no_actor_and_no_idempotency_key(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    check_response("ackNotifications", ACKED)
    route = respx_mock.post(f"{BACKEND_URL}/v1/notifications/acks").mock(return_value=ACKED)

    await http_backend.ack_notifications(ACKS)

    request = route.calls.last.request
    check_request("ackNotifications", request)
    assert_channel_call(request)
    assert json.loads(request.content) == {
        "acks": [
            {"id": NOTIFICATION_IDS[0], "result": "delivered"},
            {"id": NOTIFICATION_IDS[1], "result": "unreachable"},
        ]
    }


async def test_refused_acks_are_a_backend_error(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    check_response("ackNotifications", INVALID_API_KEY)
    respx_mock.post(f"{BACKEND_URL}/v1/notifications/acks").mock(return_value=INVALID_API_KEY)

    with pytest.raises(BackendError):
        await http_backend.ack_notifications(ACKS)


RENEWAL_KEY = str(UUID(int=1))


async def renew_leases(backend: HttpBackendClient) -> LeaseRenewal:
    ids = [Id(UUID(id_)) for id_ in NOTIFICATION_IDS]
    return await backend.renew_leases(ids, idempotency_key=RENEWAL_KEY)


async def test_a_lease_renewal_sends_the_key_and_the_ids_and_says_which_are_lost(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    kept, lost = NOTIFICATION_IDS
    response = lease_renewal(renewed=[kept], lost=[lost])
    check_response("renewNotificationLeases", response)
    route = respx_mock.post(f"{BACKEND_URL}/v1/notifications/lease-renewals").mock(
        return_value=response
    )

    renewal = await renew_leases(http_backend)

    assert renewal == LeaseRenewal(renewed=[Id(UUID(kept))], lost=[Id(UUID(lost))])
    request = route.calls.last.request
    check_request("renewNotificationLeases", request)
    assert_channel_call(request, idempotency_key=RENEWAL_KEY)
    assert json.loads(request.content) == {"ids": NOTIFICATION_IDS}


async def test_a_refused_lease_renewal_is_a_backend_error(
    respx_mock: respx.MockRouter, http_backend: HttpBackendClient
) -> None:
    check_response("renewNotificationLeases", INVALID_API_KEY)
    respx_mock.post(f"{BACKEND_URL}/v1/notifications/lease-renewals").mock(
        return_value=INVALID_API_KEY
    )

    with pytest.raises(BackendError):
        await renew_leases(http_backend)
