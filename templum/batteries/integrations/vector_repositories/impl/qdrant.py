import asyncio
from collections.abc import AsyncIterator, Mapping, Sequence
from itertools import batched
from typing import Any, ClassVar, cast, get_origin
from uuid import UUID

from pydantic import BaseModel

from templum.batteries.integrations.connections.qdrant import QdrantClient
from templum.batteries.integrations.repositories.exceptions import (
    ItemAlreadyExists,
    ItemNotFound,
)
from templum.batteries.integrations.vector_repositories.base import BaseVectorRepository
from templum.batteries.integrations.vector_repositories.schemas import VectorMatch
from templum.runtime.extras import needs_extra
from templum.runtime.generic_model import generic_model
from templum.runtime.stored_name import stored_name

with needs_extra("qdrant", "qdrant_client"):
    from qdrant_client.http.exceptions import UnexpectedResponse
    from qdrant_client.models import (
        Distance,
        Filter,
        FilterSelector,
        HasIdCondition,
        PayloadSchemaType,
        PointIdsList,
        PointStruct,
        Record,
        ScoredPoint,
        SetPayload,
        SetPayloadOperation,
        SparseVector,
        SparseVectorParams,
        VectorParams,
    )


class QdrantRepository[T: BaseModel](BaseVectorRepository[T]):
    """The points of one collection: the fields ``id`` and ``vector`` of the
    model are those of the point, the rest is its payload::

        QdrantRepository(client, Document, vector_size=384)

    With searches of its own it is a class::

        class DocumentRepository(QdrantRepository[Document]):
            _INDEXES: ClassVar = {"language": PayloadSchemaType.KEYWORD}

            async def search_in(
                self, language: str, vector: list[float]
            ) -> list[VectorMatch[Document]]:
                same = MatchValue(value=language)
                where = Filter(must=[FieldCondition(key="language", match=same)])
                return await self._search(vector, 10, where)

    The collection is named after the title of the model, as a table is, and is
    made on first use. Models that must be searched apart (by tenant, by
    encoder) are kept in a ``part`` of their own, each a collection:
    ``documents``, ``documents_acme``.

    Qdrant has no transactions, and it normalizes dense vectors compared by
    cosine: keep the data itself elsewhere, and here what can be made of it
    again.
    """

    _INDEXES: ClassVar[Mapping[str, PayloadSchemaType]] = {}
    """The fields of the payload that items are filtered by."""
    _SPARSE_NAME: ClassVar[str] = "sparse"
    """Of a sparse vector: Qdrant wants one."""

    _WRITE_BATCH = 500
    _READ_BATCH = 2_000
    _CHANGE_BATCH = 100  # More changes at once outlast the wait for an answer.

    def __init__(
        self,
        client: QdrantClient,
        model: type[T] | None = None,
        *,
        vector_size: int | None = None,
        part: str = "",
    ) -> None:
        """``model`` is only for a repository without a class of its own;
        ``vector_size`` only for dense vectors."""
        self._client = client
        self._model = model or cast(
            type[T], generic_model(type(self), QdrantRepository)
        )
        _check_fields(self._model, vector_size)
        self._vector_size = vector_size
        self._name = "_".join(filter(None, [stored_name(self._model), part]))
        self._ready: set[str] = set()
        self._indexed: set[tuple[str, str]] = set()
        self._creating = asyncio.Lock()

    async def get(self, id: UUID, part: str = "") -> T | None:
        found = await self.get_many([id], part)
        return found[0] if found else None

    async def get_many(self, ids: list[UUID], part: str = "") -> list[T]:
        return await self._fetch(ids, part=part)

    async def get_page(
        self, limit: int = 100, offset: int = 0, part: str = ""
    ) -> list[T]:
        """In the order of ids. A far page is slow: to go over all of them there
        is ``_iterate``."""
        response = await self._client.async_client.query_points(
            await self._ensure(part), limit=limit, offset=offset, with_vectors=True
        )
        return [self._read(point) for point in response.points]

    async def create(self, item: T, part: str = "") -> None:
        """Of two created at once under one id, the last stays."""
        id = cast(Any, item).id
        if await self._exists(id, part):
            raise ItemAlreadyExists(f"{self._get_name(part)} {id}")
        await self.put_many([item], part)

    async def update(self, item: T, part: str = "") -> None:
        id = cast(Any, item).id
        if not await self._exists(id, part):
            raise ItemNotFound(f"{self._get_name(part)} {id}")
        await self.put_many([item], part)

    async def put_many(self, items: Sequence[T], part: str = "") -> None:
        name = await self._ensure(part)
        for batch in batched(items, self._WRITE_BATCH):
            points = [self._make_point(item) for item in batch]
            await self._client.async_client.upsert(name, points)

    async def delete(self, id: UUID, part: str = "") -> None:
        await self._client.async_client.delete(
            await self._ensure(part),
            points_selector=PointIdsList(points=[self._get_point_id(id)]),
        )

    async def search(
        self,
        vector: list[float] | dict[int, float],
        limit: int = 10,
        part: str = "",
    ) -> list[VectorMatch[T]]:
        return await self._search(vector, limit, part=part)

    async def drop(self, part: str = "") -> None:
        """Delete the whole collection."""
        name = self._get_name(part)
        if await self._client.async_client.collection_exists(name):
            await self._client.async_client.delete_collection(name)
        self._ready.discard(name)
        self._indexed = {pair for pair in self._indexed if pair[0] != name}

    # For subclasses to say how their items are kept.

    def _get_point_id(self, id: UUID) -> UUID | int:
        """An int, ``id.int``, takes less memory: for ids made of 64-bit keys."""
        return id

    def _get_vector_params(self, size: int) -> VectorParams:
        """How a dense vector is kept and compared."""
        return VectorParams(size=size, distance=Distance.COSINE)

    def _get_sparse_params(self) -> SparseVectorParams:
        return SparseVectorParams()

    # For the queries of subclasses. Without the vectors, or with some ``fields``
    # only, less is read; what is not read needs a default in the model.

    async def _search(
        self,
        vector: list[float] | dict[int, float],
        limit: int,
        where: Filter | None = None,
        *,
        fields: Sequence[str] | None = None,
        with_vectors: bool = True,
        part: str = "",
    ) -> list[VectorMatch[T]]:
        if not vector:
            return []
        is_sparse = isinstance(vector, dict)
        response = await self._client.async_client.query_points(
            await self._ensure(part),
            query=_make_sparse(vector) if isinstance(vector, dict) else vector,
            using=self._SPARSE_NAME if is_sparse else None,
            query_filter=where,
            limit=limit,
            with_payload=True if fields is None else [*fields],
            with_vectors=with_vectors,
        )
        return [
            VectorMatch(self._read(point), point.score) for point in response.points
        ]

    async def _fetch(
        self, ids: Sequence[UUID], *, with_vectors: bool = True, part: str = ""
    ) -> list[T]:
        name = await self._ensure(part)
        found: list[T] = []
        for batch in batched(ids, self._READ_BATCH):
            points = await self._client.async_client.retrieve(
                name,
                [self._get_point_id(id) for id in batch],
                with_vectors=with_vectors,
            )
            found += [self._read(point) for point in points]
        return found

    async def _iterate(
        self,
        where: Filter | None = None,
        *,
        fields: Sequence[str] | None = None,
        with_vectors: bool = True,
        limit: int = 1_000,
        part: str = "",
    ) -> AsyncIterator[list[T]]:
        """Every item, ``limit`` at a time."""
        name = await self._ensure(part)
        after = None
        while True:
            points, after = await self._client.async_client.scroll(
                name,
                scroll_filter=where,
                limit=limit,
                offset=after,
                with_payload=True if fields is None else [*fields],
                with_vectors=with_vectors,
            )
            if points:
                yield [self._read(point) for point in points]
            if after is None:
                return

    async def _find_missing(self, ids: Sequence[UUID], part: str = "") -> set[UUID]:
        """Of these ids, those with no item."""
        name = await self._ensure(part)
        missing = {self._get_point_id(id): id for id in ids}
        for batch in batched(list(missing), self._READ_BATCH):
            points = await self._client.async_client.retrieve(
                name, list(batch), with_payload=False
            )
            for point in points:
                id = point.id
                missing.pop(UUID(id) if isinstance(id, str) else cast(Any, id), None)
        return set(missing.values())

    async def _exists(self, id: UUID, part: str = "") -> bool:
        return not await self._find_missing([id], part)

    async def _count(self, where: Filter | None = None, part: str = "") -> int:
        counted = await self._client.async_client.count(
            await self._ensure(part), count_filter=where, exact=True
        )
        return counted.count

    async def _change(
        self, changes: Mapping[UUID, Mapping[str, Any]], part: str = ""
    ) -> None:
        """Set these fields of the payload, by the id of the item, and leave the
        rest and the vector. A missing item is passed over."""
        name = await self._ensure(part)
        for batch in batched(changes.items(), self._CHANGE_BATCH):
            operations = []
            for id, fields in batch:
                # Named by ``points``, a missing one is an error.
                same = HasIdCondition(has_id=[self._get_point_id(id)])
                change = SetPayload(payload=dict(fields), filter=Filter(must=[same]))
                operations.append(SetPayloadOperation(set_payload=change))
            await self._client.async_client.batch_update_points(name, operations)

    async def _delete_where(self, where: Filter, part: str = "") -> None:
        await self._client.async_client.delete(
            await self._ensure(part), points_selector=FilterSelector(filter=where)
        )

    async def _ensure(self, part: str = "") -> str:
        """The name of the collection, made if there is none yet."""
        name = self._get_name(part)
        if name in self._ready:
            return name
        async with self._creating:
            if name not in self._ready:
                await self._create(name)
                self._ready.add(name)
        return name

    async def _ensure_index(
        self, name: str, field: str, type: PayloadSchemaType
    ) -> None:
        """For a field known only as the app runs; the others are ``_INDEXES``."""
        if (name, field) not in self._indexed:
            await self._client.async_client.create_payload_index(name, field, type)
            self._indexed.add((name, field))

    async def _create(self, name: str) -> None:
        client = self._client.async_client
        if not await client.collection_exists(name):
            try:
                if self._vector_size is None:
                    await client.create_collection(
                        name,
                        vectors_config={},
                        sparse_vectors_config={
                            self._SPARSE_NAME: self._get_sparse_params()
                        },
                    )
                else:
                    await client.create_collection(
                        name, vectors_config=self._get_vector_params(self._vector_size)
                    )
            except UnexpectedResponse:
                # Another process may have just created it.
                if not await client.collection_exists(name):
                    raise
        for field, type in self._INDEXES.items():
            await self._ensure_index(name, field, type)

    def _get_name(self, part: str) -> str:
        return self._client.prefix + "_".join(filter(None, [self._name, part]))

    def _make_point(self, item: T) -> PointStruct:
        given = cast(Any, item).vector
        vector: list[float] | dict[str, SparseVector] = given
        if self._vector_size is None:
            # With no dimensions at all the item is kept but never found.
            vector = {self._SPARSE_NAME: _make_sparse(given)} if given else {}
        return PointStruct(
            id=self._get_point_id(cast(Any, item).id),
            vector=cast(Any, vector),
            payload=item.model_dump(mode="json", exclude={"id", "vector"}),
        )

    def _read(self, point: Record | ScoredPoint) -> T:
        id = UUID(int=point.id) if isinstance(point.id, int) else point.id
        values = {"id": id, **(point.payload or {})}
        if self._vector_size is not None:
            if point.vector is not None:
                values["vector"] = point.vector
        elif isinstance(point.vector, dict):
            sparse = point.vector.get(self._SPARSE_NAME)
            values["vector"] = (
                dict(zip(sparse.indices, sparse.values, strict=True))
                if isinstance(sparse, SparseVector)
                else {}
            )
        return self._model.model_validate(values)


def _check_fields(model: type[BaseModel], vector_size: int | None) -> None:
    for name in ("id", "vector"):
        if name not in model.model_fields:
            raise TypeError(f"{model.__name__} has no field {name}")
    is_sparse = get_origin(model.model_fields["vector"].annotation) is dict
    if is_sparse != (vector_size is None):
        wanted = "has sparse vectors, which take no" if is_sparse else "needs a"
        raise TypeError(f"{model.__name__} {wanted} vector_size")


def _make_sparse(vector: Mapping[int, float]) -> SparseVector:
    return SparseVector(indices=list(vector), values=list(vector.values()))
