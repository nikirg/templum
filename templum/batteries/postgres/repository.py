from enum import Enum
from typing import Any, ClassVar, get_args, get_origin
from uuid import UUID

from pydantic import BaseModel

from templum.batteries.postgres.pool import PostgresPool
from templum.runtime.repositories.base import BaseRepository
from templum.runtime.repositories.errors import ItemNotFound


class PostgresRepository[T: BaseModel](BaseRepository[T]):
    """The rows of one table: a column per field of the model, ``id`` among
    them; nested models and dicts are ``jsonb`` columns::

        class DocumentRepository(PostgresRepository[Document]):
            table = "documents"

            async def list_by_user(self, user_id: UUID) -> list[Document]:
                return await self._fetch(
                    "SELECT * FROM documents WHERE created_by = $1", user_id
                )
    """

    table: ClassVar[str]
    _model: type[T]

    def __init_subclass__(cls) -> None:
        super().__init_subclass__()
        for base in cls.__dict__.get("__orig_bases__", ()):
            if get_origin(base) is PostgresRepository:
                [cls._model] = get_args(base)
        model = getattr(cls, "_model", None)
        if not (isinstance(model, type) and issubclass(model, BaseModel)):
            raise TypeError(
                f"{cls.__name__} must name its model: PostgresRepository[Model]"
            )
        if "id" not in model.model_fields:
            raise TypeError(f"{cls.__name__}: {model.__name__} has no field id")
        if not hasattr(cls, "table"):
            raise TypeError(f"{cls.__name__} must name its table")

    def __init__(self, pool: PostgresPool) -> None:
        self._pool = pool

    async def get(self, id: UUID) -> T | None:
        found = await self.get_many([id])
        return found[0] if found else None

    async def get_many(self, ids: list[UUID]) -> list[T]:
        return await self._fetch(
            f'SELECT * FROM "{self.table}" WHERE id = ANY($1)', ids
        )

    async def get_page(self, limit: int = 100, offset: int = 0) -> list[T]:
        """In the order of ids; another order is a method of the product."""
        return await self._fetch(
            f'SELECT * FROM "{self.table}" ORDER BY id LIMIT $1 OFFSET $2',
            limit,
            offset,
        )

    async def create(self, item: T) -> None:
        names = list(self._model.model_fields)
        columns = ", ".join(f'"{name}"' for name in names)
        places = ", ".join(f"${number}" for number in range(1, len(names) + 1))
        await self._execute(
            f'INSERT INTO "{self.table}" ({columns}) VALUES ({places})',
            *(_column_value(item, name) for name in names),
        )

    async def update(self, item: T) -> None:
        names = list(self._model.model_fields)
        changes = ", ".join(
            f'"{name}" = ${number}' for number, name in enumerate(names, start=1)
        )
        id_place = names.index("id") + 1
        status = await self._execute(
            f'UPDATE "{self.table}" SET {changes} WHERE id = ${id_place}',
            *(_column_value(item, name) for name in names),
        )
        if status == "UPDATE 0":
            raise ItemNotFound(f"{self.table} {_column_value(item, 'id')}")

    async def delete(self, id: UUID) -> None:
        await self._execute(f'DELETE FROM "{self.table}" WHERE id = $1', id)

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
        """Returns the status Postgres gives, such as ``UPDATE 1``."""
        async with self._pool.connection() as connection:
            return await connection.execute(sql, *args)


def _column_value(item: BaseModel, name: str) -> Any:
    value = getattr(item, name)
    return value.value if isinstance(value, Enum) else value
