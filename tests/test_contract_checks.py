"""The contract checks must refuse what the YAML refuses, or the other tests prove nothing."""

import httpx
import pytest

from kitty_bot.channel_api.models import NoticeVersion, PrivacyNotice
from tests.harness.contract import ContractViolation, check_request, check_response

VERSION = {"Kitty-API-Version": "1.3.0"}
NOTICE = PrivacyNotice(version=NoticeVersion(1), markdown="# Privacy").model_dump(mode="json")


def test_a_response_built_from_a_generated_model_passes() -> None:
    check_response("getPrivacyNotice", httpx.Response(200, headers=VERSION, json=NOTICE))


@pytest.mark.parametrize(
    "response",
    [
        pytest.param(httpx.Response(200, json=NOTICE), id="no version header"),
        pytest.param(
            httpx.Response(200, headers={"Kitty-API-Version": "one"}, json=NOTICE),
            id="malformed version header",
        ),
        pytest.param(httpx.Response(418, headers=VERSION, json=NOTICE), id="undeclared status"),
        pytest.param(
            httpx.Response(200, headers=VERSION, json={"version": 1}), id="missing body field"
        ),
        pytest.param(httpx.Response(200, headers=VERSION), id="no body"),
    ],
)
def test_a_response_the_yaml_does_not_allow_fails(response: httpx.Response) -> None:
    with pytest.raises(ContractViolation):
        check_response("getPrivacyNotice", response)


SIGN_UP = {"notice_version": 1, "first_name": "Ana"}
SIGN_UP_HEADERS = {
    "Authorization": "Bearer key",
    "Kitty-Actor": "42",
    "Idempotency-Key": "tg:cb:1",
}


def sign_up_request(headers: dict[str, str], body: object) -> httpx.Request:
    return httpx.Request("POST", "http://backend/v1/users", headers=headers, json=body)


def test_a_request_the_yaml_allows_passes() -> None:
    check_request("createUser", sign_up_request(SIGN_UP_HEADERS, SIGN_UP))


@pytest.mark.parametrize("missing", SIGN_UP_HEADERS)
def test_a_request_without_a_required_header_fails(missing: str) -> None:
    headers = {name: value for name, value in SIGN_UP_HEADERS.items() if name != missing}

    with pytest.raises(ContractViolation):
        check_request("createUser", sign_up_request(headers, SIGN_UP))


def test_a_request_with_a_wrong_body_fails() -> None:
    with pytest.raises(ContractViolation):
        check_request("createUser", sign_up_request(SIGN_UP_HEADERS, {"notice_version": 1}))


def test_a_request_with_an_api_key_on_health_fails() -> None:
    request = httpx.Request("GET", "http://backend/health", headers={"Authorization": "Bearer key"})

    with pytest.raises(ContractViolation):
        check_request("getHealth", request)


def accounts_request(query: str) -> httpx.Request:
    headers = {"Authorization": "Bearer key", "Kitty-Actor": "42"}
    return httpx.Request("GET", f"http://backend/v1/me/accounts{query}", headers=headers)


@pytest.mark.parametrize("query", ["", "?include_closed=true", "?include_closed=false"])
def test_a_query_the_yaml_allows_passes(query: str) -> None:
    check_request("listAccounts", accounts_request(query))


@pytest.mark.parametrize(
    "query",
    [
        pytest.param("?include_closed=1", id="wrong type"),
        pytest.param("?include_closed=true&include_closed=false", id="twice"),
        pytest.param("?closed=true", id="undeclared"),
    ],
)
def test_a_query_the_yaml_does_not_allow_fails(query: str) -> None:
    with pytest.raises(ContractViolation):
        check_request("listAccounts", accounts_request(query))


def pull_request(limit: str) -> httpx.Request:
    url = f"http://backend/v1/notifications?limit={limit}"
    return httpx.Request("GET", url, headers={"Authorization": "Bearer channel-key"})


def test_a_whole_number_in_a_query_passes_within_its_limits() -> None:
    check_request("leaseNotifications", pull_request("50"))


@pytest.mark.parametrize("limit", ["0", "51", "ten", "1.5"])
def test_a_whole_number_in_a_query_fails_outside_its_limits(limit: str) -> None:
    with pytest.raises(ContractViolation):
        check_request("leaseNotifications", pull_request(limit))


ACCOUNT_ID = "01890a5d-ac96-774b-bcce-b302099a805b"


def account_request(path: str) -> httpx.Request:
    return httpx.Request(
        "PATCH", f"http://backend{path}", headers=SIGN_UP_HEADERS, json={"name": "Credit card"}
    )


def test_a_path_with_an_id_in_the_place_of_its_parameter_passes() -> None:
    check_request("updateAccount", account_request(f"/v1/me/accounts/{ACCOUNT_ID}"))


@pytest.mark.parametrize(
    "path",
    [
        pytest.param("/v1/me/accounts/visa", id="no id"),
        pytest.param("/v1/me/accounts/{account_id}", id="not filled in"),
        pytest.param("/v1/me/accounts/", id="empty"),
        pytest.param(f"/v1/me/accounts/{ACCOUNT_ID}/close", id="longer path"),
        pytest.param(f"/v1/me/accountsX{ACCOUNT_ID}", id="other path"),
    ],
)
def test_a_path_the_yaml_does_not_allow_fails(path: str) -> None:
    with pytest.raises(ContractViolation):
        check_request("updateAccount", account_request(path))
