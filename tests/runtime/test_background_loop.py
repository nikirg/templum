import asyncio
from datetime import timedelta

import pytest

from templum import BackgroundLoop


@pytest.mark.asyncio
async def test_loop_goes_on_after_an_error() -> None:
    calls = 0
    third_call = asyncio.Event()

    async def work() -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError("no network")
        if calls == 3:
            third_call.set()

    loop = BackgroundLoop(work, pause_after_error=timedelta(0))
    await loop.init()
    await asyncio.wait_for(third_call.wait(), timeout=2)
    await loop.dispose()

    stopped_at = calls
    await asyncio.sleep(0.01)
    assert calls == stopped_at


@pytest.mark.asyncio
async def test_loop_runs_calls_side_by_side_and_cancels_them_on_dispose() -> None:
    running = 0
    both_running = asyncio.Event()

    async def work() -> None:
        nonlocal running
        running += 1
        if running == 2:
            both_running.set()
        try:
            await asyncio.Event().wait()
        finally:
            running -= 1

    loop = BackgroundLoop(work, concurrency=2)
    await loop.init()
    await asyncio.wait_for(both_running.wait(), timeout=2)
    await loop.dispose()

    assert running == 0


@pytest.mark.asyncio
async def test_running_loop_refuses_a_second_init() -> None:
    async def work() -> None:
        await asyncio.sleep(1)

    loop = BackgroundLoop(work)
    await loop.init()
    with pytest.raises(RuntimeError, match="already running"):
        await loop.init()
    await loop.dispose()
