from uuid import UUID, uuid4

import pytest

from templum import (
    AnyOf,
    Author,
    DomainEntity,
    EntityService,
    Has,
    MemoryDatabase,
    MemoryRunOutputStore,
    OwnedBy,
    Ref,
    ReferenceViolation,
    Refs,
    Repository,
    RunService,
)
from templum.runtime.entities.references import references_of, row_references
from templum.runtime.storage.base import RowReference

USER = Author(user_id="u-1")


class Payer(DomainEntity):
    name: str


class Claim(DomainEntity):
    payer_id: Ref[Payer]
    status: str = "new"


class Note(DomainEntity):
    claim_id: OwnedBy[Claim]
    text: str


class Batch(DomainEntity):
    claim_ids: Refs[Claim] = ()
    reviewer_id: Ref[Payer] | None = None


def services() -> tuple[
    EntityService[Payer],
    EntityService[Claim],
    EntityService[Note],
    EntityService[Batch],
]:
    database = MemoryDatabase()
    runs = RunService(database, MemoryRunOutputStore())
    return (
        EntityService(Repository(Payer, database, runs)),
        EntityService(Repository(Claim, database, runs)),
        EntityService(Repository(Note, database, runs)),
        EntityService(Repository(Batch, database, runs)),
    )


def test_references_are_read_from_the_fields() -> None:
    assert [(r.field, r.target, r.owned, r.many) for r in references_of(Batch)] == [
        ("claim_ids", Claim, False, True),
        ("reviewer_id", Payer, False, False),
    ]
    assert row_references(Note) == [RowReference("claim_id", "claim", cascade=True)]
    assert row_references(Batch) == [RowReference("reviewer_id", "payer")]


@pytest.mark.asyncio
async def test_a_reference_must_name_an_entity_that_exists() -> None:
    _, claims, _, _ = services()

    with pytest.raises(ReferenceViolation):
        await claims.create(Claim(payer_id=uuid4()), USER)

    assert await claims.find() == []


@pytest.mark.asyncio
async def test_a_child_may_be_written_before_its_parent_in_one_transaction() -> None:
    payers, claims, _, _ = services()
    payer = Payer(name="Acme")

    async with claims.transaction():
        await claims.create(Claim(payer_id=payer.id), USER)
        await payers.create(payer, USER)

    assert len(await claims.find({"payer_id": payer.id})) == 1


@pytest.mark.asyncio
async def test_an_entity_still_referenced_is_not_deleted() -> None:
    payers, claims, _, _ = services()
    payer = (await payers.create(Payer(name="Acme"), USER)).item
    await claims.create(Claim(payer_id=payer.id), USER)

    with pytest.raises(ReferenceViolation):
        await payers.delete(payer.id, USER)

    assert await payers.get(payer.id) is not None


@pytest.mark.asyncio
async def test_what_an_entity_owns_goes_with_it() -> None:
    payers, claims, notes, _ = services()
    payer = (await payers.create(Payer(name="Acme"), USER)).item
    claim = (await claims.create(Claim(payer_id=payer.id), USER)).item
    for text in ("one", "two"):
        await notes.create(Note(claim_id=claim.id, text=text), USER)

    await claims.delete(claim.id, USER)

    assert await notes.count() == 0
    await payers.delete(payer.id, USER)


@pytest.mark.asyncio
async def test_an_optional_reference_may_be_empty_and_a_list_is_not_enforced() -> None:
    _, _, _, batches = services()

    made = await batches.create(Batch(claim_ids=(uuid4(),)), USER)

    assert made.item.reviewer_id is None


@pytest.mark.asyncio
async def test_counts_and_matches_are_made_by_the_database() -> None:
    payers, claims, _, batches = services()
    payer = (await payers.create(Payer(name="Acme"), USER)).item
    made = [
        (await claims.create(Claim(payer_id=payer.id, status=status), USER)).item
        for status in ("new", "new", "paid")
    ]
    await batches.create(Batch(claim_ids=(made[0].id, made[2].id)), USER)

    assert await claims.count() == 3
    assert await claims.count({"status": "new"}) == 2
    assert await claims.count_by("status") == {"new": 2, "paid": 1}
    assert await claims.count_by("status", {"status": AnyOf(["paid"])}) == {"paid": 1}
    found = await claims.find({"id": AnyOf([made[0].id, made[2].id])})
    assert {c.id for c in found} == {made[0].id, made[2].id}
    assert await batches.count({"claim_ids": Has(made[2].id)}) == 1
    assert await batches.count({"claim_ids": Has(made[1].id)}) == 0


def test_a_reference_is_a_uuid_to_pydantic() -> None:
    claim = Claim.model_validate({"payer_id": "00000000-0000-0000-0000-000000000001"})

    assert isinstance(claim.payer_id, UUID)
