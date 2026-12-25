import asyncio
from datetime import timedelta

import pytest
import pytest_asyncio
from pydantic import BaseModel

from templum.batteries.integrations.connections.postgres import (
    PostgresConfig,
    PostgresPool,
)
from templum.batteries.integrations.queues.impl.postgres import (
    PostgresQueue,
    _queues_of_pools,
)


class Work(BaseModel):
    number: int


class OtherWork(Work): ...


class ImpatientQueue(PostgresQueue[Work]):
    hidden_for = timedelta(milliseconds=200)


@pytest_asyncio.fixture
async def queue_pool(pool: PostgresPool) -> PostgresPool:
    async with pool.connection() as connection:
        await connection.execute("""
            CREATE TABLE queue_messages (
                id uuid PRIMARY KEY,
                queue text NOT NULL,
                body jsonb NOT NULL,
                visible_at timestamptz NOT NULL
            );
            CREATE INDEX ON queue_messages (queue, visible_at);
        """)
    return pool


@pytest.mark.asyncio
async def test_messages_come_in_order_and_stay_in_their_queue(
    queue_pool: PostgresPool,
) -> None:
    queue, other = PostgresQueue(queue_pool, Work), PostgresQueue(queue_pool, OtherWork)
    await queue.push(Work(number=1))
    await queue.push(Work(number=2))

    assert await other.pop() is None
    first, second = await queue.pop(), await queue.pop()
    assert first is not None and second is not None
    assert [first.body, second.body] == [Work(number=1), Work(number=2)]
    assert await queue.pop() is None


@pytest.mark.asyncio
async def test_message_comes_again_until_it_is_acknowledged(
    queue_pool: PostgresPool,
) -> None:
    queue = ImpatientQueue(queue_pool)
    await queue.push(Work(number=1))
    first = await queue.pop()
    assert await queue.pop() is None

    await asyncio.sleep(0.25)
    again = await queue.pop()
    assert again is not None and again == first

    await queue.ack(again)
    await asyncio.sleep(0.25)
    assert await queue.pop() is None


@pytest.mark.asyncio
async def test_delayed_message_waits(queue_pool: PostgresPool) -> None:
    queue = PostgresQueue(queue_pool, Work)
    await queue.push(Work(number=1), delay=timedelta(milliseconds=200))

    assert await queue.pop() is None
    await asyncio.sleep(0.25)
    assert await queue.pop() is not None


@pytest.mark.asyncio
async def test_message_is_given_to_one_of_many(queue_pool: PostgresPool) -> None:
    queue = PostgresQueue(queue_pool, Work)
    for number in range(20):
        await queue.push(Work(number=number))

    popped = await asyncio.gather(*(queue.pop() for _ in range(20)))

    # Of calls at the same moment one may find every message locked.
    numbers = [message.body.number for message in popped if message is not None]
    while message := await queue.pop():
        numbers.append(message.body.number)
    assert sorted(numbers) == list(range(20))


@pytest.mark.asyncio
async def test_message_of_a_failed_transaction_is_never_seen(
    queue_pool: PostgresPool,
) -> None:
    queue = PostgresQueue(queue_pool, Work)

    with pytest.raises(OSError):
        async with queue_pool.transaction():
            await queue.push(Work(number=1))
            raise OSError

    assert await queue.pop() is None


@pytest.mark.asyncio
async def test_messages_nobody_reads_are_reported_once(
    queue_pool: PostgresPool, caplog: pytest.LogCaptureFixture
) -> None:
    # Of the version before the model was renamed: the app does not know it.
    before = PostgresQueue(queue_pool, OtherWork)
    await before.push(OtherWork(number=1))
    _queues_of_pools.clear()
    queue = PostgresQueue(queue_pool, Work, hidden_for=timedelta(minutes=1))

    await queue.pop()
    await queue.pop()

    assert caplog.text.count("1 messages wait in the queue 'other_works'") == 1


@pytest.mark.asyncio
async def test_queues_of_the_app_are_not_reported(
    queue_pool: PostgresPool, caplog: pytest.LogCaptureFixture
) -> None:
    queue, other = PostgresQueue(queue_pool, Work), PostgresQueue(queue_pool, OtherWork)
    await other.push(OtherWork(number=1))

    await queue.pop()

    assert caplog.text == ""


def test_queue_without_a_model_is_refused() -> None:
    with pytest.raises(TypeError, match="must name its model"):
        PostgresQueue(PostgresPool(PostgresConfig()))


@pytest.mark.asyncio
async def test_heartbeat_keeps_the_message_hidden(queue_pool: PostgresPool) -> None:
    queue = ImpatientQueue(queue_pool)
    await queue.push(Work(number=1))
    message = await queue.pop()
    assert message is not None
    for _ in range(4):
        await asyncio.sleep(0.1)
        await queue.heartbeat(message)
        assert await queue.pop() is None
    await asyncio.sleep(0.25)
    assert await queue.pop() == message
