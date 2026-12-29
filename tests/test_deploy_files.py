"""The rules for the Compose stack on the server (ADRs 0006 and 0010)."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from kitty_bot.backend import RETRY_SECONDS
from kitty_bot.notification_loop import SEND_SECONDS

STACK: dict[str, Any] = yaml.safe_load(
    (Path(__file__).parents[1] / "deploy" / "compose.yaml").read_text()
)
SERVICES: dict[str, dict[str, Any]] = STACK["services"]


def test_the_stack_is_the_bot_and_redis() -> None:
    assert set(SERVICES) == {"bot", "redis"}


@pytest.mark.parametrize("name", ["bot", "redis"])
def test_a_service_publishes_no_port_and_keeps_the_servers_logging(name: str) -> None:
    # Docker-published ports bypass ufw. A logging driver would skip the 30-day log retention.
    assert SERVICES[name].keys().isdisjoint({"ports", "network_mode", "logging"})


@pytest.mark.parametrize("name", ["bot", "redis"])
def test_a_service_joins_the_network_that_kitty_ops_makes(name: str) -> None:
    assert SERVICES[name]["networks"] == ["kitty"]
    assert STACK["networks"] == {"kitty": {"external": True}}


def test_redis_writes_nothing_to_disk() -> None:
    redis = SERVICES["redis"]

    assert redis["command"] == ["redis-server", "--save", "", "--appendonly", "no"]
    assert "volumes" not in redis
    assert "volumes" not in STACK
    # The image declares a volume at /data. Without this, Docker makes one on the root disk.
    assert redis["tmpfs"] == ["/data"]


def test_the_bot_gets_each_secret_as_a_file_and_reaches_the_backend_by_name() -> None:
    names = {"telegram_bot_token", "channel_api_key", "allowed_users", "sentry_dsn"}

    assert set(SERVICES["bot"]["secrets"]) == names
    assert STACK["secrets"] == {name: {"file": f"./secrets/{name}"} for name in names}
    environment = SERVICES["bot"]["environment"]
    assert names.isdisjoint(name.lower() for name in environment)
    assert environment["BACKEND_URL"] == "http://backend:3000"


def test_the_bot_gets_time_to_finish_its_messages_and_ack_them() -> None:
    # Without this, Docker kills the bot 10 seconds after it asks it to stop.
    seconds = int(SERVICES["bot"]["stop_grace_period"].removesuffix("s"))

    # Python and polling need a few seconds to stop too.
    assert seconds >= SEND_SECONDS + RETRY_SECONDS + 10
