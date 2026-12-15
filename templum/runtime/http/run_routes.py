from datetime import timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends

from templum.runtime.http.dependencies import (
    CurrentPrincipal,
    DependencyInjector,
    current_principal,
)
from templum.runtime.runs.run import FINISHED_RUN_STATUSES, Run
from templum.runtime.runs.service import RunService

MAX_WAIT = timedelta(minutes=1)

Runs = Annotated[RunService, Depends(DependencyInjector.provide(RunService))]

run_router = APIRouter(
    prefix="/runs",
    tags=["runs"],
    dependencies=[Depends(current_principal)],
)
"""``/runs``: reading, cancelling and retrying runs. The same in every
product, so it is ready-made."""


def _capped(wait: float | None) -> timedelta | None:
    return min(timedelta(seconds=wait), MAX_WAIT) if wait is not None else None


@run_router.get("")
async def find_runs(
    runs: Runs,
    entity_name: str | None = None,
    entity_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, list[Run]]:
    found = await runs.find_runs(
        entity_name=entity_name, entity_id=entity_id, limit=limit, offset=offset
    )
    return {"items": found}


@run_router.get("/metrics")
async def queue_metrics(runs: Runs) -> dict[str, Any]:
    return (await runs.queue_metrics()).model_dump()


@run_router.get("/{run_id}")
async def get_run(run_id: UUID, runs: Runs) -> Run:
    return await runs.get(run_id)


@run_router.get("/{run_id}/tree")
async def get_run_tree(run_id: UUID, runs: Runs) -> dict[str, Any]:
    tree = await runs.get_tree(run_id)
    finished = all(run.status in FINISHED_RUN_STATUSES for run in tree)
    return {"runs": tree, "finished": finished}


@run_router.get("/{run_id}/progress")
async def read_progress_steps(
    run_id: UUID,
    runs: Runs,
    after: int = 0,
    wait: float | None = None,
) -> dict[str, Any]:
    page = await runs.read_progress_steps(run_id, after, _capped(wait))
    return page.model_dump()


@run_router.get("/{run_id}/stream")
async def read_stream_chunks(
    run_id: UUID,
    runs: Runs,
    after: int = 0,
    wait: float | None = None,
) -> dict[str, Any]:
    page = await runs.read_stream_chunks(run_id, after, _capped(wait))
    return page.model_dump()


@run_router.post("/{run_id}/cancel")
async def cancel_run(run_id: UUID, runs: Runs, caller: CurrentPrincipal) -> Run:
    return await runs.cancel(run_id, caller.as_author())


@run_router.post("/{run_id}/retry")
async def retry_run(run_id: UUID, runs: Runs) -> Run:
    return await runs.retry(run_id)
