from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from datetime import datetime
from uuid import uuid4

import pytest
from pydantic import BaseModel

from templum import (
    Author,
    BaseEntityHandler,
    DomainEntity,
    EntityHandler,
    Progress,
    RunContext,
    StreamingEntityHandler,
)


class Claim(DomainEntity):
    claim_id: str
    patient_name: str


class ClaimChecked(BaseModel):
    claim_id: str


class CheckNewClaim(EntityHandler[Claim, ClaimChecked], on_created=True):
    async def run(self, entity_snapshot: Claim, context: RunContext) -> ClaimChecked:
        with context.progress.step("check", "Check the claim"):
            return ClaimChecked(claim_id=entity_snapshot.claim_id)


class SyncPatientName(EntityHandler[Claim, None], on_updated=(Claim.patient_name,)):
    async def run(self, entity_snapshot: Claim, context: RunContext) -> None:
        return None


class SummaryLine(BaseModel):
    text: str


class StreamClaimSummary(StreamingEntityHandler[Claim, SummaryLine], on_deleted=True):
    async def run(
        self, entity_snapshot: Claim, context: RunContext
    ) -> AsyncIterator[SummaryLine]:
        yield SummaryLine(text=entity_snapshot.claim_id)
        yield SummaryLine(text=entity_snapshot.patient_name)


class RecordingProgress(Progress):
    def __init__(self) -> None:
        self.steps: list[str] = []

    @contextmanager
    def step(
        self, name: str, description: str, payload: BaseModel | None = None
    ) -> Iterator[None]:
        self.steps.append(name)
        yield


class FakeRunContext(RunContext):
    def __init__(self, progress: Progress) -> None:
        self.run_id = uuid4()
        self.author = Author.of_run(self.run_id, "test")
        self.progress = progress

    @property
    def cancel_requested(self) -> bool:
        return False

    async def sleep_until(self, moment: datetime) -> None:
        return None


@pytest.fixture
def claim() -> Claim:
    return Claim(claim_id="c-1", patient_name="Ann")


@pytest.mark.parametrize(
    "handler", [CheckNewClaim, SyncPatientName, StreamClaimSummary]
)
def test_entity_type_comes_from_the_generic(
    handler: type[BaseEntityHandler[Claim]],
) -> None:
    assert handler.entity_type is Claim


def test_subscription_comes_from_class_arguments() -> None:
    assert (CheckNewClaim.on_created, CheckNewClaim.on_updated) == (True, False)
    assert SyncPatientName.on_updated == ("patient_name",)
    assert StreamClaimSummary.on_deleted is True


@pytest.mark.asyncio
async def test_handler_returns_result_and_records_steps(claim: Claim) -> None:
    progress = RecordingProgress()

    result = await CheckNewClaim().run(claim, FakeRunContext(progress))

    assert result == ClaimChecked(claim_id="c-1")
    assert progress.steps == ["check"]


@pytest.mark.asyncio
async def test_streaming_handler_yields_chunks(claim: Claim) -> None:
    chunks = [
        chunk
        async for chunk in StreamClaimSummary().run(
            claim, FakeRunContext(RecordingProgress())
        )
    ]

    assert chunks == [SummaryLine(text="c-1"), SummaryLine(text="Ann")]
