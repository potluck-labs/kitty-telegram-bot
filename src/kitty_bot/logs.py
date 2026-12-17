"""Structured JSON logs that never hold a Telegram id, a username, or a first name.

The bot's own lines say what its code passes to the logger. Values from anywhere else can hold
personal data, so they stay out: exception messages, and the arguments of library log lines.
"""

import json
import logging
import traceback
from datetime import UTC, datetime
from typing import Any, TextIO

OWN_LOGGER = "kitty_bot"

_STANDARD_FIELDS = frozenset(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}


def configure_logging(stream: TextIO) -> None:
    """Write every log line to `stream` as JSON, and turn off the INFO lines of libraries.

    aiogram logs an INFO line for every update, dropped ones too, and httpx for every request.
    """
    handler = logging.StreamHandler(stream)
    handler.setFormatter(_JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.WARNING)
    logging.getLogger(OWN_LOGGER).setLevel(logging.INFO)
    logging.captureWarnings(True)


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
        }
        if record.name.partition(".")[0] == OWN_LOGGER:
            line["message"] = record.getMessage()
            line |= {k: v for k, v in vars(record).items() if k not in _STANDARD_FIELDS}
        else:
            # With arguments, `msg` is a fixed template. Without them, it can hold anything.
            line["message"] = str(record.msg) if record.args else "message withheld"
            line["source"] = f"{record.module}:{record.lineno}"
        if record.exc_info and record.exc_info[1]:
            line["exception"] = _describe(record.exc_info[1])
        return json.dumps(line, ensure_ascii=False)


def _describe(error: BaseException) -> list[dict[str, Any]]:
    """Describe an exception and its causes by type and place. Their messages can hold ids."""
    chain: list[dict[str, Any]] = []
    described: traceback.TracebackException | None = traceback.TracebackException.from_exception(
        error
    )
    while described is not None:
        frames = [f"{frame.filename}:{frame.lineno} {frame.name}" for frame in described.stack]
        chain.append({"type": described.exc_type_str.rpartition(".")[2], "frames": frames})
        described = described.__cause__ or (
            None if described.__suppress_context__ else described.__context__
        )
    return chain
