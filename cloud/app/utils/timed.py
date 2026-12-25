"""`asyncio.wait_for` as Python 3.12 has it. On 3.11 a stop (`task.cancel()`) that came in the same
moment the awaited work finished was swallowed: the task went on as if never stopped, and whoever
waited for it to end waited for good (a call whose thread was never given back)."""

import asyncio
from typing import Any, Awaitable


async def wait_for(work: Awaitable[Any], seconds: float) -> Any:
    """``work``'s result; asyncio.TimeoutError past ``seconds``, ``work`` cancelled then."""
    async with asyncio.timeout(seconds):
        return await work
