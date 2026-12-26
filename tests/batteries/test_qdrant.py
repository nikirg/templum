import asyncio
from collections.abc import AsyncIterator
from typing import ClassVar
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from pydantic import BaseModel, ConfigDict, Field
from qdrant_client.http.exceptions import ResponseHandlingException
from qdrant_client.models import (
    FieldCondition,
    Filter,
    MatchValue,
    PayloadSchemaType,
)

from templum import ItemAlreadyExists, ItemNotFound
from templum.batteries.integrations.connections.qdrant import QdrantClient, QdrantConfig
from templum.batteries.integrations.vector_repositories.impl.qdrant import (
    QdrantRepository,
)


class Note(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    vector: list[float] = []
    text: str
    language: str = "en"


class Page(BaseModel):
    model_config = ConfigDict(title="web page")

    id: UUID = Field(default_factory=uuid4)
    vector: dict[int, float] = {}
    path: str


class NoteRepository(QdrantRepository[Note]):
    _INDEXES: ClassVar = {"language": PayloadSchemaType.KEYWORD}

    async def search_in(self, language: str, vector: list[float]) -> list[str]:
        found = await self._search(vector, 10, _is(language), with_vectors=False)
        return [match.item.text for match in found]

    async def translate(self, id: UUID, language: str) -> None:
        await self._change({id: {"language": language}, uuid4(): {"language": "x"}})

    async def count(self, language: str | None = None) -> int:
        return await self._count(None if language is None else _is(language))

    async def list_all(self) -> list[Note]:
        return [note async for notes in self._iterate(limit=2) for note in notes]

    async def forget(self, language: str) -> None:
        await self._delete_where(_is(language))


class KeyedRepository(QdrantRepository[Note]):
    def _get_point_id(self, id: UUID) -> int:
        return id.int


def _is(language: str) -> Filter:
    match = MatchValue(value=language)
    return Filter(must=[FieldCondition(key="language", match=match)])


@pytest_asyncio.fixture
async def client(qdrant_url: str) -> AsyncIterator[QdrantClient]:
    prefix = f"test_{uuid4().hex}_"
    client = QdrantClient(QdrantConfig(URL=qdrant_url, PREFIX=prefix))
    await client.init()
    try:
        yield client
        listed = await client.async_client.get_collections()
        for collection in listed.collections:
            if collection.name.startswith(prefix):
                await client.async_client.delete_collection(collection.name)
    finally:
        await client.dispose()


@pytest.mark.asyncio
async def test_it_is_a_repository(client: QdrantClient) -> None:
    notes = QdrantRepository(client, Note, vector_size=2)
    note, other = Note(text="a", vector=[1, 0]), Note(text="b", vector=[0, 1])

    await notes.create(note)
    await notes.create(other)
    with pytest.raises(ItemAlreadyExists):
        await notes.create(note)
    note.text = "c"
    await notes.update(note)
    with pytest.raises(ItemNotFound):
        await notes.update(Note(text="d", vector=[1, 0]))

    assert await notes.get(note.id) == note
    pages = [await notes.get_page(1, 0), await notes.get_page(1, 1)]
    assert [page[0].id for page in pages] == sorted([note.id, other.id])
    await notes.delete(other.id)
    await notes.delete(other.id)
    assert await notes.get_many([other.id, note.id]) == [note]
    assert await client.async_client.collection_exists(f"{client.prefix}notes")


@pytest.mark.asyncio
async def test_the_closest_are_found_first(client: QdrantClient) -> None:
    notes = QdrantRepository(client, Note, vector_size=2)
    near, far = Note(text="near", vector=[1, 0]), Note(text="far", vector=[0, 1])
    await notes.put_many([far, near])

    found = await notes.search([1, 0])

    assert [match.item for match in found] == [near, far]
    assert found[0].score == pytest.approx(1)
    assert len(await notes.search([1, 0], limit=1)) == 1


@pytest.mark.asyncio
async def test_own_queries_are_over_the_payload(client: QdrantClient) -> None:
    notes = NoteRepository(client, vector_size=2)
    near = Note(text="near", vector=[1, 0])
    far = Note(text="far", vector=[0, 1])
    foreign = Note(text="foreign", vector=[1, 0])
    await notes.put_many([near, far, foreign])

    await notes.translate(foreign.id, "de")

    assert await notes.search_in("en", [1, 0]) == ["near", "far"]
    assert await notes.search_in("de", [1, 0]) == ["foreign"]
    assert (await notes.count(), await notes.count("de")) == (3, 1)
    listed = {note.text for note in await notes.list_all()}
    assert listed == {"near", "far", "foreign"}
    await notes.forget("en")
    assert await notes.count() == 1


@pytest.mark.asyncio
async def test_sparse_vectors_in_parts_of_their_own(client: QdrantClient) -> None:
    pages = QdrantRepository(client, Page)
    one, two = Page(path="/1", vector={7: 1.0}), Page(path="/2", vector={7: 2.0})
    silent = Page(path="/silent")
    await pages.put_many([one], "one")
    await pages.put_many([two, silent], "two")

    assert [m.item for m in await pages.search({7: 1.0}, part="one")] == [one]
    assert [m.item for m in await pages.search({7: 1.0}, part="two")] == [two]
    assert await pages.search({}, part="two") == []
    assert await pages.get(silent.id, "two") == silent
    await pages.drop("one")
    assert await pages.search({7: 1.0}, part="one") == []  # Made anew, empty.
    assert await client.async_client.collection_exists(f"{client.prefix}web_pages_two")


@pytest.mark.asyncio
async def test_ids_may_be_kept_as_numbers(client: QdrantClient) -> None:
    notes = KeyedRepository(client, vector_size=2)
    note = Note(id=UUID(int=2**63 + 1), text="a", vector=[1, 0])

    await notes.create(note)

    assert await notes.get(note.id) == note
    with pytest.raises(ItemAlreadyExists):
        await notes.create(note)


@pytest.mark.asyncio
async def test_a_collection_is_made_once_by_many_at_once(client: QdrantClient) -> None:
    one = NoteRepository(client, vector_size=2)
    two = NoteRepository(client, vector_size=2)
    puts = [
        notes.put_many([Note(text="a", vector=[1, 0])])
        for notes in (one, two)
        for _ in range(5)
    ]

    await asyncio.gather(*puts)

    assert await one.count() == 10


def test_the_vector_is_a_field_of_the_model() -> None:
    client = QdrantClient(QdrantConfig())

    class Plain(BaseModel):
        id: UUID

    with pytest.raises(TypeError, match="Plain has no field vector"):
        QdrantRepository(client, Plain)
    with pytest.raises(TypeError, match="Note needs a vector_size"):
        QdrantRepository(client, Note)


def test_a_client_that_is_not_registered_says_so() -> None:
    with pytest.raises(RuntimeError, match="register it in the setup"):
        _ = QdrantClient(QdrantConfig()).async_client


@pytest.mark.asyncio
async def test_a_slow_answer_is_waited_for_as_long_as_the_config_says(
    qdrant_url: str,
) -> None:
    server = qdrant_url.rpartition("//")[2]
    host, _, port = server.partition(":")
    delays = [0.0]

    async def pass_on(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        to_server = await asyncio.open_connection(host, int(port))
        try:
            while request := await reader.read(65536):
                to_server[1].write(request)
                answer = await to_server[0].read(65536)
                await asyncio.sleep(delays[0])
                writer.write(answer)
        finally:
            writer.close()
            to_server[1].close()

    async with await asyncio.start_server(pass_on, "127.0.0.1", 0) as proxy:
        url = f"http://127.0.0.1:{proxy.sockets[0].getsockname()[1]}"
        hasty = QdrantClient(QdrantConfig(URL=url, TIMEOUT=1))
        patient = QdrantClient(QdrantConfig(URL=url, TIMEOUT=10))
        await hasty.init()
        await patient.init()
        delays[0] = 1.5
        try:
            with pytest.raises(ResponseHandlingException):
                await hasty.async_client.get_collections()
            await patient.async_client.get_collections()
        finally:
            await hasty.dispose()
            await patient.dispose()
