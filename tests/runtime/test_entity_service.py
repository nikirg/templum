from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any, cast

import pytest
import pytest_asyncio
from pydantic import BaseModel

from templum import (
    Author,
    DomainEntity,
    EntityHandler,
    EntityNotFound,
    EntityService,
    MemoryDatabase,
    MemoryRunOutputStore,
    Repository,
    RunContext,
    RunService,
    TransactionalEntityHandler,
    WriteRejected,
)

USER = Author(user_id="u-1")


class Claim(DomainEntity):
    number: str
    status: str = "new"


class Note(DomainEntity):
    text: str


class StatusChange(BaseModel):
    status: str


class RejectEmptyNumber(TransactionalEntityHandler[Claim, None], on_created=True):
    async def run(self, entity_snapshot: Claim, context: RunContext) -> None:
        if not entity_snapshot.number:
            raise WriteRejected("the number is empty")


class CheckClaim(EntityHandler[Claim, None], on_created=True):
    """Takes its own entity's service, which exists before the handler."""

    def __init__(self, claims: EntityService[Claim]) -> None:
        self.claims = claims

    async def run(self, entity_snapshot: Claim, context: RunContext) -> None:
        await self.claims.update_fields(
            entity_snapshot.id, StatusChange(status="checked"), context.author
        )


class WatchNote(EntityHandler[Note, None], on_created=True):
    async def run(self, entity_snapshot: Note, context: RunContext) -> None:
        pass


@pytest.fixture
def database() -> MemoryDatabase:
    return MemoryDatabase()


@pytest_asyncio.fixture
async def run_service(database: MemoryDatabase) -> AsyncIterator[RunService]:
    service = RunService(
        database,
        MemoryRunOutputStore(),
        poll_interval=timedelta(milliseconds=10),
    )
    yield service
    await service.stop()


@pytest.fixture
def claims(database: MemoryDatabase, run_service: RunService) -> EntityService[Claim]:
    return EntityService(Repository(Claim, database, run_service))


@pytest.mark.asyncio
async def test_handlers_registered_after_the_service_run_on_its_writes(
    run_service: RunService, claims: EntityService[Claim]
) -> None:
    claims.register_handlers(
        transactional_handler=RejectEmptyNumber(),
        background_handler=CheckClaim(claims),
    )

    written = await claims.create(Claim(number="c-1"), USER)
    await run_service.run_until_queue_empty()

    assert [run.handler_class for run in written.runs] == [
        "RejectEmptyNumber",
        "CheckClaim",
    ]
    assert (await claims.get_existing(written.item.id)).status == "checked"
    with pytest.raises(WriteRejected):
        await claims.create(Claim(number=""), USER)
    assert len(await claims.find()) == 1


@pytest.mark.asyncio
async def test_handlers_are_registered_once(claims: EntityService[Claim]) -> None:
    claims.register_handlers(transactional_handler=RejectEmptyNumber())

    with pytest.raises(ValueError, match="registered"):
        claims.register_handlers(background_handler=CheckClaim(claims))


def test_handler_of_another_entity_or_kind_is_refused(
    claims: EntityService[Claim],
) -> None:
    with pytest.raises(TypeError, match="handles Note"):
        claims.register_handlers(
            background_handler=cast(Any, WatchNote()),
        )
    with pytest.raises(TypeError, match="is not a TransactionalEntityHandler"):
        claims.register_handlers(transactional_handler=cast(Any, CheckClaim(claims)))


@pytest.mark.asyncio
async def test_update_fields_of_a_missing_entity(
    claims: EntityService[Claim],
) -> None:
    claim = Claim(number="c-1")

    with pytest.raises(EntityNotFound):
        await claims.update_fields(claim.id, {"status": "x"}, USER)


@pytest.mark.asyncio
async def test_entity_without_handlers_is_written_without_runs(
    claims: EntityService[Claim],
) -> None:
    written = await claims.create(Claim(number="c-1"), USER)

    assert written.runs == []
