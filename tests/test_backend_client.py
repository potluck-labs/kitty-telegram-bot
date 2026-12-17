"""The client adapter, with each operation's request and response checked against the YAML."""

from typing import Any

import httpx
import pytest
import respx

from kitty_bot.backend import ApiVersion, BackendError, Health, HttpBackendClient, open_http
from kitty_bot.channel_api.models import NoticeVersion, PrivacyNotice
from tests.harness.contract import check_request, check_response

BACKEND_URL = "http://backend:3000"
VERSION = {"Kitty-API-Version": "1.0.0"}
INVALID_API_KEY = httpx.Response(
    401,
    headers=VERSION | {"Content-Type": "application/problem+json"},
    json={"status": 401, "code": "invalid_api_key"},
)


@pytest.mark.parametrize(("status", "ok"), [(200, True), (503, False)])
async def test_health_says_if_the_backend_is_ok_and_its_contract_version(
    respx_mock: respx.MockRouter, status: int, ok: bool
) -> None:
    response = httpx.Response(status, headers={"Kitty-API-Version": "1.2.3"})
    check_response("getHealth", response)
    route = respx_mock.get(f"{BACKEND_URL}/health").mock(return_value=response)

    async with open_http(BACKEND_URL, "channel-key") as http:
        health = await HttpBackendClient(http).get_health()

    assert health == Health(ok=ok, api_version=ApiVersion(1, 2, 3))
    check_request("getHealth", route.calls.last.request)


async def test_the_privacy_notice_is_read_with_the_api_key_and_no_actor(
    respx_mock: respx.MockRouter,
) -> None:
    response = httpx.Response(200, headers=VERSION, json={"version": 3, "markdown": "# Privacy"})
    check_response("getPrivacyNotice", response)
    route = respx_mock.get(f"{BACKEND_URL}/v1/privacy-notice").mock(return_value=response)

    async with open_http(BACKEND_URL, "channel-key") as http:
        notice = await HttpBackendClient(http).get_privacy_notice()

    assert notice == PrivacyNotice(version=NoticeVersion(3), markdown="# Privacy")
    request = route.calls.last.request
    check_request("getPrivacyNotice", request)
    assert request.headers["Authorization"] == "Bearer channel-key"
    assert "Kitty-Actor" not in request.headers


@pytest.mark.parametrize("failure", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow")])
async def test_a_backend_that_does_not_answer_is_a_backend_error(
    respx_mock: respx.MockRouter, failure: httpx.TransportError
) -> None:
    respx_mock.get(f"{BACKEND_URL}/health").mock(side_effect=failure)

    async with open_http(BACKEND_URL, "channel-key") as http:
        with pytest.raises(BackendError):
            await HttpBackendClient(http).get_health()


@pytest.mark.parametrize(
    "response",
    [
        pytest.param(httpx.Response(200), id="no version"),
        pytest.param(httpx.Response(200, headers={"Kitty-API-Version": "v1"}), id="bad version"),
        pytest.param(
            httpx.Response(404, headers={"Kitty-API-Version": "1.0.0"}), id="undeclared status"
        ),
    ],
)
async def test_an_answer_outside_the_contract_is_a_backend_error(
    respx_mock: respx.MockRouter, response: httpx.Response
) -> None:
    respx_mock.get(f"{BACKEND_URL}/health").mock(return_value=response)

    async with open_http(BACKEND_URL, "channel-key") as http:
        with pytest.raises(BackendError):
            await HttpBackendClient(http).get_health()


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
    respx_mock: respx.MockRouter, answer: dict[str, Any]
) -> None:
    respx_mock.get(f"{BACKEND_URL}/v1/privacy-notice").mock(**answer)

    async with open_http(BACKEND_URL, "channel-key") as http:
        with pytest.raises(BackendError):
            await HttpBackendClient(http).get_privacy_notice()
