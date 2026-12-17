"""Reads back what the bot's own logging setup wrote."""

import io
import json
from typing import Any


class LogOutput(io.StringIO):
    def lines(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.getvalue().splitlines()]

    def messages(self, level: str) -> list[str]:
        return [line["message"] for line in self.lines() if line["level"] == level]
