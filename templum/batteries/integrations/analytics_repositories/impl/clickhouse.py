from collections.abc import Sequence
from datetime import datetime
from enum import Enum
from typing import Any, cast

from pydantic import BaseModel

from templum.batteries.integrations.analytics_repositories.base import (
    BaseAnalyticsRepository,
)
from templum.batteries.integrations.connections.clickhouse import ClickHouseClient
from templum.runtime.generic_model import generic_model
from templum.runtime.stored_name import stored_name


class ClickHouseRepository[T: BaseModel](BaseAnalyticsRepository[T]):
    """The rows of one table, a column per field of the model. Reports are
    methods of a class of one's own; values go into a query only as
    ``{name:Type}``::

        class ModelCallRepository(ClickHouseRepository[ModelCall]):
            _TOKENS_BY_DAY: Final = '''
                SELECT toDate(called_at) AS day, sum(tokens) AS tokens
                FROM model_calls WHERE called_at >= {since:DateTime}
                GROUP BY day ORDER BY day
            '''

            async def count_tokens_by_day(self, since: datetime) -> list[TokensOfDay]:
                return await self._fetch_as(
                    TokensOfDay, self._TOKENS_BY_DAY, since=since
                )

    The table is named after the title of the model, as in Postgres, and is
    created by a migration of the product: by what it is sorted and parted is
    chosen for its reports::

        CREATE TABLE model_calls (
            called_at DateTime64(3, 'UTC'),
            model LowCardinality(String),
            tokens UInt32
        ) ENGINE = MergeTree PARTITION BY toYYYYMM(called_at)
        ORDER BY (model, called_at)

    ClickHouse takes no part in transactions of Postgres. What must not be lost
    goes to a queue in the transaction first, and its reader adds it here.
    """

    def __init__(self, client: ClickHouseClient, model: type[T] | None = None) -> None:
        """``model`` is only for a repository without a class of its own."""
        self._client = client
        self._model = model or cast(
            type[T], generic_model(type(self), ClickHouseRepository)
        )
        self._table = stored_name(self._model)
        self._fields = list(self._model.model_fields)

    async def add_many(self, items: Sequence[T]) -> None:
        if not items:
            return
        rows = [
            [_get_column_value(item, field) for field in self._fields] for item in items
        ]
        await self._client.async_client.insert(
            self._table, rows, column_names=self._fields
        )

    async def _fetch(self, sql: str, /, **values: object) -> list[T]:
        return await self._fetch_as(self._model, sql, **values)

    async def _fetch_as[R: BaseModel](
        self, model: type[R], sql: str, /, **values: object
    ) -> list[R]:
        """The rows of a report: a column for each field of its model."""
        for name, value in values.items():
            _check_zone(name, value)
        found = await self._client.async_client.query(sql, parameters=values)
        return [model.model_validate(row) for row in found.named_results()]


def _get_column_value(item: BaseModel, name: str) -> Any:
    value = getattr(item, name)
    _check_zone(name, value)
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return value.value if isinstance(value, Enum) else value


def _check_zone(name: str, value: object) -> None:
    """Without a zone it would be taken for the time of this machine."""
    if isinstance(value, datetime) and value.tzinfo is None:
        raise ValueError(f"{name} has no time zone: {value}")
