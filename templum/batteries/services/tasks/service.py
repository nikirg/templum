import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta
from uuid import UUID

from pydantic import BaseModel

from templum.batteries.integrations.queues.base import BaseQueue
from templum.batteries.integrations.queues.schemas import Message
from templum.batteries.integrations.repositories.base import BaseRepository
from templum.batteries.integrations.repositories.exceptions import ItemNotFound
from templum.batteries.services.tasks.exceptions import (
    TaskCannotBeRetried,
    TaskNotFound,
)
from templum.batteries.services.tasks.handler import BaseTaskHandler
from templum.batteries.services.tasks.schemas import Task, TaskStatus
from templum.runtime.background_loop import BackgroundLoop
from templum.runtime.clock import utc_now
from templum.runtime.dependencies.setup import known_type, type_name
from templum.runtime.service import BaseService

logger = logging.getLogger("templum.tasks")

type TaskHandling[T: BaseModel] = Callable[[Task[T]], Awaitable[None]]


class TaskService[T: BaseModel](BaseService):
    """Adds tasks of one kind, does them in the background, cancels and retries
    them. Created with the model of its kind, it is told apart from the others
    by it, in the setup and in routes; it needs no class of its own. A task is
    done by the method of the service the work belongs to::

        task_service = TaskService[IndexDocument](task_repository, task_queue)
        document_service = DocumentService(document_repository, task_service)
        task_service.register(document_service.index)

    In the setup register it after the services that do its tasks: it starts
    after them and stops before them.

    ``concurrency`` tasks run side by side in each process. For IO only.
    ``check_every`` is how often new tasks and cancels are looked for and how
    often the queue hears that a task still runs; the queue must hide messages
    for much longer. A task whose process died is run again when its message
    comes back, and fails after ``max_crashes`` of them.

    It knows nothing of rights: whose task it is, the product checks by
    ``created_by`` or by what the task is about.
    """

    def __init__(
        self,
        repository: BaseRepository[Task[T]],
        queue: BaseQueue[Task[T]],
        concurrency: int = 1,
        max_crashes: int = 3,
        check_every: timedelta = timedelta(seconds=1),
    ) -> None:
        self._repository = repository
        self._queue = queue
        self._max_crashes = max_crashes
        self._check_every = check_every
        self._handle: TaskHandling[T] | None = None
        self._running = BackgroundLoop(self._run_next, concurrency)

    def register(self, handle: TaskHandling[T] | BaseTaskHandler[T]) -> None:
        """What does a task: a method of a service, ``document_service.index``,
        that takes the task, or a ``BaseTaskHandler``. Not given to ``__init__``,
        because the service doing the tasks often adds them too.

        Returning makes the task done, an error makes it failed. After a restart
        or a crash of the app a task is done again from the start, so it must do
        no harm when done twice. A cancel stops it where it awaits, with
        ``asyncio.CancelledError``, which must not be swallowed."""
        if self._handle is not None:
            raise ValueError(f"{self._name} already has a handler")
        self._handle = handle.handle if isinstance(handle, BaseTaskHandler) else handle

    async def init(self) -> None:
        if self._handle is None:
            raise RuntimeError(f"{self._name} has no handler: register it")
        await self._running.init()

    @property
    def _name(self) -> str:
        return type_name(known_type(self))

    async def dispose(self) -> None:
        """Stops the tasks in progress and queues them to be run again."""
        await self._running.dispose()

    async def add(self, task: Task[T]) -> Task[T]:
        """With a repository and a queue in Postgres call it in
        ``pool.transaction()``: the task then appears together with the data
        written there, or not at all."""
        await self._repository.create(task)
        await self._queue.push(task)
        return task

    async def get(self, task_id: UUID) -> Task[T]:
        task = await self._repository.get(task_id)
        if task is None:
            raise TaskNotFound(f"no task {task_id}")
        return task

    async def get_page(self, limit: int = 100, offset: int = 0) -> list[Task[T]]:
        """Tasks by status, by user or by age are queries of the product, in a
        repository of its own."""
        return await self._repository.get_page(limit, offset)

    async def cancel(self, task_id: UUID) -> Task[T]:
        """A running task is stopped within ``check_every``, a finished one
        stays as it is."""
        task = await self.get(task_id)
        if task.status.is_finished:
            return task
        task.status = TaskStatus.CANCELLED
        task.finished_at = utc_now()
        await self._save(task)
        return task

    async def retry(self, task_id: UUID) -> Task[T]:
        task = await self.get(task_id)
        if task.status not in (TaskStatus.FAILED, TaskStatus.CANCELLED):
            raise TaskCannotBeRetried(f"task {task_id} is {task.status}")
        task.status = TaskStatus.QUEUED
        task.error = None
        task.crashes = 0
        task.retries += 1
        task.started_at = None
        task.finished_at = None
        await self._save(task)
        await self._queue.push(task)
        return task

    async def _save(self, task: Task[T]) -> None:
        try:
            await self._repository.update(task)
        except ItemNotFound as error:
            raise TaskNotFound(f"no task {task.id}") from error

    async def _run_next(self) -> None:
        message = await self._queue.pop()
        if message is None:
            await asyncio.sleep(self._check_every.total_seconds())
            return
        task = await self._repository.get(message.body.id)
        if (
            task is None
            or task.status.is_finished
            # Left from before a retry, which has a message of its own.
            or task.retries != message.body.retries
        ):
            await self._queue.ack(message)
            return
        # The message of a running task comes again only when nobody keeps it.
        if task.status == TaskStatus.RUNNING:
            task.crashes += 1
        task.status = TaskStatus.RUNNING
        task.started_at = utc_now()
        await self._save(task)
        if task.crashes >= self._max_crashes:
            error = f"the process running it died {task.crashes} times"
            await self._finish(message, task, TaskStatus.FAILED, error)
            return
        await self._run(message, task)

    async def _run(self, message: Message[Task[T]], task: Task[T]) -> None:
        work = asyncio.create_task(self._work(task))
        watching = asyncio.create_task(self._watch(message, task, work))
        try:
            await asyncio.wait({work})
        except asyncio.CancelledError:  # The app stops.
            work.cancel()
            await asyncio.wait({work})
            if work.cancelled():
                await self._put_back(message, task)
            else:
                await self._finish_after(work, message, task)
            raise
        finally:
            watching.cancel()
            await asyncio.gather(watching, return_exceptions=True)
        await self._finish_after(work, message, task)

    async def _work(self, task: Task[T]) -> None:
        if self._handle is None:
            raise RuntimeError("no handler")
        # A copy: what the handler does to it must not be stored.
        await self._handle(task.model_copy(deep=True))

    async def _watch(
        self, message: Message[Task[T]], task: Task[T], work: asyncio.Task[None]
    ) -> None:
        """Keep the message hidden, and stop the work once the task is cancelled
        or run by somebody else."""
        while True:
            await asyncio.sleep(self._check_every.total_seconds())
            try:
                await self._queue.heartbeat(message)
                current = await self._repository.get(task.id)
            except Exception:
                logger.exception("could not look after task %s", task.id)
                continue
            if not _is_same_run(current, task):
                work.cancel()
                return

    async def _finish_after(
        self, work: asyncio.Task[None], message: Message[Task[T]], task: Task[T]
    ) -> None:
        if work.cancelled():
            error: BaseException | None = asyncio.CancelledError("it cancelled itself")
        else:
            error = work.exception()
        if error is None:
            await self._finish(message, task, TaskStatus.DONE, None)
        else:
            text = f"{type(error).__name__}: {error}"
            if await self._finish(message, task, TaskStatus.FAILED, text):
                logger.error("task %s failed", task.id, exc_info=error)

    async def _finish(
        self,
        message: Message[Task[T]],
        task: Task[T],
        status: TaskStatus,
        error: str | None,
    ) -> bool:
        """False when the task was cancelled or taken over meanwhile. Its
        message is then left alone: it is either somebody else's, or will come
        again and be dropped."""
        if not _is_same_run(await self._repository.get(task.id), task):
            return False
        task.status = status
        task.error = error
        task.finished_at = utc_now()
        await self._save(task)
        await self._queue.ack(message)
        return True

    async def _put_back(self, message: Message[Task[T]], task: Task[T]) -> None:
        if not _is_same_run(await self._repository.get(task.id), task):
            return
        task.status = TaskStatus.QUEUED
        task.started_at = None
        await self._save(task)
        # A new message comes at once, the old one only when it is not hidden.
        await self._queue.push(task)
        await self._queue.ack(message)


def _is_same_run[T: BaseModel](current: Task[T] | None, task: Task[T]) -> bool:
    return (
        current is not None
        and current.status == TaskStatus.RUNNING
        and current.started_at == task.started_at
    )
