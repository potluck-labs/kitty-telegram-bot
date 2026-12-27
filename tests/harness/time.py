"""Time that moves only when a test or the bot's own wait moves it."""

import asyncio


class FakeTime:
    """Time that each wait of the bot moves on at once."""

    def __init__(self) -> None:
        self.now = 0.0

    def clock(self) -> float:
        return self.now

    async def wait(self, seconds: float) -> None:
        self.now += seconds


class TimeByHand:
    """Time that only the test moves, for a bot that does something else while it waits."""

    def __init__(self) -> None:
        self.now = 0.0
        self._ends: dict[asyncio.Future[None], float] = {}

    def clock(self) -> float:
        return self.now

    async def wait(self, seconds: float) -> None:
        over = asyncio.get_running_loop().create_future()
        self._ends[over] = self.now + seconds
        try:
            await over
        finally:
            self._ends.pop(over, None)

    @property
    def waits(self) -> list[float]:
        """How long each wait of the bot still takes."""
        return [end - self.now for end in self._ends.values()]

    async def move(self, seconds: float) -> None:
        """Move the clock, and let the bot do everything that it can do by then."""
        self.now += seconds
        for over, end in list(self._ends.items()):
            if end <= self.now and not over.done():
                over.set_result(None)
        await let_the_bot_act()


async def let_the_bot_act() -> None:
    """Give the bot its turns until it only waits. No fake needs more turns than this."""
    for _ in range(200):
        await asyncio.sleep(0)
