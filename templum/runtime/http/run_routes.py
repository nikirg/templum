from datetime import timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from templum.runtime.entities.access import Principal
from templum.runtime.entities.author import Author
from templum.runtime.entities.errors import AccessDenied
from templum.runtime.http.dependencies import (
    CurrentPrincipal,
    DependencyInjector,
    current_principal,
)
from templum.runtime.runs.access import RunAccessPolicy
from templum.runtime.runs.errors import RunNotFound
from templum.runtime.runs.run import FINISHED_RUN_STATUSES, Run
from templum.runtime.runs.service import RunService

MAX_WAIT = timedelta(minutes=1)
DEFAULT_RUN_ACCESS = RunAccessPolicy()


def _run_access(request: Request) -> RunAccessPolicy:
    return getattr(request.app.state, "run_access", DEFAULT_RUN_ACCESS)


Runs = Annotated[RunService, Depends(DependencyInjector.provide(RunService))]
RunAccess = Annotated[RunAccessPolicy, Depends(_run_access)]

run_router = APIRouter(
    prefix="/runs",
    tags=["runs"],
    dependencies=[Depends(current_principal)],
)
"""``/runs``: reading, cancelling and retrying runs. The same in every
product, so it is ready-made; who reaches which runs is the api's
``RunAccessPolicy``."""


def _capped(wait: float | None) -> timedelta | None:
    return min(timedelta(seconds=wait), MAX_WAIT) if wait is not None else None


async def _readable(
    run_id: UUID, runs: RunService, access: RunAccessPolicy, caller: Principal
) -> tuple[Run, Author]:
    run = await runs.get(run_id)
    origin = await runs.get_origin(run)
    if not access.can_read(caller, run, origin):
        raise RunNotFound(run_id)
    return run, origin


@run_router.get("")
async def find_runs(
    runs: Runs,
    access: RunAccess,
    caller: CurrentPrincipal,
    entity_name: str | None = None,
    entity_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, list[Run]]:
    """A page of runs with the ones the caller may not read left out, so it
    may hold fewer than ``limit``."""
    found = await runs.find_runs(
        entity_name=entity_name, entity_id=entity_id, limit=limit, offset=offset
    )
    return {
        "items": [
            run
            for run in found
            if access.can_read(caller, run, await runs.get_origin(run))
        ]
    }


@run_router.get("/metrics")
async def queue_metrics(
    runs: Runs, access: RunAccess, caller: CurrentPrincipal
) -> dict[str, Any]:
    if not access.can_read_metrics(caller):
        raise AccessDenied("reading queue metrics is not allowed")
    return (await runs.queue_metrics()).model_dump()


@run_router.get("/{run_id}")
async def get_run(
    run_id: UUID, runs: Runs, access: RunAccess, caller: CurrentPrincipal
) -> Run:
    run, _ = await _readable(run_id, runs, access, caller)
    return run


@run_router.get("/{run_id}/tree")
async def get_run_tree(
    run_id: UUID, runs: Runs, access: RunAccess, caller: CurrentPrincipal
) -> dict[str, Any]:
    _, origin = await _readable(run_id, runs, access, caller)
    tree = [
        run
        for run in await runs.get_tree(run_id)
        if access.can_read(caller, run, origin)
    ]
    finished = all(run.status in FINISHED_RUN_STATUSES for run in tree)
    return {"runs": tree, "finished": finished}


@run_router.get("/{run_id}/progress")
async def read_progress_steps(
    run_id: UUID,
    runs: Runs,
    access: RunAccess,
    caller: CurrentPrincipal,
    after: int = 0,
    wait: float | None = None,
) -> dict[str, Any]:
    await _readable(run_id, runs, access, caller)
    page = await runs.read_progress_steps(run_id, after, _capped(wait))
    return page.model_dump()


@run_router.get("/{run_id}/stream")
async def read_stream_chunks(
    run_id: UUID,
    runs: Runs,
    access: RunAccess,
    caller: CurrentPrincipal,
    after: int = 0,
    wait: float | None = None,
) -> dict[str, Any]:
    await _readable(run_id, runs, access, caller)
    page = await runs.read_stream_chunks(run_id, after, _capped(wait))
    return page.model_dump()


@run_router.post("/{run_id}/cancel")
async def cancel_run(
    run_id: UUID, runs: Runs, access: RunAccess, caller: CurrentPrincipal
) -> Run:
    run, origin = await _readable(run_id, runs, access, caller)
    if not access.can_cancel(caller, run, origin):
        raise AccessDenied(f"cancelling run {run_id} is not allowed")
    return await runs.cancel(run_id, caller.as_author())


@run_router.post("/{run_id}/retry")
async def retry_run(
    run_id: UUID, runs: Runs, access: RunAccess, caller: CurrentPrincipal
) -> Run:
    run, origin = await _readable(run_id, runs, access, caller)
    if not access.can_retry(caller, run, origin):
        raise AccessDenied(f"retrying run {run_id} is not allowed")
    return await runs.retry(run_id)
