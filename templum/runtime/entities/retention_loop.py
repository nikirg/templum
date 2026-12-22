import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import timedelta
from typing import Any

from templum.runtime.clock import utc_now
from templum.runtime.entities.author import Author
from templum.runtime.entities.errors import EntityBusy, EntityNotFound
from templum.runtime.entities.repository import Repository
from templum.runtime.runs.service import RunService
from templum.runtime.storage.base import Before
from templum.runtime.storage.errors import TransactionConflict

logger = logging.getLogger("templum.retention")

RETENTION_AUTHOR = Author(trigger="retention")


class RetentionLoop:
    """Deletes what has expired, every ``interval``: the entities past the
    ``Retention`` of their class (of every repository made with
    ``run_service``) and, with ``keep_finished_runs``, runs finished longer
    ago than that, with their outputs.

    Expired entities go quietly, with what they own — without runs of
    ``on_deleted`` handlers and write hooks, unless the retention says
    ``run_handlers``; those a handler is running on wait for the next pass.
    Entities in a database that expires rows itself (Redis) are left to it.
    Each pass deletes in batches of ``batch_size`` until a batch is not
    full. Replicas that clean at once conflict harmlessly: the loser cleans
    on its next pass.

    ``TemplumAPI`` runs the setup's ``retention_loop``, or one with the
    defaults; ``delete_expired()`` does one pass by hand (tests, scripts).
    """

    def __init__(
        self,
        run_service: RunService,
        *,
        keep_finished_runs: timedelta | None = None,
        interval: timedelta = timedelta(minutes=1),
        batch_size: int = 1000,
    ) -> None:
        self._run_service = run_service
        self._keep_finished_runs: timedelta | None = keep_finished_runs
        self._interval = interval
        self._batch_size = batch_size
        self._task: asyncio.Task[None] | None = None

    async def delete_expired(self) -> int:
        """One pass; how many entities and runs were deleted in all."""
        deleted = 0
        for repository in self._run_service.repositories:
            deleted += await self._in_batches(
                lambda repository=repository: self._delete_expired_entities(repository)
            )
        if self._keep_finished_runs is not None:
            finished_before = utc_now() - self._keep_finished_runs
            deleted += await self._in_batches(
                lambda: self._run_service.delete_finished_runs(
                    finished_before, self._batch_size
                )
            )
        return deleted

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        with suppress(asyncio.CancelledError):
            await self._task
        self._task = None

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self._interval.total_seconds())
            try:
                await self.delete_expired()
            except TransactionConflict:
                pass  # another replica cleans the same rows: the next pass
            except Exception:
                logger.exception("deleting expired entities and runs failed")

    async def _in_batches(self, delete_batch: Callable[[], Awaitable[int]]) -> int:
        deleted = 0
        while True:
            batch = await delete_batch()
            deleted += batch
            if batch < self._batch_size:
                return deleted

    async def _delete_expired_entities(self, repository: Repository[Any]) -> int:
        retention = repository.entity_type.retention
        if retention is None or repository.database.expires_rows:
            return 0
        where = {
            **retention.where,
            retention.by: Before(utc_now() - retention.keep),
        }
        if not retention.run_handlers:
            return await repository.delete_quietly(
                where, order_by=retention.by, limit=self._batch_size, skip_busy=True
            )
        deleted = 0
        for entity in await repository.find(where, limit=self._batch_size):
            with suppress(EntityBusy, EntityNotFound):
                await repository.delete(entity.id, RETENTION_AUTHOR)
                deleted += 1
        return deleted
