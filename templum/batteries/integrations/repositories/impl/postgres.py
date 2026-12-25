from enum import Enum
from typing import Any, Final, cast
from uuid import UUID

from pydantic import BaseModel

from templum.batteries.integrations.connections.postgres import PostgresPool
from templum.batteries.integrations.repositories.base import BaseRepository
from templum.batteries.integrations.repositories.exceptions import (
    ItemAlreadyExists,
    ItemNotFound,
)
from templum.runtime.extras import needs_extra
from templum.runtime.generic_model import generic_model
from templum.runtime.stored_name import stored_name

with needs_extra("postgres", "asyncpg"):
    import asyncpg


class PostgresRepository[T: BaseModel](BaseRepository[T]):
    """The rows of one table: a column per field of the model, ``id`` among
    them; nested models and dicts are ``jsonb`` columns::

        PostgresRepository(pool, Document)

    With queries of its own it is a class, created as
    ``DocumentRepository(pool)``::

        class DocumentRepository(PostgresRepository[Document]):
            async def list_by_user(self, user_id: UUID) -> list[Document]:
                return await self._fetch(
                    "SELECT * FROM documents WHERE created_by = $1", user_id
                )

    The table is always named after the title of the model, which pydantic
    makes the name of the class unless ``ConfigDict(title=...)`` says another:
    ``Document`` → ``documents``, ``UserToken`` → ``user_tokens``, ``Category``
    → ``categories``, ``Analysis`` → ``analyses``.
    """

    # Only names go into the braces, those of the table and its columns: they
    # come from the code of the model and are checked. Values are always $1, $2.
    _SELECT_MANY: Final = 'SELECT * FROM "{table}" WHERE id = ANY($1)'
    _SELECT_PAGE: Final = 'SELECT * FROM "{table}" ORDER BY id LIMIT $1 OFFSET $2'
    _INSERT: Final = 'INSERT INTO "{table}" ({columns}) VALUES ({places})'
    _UPDATE: Final = 'UPDATE "{table}" SET {changes} WHERE id = $1'
    _DELETE: Final = 'DELETE FROM "{table}" WHERE id = $1'

    _model: type[T]

    def __init_subclass__(cls) -> None:
        super().__init_subclass__()
        if isinstance(cls.__dict__.get("table"), str):
            raise TypeError(
                f"{cls.__name__}: the table is named after the model, remove `table`"
            )
        if cls.__type_params__:
            return  # Generic itself: its subclass or __init__ names the model.
        cls._model = cast(type[T], generic_model(cls, PostgresRepository))
        _check_fields(cls._model)

    def __init__(self, pool: PostgresPool, model: type[T] | None = None) -> None:
        """``model`` is only for a repository without a class of its own."""
        if model is not None:
            _check_fields(model)
            self._model = model
        elif not hasattr(self, "_model"):
            raise TypeError("name the model: PostgresRepository(pool, Model)")
        self._pool = pool
        self._table = stored_name(self._model)
        self._fields = list(self._model.model_fields)

    async def get(self, id: UUID) -> T | None:
        found = await self.get_many([id])
        return found[0] if found else None

    async def get_many(self, ids: list[UUID]) -> list[T]:
        sql = self._SELECT_MANY.format(table=self._table)
        return await self._fetch(sql, ids)

    async def get_page(self, limit: int = 100, offset: int = 0) -> list[T]:
        """In the order of ids; another order is a method of the product."""
        sql = self._SELECT_PAGE.format(table=self._table)
        return await self._fetch(sql, limit, offset)

    async def create(self, item: T) -> None:
        columns = ", ".join(f'"{field}"' for field in self._fields)
        places = ", ".join(f"${number}" for number, _ in enumerate(self._fields, 1))
        sql = self._INSERT.format(table=self._table, columns=columns, places=places)
        await self._execute(sql, *self._get_values(item))

    async def update(self, item: T) -> None:
        # $1 is the id, so the fields start from $2.
        changes = ", ".join(
            f'"{field}" = ${number}' for number, field in enumerate(self._fields, 2)
        )
        sql = self._UPDATE.format(table=self._table, changes=changes)
        id = _column_value(item, "id")
        status = await self._execute(sql, id, *self._get_values(item))
        if status == "UPDATE 0":
            raise ItemNotFound(f"{self._table} {id}")

    async def delete(self, id: UUID) -> None:
        sql = self._DELETE.format(table=self._table)
        await self._execute(sql, id)

    def _get_values(self, item: T) -> list[Any]:
        return [_column_value(item, field) for field in self._fields]

    async def _fetch(self, sql: str, *args: object) -> list[T]:
        return await self._fetch_as(self._model, sql, *args)

    async def _fetch_as[R: BaseModel](
        self, model: type[R], sql: str, *args: object
    ) -> list[R]:
        """For queries that return something else than rows of the table, such
        as joins."""
        async with self._pool.connection() as connection:
            rows = await connection.fetch(sql, *args)
        return [model.model_validate(dict(row)) for row in rows]

    async def _execute(self, sql: str, *args: object) -> str:
        """Returns the status Postgres gives, such as ``UPDATE 1``. Raises
        ``ItemAlreadyExists`` for a broken unique constraint; Postgres then
        refuses the rest of the transaction, so catch it outside of it."""
        try:
            async with self._pool.connection() as connection:
                return await connection.execute(sql, *args)
        except asyncpg.UniqueViolationError as error:
            raise ItemAlreadyExists(str(error)) from error


def _check_fields(model: type[BaseModel]) -> None:
    if "id" not in model.model_fields:
        raise TypeError(f"{model.__name__} has no field id")
    for field in model.model_fields:
        if not field.isidentifier():
            raise TypeError(f"{model.__name__}: {field!r} cannot name a column")


def _column_value(item: BaseModel, name: str) -> Any:
    value = getattr(item, name)
    return value.value if isinstance(value, Enum) else value
