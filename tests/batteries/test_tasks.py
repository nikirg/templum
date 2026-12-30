import asyncio
import inspect
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from pydantic import BaseModel

import templum.batteries.services.tasks
from templum import BaseQueue, BaseRepository, Message
from templum.batteries.integrations.connections.postgres import PostgresPool
from templum.batteries.integrations.queues.impl.postgres import PostgresQueue
from templum.batteries.integrations.repositories.exceptions import ItemNotFound
from templum.batteries.integrations.repositories.impl.postgres import PostgresRepository
from templum.batteries.services.tasks import (
    BaseTaskHandler,
    Task,
    TaskCannotBeRetried,
    TaskNotFound,
    TaskService,
    TaskStatus,
)
from templum.runtime.clock import utc_now

OFTEN = timedelta(milliseconds=20)


class Count(BaseModel):
    number: int


class Name(BaseModel):
    name: str


class CountTaskService(TaskService[Count]):
    """The old way, still taken: a class of its own and a handler class."""


class CountHandler(BaseTaskHandler[Count]):
    def __init__(self, function: Callable[[Task[Count]], Awaitable[None]]) -> None:
        self._function = function

    async def handle(self, task: Task[Count]) -> None:
        await self._function(task)


def count_task(number: int, created_by: UUID | None = None) -> Task[Count]:
    return Task[Count](body=Count(number=number), created_by=created_by)


class MemoryRepository(BaseRepository[Task[Count]]):
    """Gives and takes copies, as a database does."""

    def __init__(self) -> None:
        self.items: dict[UUID, Task[Count]] = {}

    async def get(self, id: UUID) -> Task[Count] | None:
        item = self.items.get(id)
        return None if item is None else item.model_copy()

    async def get_many(self, ids: list[UUID]) -> list[Task[Count]]:
        return [self.items[id].model_copy() for id in ids if id in self.items]

    async def get_page(self, limit: int = 100, offset: int = 0) -> list[Task[Count]]:
        page = list(self.items.values())[offset : offset + limit]
        return [item.model_copy() for item in page]

    async def create(self, item: Task[Count]) -> None:
        self.items[item.id] = item.model_copy()

    async def update(self, item: Task[Count]) -> None:
        if item.id not in self.items:
            raise ItemNotFound
        self.items[item.id] = item.model_copy()

    async def delete(self, id: UUID) -> None:
        self.items.pop(id, None)


class MemoryQueue(BaseQueue[Task[Count]]):
    def __init__(self, hidden_for: timedelta = timedelta(minutes=1)) -> None:
        self.hidden_for = hidden_for
        self.messages: dict[UUID, Message[Task[Count]]] = {}
        self.visible_at: dict[UUID, float] = {}

    async def push(self, body: Task[Count], delay: timedelta = timedelta(0)) -> None:
        message = Message[Task[Count]](id=uuid4(), body=body)
        self.messages[message.id] = message
        self.visible_at[message.id] = _now() + delay.total_seconds()

    async def pop(self) -> Message[Task[Count]] | None:
        for id, message in self.messages.items():
            if self.visible_at[id] <= _now():
                await self.heartbeat(message)
                return message
        return None

    async def heartbeat(self, message: Message[Task[Count]]) -> None:
        self.visible_at[message.id] = _now() + self.hidden_for.total_seconds()

    async def ack(self, message: Message[Task[Count]]) -> None:
        self.messages.pop(message.id, None)


def _now() -> float:
    return asyncio.get_running_loop().time()


@pytest.fixture
def repository() -> MemoryRepository:
    return MemoryRepository()


@pytest.fixture
def queue() -> MemoryQueue:
    return MemoryQueue()


@pytest_asyncio.fixture
async def task_pool(pool: PostgresPool) -> PostgresPool:
    """The tables exactly as the docstrings tell to make them."""
    for documented in (templum.batteries.services.tasks, PostgresQueue):
        doc = inspect.cleandoc(documented.__doc__ or "")
        async with pool.connection() as connection:
            tables = doc[doc.index("CREATE TABLE") :]
            await connection.execute(
                tables.replace("index_document_tasks", "count_tasks")
            )
    return pool


def service_with(
    repository: BaseRepository[Task[Count]],
    queue: BaseQueue[Task[Count]],
    function: Callable[[Task[Count]], Awaitable[None]],
    concurrency: int = 1,
    max_crashes: int = 3,
) -> TaskService[Count]:
    service = TaskService[Count](repository, queue, concurrency, max_crashes, OFTEN)
    service.register(function)
    return service


@asynccontextmanager
async def running(service: TaskService) -> AsyncGenerator[None]:
    await service.init()
    try:
        yield
    finally:
        await service.dispose()


async def nothing(task: Task[Count]) -> None: ...


async def forever(task: Task[Count]) -> None:
    await asyncio.Event().wait()


async def until(
    service: TaskService, task: Task[Count], *statuses: TaskStatus
) -> Task[Count]:
    async with asyncio.timeout(5):
        while True:
            current = await service.get(task.id)
            if current.status in statuses:
                return current
            await asyncio.sleep(0.01)


async def until_empty(queue: MemoryQueue) -> None:
    async with asyncio.timeout(5):
        while queue.messages:
            await asyncio.sleep(0.01)


@pytest.mark.asyncio
async def test_task_is_done_and_remembered(
    repository: MemoryRepository, queue: MemoryQueue
) -> None:
    done: list[int] = []
    handled: list[Task[Count]] = []
    user_id = uuid4()

    async def remember(task: Task[Count]) -> None:
        handled.append(task)
        task.created_by = None  # Its own copy.
        done.append(task.body.number)

    service = service_with(repository, queue, remember)
    async with running(service):
        first = await service.add(count_task(1, user_id))
        second = await service.add(count_task(2))
        await until(service, first, TaskStatus.DONE)
        finished = await until(service, second, TaskStatus.DONE)
        await until_empty(queue)

    assert done == [1, 2]
    assert finished.body == Count(number=2)
    assert handled[0].id == first.id
    assert (await service.get(first.id)).created_by == user_id
    assert handled[0].status == TaskStatus.RUNNING
    assert finished.started_at is not None and finished.finished_at is not None


@pytest.mark.asyncio
async def test_failed_task_keeps_its_error_until_it_is_retried(
    repository: MemoryRepository, queue: MemoryQueue
) -> None:
    calls = 0

    async def fail_once(task: Task[Count]) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError("no network")

    service = service_with(repository, queue, fail_once)
    async with running(service):
        task = await service.add(count_task(1))
        failed = await until(service, task, TaskStatus.FAILED)
        assert failed.error == "OSError: no network"
        queued = await service.retry(task.id)
        assert (queued.status, queued.error) == (TaskStatus.QUEUED, None)
        await until(service, task, TaskStatus.DONE)
        with pytest.raises(TaskCannotBeRetried):
            await service.retry(task.id)


@pytest.mark.asyncio
async def test_cancelled_while_waiting_and_retried_task_runs_once(
    repository: MemoryRepository, queue: MemoryQueue
) -> None:
    calls = 0

    async def count_calls(task: Task[Count]) -> None:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.1)

    service = service_with(repository, queue, count_calls, concurrency=2)
    task = await service.add(count_task(1))
    assert (await service.cancel(task.id)).status == TaskStatus.CANCELLED
    await service.retry(task.id)
    assert len(queue.messages) == 2
    async with running(service):
        await until(service, task, TaskStatus.DONE)
        await until_empty(queue)
    assert calls == 1


@pytest.mark.asyncio
async def test_running_task_is_stopped_by_a_cancel(
    repository: MemoryRepository, queue: MemoryQueue
) -> None:
    stopped = asyncio.Event()

    async def clean_up(task: Task[Count]) -> None:
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    service = service_with(repository, queue, clean_up)
    async with running(service):
        task = await service.add(count_task(1))
        await until(service, task, TaskStatus.RUNNING)
        cancelled = await service.cancel(task.id)
        await asyncio.wait_for(stopped.wait(), 5)
        # The next one is not held up by it.
        await until(service, await service.add(count_task(2)), TaskStatus.RUNNING)
    assert await service.cancel(task.id) == cancelled
    assert cancelled.status == TaskStatus.CANCELLED


@pytest.mark.asyncio
async def test_task_of_a_stopped_app_is_run_by_the_next(
    repository: MemoryRepository, queue: MemoryQueue
) -> None:
    stopped = service_with(repository, queue, forever)
    async with running(stopped):
        task = await stopped.add(count_task(1))
        await until(stopped, task, TaskStatus.RUNNING)
    assert (await stopped.get(task.id)).status == TaskStatus.QUEUED

    service = service_with(repository, queue, nothing)
    async with running(service):
        done = await until(service, task, TaskStatus.DONE)
        await until_empty(queue)
    assert done.crashes == 0


@pytest.mark.asyncio
async def test_task_that_kills_its_process_fails_in_the_end(
    repository: MemoryRepository, queue: MemoryQueue
) -> None:
    service = service_with(repository, queue, nothing, max_crashes=2)
    first, last = [await service.add(count_task(number)) for number in (1, 2)]
    died = {"status": TaskStatus.RUNNING, "started_at": utc_now()}
    stored = [await service.get(first.id), await service.get(last.id)]
    await repository.update(stored[0].model_copy(update=died))
    await repository.update(stored[1].model_copy(update={**died, "crashes": 1}))
    async with running(service):
        done = await until(service, first, TaskStatus.DONE)
        failed = await until(service, last, TaskStatus.FAILED)
    assert done.crashes == 1
    assert failed.error == "the process running it died 2 times"


@pytest.mark.asyncio
async def test_attempt_that_lost_its_task_changes_nothing(
    repository: MemoryRepository, queue: MemoryQueue
) -> None:
    stopped = asyncio.Event()

    async def finish_anyway(task: Task[Count]) -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            stopped.set()  # Swallowed, so the work ends as if it was done.

    service = service_with(repository, queue, finish_anyway)
    async with running(service):
        task = await service.add(count_task(1))
        current = await until(service, task, TaskStatus.RUNNING)
        taken_over = current.model_copy(update={"started_at": utc_now()})
        await repository.update(taken_over)
        await asyncio.wait_for(stopped.wait(), 5)
        await asyncio.sleep(0.05)
        assert await service.get(task.id) == taken_over
        assert len(queue.messages) == 1


@pytest.mark.asyncio
async def test_service_has_one_handler(
    repository: MemoryRepository, queue: MemoryQueue
) -> None:
    service = TaskService[Count](repository, queue)
    with pytest.raises(RuntimeError, match=r"TaskService\[Count\] has no handler"):
        await service.init()
    service.register(nothing)
    with pytest.raises(ValueError, match=r"TaskService\[Count\] already has a handler"):
        service.register(nothing)


@pytest.mark.asyncio
async def test_a_class_of_its_own_and_a_handler_class_still_work(
    repository: MemoryRepository, queue: MemoryQueue
) -> None:
    done: list[int] = []

    async def count(task: Task[Count]) -> None:
        done.append(task.body.number)

    service = CountTaskService(repository, queue, check_every=OFTEN)
    service.register(CountHandler(count))
    async with running(service):
        await until(service, await service.add(count_task(7)), TaskStatus.DONE)
    assert done == [7]


async def name_nothing(task: Task[Name]) -> None: ...


@pytest.mark.asyncio
async def test_kinds_are_apart_in_postgres(task_pool: PostgresPool) -> None:
    async with task_pool.connection() as connection:
        await connection.execute(
            "CREATE TABLE name_tasks (LIKE count_tasks INCLUDING ALL)"
        )
    counts = service_with(
        PostgresRepository(task_pool, Task[Count]),
        PostgresQueue(task_pool, Task[Count]),
        nothing,
    )
    names = TaskService[Name](
        PostgresRepository(task_pool, Task[Name]),
        PostgresQueue(task_pool, Task[Name]),
        check_every=OFTEN,
    )
    names.register(name_nothing)
    waiting = await names.add(Task(body=Name(name="one")))
    async with running(counts):
        await until(counts, await counts.add(count_task(1)), TaskStatus.DONE)
    assert await names.get_page() == [waiting]


def test_body_is_one_model() -> None:
    with pytest.raises(TypeError, match="one model"):
        Task[Count | Name]


@pytest.mark.asyncio
async def test_task_of_a_rolled_back_transaction_never_was(
    task_pool: PostgresPool,
) -> None:
    repository = PostgresRepository(task_pool, Task[Count])
    queue = PostgresQueue(task_pool, Task[Count])
    service = service_with(repository, queue, nothing)
    with pytest.raises(OSError):
        async with task_pool.transaction():
            await service.add(count_task(1))
            raise OSError
    assert await service.get_page() == []
    assert await queue.pop() is None


@pytest.mark.asyncio
async def test_long_task_in_postgres_is_not_taken_over(task_pool: PostgresPool) -> None:
    calls = 0

    async def work(task: Task[Count]) -> None:
        nonlocal calls
        calls += 1
        await asyncio.sleep(1)

    services = [
        service_with(
            PostgresRepository(task_pool, Task[Count]),
            PostgresQueue(task_pool, Task[Count], timedelta(milliseconds=300)),
            work,
        )
        for _ in range(2)
    ]
    async with running(services[0]), running(services[1]):
        task = await services[0].add(count_task(1))
        done = await until(services[0], task, TaskStatus.DONE)
    assert (calls, done.crashes) == (1, 0)


@pytest.mark.asyncio
async def test_many_tasks_in_postgres_run_once_each_and_not_too_many_at_once(
    task_pool: PostgresPool,
) -> None:
    now = most = 0
    done: list[int] = []

    async def work(task: Task[Count]) -> None:
        nonlocal now, most
        now += 1
        most = max(most, now)
        await asyncio.sleep(0.02)
        now -= 1
        done.append(task.body.number)

    services = [
        service_with(
            PostgresRepository(task_pool, Task[Count]),
            PostgresQueue(task_pool, Task[Count]),
            work,
            concurrency,
        )
        for concurrency in (3, 2)
    ]
    async with running(services[0]), running(services[1]):
        tasks = [await services[0].add(count_task(number)) for number in range(30)]
        for task in tasks:
            await until(services[0], task, TaskStatus.DONE)
    assert sorted(done) == list(range(30))
    assert 2 < most <= 5


@pytest.mark.asyncio
async def test_missing_task(repository: MemoryRepository, queue: MemoryQueue) -> None:
    with pytest.raises(TaskNotFound):
        await service_with(repository, queue, nothing).get(uuid4())
