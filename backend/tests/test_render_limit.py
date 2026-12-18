import asyncio
import threading

import pytest
from fastapi import HTTPException

from app.routers import projects


@pytest.mark.asyncio
async def test_shared_render_slot_is_held_until_worker_finishes(monkeypatch):
    monkeypatch.setattr(projects, "_render_lock", asyncio.Lock())
    finished = threading.Event()
    started = asyncio.Event()
    loop = asyncio.get_running_loop()

    def render():
        loop.call_soon_threadsafe(started.set)
        assert finished.wait(3)

    await projects._acquire_render_slot()
    waiter = asyncio.create_task(projects._run_render(render))
    try:
        await asyncio.wait_for(started.wait(), 2)
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        with pytest.raises(HTTPException) as busy:
            await projects._acquire_render_slot()
        assert busy.value.status_code == 429
    finally:
        finished.set()
    for _ in range(40):
        if not projects._render_lock.locked():
            break
        await asyncio.sleep(0.02)
    await projects._acquire_render_slot()
    projects._render_lock.release()
