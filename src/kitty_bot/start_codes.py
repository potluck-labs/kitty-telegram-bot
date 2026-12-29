"""The code that a person's tap sends as `/start <code>`.

A Join link sends an Invite code to the private chat, and the button of `/group link` sends a Link
code to a group chat. Both are secrets, so this module keeps them out of every log line.
"""

from aiogram.types import Message
from pydantic import SecretStr, ValidationError

from kitty_bot.channel_api.models import Code
from kitty_bot.commands import text_after_command


def read_start_code(message: Message) -> dict[str, SecretStr]:
    """Read the text after `/start` into the argument `start_code`.

    No text there gives an empty dict, which aiogram takes as "not for this handler".
    """
    start_code = text_after_command(message).typed.strip()
    return {"start_code": SecretStr(start_code)} if start_code else {}


def is_well_formed(code: SecretStr) -> bool:
    """Say if Kitty could have issued this code. People can type any text after `/start`."""
    try:
        Code(code.get_secret_value())
    except ValidationError:
        return False
    return True
