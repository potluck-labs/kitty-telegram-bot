"""What the tests of `/loan` and `/settle` share. Ana or Ben sends each command."""

from tests.harness.backend import untracked_money
from tests.harness.updates import ANA, BEN

UNTRACKED = untracked_money(0)
PEOPLE = {"Ana": ANA, "Ben": BEN}
EVERYONE = frozenset({5550001, 5550002})
# The key of a command in the group chat, from `message()`.
GROUP_KEY = "tg:-1001234567890:7"
