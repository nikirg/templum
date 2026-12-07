import asyncio
from datetime import timedelta

from templum.runtime.entities.entity import Entity
from templum.runtime.runs.processing import EntityProcessing
from templum.runtime.runs.run import FINISHED_RUN_STATUSES, Run
from templum.runtime.runs.service import RunService


class RunTracker:
    """What a router tells a client about runs: it waits for the runs a write
    started and shows what the handlers are doing with an entity.

    Only routers get it; code inside a run never waits for other runs.
    """

    def __init__(
        self, run_service: RunService, max_wait: timedelta = timedelta(minutes=1)
    ) -> None:
        self._run_service = run_service
        self._max_wait = max_wait

    async def wait(self, runs: list[Run], wait: timedelta | None) -> list[Run]:
        """The runs once all of them finished, or as they are when the wait
        (at most ``max_wait``) runs out."""
        if not runs or not wait:
            return runs
        loop = asyncio.get_running_loop()
        deadline = loop.time() + min(wait, self._max_wait).total_seconds()
        pause = 0.02
        while True:
            runs = [await self._run_service.get(run.id) for run in runs]
            remaining = deadline - loop.time()
            if remaining <= 0 or all(
                run.status in FINISHED_RUN_STATUSES for run in runs
            ):
                return runs
            await asyncio.sleep(min(pause, remaining))
            pause = min(pause * 2, 0.5)

    async def processing(self, entity: Entity) -> EntityProcessing:
        return await self._run_service.get_processing(entity.entity_name, entity.id)
