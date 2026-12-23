"""People, chats, and messages to build updates from, and the check for a dropped update."""

from typing import Any

from aiogram.types import Update

from tests.harness.backend import FakeBackend
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram

ANA = {"id": 5550001, "is_bot": False, "first_name": "Ana", "username": "ana_berlin"}
BEN = {"id": 5550002, "is_bot": False, "first_name": "Ben", "username": "ben_lisbon"}
PRIVATE = {"id": 5550001, "type": "private", "first_name": "Ana"}
TELEGRAM_GROUP = {"id": -1001234567890, "type": "supergroup", "title": "Flat 3B"}


def message(
    sender: dict[str, Any] | None, chat: dict[str, Any] = PRIVATE, text: str = "37 lidl"
) -> dict[str, Any]:
    raw = {"message_id": 7, "date": 1764000000, "chat": chat, "text": text}
    return raw if sender is None else raw | {"from": sender}


def tap(data: str | None, sender: dict[str, Any] = ANA) -> Update:
    """Build the update of a tap on a button in the sender's private chat."""
    query = {
        "id": "4382bfdwdsb323b2d9",
        "from": sender,
        "chat_instance": "1",
        "data": data,
        "message": message(None, {"id": sender["id"], "type": "private"}),
    }
    return Update.model_validate({"update_id": 1, "callback_query": query})


def assert_no_trace(telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput) -> None:
    assert telegram.calls == []
    assert backend.calls == []
    assert logs.getvalue() == ""
