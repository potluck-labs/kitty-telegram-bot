"""The client adapter, with each operation's request and response checked against the YAML."""

import httpx
import pytest
import respx

from kitty_bot.backend import ApiVersion, BackendError, Health, HttpBackendClient, open_http
from tests.harness.contract import check_request, check_response

BACKEND_URL = "http://backend:3000"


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


async def test_requests_carry_the_channel_api_key_by_default(respx_mock: respx.MockRouter) -> None:
    response = httpx.Response(
        200,
        headers={"Kitty-API-Version": "1.0.0"},
        json={"version": 1, "markdown": "# Privacy"},
    )
    check_response("getPrivacyNotice", response)
    route = respx_mock.get(f"{BACKEND_URL}/v1/privacy-notice").mock(return_value=response)

    async with open_http(BACKEND_URL, "channel-key") as http:
        await http.get("/v1/privacy-notice")

    assert route.calls.last.request.headers["Authorization"] == "Bearer channel-key"
    check_request("getPrivacyNotice", route.calls.last.request)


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
