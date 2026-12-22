import asyncio
import logging
import random
from collections import Counter
from collections.abc import Awaitable, Callable, Iterator, Sequence
from contextlib import (
    AbstractAsyncContextManager,
    ExitStack,
    contextmanager,
    suppress,
)
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

from pydantic import BaseModel, ValidationError

from templum.runtime.clock import utc_now
from templum.runtime.entities.author import Author
from templum.runtime.entities.entity import Entity
from templum.runtime.entities.write_hooks.base import BaseWriteHook, EntityWrite
from templum.runtime.entities.writes import WriteOptions
from templum.runtime.handlers.handler import (
    BaseEntityHandler,
    EntityHandler,
    StreamingEntityHandler,
    TransactionalEntityHandler,
)
from templum.runtime.runs.errors import (
    RunCancelled,
    RunNotFound,
    RunNotRetryable,
    RunSkipped,
)
from templum.runtime.runs.execution import (
    BufferedProgress,
    ExecutionRunContext,
    RunOutputBuffer,
)
from templum.runtime.runs.metrics import QueueMetrics, run_labels
from templum.runtime.runs.observers.base import BaseRunObserver
from templum.runtime.runs.output.base import (
    BaseRunOutputStore,
    ProgressStep,
    RunOutputPage,
)
from templum.runtime.runs.processing import EntityHandlerState, EntityProcessing
from templum.runtime.runs.run import (
    FINISHED_RUN_STATUSES,
    Run,
    RunStatus,
    WriteOperation,
)
from templum.runtime.runs.tables import HANDLER_STATES, RUN_TABLE_SCHEMAS, RUNS
from templum.runtime.storage.base import AnyOf, BaseDatabase, BaseTransaction, Before
from templum.runtime.storage.errors import TransactionConflict

if TYPE_CHECKING:
    from templum.runtime.entities.repository import Repository

logger = logging.getLogger("templum.runs")

_CONFLICT_ATTEMPTS = 5
_RETRYABLE_STATUSES = frozenset(
    {RunStatus.FAILED, RunStatus.CANCELLED, RunStatus.EXPIRED}
)


@dataclass
class _Execution:
    """A run this replica is executing."""

    run: Run
    handler: BaseEntityHandler[Any]
    cancel_requested: asyncio.Event = field(default_factory=asyncio.Event)
    holds_slot: bool = True
    # How long the current `sleep_until` lasts; None while not sleeping.
    sleep_duration: timedelta | None = None
    task: asyncio.Task[None] | None = None


@dataclass(frozen=True)
class _Outcome:
    status: RunStatus
    result: dict[str, Any] | None = None
    error: str | None = None


class RunService:
    """Everything about runs: which handlers react to a write, creating runs in
    the write's transaction, executing them, and reading them for clients.

    Each replica executes at most ``concurrency`` runs at once (``start``);
    sleeping runs do not count. ``lease_duration`` is how long a run stays
    taken by a replica that stopped extending its lease; ``poll_interval`` is
    how often the replica looks for runs written by other replicas or come
    due, and for cancels requested elsewhere. ``observers`` see every run the
    replica executes (traces, metrics).
    """

    def __init__(
        self,
        database: BaseDatabase,
        output_store: BaseRunOutputStore,
        *,
        lease_duration: timedelta = timedelta(seconds=30),
        poll_interval: timedelta = timedelta(seconds=1),
        output_flush_interval: timedelta = timedelta(milliseconds=200),
        observers: Sequence[BaseRunObserver] = (),
    ) -> None:
        if not database.serializable:
            raise TypeError(
                f"runs need a serializable database; {type(database).__name__} "
                "is not: keep runs with the entities in Postgres"
            )
        self._database = database
        for table, schema in RUN_TABLE_SCHEMAS.items():
            database.declare(table, schema)
        self._observers = tuple(observers)
        self._output_store = output_store
        self._lease_duration = lease_duration
        self._poll_interval = poll_interval
        self._output_flush_interval = output_flush_interval
        self._repositories: dict[str, Repository[Any]] = {}
        self._handlers: dict[str, BaseEntityHandler[Any]] = {}
        self._write_hooks: list[BaseWriteHook] = []
        self._executions: dict[UUID, _Execution] = {}
        self._slots: asyncio.Semaphore | None = None
        self._dispatcher: asyncio.Task[None] | None = None
        self._work_available = asyncio.Event()
        self._idle = False
        self._stopping = False

    # Handlers

    def register_handlers(self, handlers: list[BaseEntityHandler[Any]]) -> None:
        """Remember the handlers and the writes each of them is subscribed to."""
        for handler in handlers:
            handler_class = type(handler).__name__
            entity_type = type(handler).entity_type
            if handler_class in self._handlers:
                raise ValueError(f"two handlers are named {handler_class}")
            if not entity_type.handlers_allowed:
                raise TypeError(
                    f"{entity_type.__name__} is a system entity that does not "
                    f"allow handlers, so {handler_class} cannot react to it"
                )
            self._handlers[handler_class] = handler

    def transaction(self) -> AbstractAsyncContextManager[BaseTransaction]:
        """Join or open a transaction of the database of the runs."""
        return self._database.transaction()

    def register_repository(self, repository: "Repository[Any]") -> None:
        """Know where each entity is stored: for references between
        databases, owned entities and retention."""
        self._repositories[repository.entity_name] = repository

    def repository_of(self, entity_name: str) -> "Repository[Any] | None":
        return self._repositories.get(entity_name)

    @property
    def repositories(self) -> list["Repository[Any]"]:
        return list(self._repositories.values())

    def register_write_hooks(self, hooks: list[BaseWriteHook]) -> None:
        """Call the hooks on every write of every entity, in the write's
        transaction, after its runs are created."""
        self._write_hooks.extend(hooks)

    def find_handlers(
        self, entity_name: str, operation: WriteOperation, changed_fields: list[str]
    ) -> list[BaseEntityHandler[Any]]:
        """The handlers subscribed to this write of this entity."""
        return [
            handler
            for handler in self._handlers.values()
            if type(handler).entity_type.entity_name == entity_name
            and type(handler).is_subscribed(operation, changed_fields)
        ]

    # Creation: called by the repository inside the write's transaction

    async def create_runs(
        self,
        entity: Entity,
        operation: WriteOperation,
        changed_fields: list[str],
        author: Author,
        options: WriteOptions,
    ) -> list[Run]:
        """Queue a run for every handler subscribed to the write, except the
        handler whose run made it (the loop guard). Transactional handlers run
        right here, inside the transaction."""
        runs: list[Run] = []
        async with self._database.transaction() as transaction:
            now = utc_now()
            for handler in self.find_handlers(
                entity.entity_name, operation, changed_fields
            ):
                handler_class = type(handler).__name__
                if author.handler_class == handler_class:
                    continue
                if type(handler).cancel_previous_runs:
                    await self._cancel_unfinished_runs(
                        transaction, handler_class, entity.id, author
                    )
                run = Run(
                    id=uuid4(),
                    handler_class=handler_class,
                    entity_name=entity.entity_name,
                    entity_id=entity.id,
                    operation=operation,
                    changed_fields=changed_fields,
                    entity_snapshot=entity.model_dump(mode="json"),
                    author=author,
                    status=RunStatus.QUEUED,
                    not_before=now + options.delay if options.delay else None,
                    not_after=(
                        now + options.expires_in
                        if options.expires_in is not None
                        else None
                    ),
                    created_at=now,
                )
                if isinstance(handler, TransactionalEntityHandler):
                    run = await self._execute_in_transaction(
                        transaction, handler, entity, run
                    )
                else:
                    await transaction.insert(RUNS, _run_row(run))
                    await self._save_handler_state(transaction, run, make_latest=True)
                runs.append(run)
            if runs:
                transaction.after_commit(self._notify_work_available)
            if self._write_hooks:
                write = EntityWrite(
                    entity_snapshot=entity,
                    operation=operation,
                    changed_fields=changed_fields,
                    author=author,
                )
                for hook in self._write_hooks:
                    await hook.on_write(write)
        return runs

    async def _execute_in_transaction(
        self,
        transaction: BaseTransaction,
        handler: TransactionalEntityHandler[Any, Any],
        entity: Entity,
        run: Run,
    ) -> Run:
        run = run.model_copy(
            update={"status": RunStatus.RUNNING, "attempts": 1, "started_at": utc_now()}
        )
        await transaction.insert(RUNS, _run_row(run))
        buffer = RunOutputBuffer(
            run.id, self._output_store, self._output_flush_interval
        )
        context = ExecutionRunContext(
            run,
            BufferedProgress(buffer),
            asyncio.Event(),
            self._refuse_sleep_in_transaction,
        )
        with run_labels(run.id, run.handler_class), self._observed(run):
            try:
                result = await handler.run(entity, context)
                outcome = _Outcome(RunStatus.DONE, result=_dump_result(result))
            except RunSkipped as skipped:
                outcome = _Outcome(RunStatus.SKIPPED, error=skipped.reason)
            finally:
                await buffer.flush()
            finished = _finished(run, outcome)
            await transaction.replace(RUNS, _run_row(finished))
            await self._save_handler_state(transaction, finished, make_latest=True)
            self._report_finished(finished)
        return finished

    @contextmanager
    def _observed(self, run: Run) -> Iterator[None]:
        with ExitStack() as stack:
            for observer in self._observers:
                stack.enter_context(observer.execution(run))
            yield

    def _report_finished(self, run: Run) -> None:
        for observer in self._observers:
            observer.finished(run)

    @staticmethod
    async def _refuse_sleep_in_transaction(moment: datetime) -> None:
        raise RuntimeError(
            "a transactional handler runs inside the write's transaction and "
            "cannot sleep"
        )

    async def _cancel_unfinished_runs(
        self,
        transaction: BaseTransaction,
        handler_class: str,
        entity_id: UUID,
        author: Author,
    ) -> None:
        rows = await transaction.find(
            RUNS, {"handler_class": handler_class, "entity_id": entity_id}
        )
        for row in rows:
            run = Run.model_validate(row)
            if run.status == RunStatus.QUEUED:
                cancelled = run.model_copy(
                    update={
                        "status": RunStatus.CANCELLED,
                        "cancel_requested": True,
                        "cancel_requested_by": author,
                        "finished_at": utc_now(),
                    }
                )
                await transaction.replace(RUNS, _run_row(cancelled))
                await self._save_handler_state(transaction, cancelled)
            elif run.status == RunStatus.RUNNING and not run.cancel_requested:
                await self._request_cancel(transaction, run, author)

    async def _request_cancel(
        self, transaction: BaseTransaction, run: Run, author: Author
    ) -> Run:
        updated = run.model_copy(
            update={"cancel_requested": True, "cancel_requested_by": author}
        )
        await transaction.replace(RUNS, _run_row(updated))
        transaction.after_commit(lambda: self._signal_cancel(run.id))
        return updated

    def _signal_cancel(self, run_id: UUID) -> None:
        if (execution := self._executions.get(run_id)) is not None:
            execution.cancel_requested.set()

    async def _save_handler_state(
        self, transaction: BaseTransaction, run: Run, *, make_latest: bool = False
    ) -> None:
        """Record the run's status as the handler's state for the entity —
        only when the run is the latest one, or becomes it."""
        state_id = f"{run.entity_name}:{run.entity_id}:{run.handler_class}"
        current = await transaction.get(HANDLER_STATES, state_id)
        if current is not None and current["last_run_id"] != run.id and not make_latest:
            return
        state = EntityHandlerState(
            entity_name=run.entity_name,
            entity_id=run.entity_id,
            handler_class=run.handler_class,
            last_run_id=run.id,
            status=run.status,
            updated_at=utc_now(),
        )
        await transaction.replace(
            HANDLER_STATES, {"id": state_id, **state.model_dump()}
        )

    # Entity side: what the repository and the api ask about an entity

    async def entity_has_running_run(self, entity_name: str, entity_id: UUID) -> bool:
        """Whether a handler is running on the entity right now; a sleeping
        run does not count."""
        rows = await self._database.find(
            RUNS,
            {
                "entity_name": entity_name,
                "entity_id": entity_id,
                "status": RunStatus.RUNNING,
                "sleeping_until": None,
            },
            limit=1,
        )
        return bool(rows)

    async def entities_with_running_runs(
        self, entity_name: str, entity_ids: list[Any]
    ) -> set[str]:
        """The ids (as text) of the entities a handler is running on."""
        if not entity_ids:
            return set()
        rows = await self._database.find(
            RUNS,
            {
                "entity_name": entity_name,
                "entity_id": AnyOf(entity_ids),
                "status": RunStatus.RUNNING,
                "sleeping_until": None,
            },
        )
        return {str(row["entity_id"]) for row in rows}

    async def forget_entities(self, entity_name: str, entity_ids: list[Any]) -> None:
        """Delete what the handlers did with deleted entities; their runs stay
        until ``RetentionLoop`` deletes them as finished runs."""
        if not entity_ids:
            return
        rows = await self._database.find(
            HANDLER_STATES,
            {"entity_name": entity_name, "entity_id": AnyOf(entity_ids)},
        )
        await self._database.delete_many(HANDLER_STATES, [row["id"] for row in rows])

    async def delete_finished_runs(self, finished_before: datetime, limit: int) -> int:
        """Delete up to ``limit`` runs finished before ``finished_before``,
        with their outputs; how many were deleted."""
        async with self._database.transaction() as transaction:
            rows = await transaction.find(
                RUNS,
                {
                    "status": AnyOf(FINISHED_RUN_STATUSES),
                    "finished_at": Before(finished_before),
                },
                order_by="finished_at",
                limit=limit,
            )
            run_ids = [row["id"] for row in rows]
            await transaction.delete_many(RUNS, run_ids)
        await self._output_store.delete_outputs([UUID(str(i)) for i in run_ids])
        return len(run_ids)

    async def get_processing(
        self, entity_name: str, entity_id: UUID
    ) -> EntityProcessing:
        rows = await self._database.find(
            HANDLER_STATES, {"entity_name": entity_name, "entity_id": entity_id}
        )
        return EntityProcessing.of_states(
            [EntityHandlerState.model_validate(row) for row in rows]
        )

    # Execution: background coroutines of the api

    async def start(self, concurrency: int) -> None:
        """Start executing queued runs, at most ``concurrency`` at a time."""
        if self._dispatcher is not None:
            raise RuntimeError("the run service is already started")
        self._stopping = False
        self._slots = asyncio.Semaphore(concurrency)
        self._dispatcher = asyncio.create_task(self._dispatch(self._slots))

    async def stop(self) -> None:
        """Stop taking runs and wait for the running ones to finish. Sleeping
        runs are interrupted at once: queued again or failed, as their handler
        declares."""
        if self._dispatcher is None:
            return
        self._stopping = True
        self._dispatcher.cancel()
        with suppress(asyncio.CancelledError):
            await self._dispatcher
        self._dispatcher = None
        for execution in list(self._executions.values()):
            if not execution.holds_slot and execution.task is not None:
                execution.task.cancel()
        tasks = [e.task for e in self._executions.values() if e.task is not None]
        await asyncio.gather(*tasks, return_exceptions=True)
        self._slots = None

    async def run_until_queue_empty(
        self,
        concurrency: int = 10,
        *,
        include_sleeps_up_to: timedelta = timedelta(seconds=1),
    ) -> None:
        """Execute queued runs, and the runs they cause, until no run is due and
        none is running (tests, scripts). A run sleeping in ``sleep_until``
        counts as running when its sleep is at most ``include_sleeps_up_to``,
        so a handler that polls with short pauses is waited for, while an
        endless run sleeping until a far slot is not. Starts the service if it
        is not started; it keeps running afterwards."""
        if self._dispatcher is None:
            await self.start(concurrency)
        self._notify_work_available()

        def is_active(execution: _Execution) -> bool:
            return execution.holds_slot or (
                execution.sleep_duration is not None
                and execution.sleep_duration <= include_sleeps_up_to
            )

        while not self._idle or any(map(is_active, self._executions.values())):
            await asyncio.sleep(0.001)

    def _notify_work_available(self) -> None:
        self._idle = False
        self._work_available.set()

    async def _dispatch(self, slots: asyncio.Semaphore) -> None:
        while True:
            await slots.acquire()
            self._work_available.clear()
            try:
                run = await self._lease_next()
            except TransactionConflict:
                # Another replica took or changed a run first: look again.
                slots.release()
                continue
            except Exception:
                slots.release()
                logger.exception("taking the next run failed")
                await asyncio.sleep(self._poll_interval.total_seconds())
                continue
            if run is None:
                slots.release()
                self._idle = True
                with suppress(TimeoutError):
                    await asyncio.wait_for(
                        self._work_available.wait(), self._poll_interval.total_seconds()
                    )
                continue
            execution = _Execution(run=run, handler=self._handlers[run.handler_class])
            if run.cancel_requested:
                execution.cancel_requested.set()
            self._executions[run.id] = execution
            execution.task = asyncio.create_task(self._execute(execution, slots))

    async def _lease_next(self) -> Run | None:
        """Take the oldest queued run that is due and allowed to start, marking
        it ``running``. On the way: interrupt runs whose replica died, expire
        runs past ``not_after``."""
        async with self._database.transaction() as transaction:
            now = utc_now()
            blocked: set[tuple[str, UUID]] = set()
            running_by_handler: Counter[str] = Counter()
            for row in await transaction.find(RUNS, {"status": RunStatus.RUNNING}):
                run = Run.model_validate(row)
                lease_expired = run.lease_until is not None and run.lease_until < now
                if lease_expired and run.id not in self._executions:
                    await self._interrupt(transaction, run)
                    continue
                blocked.add((run.handler_class, run.entity_id))
                if run.sleeping_until is None:
                    running_by_handler[run.handler_class] += 1
            queued = await transaction.find(
                RUNS, {"status": RunStatus.QUEUED}, order_by="created_at"
            )
            for row in queued:
                run = Run.model_validate(row)
                if run.not_after is not None and run.not_after <= now:
                    expired = _finished(
                        run, _Outcome(RunStatus.EXPIRED, error="not started in time")
                    )
                    await transaction.replace(RUNS, _run_row(expired))
                    await self._save_handler_state(transaction, expired)
                    continue
                key = (run.handler_class, run.entity_id)
                if key in blocked:
                    continue
                # An earlier run of the same handler for the same entity goes first.
                blocked.add(key)
                handler = self._handlers.get(run.handler_class)
                if handler is None:
                    continue
                if run.not_before is not None and run.not_before > now:
                    continue
                limit = type(handler).max_concurrent_runs
                if limit is not None and running_by_handler[run.handler_class] >= limit:
                    continue
                leased = run.model_copy(
                    update={
                        "status": RunStatus.RUNNING,
                        "attempts": run.attempts + 1,
                        "lease_until": now + self._lease_duration,
                        "started_at": now,
                    }
                )
                await transaction.replace(RUNS, _run_row(leased))
                await self._save_handler_state(transaction, leased)
                return leased
        return None

    async def _interrupt(self, transaction: BaseTransaction, run: Run) -> None:
        """Handle a run whose replica stopped: queue it again when its handler
        asks for that, else fail it as interrupted."""
        handler = self._handlers.get(run.handler_class)
        if run.cancel_requested:
            interrupted = _finished(run, _Outcome(RunStatus.CANCELLED))
        elif handler is not None and type(handler).requeue_when_interrupted:
            interrupted = run.model_copy(
                update={
                    "status": RunStatus.QUEUED,
                    "lease_until": None,
                    "sleeping_until": None,
                    "started_at": None,
                }
            )
        else:
            interrupted = _finished(
                run,
                _Outcome(
                    RunStatus.FAILED,
                    error="interrupted: the replica running it stopped",
                ),
            )
        await transaction.replace(RUNS, _run_row(interrupted))
        await self._save_handler_state(transaction, interrupted)
        transaction.after_commit(self._notify_work_available)

    async def _execute(self, execution: _Execution, slots: asyncio.Semaphore) -> None:
        """Call the run's handler with the snapshot and finish the run by its
        outcome."""
        run = execution.run
        buffer = RunOutputBuffer(
            run.id, self._output_store, self._output_flush_interval
        )

        async def sleep_until(moment: datetime) -> None:
            await self._sleep_until(execution, slots, moment)

        context = ExecutionRunContext(
            run,
            BufferedProgress(buffer),
            execution.cancel_requested,
            sleep_until,
        )
        lease_keeper = asyncio.create_task(self._keep_lease(execution))
        buffer.start()
        try:
            with run_labels(run.id, run.handler_class), self._observed(run):
                logger.info("run started")
                try:
                    outcome = await self._call_handler(
                        execution.handler, run, context, buffer
                    )
                finally:
                    lease_keeper.cancel()
                    await buffer.close()
                await self._finish(run.id, outcome)
                self._report_finished(_finished(run, outcome))
                logger.info("run ended %s", outcome.status)
        except asyncio.CancelledError:
            async with self._database.transaction() as transaction:
                row = await transaction.get(RUNS, str(run.id))
                if row is not None and row["status"] == RunStatus.RUNNING:
                    await self._interrupt(transaction, Run.model_validate(row))
            raise
        finally:
            if execution.holds_slot:
                slots.release()
            self._executions.pop(run.id, None)

    async def _call_handler(
        self,
        handler: BaseEntityHandler[Any],
        run: Run,
        context: ExecutionRunContext,
        buffer: RunOutputBuffer,
    ) -> _Outcome:
        entity_type = type(handler).entity_type
        try:
            snapshot = entity_type.model_validate(run.entity_snapshot)
        except ValidationError as error:
            return _Outcome(
                RunStatus.FAILED,
                error=f"the entity snapshot no longer matches {entity_type.__name__}: {error}",
            )
        try:
            if isinstance(handler, StreamingEntityHandler):
                streaming = cast(StreamingEntityHandler[Entity, BaseModel], handler)
                async for chunk in streaming.run(snapshot, context):
                    buffer.add_stream_chunk(chunk.model_dump(mode="json"))
                return _Outcome(RunStatus.DONE)
            if isinstance(handler, EntityHandler):
                returning = cast(EntityHandler[Entity, BaseModel | None], handler)
                result = await returning.run(snapshot, context)
                return _Outcome(RunStatus.DONE, result=_dump_result(result))
            return _Outcome(
                RunStatus.FAILED,
                error=f"{run.handler_class} cannot run outside the write's transaction",
            )
        except RunSkipped as skipped:
            return _Outcome(RunStatus.SKIPPED, error=skipped.reason)
        except RunCancelled:
            return _Outcome(RunStatus.CANCELLED)
        except Exception as error:
            logger.exception("run %s of %s failed", run.id, run.handler_class)
            return _Outcome(RunStatus.FAILED, error=f"{type(error).__name__}: {error}")

    async def _finish(self, run_id: UUID, outcome: _Outcome) -> None:
        await _repeat_on_conflict(lambda: self._finish_once(run_id, outcome))

    async def _finish_once(self, run_id: UUID, outcome: _Outcome) -> None:
        async with self._database.transaction() as transaction:
            row = await transaction.get(RUNS, str(run_id))
            if row is None or row["status"] != RunStatus.RUNNING:
                return
            finished = _finished(Run.model_validate(row), outcome)
            await transaction.replace(RUNS, _run_row(finished))
            await self._save_handler_state(transaction, finished)
            transaction.after_commit(self._notify_work_available)

    async def _keep_lease(self, execution: _Execution) -> None:
        """Extend the lease of the run while it executes, and pick up a cancel
        requested on another replica."""
        extended_at = utc_now()
        while True:
            await asyncio.sleep(self._poll_interval.total_seconds())
            try:
                async with self._database.transaction() as transaction:
                    row = await transaction.get(RUNS, str(execution.run.id))
                    if row is None or row["status"] != RunStatus.RUNNING:
                        return
                    run = Run.model_validate(row)
                    now = utc_now()
                    if now - extended_at >= self._lease_duration / 3:
                        extended = run.model_copy(
                            update={"lease_until": now + self._lease_duration}
                        )
                        await transaction.replace(RUNS, _run_row(extended))
                        extended_at = now
                if run.cancel_requested:
                    execution.cancel_requested.set()
            except TransactionConflict:
                pass
            except Exception:
                logger.exception("keeping the lease of run %s failed", execution.run.id)

    async def _sleep_until(
        self, execution: _Execution, slots: asyncio.Semaphore, moment: datetime
    ) -> None:
        if execution.cancel_requested.is_set():
            raise RunCancelled
        if self._stopping:
            raise asyncio.CancelledError
        await self._set_sleeping_until(execution.run.id, moment)
        execution.sleep_duration = moment - utc_now()
        execution.holds_slot = False
        slots.release()
        delay = max(execution.sleep_duration.total_seconds(), 0)
        with suppress(TimeoutError):
            await asyncio.wait_for(execution.cancel_requested.wait(), delay)
        await slots.acquire()
        execution.holds_slot = True
        execution.sleep_duration = None
        await self._set_sleeping_until(execution.run.id, None)
        if execution.cancel_requested.is_set():
            raise RunCancelled

    async def _set_sleeping_until(self, run_id: UUID, moment: datetime | None) -> None:
        await _repeat_on_conflict(lambda: self._set_sleeping_until_once(run_id, moment))

    async def _set_sleeping_until_once(
        self, run_id: UUID, moment: datetime | None
    ) -> None:
        async with self._database.transaction() as transaction:
            row = await transaction.get(RUNS, str(run_id))
            if row is None:
                return
            run = Run.model_validate(row).model_copy(update={"sleeping_until": moment})
            await transaction.replace(RUNS, _run_row(run))
            transaction.after_commit(self._notify_work_available)

    # Reading and control: what clients see

    async def get(self, run_id: UUID) -> Run:
        row = await self._database.get(RUNS, str(run_id))
        if row is None:
            raise RunNotFound(run_id)
        return Run.model_validate(row)

    async def get_origin(self, run: Run) -> Author:
        """Who made the write that started the tree of runs ``run`` belongs
        to: a user or a trigger."""
        while run.author.run_id is not None:
            run = await self.get(run.author.run_id)
        return run.author

    async def get_tree(self, run_id: UUID) -> list[Run]:
        """The run and every run caused by its writes, transitively."""
        tree = [await self.get(run_id)]
        parents = [run_id]
        while parents:
            parent_id = parents.pop()
            for row in await self._database.find(
                RUNS, {"author.run_id": parent_id}, order_by="created_at"
            ):
                child = Run.model_validate(row)
                tree.append(child)
                parents.append(child.id)
        return tree

    async def find_runs(
        self,
        *,
        entity_name: str | None = None,
        entity_id: UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Run]:
        """Runs, newest first, optionally of one entity."""
        where: dict[str, Any] = {}
        if entity_name is not None:
            where["entity_name"] = entity_name
        if entity_id is not None:
            where["entity_id"] = entity_id
        rows = await self._database.find(
            RUNS,
            where,
            order_by="created_at",
            descending=True,
            limit=limit,
            offset=offset,
        )
        return [Run.model_validate(row) for row in rows]

    async def read_progress_steps(
        self, run_id: UUID, after: int, wait: timedelta | None = None
    ) -> RunOutputPage[ProgressStep]:
        return await self._output_store.read_progress_steps(run_id, after, wait)

    async def read_stream_chunks(
        self, run_id: UUID, after: int, wait: timedelta | None = None
    ) -> RunOutputPage[dict[str, Any]]:
        return await self._output_store.read_stream_chunks(run_id, after, wait)

    async def cancel(self, run_id: UUID, author: Author) -> Run:
        """Cancel a queued run, or ask a running one to stop."""
        async with self._database.transaction() as transaction:
            row = await transaction.get(RUNS, str(run_id))
            if row is None:
                raise RunNotFound(run_id)
            run = Run.model_validate(row)
            if run.status == RunStatus.QUEUED:
                run = _finished(run, _Outcome(RunStatus.CANCELLED)).model_copy(
                    update={"cancel_requested": True, "cancel_requested_by": author}
                )
                await transaction.replace(RUNS, _run_row(run))
                await self._save_handler_state(transaction, run)
                transaction.after_commit(self._notify_work_available)
            elif run.status == RunStatus.RUNNING and not run.cancel_requested:
                run = await self._request_cancel(transaction, run, author)
            return run

    async def retry(self, run_id: UUID) -> Run:
        """Queue a failed, cancelled or expired run again, as the latest run of
        its handler for the entity."""
        async with self._database.transaction() as transaction:
            row = await transaction.get(RUNS, str(run_id))
            if row is None:
                raise RunNotFound(run_id)
            run = Run.model_validate(row)
            if run.status not in _RETRYABLE_STATUSES:
                raise RunNotRetryable(f"run {run_id} is {run.status}")
            queued = run.model_copy(
                update={
                    "status": RunStatus.QUEUED,
                    "not_before": None,
                    "not_after": None,
                    "lease_until": None,
                    "sleeping_until": None,
                    "cancel_requested": False,
                    "cancel_requested_by": None,
                    "result": None,
                    "error": None,
                    "started_at": None,
                    "finished_at": None,
                }
            )
            await transaction.replace(RUNS, _run_row(queued))
            await self._save_handler_state(transaction, queued, make_latest=True)
            transaction.after_commit(self._notify_work_available)
            return queued

    async def queue_metrics(self) -> QueueMetrics:
        now = utc_now()
        queued = [
            Run.model_validate(row)
            for row in await self._database.find(RUNS, {"status": RunStatus.QUEUED})
        ]
        running = [
            Run.model_validate(row)
            for row in await self._database.find(RUNS, {"status": RunStatus.RUNNING})
        ]
        due_since = [run.not_before or run.created_at for run in queued]
        due_since = [moment for moment in due_since if moment <= now]
        awake = [run for run in running if run.sleeping_until is None]
        return QueueMetrics(
            queued=len(queued),
            due=len(due_since),
            running=len(awake),
            sleeping=len(running) - len(awake),
            running_by_handler=dict(Counter(run.handler_class for run in awake)),
            oldest_due_seconds=(
                (now - min(due_since)).total_seconds() if due_since else None
            ),
        )


async def _repeat_on_conflict(write: Callable[[], Awaitable[None]]) -> None:
    """Repeat one of the service's own transactions that the database refused
    for a concurrent one: losing it would leave a run in a wrong state."""
    for attempt in range(1, _CONFLICT_ATTEMPTS + 1):
        try:
            await write()
            return
        except TransactionConflict:
            if attempt == _CONFLICT_ATTEMPTS:
                raise
            await asyncio.sleep(random.uniform(0, 0.01 * 2**attempt))


def _run_row(run: Run) -> dict[str, Any]:
    return {**run.model_dump(), "id": str(run.id)}


def _dump_result(result: BaseModel | None) -> dict[str, Any] | None:
    return result.model_dump(mode="json") if result is not None else None


def _finished(run: Run, outcome: _Outcome) -> Run:
    return run.model_copy(
        update={
            "status": outcome.status,
            "result": outcome.result,
            "error": outcome.error,
            "lease_until": None,
            "sleeping_until": None,
            "finished_at": utc_now(),
        }
    )
