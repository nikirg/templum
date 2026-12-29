"""Long work in the background that is remembered: what waits, what runs, what
failed and why.

Each kind of work has a model that says what to work on, and a task service
of its own, made of it; a method of the service the work belongs to does it::

    class IndexDocument(BaseModel):
        document_id: UUID

    task_service = TaskService[IndexDocument](task_repository, task_queue)
    task_service.register(document_service.index)

The task service keeps tasks in any ``BaseRepository`` and their order in any
``BaseQueue``, such as ``PostgresRepository(pool, Task[IndexDocument])``
and ``PostgresQueue(pool, Task[IndexDocument])``. The table of the repository is created by a
migration of the product, that of the queue is in the docstring of
``PostgresQueue``::

    CREATE TABLE index_document_tasks (
        id uuid PRIMARY KEY,
        body jsonb NOT NULL,
        status text NOT NULL,
        error text,
        crashes integer NOT NULL,
        retries integer NOT NULL,
        created_by uuid,
        created_at timestamptz NOT NULL,
        started_at timestamptz,
        finished_at timestamptz
    );
"""

from templum.batteries.services.tasks.exceptions import (
    TaskCannotBeRetried,
    TaskNotFound,
)
from templum.batteries.services.tasks.handler import BaseTaskHandler
from templum.batteries.services.tasks.schemas import Task, TaskStatus
from templum.batteries.services.tasks.service import TaskService

__all__ = [
    "BaseTaskHandler",
    "Task",
    "TaskCannotBeRetried",
    "TaskNotFound",
    "TaskService",
    "TaskStatus",
]
