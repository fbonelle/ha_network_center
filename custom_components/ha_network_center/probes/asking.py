"""How many questions are asked at once, and how long an answer is waited for."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence

# How long an answer is waited for, in seconds.
TIMEOUT_SECONDS = 2.0
# Devices one probe asks in one reading at most; the others wait for the next reading.
MAX_PER_READING = 50
# Questions of one probe waiting for their answer at the same time.
CONCURRENCY = 4


async def ask_all[Answer](targets: Sequence[tuple[str, str]], ask: Callable[[str], Awaitable[tuple[Answer, bool]]]) -> tuple[dict[str, Answer], int]:
    """Ask each (key, address), four at a time and 50 at most. Returns what each asked key obtained and how many answered."""
    limit = asyncio.Semaphore(CONCURRENCY)
    found: dict[str, Answer] = {}
    answered = 0

    async def one(key: str, address: str) -> None:
        nonlocal answered
        async with limit:
            value, replied = await ask(address)
        found[key] = value
        answered += replied

    await asyncio.gather(*(one(key, address) for key, address in targets[:MAX_PER_READING]))
    return found, answered
