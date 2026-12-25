import logging
from datetime import timedelta
from typing import cast
from uuid import uuid4
from weakref import WeakKeyDictionary

from pydantic import BaseModel

from templum.batteries.integrations.connections.postgres import PostgresPool
from templum.batteries.integrations.queues.base import BaseQueue
from templum.batteries.integrations.queues.schemas import Message
from templum.runtime.generic_model import generic_model
from templum.runtime.stored_name import stored_name

logger = logging.getLogger("templum.postgres")

_queues_of_pools: WeakKeyDictionary[PostgresPool, set[str]] = WeakKeyDictionary()


class PostgresQueue[T: BaseModel](BaseQueue[T]):
    """Messages in Postgres::

        PostgresQueue(pool, IndexDocument, hidden_for=timedelta(minutes=1))

    With rules of its own it is a class, created as ``IndexQueue(pool)``::

        class IndexQueue(PostgresQueue[IndexDocument]): ...

    The queue is named after the title of the model, ``index_documents``; two
    queues of one model would mix. After a rename the messages under the old
    name are read by nobody: the first ``pop`` warns about such queues.

    ``pop`` hides a message for ``hidden_for``: without an ``ack`` in that
    time, after an error or a crash, it comes again, so a message may be
    processed twice. Work longer than ``hidden_for`` calls ``heartbeat`` now
    and then.

    Pushed in ``pool.transaction()``, a message appears together with the data
    written there, or not at all.

    All queues share one table, created by a migration of the product::

        CREATE TABLE queue_messages (
            id uuid PRIMARY KEY,
            queue text NOT NULL,
            body jsonb NOT NULL,
            visible_at timestamptz NOT NULL
        );
        CREATE INDEX ON queue_messages (queue, visible_at);
    """

    hidden_for: timedelta = timedelta(minutes=5)

    def __init__(
        self,
        pool: PostgresPool,
        model: type[T] | None = None,
        hidden_for: timedelta | None = None,
    ) -> None:
        """``model`` is only for a queue without a class of its own."""
        self._pool = pool
        self._model = model or cast(type[T], generic_model(type(self), PostgresQueue))
        self._name = stored_name(self._model)
        if hidden_for is not None:
            self.hidden_for = hidden_for
        self._is_checked = False
        _queues_of_pools.setdefault(pool, set()).add(self._name)

    async def push(self, body: T, delay: timedelta = timedelta(0)) -> None:
        async with self._pool.connection() as connection:
            await connection.execute(
                """
                INSERT INTO queue_messages (id, queue, body, visible_at)
                VALUES ($1, $2, $3, now() + $4)
                """,
                uuid4(),
                self._name,
                body,
                delay,
            )

    async def pop(self) -> Message[T] | None:
        if not self._is_checked:
            self._is_checked = True
            await self._warn_about_unread_queues()
        async with self._pool.connection() as connection:
            row = await connection.fetchrow(
                """
                UPDATE queue_messages SET visible_at = now() + $2
                WHERE id = (
                    SELECT id FROM queue_messages
                    WHERE queue = $1 AND visible_at <= now()
                    ORDER BY visible_at LIMIT 1 FOR UPDATE SKIP LOCKED
                )
                RETURNING id, body
                """,
                self._name,
                self.hidden_for,
            )
        if row is None:
            return None
        return Message(id=row["id"], body=self._model.model_validate(row["body"]))

    async def heartbeat(self, message: Message[T]) -> None:
        async with self._pool.connection() as connection:
            await connection.execute(
                "UPDATE queue_messages SET visible_at = now() + $2 WHERE id = $1",
                message.id,
                self.hidden_for,
            )

    async def ack(self, message: Message[T]) -> None:
        async with self._pool.connection() as connection:
            await connection.execute(
                "DELETE FROM queue_messages WHERE id = $1", message.id
            )

    async def _warn_about_unread_queues(self) -> None:
        async with self._pool.connection() as connection:
            rows = await connection.fetch(
                """
                SELECT queue, count(*) AS messages FROM queue_messages
                WHERE queue <> ALL($1) AND visible_at <= now() GROUP BY queue
                """,
                list(_queues_of_pools[self._pool]),
            )
        for row in rows:
            logger.warning(
                "%s messages wait in the queue %r, which this app does not read:"
                " was its model renamed?",
                row["messages"],
                row["queue"],
            )
