"""Where the settings come from, and what `main` says when they are wrong."""

import json
from pathlib import Path

import pytest

from kitty_bot import app
from kitty_bot.config import Settings

SETTINGS = {
    "TELEGRAM_BOT_TOKEN": "4200000042:TEST",
    "CHANNEL_API_KEY": "channel-key",
    "BACKEND_URL": "http://backend:3000",
    "ALLOWED_USERS": "5550001",
}


def test_settings_come_from_secret_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in SETTINGS.items():
        monkeypatch.delenv(name, raising=False)
        (tmp_path / name.lower()).write_text(f"{value}\n")

    settings = Settings(_secrets_dir=tmp_path)

    assert settings.channel_api_key.get_secret_value() == "channel-key"
    assert settings.allowed_users == {5550001}


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("TELEGRAM_BOT_TOKEN", None),
        ("CHANNEL_API_KEY", ""),
        ("BACKEND_URL", "backend"),
        ("ALLOWED_USERS", "5550001,ana_berlin"),
    ],
)
def test_wrong_settings_stop_the_bot_and_name_the_setting_without_its_value(
    name: str,
    value: str | None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    restored_logging: None,
) -> None:
    for other, good in SETTINGS.items():
        monkeypatch.setenv(other, good)
    if value is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, value)

    assert app.main() != 0

    captured = capsys.readouterr()
    [line] = [json.loads(line) for line in captured.out.splitlines()]
    assert line["settings"] == [name]
    assert captured.err == ""
    assert "5550001" not in captured.out
    assert "ana_berlin" not in captured.out


def test_a_crash_is_one_json_line_and_a_non_zero_exit(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], restored_logging: None
) -> None:
    for name, value in SETTINGS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "not a token")

    assert app.main() != 0

    captured = capsys.readouterr()
    [line] = [json.loads(line) for line in captured.out.splitlines()]
    assert line["exception"][0]["type"] == "TokenValidationError"
    assert captured.err == ""
