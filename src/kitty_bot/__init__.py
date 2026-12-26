"""The Telegram Channel for Kitty."""

import zoneinfo

# With no path to search, `zoneinfo` reads zones only from the pinned `tzdata` package, never from
# the system. This does what an empty PYTHONTZPATH does, in every process that imports the bot.
zoneinfo.reset_tzpath(to=())
