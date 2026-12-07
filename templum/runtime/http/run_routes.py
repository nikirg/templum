from datetime import timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from templum.runtime.entities.access import Principal
from templum.runtime.http.authentication import Authenticator
from templum.runtime.runs.run import FINISHED_RUN_STATUSES, Run
from templum.runtime.runs.service import RunService


def run_router(
    run_service: RunService,
    authenticator: Authenticator,
    max_wait: timedelta = timedelta(minutes=1),
) -> APIRouter:
    """``/runs``: reading, cancelling and retrying runs. The same in every
    product, so it is ready-made."""

    async def principal(request: Request) -> Principal:
        return await authenticator.authenticate(request)

    router = APIRouter(prefix="/runs", tags=["runs"], dependencies=[Depends(principal)])

    def capped(wait: float | None) -> timedelta | None:
        return min(timedelta(seconds=wait), max_wait) if wait is not None else None

    @router.get("")
    async def find_runs(
        entity_name: str | None = None,
        entity_id: UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, list[Run]]:
        runs = await run_service.find_runs(
            entity_name=entity_name, entity_id=entity_id, limit=limit, offset=offset
        )
        return {"items": runs}

    @router.get("/metrics")
    async def queue_metrics() -> dict[str, Any]:
        return (await run_service.queue_metrics()).model_dump()

    @router.get("/{run_id}")
    async def get_run(run_id: UUID) -> Run:
        return await run_service.get(run_id)

    @router.get("/{run_id}/tree")
    async def get_run_tree(run_id: UUID) -> dict[str, Any]:
        runs = await run_service.get_tree(run_id)
        finished = all(run.status in FINISHED_RUN_STATUSES for run in runs)
        return {"runs": runs, "finished": finished}

    @router.get("/{run_id}/progress")
    async def read_progress_steps(
        run_id: UUID, after: int = 0, wait: float | None = None
    ) -> dict[str, Any]:
        page = await run_service.read_progress_steps(run_id, after, capped(wait))
        return page.model_dump()

    @router.get("/{run_id}/stream")
    async def read_stream_chunks(
        run_id: UUID, after: int = 0, wait: float | None = None
    ) -> dict[str, Any]:
        page = await run_service.read_stream_chunks(run_id, after, capped(wait))
        return page.model_dump()

    @router.post("/{run_id}/cancel")
    async def cancel_run(
        run_id: UUID, caller: Annotated[Principal, Depends(principal)]
    ) -> Run:
        return await run_service.cancel(run_id, caller.as_author())

    @router.post("/{run_id}/retry")
    async def retry_run(run_id: UUID) -> Run:
        return await run_service.retry(run_id)

    return router
