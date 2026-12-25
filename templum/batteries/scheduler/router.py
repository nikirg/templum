from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from templum.batteries.scheduler.exceptions import (
    ScheduleNotFound,
    UnknownScheduledTask,
)
from templum.batteries.scheduler.schemas import Schedule, ScheduleWrite
from templum.batteries.scheduler.service import SchedulerService
from templum.runtime.http.dependencies import DependencyInjector

Scheduler = Annotated[
    SchedulerService, Depends(DependencyInjector.provide(SchedulerService))
]

schedule_router = APIRouter(prefix="/schedules", tags=["schedules"])
"""Managing schedules. It checks no rights itself: the product includes it in
a router of its own that does::

    admin_router = APIRouter(dependencies=[Depends(current_admin)])
    admin_router.include_router(schedule_router)
"""


@schedule_router.get("")
async def list_schedules(
    scheduler: Scheduler,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Schedule]:
    return await scheduler.get_page(limit, offset)


@schedule_router.get("/{schedule_id}")
async def get_schedule(schedule_id: UUID, scheduler: Scheduler) -> Schedule:
    try:
        return await scheduler.get(schedule_id)
    except ScheduleNotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error


@schedule_router.post("", status_code=status.HTTP_201_CREATED)
async def create_schedule(body: ScheduleWrite, scheduler: Scheduler) -> Schedule:
    try:
        return await scheduler.create(body)
    except UnknownScheduledTask as error:
        raise HTTPException(422, str(error)) from error


@schedule_router.put("/{schedule_id}")
async def update_schedule(
    schedule_id: UUID, body: ScheduleWrite, scheduler: Scheduler
) -> Schedule:
    try:
        return await scheduler.update(schedule_id, body)
    except ScheduleNotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except UnknownScheduledTask as error:
        raise HTTPException(422, str(error)) from error


@schedule_router.delete("/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule(schedule_id: UUID, scheduler: Scheduler) -> None:
    await scheduler.delete(schedule_id)
