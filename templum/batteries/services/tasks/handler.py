from abc import ABC, abstractmethod

from pydantic import BaseModel

from templum.batteries.services.tasks.schemas import Task


class BaseTaskHandler[T: BaseModel](ABC):
    """Does the tasks of one ``TaskService``, when a method of a service cannot:
    usually ``TaskService.register`` takes the method of the service the work
    belongs to, and no handler class is written. There is one for all the
    tasks, so it keeps nothing about a task; it takes the services it calls in
    ``__init__``::

        class IndexDocumentHandler(BaseTaskHandler[IndexDocument]):
            def __init__(self, document_service: DocumentService) -> None:
                self._document_service = document_service

            async def handle(self, task: Task[IndexDocument]) -> None:
                await self._document_service.index(task.body.document_id)
    """

    @abstractmethod
    async def handle(self, task: Task[T]) -> None:
        """Returning makes the task done, an error makes it failed.

        After a restart or a crash of the app a task is handled again from the
        start, so it must do no harm when done twice. A cancel stops it where
        it awaits, with ``asyncio.CancelledError``, which must not be
        swallowed."""
