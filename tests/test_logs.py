"""Every log line is JSON and can't carry a Telegram id, a username, or a first name."""

import logging
import warnings

from tests.harness.logs import LogOutput


def test_a_line_from_the_bot_is_json_with_its_fields(logs: LogOutput) -> None:
    logging.getLogger("kitty_bot.x").info("checked %d", 3, extra={"backend_version": "1.0.0"})

    [line] = logs.lines()
    assert line["level"] == "INFO"
    assert line["logger"] == "kitty_bot.x"
    assert line["message"] == "checked 3"
    assert line["backend_version"] == "1.0.0"
    assert line["time"].endswith("+00:00")


def test_an_exception_is_logged_without_its_message(logs: LogOutput) -> None:
    try:
        try:
            raise KeyError("ana_berlin")
        except KeyError as cause:
            raise RuntimeError("flood control in chat 5550001") from cause
    except RuntimeError:
        logging.getLogger("kitty_bot.x").exception("the send failed")

    [line] = logs.lines()
    assert [error["type"] for error in line["exception"]] == ["RuntimeError", "KeyError"]
    assert "test_logs.py" in line["exception"][0]["frames"][-1]
    assert "5550001" not in logs.getvalue()
    assert "ana_berlin" not in logs.getvalue()


def test_a_library_line_keeps_its_template_and_loses_its_values(logs: LogOutput) -> None:
    logging.getLogger("aiogram.dispatcher").error("Failed to fetch updates - %s", "chat 5550001")

    [line] = logs.lines()
    assert line["message"] == "Failed to fetch updates - %s"


def test_a_library_line_with_no_template_is_withheld(logs: LogOutput) -> None:
    logging.getLogger("asyncio").error("Task failed: chat 5550001")

    [line] = logs.lines()
    assert line["logger"] == "asyncio"
    assert "5550001" not in logs.getvalue()


def test_library_info_lines_are_off(logs: LogOutput) -> None:
    logging.getLogger("aiogram.event").info("Update id=%s is handled", 1)

    assert logs.getvalue() == ""


def test_a_python_warning_is_one_json_line(logs: LogOutput) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("always")
        logging.captureWarnings(True)
        warnings.warn("about chat 5550001", stacklevel=1)

    [line] = logs.lines()
    assert line["level"] == "WARNING"
    assert "5550001" not in logs.getvalue()
